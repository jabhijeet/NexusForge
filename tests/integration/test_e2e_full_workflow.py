"""Full Phase 4 lifecycle: Delivery → Features → Tasks → released."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import yaml

from nexusforge.models.approval import Approval
from nexusforge.models.delivery import Delivery, DeliveryState
from nexusforge.models.feature import Feature, FeatureState
from nexusforge.models.task import Task, TaskState
from nexusforge.orchestrator import Orchestrator
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.fake import FakeProvider


def _now() -> datetime:
    return datetime.now(UTC)


def _task(n: int, feature_id: str) -> Task:
    return Task(
        id=f"NF-{n}",
        title=f"Task {n}",
        feature_id=feature_id,
        created_at=_now(),
        updated_at=_now(),
    )


def _feature(fid: str, task_ids: list[str]) -> Feature:
    return Feature(
        id=fid,
        title=f"Feature {fid}",
        task_ids=task_ids,
        created_at=_now(),
        updated_at=_now(),
    )


def _delivery(did: str, feature_ids: list[str]) -> Delivery:
    return Delivery(
        id=did,
        title=f"Delivery {did}",
        feature_ids=feature_ids,
        created_at=_now(),
        updated_at=_now(),
    )


def _approve(nexus_dir: Path, entity_type: str, entity_id: str) -> None:
    existing = read_model_list(nexus_dir / "approvals.yaml", Approval)
    entry = Approval(
        entity_id=entity_id,
        entity_type=entity_type,  # type: ignore[arg-type]
        approver="human",
        verdict="approved",
        timestamp=_now(),
    )
    write_model_list(nexus_dir / "approvals.yaml", [*existing, entry])  # type: ignore[list-item]


def _orch(nexus_dir: Path) -> Orchestrator:
    return Orchestrator(
        nexus_dir=nexus_dir, provider=FakeProvider(), stop_when_idle=True
    )


class TestFullWorkflow:
    async def test_delivery_two_features_four_tasks_reaches_released(
        self, isolated_nexus: Path
    ) -> None:
        """Delivery with 2 features x 2 tasks each flows to RELEASED.

        Simulates human approvals between orchestrator runs.
        """
        # Setup: 1 delivery, 2 features, 4 tasks
        write_model_list(
            isolated_nexus / "tasks.yaml",
            [
                _task(1, "NF-F1"),
                _task(2, "NF-F1"),
                _task(3, "NF-F2"),
                _task(4, "NF-F2"),
            ],
        )
        write_model_list(
            isolated_nexus / "features.yaml",
            [
                _feature("NF-F1", ["NF-1", "NF-2"]),
                _feature("NF-F2", ["NF-3", "NF-4"]),
            ],
        )
        write_model_list(
            isolated_nexus / "deliveries.yaml",
            [_delivery("NF-D1", ["NF-F1", "NF-F2"])],
        )

        # Run 1: tasks complete → features reach ready_for_test
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=30.0)

        tasks = read_model_list(isolated_nexus / "tasks.yaml", Task)
        assert all(t.state == TaskState.DONE for t in tasks), (
            f"Not all tasks done: {[(t.id, t.state) for t in tasks]}"
        )

        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        assert all(f.state == FeatureState.READY_FOR_TEST for f in features)

        # Human approves both features
        _approve(isolated_nexus, "feature", "NF-F1")
        _approve(isolated_nexus, "feature", "NF-F2")

        # Run 2: features complete → delivery reaches pending_approval
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)

        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        assert all(f.state == FeatureState.COMPLETED for f in features)

        deliveries = read_model_list(isolated_nexus / "deliveries.yaml", Delivery)
        assert deliveries[0].state == DeliveryState.PENDING_APPROVAL

        # Human approves delivery
        _approve(isolated_nexus, "delivery", "NF-D1")

        # Run 3: delivery released
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=10.0)

        deliveries = read_model_list(isolated_nexus / "deliveries.yaml", Delivery)
        assert deliveries[0].state == DeliveryState.RELEASED

    async def test_progress_log_contains_all_entity_types(
        self, isolated_nexus: Path
    ) -> None:
        """Progress.yaml has entries for tasks, features, and delivery."""
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, "NF-F1")])
        write_model_list(
            isolated_nexus / "features.yaml", [_feature("NF-F1", ["NF-1"])]
        )
        write_model_list(
            isolated_nexus / "deliveries.yaml",
            [_delivery("NF-D1", ["NF-F1"])],
        )

        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)
        _approve(isolated_nexus, "feature", "NF-F1")
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=10.0)
        _approve(isolated_nexus, "delivery", "NF-D1")
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=10.0)

        content = (isolated_nexus / "progress.yaml").read_text(encoding="utf-8")
        events = [e for e in yaml.safe_load_all(content) if e]
        entity_types = {e["entity_type"] for e in events}
        assert "task" in entity_types
        assert "feature" in entity_types
        assert "delivery" in entity_types

    async def test_review_files_written_for_all_tasks(
        self, isolated_nexus: Path
    ) -> None:
        write_model_list(
            isolated_nexus / "tasks.yaml", [_task(1, "NF-F1"), _task(2, "NF-F1")]
        )
        write_model_list(
            isolated_nexus / "features.yaml",
            [_feature("NF-F1", ["NF-1", "NF-2"])],
        )

        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=20.0)

        reviews_dir = isolated_nexus / "reviews"
        assert (reviews_dir / "NF-1.md").exists()
        assert (reviews_dir / "NF-2.md").exists()

    async def test_memory_log_has_planner_decisions(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, "NF-F1")])
        write_model_list(
            isolated_nexus / "features.yaml", [_feature("NF-F1", ["NF-1"])]
        )

        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)

        content = (isolated_nexus / "memory.log").read_text(encoding="utf-8")
        assert "NF-1" in content
        assert "decision" in content.lower()
