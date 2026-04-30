# src/mnemosyne/renderer.py
"""Three-layer bootstrap rendering with token budget + freshness injection.

Output structure (spec §8.5):
  # Mnemosyne Memory Bootstrap (project: <slug>)
  ## User-level
    [<freshness note if >1d>]
    ### user/<file>.md
    <content>
  ## Project: <slug> — Index
    <truncated index, with WARNING if >cap>
  ## Project: <slug> — Recent (mtime-sorted)
    [...]
  ## Project: <slug> — Hot (hotness-sorted)
    [...]

Budget split (fixed, see spec §8.2): user 30% / project_index 25% /
project_recent 25% / project_hot 20%. Token estimation: 4 chars ≈ 1 token
(matches v1's existing tiktoken-style estimation).

NO LLM calls. Pure file I/O + string manipulation.
"""

from __future__ import annotations

from pathlib import Path

from . import freshness, index_cap, layers, slug as slug_mod

CHARS_PER_TOKEN = 4


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    max_chars = max_tokens * CHARS_PER_TOKEN
    if len(text) <= max_chars:
        return text
    cut = text.rfind("\n", 0, max_chars)
    return text[:cut] if cut > 0 else text[:max_chars]


def _section(title: str, body: str) -> str:
    return f"## {title}\n\n{body.rstrip()}\n"


def _safe_read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _entry_block(rel_label: str, path: Path) -> str:
    note = freshness.freshness_note(path.stat().st_mtime) if path.exists() else ""
    content = _safe_read(path)
    return f"{note}### {rel_label}\n{content}\n"


def _user_section(budget_tokens: int) -> str:
    udir = layers.user_dir()
    if not udir.is_dir():
        return _section("User-level (cross-project)", "_(empty)_")
    parts = []
    index = udir / ".index.md"
    if index.exists():
        parts.append(index_cap.truncate_index(_safe_read(index)).content)
    for md in sorted(udir.glob("*.md")):
        if md.name == ".index.md":
            continue
        parts.append(_entry_block(f"user/{md.name}", md))
    body = "\n".join(parts) if parts else "_(empty)_"
    body = _truncate_to_tokens(body, budget_tokens)
    return _section("User-level (cross-project)", body)


_WARNING_PREFIX = "\n\n> WARNING:"


def _project_index_section(slug: str, budget_tokens: int) -> str:
    pmem = layers.project_memory_dir(slug)
    index = pmem / ".index.md"
    if not index.exists():
        return _section(f"Project: {slug} — Index", "_(empty)_")
    result = index_cap.truncate_index(_safe_read(index))
    content = result.content
    # Apply token budget but preserve WARNING suffix if present
    if result.line_truncated or result.byte_truncated:
        warn_pos = content.find(_WARNING_PREFIX)
        if warn_pos >= 0:
            body = _truncate_to_tokens(content[:warn_pos], budget_tokens)
            content = body + content[warn_pos:]
        else:
            content = _truncate_to_tokens(content, budget_tokens)
    else:
        content = _truncate_to_tokens(content, budget_tokens)
    return _section(f"Project: {slug} — Index", content)


def _project_recent_section(slug: str, budget_tokens: int) -> str:
    pmem = layers.project_memory_dir(slug)
    if not pmem.is_dir():
        return _section(f"Project: {slug} — Recent", "_(empty)_")
    files = [f for f in pmem.glob("*.md") if f.name != ".index.md"]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    body_parts = [_entry_block(f"projects/{slug}/memory/{f.name}", f) for f in files[:20]]
    body = "\n".join(body_parts) or "_(empty)_"
    body = _truncate_to_tokens(body, budget_tokens)
    return _section(f"Project: {slug} — Recent (mtime-sorted)", body)


def _project_hot_section(slug: str, budget_tokens: int) -> str:
    """Plan A: hotness-sorted falls back to mtime (no hotness column read here).
    The v1 hotness pipeline ranks at search time; the bootstrap "hot" slot will
    be wired through the FTS hotness column in v2.0-alpha (still no LLM).
    For now, return the mtime-sorted top-N skipping any already-shown in recent.
    """
    pmem = layers.project_memory_dir(slug)
    if not pmem.is_dir():
        return _section(f"Project: {slug} — Hot", "_(empty)_")
    files = [f for f in pmem.glob("*.md") if f.name != ".index.md"]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    body_parts = [_entry_block(f"projects/{slug}/memory/{f.name}", f) for f in files[20:30]]
    body = "\n".join(body_parts) or "_(empty)_"
    body = _truncate_to_tokens(body, budget_tokens)
    return _section(f"Project: {slug} — Hot (hotness-sorted, fallback to mtime)", body)


def bootstrap(total_tokens: int = 2000, project_slug: str | None = None) -> str:
    s = project_slug or slug_mod.project_slug()
    header = f"# Mnemosyne Memory Bootstrap (project: {s})\n"

    sections = [
        _user_section(int(total_tokens * 0.30)),
        _project_index_section(s, int(total_tokens * 0.25)),
        _project_recent_section(s, int(total_tokens * 0.25)),
        _project_hot_section(s, int(total_tokens * 0.20)),
    ]

    return header + "\n" + "\n".join(sections)
