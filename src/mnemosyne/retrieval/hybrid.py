"""Hybrid retriever combining BM25, vector, recency, and hotness.

The :class:`HybridRetriever` is the primary entry point for memory retrieval.
It orchestrates multiple strategies and fuses their results with weighted
score combination.

Strategies
----------
``bm25``
    Pure keyword search via SQLite FTS5.
``vector``
    Semantic similarity via TF-IDF cosine similarity.
``hybrid``
    BM25 + vector + hotness, combined with configurable weights.
``recent``
    Most-recently-indexed entries, filtered by prefix if desired.
"""

from __future__ import annotations

import sqlite3
import time
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from mnemosyne.hotness import compute_hotness
from mnemosyne.retrieval.models import RetrievalResult, ScoreBreakdown, ScoredEntry
from mnemosyne.retrieval.vector import SimpleVectorIndex, _NUMPY_AVAILABLE
from mnemosyne.store.fts import search as fts_search

# ---------------------------------------------------------------------------
# Token budget fill
# ---------------------------------------------------------------------------


def _budget_fill(results: list[ScoredEntry], max_tokens: int) -> list[ScoredEntry]:
    """Greedy fill: top hits get L1; descend to L0 when budget tight."""
    import tiktoken
    from .. import tiers
    enc = tiktoken.get_encoding("cl100k_base")
    used = 0
    out: list[ScoredEntry] = []
    for entry in results:
        l1 = tiers.get_l1(entry.id, entry.content or "")
        l1_cost = len(enc.encode(l1))
        if used + l1_cost <= max_tokens:
            entry.content = l1
            entry.tier_used = "L1"
            used += l1_cost
            out.append(entry)
            continue
        l0 = tiers.get_l0(entry.id, entry.content or "")
        l0_cost = len(enc.encode(l0))
        if used + l0_cost <= max_tokens:
            entry.content = l0
            entry.tier_used = "L0"
            used += l0_cost
            out.append(entry)
            continue
        break
    return out


# ---------------------------------------------------------------------------
# Score normalisation
# ---------------------------------------------------------------------------


def _normalize_scores(
    entries: list[ScoredEntry], attr: str
) -> list[ScoredEntry]:
    """Min-max normalise a score attribute across entries in-place.

    Returns the same list (mutated).
    """
    if not entries:
        return entries

    values = [getattr(e.scores, attr) for e in entries]
    min_val = min(values)
    max_val = max(values)

    if max_val == min_val:
        # All equal — set to 0.5 (neutral) or keep as-is
        return entries

    for entry in entries:
        raw = getattr(entry.scores, attr)
        normalized = (raw - min_val) / (max_val - min_val)
        setattr(entry.scores, attr, normalized)

    return entries


# ---------------------------------------------------------------------------
# HybridRetriever
# ---------------------------------------------------------------------------


# Default weights for hybrid combination
DEFAULT_WEIGHTS = {
    "bm25": 0.4,
    "vector": 0.3,
    "hotness": 0.3,
}


class HybridRetriever:
    """Combined multi-strategy retriever for Mnemosyne.

    Parameters
    ----------
    db_path:
        Path to the SQLite database with FTS5 index and access_log.
    vector_index:
        Pre-built :class:`SimpleVectorIndex`.  If *None* and strategy
        ``vector`` or ``hybrid`` is used, vector search is skipped.
    weights:
        Dict of ``{"bm25": float, "vector": float, "hotness": float}``
        controlling the weighted combination in hybrid mode.
    hotness_half_life_days:
        Recency half-life for hotness scoring (default 30 days).
    """

    def __init__(
        self,
        db_path: str | Path,
        vector_index: Optional[SimpleVectorIndex] = None,
        weights: Optional[dict[str, float]] = None,
        hotness_half_life_days: float = 30.0,
    ) -> None:
        self._db_path = str(db_path)
        self._vector_index = vector_index
        self._weights = weights or DEFAULT_WEIGHTS
        self._hotness_half_life = hotness_half_life_days

    # ------------------------------------------------------------------
    # Database helper
    # ------------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    # ------------------------------------------------------------------
    # Main search entry point
    # ------------------------------------------------------------------

    def search(
        self,
        query: str,
        strategy: str = "hybrid",
        top_k: int = 10,
        path_filter: Optional[str] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
        context=None,
        expand_relations: int = 0,
        max_tokens: Optional[int] = None,
    ) -> RetrievalResult:
        """Execute a retrieval operation using the specified strategy.

        Parameters
        ----------
        query:
            Natural-language search query.
        strategy:
            One of ``"bm25"``, ``"vector"``, ``"hybrid"``, ``"recent"``.
        top_k:
            Maximum number of results.
        path_filter:
            Optional ``LIKE`` pattern for path filtering.
        since:
            ISO-8601 timestamp lower bound.
        until:
            ISO-8601 timestamp upper bound.

        Returns
        -------
        RetrievalResult
            Ranked results with score breakdowns.
        """
        t0 = time.perf_counter()

        strategy = strategy.lower()
        if strategy == "bm25":
            results = self._search_bm25(query, top_k, path_filter, since, until)
        elif strategy == "vector":
            results = self._search_vector(query, top_k)
        elif strategy == "hybrid":
            results = self._search_hybrid(query, top_k, path_filter, since, until)
        elif strategy == "recent":
            results = self._search_recent(query, top_k, path_filter, since, until)
        else:
            raise ValueError(
                f"Unknown strategy: {strategy!r}. "
                f"Expected one of: bm25, vector, hybrid, recent"
            )

        # Re-rank: assign final rank positions
        for i, entry in enumerate(results, start=1):
            entry.rank = i
            # Compute combined score from breakdown
            entry.scores.combined = (
                entry.scores.bm25 * self._weights.get("bm25", 0.4)
                + entry.scores.vector * self._weights.get("vector", 0.3)
                + entry.scores.hotness * self._weights.get("hotness", 0.3)
            )

        # Sort by combined score descending
        results.sort(key=lambda e: e.scores.combined, reverse=True)

        # Re-rank after sort
        for i, entry in enumerate(results, start=1):
            entry.rank = i

        # Relation expansion
        if expand_relations > 0:
            from .. import relations as _rel
            decay = self._weights.get("relation_decay", 0.7)
            primary_ids = {e.id for e in results}
            neighbor_entries: list[ScoredEntry] = []
            conn = self._connect()  # must open own connection
            try:
                for primary in list(results):  # snapshot before mutation
                    neighbors = _rel.expand(primary.id, depth=expand_relations)
                    for nid in neighbors:
                        if nid in primary_ids:
                            continue
                        primary_ids.add(nid)
                        row = conn.execute(
                            "SELECT id, path, content, timestamp, source, confidence"
                            " FROM entries WHERE id = ?",
                            (nid,),
                        ).fetchone()
                        if not row:
                            continue
                        penalty = decay ** expand_relations
                        neighbor = ScoredEntry(
                            id=row["id"],
                            path=row["path"],
                            content=row["content"] or "",
                            timestamp=row["timestamp"],
                            scores=ScoreBreakdown(combined=primary.scores.combined * penalty),
                            rank=0,
                            source=row["source"] if "source" in row.keys() else "manual",
                            confidence=row["confidence"] if "confidence" in row.keys() else 1.0,
                        )
                        neighbor_entries.append(neighbor)
            finally:
                conn.close()
            for n in neighbor_entries:
                results.append(n)
            for i, e in enumerate(results, start=1):
                e.rank = i

        if max_tokens is not None and max_tokens > 0:
            results = _budget_fill(results, max_tokens)

        latency_ms = (time.perf_counter() - t0) * 1000

        result = RetrievalResult(
            query=query,
            results=results[:top_k],
            strategy=strategy,
            latency_ms=latency_ms,
        )

        if context is not None and hasattr(result, 'metadata'):
            result.metadata["search_context"] = {
                k: v for k, v in vars(context).items() if v is not None
            }

        return result

    # ------------------------------------------------------------------
    # Individual strategies
    # ------------------------------------------------------------------

    def _search_bm25(
        self,
        query: str,
        top_k: int,
        path_filter: Optional[str],
        since: Optional[str],
        until: Optional[str],
    ) -> list[ScoredEntry]:
        """Pure BM25 keyword search via the store FTS5 ``entries`` table."""
        conn = self._connect()
        try:
            path_patterns: Optional[list[str]] = None
            if path_filter is not None:
                # Convert LIKE wildcards (% → *, _ → ?) for GLOB
                path_patterns = [path_filter.replace("%", "*").replace("_", "?")]
            hits = fts_search(
                conn,
                query=query,
                path_patterns=path_patterns,
                since=since,
                until=until,
                top_k=top_k,
            )
            results: list[ScoredEntry] = []
            for rank, hit in enumerate(hits, start=1):
                results.append(
                    ScoredEntry(
                        id=hit.id,
                        path=hit.path,
                        content=hit.content,
                        timestamp=hit.timestamp,
                        scores=ScoreBreakdown(bm25=float(hit.rank)),
                        rank=rank,
                    )
                )
            return results
        finally:
            conn.close()

    def _search_vector(self, query: str, top_k: int) -> list[ScoredEntry]:
        """Vector-only search."""
        if self._vector_index is None:
            return []

        # Use the index's search_text (TF-IDF based)
        conn = self._connect()
        try:
            hits = self._vector_index.search_text(query, top_k=top_k)
            results: list[ScoredEntry] = []
            for rank, (doc_id, sim) in enumerate(hits, start=1):
                # Look up path and content from the database
                row = conn.execute(
                    "SELECT id, path, content, timestamp FROM entries WHERE id = ?",
                    (doc_id,),
                ).fetchone()
                if row:
                    results.append(
                        ScoredEntry(
                            id=row["id"],
                            path=row["path"],
                            content=row["content"] or "",
                            timestamp=row["timestamp"],
                            scores=ScoreBreakdown(vector=sim),
                        )
                    )
                else:
                    results.append(
                        ScoredEntry(
                            id=doc_id,
                            path="",
                            content="",
                            scores=ScoreBreakdown(vector=sim),
                            rank=rank,
                        )
                    )
            return results
        finally:
            conn.close()

    def _search_recent(
        self,
        query: str,  # kept for interface consistency, not used
        top_k: int,
        path_filter: Optional[str],
        since: Optional[str],
        until: Optional[str],
    ) -> list[ScoredEntry]:
        """Most-recent entries (with optional filters)."""
        conn = self._connect()
        try:
            return self._query_recent(
                conn, limit=top_k, path_filter=path_filter, since=since, until=until
            )
        finally:
            conn.close()

    def _search_hybrid(
        self,
        query: str,
        top_k: int,
        path_filter: Optional[str],
        since: Optional[str],
        until: Optional[str],
    ) -> list[ScoredEntry]:
        """Fused hybrid search: BM25 + vector + hotness."""
        bm25_results: list[ScoredEntry] = []
        vector_results: list[ScoredEntry] = []

        # Run BM25 and vector in parallel
        with ThreadPoolExecutor(max_workers=2) as executor:
            bm25_future: Future[list[ScoredEntry]] = executor.submit(
                self._search_bm25, query, top_k * 3, path_filter, since, until
            )

            vector_future: Optional[Future[list[ScoredEntry]]] = None
            if self._vector_index is not None:
                vector_future = executor.submit(
                    self._search_vector, query, top_k * 3
                )

            bm25_results = bm25_future.result()

            if vector_future is not None:
                vector_results = vector_future.result()

        # Merge by memory ID
        merged: dict[str, ScoredEntry] = {}

        for entry in bm25_results:
            merged[entry.id] = entry

        for entry in vector_results:
            if entry.id in merged:
                merged[entry.id].scores.vector = entry.scores.vector
            else:
                merged[entry.id] = entry

        merged_list = list(merged.values())

        # Normalise scores across the merged set
        _normalize_scores(merged_list, "bm25")
        _normalize_scores(merged_list, "vector")

        # Compute hotness scores using the canonical hotness module
        conn = self._connect()
        try:
            ids = [e.id for e in merged_list]
            if ids:
                placeholders = ",".join("?" * len(ids))
                rows = conn.execute(
                    f"SELECT memory_id, access_count, last_access FROM access_log "
                    f"WHERE memory_id IN ({placeholders})",
                    ids,
                ).fetchall()
                lookup: dict[str, tuple[int, str]] = {
                    r["memory_id"]: (r["access_count"], r["last_access"])
                    for r in rows
                }
                for entry in merged_list:
                    info = lookup.get(entry.id)
                    if info is not None:
                        entry.scores.hotness = compute_hotness(
                            info[0], info[1], half_life_days=self._hotness_half_life
                        )
                    else:
                        entry.scores.hotness = 0.0
            else:
                for entry in merged_list:
                    entry.scores.hotness = 0.0
        finally:
            conn.close()

        # Normalise hotness too
        _normalize_scores(merged_list, "hotness")

        # Compute combined score
        w_bm25 = self._weights.get("bm25", 0.4)
        w_vector = self._weights.get("vector", 0.3)
        w_hotness = self._weights.get("hotness", 0.3)

        for entry in merged_list:
            entry.scores.combined = (
                entry.scores.bm25 * w_bm25
                + entry.scores.vector * w_vector
                + entry.scores.hotness * w_hotness
            )

        # Sort and rank
        merged_list.sort(key=lambda e: e.scores.combined, reverse=True)
        return merged_list[:top_k]

    # ------------------------------------------------------------------
    # recall_recent
    # ------------------------------------------------------------------

    def recall_recent(
        self,
        limit: int = 20,
        prefix_filter: Optional[str] = None,
    ) -> RetrievalResult:
        """Return the most recently indexed memory entries.

        Parameters
        ----------
        limit:
            Maximum number of entries to return.
        prefix_filter:
            Optional prefix to filter by (e.g. ``"user"`` for ``user-*``
            files).  Supports multiple prefixes separated by commas.

        Returns
        -------
        RetrievalResult
        """
        t0 = time.perf_counter()

        prefixes: Optional[list[str]] = None
        if prefix_filter:
            prefixes = [p.strip() for p in prefix_filter.split(",") if p.strip()]

        conn = self._connect()
        try:
            entries = self._query_recent(
                conn, limit=limit, prefix_list=prefixes
            )
        finally:
            conn.close()

        for i, entry in enumerate(entries, start=1):
            entry.rank = i
            entry.scores.combined = 1.0  # recent results are equally valid

        latency_ms = (time.perf_counter() - t0) * 1000

        return RetrievalResult(
            query="",
            results=entries,
            strategy="recent",
            latency_ms=latency_ms,
        )

    def _query_recent(
        self,
        conn: sqlite3.Connection,
        limit: int,
        path_filter: Optional[str] = None,
        prefix_list: Optional[list[str]] = None,
        since: Optional[str] = None,
        until: Optional[str] = None,
    ) -> list[ScoredEntry]:
        """Internal: query the entries table for recent entries."""
        clauses: list[str] = ["superseded = 0"]
        params: list[str | int] = []

        if path_filter:
            clauses.append("path LIKE ?")
            params.append(path_filter)

        if prefix_list:
            placeholders = ",".join("?" * len(prefix_list))
            clauses.append(f"prefix IN ({placeholders})")
            params.extend(prefix_list)

        if since:
            clauses.append("timestamp >= ?")
            params.append(since)

        if until:
            clauses.append("timestamp <= ?")
            params.append(until)

        where = " AND ".join(clauses)
        params.append(limit)

        rows = conn.execute(
            f"SELECT id, path, prefix, content, timestamp "
            f"FROM entries WHERE {where} "
            f"ORDER BY timestamp DESC LIMIT ?",
            params,
        ).fetchall()

        results: list[ScoredEntry] = []
        for rank, row in enumerate(rows, start=1):
            results.append(
                ScoredEntry(
                    id=row["id"],
                    path=row["path"],
                    content=row["content"] or "",
                    timestamp=row["timestamp"],
                    scores=ScoreBreakdown(),
                    rank=rank,
                )
            )
        return results

    # ------------------------------------------------------------------
    # recall_by_path
    # ------------------------------------------------------------------

    def recall_by_path(
        self,
        path: str,
        tail_n: int = 10,
    ) -> RetrievalResult:
        """Return the most recent entries for a specific file path prefix.

        Useful for recalling the last *N* entries from a particular memory
        file (e.g. ``"user-profile.md"``).

        Parameters
        ----------
        path:
            File path or ``LIKE`` pattern (e.g. ``"user-profile.md"`` or
            ``"user-%"`` to match all user files).
        tail_n:
            Number of most recent entries to return.

        Returns
        -------
        RetrievalResult
        """
        t0 = time.perf_counter()

        conn = self._connect()
        try:
            entries = self._query_recent(
                conn, limit=tail_n, path_filter=path
            )
        finally:
            conn.close()

        for i, entry in enumerate(entries, start=1):
            entry.rank = i
            entry.scores.combined = 1.0

        latency_ms = (time.perf_counter() - t0) * 1000

        return RetrievalResult(
            query=f"path:{path}",
            results=entries,
            strategy="recent",
            latency_ms=latency_ms,
        )

    # ------------------------------------------------------------------
    # Convenience: track access after retrieval
    # ------------------------------------------------------------------

    def track_access(self, memory_id: str) -> None:
        """Record an access for hotness tracking.

        Call this after a memory entry is retrieved and presented to the user
        or agent, so future searches can boost frequently/recently accessed
        entries.
        """
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO access_log(memory_id, access_count, first_access, last_access) "
                "VALUES (?, 1, ?, ?) "
                "ON CONFLICT(memory_id) DO UPDATE SET "
                "access_count = access_count + 1, last_access = ?",
                (memory_id, now, now, now),
            )
        finally:
            conn.close()

    def track_access_batch(self, memory_ids: list[str]) -> None:
        """Record access for multiple memory IDs at once."""
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        conn = self._connect()
        try:
            conn.execute("BEGIN")
            for mid in memory_ids:
                conn.execute(
                    "INSERT INTO access_log(memory_id, access_count, first_access, last_access) "
                    "VALUES (?, 1, ?, ?) "
                    "ON CONFLICT(memory_id) DO UPDATE SET "
                    "access_count = access_count + 1, last_access = ?",
                    (mid, now, now, now),
                )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
