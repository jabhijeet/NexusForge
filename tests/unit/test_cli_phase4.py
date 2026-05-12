"""Tests for Phase 3+4 CLI: memory query, feature, delivery, approve, reject."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import yaml
from typer.testing import CliRunner

from nexusforge.cli import app
from nexusforge.models.approval import Approval
from nexusforge.models.delivery import Delivery, DeliveryState
from nexusforge.models.feature import Feature, FeatureState
from nexusforge.models.memory_event import MemoryEvent, MemoryKind
from nexusforge.persistence.atomic import append_yaml_doc
from nexusforge.persistence.store import write_model_list

runner = CliRunner()


def _now() -> datetime:
    return datetime.now(UTC)


def _feature(n: int, state: FeatureState = FeatureState.PLANNED) -> Feature:
    return Feature(
        id=f"NF-F{n}",
        title=f"Feature {n}",
        state=state,
        task_ids=["NF-1"],
        created_at=_now(),
        updated_at=_now(),
    )


def _delivery(n: int, state: DeliveryState = DeliveryState.PLANNED) -> Delivery:
    return Delivery(
        id=f"NF-D{n}",
        title=f"Delivery {n}",
        state=state,
        feature_ids=["NF-F1"],
        created_at=_now(),
        updated_at=_now(),
    )


def _approval(entity_type: str, entity_id: str, verdict: str = "approved") -> Approval:
    return Approval(
        entity_id=entity_id,
        entity_type=entity_type,  # type: ignore[arg-type]
        approver="human",
        verdict=verdict,  # type: ignore[arg-type]
        timestamp=_now(),
    )


class TestMemoryQuery:
    def test_empty_store(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["memory", "query"])
        assert r.exit_code == 0

    def test_shows_events(self, isolated_nexus: Path) -> None:
        event = MemoryEvent(
            timestamp=_now(),
            agent="planner",
            kind=MemoryKind.DECISION,
            summary="chose asyncio",
        )
        append_yaml_doc(isolated_nexus / "memory.log", event.model_dump(mode="json"))
        r = runner.invoke(app, ["memory", "query"])
        assert r.exit_code == 0
        assert "chose asyncio" in r.output

    def test_filter_by_kind(self, isolated_nexus: Path) -> None:
        for kind, summary in [
            (MemoryKind.DECISION, "decision event"),
            (MemoryKind.REFLECTION, "reflection event"),
        ]:
            e = MemoryEvent(
                timestamp=_now(), agent="planner", kind=kind, summary=summary
            )
            path = (
                isolated_nexus / "reflection.log"
                if kind == MemoryKind.REFLECTION
                else isolated_nexus / "memory.log"
            )
            append_yaml_doc(path, e.model_dump(mode="json"))

        r = runner.invoke(app, ["memory", "query", "--kind", "decision"])
        assert r.exit_code == 0
        assert "decision event" in r.output
        assert "reflection event" not in r.output

    def test_filter_by_substring(self, isolated_nexus: Path) -> None:
        e = MemoryEvent(
            timestamp=_now(), agent="qa", kind=MemoryKind.FACT, summary="unique_xyz"
        )
        append_yaml_doc(isolated_nexus / "memory.log", e.model_dump(mode="json"))
        r = runner.invoke(app, ["memory", "query", "--substring", "unique"])
        assert r.exit_code == 0
        assert "unique_xyz" in r.output


class TestFeatureCommands:
    def test_feature_list_empty(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["feature", "list"])
        assert r.exit_code == 0

    def test_feature_list_shows_features(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "features.yaml", [_feature(1), _feature(2)])
        r = runner.invoke(app, ["feature", "list"])
        assert r.exit_code == 0
        assert "NF-F1" in r.output
        assert "NF-F2" in r.output

    def test_feature_show_found(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "features.yaml", [_feature(1)])
        r = runner.invoke(app, ["feature", "show", "NF-F1"])
        assert r.exit_code == 0
        assert "NF-F1" in r.output

    def test_feature_show_not_found(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["feature", "show", "NF-F999"])
        assert r.exit_code == 2


class TestDeliveryCommands:
    def test_delivery_list_empty(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["delivery", "list"])
        assert r.exit_code == 0

    def test_delivery_list_shows_deliveries(self, isolated_nexus: Path) -> None:
        write_model_list(
            isolated_nexus / "deliveries.yaml", [_delivery(1), _delivery(2)]
        )
        r = runner.invoke(app, ["delivery", "list"])
        assert r.exit_code == 0
        assert "NF-D1" in r.output


class TestApproveReject:
    def test_approve_feature_writes_to_approvals(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["approve", "feature", "NF-F1", "--reason", "LGTM"])
        assert r.exit_code == 0

        raw = yaml.safe_load(
            (isolated_nexus / "approvals.yaml").read_text(encoding="utf-8")
        )
        assert len(raw) == 1
        assert raw[0]["entity_id"] == "NF-F1"
        assert raw[0]["verdict"] == "approved"

    def test_reject_feature_writes_rejection_and_reflection(
        self, isolated_nexus: Path
    ) -> None:
        r = runner.invoke(app, ["reject", "feature", "NF-F1", "--reason", "Not ready"])
        assert r.exit_code == 0

        raw = yaml.safe_load(
            (isolated_nexus / "approvals.yaml").read_text(encoding="utf-8")
        )
        assert raw[0]["verdict"] == "rejected"

        reflection_content = (isolated_nexus / "reflection.log").read_text(
            encoding="utf-8"
        )
        assert "NF-F1" in reflection_content

    def test_approve_delivery(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["approve", "delivery", "NF-D1"])
        assert r.exit_code == 0

    def test_approve_invalid_entity_type(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["approve", "sprint", "NF-S1"])
        assert r.exit_code == 2


class TestReviewsCommand:
    def test_no_reviews_dir(self, isolated_nexus: Path) -> None:
        (isolated_nexus / "reviews").rmdir()
        r = runner.invoke(app, ["reviews"])
        assert r.exit_code == 0

    def test_shows_review_files(self, isolated_nexus: Path) -> None:
        review_path = isolated_nexus / "reviews" / "NF-1.md"
        review_path.write_text(
            "# Review: NF-1\n\n**Verdict:** approved\n\n**Comments:** ok\n",
            encoding="utf-8",
        )
        r = runner.invoke(app, ["reviews"])
        assert r.exit_code == 0
        assert "NF-1" in r.output
        assert "approved" in r.output


class TestFeatureCreate:
    def test_creates_feature_with_id(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["feature", "create", "--title", "My Feature"])
        assert r.exit_code == 0, r.output
        assert "NF-F1" in r.output

        features = yaml.safe_load(
            (isolated_nexus / "features.yaml").read_text(encoding="utf-8")
        )
        assert len(features) == 1
        assert features[0]["title"] == "My Feature"
        assert features[0]["state"] == "planned"

    def test_creates_multiple_features_incrementing_ids(
        self, isolated_nexus: Path
    ) -> None:
        runner.invoke(app, ["feature", "create", "--title", "F1"])
        r = runner.invoke(app, ["feature", "create", "--title", "F2"])
        assert r.exit_code == 0
        assert "NF-F2" in r.output

    def test_create_with_description(self, isolated_nexus: Path) -> None:
        r = runner.invoke(
            app,
            ["feature", "create", "--title", "Auth", "--description", "OAuth flow"],
        )
        assert r.exit_code == 0
        features = yaml.safe_load(
            (isolated_nexus / "features.yaml").read_text(encoding="utf-8")
        )
        assert features[0]["description"] == "OAuth flow"


class TestDeliveryCreate:
    def test_creates_delivery_with_id(self, isolated_nexus: Path) -> None:
        r = runner.invoke(app, ["delivery", "create", "--title", "v1.0"])
        assert r.exit_code == 0, r.output
        assert "NF-D1" in r.output

        deliveries = yaml.safe_load(
            (isolated_nexus / "deliveries.yaml").read_text(encoding="utf-8")
        )
        assert len(deliveries) == 1
        assert deliveries[0]["title"] == "v1.0"
        assert deliveries[0]["state"] == "planned"

    def test_creates_multiple_deliveries_incrementing_ids(
        self, isolated_nexus: Path
    ) -> None:
        runner.invoke(app, ["delivery", "create", "--title", "v1.0"])
        r = runner.invoke(app, ["delivery", "create", "--title", "v2.0"])
        assert r.exit_code == 0
        assert "NF-D2" in r.output


class TestLogsCommand:
    def test_no_logs_dir(self, isolated_nexus: Path) -> None:
        (isolated_nexus / "logs").rmdir()
        r = runner.invoke(app, ["logs"])
        assert r.exit_code == 0

    def test_shows_log_tail(self, isolated_nexus: Path) -> None:
        log = isolated_nexus / "logs" / "developer.log"
        log.write_text("line1\nline2\nline3\n", encoding="utf-8")
        r = runner.invoke(app, ["logs", "--tail", "2"])
        assert r.exit_code == 0
        assert "line2" in r.output
        assert "line3" in r.output

    def test_agent_filter(self, isolated_nexus: Path) -> None:
        (isolated_nexus / "logs" / "planner.log").write_text(
            "planner msg\n", encoding="utf-8"
        )
        (isolated_nexus / "logs" / "developer.log").write_text(
            "developer msg\n", encoding="utf-8"
        )
        r = runner.invoke(app, ["logs", "--agent", "planner"])
        assert r.exit_code == 0
        assert "planner msg" in r.output
        assert "developer msg" not in r.output

    def test_follow_exits_on_keyboard_interrupt(
        self, isolated_nexus: Path, monkeypatch: object
    ) -> None:
        """--follow must exit cleanly when KeyboardInterrupt is raised."""
        import time as _time

        from pytest import MonkeyPatch

        assert isinstance(monkeypatch, MonkeyPatch)

        log = isolated_nexus / "logs" / "planner.log"
        log.write_text("initial line\n", encoding="utf-8")

        def _raise_interrupt(_: float) -> None:
            raise KeyboardInterrupt

        # Make sleep raise KeyboardInterrupt so the follow loop exits immediately.
        monkeypatch.setattr(_time, "sleep", _raise_interrupt)
        r = runner.invoke(app, ["logs", "--follow"])
        assert r.exit_code == 0
        assert "initial line" in r.output
