"""α distillation prompt template + notes-window slicer.

Per spec §3.4 (chapter 4.4): single-shot LLM is given a manifest of existing
project + user memories, the recent (post-cursor) session notes, and strict
output constraints (tool calls only, layer="project" only, no secrets).

Prompt is INTENTIONALLY fixed — not user-configurable. Customizing it per-call
opens prompt-injection / behavior-drift surface. Configurable knobs are
structured ([alpha].min_confidence, max_input_tokens, model, etc.).
"""

from __future__ import annotations

from . import cost


_PROMPT_TEMPLATE = """\
You are a memory extractor for project `{project_slug}`. Decide what is worth
persisting from the recent session notes to long-term project memory.

## Today
{today_iso}

## Existing project memories (manifest)
{project_manifest_or_empty}

## Existing user memories (do not duplicate; do not write here)
{user_manifest_or_empty}

## Recent session notes (since last distillation, tail-truncated)
{notes_window}

## Output via tool calls only. No prose.

Constraints:
- Call `write_memory(layer="project", path, content, tags, confidence)` for new entries.
- Call `supersede(old_id, new_content, reason)` to replace outdated entries.
- Skip entirely if nothing durable; output zero tool calls.
- Convert relative dates ("yesterday", "last week") to absolute (reference: {today_iso}).
- Do NOT write secrets (API keys, tokens, passwords, OAuth, .env values).
- Confidence ≥ 0.7 only; below threshold → skip.
"""


def build_distill_prompt(
    *,
    project_slug: str,
    today_iso: str,
    project_manifest: str,
    user_manifest: str,
    notes_window: str,
) -> str:
    return _PROMPT_TEMPLATE.format(
        project_slug=project_slug,
        today_iso=today_iso,
        project_manifest_or_empty=project_manifest.strip() or "_(none)_",
        user_manifest_or_empty=user_manifest.strip() or "_(none)_",
        notes_window=notes_window,
    )


def slice_notes_window(notes_content: str, *, cursor_bytes: int, max_tokens: int) -> str:
    """Slice the post-cursor portion of notes_content, then tail-truncate to
    max_tokens. Tail-truncate (not head-truncate) because newest content is
    most valuable — losing the head is acceptable for distillation."""
    if cursor_bytes <= 0:
        post = notes_content
    else:
        try:
            encoded = notes_content.encode("utf-8")
            post = encoded[cursor_bytes:].decode("utf-8", errors="ignore")
        except (UnicodeDecodeError, IndexError):
            post = notes_content

    if not post:
        return ""

    # Tail-truncate to max_tokens
    tokens = cost.count_tokens(post)
    if tokens <= max_tokens:
        return post

    # Need to drop from the head until under cap. Approximate via char ratio.
    # Iterate halving from front until under cap (≤ ~5 iterations).
    text = post
    while cost.count_tokens(text) > max_tokens and len(text) > 100:
        cut = len(text) // 2
        text = text[cut:]
    # Final precise truncate from the tail end (keep last max_tokens tokens)
    # NOTE: cost.truncate_to_tokens keeps the HEAD; for tail-keep we must
    # do enc.encode + slice from end + decode.
    if cost.count_tokens(text) > max_tokens:
        from .cost import _enc as _enc_fn
        enc = _enc_fn()
        ids = enc.encode(text)
        text = enc.decode(ids[-max_tokens:])
    return text
