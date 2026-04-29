"""Memory compaction — merge old/superseded entries to reduce token count.

Inspired by OpenChronicle's compact.py and Claude Code's nightly consolidation.

Strategy
--------
1. Read a memory file and identify superseded / strikethrough entries.
2. For each superseded entry, trace its replacement chain to find the active
   successor.
3. Use an LLM (via litellm) to merge the superseded entry's *facts* into the
   successor's body, preserving all factual content while eliminating redundancy.
4. Validate fact preservation: no more than 5% unique noun-phrase loss.
5. Rewrite the compacted file with only active (non-superseded) entries.
6. Rebuild the FTS index for the compacted file.

API
---
- ``compact_file(path)`` — compact a single memory file
- ``compact_all()`` — compact all files flagged with ``needs_compact``
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import paths
from .store import files as files_mod
from .store import fts as fts_mod
from .store import entries as entries_mod
from .config import load as load_config, Config, CompactConfig


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Maximum acceptable noun-phrase loss ratio (5%)
MAX_FACT_LOSS_RATIO = 0.05

# Estimate: 1 token ≈ 3.5 characters for English
CHARS_PER_TOKEN = 3.5

# Noun-phrase regex: proper nouns (capitalised sequences) and significant
# lowercase content words (≥5 chars).  We keep this simple — LLMs do the
# heavy semantic lifting; the regex just guards against regression.
_NOUN_PHRASE_RE = re.compile(
    r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b"  # proper-noun sequences
)

# litellm availability — checked lazily to avoid import-time noise
def _litellm_available() -> bool:
    try:
        import litellm  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class CompactionStats:
    """Statistics returned by a compaction run."""

    path: str
    """Relative path of the compacted file."""

    entries_before: int
    """Total entries before compaction."""

    entries_after: int
    """Total entries after compaction."""

    tokens_before: int
    """Estimated token count before compaction."""

    tokens_after: int
    """Estimated token count after compaction."""

    tokens_saved: int
    """Tokens eliminated."""

    superseded_merged: int
    """Number of superseded entries that were merged into successors."""

    fact_loss_ratio: float
    """Observed noun-phrase loss ratio (0.0–1.0)."""

    errors: list[str] = field(default_factory=list)
    """Non-fatal errors encountered."""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _count_tokens(text: str) -> int:
    """Rough token count for English text."""
    return max(1, len(text) // CHARS_PER_TOKEN)


def _extract_noun_phrases(text: str) -> set[str]:
    """Extract unique noun-phrase-like tokens for fact-preservation checking.

    Captures:
    * Proper-noun sequences: "Dark Mode", "Visual Studio Code", "Alice"
    * Lowercase content words ≥ 5 characters
    """
    tokens: set[str] = set()

    # Proper-noun sequences
    for m in _NOUN_PHRASE_RE.finditer(text):
        phrase = m.group(1).strip().lower()
        if len(phrase) >= 3:
            tokens.add(phrase)

    # Lowercase content words (≥ 5 chars)
    for w in re.findall(r"\b[a-z]{5,}\b", text):
        tokens.add(w.lower())

    return tokens


def _fact_loss_ratio(original: str, compacted: str) -> float:
    """Compute the fraction of noun phrases lost during compaction.

    Returns a value between 0.0 (no loss) and 1.0 (total loss).
    """
    before = _extract_noun_phrases(original)
    if not before:
        return 0.0
    after = _extract_noun_phrases(compacted)
    lost = before - after
    return len(lost) / len(before)


def _build_entry_chain(entries: list[files_mod.ParsedEntry]) -> dict[str, list[files_mod.ParsedEntry]]:
    """Group entries into chains: superseded → … → successor.

    Each chain ends with the *last* non-superseded entry.  The last entry
    in each chain is the one we merge *into*.
    """
    by_id: dict[str, files_mod.ParsedEntry] = {e.id: e for e in entries}
    by_superseded_by: dict[str, str] = {}
    for e in entries:
        if e.superseded_by and e.superseded_by in by_id:
            by_superseded_by[e.id] = e.superseded_by

    def _root(eid: str) -> str:
        """Follow superseded_by chain to the final active successor."""
        seen: set[str] = set()
        cur = eid
        while cur in by_superseded_by and cur not in seen:
            seen.add(cur)
            cur = by_superseded_by[cur]
        return cur

    chains: dict[str, list[files_mod.ParsedEntry]] = {}
    for e in entries:
        if e.superseded_by or _is_striked_body(e.body):
            # This entry has been superseded → assign to the chain of its root
            root = _root(e.id)
            chains.setdefault(root, []).append(e)

    return chains


def _is_striked_body(body: str) -> bool:
    """Check if body is wrapped in ~~strikethrough~~."""
    s = body.strip()
    return s.startswith("~~") and s.endswith("~~")


# ---------------------------------------------------------------------------
# LLM compaction
# ---------------------------------------------------------------------------

_MERGE_PROMPT = """You are a memory compaction assistant. Your job is to merge a set
of OLD (superseded) memory entries into a NEW (successor) memory entry.

**CRITICAL RULES**
1. Preserve ALL factual information from the OLD entries that is not already present
   in the NEW entry. If the NEW entry already contains a fact, do NOT repeat it.
2. Remove information that is explicitly outdated or corrected by the NEW entry.
3. Do NOT change the tone, format, or structure of the NEW entry any more than
   necessary to incorporate missing facts.
4. The result MUST still read as a single coherent memory entry (1–2 paragraphs
   maximum).
5. If every fact from the OLD entries is already covered by the NEW entry, return
   the NEW entry body unchanged.

Return ONLY the merged entry body — no markdown fences, no commentary, no preamble.

--- OLD (superseded) entries ---
{old_entries}

--- NEW (successor) entry ---
{new_entry}

--- MERGED ---
"""


def _llm_merge(
    old_entries: list[files_mod.ParsedEntry],
    new_entry: files_mod.ParsedEntry,
    config: Config,
) -> str:
    """Use an LLM to merge superseded entries into the successor.

    Returns the merged body, or ``new_entry.body`` unchanged on failure.
    """
    model_cfg = config.model_for("compact")
    model_name = model_cfg.model or config.models.get("default", None)
    if model_name is None or (hasattr(model_name, "model") and not model_name.model):
        # Fall back to heuristic if no model configured
        return _heuristic_merge(old_entries, new_entry)

    api_key = config.resolve_api_key(model_cfg)
    if not api_key or not _litellm_available():
        return _heuristic_merge(old_entries, new_entry)

    old_text = "\n\n---\n\n".join(
        f"[{e.timestamp}] {e.body}" for e in old_entries
    )
    prompt = _MERGE_PROMPT.format(
        old_entries=old_text,
        new_entry=f"[{new_entry.timestamp}] {new_entry.body}",
    )

    litellm_kwargs: dict[str, Any] = {"api_key": api_key}
    if model_cfg.base_url:
        litellm_kwargs["api_base"] = model_cfg.base_url

    try:
        import litellm
        litellm.suppress_debug_info = True

        response = litellm.completion(
            model=model_cfg.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=model_cfg.max_tokens or 1024,
            temperature=0.1,  # low temperature for factual accuracy
            **litellm_kwargs,
        )
        merged = response.choices[0].message.content
        if merged is None:
            return new_entry.body
        return merged.strip()
    except Exception:
        # Graceful fallback: heuristic merge
        return _heuristic_merge(old_entries, new_entry)


def _heuristic_merge(
    old_entries: list[files_mod.ParsedEntry],
    new_entry: files_mod.ParsedEntry,
) -> str:
    """Simple concatenation-based merge when LLM is unavailable.

    Appends non-overlapping sentences from old entries to the new entry.
    """
    body = new_entry.body.strip()
    existing = _extract_noun_phrases(body)

    for old in old_entries:
        old_phrases = _extract_noun_phrases(old.body)
        new_facts = old_phrases - existing
        if new_facts:
            body += f"\n\n[Updated {old.timestamp}] {old.body.strip()}"
            existing |= new_facts

    return body


# ---------------------------------------------------------------------------
# Core compaction logic
# ---------------------------------------------------------------------------


def compact_file(path: str, *, config: Config | None = None) -> CompactionStats:
    """Read a memory file, merge superseded entries, and rewrite a compacted version.

    Parameters
    ----------
    path:
        Relative path to the memory file (e.g. ``"user-preferences.md"``).
    config:
        Optional Mnemosyne configuration.  Loaded automatically if not provided.

    Returns
    -------
    CompactionStats
        Statistics about what was compacted.
    """
    if config is None:
        config = load_config()

    stats = CompactionStats(
        path=path,
        entries_before=0,
        entries_after=0,
        tokens_before=0,
        tokens_after=0,
        tokens_saved=0,
        superseded_merged=0,
        fact_loss_ratio=0.0,
    )

    file_path = files_mod.memory_path(path)
    if not file_path.exists():
        stats.errors.append(f"File not found: {path}")
        return stats

    # ── 1. Read current state ─────────────────────────────────────────
    with files_mod.file_lock(file_path):
        parsed = files_mod.read_file(file_path)
        stats.entries_before = len(parsed.entries)

        if stats.entries_before == 0:
            # Nothing to compact — clear the flag
            files_mod.update_frontmatter(file_path, {"needs_compact": False})
            return stats

        # Estimate token count before
        raw_before = file_path.read_text(encoding="utf-8")
        stats.tokens_before = _count_tokens(raw_before)

        # ── 2. Identify chains ────────────────────────────────────────
        chains = _build_entry_chain(parsed.entries)
        superseded_ids: set[str] = set()
        for chain_entries in chains.values():
            for e in chain_entries:
                superseded_ids.add(e.id)

        active_entries = [e for e in parsed.entries if e.id not in superseded_ids]

        if not chains:
            # No superseded entries — nothing to merge, just clear flag
            files_mod.update_frontmatter(file_path, {"needs_compact": False})
            stats.entries_after = len(active_entries)
            stats.tokens_after = stats.tokens_before
            return stats

        # ── 3. Merge each chain into its successor ────────────────────
        merged_bodies: dict[str, str] = {}  # entry_id → new body
        for root_id, old_chain in chains.items():
            successor = next((e for e in active_entries if e.id == root_id), None)
            if successor is None:
                # The root itself may have been superseded; find the real successor
                # by walking the chain further
                for e in reversed(list(chains.values())):
                    # Just merge into the first active entry in the file
                    pass
                # Fallback: merge old chain into itself (keep last entry)
                if old_chain:
                    successor = old_chain[-1]
                    active_entries.append(successor)
                    superseded_ids.discard(successor.id)

            if successor is None:
                stats.errors.append(f"Could not find successor for chain rooted at {root_id}")
                continue

            # Only merge entries that precede the successor in time
            mergeable = [
                e for e in old_chain
                if e.id != successor.id and e.timestamp <= successor.timestamp
            ]
            if not mergeable:
                continue

            merged_body = _llm_merge(mergeable, successor, config)

            # ── 4. Validate fact preservation ─────────────────────────
            all_old_text = "\n".join(e.body for e in mergeable) + "\n" + successor.body
            loss = _fact_loss_ratio(all_old_text, merged_body)
            if loss > MAX_FACT_LOSS_RATIO:
                # Too much factual content lost — fall back to heuristic
                merged_body = _heuristic_merge(mergeable, successor)
                loss = _fact_loss_ratio(all_old_text, merged_body)

            stats.fact_loss_ratio = max(stats.fact_loss_ratio, loss)
            merged_bodies[successor.id] = merged_body
            stats.superseded_merged += len(mergeable)

        # ── 5. Rewrite the file ───────────────────────────────────────
        # Build new body with only active entries (using merged bodies)
        new_blocks: list[str] = []
        for e in parsed.entries:
            if e.id in superseded_ids and e.id not in merged_bodies:
                # Remove entirely — it has been folded into its successor
                continue
            if e.id in merged_bodies:
                # Use the merged body
                body = merged_bodies[e.id]
            else:
                body = e.body

            heading = e.heading_line
            # Strip old superseded-by markers from headings in active entries
            heading = re.sub(r"\s*#superseded-by:\S+", "", heading)
            new_blocks.append(f"{heading}\n{body}")

        from .store.files import default_frontmatter

        fm = default_frontmatter(
            description=parsed.description,
            tags=parsed.tags,
        )
        fm["created"] = parsed.created
        fm["updated"] = files_mod.today()
        fm["status"] = parsed.status
        fm["entry_count"] = len(new_blocks)
        fm["needs_compact"] = False
        # Carry forward any custom frontmatter fields
        for k, v in parsed.raw_frontmatter.items():
            if k not in fm:
                fm[k] = v

        files_mod.write_file(file_path, fm, "\n\n".join(new_blocks) + "\n")

        # ── 6. Rebuild FTS for this file ──────────────────────────────
        try:
            conn = fts_mod.connect()
            try:
                # Remove old entries for this file, then re-index from the new file
                fts_mod.delete_entries_for(conn, path)
                re_parsed = files_mod.read_file(file_path)
                prefix = files_mod.validate_prefix(file_path.name)
                fts_mod.upsert_file(
                    conn,
                    fts_mod.FileRow(
                        path=file_path.name,
                        prefix=prefix,
                        description=re_parsed.description,
                        tags=" ".join(re_parsed.tags),
                        status=re_parsed.status,
                        entry_count=len(re_parsed.entries),
                        created=re_parsed.created,
                        updated=re_parsed.updated,
                        needs_compact=0,
                    ),
                )
                for e in re_parsed.entries:
                    fts_mod.insert_entry(
                        conn,
                        id=e.id,
                        path=file_path.name,
                        prefix=prefix,
                        timestamp=e.timestamp,
                        tags=" ".join(e.tags),
                        content=e.body,
                        source=e.source,
                        confidence=e.confidence,
                    )
            finally:
                conn.close()
        except Exception as exc:
            stats.errors.append(f"FTS reindex failed: {exc}")

        stats.entries_after = len(new_blocks)
        raw_after = file_path.read_text(encoding="utf-8")
        stats.tokens_after = _count_tokens(raw_after)
        stats.tokens_saved = stats.tokens_before - stats.tokens_after

    return stats


def compact_all(
    *,
    config: Config | None = None,
    prefix_filter: str | None = None,
) -> list[CompactionStats]:
    """Compact all memory files flagged with ``needs_compact``.

    Parameters
    ----------
    config:
        Optional Mnemosyne configuration.
    prefix_filter:
        Only compact files with this prefix (e.g. ``"user"``).

    Returns
    -------
    list[CompactionStats]
        One stats entry per file that was compacted (or attempted).
    """
    if config is None:
        config = load_config()

    results: list[CompactionStats] = []

    try:
        conn = fts_mod.connect()
        try:
            files = fts_mod.list_files(conn, include_dormant=True, include_archived=False)
            needed = [f for f in files if f.needs_compact]
            if prefix_filter:
                needed = [f for f in needed if f.prefix == prefix_filter]
        finally:
            conn.close()
    except Exception:
        # Fall back to scanning the file system
        needed = []
        for p in files_mod.list_memory_files():
            try:
                parsed = files_mod.read_file(p)
                if parsed.needs_compact:
                    if prefix_filter:
                        try:
                            pf = files_mod.validate_prefix(p.name)
                            if pf != prefix_filter:
                                continue
                        except ValueError:
                            continue
                    needed.append(
                        fts_mod.FileRow(
                            path=p.name,
                            prefix="",
                            description="",
                            tags="",
                            status="active",
                            entry_count=0,
                            created="",
                            updated="",
                            needs_compact=1,
                        )
                    )
            except Exception:
                continue

    if not needed:
        return results

    for f in needed:
        try:
            stats = compact_file(f.path, config=config)
            results.append(stats)
        except Exception as exc:
            results.append(
                CompactionStats(
                    path=f.path,
                    errors=[str(exc)],
                )
            )

    return results


# ---------------------------------------------------------------------------
# Convenience: run from CLI or programmatically
# ---------------------------------------------------------------------------


def _print_summary(results: list[CompactionStats]) -> None:
    """Print a human-readable summary to stderr."""
    if not results:
        print("No files needed compaction.", file=sys.stderr)
        return

    total_before = sum(r.entries_before for r in results)
    total_after = sum(r.entries_after for r in results)
    total_saved = sum(r.tokens_saved for r in results)
    total_merged = sum(r.superseded_merged for r in results)

    print(
        f"Compacted {len(results)} file(s): "
        f"{total_before} → {total_after} entries "
        f"({total_saved} tokens saved, {total_merged} entries merged)",
        file=sys.stderr,
    )
    for r in results:
        flag = " ⚠" if r.errors else ""
        print(
            f"  {r.path}: {r.entries_before}→{r.entries_after} entries, "
            f"{r.tokens_saved} tokens saved{flag}",
            file=sys.stderr,
        )
        for err in r.errors:
            print(f"    Error: {err}", file=sys.stderr)
