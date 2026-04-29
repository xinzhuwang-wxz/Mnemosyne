""".index.md management — the master catalogue of all memory files.

Inspired by Claude Code's MEMORY.md index and OpenViking's structured summaries,
``.index.md`` lives at the root of the memory store and contains one line per
memory entry::

    - [Human-friendly title](relative/path) — L1 one-sentence summary

Hard limits
-----------
* **200 lines** — when exceeded, ``needs_compact`` is set to ``True`` and older
  entries should be archived / compacted.
* **25 KB** — when the file exceeds this size, ``needs_compact`` is also set.

Both checks are performed on every write.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pydantic

from mnemosyne._db import get_config

# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


class IndexEntry(pydantic.BaseModel):
    """A single entry in the .index.md catalogue."""

    title: str
    """Human-friendly title (display name)."""

    path: str
    """Relative path from the store root to the memory file."""

    l1_summary: str
    """One-sentence (~20 token) summary."""

    added_at: datetime = pydantic.Field(default_factory=lambda: datetime.now(UTC))
    """When this entry was first added to the index."""


class IndexState(pydantic.BaseModel):
    """Parsed representation of the entire .index.md file."""

    entries: list[IndexEntry] = pydantic.Field(default_factory=list)
    needs_compact: bool = False
    last_rebuilt: datetime | None = None


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_LINES = 200
MAX_BYTES = 25 * 1024  # 25 KB


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _index_path() -> Path:
    return get_config().store_root / ".index.md"


def _parse_line(line: str) -> IndexEntry | None:
    """Parse a single .index.md line into an IndexEntry, or None."""
    line = line.strip()
    if not line.startswith("- ["):
        return None
    # Format: "- [title](path) — summary"
    try:
        bracket_end = line.index("](")
        title = line[3:bracket_end]
        paren_end = line.index(")", bracket_end)
        path = line[bracket_end + 2 : paren_end]
        # Summary follows " — " (em-dash + space)
        remainder = line[paren_end + 1 :].strip()
        if remainder.startswith("\u2014") or remainder.startswith("—"):
            summary = remainder[1:].strip()
        elif remainder.startswith("--"):
            summary = remainder[2:].strip()
        elif remainder.startswith("-"):
            summary = remainder[1:].strip()
        else:
            summary = remainder
        return IndexEntry(title=title.strip(), path=path.strip(), l1_summary=summary.strip())
    except (ValueError, IndexError):
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def read_index() -> IndexState:
    """Parse ``.index.md`` into a structured :class:`IndexState`.

    Returns an empty state if the file doesn't exist.
    """
    ip = _index_path()
    if not ip.exists():
        return IndexState()

    raw = ip.read_text(encoding="utf-8")
    entries: list[IndexEntry] = []
    for line in raw.splitlines():
        entry = _parse_line(line)
        if entry is not None:
            entries.append(entry)

    # Check compact flag
    needs = False
    if len(entries) > MAX_LINES:
        needs = True
    if ip.stat().st_size > MAX_BYTES:
        needs = True

    # Try to read last_rebuilt from first-line comment
    last_rebuilt = None
    if raw.startswith("<!-- rebuilt:"):
        try:
            end = raw.index("-->")
            ts_str = raw[13:end].strip()
            last_rebuilt = datetime.fromisoformat(ts_str)
        except (ValueError, IndexError):
            pass

    return IndexState(entries=entries, needs_compact=needs, last_rebuilt=last_rebuilt)


def write_index(state: IndexState) -> None:
    """Rebuild ``.index.md`` from an :class:`IndexState`.

    Automatically marks ``needs_compact`` if limits are exceeded.
    """
    lines: list[str] = []
    lines.append(f"<!-- rebuilt: {datetime.now(UTC).isoformat()} -->")
    lines.append("")
    for entry in state.entries:
        lines.append(f"- [{entry.title}]({entry.path}) — {entry.l1_summary}")

    content = "\n".join(lines) + "\n"

    # Check limits
    entry_count = len(state.entries)
    if entry_count > MAX_LINES or len(content.encode("utf-8")) > MAX_BYTES:
        state.needs_compact = True
        content = (
            (
                f"<!-- rebuilt: {datetime.now(UTC).isoformat()} -->\n"
                f"<!-- WARNING: needs_compact — {entry_count} entries, "
                f"{len(content.encode('utf-8'))} bytes -->\n\n"
            )
            + "\n".join(lines[2:])
            + "\n"
        )

    _index_path().parent.mkdir(parents=True, exist_ok=True)
    _index_path().write_text(content, encoding="utf-8")


def add_to_index(
    path: str,
    title: str,
    l1_summary: str,
) -> IndexState:
    """Add (or update) a single entry in ``.index.md``.

    If an entry with the same *path* already exists it is updated in place;
    otherwise the new entry is appended.
    """
    state = read_index()
    now = datetime.now(UTC)

    for entry in state.entries:
        if entry.path == path:
            entry.title = title
            entry.l1_summary = l1_summary
            break
    else:
        state.entries.append(
            IndexEntry(path=path, title=title, l1_summary=l1_summary, added_at=now)
        )

    write_index(state)
    return state


def remove_from_index(path: str) -> IndexState:
    """Remove an entry from ``.index.md`` by its relative *path*."""
    state = read_index()
    state.entries = [e for e in state.entries if e.path != path]
    write_index(state)
    return state


def find_by_path(path: str) -> IndexEntry | None:
    """Look up a single entry by its relative *path*."""
    state = read_index()
    for entry in state.entries:
        if entry.path == path:
            return entry
    return None


def iter_entries() -> Iterator[IndexEntry]:
    """Lazy iterator over all index entries."""
    yield from read_index().entries


def on_file_created(path: str, l0_summary: str = "", title: str | None = None) -> None:
    """Called when a new memory file is created.  Appends an index line."""
    state = read_index()
    if any(e.path == path for e in state.entries):
        return  # already there
    if title is None:
        from pathlib import Path

        title = Path(path).stem.replace("-", " ").replace("_", " ").title()
    state.entries.append(IndexEntry(title=title, path=path, l1_summary=l0_summary))
    _enforce_caps(state)
    write_index(state)


def on_file_updated(path: str, l1_summary: str | None = None) -> None:
    """Called when a memory file is significantly updated.  Refreshes the line."""
    state = read_index()
    for e in state.entries:
        if e.path == path:
            if l1_summary:
                e.l1_summary = l1_summary
            break
    _enforce_caps(state)
    write_index(state)


def _enforce_caps(state: IndexState) -> None:
    """LRU prune by hotness if state exceeds caps.

    v0.2: simple FIFO from the front — refine to hotness-driven in v0.3.
    """
    while len(state.entries) > MAX_LINES:
        state.entries.pop(0)
        state.needs_compact = True


def compact_index() -> IndexState:
    """Compact the index by removing the oldest entries until limits are met.

    Strategy: remove entries with the earliest ``added_at`` first, keeping the
    most recent 180 entries (leaving headroom under the 200-line cap).
    """
    state = read_index()
    sorted_entries = sorted(state.entries, key=lambda e: e.added_at, reverse=True)
    state.entries = sorted_entries[:180]
    state.needs_compact = False
    write_index(state)
    return state
