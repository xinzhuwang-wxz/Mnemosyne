"""Append-only events.jsonl writer with size-based rotation.

Format: one JSON object per line; first field always "ts" (ISO 8601 UTC).
Rotation: when file > MAX_EVENTS_BYTES, rename to .events.<ts>.jsonl and
drop oldest if rotations > MAX_ROTATIONS.

Used by every v2 control-plane operation (alpha/beta lifecycle, secret blocks,
migrations, lock acquisitions, etc.) per spec §10.3.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from . import paths

MAX_EVENTS_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_ROTATIONS = 5


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def emit(kind: str, **fields) -> None:
    """Append a single event line. Best-effort — failure to write is logged
    but does not raise (spec §10.1: events are advisory, not transactional).
    """
    ev_path = paths.events_path()
    record = {"ts": _now_iso(), "kind": kind, **fields}
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"

    try:
        ev_path.parent.mkdir(parents=True, exist_ok=True)
        if ev_path.exists() and ev_path.stat().st_size + len(line.encode()) > MAX_EVENTS_BYTES:
            _rotate(ev_path)
        with open(ev_path, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def _rotate(ev_path: Path) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = ev_path.parent / f".events.{stamp}.jsonl"
    with contextlib.suppress(OSError):
        os.replace(ev_path, target)
    _prune_old(ev_path.parent)


def _prune_old(dir_: Path) -> None:
    rotated = sorted(dir_.glob(".events.*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in rotated[MAX_ROTATIONS:]:
        with contextlib.suppress(OSError):
            stale.unlink()
