"""Task scheduler — embedded function, fires from any entry point.

Pattern (port of claude-code autoDream):
  - Each task has a lock file at ~/.mnemosyne/.locks/<name>.lock
  - Lock mtime IS lastRunAt (epoch milliseconds); body holds runner PID
  - tick() iterates registered tasks; for each:
      * Read lock mtime → check elapsed >= min_interval
      * Check all gate_fns return True
      * try_acquire lock; if blocked, skip
      * Run runner inside try/except; on failure, rollback lock mtime
      * Emit scheduler_task_fired / _failed events

NO cross-process daemon in v2.0-beta — tick() runs synchronously in caller's
thread. v2.0-integrations may add a long-running daemon entry point.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from . import events, layers, locks


@dataclass
class ScheduledTask:
    name: str
    min_interval_seconds: float
    gate_fns: list[Callable[[], bool]]
    runner: Callable[[], None]
    holder_stale_seconds: float = 3600.0


_REGISTRY: dict[str, ScheduledTask] = {}


def register_task(task: ScheduledTask) -> None:
    _REGISTRY[task.name] = task


def _lock_path(task_name: str):
    return layers.locks_dir() / f"{task_name}.lock"


def tick() -> None:
    """Iterate registry; fire ready tasks. Caller-thread synchronous.

    Fail-safe: a runner that raises does NOT propagate; lock mtime rolls
    back so next tick can retry (modulo min_interval re-passing).
    """
    for task in list(_REGISTRY.values()):
        lock_path = _lock_path(task.name)

        mtime_ms = locks.read_lock_mtime(lock_path)
        elapsed = (time.time() * 1000.0 - mtime_ms) / 1000.0 if mtime_ms > 0 else float("inf")
        if elapsed < task.min_interval_seconds:
            continue

        if not all(g() for g in task.gate_fns):
            continue

        prior_mtime = locks.try_acquire(lock_path)
        if prior_mtime is None:
            continue

        events.emit("scheduler_task_fired", task=task.name)
        try:
            task.runner()
            # Clear PID body so same-process re-entry isn't self-blocked.
            # mtime stays as lastRunAt for the interval check.
            try:
                lock_path.write_text("")
            except OSError:
                pass
        except Exception as exc:  # noqa: BLE001
            events.emit("scheduler_task_failed", task=task.name, error=str(exc))
            locks.rollback(lock_path, prior_mtime)


def register_defaults() -> None:
    """Idempotently register the 4 built-in v2.0-beta tasks."""
    from ._tasks import freshness as _f
    from ._tasks import prune_session as _ps
    from ._tasks import compact as _c
    from ._tasks import dream as _d
    for factory in (_f.default_task, _ps.default_task, _c.default_task, _d.default_task):
        t = factory()
        if t.name not in _REGISTRY:
            register_task(t)
