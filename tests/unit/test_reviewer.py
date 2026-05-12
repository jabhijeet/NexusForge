"""Tests for ReviewerAgent."""

from __future__ import annotations

import asyncio
from pathlib import Path

from nexusforge.agents.reviewer import ReviewerAgent
from nexusforge.models.messages import (
    MemoryWriteRequest,
    ShutdownSignal,
    TaskAssignment,
    TaskTransitionRequest,
)
from nexusforge.models.task import TaskState
from nexusforge.providers.fake import FakeProvider


def _make_reviewer(
    tmp_path: Path, responses: dict[str, str] | None = None
) -> tuple[ReviewerAgent, asyncio.Queue, asyncio.Queue]:
    nexus_dir = tmp_path / ".nexus"
    (nexus_dir / "reviews").mkdir(parents=True, exist_ok=True)
    (nexus_dir / "logs").mkdir(exist_ok=True)
    inbox: asyncio.Queue = asyncio.Queue()
    outbox: asyncio.Queue = asyncio.Queue()
    agent = ReviewerAgent(
        inbox=inbox,
        outbox=outbox,
        provider=FakeProvider(responses),
        nexus_dir=nexus_dir,
    )
    return agent, inbox, outbox


class TestReviewerApproval:
    async def test_default_response_approves(self, tmp_path: Path) -> None:
        agent, inbox, outbox = _make_reviewer(tmp_path)
        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=3.0)

        msgs = []
        while not outbox.empty():
            msgs.append(outbox.get_nowait())

        transitions = [m for m in msgs if isinstance(m, TaskTransitionRequest)]
        assert len(transitions) == 1
        assert transitions[0].to_state == TaskState.DONE

    async def test_reject_keyword_triggers_rework(self, tmp_path: Path) -> None:
        agent, inbox, outbox = _make_reviewer(
            tmp_path,
            {"You are a senior code reviewer": "changes requested: tests missing"},
        )
        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=3.0)

        msgs = []
        while not outbox.empty():
            msgs.append(outbox.get_nowait())

        transitions = [m for m in msgs if isinstance(m, TaskTransitionRequest)]
        assert transitions[0].to_state == TaskState.IN_PROGRESS

        reflections = [m for m in msgs if isinstance(m, MemoryWriteRequest)]
        assert len(reflections) == 1

    async def test_review_file_written(self, tmp_path: Path) -> None:
        agent, inbox, _outbox = _make_reviewer(tmp_path)
        await inbox.put(TaskAssignment(task_id="NF-5"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=3.0)

        review_path = tmp_path / ".nexus" / "reviews" / "NF-5.md"
        assert review_path.exists()
        content = review_path.read_text(encoding="utf-8")
        assert "NF-5" in content
        assert "approved" in content
