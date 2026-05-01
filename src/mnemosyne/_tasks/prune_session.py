"""Session pruning task — delete ended sessions past retention."""

from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from .. import events, layers, scheduler


def _is_ended_past_retention(meta_path: Path, retention_seconds: float) -> bool:
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        return False
    ended_at = meta.get("ended_at")
    if not ended_at:
        return False
    try:
        ts = datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
        elapsed = time.time() - ts.timestamp()
        return elapsed >= retention_seconds
    except (ValueError, AttributeError):
        return False


def _is_orphan_past_threshold(session_dir: Path, orphan_seconds: float) -> bool:
    """No ended_at AND dir mtime older than orphan_seconds → orphan."""
    meta_path = session_dir / ".meta.json"
    try:
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    except (OSError, ValueError):
        meta = {}
    if meta.get("ended_at"):
        return False
    try:
        elapsed = time.time() - session_dir.stat().st_mtime
        return elapsed >= orphan_seconds
    except OSError:
        return False


def run(*, retention_days: int = 7, orphan_days: int = 30) -> None:
    """Delete sessions/<sid>/ directories that meet pruning criteria."""
    sd_root = layers.sessions_dir()
    if not sd_root.is_dir():
        events.emit("prune_session_completed", pruned=0)
        return

    pruned = 0
    retention_s = retention_days * 86400.0
    orphan_s = orphan_days * 86400.0

    for child in sd_root.iterdir():
        if not child.is_dir():
            continue
        meta_path = child / ".meta.json"

        if _is_ended_past_retention(meta_path, retention_s) or \
           _is_orphan_past_threshold(child, orphan_s):
            try:
                shutil.rmtree(child)
                pruned += 1
            except OSError:
                continue

    events.emit("prune_session_completed", pruned=pruned)


def default_task() -> scheduler.ScheduledTask:
    return scheduler.ScheduledTask(
        name="prune_session",
        min_interval_seconds=24 * 3600.0,
        gate_fns=[],
        runner=run,
    )
