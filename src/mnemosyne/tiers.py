"""L0 / L1 / L2 tiered content management.

Inspired by OpenViking, each directory in the memory store can carry two
companion files that form progressively richer summaries:

L1 — ``.abstract.md``
    One sentence (~20 tokens).  The most compressed form — used for index
    lines, search snippets, and rapid scanning.

L2 — ``.overview.md``
    3–5 paragraphs (~200 tokens).  A longer but still terse overview suitable
    for agent context windows when the full file would be too expensive.

The *source of truth* is always the full memory file itself (L0).  The tier
files are derived artefacts that can be re-generated when the source changes.

Hooks for LLM generation
-------------------------
The ``generate_abstract`` and ``generate_overview`` functions currently use
simple heuristics (first sentence / first few paragraphs).  Replace them with
LLM calls when you need higher-quality summaries.
"""

from __future__ import annotations

from pathlib import Path

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ABSTRACT_FILENAME = ".abstract.md"
OVERVIEW_FILENAME = ".overview.md"

# ---------------------------------------------------------------------------
# Write helpers
# ---------------------------------------------------------------------------


def write_abstract(dir_path: Path, text: str) -> Path:
    """Write (or overwrite) ``.abstract.md`` in *dir_path*.

    Returns the path to the written file.
    """
    dir_path.mkdir(parents=True, exist_ok=True)
    out = dir_path / ABSTRACT_FILENAME
    out.write_text(text.strip() + "\n", encoding="utf-8")
    return out


def write_overview(dir_path: Path, text: str) -> Path:
    """Write (or overwrite) ``.overview.md`` in *dir_path*.

    Returns the path to the written file.
    """
    dir_path.mkdir(parents=True, exist_ok=True)
    out = dir_path / OVERVIEW_FILENAME
    out.write_text(text.strip() + "\n", encoding="utf-8")
    return out


# ---------------------------------------------------------------------------
# Read helpers
# ---------------------------------------------------------------------------


def read_abstract(dir_path: Path) -> str | None:
    """Read ``.abstract.md`` from *dir_path*, or ``None`` if it doesn't exist."""
    f = dir_path / ABSTRACT_FILENAME
    if not f.exists():
        return None
    return f.read_text(encoding="utf-8").strip()


def read_overview(dir_path: Path) -> str | None:
    """Read ``.overview.md`` from *dir_path*, or ``None`` if it doesn't exist."""
    f = dir_path / OVERVIEW_FILENAME
    if not f.exists():
        return None
    return f.read_text(encoding="utf-8").strip()


# ---------------------------------------------------------------------------
# Generation (heuristic) — swap these for LLM calls in production
# ---------------------------------------------------------------------------


def generate_abstract(full_content: str) -> str:
    """Extract a one-sentence abstract from *full_content*.

    Heuristic: return the first sentence (up to 200 characters).  Override
    with an LLM-based implementation for production use.
    """
    if not full_content.strip():
        return ""

    # Strip frontmatter (--- … ---)
    text = _strip_frontmatter(full_content)

    # Grab first sentence: everything up to .!? followed by space or end-of-line
    for delimiter in (". ", "!\n", "?\n", ".\n", "!\n"):
        idx = text.find(delimiter)
        if idx != -1:
            sentence = text[: idx + 1].strip()
            # Keep it short
            if len(sentence) > 200:
                sentence = sentence[:197] + "..."
            return sentence

    # Fallback: return first 200 chars
    if len(text) > 200:
        return text[:197] + "..."
    return text.strip()


def generate_overview(full_content: str) -> str:
    """Extract a 3–5 paragraph overview from *full_content*.

    Heuristic: return the first ~300 words split into short paragraphs.
    Override with an LLM-based implementation for production use.
    """
    if not full_content.strip():
        return ""

    text = _strip_frontmatter(full_content)
    words = text.split()
    max_words = 220  # ~200 tokens with some slack

    if len(words) <= max_words:
        return text.strip()

    truncated = " ".join(words[:max_words])
    return truncated.strip() + "\n\n*(truncated — regenerate with LLM for better overview)*"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _strip_frontmatter(text: str) -> str:
    """Remove YAML-style frontmatter (``---`` … ``---``) if present."""
    if text.startswith("---"):
        try:
            second = text.index("---", 3)
            text = text[second + 3 :]
        except ValueError:
            pass
    return text.strip()
