"""Single source of truth for on-disk locations under ~/.mnemosyne/.

Override root via MNEMOSYNE_ROOT env var.
"""

from __future__ import annotations

import os
from pathlib import Path


def root() -> Path:
    override = os.environ.get("MNEMOSYNE_ROOT")
    if override:
        return Path(override).expanduser().resolve()
    return Path.home() / ".mnemosyne"


def memory_dir() -> Path:
    """v1: ~/.mnemosyne/memory.
    v2 (post-migration): redirects to ~/.mnemosyne/projects/<auto-slug>/memory.

    Resolution is checked on every call (cheap stat). If migration has not
    run, returns legacy path so v1 tests stay green pre-migration.
    """
    marker = migration_marker()
    if marker.exists():
        try:
            from . import layers, slug as slug_mod  # local import; paths is foundation
            import json as _json
            data = _json.loads(marker.read_text())
            if data.get("status") == "migrated":
                s = data.get("slug") or slug_mod.project_slug()
                return layers.project_memory_dir(s)
        except (OSError, ValueError):
            pass
    return root() / "memory"


def index_db() -> Path:
    return root() / "index.db"


def config_file() -> Path:
    return root() / "config.toml"


def events_path() -> Path:
    return root() / ".events.jsonl"


def migration_marker() -> Path:
    return root() / ".migrated_v1"


def ensure_dirs() -> None:
    for d in (root(), memory_dir()):
        d.mkdir(parents=True, exist_ok=True)
