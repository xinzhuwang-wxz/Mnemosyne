"""LLM-based memory extraction pipeline for Mnemosyne.

Inspired by Claude Code's ``extractMemories.ts`` and OpenViking's
``MemoryExtractor``.  Feeds a conversation transcript to an LLM which
calls tools to record durable facts.  The extractor does **not** write
directly — the caller receives a list of ``ExtractResult`` objects and
decides what to persist.

Design principles (Claude Code style)
--------------------------------------
- **Derivability principle**: don't save what's derivable from code you
  can re-read.  Save *intent, preferences, constraints, decisions*.
- **Self-contained entries**: 1–3 sentences, readable without context.
- **Confidence scoring**: 0.0–1.0 reflecting how explicitly the user
  stated something vs. how much inference was involved.
- **De-duplication**: the caller provides *existing_memories* so the
  LLM can decide whether to create, append, or skip.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from .config import Config, ExtractionConfig, ModelConfig
from .config import load as load_config

logger = logging.getLogger("mnemosyne.extractor")

# ──────────────────────────────────────────────────────────────────────
# Data model
# ──────────────────────────────────────────────────────────────────────


@dataclass
class ExtractResult:
    """A single memory the extractor wants to persist (or skip)."""

    category: str
    """Category key: user, project, tool, person, topic, org, event."""

    path: str
    """Target memory file name, e.g. ``user-preferences.md``."""

    content: str
    """1–3 sentence, self-contained memory entry."""

    tags: list[str] = field(default_factory=list)
    """Tags for the entry (without ``#`` prefix)."""

    action: str = "append"
    """One of: ``create``, ``append``, ``skip``."""

    confidence: float = 0.5
    """0.0–1.0 — how confident the extractor is in this fact."""

    reason: str = ""
    """Brief explanation of why this memory was extracted (or skipped)."""

    existing_path: str = ""
    """If *action* is ``append``, the existing file path to append to."""


# ──────────────────────────────────────────────────────────────────────
# Category → path mapping (from store/files.py VALID_PREFIXES)
# ──────────────────────────────────────────────────────────────────────

CATEGORY_TO_PREFIX: dict[str, str] = {
    "user": "user",
    "project": "project",
    "tool": "tool",
    "person": "person",
    "topic": "topic",
    "org": "org",
    "event": "event",
}

KNOWN_PATHS: dict[str, str] = {
    "user-profile": "user-profile.md",
    "user-preferences": "user-preferences.md",
}

# ──────────────────────────────────────────────────────────────────────
# Tool definitions (the LLM calls these to emit memories)
# ──────────────────────────────────────────────────────────────────────

WRITE_MEMORY_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "write_memory",
        "description": (
            "Record a durable memory extracted from the conversation. "
            "Call this once per distinct fact you want Mnemosyne to remember."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": [
                        "user",
                        "project",
                        "tool",
                        "person",
                        "topic",
                        "org",
                        "event",
                    ],
                    "description": (
                        "Category of the memory:\n"
                        "- user: the user's identity, background, skills, preferences, habits\n"
                        "- project: details about a project (repo name, purpose, conventions, decisions)\n"
                        "- tool: a tool/library the user or project uses\n"
                        "- person: information about a third party (not the user)\n"
                        "- topic: insights, domain knowledge, facts about a subject\n"
                        "- org: the user's organization, team, company\n"
                        "- event: meetings, deadlines, time-sensitive information"
                    ),
                },
                "path": {
                    "type": "string",
                    "description": (
                        "Target memory file name, e.g. 'user-preferences.md'. "
                        "Use kebab-case, one of the known prefixes: "
                        "user-, project-, tool-, person-, topic-, org-, event-. "
                        "Append '.md'. Prefer existing paths when given."
                    ),
                },
                "content": {
                    "type": "string",
                    "description": (
                        "The memory content as 1-3 self-contained sentences. "
                        "Must be understandable without surrounding conversation "
                        "context. Use declarative, factual language. "
                        "Do NOT save facts derivable from code (e.g. 'this project "
                        "uses Python' if there's a pyproject.toml). "
                        "Save intent: preferences, constraints, decisions, rationale."
                    ),
                },
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "Tags for the entry (lowercase, no # prefix). "
                        "Use existing tags when appending to an existing file."
                    ),
                },
                "action": {
                    "type": "string",
                    "enum": ["create", "append", "skip"],
                    "description": (
                        "- create: this is a brand-new memory file\n"
                        "- append: add to an existing memory file (provide existing_path)\n"
                        "- skip: explicitly decide this fact shouldn't be saved"
                    ),
                },
                "confidence": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "description": (
                        "How confident are you in this memory?\n"
                        "- 0.9–1.0: user explicitly stated this.\n"
                        "- 0.7–0.89: strongly implied, clear from context.\n"
                        "- 0.5–0.69: reasonable inference, some ambiguity.\n"
                        "- 0.3–0.49: weak signal, worth noting but low confidence.\n"
                        "- 0.0–0.29: speculative, save only if action is 'skip'."
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": (
                        "One-line explanation of why this memory is being recorded "
                        "(or why it's being skipped). Include what evidence "
                        "supports the confidence level."
                    ),
                },
                "existing_path": {
                    "type": "string",
                    "description": (
                        "Required when action='append'. The existing file path "
                        "this entry should be appended to."
                    ),
                },
            },
            "required": ["category", "path", "content", "tags", "action", "confidence", "reason"],
        },
    },
}

# ──────────────────────────────────────────────────────────────────────
# System prompt (Claude Code style)
# ──────────────────────────────────────────────────────────────────────

EXTRACTOR_SYSTEM_PROMPT = """You are a memory extraction agent for Mnemosyne. Your job is to read a conversation transcript and identify durable, non-derivable facts that are worth remembering long-term.

## What to save
- **User identity & background**: name, role, company, skills, experience level, interests.
- **Preferences & constraints**: coding style, preferred tools, communication norms, working hours, avoidances.
- **Decisions & rationale**: why a choice was made, what alternatives were considered.
- **Project details**: repository purpose, conventions, architecture decisions, naming patterns.
- **Tool context**: what tools the user uses, versions, configuration, quirks.
- **Domain knowledge**: facts about the problem domain that were discussed.
- **Relationships**: how things connect (people to projects, tools to tasks).

## What to skip (derivability principle)
- **Things derivable from code**: if you could learn it by reading a pyproject.toml, package.json, or source file, DON'T save it. Examples: "this project uses Python", "the project has a Makefile", "linting is done with ruff" (if in config files).
- **Temporary state**: what's currently broken, what you're in the middle of debugging — unless it represents a lasting constraint.
- **Trivia**: chat pleasantries, jokes, small talk.
- **Redundant facts**: anything already covered by existing memories.
- **Transient context**: "I'm at the coffee shop", "my wifi is slow today".

## Categories and paths
- **user**: user-profile.md (identity), user-preferences.md (preferences/habits)
- **project**: project-<name>.md (one file per project)
- **tool**: tool-<name>.md (one file per tool)
- **person**: person-<name>.md (one file per person)
- **topic**: topic-<name>.md (one file per topic area)
- **org**: org-<name>.md (one file per organization)
- **event**: event-<name>.md (one file per event)

## Entry format rules
1. **Self-contained**: each entry must make sense without the original conversation. Replace "your project" with the actual project name. Replace pronouns with proper nouns.
2. **1-3 sentences**: be concise but complete.
3. **Declarative**: use factual statements, not questions or opinions.
4. **Tag appropriately**: use lowercase tags that help with retrieval.
5. **One fact per call**: call write_memory once per distinct fact.

## Confidence scoring
- 0.9-1.0: user explicitly stated it ("I prefer tabs over spaces")
- 0.7-0.89: strongly implied by user statements
- 0.5-0.69: reasonable inference from context
- 0.3-0.49: weak signal, speculative

For each memory you want to save, call the `write_memory` tool. If you find nothing worth saving, call `write_memory` with action="skip" and explain why.

## Deduplication
When existing memories are provided, compare against them:
- If a fact already exists in an existing memory, action="skip" with a clear reason.
- If a fact updates/refines an existing memory, action="append" to the existing path.
- If a fact is new and fits an existing file, action="append" to that file.
- If a fact is new and no suitable file exists, action="create" a new file path.
"""


def _build_user_prompt(
    messages: list[dict[str, Any]],
    existing_memories: dict[str, list[str]] | None = None,
) -> str:
    """Build the user prompt from conversation messages and optional existing memories."""
    parts: list[str] = []

    # Conversation transcript
    parts.append("## Conversation transcript\n")
    for i, msg in enumerate(messages):
        role = msg.get("role", "unknown")
        content = msg.get("content", "")
        if isinstance(content, list):
            # Handle multimodal content blocks — extract text
            text_parts = []
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    text_parts.append(block.get("text", ""))
            content = "\n".join(text_parts)
        parts.append(f"[{i}] **{role}**: {content}")

    # Existing memories for dedup
    if existing_memories:
        parts.append("\n## Existing memories (for deduplication)\n")
        for path, entries in existing_memories.items():
            parts.append(f"\n### {path}")
            for entry in entries:
                parts.append(f"- {entry}")
    else:
        parts.append("\n## Existing memories\n(None provided — this is the first extraction.)")

    parts.append(
        "\n## Instructions\n"
        "Analyze the conversation above. For each durable, non-derivable fact you find, "
        "call the `write_memory` tool. If there are no new facts worth saving, "
        "call `write_memory` once with action='skip' and explain why."
    )

    return "\n".join(parts)


# ──────────────────────────────────────────────────────────────────────
# MemoryExtractor
# ──────────────────────────────────────────────────────────────────────


class MemoryExtractor:
    """LLM-based memory extraction from conversation transcripts.

    Parameters
    ----------
    config:
        Optional config override.  If not provided, loaded from
        ``~/.mnemosyne/config.toml`` via :func:`mnemosyne.config.load`.
    model_config:
        Optional per-call model override.
    """

    def __init__(
        self,
        config: Config | None = None,
        model_config: ModelConfig | None = None,
    ) -> None:
        self._config = config or load_config()
        self._extraction_cfg: ExtractionConfig = self._config.extraction
        self._model_cfg: ModelConfig | None = model_config

    # ── Public API ───────────────────────────────────────────────────

    def extract(
        self,
        messages: list[dict[str, Any]],
        existing_memories: dict[str, list[str]] | None = None,
    ) -> list[ExtractResult]:
        """Extract durable memories from a conversation transcript.

        Parameters
        ----------
        messages:
            List of message dicts with ``role`` and ``content`` keys
            (OpenAI-compatible format).  The typical use-case is to pass
            a full conversation transcript (user + assistant turns).
        existing_memories:
            Optional mapping of ``path → list of entry bodies`` for
            deduplication.  The LLM uses this to avoid re-extracting
            already-known facts.

        Returns
        -------
        list[ExtractResult]
            Extracted memories with ``action`` set to ``create``,
            ``append``, or ``skip``.  The caller is responsible for
            actually persisting entries via ``Mnemosyne.write()``.
        """
        if not messages:
            logger.debug("extract: no messages provided, returning empty list")
            return []

        if not self._extraction_cfg.enabled:
            logger.info("extraction disabled in config — skipping")
            return []

        model_cfg = self._resolve_model()
        if model_cfg is None:
            logger.warning("no LLM configured for extraction — returning empty list")
            return []

        user_prompt = _build_user_prompt(messages, existing_memories)

        try:
            tool_calls = self._call_llm(model_cfg, user_prompt)
        except Exception as exc:
            logger.error("LLM call failed during extraction: %s", exc)
            return []  # Graceful degradation

        results = self._parse_tool_calls(tool_calls)
        logger.info("extracted %d memory actions from %d messages", len(results), len(messages))
        return results

    # ── Private helpers ──────────────────────────────────────────────

    def _resolve_model(self) -> ModelConfig | None:
        """Resolve which model config to use. Returns None if no LLM available."""
        if self._model_cfg is not None:
            return self._model_cfg
        cfg = self._config.model_for("extractor")
        if cfg is None or not cfg.model:
            return None
        return cfg

    def _call_llm(self, model_cfg: ModelConfig, user_prompt: str) -> list[dict[str, Any]]:
        """Call the LLM via litellm with tool-calling. Returns raw tool call dicts."""
        api_key = self._config.resolve_api_key(model_cfg)
        if not api_key:
            return []  # short-circuit BEFORE importing litellm

        import litellm

        litellm.suppress_debug_info = True

        kwargs: dict[str, Any] = {
            "model": model_cfg.model,
            "messages": [
                {"role": "system", "content": EXTRACTOR_SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "tools": [WRITE_MEMORY_TOOL],
            "tool_choice": "auto",
        }

        if api_key:
            kwargs["api_key"] = api_key
        if model_cfg.base_url:
            kwargs["api_base"] = model_cfg.base_url
        if model_cfg.max_tokens is not None:
            kwargs["max_tokens"] = model_cfg.max_tokens

        # Allow multiple tool iterations (litellm handles tool_choice="auto" loops)
        max_iterations = self._extraction_cfg.max_tool_iterations
        collected_calls: list[dict[str, Any]] = []

        response = litellm.completion(**kwargs)

        # Collect tool calls from the response
        for choice in response.choices:
            message = choice.message
            if message.tool_calls:
                for tc in message.tool_calls:
                    collected_calls.append(
                        {
                            "id": tc.id if hasattr(tc, "id") else "",
                            "name": tc.function.name if hasattr(tc, "function") else "",
                            "arguments": tc.function.arguments if hasattr(tc, "function") else "{}",
                        }
                    )

        # Handle multi-turn tool use if the LLM requests more iterations
        # (some providers return tool calls that need responses)
        iteration = 1
        while collected_calls and iteration < max_iterations:
            # Check if the last message has a finish_reason indicating stop
            finish = response.choices[0].finish_reason if response.choices else "stop"
            if finish == "stop" or finish == "end_turn":
                break

            # Build assistant message with tool calls for the next turn
            messages = list(kwargs["messages"])
            assistant_msg: dict[str, Any] = {"role": "assistant", "content": None}
            assistant_tool_calls = []
            for tc in collected_calls[-len(response.choices[0].message.tool_calls or []) :]:
                assistant_tool_calls.append(
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]},
                    }
                )
            if assistant_tool_calls:
                assistant_msg["tool_calls"] = assistant_tool_calls

            # Add dummy tool results so the LLM can continue
            tool_msgs = []
            for tc in assistant_tool_calls:
                tool_msgs.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps({"status": "recorded", "action": "pending"}),
                    }
                )

            kwargs["messages"] = messages + [assistant_msg] + tool_msgs
            response = litellm.completion(**kwargs)

            for choice in response.choices:
                message = choice.message
                if message.tool_calls:
                    for tc in message.tool_calls:
                        collected_calls.append(
                            {
                                "id": tc.id if hasattr(tc, "id") else "",
                                "name": tc.function.name if hasattr(tc, "function") else "",
                                "arguments": tc.function.arguments
                                if hasattr(tc, "function")
                                else "{}",
                            }
                        )

            iteration += 1

        return collected_calls

    def _parse_tool_calls(self, raw_calls: list[dict[str, Any]]) -> list[ExtractResult]:
        """Parse raw LLM tool calls into ExtractResult objects."""
        results: list[ExtractResult] = []
        for call in raw_calls:
            if call.get("name") != "write_memory":
                continue
            try:
                args: dict[str, Any] = json.loads(call["arguments"])
            except (json.JSONDecodeError, TypeError):
                logger.warning("failed to parse tool call arguments: %s", call.get("arguments", ""))
                continue

            try:
                result = ExtractResult(
                    category=str(args.get("category", "")),
                    path=str(args.get("path", "")),
                    content=str(args.get("content", "")),
                    tags=[str(t) for t in args.get("tags", [])],
                    action=str(args.get("action", "skip")),
                    confidence=float(args.get("confidence", 0.5)),
                    reason=str(args.get("reason", "")),
                    existing_path=str(args.get("existing_path", "")),
                )
            except (ValueError, TypeError) as exc:
                logger.warning("invalid tool call arguments: %s — %s", args, exc)
                continue

            # Validate action
            if result.action not in ("create", "append", "skip"):
                logger.warning("unknown action %r — defaulting to skip", result.action)
                result.action = "skip"

            # Validate category
            if result.category not in CATEGORY_TO_PREFIX:
                logger.warning("unknown category %r — defaulting to topic", result.category)
                result.category = "topic"

            # Ensure path ends with .md
            if result.action in ("create", "append") and not result.path.endswith(".md"):
                result.path = result.path + ".md"

            results.append(result)

        # If no tool calls at all, return a single skip result
        if not results:
            results.append(
                ExtractResult(
                    category="topic",
                    path="",
                    content="",
                    tags=[],
                    action="skip",
                    confidence=0.0,
                    reason="LLM returned no tool calls — nothing to extract.",
                )
            )

        return results


# ──────────────────────────────────────────────────────────────────────
# Convenience function
# ──────────────────────────────────────────────────────────────────────


def extract(
    messages: list[dict[str, Any]],
    existing_memories: dict[str, list[str]] | None = None,
    *,
    config: Config | None = None,
    model_config: ModelConfig | None = None,
) -> list[ExtractResult]:
    """Extract durable memories from a conversation transcript.

    Convenience wrapper around :class:`MemoryExtractor`.

    Parameters
    ----------
    messages:
        Conversation messages (OpenAI-compatible format).
    existing_memories:
        Existing memory entries for deduplication, keyed by path.
    config:
        Optional :class:`Config` override.
    model_config:
        Optional per-call model override.

    Returns
    -------
    list[ExtractResult]
    """
    extractor = MemoryExtractor(config=config, model_config=model_config)
    return extractor.extract(messages, existing_memories)
