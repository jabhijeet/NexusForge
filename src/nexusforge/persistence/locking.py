"""Cross-platform advisory file locking."""

from __future__ import annotations

import contextlib
import os
import time
from pathlib import Path

from nexusforge.errors import LockTimeoutError

_LOCK_SUFFIX = ".lock"
_POLL_INTERVAL = 0.05  # seconds


def acquire_lock(path: Path, timeout: float = 10.0) -> Path:
    """Acquire an advisory lock for *path* by creating a sibling lock file.

    Args:
        path: The file to lock.
        timeout: Maximum seconds to wait before raising LockTimeoutError.

    Returns:
        The lock file path (pass to release_lock).

    Raises:
        LockTimeoutError: If the lock cannot be acquired within *timeout* seconds.
    """
    lock_path = path.with_suffix(path.suffix + _LOCK_SUFFIX)
    deadline = time.monotonic() + timeout

    while True:
        try:
            # O_CREAT | O_EXCL is atomic on all supported platforms
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            return lock_path
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise LockTimeoutError(
                    f"Could not acquire lock on {path} within {timeout}s"
                ) from None
            time.sleep(_POLL_INTERVAL)


def release_lock(lock_path: Path) -> None:
    """Release a previously acquired advisory lock.

    Args:
        lock_path: The lock file path returned by acquire_lock.
    """
    with contextlib.suppress(FileNotFoundError):
        lock_path.unlink()
