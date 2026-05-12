"""Tests for atomic write helpers and store read/write."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml

from nexusforge.errors import LockTimeoutError, StateCorruptionError
from nexusforge.models.task import Task
from nexusforge.persistence.atomic import (
    append_yaml_doc,
    atomic_write_text,
    atomic_write_yaml,
)
from nexusforge.persistence.locking import acquire_lock, release_lock
from nexusforge.persistence.store import (
    read_model,
    read_model_list,
    write_model,
    write_model_list,
)


def _now() -> datetime:
    return datetime.now(UTC)


def _task(n: int = 1) -> Task:
    return Task(id=f"NF-{n}", title=f"Task {n}", created_at=_now(), updated_at=_now())


# ---------------------------------------------------------------------------
# atomic_write_text
# ---------------------------------------------------------------------------


class TestAtomicWriteText:
    def test_creates_file(self, tmp_path: Path) -> None:
        p = tmp_path / "out.txt"
        atomic_write_text(p, "hello")
        assert p.read_text(encoding="utf-8") == "hello"

    def test_overwrites_existing(self, tmp_path: Path) -> None:
        p = tmp_path / "out.txt"
        p.write_text("old", encoding="utf-8")
        atomic_write_text(p, "new")
        assert p.read_text(encoding="utf-8") == "new"

    def test_creates_parent_dirs(self, tmp_path: Path) -> None:
        p = tmp_path / "a" / "b" / "c.txt"
        atomic_write_text(p, "deep")
        assert p.exists()

    def test_no_tmp_file_left_on_success(self, tmp_path: Path) -> None:
        p = tmp_path / "out.txt"
        atomic_write_text(p, "data")
        tmp_files = list(tmp_path.glob("*.tmp.*"))
        assert tmp_files == []

    def test_utf8_content(self, tmp_path: Path) -> None:
        p = tmp_path / "unicode.txt"
        atomic_write_text(p, "日本語テスト")
        assert p.read_text(encoding="utf-8") == "日本語テスト"


# ---------------------------------------------------------------------------
# atomic_write_yaml
# ---------------------------------------------------------------------------


class TestAtomicWriteYaml:
    def test_writes_valid_yaml(self, tmp_path: Path) -> None:
        p = tmp_path / "data.yaml"
        atomic_write_yaml(p, {"key": "value", "num": 42})
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        assert data == {"key": "value", "num": 42}

    def test_round_trips_list(self, tmp_path: Path) -> None:
        p = tmp_path / "list.yaml"
        atomic_write_yaml(p, [1, 2, 3])
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        assert data == [1, 2, 3]


# ---------------------------------------------------------------------------
# append_yaml_doc
# ---------------------------------------------------------------------------


class TestAppendYamlDoc:
    def test_single_append(self, tmp_path: Path) -> None:
        p = tmp_path / "stream.yaml"
        append_yaml_doc(p, {"event": "first"})
        docs = list(yaml.safe_load_all(p.read_text(encoding="utf-8")))
        assert len(docs) == 1
        assert docs[0] == {"event": "first"}

    def test_multiple_appends(self, tmp_path: Path) -> None:
        p = tmp_path / "stream.yaml"
        for i in range(5):
            append_yaml_doc(p, {"n": i})
        docs = list(yaml.safe_load_all(p.read_text(encoding="utf-8")))
        assert [d["n"] for d in docs] == list(range(5))

    def test_creates_parent_dirs(self, tmp_path: Path) -> None:
        p = tmp_path / "sub" / "stream.yaml"
        append_yaml_doc(p, {"x": 1})
        assert p.exists()


# ---------------------------------------------------------------------------
# Locking
# ---------------------------------------------------------------------------


class TestLocking:
    def test_acquire_and_release(self, tmp_path: Path) -> None:
        target = tmp_path / "data.yaml"
        lock = acquire_lock(target)
        assert lock.exists()
        release_lock(lock)
        assert not lock.exists()

    def test_double_acquire_fails(self, tmp_path: Path) -> None:
        target = tmp_path / "data.yaml"
        lock = acquire_lock(target)
        try:
            with pytest.raises(LockTimeoutError):
                acquire_lock(target, timeout=0.1)
        finally:
            release_lock(lock)

    def test_release_idempotent(self, tmp_path: Path) -> None:
        target = tmp_path / "data.yaml"
        lock = acquire_lock(target)
        release_lock(lock)
        release_lock(lock)  # second release should not raise


# ---------------------------------------------------------------------------
# Store read/write
# ---------------------------------------------------------------------------


class TestStore:
    def test_write_and_read_model(self, tmp_path: Path) -> None:
        p = tmp_path / "task.yaml"
        t = _task(1)
        write_model(p, t)
        t2 = read_model(p, Task)
        assert t2.id == "NF-1"
        assert t2.title == "Task 1"

    def test_read_model_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(StateCorruptionError):
            read_model(tmp_path / "ghost.yaml", Task)

    def test_read_model_bad_yaml(self, tmp_path: Path) -> None:
        p = tmp_path / "bad.yaml"
        p.write_text("{unclosed: yaml: [", encoding="utf-8")
        with pytest.raises(StateCorruptionError):
            read_model(p, Task)

    def test_read_model_schema_mismatch(self, tmp_path: Path) -> None:
        p = tmp_path / "wrong.yaml"
        p.write_text("id: 'wrong-pattern'\ntitle: x\n", encoding="utf-8")
        with pytest.raises(StateCorruptionError):
            read_model(p, Task)

    def test_write_and_read_model_list(self, tmp_path: Path) -> None:
        p = tmp_path / "tasks.yaml"
        tasks = [_task(i) for i in range(1, 4)]
        write_model_list(p, tasks)  # type: ignore[arg-type]
        result = read_model_list(p, Task)
        assert [t.id for t in result] == ["NF-1", "NF-2", "NF-3"]

    def test_read_empty_list_file(self, tmp_path: Path) -> None:
        p = tmp_path / "tasks.yaml"
        p.write_text("[]\n", encoding="utf-8")
        result = read_model_list(p, Task)
        assert result == []

    def test_read_model_list_not_a_list(self, tmp_path: Path) -> None:
        p = tmp_path / "tasks.yaml"
        p.write_text("key: value\n", encoding="utf-8")
        with pytest.raises(StateCorruptionError):
            read_model_list(p, Task)
