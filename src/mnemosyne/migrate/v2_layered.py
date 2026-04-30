"""v1 → v2 store layout migration.

Pre-migration layout:
  ~/.mnemosyne/memory/<topic>.md
  ~/.mnemosyne/index.db (FTS)

Post-migration layout:
  ~/.mnemosyne/projects/<auto-slug>/memory/<topic>.md  (copied)
  ~/.mnemosyne/.v1_backup_<ts>/memory/<topic>.md       (preserved)
  ~/.mnemosyne/.migrated_v1                            (marker)

Copy-not-move + retain-backup means failures leave v1 data in place to retry.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

from .. import events, layers, paths, slug


@dataclass
class Result:
    status: str   # "migrated" | "no_v1" | "already_migrated"
    entries: int = 0
    target: str = ""
    backup: str = ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _detect_v1_store() -> Path | None:
    legacy = paths.root() / "memory"
    if legacy.is_dir() and any(legacy.glob("*.md")):
        return legacy
    return None


def _copy_tree(src: Path, dst: Path) -> int:
    """Mirror v1 store dir: top-level *.md AND sidecars (.tiers/, .relations.json,
    .hotness*, etc.) so existing v1 features (fsck, relations, tier summaries)
    keep working post-migration. Returns count of *.md entries copied (used by
    the .migrated_v1 marker for a sanity-check stat).

    Excluded: index.db / *.db-shm / *.db-wal — FTS lives at root/index.db and
    isn't moved (see _rebuild_fts notes).
    """
    dst.mkdir(parents=True, exist_ok=True)
    md_count = 0
    for item in src.iterdir():
        if item.name in {"index.db", "index.db-shm", "index.db-wal"}:
            continue
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)
            if item.suffix == ".md":
                md_count += 1
    return md_count


def _rebuild_fts(project_root: Path) -> None:
    """No-op by design.

    v1's FTS schema stores `path` as a name relative to `paths.memory_dir()`
    (e.g., 'topic-x.md'), not an absolute path. Post-migration,
    `paths.memory_dir()` redirects to projects/<slug>/memory/, so existing
    FTS rows resolve correctly without any rebuild — `memory_path(name) =
    new_dir / name` lands on the copied file.

    The v1 index.db remains at ~/.mnemosyne/index.db and is shared by all
    projects in Plan A. Per-project .fts.db split is v2.0-alpha scope.
    """
    return


def run_if_needed() -> Result:
    """Idempotent migration entry point."""
    marker = paths.migration_marker()
    if marker.exists():
        return Result(status="already_migrated")

    v1_store = _detect_v1_store()
    if v1_store is None:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"status": "no_v1", "ts": _now_iso()}))
        events.emit("migration_completed", entries=0, status="no_v1")
        return Result(status="no_v1")

    s = slug.project_slug()
    target = layers.project_memory_dir(s)
    target.parent.mkdir(parents=True, exist_ok=True)

    n = _copy_tree(v1_store, target)
    _rebuild_fts(target.parent)

    backup_name = f".v1_backup_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    backup = paths.root() / backup_name
    os.replace(v1_store, backup)

    record = {
        "status": "migrated",
        "ts": _now_iso(),
        "entries": n,
        "to": str(target),
        "from": str(v1_store),
        "backup": str(backup),
        "slug": s,
    }
    marker.write_text(json.dumps(record))
    events.emit("migration_completed", entries=n, slug=s, backup=backup_name)

    return Result(status="migrated", entries=n, target=str(target), backup=str(backup))
