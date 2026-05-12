"""Tests for QAAgent."""

from __future__ import annotations

import asyncio
from pathlib import Path

from nexusforge.agents.qa import QAAgent
from nexusforge.models.messages import (
    MemoryWriteRequest,
    QAResult,
    ShutdownSignal,
    TaskAssignment,
)
from nexusforge.providers.fake import FakeProvider


def _make_qa(
    tmp_path: Path, responses: dict[str, str] | None = None
) -> tuple[QAAgent, asyncio.Queue, asyncio.Queue]:
    nexus_dir = tmp_path / ".nexus"
    (nexus_dir / "logs").mkdir(parents=True, exist_ok=True)
    inbox: asyncio.Queue = asyncio.Queue()
    outbox: asyncio.Queue = asyncio.Queue()
    agent = QAAgent(
        inbox=inbox,
        outbox=outbox,
        provider=FakeProvider(responses),
        nexus_dir=nexus_dir,
    )
    return agent, inbox, outbox


class TestQAAgent:
    async def test_default_response_passes(self, tmp_path: Path) -> None:
        agent, inbox, outbox = _make_qa(tmp_path)
        await inbox.put(TaskAssignment(task_id="NF-1"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=3.0)

        msgs = []
        while not outbox.empty():
            msgs.append(outbox.get_nowait())

        results = [m for m in msgs if isinstance(m, QAResult)]
        assert len(results) == 1
        assert results[0].passed is True
        assert results[0].task_id == "NF-1"

    async def test_fail_keyword_fails(self, tmp_path: Path) -> None:
        agent, inbox, outbox = _make_qa(
            tmp_path, {"Validate task NF-2": "fail: assertion error in test suite"}
        )
        await inbox.put(TaskAssignment(task_id="NF-2"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=3.0)

        msgs = []
        while not outbox.empty():
            msgs.append(outbox.get_nowait())

        results = [m for m in msgs if isinstance(m, QAResult)]
        assert results[0].passed is False

        reflections = [m for m in msgs if isinstance(m, MemoryWriteRequest)]
        assert len(reflections) == 1

    async def test_qa_log_written(self, tmp_path: Path) -> None:
        agent, inbox, _outbox = _make_qa(tmp_path)
        await inbox.put(TaskAssignment(task_id="NF-3"))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=3.0)

        qa_log = tmp_path / ".nexus" / "logs" / "qa.log"
        assert qa_log.exists()
        content = qa_log.read_text(encoding="utf-8")
        assert "NF-3" in content
        assert "PASS" in content
