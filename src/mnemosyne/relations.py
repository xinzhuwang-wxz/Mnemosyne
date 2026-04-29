"""Bidirectional relation graph for Mnemosyne memories.

Tracks typed, timestamped relations between memory IDs in both SQLite
(authoritative) and per-directory ``.relations.json`` sidecar files.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pydantic

from . import _db

# ──────────────────────────────────────────────────────────────────────
# Schema
# ──────────────────────────────────────────────────────────────────────

RELATIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS relations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    rel_type TEXT NOT NULL DEFAULT 'related_to',
    reason TEXT DEFAULT '',
    resource_uri TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(source_id, target_id, rel_type)
);

CREATE INDEX IF NOT EXISTS idx_relations_source ON relations(source_id);
CREATE INDEX IF NOT EXISTS idx_relations_target ON relations(target_id);
CREATE INDEX IF NOT EXISTS idx_relations_type ON relations(rel_type);
CREATE INDEX IF NOT EXISTS idx_relations_resource ON relations(resource_uri);
"""


def _ensure_schema(conn) -> None:
    """Create the relations table and indexes if they don't exist."""
    conn.executescript(RELATIONS_SCHEMA)


_lock = threading.Lock()
_schema_ensured: set = set()  # track which db paths are initialized


def _get_conn(read_only: bool = False):
    """Return a connection with the relations schema guaranteed.

    Returns ``None`` if the database doesn't exist yet and *read_only* is ``True``.
    """
    import sqlite3 as _sqlite3

    if read_only:
        try:
            conn = _db.get_connection(read_only=True)
        except _sqlite3.OperationalError:
            return None
    else:
        conn = _db.get_connection(read_only=False)

    if not read_only and conn is not None:
        db_key = _db.get_config().resolved_db_path
        with _lock:
            if db_key not in _schema_ensured:
                _ensure_schema(conn)
                _schema_ensured.add(db_key)
    return conn


# ──────────────────────────────────────────────────────────────────────
# Data model
# ──────────────────────────────────────────────────────────────────────


class Relation(pydantic.BaseModel):
    """A directed, typed relation between two memories."""

    source_id: str
    """ID of the memory that is the source of this relation."""

    target_id: str
    """ID of the memory that is the target of this relation."""

    rel_type: str = "related_to"
    """Type of relation (e.g. ``"references"``, ``"extends"``, ``"contradicts"``)."""

    reason: str = ""
    """Human-readable explanation of why this relation exists."""

    resource_uri: str = ""
    """Optional resource URI associated with this relation (e.g. a file path)."""

    created_at: str = ""
    """ISO-8601 timestamp when the relation was created."""

    model_config = pydantic.ConfigDict(
        json_schema_extra={
            "example": {
                "source_id": "mem_abc123",
                "target_id": "mem_def456",
                "rel_type": "references",
                "reason": "Memory def456 is cited in abc123.",
                "resource_uri": "",
                "created_at": "2026-04-29T17:30:00+00:00",
            }
        }
    )


# ──────────────────────────────────────────────────────────────────────
# JSON sidecar helpers
# ──────────────────────────────────────────────────────────────────────


def _relations_json_path(store_root: Path) -> Path:
    """Path to the ``.relations.json`` sidecar file in *store_root*."""
    return store_root / ".relations.json"


def _load_json_sidecar(store_root: Path) -> dict:
    """Load the JSON sidecar file, returning an empty dict if missing/corrupt."""
    path = _relations_json_path(store_root)
    if not path.exists():
        return {}
    try:
        with open(path, "r") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return {}


def _save_json_sidecar(store_root: Path, data: dict) -> None:
    """Atomically write the JSON sidecar file."""
    path = _relations_json_path(store_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w") as fh:
        json.dump(data, fh, indent=2, default=str)
    tmp.replace(path)


def _sync_json_for_memory(
    conn, store_root: Path, memory_id: str
) -> None:
    """Rebuild the JSON sidecar entry for a single *memory_id* from SQLite."""
    data = _load_json_sidecar(store_root)

    rows = conn.execute(
        """SELECT source_id, target_id, rel_type, reason, resource_uri, created_at
           FROM relations WHERE source_id = ? OR target_id = ?""",
        (memory_id, memory_id),
    ).fetchall()

    serialized = []
    for row in rows:
        serialized.append(
            {
                "source_id": row["source_id"],
                "target_id": row["target_id"],
                "rel_type": row["rel_type"],
                "reason": row["reason"],
                "resource_uri": row["resource_uri"],
                "created_at": row["created_at"],
            }
        )

    data[memory_id] = serialized
    _save_json_sidecar(store_root, data)


def _sync_full_json(conn, store_root: Path) -> None:
    """Rebuild the entire JSON sidecar from the relations table."""
    rows = conn.execute(
        """SELECT source_id, target_id, rel_type, reason, resource_uri, created_at
           FROM relations ORDER BY created_at"""
    ).fetchall()

    data: dict[str, list[dict]] = {}
    for row in rows:
        entry = {
            "source_id": row["source_id"],
            "target_id": row["target_id"],
            "rel_type": row["rel_type"],
            "reason": row["reason"],
            "resource_uri": row["resource_uri"],
            "created_at": row["created_at"],
        }
        data.setdefault(row["source_id"], []).append(entry)
        data.setdefault(row["target_id"], []).append(entry)

    _save_json_sidecar(store_root, data)


# ──────────────────────────────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────────────────────────────


def add_relation(
    source_id: str,
    target_id: str,
    rel_type: str = "related_to",
    reason: str = "",
    *,
    resource_uri: str = "",
) -> Relation:
    """Create a typed relation between two memories.

    The relation is stored in the SQLite ``relations`` table and synced to
    the ``.relations.json`` sidecar file in the store root.

    Parameters
    ----------
    source_id:
        ID of the source memory.
    target_id:
        ID of the target memory.
    rel_type:
        Relation type label (e.g. ``"references"``, ``"extends"``).
    reason:
        Human-readable explanation.
    resource_uri:
        Optional resource URI associated with the relation.

    Returns
    -------
    Relation
        The newly created relation.
    """
    now = datetime.now(timezone.utc).isoformat()
    conn = _get_conn(read_only=False)
    cfg = _db.get_config()
    store_root = cfg.store_root

    try:
        conn.execute(
            """INSERT OR REPLACE INTO relations
               (source_id, target_id, rel_type, reason, resource_uri, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (source_id, target_id, rel_type, reason, resource_uri, now),
        )
        conn.commit()

        # Sync to JSON sidecar for both involved memories
        _sync_json_for_memory(conn, store_root, source_id)
        if target_id != source_id:
            _sync_json_for_memory(conn, store_root, target_id)
    finally:
        conn.close()

    return Relation(
        source_id=source_id,
        target_id=target_id,
        rel_type=rel_type,
        reason=reason,
        resource_uri=resource_uri,
        created_at=now,
    )


def get_relations(
    memory_id: str,
    *,
    direction: str = "both",
) -> list[Relation]:
    """Retrieve all relations involving *memory_id*.

    Parameters
    ----------
    memory_id:
        The memory ID to look up.
    direction:
        | ``"outgoing"`` — relations where *memory_id* is the **source**.
        | ``"incoming"`` — relations where *memory_id* is the **target**.
        | ``"both"`` — both directions (default).

    Returns
    -------
    list[Relation]
    """
    if direction not in ("outgoing", "incoming", "both"):
        raise ValueError(
            f"Invalid direction {direction!r}. "
            f"Use 'outgoing', 'incoming', or 'both'."
        )

    conn = _get_conn(read_only=True)
    if conn is None:
        return []
    try:
        if direction == "outgoing":
            rows = conn.execute(
                """SELECT source_id, target_id, rel_type, reason, resource_uri, created_at
                   FROM relations WHERE source_id = ? ORDER BY created_at""",
                (memory_id,),
            ).fetchall()
        elif direction == "incoming":
            rows = conn.execute(
                """SELECT source_id, target_id, rel_type, reason, resource_uri, created_at
                   FROM relations WHERE target_id = ? ORDER BY created_at""",
                (memory_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT source_id, target_id, rel_type, reason, resource_uri, created_at
                   FROM relations WHERE source_id = ? OR target_id = ?
                   ORDER BY created_at""",
                (memory_id, memory_id),
            ).fetchall()

        return [
            Relation(
                source_id=row["source_id"],
                target_id=row["target_id"],
                rel_type=row["rel_type"],
                reason=row["reason"] or "",
                resource_uri=row["resource_uri"] or "",
                created_at=row["created_at"],
            )
            for row in rows
        ]
    finally:
        conn.close()


def get_related(
    memory_id: str,
    *,
    rel_type: Optional[str] = None,
) -> list[str]:
    """Return the IDs of all memories related to *memory_id*.

    Parameters
    ----------
    memory_id:
        The memory ID whose neighbors to find.
    rel_type:
        If given, only return relations of this type.

    Returns
    -------
    list[str]
        Unique memory IDs that are related (deduplicated).
    """
    conn = _get_conn(read_only=True)
    if conn is None:
        return []
    try:
        if rel_type is not None:
            rows = conn.execute(
                """SELECT source_id, target_id FROM relations
                   WHERE (source_id = ? OR target_id = ?) AND rel_type = ?""",
                (memory_id, memory_id, rel_type),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT source_id, target_id FROM relations
                   WHERE source_id = ? OR target_id = ?""",
                (memory_id, memory_id),
            ).fetchall()

        ids: set[str] = set()
        for row in rows:
            if row["source_id"] != memory_id:
                ids.add(row["source_id"])
            if row["target_id"] != memory_id:
                ids.add(row["target_id"])
        return sorted(ids)
    finally:
        conn.close()


def expand(memory_id: str, *, depth: int = 1, rel_type: Optional[str] = None) -> list[str]:
    """Return memory ids reachable from *memory_id* within *depth* hops.

    BFS over the relation graph with cycle detection.  Excludes the
    starting *memory_id* itself.
    """
    if depth < 1:
        return []
    seen: set[str] = {memory_id}
    frontier: set[str] = {memory_id}
    for _ in range(depth):
        next_frontier: set[str] = set()
        for node in frontier:
            for neighbor in get_related(node, rel_type=rel_type):
                if neighbor not in seen:
                    seen.add(neighbor)
                    next_frontier.add(neighbor)
        frontier = next_frontier
        if not frontier:
            break
    seen.discard(memory_id)
    return sorted(seen)


def find_by_resource(resource_uri: str) -> list[Relation]:
    """Find all relations associated with a given resource URI.

    Parameters
    ----------
    resource_uri:
        The resource URI to search for (exact match).

    Returns
    -------
    list[Relation]
    """
    conn = _get_conn(read_only=True)
    if conn is None:
        return []
    try:
        rows = conn.execute(
            """SELECT source_id, target_id, rel_type, reason, resource_uri, created_at
               FROM relations WHERE resource_uri = ? ORDER BY created_at""",
            (resource_uri,),
        ).fetchall()

        return [
            Relation(
                source_id=row["source_id"],
                target_id=row["target_id"],
                rel_type=row["rel_type"],
                reason=row["reason"] or "",
                resource_uri=row["resource_uri"] or "",
                created_at=row["created_at"],
            )
            for row in rows
        ]
    finally:
        conn.close()


def delete_relation(
    source_id: str,
    target_id: str,
    *,
    rel_type: Optional[str] = None,
) -> int:
    """Delete relations between *source_id* and *target_id*.

    Parameters
    ----------
    source_id:
        Source memory ID.
    target_id:
        Target memory ID.
    rel_type:
        If given, only delete relations of this type.  Otherwise delete all
        relation types between the two memories.

    Returns
    -------
    int
        Number of rows deleted.
    """
    conn = _get_conn(read_only=False)
    cfg = _db.get_config()
    store_root = cfg.store_root

    try:
        if rel_type is not None:
            cursor = conn.execute(
                "DELETE FROM relations WHERE source_id = ? AND target_id = ? AND rel_type = ?",
                (source_id, target_id, rel_type),
            )
        else:
            cursor = conn.execute(
                "DELETE FROM relations WHERE source_id = ? AND target_id = ?",
                (source_id, target_id),
            )
        deleted = cursor.rowcount
        conn.commit()

        if deleted:
            _sync_json_for_memory(conn, store_root, source_id)
            if target_id != source_id:
                _sync_json_for_memory(conn, store_root, target_id)
    finally:
        conn.close()

    return deleted
