"""Context assembly — agent bootstrap prompt + tier expansion.

The :func:`bootstrap` function returns a ready-to-prepend system message
that gives an agent its memory store's table-of-contents plus recent
activity, all within a strict token budget.  This is the single
mechanism that makes "the index is the agent's contract" concrete.
"""

from __future__ import annotations

import logging

import tiktoken

from .index import read_index
from .store import fts as _fts

logger = logging.getLogger("mnemosyne.context")

_TOKENIZER = None


def _enc():
    global _TOKENIZER
    if _TOKENIZER is None:
        _TOKENIZER = tiktoken.get_encoding("cl100k_base")
    return _TOKENIZER


def _count(text: str) -> int:
    return len(_enc().encode(text))


def bootstrap(
    budget_tokens: int = 2000,
    *,
    include_index: bool = True,
    include_recent: int = 5,
    include_hot: int = 3,
) -> str:
    """Return a token-budgeted bootstrap prompt for an agent.

    Assembled in priority order:
    1. ``.index.md`` table-of-contents (high priority)
    2. *include_recent* most recent entries (medium)
    3. *include_hot* highest-hotness entry L1s (low — fills remaining budget)

    Strict budget: pieces are counted; if a piece pushes over budget it's
    truncated; if it can't fit at all, it's dropped (low priority first).
    """
    # v2 delegation: route to new renderer when v1→v2 migration has completed.
    # Pre-migration users get the legacy v1 implementation below unchanged.
    from . import paths as _paths
    if _paths.migration_marker().exists():
        try:
            import json as _json
            data = _json.loads(_paths.migration_marker().read_text())
            if data.get("status") == "migrated":
                from . import renderer as _renderer
                return _renderer.bootstrap(total_tokens=budget_tokens)
        except (OSError, ValueError):
            pass  # fall through to v1 path

    parts: list[tuple[int, str]] = []  # (priority, text)
    state = read_index()

    if include_index and state.entries:
        idx_text = "## Memory index\n\n"
        for e in state.entries:
            idx_text += f"- [{e.title}]({e.path}) — {e.l1_summary}\n"
        parts.append((1, idx_text))

    if include_recent > 0:
        conn = _fts.connect()
        try:
            recent = _fts.recent(conn, limit=include_recent)
        finally:
            conn.close()
        if recent:
            r_text = "\n## Recent activity\n\n"
            for h in recent:
                r_text += f"- [{h.timestamp}] {h.path}: {h.content[:150]}\n"
            parts.append((2, r_text))

    if include_hot > 0:
        conn = _fts.connect()
        try:
            rows = conn.execute(
                "SELECT memory_id, access_count FROM access_log ORDER BY access_count DESC LIMIT ?",
                (include_hot,),
            ).fetchall()
        finally:
            conn.close()
        if rows:
            hot_text = "\n## High-attention\n\n"
            from . import tiers as _tiers_mod

            for memory_id, _count_attr in rows:
                conn2 = _fts.connect()
                try:
                    erow = conn2.execute(
                        "SELECT path, content FROM entries WHERE id = ?",
                        (memory_id,),
                    ).fetchone()
                finally:
                    conn2.close()
                if erow:
                    l1 = _tiers_mod.get_l1(memory_id, erow[1] or "")
                    hot_text += f"- {erow[0]} (id={memory_id[:13]}): {l1[:200]}\n"
            parts.append((3, hot_text))

    parts.sort(key=lambda t: t[0])
    output: list[str] = []
    used = 0
    for _, text in parts:
        cost = _count(text)
        if used + cost <= budget_tokens:
            output.append(text)
            used += cost
        else:
            remaining = budget_tokens - used
            suffix = "\n…[truncated to fit budget]"
            suffix_tokens = _count(suffix)
            if remaining > suffix_tokens + 10:
                target = remaining - suffix_tokens
                ratio = target / cost
                truncated = text[: int(len(text) * ratio)]
                # Binary-search-lite: trim until we fit
                while truncated and _count(truncated) + suffix_tokens > remaining:
                    truncated = truncated[: int(len(truncated) * 0.95)]
                output.append(truncated + suffix)
                used = budget_tokens
            break

    return "".join(output) if output else "(memory store is empty)"


def expand(entry_id: str, tier: str = "L1") -> str:
    """Return the requested tier of *entry_id*.  Generates lazily if missing."""
    from . import tiers as _tiers_mod

    conn = _fts.connect()
    try:
        row = conn.execute(
            "SELECT content FROM entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        from .errors import RecoverableError

        raise RecoverableError(f"entry not found: {entry_id}")
    body = row[0] or ""
    tier = tier.upper()
    if tier == "L0":
        return _tiers_mod.get_l0(entry_id, body)
    if tier == "L1":
        return _tiers_mod.get_l1(entry_id, body)
    if tier == "L2":
        return body
    raise ValueError(f"unknown tier: {tier!r} (expected L0/L1/L2)")
