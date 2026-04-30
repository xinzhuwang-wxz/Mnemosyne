"""Freshness task — scan access_log activity (read-only).

Default schedule: every 6 hours. No LLM dependency.

v1's hotness.compute_hotness is a pure function (scalars in, float out) —
there's no DB column to "recompute". This task emits the count of entries
with access-log activity for operator visibility. v2.1 may add a
hotness_cache table; this task would then write to it.
"""

from __future__ import annotations

from . import _shared  # noqa: F401  -- placeholder for future shared helpers
from .. import events, scheduler


def _recompute_for_root(root) -> int:
    """Return number of distinct entries that have access-log activity."""
    try:
        from ..store import fts as _fts
        conn = _fts.connect()
        try:
            cur = conn.execute("SELECT COUNT(DISTINCT memory_id) FROM access_log")
            row = cur.fetchone()
            if row is None:
                return 0
            return int(row[0]) if row[0] is not None else 0
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return 0


def run() -> None:
    from .. import paths as _paths
    n = _recompute_for_root(_paths.root())
    events.emit("freshness_recomputed", entries_recomputed=n)


def default_task() -> scheduler.ScheduledTask:
    return scheduler.ScheduledTask(
        name="freshness",
        min_interval_seconds=6 * 3600.0,
        gate_fns=[],
        runner=run,
    )
