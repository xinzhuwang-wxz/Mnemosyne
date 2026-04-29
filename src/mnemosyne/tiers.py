"""Per-entry tier storage — L0 / L1 / L2 token-economic content layers.

L0 (~20 tokens, 1 sentence)  → ``.tiers/{entry_id}.l0.md``
L1 (~150-200 tokens, 2-3 paragraphs) → ``.tiers/{entry_id}.l1.md``
L2 (full body) → entry body in the canonical markdown file (no separate file)

Generation is **lazy**: tier files are written on first request and cached.
LLM-backed when ``Config.models.default`` is configured; otherwise
deterministic truncation (sentence + paragraph head) is used.
"""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path

from . import paths

logger = logging.getLogger("mnemosyne.tiers")

_TOKEN_CACHE: dict[str, dict[str, int]] = {}
_TOKEN_CACHE_LOCK = threading.Lock()

L0_TARGET_TOKENS = 20
L1_TARGET_TOKENS = 200


def _tiers_dir() -> Path:
    d = paths.memory_dir() / ".tiers"
    d.mkdir(exist_ok=True)
    return d


def _l0_path(entry_id: str) -> Path:
    return _tiers_dir() / f"{entry_id}.l0.md"


def _l1_path(entry_id: str) -> Path:
    return _tiers_dir() / f"{entry_id}.l1.md"


# ── Public API ──────────────────────────────────────────────────────


def get_l0(entry_id: str, body: str) -> str:
    cached = _l0_path(entry_id)
    if cached.exists():
        return cached.read_text(encoding="utf-8").strip()
    abstract = _generate_l0(body)
    cached.write_text(abstract, encoding="utf-8")
    return abstract


def get_l1(entry_id: str, body: str) -> str:
    cached = _l1_path(entry_id)
    if cached.exists():
        return cached.read_text(encoding="utf-8").strip()
    overview = _generate_l1(body)
    cached.write_text(overview, encoding="utf-8")
    return overview


def count_tokens(entry_id: str, tier: str, body: str) -> int:
    """Return token count for a tier, cached per entry_id."""
    with _TOKEN_CACHE_LOCK:
        cache_entry = _TOKEN_CACHE.setdefault(entry_id, {})
        if tier in cache_entry:
            return cache_entry[tier]
    import tiktoken

    enc = tiktoken.get_encoding("cl100k_base")
    if tier == "L0":
        text = get_l0(entry_id, body)
    elif tier == "L1":
        text = get_l1(entry_id, body)
    else:
        text = body
    n = len(enc.encode(text))
    with _TOKEN_CACHE_LOCK:
        _TOKEN_CACHE.setdefault(entry_id, {})[tier] = n
    return n


def invalidate(entry_id: str) -> None:
    """Remove cached L0/L1 for entry_id."""
    for p in (_l0_path(entry_id), _l1_path(entry_id)):
        if p.exists():
            p.unlink()
    with _TOKEN_CACHE_LOCK:
        _TOKEN_CACHE.pop(entry_id, None)  # also clear token cache


def warm_all(verbose: bool = False) -> tuple[int, int]:
    from .store import files as _files

    l0_count = 0
    l1_count = 0
    for f in _files.list_memory_files():
        for entry in _files.read_file(f).entries:
            if not _l0_path(entry.id).exists():
                get_l0(entry.id, entry.body)
                l0_count += 1
            if not _l1_path(entry.id).exists():
                get_l1(entry.id, entry.body)
                l1_count += 1
            if verbose:
                logger.info("warmed tiers for %s", entry.id)
    return l0_count, l1_count


# ── Generators ──────────────────────────────────────────────────────


def _generate_l0(body: str) -> str:
    text = _try_llm_l0(body)
    if text:
        return text.strip()
    return _deterministic_l0(body)


def _generate_l1(body: str) -> str:
    text = _try_llm_l1(body)
    if text:
        return text.strip()
    return _deterministic_l1(body)


def _deterministic_l0(body: str) -> str:
    """First sentence, truncated to ~20 tokens (approx 80 chars)."""
    sentences = re.split(r"(?<=[.!?])\s+", body.strip(), maxsplit=1)
    s = sentences[0] if sentences else body
    return s[:80].rstrip() + ("..." if len(s) > 80 else "")


def _deterministic_l1(body: str) -> str:
    """First paragraph(s) up to ~200 tokens (approx 800 chars)."""
    paragraphs = body.strip().split("\n\n")
    out = []
    char_budget = 800
    for para in paragraphs:
        if not para.strip():
            continue
        if char_budget - len(para) < 0:
            out.append(para[:char_budget].rstrip() + "...")
            break
        out.append(para)
        char_budget -= len(para)
    return "\n\n".join(out)


def _try_llm_l0(body: str) -> str | None:
    from .config import load

    cfg = load()
    model_cfg = cfg.model_for("default")
    if model_cfg is None or not model_cfg.model:
        return None
    api_key = cfg.resolve_api_key(model_cfg)
    if not api_key:
        return None  # short-circuit BEFORE importing litellm

    try:
        import litellm  # type: ignore[import-not-found]

        litellm.suppress_debug_info = True
        prompt = (
            f"Summarize the following memory entry in EXACTLY one sentence "
            f"of at most {L0_TARGET_TOKENS} tokens. No preamble, just the sentence:\n\n"
            f"{body[:2000]}"
        )
        kwargs = {
            "model": model_cfg.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 60,
            "api_key": api_key,
        }
        if model_cfg.base_url:
            kwargs["api_base"] = model_cfg.base_url
        response = litellm.completion(**kwargs)
        content = response.choices[0].message.content
        return content.strip() if content else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("LLM L0 generation failed; falling back: %s", exc)
        return None


def _try_llm_l1(body: str) -> str | None:
    from .config import load

    cfg = load()
    model_cfg = cfg.model_for("default")
    if model_cfg is None or not model_cfg.model:
        return None
    api_key = cfg.resolve_api_key(model_cfg)
    if not api_key:
        return None  # short-circuit BEFORE importing litellm

    try:
        import litellm  # type: ignore[import-not-found]

        litellm.suppress_debug_info = True
        prompt = (
            f"Summarize the following memory entry in 2-3 paragraphs, ~{L1_TARGET_TOKENS} "
            f"tokens total.  Preserve key facts, drop fluff:\n\n{body[:4000]}"
        )
        kwargs = {
            "model": model_cfg.model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 400,
            "api_key": api_key,
        }
        if model_cfg.base_url:
            kwargs["api_base"] = model_cfg.base_url
        response = litellm.completion(**kwargs)
        content = response.choices[0].message.content
        return content.strip() if content else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("LLM L1 generation failed; falling back: %s", exc)
        return None


# ── Backward-compat shims (old API used by rebuild_memory_index) ────


def generate_abstract(text: str) -> str:
    """Backward-compat: return a deterministic L0 for arbitrary text (no caching)."""
    return _deterministic_l0(text)


def generate_overview(text: str) -> str:
    """Backward-compat: return a deterministic L1 for arbitrary text (no caching)."""
    return _deterministic_l1(text)
