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
