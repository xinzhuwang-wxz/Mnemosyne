"""Memory lifecycle hotness scoring for Mnemosyne.

Computes a decay-weighted access-frequency score for each memory so that
frequently and recently accessed entries float to the top of results.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Optional, Sequence

from . import _db


def compute_hotness(
    access_count: int,
    last_access: str,
    *,
    half_life_days: float = 7.0,
) -> float:
    """Compute a hotness score from access statistics.

    The score combines two factors:

    * **Frequency factor** — ``sigmoid(log1p(access_count))``, which grows
      slowly for the first few accesses and asymptotically approaches 1.0.
    * **Recency factor** — ``exp(-ln(2) * days_since / half_life_days)``,
      an exponential decay that halves the score every *half_life_days*.

    Parameters
    ----------
    access_count:
        Total number of times the memory has been accessed.
    last_access:
        ISO-8601 datetime string of the most recent access
        (e.g. ``"2026-04-29T17:30"``).
    half_life_days:
        Number of days after which the recency factor drops to 0.5.

    Returns
    -------
    float
        Hotness score in the range (0.0, 1.0].
    """
    # Frequency factor — sigmoid of log1p so it grows sub-linearly
    freq = 1.0 / (1.0 + math.exp(-math.log1p(access_count)))

    # Recency factor — exponential decay
    try:
        last_dt = datetime.fromisoformat(last_access)
    except (ValueError, TypeError):
        last_dt = datetime.now(timezone.utc)
    now = datetime.now(timezone.utc)
    if last_dt.tzinfo is None:
        last_dt = last_dt.replace(tzinfo=timezone.utc)
    delta = now - last_dt
    days_since = max(delta.total_seconds() / 86400.0, 0.0)
    recency = math.exp(-math.log(2) * days_since / half_life_days)

    return freq * recency


def _open_or_none(read_only: bool = True):
    """Return a connection or ``None`` if the database doesn't exist yet."""
    import sqlite3
    try:
        return _db.get_connection(read_only=read_only)
    except sqlite3.OperationalError:
        return None


def get_hotness(memory_id: str) -> float:
    """Read the access log for *memory_id* and compute its hotness score.

    Returns 0.0 if the memory has never been accessed or the database
    hasn't been created yet.

    Parameters
    ----------
    memory_id:
        Unique identifier of the memory.

    Returns
    -------
    float
        Hotness score.
    """
    conn = _open_or_none(read_only=True)
    if conn is None:
        return 0.0
    try:
        row = conn.execute(
            "SELECT access_count, last_access FROM access_log WHERE memory_id = ?",
            (memory_id,),
        ).fetchone()
        if row is None:
            return 0.0
        return compute_hotness(row["access_count"], row["last_access"])
    finally:
        conn.close()


def get_staleness_warning(memory_id: str) -> Optional[str]:
    """Return a human-readable warning if *memory_id* is stale.

    A memory is considered stale when its last access was more than 1 day ago.

    Parameters
    ----------
    memory_id:
        Unique identifier of the memory.

    Returns
    -------
    str or None
        A warning message if the memory is stale, otherwise ``None``.
    """
    conn = _open_or_none(read_only=True)
    if conn is None:
        return "Database not yet initialized."
    try:
        row = conn.execute(
            "SELECT last_access FROM access_log WHERE memory_id = ?",
            (memory_id,),
        ).fetchone()
        if row is None:
            return "Memory has never been accessed."
        last_access = row["last_access"]
        try:
            last_dt = datetime.fromisoformat(last_access)
        except (ValueError, TypeError):
            return None
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - last_dt
        if delta.total_seconds() > 86400:  # more than 1 day
            days = int(delta.total_seconds() / 86400)
            return (
                f"Memory last accessed {days} day{'s' if days != 1 else ''} ago. "
                f"Consider reviewing for relevance."
            )
        return None
    finally:
        conn.close()


def boost_results(
    results: Sequence[Any],
    *,
    hotness_weight: float = 0.3,
) -> list[Any]:
    """Multiply each result's base score by its hotness boost.

    Each result object is expected to have an ``id`` attribute (the memory ID)
    and a ``rank`` (or ``score``) attribute.  The effective score becomes::

        effective = base_score * (1 + hotness_weight * hotness(id))

    Parameters
    ----------
    results:
        Sequence of result objects (e.g. ``EntryHit`` with ``.id`` and ``.rank``).
    hotness_weight:
        Weight controlling how strongly hotness influences the final ranking
        (0.0 = no influence, 1.0 = maximum influence).

    Returns
    -------
    list
        The same result objects with ``.rank`` updated to the boosted score,
        sorted descending by the new rank.
    """
    if not results:
        return []

    conn = _open_or_none(read_only=True)
    if conn is None:
        return list(results)  # no hotness data available, return as-is

    try:
        # Batch-fetch all hotness values in one query
        ids = [getattr(r, "id", None) for r in results]
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT memory_id, access_count, last_access FROM access_log "
            f"WHERE memory_id IN ({placeholders})",
            ids,
        ).fetchall()
        hotness_map: dict[str, float] = {}
        for row in rows:
            hotness_map[row["memory_id"]] = compute_hotness(
                row["access_count"], row["last_access"]
            )
    finally:
        conn.close()

    boosted: list[Any] = []
    for r in results:
        rid = getattr(r, "id", None)
        h = hotness_map.get(rid, 0.0)
        base = getattr(r, "rank", 0.0)
        boosted_score = base * (1.0 + hotness_weight * h)
        # Mutate the rank in place so callers see the updated value
        try:
            r.rank = boosted_score
        except AttributeError:
            pass
        boosted.append(r)

    # Sort descending by boosted rank
    boosted.sort(key=lambda r: getattr(r, "rank", 0.0), reverse=True)
    return boosted
