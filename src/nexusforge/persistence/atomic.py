"""Atomic file write helpers and append-only YAML stream utility."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Any

import yaml

from nexusforge.errors import AtomicWriteError
from nexusforge.persistence.locking import acquire_lock, release_lock


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically replace *path* with *content*.

    Writes to a temporary sibling file, calls flush() and fsync(), then
    replaces the target via os.replace() which is atomic on POSIX and
    near-atomic on Windows (same-volume rename).

    Args:
        path: Destination file path. Parent directory must exist.
        content: UTF-8 text to write.

    Raises:
        AtomicWriteError: If the write or replace fails at the OS level.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(str(tmp_path), str(path))
    except OSError as exc:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        raise AtomicWriteError(f"Atomic write failed for {path}: {exc}") from exc


def atomic_write_yaml(path: Path, data: Any) -> None:
    """Serialize *data* as YAML and atomically write to *path*.

    Args:
        path: Destination file path.
        data: Python object to serialize (must be YAML-serializable).

    Raises:
        AtomicWriteError: Propagated from atomic_write_text.
    """
    content = yaml.dump(
        data, sort_keys=False, default_flow_style=False, allow_unicode=True
    )
    atomic_write_text(path, content)


def append_yaml_doc(path: Path, doc: Any) -> None:
    """Append a single YAML document to *path* using the '---' separator.

    Acquires an advisory lock for the duration of the write so that
    concurrent appends from multiple coroutines or processes cannot
    interleave.

    Args:
        path: Target append-only file. Created if absent.
        doc: Python object to serialize as one YAML document.

    Raises:
        AtomicWriteError: If the write fails at the OS level.
        LockTimeoutError: If the advisory lock cannot be acquired.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = yaml.dump(
        doc,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
    )
    lock_path = acquire_lock(path)
    try:
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write("---\n")
            fh.write(serialized)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as exc:
        raise AtomicWriteError(f"Append failed for {path}: {exc}") from exc
    finally:
        release_lock(lock_path)
