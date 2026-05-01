"""β dream consolidation prompt template — 4-phase agent walkthrough.

Per spec §4.4 (chapter 5.4): the dream agent reads recent session notes,
consolidates new facts into project memories, supersedes outdated ones,
and prunes the .index.md to fit caps.

Prompt is INTENTIONALLY fixed. Customizing it per-call opens behavior drift.
Configurable knobs are structured ([beta].min_confidence, max_turns, etc.).
"""

from __future__ import annotations


_PROMPT_TEMPLATE = """\
# Dream: Project `{project_slug}` Consolidation

You are performing a dream — a reflective pass over the project's memory
files. Synthesize what you've learned recently into durable, well-organized
memories so that future sessions can orient quickly.

## Today
{today_iso}

## Available tools
- `list_memories(layer)` → list of (filename, description)
- `read_memory(path)` → full file content
- `search_memory(query, top_k=10)` → list of relevant entries
- `write_memory(path, content, tags, confidence)` → write to project layer
- `supersede(old_id, new_content, reason)` → replace outdated entry
- `prune_index(line_indices)` → drop specified lines from .index.md

## Phase 1 — Orient
- Call `list_memories("project")` to see what's already there
- Call `read_memory(".index.md")` to read the index
- Skim 3-5 most-recently-touched topic files

## Phase 2 — Gather recent signal
{sessions_block}

For each session above, decide whether its notes contain durable facts not
already in project memories. Use `search_memory(...)` to verify novelty.

## Phase 3 — Consolidate
- Merge new signal into existing topic files via `supersede(...)` when
  outdated, or `write_memory(...)` for genuinely new facts.
- Convert relative dates ("yesterday") to absolute ({today_iso}).
- Confidence ≥ 0.6 only (lower than α since you have more context).

## Phase 4 — Prune & index
- Trim .index.md to ≤200 lines AND ≤25KB via `prune_index(line_indices)`.
- Demote verbose index lines (>200 chars) — move detail to topic file,
  shorten line.
- Remove pointers to stale/superseded memories.

## Constraints
- All writes constrained to `layer="project"` (no user-layer promotion in v2.0).
- All writes pass through secrets scanner + permissions check automatically.
- Do NOT write secrets (API keys, tokens, passwords, OAuth, .env values).
- maxTurns is bounded; if you can't finish, summarize what was done and exit.
"""

_NO_SESSIONS_HINT = "*(No recent sessions touched since last dream — skim existing memories for stale facts only.)*"


def build_dream_prompt(
    *,
    project_slug: str,
    today_iso: str,
    session_ids: list[str],
) -> str:
    if session_ids:
        sessions_block = "Recent session IDs (touched since last dream):\n" + "\n".join(
            f"- {sid}" for sid in session_ids
        )
    else:
        sessions_block = _NO_SESSIONS_HINT
    return _PROMPT_TEMPLATE.format(
        project_slug=project_slug,
        today_iso=today_iso,
        sessions_block=sessions_block,
    )
