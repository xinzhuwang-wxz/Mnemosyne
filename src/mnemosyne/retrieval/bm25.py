"""BM25 FTS5 keyword search.

Uses SQLite FTS5 full-text search with BM25 scoring.  Designed to work with
the store layer (``store/fts.py``) but can operate standalone against any
SQLite database that has a ``memories_fts`` virtual table.

Query sanitisation
    FTS5 treats certain characters as operators.  This module strips them
    and quotes individual tokens so literal search works as expected.
"""

from __future__ import annotations

import re
import sqlite3
import time
from pathlib import Path
from typing import Optional

from mnemosyne.retrieval.models import ScoreBreakdown, ScoredEntry

# ---------------------------------------------------------------------------
# FTS5 query helpers
# ---------------------------------------------------------------------------

_FTS5_SPECIAL = re.compile(r'[^\w\s@_-]')


def sanitize_fts5_query(raw: str) -> str:
    """Remove FTS5 operator characters and quote each token.

    Parameters
    ----------
    raw:
        Raw user query string (e.g. ``"hello world!"``).

    Returns
    -------
    str
        Safe FTS5 query like ``'"hello" "world"'``.
    """
    cleaned = _FTS5_SPECIAL.sub(" ", raw)
    tokens = cleaned.split()
    if not tokens:
        return '""'
    # Quote each token so FTS5 treats them as exact literals.
    quoted = " ".join(f'"{t}"' for t in tokens)
    return quoted


# ---------------------------------------------------------------------------
# BM25 searcher
# ---------------------------------------------------------------------------


class BM25Searcher:
    """BM25 search backed by an SQLite FTS5 virtual table.

    Parameters
    ----------
    db_path:
        Path to the SQLite database file.  The database must contain a
        ``memories_fts`` FTS5 virtual table with at least the columns
        ``(id, path, content, timestamp)``.
    """

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = str(db_path)

    # -- connection management -------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    # -- public API ------------------------------------------------------------
    def search(
        self,
        query: str,
        top_k: int = 10,
        path_filter: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
    ) -> list[ScoredEntry]:
        """Execute a BM25-ranked FTS5 keyword search.

        Parameters
        ----------
        query:
            Natural-language search query.
        top_k:
            Maximum number of results to return.
        path_filter:
            Optional ``LIKE`` pattern to restrict results to certain paths
            (e.g. ``"projects/%"``).
        since:
            ISO-8601 timestamp lower bound (inclusive).
        until:
            ISO-8601 timestamp upper bound (inclusive).

        Returns
        -------
        list[ScoredEntry]
            Results ranked by BM25 score (descending).
        """
        safe_query = sanitize_fts5_query(query)
        t0 = time.perf_counter()

        # Build WHERE clauses for filtering.
        extras = ["memories_fts MATCH ?"]
        params: list[str | int] = [safe_query]

        if path_filter is not None:
            extras.append("path LIKE ?")
            params.append(path_filter)

        if since is not None:
            extras.append("timestamp >= ?")
            params.append(since)

        if until is not None:
            extras.append("timestamp <= ?")
            params.append(until)

        where = " AND ".join(extras)

        sql = f"""
            SELECT
                id,
                path,
                content,
                timestamp,
                bm25(memories_fts) AS bm25_score
            FROM memories_fts
            WHERE {where}
            ORDER BY bm25_score
            LIMIT ?
        """
        params.append(top_k)

        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()

        results: list[ScoredEntry] = []
        for rank, row in enumerate(rows, start=1):
            results.append(
                ScoredEntry(
                    id=row["id"],
                    path=row["path"],
                    content=row["content"] or "",
                    timestamp=row["timestamp"],
                    scores=ScoreBreakdown(bm25=float(row["bm25_score"] or 0.0)),
                    rank=rank,
                )
            )

        self._last_latency = (time.perf_counter() - t0) * 1000
        return results

    @property
    def last_latency_ms(self) -> float:
        """Latency of the most recent ``search()`` call in milliseconds."""
        return getattr(self, "_last_latency", 0.0)


# ---------------------------------------------------------------------------
# Module-level convenience
# ---------------------------------------------------------------------------

_DEFAULT_DB = Path("mnemosyne.db")


def search_bm25(
    query: str,
    top_k: int = 10,
    path_filter: Optional[str] = None,
    since: Optional[str] = None,
    until: Optional[str] = None,
    *,
    db_path: str | Path | None = None,
) -> list[ScoredEntry]:
    """Convenience function — see :class:`BM25Searcher.search`."""
    searcher = BM25Searcher(db_path or _DEFAULT_DB)
    return searcher.search(
        query=query,
        top_k=top_k,
        path_filter=path_filter,
        since=since,
        until=until,
    )
