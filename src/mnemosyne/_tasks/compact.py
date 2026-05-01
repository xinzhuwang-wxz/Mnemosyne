"""Compact task — wraps v1 compact.compact_all() as a scheduled runner."""

from __future__ import annotations

from .. import events, scheduler


def run() -> None:
    """Scheduler runner: invoke v1's compact pipeline. Best-effort.

    v1's compact_all returns `list[CompactionStats]` (one entry per file
    attempted). Count the list length for the event payload.
    """
    try:
        from .. import compact as _compact
        result = _compact.compact_all()
        files_compacted = len(result) if isinstance(result, list) else 0
        events.emit("compact_completed", files_compacted=files_compacted)
    except Exception as exc:  # noqa: BLE001
        events.emit("compact_failed", error=str(exc))


def default_task() -> scheduler.ScheduledTask:
    return scheduler.ScheduledTask(
        name="compact",
        min_interval_seconds=24 * 3600.0,
        gate_fns=[],
        runner=run,
    )
