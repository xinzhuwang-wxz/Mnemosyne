"""Double cap (lines + bytes) for .index.md.

Direct port of memdir/memdir.ts: truncateEntrypointContent.
- 200-line cap is the natural agent-readability boundary
- 25KB cap defends against long-line poisoning of prompt-cache key

Truncation order:
  1. Slice to MAX_INDEX_LINES if line count exceeds.
  2. If still over MAX_INDEX_BYTES, byte-truncate at the last newline before
     the cap (avoid mid-line cuts).
  3. Append a WARNING line naming which cap fired.
"""

from __future__ import annotations

from dataclasses import dataclass

MAX_INDEX_LINES = 200
MAX_INDEX_BYTES = 25_000


@dataclass(frozen=True)
class TruncationResult:
    content: str
    line_count: int
    byte_count: int
    line_truncated: bool
    byte_truncated: bool


def _human_bytes(n: int) -> str:
    if n >= 1024:
        return f"{n / 1024:.1f}KB"
    return f"{n}B"


def truncate_index(raw: str) -> TruncationResult:
    trimmed = raw.strip()
    lines = trimmed.split("\n")
    line_count = len(lines)
    byte_count = len(trimmed.encode("utf-8"))

    line_truncated = line_count > MAX_INDEX_LINES
    byte_truncated = byte_count > MAX_INDEX_BYTES

    if not line_truncated and not byte_truncated:
        return TruncationResult(trimmed, line_count, byte_count, False, False)

    truncated = "\n".join(lines[:MAX_INDEX_LINES]) if line_truncated else trimmed

    if len(truncated.encode("utf-8")) > MAX_INDEX_BYTES:
        cut = truncated.rfind("\n", 0, MAX_INDEX_BYTES)
        if cut > 0:
            truncated = truncated[:cut]
        else:
            truncated = truncated[:MAX_INDEX_BYTES]

    if byte_truncated and not line_truncated:
        reason = (
            f"{_human_bytes(byte_count)} (limit: {_human_bytes(MAX_INDEX_BYTES)}) "
            f"— index entries are too long"
        )
    elif line_truncated and not byte_truncated:
        reason = f"{line_count} lines (limit: {MAX_INDEX_LINES})"
    else:
        reason = f"{line_count} lines and {_human_bytes(byte_count)}"

    warning = (
        f"\n\n> WARNING: .index.md is {reason}. Only part of it was loaded. "
        f"Keep index entries to one line under ~200 chars; move detail into topic files."
    )

    return TruncationResult(
        content=truncated + warning,
        line_count=line_count,
        byte_count=byte_count,
        line_truncated=line_truncated,
        byte_truncated=byte_truncated,
    )
