"""Tests for MemoryAgent and query_memory function."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import yaml

from nexusforge.agents.memory import MemoryAgent, query_memory
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.models.messages import MemoryWriteRequest, ShutdownSignal
from nexusforge.providers.fake import FakeProvider


def _now() -> datetime:
    return datetime.now(UTC)


def _event(
    summary: str,
    kind: MemoryKind = MemoryKind.FACT,
    tags: list[str] | None = None,
    agent: str = "planner",
) -> MemoryEvent:
    return MemoryEvent(
        timestamp=_now(),
        agent=agent,
        kind=kind,
        summary=summary,
        tags=tags or [],
    )


def _make_agent(tmp_path: Path) -> tuple[MemoryAgent, asyncio.Queue, asyncio.Queue]:
    nexus_dir = tmp_path / ".nexus"
    (nexus_dir / "logs").mkdir(parents=True, exist_ok=True)
    inbox: asyncio.Queue = asyncio.Queue()
    outbox: asyncio.Queue = asyncio.Queue()
    agent = MemoryAgent(
        inbox=inbox, outbox=outbox, provider=FakeProvider(), nexus_dir=nexus_dir
    )
    return agent, inbox, outbox


class TestMemoryAgentWrite:
    async def test_writes_fact_to_memory_log(self, tmp_path: Path) -> None:
        agent, inbox, _ = _make_agent(tmp_path)
        nexus_dir = tmp_path / ".nexus"
        event = _event("fact1")

        await inbox.put(MemoryWriteRequest(event=event))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=2.0)

        docs = list(yaml.safe_load_all((nexus_dir / "memory.log").read_text("utf-8")))
        assert len(docs) == 1
        assert docs[0]["summary"] == "fact1"

    async def test_writes_reflection_to_reflection_log(self, tmp_path: Path) -> None:
        agent, inbox, _ = _make_agent(tmp_path)
        nexus_dir = tmp_path / ".nexus"
        event = _event("reflect1", kind=MemoryKind.REFLECTION)

        await inbox.put(MemoryWriteRequest(event=event))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=2.0)

        assert not (nexus_dir / "memory.log").exists()
        docs = list(
            yaml.safe_load_all((nexus_dir / "reflection.log").read_text("utf-8"))
        )
        assert docs[0]["summary"] == "reflect1"

    async def test_many_concurrent_writes_no_corruption(self, tmp_path: Path) -> None:
        """100 events all land intact — no corruption from rapid sequential writes."""
        agent, inbox, _ = _make_agent(tmp_path)
        nexus_dir = tmp_path / ".nexus"
        count = 100

        for i in range(count):
            await inbox.put(MemoryWriteRequest(event=_event(f"event-{i}")))
        await inbox.put(ShutdownSignal())
        await asyncio.wait_for(agent.run(), timeout=10.0)

        docs = [
            d
            for d in yaml.safe_load_all((nexus_dir / "memory.log").read_text("utf-8"))
            if d
        ]
        assert len(docs) == count
        summaries = {d["summary"] for d in docs}
        assert summaries == {f"event-{i}" for i in range(count)}


class TestQueryMemory:
    def _populate(self, nexus_dir: Path) -> None:
        nexus_dir.mkdir(parents=True, exist_ok=True)
        from nexusforge.persistence.atomic import append_yaml_doc

        events = [
            _event("alpha decision", kind=MemoryKind.DECISION, tags=["design"]),
            _event("beta fact", kind=MemoryKind.FACT, tags=["ci"]),
            _event("gamma reflection", kind=MemoryKind.REFLECTION, tags=["design"]),
            _event("delta clarification", kind=MemoryKind.CLARIFICATION),
        ]
        for e in events:
            path = nexus_dir / (
                "reflection.log" if e.kind == MemoryKind.REFLECTION else "memory.log"
            )
            append_yaml_doc(path, e.model_dump(mode="json"))

    def test_empty_store_returns_empty(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()
        assert query_memory(nexus_dir) == []

    def test_returns_all_when_no_filters(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        self._populate(nexus_dir)
        results = query_memory(nexus_dir, limit=100)
        assert len(results) == 4

    def test_filter_by_kind(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        self._populate(nexus_dir)
        results = query_memory(nexus_dir, kinds=[MemoryKind.REFLECTION])
        assert len(results) == 1
        assert results[0].summary == "gamma reflection"

    def test_filter_by_tag_intersection(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        self._populate(nexus_dir)
        results = query_memory(nexus_dir, tags=["design"])
        assert len(results) == 2

    def test_filter_by_substring_case_insensitive(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        self._populate(nexus_dir)
        results = query_memory(nexus_dir, substring="ALPHA")
        assert len(results) == 1
        assert "alpha" in results[0].summary

    def test_limit_caps_results(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        self._populate(nexus_dir)
        results = query_memory(nexus_dir, limit=2)
        assert len(results) == 2

    def test_limit_larger_than_store(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        self._populate(nexus_dir)
        results = query_memory(nexus_dir, limit=1000)
        assert len(results) == 4

    def test_no_matches_returns_empty(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        self._populate(nexus_dir)
        results = query_memory(nexus_dir, substring="xyzzy_not_found")
        assert results == []

    def test_sorted_by_recency(self, tmp_path: Path) -> None:
        nexus_dir = tmp_path / ".nexus"
        nexus_dir.mkdir()
        import time

        from nexusforge.persistence.atomic import append_yaml_doc

        e1 = _event("older")
        time.sleep(0.01)
        e2 = _event("newer")
        for e in (e1, e2):
            append_yaml_doc(nexus_dir / "memory.log", e.model_dump(mode="json"))

        results = query_memory(nexus_dir)
        assert results[0].summary == "newer"
        assert results[1].summary == "older"


class TestMemoryAgentQuery:
    async def test_query_delegates_to_query_memory(self, tmp_path: Path) -> None:
        agent, _inbox, _ = _make_agent(tmp_path)
        nexus_dir = tmp_path / ".nexus"
        from nexusforge.persistence.atomic import append_yaml_doc

        event = _event("test event")
        append_yaml_doc(nexus_dir / "memory.log", event.model_dump(mode="json"))

        results = await agent.query()
        assert len(results) == 1
        assert results[0].summary == "test event"
