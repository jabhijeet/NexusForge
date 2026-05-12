"""Orchestrator: asyncio event loop routing messages between agents."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from datetime import UTC, datetime
from pathlib import Path

from nexusforge.agents.developer import DeveloperAgent
from nexusforge.agents.memory import MemoryAgent
from nexusforge.agents.planner import PlannerAgent
from nexusforge.agents.qa import QAAgent
from nexusforge.agents.reviewer import ReviewerAgent
from nexusforge.errors import (
    EntityNotFoundError,
    IllegalTransitionError,
    StateCorruptionError,
)
from nexusforge.models.approval import Approval
from nexusforge.models.delivery import Delivery, DeliveryState
from nexusforge.models.feature import Feature, FeatureState
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import (
    AgentMessage,
    LogWriteRequest,
    MemoryWriteRequest,
    QAResult,
    ShutdownSignal,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.progress_event import ProgressEvent
from nexusforge.models.task import Task, TaskState
from nexusforge.persistence.atomic import append_yaml_doc
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.base import LLMProvider
from nexusforge.transitions import (
    validate_delivery_transition,
    validate_feature_transition,
    validate_task_transition,
)

logger = logging.getLogger("nexusforge.orchestrator")

_POLL_INTERVAL = 0.05  # seconds — maximum wait between poll cycles


class _SignalingQueue(asyncio.Queue[AgentMessage]):
    """asyncio.Queue that sets an event on every put().

    Used as the shared outbox so the orchestrator wakes up immediately
    when an agent publishes a message rather than waiting the full poll interval.
    """

    def __init__(self, event: asyncio.Event) -> None:
        super().__init__()
        self._signal = event

    async def put(self, item: AgentMessage) -> None:
        await super().put(item)
        self._signal.set()

    def put_nowait(self, item: AgentMessage) -> None:
        super().put_nowait(item)
        self._signal.set()


class Orchestrator:
    """Routes messages between agents and applies lifecycle state transitions.

    The orchestrator is the **single writer** to tasks.yaml, features.yaml,
    deliveries.yaml, and approvals.yaml. Agents publish messages via the
    shared outbox; the orchestrator reads and applies them serially.

    Task REVIEW flow (Phase 4):
    - QAAgent tests first → sends QAResult
    - If QA passes → ReviewerAgent reviews → sends DONE|IN_PROGRESS transition
    - If QA fails → orchestrator transitions back to IN_PROGRESS + reflection

    Args:
        nexus_dir: Path to the .nexus/ runtime directory.
        provider: LLM provider injected into all agents.
        stop_when_idle: Stop when all tasks/features/deliveries are terminal.
    """

    name = "orchestrator"

    def __init__(
        self,
        nexus_dir: Path,
        provider: LLMProvider,
        stop_when_idle: bool = False,
    ) -> None:
        self._nexus_dir = nexus_dir
        self._provider = provider
        self._stop_when_idle = stop_when_idle
        self._stop_flag = threading.Event()
        self._in_flight: set[str] = set()
        self._in_qa: set[str] = set()
        self._in_reviewer: set[str] = set()

    # ------------------------------------------------------------------
    # Public lifecycle API
    # ------------------------------------------------------------------

    def request_shutdown(self) -> None:
        """Thread-safe shutdown request. Safe to call from signal handlers."""
        self._stop_flag.set()

    def submit(self, task_id: str) -> None:
        """Remove task from in-flight tracking so it will be re-dispatched."""
        self._in_flight.discard(task_id)

    def start(self) -> None:
        """Synchronous blocking entry point (wraps asyncio.run)."""
        asyncio.run(self.run())

    def stop(self) -> None:
        """Request graceful shutdown (thread-safe)."""
        self.request_shutdown()

    # ------------------------------------------------------------------
    # State transitions — tasks
    # ------------------------------------------------------------------

    async def _apply_task_transition(
        self,
        task_id: str,
        to_state: TaskState,
        reason: str | None = None,
        assigned_to: str | None = None,
        agent: str = "orchestrator",
    ) -> None:
        """Validate, apply, and persist a task state transition.

        Raises:
            EntityNotFoundError: Task not in tasks.yaml.
            IllegalTransitionError: Transition not permitted.
        """
        tasks = self._read_tasks()
        task_map = {t.id: t for t in tasks}

        if task_id not in task_map:
            raise EntityNotFoundError(f"Task {task_id!r} not found")

        task = task_map[task_id]
        from_state = task.state
        validate_task_transition(from_state, to_state)

        updates: dict[str, object] = {
            "state": to_state,
            "updated_at": datetime.now(UTC),
        }
        if assigned_to is not None:
            updates["assigned_to"] = assigned_to
        updates["blocked_reason"] = reason if to_state == TaskState.BLOCKED else None

        task_map[task_id] = task.model_copy(update=updates)
        write_model_list(self._nexus_dir / "tasks.yaml", list(task_map.values()))

        event = ProgressEvent(
            timestamp=datetime.now(UTC),
            agent=agent,
            entity_id=task_id,
            entity_type="task",
            from_state=from_state.value,
            to_state=to_state.value,
            reason=reason,
        )
        append_yaml_doc(
            self._nexus_dir / "progress.yaml",
            event.model_dump(mode="json"),
        )
        logger.info("Task %s: %s → %s", task_id, from_state.value, to_state.value)

        if from_state == TaskState.REVIEW and to_state == TaskState.IN_PROGRESS:
            await self._emit_rework_reflection(task_id)

    async def _emit_rework_reflection(self, task_id: str) -> None:
        """Append a reflection when a task bounces from REVIEW back to IN_PROGRESS."""
        event = MemoryEvent(
            timestamp=datetime.now(UTC),
            agent=self.name,
            kind=MemoryKind.REFLECTION,
            summary=f"Task {task_id} returned from review for rework",
            issue="Task did not pass review",
            corrective_action="Address reviewer or QA feedback",
            related_task_ids=[task_id],
        )
        append_yaml_doc(
            self._nexus_dir / "reflection.log",
            event.model_dump(mode="json"),
        )

    # ------------------------------------------------------------------
    # State transitions — features
    # ------------------------------------------------------------------

    async def _apply_feature_transition(
        self,
        feature_id: str,
        to_state: FeatureState,
        reason: str | None = None,
        agent: str = "orchestrator",
    ) -> None:
        """Validate, apply, and persist a feature state transition.

        Raises:
            EntityNotFoundError: Feature not in features.yaml.
            IllegalTransitionError: Transition not permitted.
        """
        features = self._read_features()
        feat_map = {f.id: f for f in features}

        if feature_id not in feat_map:
            raise EntityNotFoundError(f"Feature {feature_id!r} not found")

        feature = feat_map[feature_id]
        from_state = feature.state
        validate_feature_transition(from_state, to_state)

        feat_map[feature_id] = feature.model_copy(
            update={"state": to_state, "updated_at": datetime.now(UTC)}
        )
        write_model_list(self._nexus_dir / "features.yaml", list(feat_map.values()))

        event = ProgressEvent(
            timestamp=datetime.now(UTC),
            agent=agent,
            entity_id=feature_id,
            entity_type="feature",
            from_state=from_state.value,
            to_state=to_state.value,
            reason=reason,
        )
        append_yaml_doc(
            self._nexus_dir / "progress.yaml",
            event.model_dump(mode="json"),
        )
        logger.info("Feature %s: %s → %s", feature_id, from_state.value, to_state.value)

    # ------------------------------------------------------------------
    # State transitions — deliveries
    # ------------------------------------------------------------------

    async def _apply_delivery_transition(
        self,
        delivery_id: str,
        to_state: DeliveryState,
        reason: str | None = None,
        agent: str = "orchestrator",
    ) -> None:
        """Validate, apply, and persist a delivery state transition.

        Raises:
            EntityNotFoundError: Delivery not in deliveries.yaml.
            IllegalTransitionError: Transition not permitted.
        """
        deliveries = self._read_deliveries()
        deliv_map = {d.id: d for d in deliveries}

        if delivery_id not in deliv_map:
            raise EntityNotFoundError(f"Delivery {delivery_id!r} not found")

        delivery = deliv_map[delivery_id]
        from_state = delivery.state
        validate_delivery_transition(from_state, to_state)

        deliv_map[delivery_id] = delivery.model_copy(
            update={"state": to_state, "updated_at": datetime.now(UTC)}
        )
        write_model_list(self._nexus_dir / "deliveries.yaml", list(deliv_map.values()))

        event = ProgressEvent(
            timestamp=datetime.now(UTC),
            agent=agent,
            entity_id=delivery_id,
            entity_type="delivery",
            from_state=from_state.value,
            to_state=to_state.value,
            reason=reason,
        )
        append_yaml_doc(
            self._nexus_dir / "progress.yaml",
            event.model_dump(mode="json"),
        )
        logger.info(
            "Delivery %s: %s → %s", delivery_id, from_state.value, to_state.value
        )

    # ------------------------------------------------------------------
    # Readers
    # ------------------------------------------------------------------

    def _read_tasks(self) -> list[Task]:
        """Read tasks.yaml; raises StateCorruptionError on malformed content."""
        return read_model_list(self._nexus_dir / "tasks.yaml", Task)

    def _read_features(self) -> list[Feature]:
        """Read features.yaml; raises StateCorruptionError on malformed content."""
        return read_model_list(self._nexus_dir / "features.yaml", Feature)

    def _read_deliveries(self) -> list[Delivery]:
        """Read deliveries.yaml; raises StateCorruptionError on malformed content."""
        return read_model_list(self._nexus_dir / "deliveries.yaml", Delivery)

    def _read_approvals(self) -> list[Approval]:
        """Read approvals.yaml; raises StateCorruptionError on malformed content."""
        return read_model_list(self._nexus_dir / "approvals.yaml", Approval)

    def _has_approval(self, entity_type: str, entity_id: str) -> bool:
        return any(
            a.entity_type == entity_type
            and a.entity_id == entity_id
            and a.verdict == "approved"
            for a in self._read_approvals()
        )

    # ------------------------------------------------------------------
    # Dispatching
    # ------------------------------------------------------------------

    async def _dispatch_pending_tasks(
        self, planner_inbox: asyncio.Queue[AgentMessage]
    ) -> None:
        tasks = self._read_tasks()
        done_ids = {t.id for t in tasks if t.state == TaskState.DONE}
        for task in tasks:
            if task.state != TaskState.DEFINED or task.id in self._in_flight:
                continue
            # Hold back until all declared dependencies have reached DONE.
            if not all(dep in done_ids for dep in task.depends_on):
                logger.debug(
                    "Holding %s — waiting for deps: %s",
                    task.id,
                    [d for d in task.depends_on if d not in done_ids],
                )
                continue
            self._in_flight.add(task.id)
            await planner_inbox.put(TaskAssignment(task_id=task.id))
            logger.debug("Dispatched %s to Planner", task.id)

    async def _dispatch_review_tasks(
        self,
        qa_inbox: asyncio.Queue[AgentMessage],
    ) -> None:
        for task in self._read_tasks():
            if (
                task.state == TaskState.REVIEW
                and task.id not in self._in_qa
                and task.id not in self._in_reviewer
            ):
                self._in_qa.add(task.id)
                await qa_inbox.put(TaskAssignment(task_id=task.id))
                logger.debug("Dispatched %s to QA", task.id)

    # ------------------------------------------------------------------
    # Feature / delivery auto-advancement (Phase 4)
    # ------------------------------------------------------------------

    async def _auto_advance_features(self) -> None:
        features = self._read_features()
        tasks = self._read_tasks()
        task_map = {t.id: t for t in tasks}

        for feature in features:
            if feature.state == FeatureState.COMPLETED:
                continue

            child_tasks = [task_map[tid] for tid in feature.task_ids if tid in task_map]
            if not child_tasks:
                continue

            all_done_or_review = all(
                t.state in (TaskState.DONE, TaskState.REVIEW) for t in child_tasks
            )
            all_done = all(t.state == TaskState.DONE for t in child_tasks)

            try:
                if feature.state == FeatureState.PLANNED and all_done_or_review:
                    await self._apply_feature_transition(
                        feature.id,
                        FeatureState.DEV_COMPLETE,
                        reason="All tasks done or in review",
                    )
                elif feature.state == FeatureState.DEV_COMPLETE and all_done:
                    await self._apply_feature_transition(
                        feature.id,
                        FeatureState.READY_FOR_TEST,
                        reason="All tasks done",
                    )
                elif (
                    feature.state == FeatureState.READY_FOR_TEST
                    and all_done
                    and self._has_approval("feature", feature.id)
                ):
                    await self._apply_feature_transition(
                        feature.id,
                        FeatureState.COMPLETED,
                        reason="All tasks done and feature approved",
                    )
            except (EntityNotFoundError, IllegalTransitionError):
                logger.exception("Feature %s transition failed", feature.id)

    async def _auto_advance_deliveries(self) -> None:
        deliveries = self._read_deliveries()
        features = self._read_features()
        feat_map = {f.id: f for f in features}

        for delivery in deliveries:
            if delivery.state == DeliveryState.RELEASED:
                continue

            deliv_features = [
                feat_map[fid] for fid in delivery.feature_ids if fid in feat_map
            ]
            if not deliv_features:
                continue

            any_started = any(f.state != FeatureState.PLANNED for f in deliv_features)
            all_completed = all(
                f.state == FeatureState.COMPLETED for f in deliv_features
            )

            try:
                if delivery.state == DeliveryState.PLANNED and any_started:
                    await self._apply_delivery_transition(
                        delivery.id,
                        DeliveryState.IN_PROGRESS,
                        reason="Features started",
                    )
                elif (
                    delivery.state in (DeliveryState.PLANNED, DeliveryState.IN_PROGRESS)
                    and all_completed
                ):
                    await self._apply_delivery_transition(
                        delivery.id,
                        DeliveryState.PENDING_APPROVAL,
                        reason="All features completed",
                    )
                elif (
                    delivery.state == DeliveryState.PENDING_APPROVAL
                    and all_completed
                    and self._has_approval("delivery", delivery.id)
                ):
                    await self._apply_delivery_transition(
                        delivery.id,
                        DeliveryState.RELEASED,
                        reason="All features completed and delivery approved",
                    )
            except (EntityNotFoundError, IllegalTransitionError):
                logger.exception("Delivery %s transition failed", delivery.id)

    # ------------------------------------------------------------------
    # Outbox processing
    # ------------------------------------------------------------------

    async def _process_outbox(
        self,
        outbox: asyncio.Queue[AgentMessage],
        developer_inbox: asyncio.Queue[AgentMessage],
        reviewer_inbox: asyncio.Queue[AgentMessage],
        memory_inbox: asyncio.Queue[AgentMessage],
    ) -> None:
        while True:
            try:
                msg = outbox.get_nowait()
            except asyncio.QueueEmpty:
                break

            if isinstance(msg, TaskTransitionRequest):
                await self._handle_task_transition_request(msg, developer_inbox)

            elif isinstance(msg, QAResult):
                await self._handle_qa_result(msg, reviewer_inbox, developer_inbox)

            elif isinstance(msg, MemoryWriteRequest):
                await memory_inbox.put(msg)

            elif isinstance(msg, LogWriteRequest):
                log_path = self._nexus_dir / "logs" / f"{msg.agent}.log"
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(f"{datetime.now(UTC).isoformat()} {msg.message}\n")

    async def _handle_task_transition_request(
        self,
        msg: TaskTransitionRequest,
        developer_inbox: asyncio.Queue[AgentMessage],
    ) -> None:
        try:
            await self._apply_task_transition(
                msg.task_id,
                msg.to_state,
                reason=msg.reason,
                assigned_to=msg.assigned_to,
            )
        except (EntityNotFoundError, IllegalTransitionError):
            logger.exception("Rejected transition for task %s", msg.task_id)
            return

        if msg.to_state == TaskState.IN_PROGRESS:
            self._in_qa.discard(msg.task_id)
            self._in_reviewer.discard(msg.task_id)
            await developer_inbox.put(TaskAssignment(task_id=msg.task_id))
            logger.debug("Dispatched %s to Developer", msg.task_id)

        if msg.to_state == TaskState.DONE:
            self._in_reviewer.discard(msg.task_id)

    async def _handle_qa_result(
        self,
        msg: QAResult,
        reviewer_inbox: asyncio.Queue[AgentMessage],
        developer_inbox: asyncio.Queue[AgentMessage],
    ) -> None:
        self._in_qa.discard(msg.task_id)

        if msg.passed:
            self._in_reviewer.add(msg.task_id)
            await reviewer_inbox.put(TaskAssignment(task_id=msg.task_id))
            logger.debug("QA passed for %s — dispatched to Reviewer", msg.task_id)
        else:
            try:
                await self._apply_task_transition(
                    msg.task_id,
                    TaskState.IN_PROGRESS,
                    reason="QA failed",
                )
            except (EntityNotFoundError, IllegalTransitionError):
                logger.exception("QA fail transition for %s failed", msg.task_id)
                return
            await developer_inbox.put(TaskAssignment(task_id=msg.task_id))

    # ------------------------------------------------------------------
    # Idle / terminal check
    # ------------------------------------------------------------------

    def _all_tasks_terminal(self) -> bool:
        tasks = self._read_tasks()
        return not tasks or all(
            t.state in (TaskState.DONE, TaskState.BLOCKED) for t in tasks
        )

    # States where entities can still auto-advance without human input
    _AUTO_FEATURE_STATES = frozenset({FeatureState.PLANNED, FeatureState.DEV_COMPLETE})
    _AUTO_DELIVERY_STATES = frozenset({DeliveryState.PLANNED})

    def _is_idle(self) -> bool:
        """Return True when no further automated progress can be made.

        Features at READY_FOR_TEST and deliveries at PENDING_APPROVAL require
        human approval, so they count as idle for stop_when_idle purposes.
        Delivery IN_PROGRESS is only non-idle if all its features are COMPLETED
        (meaning it can auto-advance to PENDING_APPROVAL).
        """
        if not self._all_tasks_terminal():
            return False

        features = self._read_features()
        if any(f.state in self._AUTO_FEATURE_STATES for f in features):
            return False

        deliveries = self._read_deliveries()
        feat_map = {f.id: f for f in features}
        for delivery in deliveries:
            if delivery.state in self._AUTO_DELIVERY_STATES:
                return False
            if delivery.state == DeliveryState.IN_PROGRESS:
                deliv_features = [
                    feat_map[fid] for fid in delivery.feature_ids if fid in feat_map
                ]
                if deliv_features and all(
                    f.state == FeatureState.COMPLETED for f in deliv_features
                ):
                    return False  # Can still auto-advance to PENDING_APPROVAL

        return True

    # ------------------------------------------------------------------
    # Agent shutdown
    # ------------------------------------------------------------------

    async def _shutdown_agents(
        self,
        agent_tasks: list[asyncio.Task[None]],
        *inboxes: asyncio.Queue[AgentMessage],
    ) -> None:
        for inbox in inboxes:
            await inbox.put(ShutdownSignal())
        await asyncio.gather(*agent_tasks, return_exceptions=True)
        logger.info("All agents stopped")

    # ------------------------------------------------------------------
    # Main run loop
    # ------------------------------------------------------------------

    async def run(self) -> None:
        """Start agents and drive the orchestration loop.

        Exits when request_shutdown() is called, or when stop_when_idle=True
        and all entities have reached terminal states.

        Uses an event-driven wakeup: the outbox signals an asyncio.Event on
        every put(), so the loop reacts immediately to agent messages rather
        than waiting the full _POLL_INTERVAL.  When no messages arrive within
        _POLL_INTERVAL the loop runs a housekeeping cycle (new task dispatch,
        feature/delivery advancement) and waits again.
        """
        planner_inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
        developer_inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
        qa_inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
        reviewer_inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()
        memory_inbox: asyncio.Queue[AgentMessage] = asyncio.Queue()

        activity = asyncio.Event()
        outbox: _SignalingQueue = _SignalingQueue(activity)

        agents = [
            PlannerAgent(planner_inbox, outbox, self._provider, self._nexus_dir),
            DeveloperAgent(developer_inbox, outbox, self._provider, self._nexus_dir),
            QAAgent(qa_inbox, outbox, self._provider, self._nexus_dir),
            ReviewerAgent(reviewer_inbox, outbox, self._provider, self._nexus_dir),
            MemoryAgent(memory_inbox, outbox, self._provider, self._nexus_dir),
        ]
        agent_tasks: list[asyncio.Task[None]] = [
            asyncio.create_task(a.run(), name=a.name) for a in agents
        ]

        logger.info("Orchestrator started (stop_when_idle=%s)", self._stop_when_idle)
        try:
            while not self._stop_flag.is_set():
                try:
                    await self._dispatch_pending_tasks(planner_inbox)
                    await self._dispatch_review_tasks(qa_inbox)
                    await self._process_outbox(
                        outbox, developer_inbox, reviewer_inbox, memory_inbox
                    )
                    await self._auto_advance_features()
                    await self._auto_advance_deliveries()
                except StateCorruptionError:
                    logger.exception(
                        "State corruption detected — stopping orchestrator"
                    )
                    break

                if self._stop_when_idle and self._is_idle():
                    logger.info("All entities terminal — stopping")
                    break

                # Event-driven wait: wake immediately on new outbox message,
                # or after _POLL_INTERVAL for periodic housekeeping.
                activity.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(activity.wait(), timeout=_POLL_INTERVAL)
        finally:
            await self._shutdown_agents(
                agent_tasks,
                planner_inbox,
                developer_inbox,
                qa_inbox,
                reviewer_inbox,
                memory_inbox,
            )
            logger.info("Orchestrator stopped")
