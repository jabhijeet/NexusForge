"""Tests for Phase 4 orchestrator: feature/delivery lifecycle and approvals."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from nexusforge.errors import IllegalTransitionError
from nexusforge.models.approval import Approval
from nexusforge.models.delivery import Delivery, DeliveryState
from nexusforge.models.feature import Feature, FeatureState
from nexusforge.models.task import Task, TaskState
from nexusforge.orchestrator import Orchestrator
from nexusforge.persistence.store import read_model_list, write_model_list
from nexusforge.providers.fake import FakeProvider


def _now() -> datetime:
    return datetime.now(UTC)


def _task(
    n: int, state: TaskState = TaskState.DEFINED, feature_id: str | None = None
) -> Task:
    return Task(
        id=f"NF-{n}",
        title=f"Task {n}",
        state=state,
        feature_id=feature_id,
        created_at=_now(),
        updated_at=_now(),
    )


def _feature(n: int, task_ids: list[str]) -> Feature:
    return Feature(
        id=f"NF-F{n}",
        title=f"Feature {n}",
        task_ids=task_ids,
        created_at=_now(),
        updated_at=_now(),
    )


def _delivery(n: int, feature_ids: list[str]) -> Delivery:
    return Delivery(
        id=f"NF-D{n}",
        title=f"Delivery {n}",
        feature_ids=feature_ids,
        created_at=_now(),
        updated_at=_now(),
    )


def _orch(nexus_dir: Path, stop_when_idle: bool = True) -> Orchestrator:
    return Orchestrator(
        nexus_dir=nexus_dir, provider=FakeProvider(), stop_when_idle=stop_when_idle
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


class TestFeatureLifecycle:
    async def test_feature_advances_to_dev_complete(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, feature_id="NF-F1")])
        write_model_list(isolated_nexus / "features.yaml", [_feature(1, ["NF-1"])])

        orch = _orch(isolated_nexus)
        await asyncio.wait_for(orch.run(), timeout=15.0)

        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        assert features[0].state in (
            FeatureState.DEV_COMPLETE,
            FeatureState.READY_FOR_TEST,
        )

    async def test_feature_reaches_ready_for_test_when_all_done(
        self, isolated_nexus: Path
    ) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, feature_id="NF-F1")])
        write_model_list(isolated_nexus / "features.yaml", [_feature(1, ["NF-1"])])

        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)

        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        assert features[0].state == FeatureState.READY_FOR_TEST

    async def test_feature_completes_after_approval(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, feature_id="NF-F1")])
        write_model_list(isolated_nexus / "features.yaml", [_feature(1, ["NF-1"])])

        # First run: tasks complete, feature reaches ready_for_test
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)

        # Approve the feature
        _approve(isolated_nexus, "feature", "NF-F1")

        # Second run: feature should advance to completed
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=10.0)

        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        assert features[0].state == FeatureState.COMPLETED


class TestDeliveryLifecycle:
    async def test_delivery_advances_to_pending_after_features_complete(
        self, isolated_nexus: Path
    ) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, feature_id="NF-F1")])
        write_model_list(isolated_nexus / "features.yaml", [_feature(1, ["NF-1"])])
        write_model_list(isolated_nexus / "deliveries.yaml", [_delivery(1, ["NF-F1"])])

        # Run tasks to done, feature to ready_for_test
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)
        # Approve feature
        _approve(isolated_nexus, "feature", "NF-F1")
        # Run again: feature completes, delivery advances
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=10.0)

        deliveries = read_model_list(isolated_nexus / "deliveries.yaml", Delivery)
        assert deliveries[0].state == DeliveryState.PENDING_APPROVAL

    async def test_delivery_released_after_approval(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "tasks.yaml", [_task(1, feature_id="NF-F1")])
        write_model_list(isolated_nexus / "features.yaml", [_feature(1, ["NF-1"])])
        write_model_list(isolated_nexus / "deliveries.yaml", [_delivery(1, ["NF-F1"])])

        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=15.0)
        _approve(isolated_nexus, "feature", "NF-F1")
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=10.0)
        _approve(isolated_nexus, "delivery", "NF-D1")
        await asyncio.wait_for(_orch(isolated_nexus).run(), timeout=10.0)

        deliveries = read_model_list(isolated_nexus / "deliveries.yaml", Delivery)
        assert deliveries[0].state == DeliveryState.RELEASED


class TestOrchestratorFeatureTransitions:
    async def test_apply_feature_transition_valid(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "features.yaml", [_feature(1, [])])
        orch = _orch(isolated_nexus)
        await orch._apply_feature_transition("NF-F1", FeatureState.DEV_COMPLETE)
        features = read_model_list(isolated_nexus / "features.yaml", Feature)
        assert features[0].state == FeatureState.DEV_COMPLETE

    async def test_apply_feature_transition_illegal(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "features.yaml", [_feature(1, [])])
        orch = _orch(isolated_nexus)
        with pytest.raises(IllegalTransitionError):
            await orch._apply_feature_transition("NF-F1", FeatureState.COMPLETED)

    async def test_apply_delivery_transition_valid(self, isolated_nexus: Path) -> None:
        write_model_list(isolated_nexus / "deliveries.yaml", [_delivery(1, [])])
        orch = _orch(isolated_nexus)
        await orch._apply_delivery_transition("NF-D1", DeliveryState.IN_PROGRESS)
        deliveries = read_model_list(isolated_nexus / "deliveries.yaml", Delivery)
        assert deliveries[0].state == DeliveryState.IN_PROGRESS

    async def test_apply_delivery_transition_illegal(
        self, isolated_nexus: Path
    ) -> None:
        write_model_list(isolated_nexus / "deliveries.yaml", [_delivery(1, [])])
        orch = _orch(isolated_nexus)
        with pytest.raises(IllegalTransitionError):
            await orch._apply_delivery_transition("NF-D1", DeliveryState.RELEASED)


class TestAppendOnlyEnforcement:
    def test_memory_log_never_opened_in_write_mode(self) -> None:
        """Grep: no source file opens memory.log or reflection.log in 'w' mode."""
        import subprocess
        import sys

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import pathlib, re\n"
                    "src = pathlib.Path('src/nexusforge')\n"
                    "bad = []\n"
                    "for f in src.rglob('*.py'):\n"
                    "    text = f.read_text(encoding='utf-8')\n"
                    "    for i, line in enumerate(text.splitlines(), 1):\n"
                    "        if ('memory.log' in line or 'reflection.log' in line) and "
                    '"open(" in line and "\'w\'" in line:\n'
                    "            bad.append(f'{f}:{i}: {line.strip()}')\n"
                    "print('\\n'.join(bad))\n"
                ),
            ],
            capture_output=True,
            text=True,
            cwd=str(Path(__file__).resolve().parent.parent.parent),
        )
        assert result.returncode == 0
        assert result.stdout.strip() == "", (
            f"Found 'w' mode opens on log files:\n{result.stdout}"
        )
