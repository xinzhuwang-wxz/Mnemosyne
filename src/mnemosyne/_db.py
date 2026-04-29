"""Shared SQLite connection management for Mnemosyne modules.

All storage modules (hotness, relations, etc.) use this to get a connection
to the same database file at ``<store_root>/.mnemosyne.db``.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Optional

import pydantic


class StoreConfig(pydantic.BaseModel):
    """Configuration for the Mnemosyne memory store."""

    store_root: Path = Path(".mnemosyne")
    """Root directory for all memory files and metadata."""

    db_path: Optional[Path] = None
    """Explicit path to the SQLite database.  Defaults to ``store_root / ".mnemosyne.db"``."""

    @property
    def resolved_db_path(self) -> Path:
        if self.db_path is not None:
            return self.db_path
        return self.store_root / ".mnemosyne.db"


# Module-level config – set once before using any module.
_config: Optional[StoreConfig] = None
_lock = threading.Lock()


def configure(config: StoreConfig) -> None:
    """Set the global store configuration.

    Call this once at startup before using :mod:`hotness` or :mod:`relations`.
    """
    global _config
    with _lock:
        _config = config


def get_config() -> StoreConfig:
    """Return the current store configuration, raising if not configured."""
    if _config is None:
        raise RuntimeError(
            "Mnemosyne store not configured. Call mnemosyne._db.configure() first."
        )
    return _config


def get_connection(*, read_only: bool = False) -> sqlite3.Connection:
    """Return a thread-local SQLite connection to the Mnemosyne database.

    Parameters
    ----------
    read_only:
        If ``True``, open the database in read-only mode (useful for queries
        that must not trigger WAL checkpoints).
    """
    cfg = get_config()
    cfg.resolved_db_path.parent.mkdir(parents=True, exist_ok=True)
    uri = f"file:{cfg.resolved_db_path}?mode=ro" if read_only else str(cfg.resolved_db_path)
    conn = sqlite3.connect(uri, uri=read_only)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn
