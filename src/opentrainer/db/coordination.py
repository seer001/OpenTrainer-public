"""Cross-process coordination for schema, sync, and analysis maintenance."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path


class CoordinationBusy(RuntimeError):
    """Raised when another process or thread owns the maintenance lock."""


# POSIX and Windows expose advisory file locks through different modules, and
# `fcntl` does not exist on Windows at all — importing it unconditionally made
# the entire package unimportable there. Both give what this lock needs:
# exclusive, cross-process, non-blocking, released when the descriptor closes.
if sys.platform == "win32":  # pragma: no cover - exercised by the Windows CI job
    import msvcrt

    def _lock_exclusive(fd: int, *, blocking: bool) -> None:
        """Lock one byte. Windows byte-range locks are mandatory, not advisory,
        which is stricter than POSIX but satisfies the same contract here."""
        mode = msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, mode, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock_exclusive(fd: int, *, blocking: bool) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


@dataclass
class _LockState:
    gate: threading.RLock = field(default_factory=threading.RLock)
    depth: int = 0
    fd: int | None = None


_REGISTRY_GUARD = threading.Lock()
_LOCKS: dict[Path, _LockState] = {}


def maintenance_lock_path(db_path: Path) -> Path:
    return Path(f"{db_path}.maintenance.lock")


def _state_for(path: Path) -> _LockState:
    key = path.resolve()
    with _REGISTRY_GUARD:
        return _LOCKS.setdefault(key, _LockState())


@contextmanager
def maintenance_lock(db_path: Path, *, blocking: bool = False) -> Iterator[None]:
    """Hold a re-entrant local gate plus an advisory OS file lock."""

    lock_path = maintenance_lock_path(db_path)
    state = _state_for(lock_path)
    if not state.gate.acquire(blocking=blocking):
        raise CoordinationBusy(f"maintenance lock is busy: {lock_path}")
    try:
        if state.depth == 0:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            if os.name == "posix":
                # Windows has no POSIX mode bits; access there is governed by
                # the ACL the file inherits from its parent directory.
                os.chmod(lock_path, 0o600)
            try:
                _lock_exclusive(fd, blocking=blocking)
            except (BlockingIOError, OSError) as exc:
                os.close(fd)
                raise CoordinationBusy(
                    f"maintenance lock is busy: {lock_path}"
                ) from exc
            state.fd = fd
        state.depth += 1
        try:
            yield
        finally:
            state.depth -= 1
            if state.depth == 0:
                assert state.fd is not None
                _unlock(state.fd)
                os.close(state.fd)
                state.fd = None
    finally:
        state.gate.release()
