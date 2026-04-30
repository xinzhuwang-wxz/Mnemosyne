"""File-based locks. Two flavors:

  try_acquire / rollback / read_lock_mtime
    -- low-level mtime-as-timestamp pattern (port from autoDream
       consolidationLock.ts). Lock file mtime IS lastTaskRunAt; body is
       the holder PID. Stale (mtime old + dead PID) → reclaim.

  FileLock (context manager)
    -- thin spin-wait wrapper for project_<slug>.lock cross-process mutex.
       Distinct from try_acquire: FileLock blocks until acquired or timeout;
       try_acquire returns immediately.
"""

from __future__ import annotations

import contextlib
import errno
import os
import time
from pathlib import Path

HOLDER_STALE_MS = 60 * 60 * 1000  # 1h
SAME_PID_ACTIVE_MS = 60 * 1000  # 1 min — same-process "still running" window


def _is_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists but not ours
    return True


def read_lock_mtime(lock_path: Path) -> float:
    """mtime in milliseconds. 0 if absent."""
    try:
        return lock_path.stat().st_mtime * 1000
    except FileNotFoundError:
        return 0.0


def try_acquire(lock_path: Path) -> float | None:
    """Try to acquire. Returns prior mtime (ms) on success, None if blocked.

    On success: writes our PID, mtime auto-set to now.
    Caller is responsible for rollback() on failed work.
    """
    prior_mtime: float | None = None
    holder_pid: int | None = None
    try:
        st = lock_path.stat()
        prior_mtime = st.st_mtime * 1000
        try:
            raw = lock_path.read_text().strip()
            holder_pid = int(raw) if raw else None
        except (OSError, ValueError):
            holder_pid = None
    except FileNotFoundError:
        prior_mtime = 0.0

    age_ms = (time.time() * 1000 - prior_mtime) if prior_mtime is not None else float("inf")
    fresh = age_ms < HOLDER_STALE_MS
    if fresh and holder_pid is not None and _is_pid_alive(holder_pid):
        # Same-process re-entry: allow if the lock is older than 1 min
        # (prior run finished; mtime just carries lastTaskRunAt).
        if holder_pid == os.getpid() and age_ms >= SAME_PID_ACTIVE_MS:
            pass  # fall through to re-acquire
        else:
            return None

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(str(os.getpid()))

    # Race-loser detection
    try:
        if int(lock_path.read_text().strip()) != os.getpid():
            return None
    except (OSError, ValueError):
        return None

    return prior_mtime if prior_mtime is not None else 0.0


def rollback(lock_path: Path, prior_mtime: float) -> None:
    """Restore mtime so next tick can re-trigger.

    prior_mtime == 0 → unlink (restore no-file state).
    Clears PID body to avoid looking like a still-holding lock.
    """
    try:
        if prior_mtime == 0:
            with contextlib.suppress(FileNotFoundError):
                lock_path.unlink()
            return
        lock_path.write_text("")
        t = prior_mtime / 1000
        os.utime(lock_path, (t, t))
    except OSError:
        pass  # best-effort


class FileLock:
    """Spin-wait cross-process FileLock for project_<slug>.lock pattern.

    Unlike try_acquire: blocks until acquired or timeout.
    """

    def __init__(self, path: Path, timeout: float = 60.0, poll_interval: float = 0.05):
        self.path = path
        self.timeout = timeout
        self.poll_interval = poll_interval
        self._held = False

    def __enter__(self):
        deadline = time.time() + self.timeout
        while True:
            prior = try_acquire(self.path)
            if prior is not None:
                self._held = True
                return self
            if time.time() >= deadline:
                raise TimeoutError(f"FileLock timeout after {self.timeout}s on {self.path}")
            time.sleep(self.poll_interval)

    def __exit__(self, exc_type, exc, tb):
        if self._held:
            with contextlib.suppress(FileNotFoundError):
                # On clean exit: leave lock file (mtime carries lastRunAt).
                # On exception: rollback would belong to the caller (they hold prior_mtime).
                pass
        return False
