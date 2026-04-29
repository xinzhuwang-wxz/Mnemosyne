"""SQLite FTS5 index for BM25 search over memory entries.

Based on OpenChronicle's FTS5 design with additions:
- source column (chat/screen/manual)
- confidence column
- hotness_score column
- optimized indexes
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from .. import paths

SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS entries USING fts5(
    id UNINDEXED,
    path UNINDEXED,
    prefix UNINDEXED,
    timestamp UNINDEXED,
    tags,
    content,
    source UNINDEXED,
    confidence UNINDEXED,
    superseded UNINDEXED,
    tokenize = 'unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    prefix TEXT,
    description TEXT,
    tags TEXT,
    status TEXT,
    entry_count INTEGER,
    created TEXT,
    updated TEXT,
    needs_compact INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_files_status ON files(status);
CREATE INDEX IF NOT EXISTS idx_files_prefix ON files(prefix);

-- Access tracking for hotness scoring
CREATE TABLE IF NOT EXISTS access_log (
    memory_id TEXT PRIMARY KEY,
    access_count INTEGER DEFAULT 1,
    first_access TEXT NOT NULL,
    last_access TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_access_last ON access_log(last_access);
"""


@dataclass
class EntryHit:
    id: str
    path: str
    timestamp: str
    content: str
    rank: float
    source: str = "manual"
    confidence: float = 1.0


@dataclass
class FileRow:
    path: str
    prefix: str
    description: str
    tags: str
    status: str
    entry_count: int
    created: str
    updated: str
    needs_compact: int


import threading as _threading

_CONNECT_LOCKS: dict[str, _threading.Lock] = {}
_CONNECT_LOCKS_GUARD = _threading.Lock()


def _connect_lock(db_path: Path) -> _threading.Lock:
    key = str(db_path.resolve())
    with _CONNECT_LOCKS_GUARD:
        lock = _CONNECT_LOCKS.get(key)
        if lock is None:
            lock = _threading.Lock()
            _CONNECT_LOCKS[key] = lock
        return lock


def _schema_present(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name='entries' LIMIT 1"
    ).fetchone()
    return row is not None


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    """Open (and lazily initialize) the FTS5 index database.

    Heavy setup (``PRAGMA journal_mode=WAL`` + ``executescript(SCHEMA)``)
    runs only when the schema isn't already present. Concurrent connects
    to the same db are serialized by a per-path Python-level lock so the
    setup pragmas don't race — SQLite handles concurrent *usage* via WAL
    mode, but concurrent *PRAGMA-level* writes during connect can fail
    with ``database is locked`` even with a generous ``busy_timeout``.
    """
    db_path = db_path or paths.index_db()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect_lock(db_path):
        conn = sqlite3.connect(str(db_path), isolation_level=None, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000")
        if not _schema_present(conn):
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA wal_autocheckpoint=1000")
            conn.executescript(SCHEMA)
        return conn


# ─── files table ────────────────────────────────────────────────────────


def upsert_file(conn: sqlite3.Connection, row: FileRow) -> None:
    conn.execute(
        """INSERT INTO files(path, prefix, description, tags, status, entry_count,
                              created, updated, needs_compact)
           VALUES (:path, :prefix, :description, :tags, :status, :entry_count,
                   :created, :updated, :needs_compact)
           ON CONFLICT(path) DO UPDATE SET
               prefix=excluded.prefix, description=excluded.description,
               tags=excluded.tags, status=excluded.status,
               entry_count=excluded.entry_count, created=excluded.created,
               updated=excluded.updated, needs_compact=excluded.needs_compact""",
        row.__dict__,
    )


def get_file(conn: sqlite3.Connection, path: str) -> FileRow | None:
    r = conn.execute("SELECT * FROM files WHERE path=?", (path,)).fetchone()
    return _to_file_row(r) if r else None


def list_files(
    conn: sqlite3.Connection, *, include_dormant: bool = False, include_archived: bool = False
) -> list[FileRow]:
    statuses = ["active"]
    if include_dormant:
        statuses.append("dormant")
    if include_archived:
        statuses.append("archived")
    placeholders = ",".join("?" * len(statuses))
    rows = conn.execute(
        f"SELECT * FROM files WHERE status IN ({placeholders}) ORDER BY updated DESC",
        statuses,
    ).fetchall()
    return [_to_file_row(r) for r in rows]


def set_needs_compact(conn: sqlite3.Connection, path: str, value: bool) -> None:
    conn.execute("UPDATE files SET needs_compact=? WHERE path=?", (1 if value else 0, path))


def _to_file_row(r: sqlite3.Row) -> FileRow:
    return FileRow(
        path=r["path"],
        prefix=r["prefix"] or "",
        description=r["description"] or "",
        tags=r["tags"] or "",
        status=r["status"] or "active",
        entry_count=r["entry_count"] or 0,
        created=r["created"] or "",
        updated=r["updated"] or "",
        needs_compact=r["needs_compact"] or 0,
    )


# ─── entries (FTS5) ─────────────────────────────────────────────────────


def insert_entry(
    conn: sqlite3.Connection,
    *,
    id: str,
    path: str,
    prefix: str,
    timestamp: str,
    tags: str,
    content: str,
    source: str = "manual",
    confidence: float = 1.0,
    superseded: int = 0,
) -> None:
    conn.execute(
        """INSERT INTO entries(id, path, prefix, timestamp, tags, content,
                               source, confidence, superseded)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (id, path, prefix, timestamp, tags, content, source, confidence, superseded),
    )


def mark_superseded(conn: sqlite3.Connection, entry_id: str) -> None:
    conn.execute("UPDATE entries SET superseded=1 WHERE id=?", (entry_id,))


def delete_entries_for(conn: sqlite3.Connection, path: str) -> None:
    conn.execute("DELETE FROM entries WHERE path=?", (path,))


def delete_file_row(conn: sqlite3.Connection, path: str) -> None:
    conn.execute("DELETE FROM files WHERE path=?", (path,))


# ─── FTS5 search ────────────────────────────────────────────────────────

_FTS5_SPECIALS = set('":*()^+-')


def _safe_fts_query(query: str) -> str:
    tokens = []
    for raw in query.split():
        cleaned = "".join(c for c in raw if c not in _FTS5_SPECIALS)
        if cleaned:
            tokens.append(f'"{cleaned}"')
    return " ".join(tokens) if tokens else '""'


def search(
    conn: sqlite3.Connection,
    *,
    query: str,
    path_patterns: list[str] | None = None,
    since: str | None = None,
    until: str | None = None,
    top_k: int = 5,
    include_superseded: bool = False,
) -> list[EntryHit]:
    safe_query = _safe_fts_query(query)
    if not safe_query or safe_query == '""':
        return []
    clauses = ["entries MATCH ?"]
    args: list = [safe_query]
    if path_patterns:
        path_clauses = []
        for pat in path_patterns:
            path_clauses.append("path GLOB ?")
            args.append(pat)
        clauses.append("(" + " OR ".join(path_clauses) + ")")
    if since is not None:
        clauses.append("timestamp >= ?")
        args.append(since)
    if until is not None:
        clauses.append("timestamp <= ?")
        args.append(until)
    if not include_superseded:
        clauses.append("superseded = 0")

    sql = (
        "SELECT id, path, timestamp, content, source, confidence, bm25(entries) AS rank "
        "FROM entries WHERE " + " AND ".join(clauses) + " ORDER BY rank LIMIT ?"
    )
    args.append(top_k)
    rows = conn.execute(sql, args).fetchall()
    return [
        EntryHit(
            id=r["id"],
            path=r["path"],
            timestamp=r["timestamp"],
            content=r["content"],
            rank=r["rank"],
            source=r["source"] or "manual",
            confidence=r["confidence"] or 1.0,
        )
        for r in rows
    ]


def recent(
    conn: sqlite3.Connection,
    *,
    since: str | None = None,
    limit: int = 20,
    prefix_filter: list[str] | None = None,
    include_superseded: bool = False,
) -> list[EntryHit]:
    clauses = []
    args: list = []
    if since is not None:
        clauses.append("timestamp >= ?")
        args.append(since)
    if prefix_filter:
        placeholders = ",".join("?" * len(prefix_filter))
        clauses.append(f"prefix IN ({placeholders})")
        args.extend(prefix_filter)
    if not include_superseded:
        clauses.append("superseded = 0")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = (
        f"SELECT id, path, timestamp, content, source, confidence, 0.0 AS rank "
        f"FROM entries {where} ORDER BY timestamp DESC LIMIT ?"
    )
    args.append(limit)
    rows = conn.execute(sql, args).fetchall()
    return [
        EntryHit(
            id=r["id"],
            path=r["path"],
            timestamp=r["timestamp"],
            content=r["content"],
            rank=0.0,
            source=r["source"] or "manual",
            confidence=r["confidence"] or 1.0,
        )
        for r in rows
    ]


# ─── access log ─────────────────────────────────────────────────────────


def track_access(conn: sqlite3.Connection, memory_id: str) -> None:
    now = __import__("datetime").datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M")
    conn.execute(
        """INSERT INTO access_log(memory_id, access_count, first_access, last_access)
           VALUES (?, 1, ?, ?)
           ON CONFLICT(memory_id) DO UPDATE SET
               access_count = access_count + 1, last_access = ?""",
        (memory_id, now, now, now),
    )


def get_access_stats(conn: sqlite3.Connection, memory_id: str) -> dict | None:
    r = conn.execute("SELECT * FROM access_log WHERE memory_id=?", (memory_id,)).fetchone()
    return dict(r) if r else None
