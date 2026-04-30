"""α — single-shot LLM distillation hot path (v2.0-alpha).

Pipeline:
  observe_turn → append note → check threshold
                    │
                    ├─ no: return (zero LLM)
                    └─ yes: dispatch_async(state, ctx)  (fire-and-forget Thread)
                              │
                              ├─ in_progress?  → stash pending_context (overwrite)
                              └─ no:
                                  thread → distill_sync → apply ExtractResults
                                  → cursor advance → finally: re-dispatch pending

Drain on session end awaits all in_flight Threads (60s timeout).

NO scheduler.tick(), NO β agent loop, NO Claude Code hook integration here —
those land in v2.0-beta and v2.0-integrations respectively.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class _AlphaState:
    """Per-_SessionCtx in-memory closure-scoped state."""

    in_progress: bool = False
    pending_context: Any = None
    in_flight_threads: list[threading.Thread] = field(default_factory=list)
    turns_since_distill: int = 0
    last_distill_ts: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock)


def should_distill(
    *,
    state: _AlphaState,
    notes_size: int,
    bytes_threshold: int,
    turns_threshold: int,
    minutes_threshold: int,
) -> bool:
    """True if any threshold is hit. Spec §3.3 / chapter 4.3."""
    if notes_size >= bytes_threshold:
        return True
    if state.turns_since_distill >= turns_threshold:
        return True
    if state.last_distill_ts > 0:
        elapsed_min = (time.time() - state.last_distill_ts) / 60.0
        if elapsed_min >= minutes_threshold:
            return True
    return False


from pathlib import Path
import frontmatter

from . import index_cap, layers


def build_manifest(*, layer: str, slug: str | None = None) -> str:
    """Read layer's .index.md (truncated) + frontmatter descriptions of its
    *.md files. Returns empty string if layer has no content yet."""
    if layer == "user":
        base = layers.user_dir()
    elif layer == "project":
        if slug is None:
            return ""
        base = layers.project_memory_dir(slug)
    else:
        return ""

    if not base.is_dir():
        return ""

    parts: list[str] = []

    index = base / ".index.md"
    if index.exists():
        raw = index.read_text(encoding="utf-8")
        parts.append(index_cap.truncate_index(raw).content)

    for md in sorted(base.glob("*.md")):
        if md.name == ".index.md":
            continue
        try:
            post = frontmatter.load(md)
            desc = post.metadata.get("description", "")
            if desc:
                parts.append(f"- {md.name}: {desc}")
            else:
                parts.append(f"- {md.name}")
        except (OSError, ValueError):
            continue

    return "\n".join(parts).strip()


def has_explicit_writes_since(session, since_ts: float) -> bool:
    """Skip α if agent already explicitly wrote during the cursor → now window
    (spec §3.3 / chapter 4.3 mutex). Thin wrapper around Session's
    explicit_writes_since for symmetry with other α helpers."""
    writes = session.explicit_writes_since(since_ts)
    return len(writes) > 0


from . import cost


def _invoke_llm(prompt: str, model: str) -> dict:
    """Indirect LLM call so tests can monkeypatch this single symbol.

    Production path: routes through v1's MemoryExtractor (which uses litellm).
    Returns dict with keys: tool_calls (list), input_tokens (int), output_tokens (int).
    """
    from .extractor import MemoryExtractor
    from .config import load as load_config

    cfg = load_config()
    me = MemoryExtractor(cfg)
    # MemoryExtractor stores its config as self._config (NOT self.cfg).
    # _resolve_model() handles the default-model fallback internally.
    model_cfg = me._resolve_model()
    if model_cfg is None:
        return {"tool_calls": [], "input_tokens": 0, "output_tokens": 0}
    raw_calls = me._call_llm(model_cfg, prompt)
    in_toks = cost.count_tokens(prompt)
    import json as _json
    out_text = _json.dumps(raw_calls)
    out_toks = cost.count_tokens(out_text)
    return {"tool_calls": raw_calls, "input_tokens": in_toks, "output_tokens": out_toks}


def call_alpha(
    *,
    prompt: str,
    model: str,
    max_input_tokens: int,
    max_output_tokens: int,
) -> dict:
    """Pre-call truncate prompt, invoke LLM, return raw tool_calls + usage.

    Caller is responsible for post-call cost check (estimate_cost) — this
    function just enforces the input-token cap and surfaces usage."""
    truncated = cost.truncate_to_tokens(prompt, max_input_tokens)
    result = _invoke_llm(truncated, model)
    return result


from . import events


def call_alpha_with_caps(
    *,
    prompt: str,
    model: str,
    max_input_tokens: int,
    max_output_tokens: int,
    cost_cap_usd: float,
) -> dict:
    """call_alpha + post-call cost cap. If actual cost > cap, reject results
    and emit `alpha_cost_capped` event. Caller must NOT advance cursor when
    rejected_for_cost is True."""
    raw = call_alpha(
        prompt=prompt, model=model,
        max_input_tokens=max_input_tokens,
        max_output_tokens=max_output_tokens,
    )
    actual_cost = cost.estimate_cost(
        model,
        input_tokens=raw.get("input_tokens", 0),
        output_tokens=raw.get("output_tokens", 0),
    )
    if actual_cost > cost_cap_usd:
        events.emit(
            "alpha_cost_capped",
            model=model,
            input_tokens=raw.get("input_tokens", 0),
            output_tokens=raw.get("output_tokens", 0),
            actual_cost_usd=round(actual_cost, 4),
            cost_cap_usd=cost_cap_usd,
        )
        return {
            "tool_calls": [],
            "input_tokens": raw.get("input_tokens", 0),
            "output_tokens": raw.get("output_tokens", 0),
            "actual_cost_usd": actual_cost,
            "rejected_for_cost": True,
        }
    return {
        "tool_calls": raw.get("tool_calls", []),
        "input_tokens": raw.get("input_tokens", 0),
        "output_tokens": raw.get("output_tokens", 0),
        "actual_cost_usd": actual_cost,
    }
