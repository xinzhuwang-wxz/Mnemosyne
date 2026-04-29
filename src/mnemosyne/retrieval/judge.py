"""LLM relevance judge for selecting the most relevant memory files.

Follows the Claude Code pattern: send a manifest of available files to an LLM
and ask it to pick the top *N* most relevant to a query.  Uses ``litellm`` for
model-agnostic calls so any provider works (Anthropic, OpenAI, Groq, etc.).

Gracefully degrades: if no LLM is configured / ``litellm`` is unavailable the
judge falls back to filename-keyword matching.
"""

from __future__ import annotations

import importlib.util
import os
import re

# ---------------------------------------------------------------------------
# Dependency check — availability only; the actual ``import litellm``
# is deferred to ``_select_via_llm`` so the retrieval surface stays
# import-cost-free for callers that never use the LLM judge. The eager
# top-level import would otherwise trigger litellm's network-bound
# cost-map fetch on every ``Mnemosyne.search()`` call (it's exposed
# from ``mnemosyne/retrieval/__init__.py``).
# ---------------------------------------------------------------------------

_LITELLM_AVAILABLE = importlib.util.find_spec("litellm") is not None


# ---------------------------------------------------------------------------
# Manifest helpers
# ---------------------------------------------------------------------------


def _build_manifest_text(manifest: list[dict[str, str]]) -> str:
    """Render a manifest list into a compact text block for the LLM prompt."""
    lines: list[str] = []
    for i, file_info in enumerate(manifest, start=1):
        path = file_info.get("path", f"file_{i}")
        description = file_info.get("description", "")
        l1 = file_info.get("l1_summary", "")
        lines.append(f"{i}. {path}")
        if description:
            lines.append(f"   description: {description}")
        if l1:
            lines.append(f"   summary: {l1}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# LLM-based selection
# ---------------------------------------------------------------------------


def _select_via_llm(query: str, manifest: list[dict[str, str]], max_files: int) -> list[str]:
    """Use litellm to pick the most relevant files."""
    if not _LITELLM_AVAILABLE:
        raise ImportError("litellm is required for LLM-based file selection.")

    import litellm  # type: ignore[reportMissingImports]

    manifest_text = _build_manifest_text(manifest)
    path_list = [f.get("path", "") for f in manifest]

    prompt = f"""You are a relevance judge for a memory system. Given a user query and a list
of available memory files, select the {max_files} files MOST relevant to the query.

Each file has:
- path: filename
- description: what the file is about
- summary: L1 summary of contents

Reply with ONLY the file paths, one per line, in order of relevance (most relevant first).
Do not include any other text, explanation, or numbering.

USER QUERY:
{query}

AVAILABLE FILES:
{manifest_text}

MOST RELEVANT FILES (max {max_files}):"""

    try:
        # Resolve the model from env or use a sensible default.
        # litellm respects LITELLM_MODEL / OPENAI_MODEL / ANTHROPIC_MODEL etc.
        model = os.environ.get(
            "MNEMOSYNE_JUDGE_MODEL",
            os.environ.get("LITELLM_MODEL", "gpt-4o-mini"),
        )
        response = litellm.completion(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=200,
        )
        content: str = response.choices[0].message.content or ""  # type: ignore[union-attr]
    except Exception as exc:
        raise RuntimeError(f"LLM relevance judge failed: {exc}") from exc

    # Parse the response — extract paths, one per line
    selected: list[str] = []
    for line in content.strip().splitlines():
        # Strip leading numbering / bullet chars (".strip" with multi-char
        # arg here strips ANY of those characters, not the substring — that
        # is the intended behavior: tolerate "1. ", "* ", "- ", "12 - ", etc.)
        candidate = line.strip().lstrip("* -0123456789. ")  # noqa: B005
        # Match against known paths (case-insensitive for robustness)
        for p in path_list:
            if candidate.lower() == p.lower():
                selected.append(p)
                break
        else:
            # Try partial match
            for p in path_list:
                if candidate.lower() in p.lower() or p.lower() in candidate.lower():
                    selected.append(p)
                    break

    # Deduplicate while preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for p in selected:
        if p not in seen:
            seen.add(p)
            unique.append(p)

    return unique[:max_files]


# ---------------------------------------------------------------------------
# Filename-keyword fallback (no LLM required)
# ---------------------------------------------------------------------------

_WORD_RE = re.compile(r"\w+")


def _select_by_filename(query: str, manifest: list[dict[str, str]], max_files: int) -> list[str]:
    """Select files by matching query keywords against filenames.

    Splits filenames on ``-`` and ``_``, matches query tokens against
    filename tokens and descriptions, and scores by overlap count.
    """
    query_tokens: set[str] = set(_WORD_RE.findall(query.lower()))

    scored: list[tuple[str, float]] = []
    for file_info in manifest:
        path = file_info.get("path", "")
        description = file_info.get("description", "")
        l1 = file_info.get("l1_summary", "")

        # Tokenise the stem (remove .md extension)
        stem = path.removesuffix(".md")
        stem_tokens = {t.lower() for t in re.split(r"[-_]+", stem) if t}
        desc_tokens = set(_WORD_RE.findall(description.lower()))
        summary_tokens = set(_WORD_RE.findall(l1.lower()))

        all_file_tokens = stem_tokens | desc_tokens | summary_tokens

        # Score: overlap size + bonus for prefix match
        overlap = len(query_tokens & all_file_tokens)

        # Bonus for prefix matches (e.g., query "user" matches "user-profile.md")
        prefix = stem.split("-")[0] if "-" in stem else ""
        if prefix and any(qt.startswith(prefix) or prefix.startswith(qt) for qt in query_tokens):
            overlap += 3

        if overlap > 0:
            scored.append((path, float(overlap)))

    scored.sort(key=lambda x: x[1], reverse=True)
    return [p for p, _ in scored[:max_files]]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def select_relevant(
    query: str,
    manifest: list[dict[str, str]],
    max_files: int = 5,
    *,
    use_llm: bool | None = None,
) -> list[str]:
    """Select the most relevant memory files for a query.

    Parameters
    ----------
    query:
        Natural-language search query from the user or agent.
    manifest:
        List of file descriptors, each a dict with keys:

        * ``path`` — filename (e.g. ``"user-profile.md"``)
        * ``description`` — human-readable description of the file's purpose
        * ``l1_summary`` — high-level summary of the file's contents
    max_files:
        Maximum number of file paths to return.
    use_llm:
        If *True*, force LLM-based selection (raises if unavailable).
        If *False*, force filename-keyword fallback.
        If *None* (default), tries LLM first, falls back to filename.

    Returns
    -------
    list[str]
        File paths ordered by relevance (most relevant first), up to
        *max_files* entries.
    """
    if not manifest:
        return []

    if max_files <= 0:
        return []

    # If manifest is already small, just return all of them sorted
    if len(manifest) <= max_files and use_llm is not True:
        return _select_by_filename(query, manifest, max_files)

    if use_llm is True:
        return _select_via_llm(query, manifest, max_files)

    if use_llm is False:
        return _select_by_filename(query, manifest, max_files)

    # auto mode: try LLM, fall back
    if _LITELLM_AVAILABLE:
        try:
            return _select_via_llm(query, manifest, max_files)
        except Exception:
            pass  # fall through to filename fallback

    return _select_by_filename(query, manifest, max_files)
