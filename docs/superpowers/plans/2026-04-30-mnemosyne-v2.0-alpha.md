# Mnemosyne v2.0-alpha Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add α single-shot LLM distillation hot path on top of the v2.0-foundation data layer. Sessions automatically distill notes → project-layer memories at byte/turn/time thresholds, behind 3 gates (permissions / secrets / confidence) with pre-call token truncation + post-call cost rejection + closure-scoped state machine (trailing-run merge, drain-on-exit).

**Architecture:** New `alpha.py` module owns the distill orchestrator. Threshold detection inside `_SessionCtx.observe_turn` triggers fire-and-forget Thread dispatch; in-memory `_AlphaState` (in_progress / pending / in_flight) coalesces overlapping triggers into a single trailing-run; cursor advances on success only; mutex check skips α when explicit_writes recorded between cursor and now. Reuses v1's `MemoryExtractor` for the LLM call.

**Tech Stack:** Python 3.11+ stdlib `threading` (no asyncio assumption — keeps SDK sync-friendly), `litellm` (already optional v1 dep), `tiktoken` (token estimation, already a v1 dep). Tests mock litellm via `monkeypatch.setattr(MemoryExtractor, '_call_llm', ...)`.

**Spec reference:** `docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md` chapter 4 (§3 in spec). v2.0-alpha owns lines 4.1–4.7 except the integration paths (§5 / chapter 6 — that's v2.0-integrations).

**Branch:** `v2.0-alpha` (forked from v2.0-foundation tip `aa66636`). 15 tasks. Final commit bumps version to `2.0.0a2`.

**Codebase pre-conditions** (verified against actual v2.0-foundation tip — DO NOT improvise these):
- `_SessionCtx` (in `src/mnemosyne/__init__.py:657-735`) stores the parent Mnemosyne instance as `self._outer`, NOT `_outer_self`. The session is `self._sess` (set in `__enter__`).
- `_SessionCtx` does NOT have a `self._project_slug` attribute — get the slug via `self._sess.project_slug` instead (Session dataclass exposes it as a public attribute).
- `MemoryExtractor` (in `src/mnemosyne/extractor.py:306-402`) stores config as `self._config`, NOT `self.cfg`. `MemoryExtractor._resolve_model()` already handles default-model fallback internally — call it without any `or` chain.
- `paths.memory_dir()` redirects to `projects/<slug>/memory/` only after the migration marker has `status: "migrated"`. In α tests using fresh `tmp_path`, no migration has happened (status is "no_v1") — so `paths.memory_dir()` returns `tmp/memory/`. The applier MUST write to `layers.project_memory_dir(slug)` directly to land in the correct slug-keyed location.

**Out of scope (deferred):**
- β mini agent loop / dream consolidation → v2.0-beta
- `scheduler.tick()` cross-process scheduler → v2.0-beta
- Claude Code hook CLI / MCP new tools / `setup-claude-code` → v2.0-integrations
- User-layer FTS indexing for `remember(layer="user")` writes → still deferred (no plan task here; documented gap remains until v2.0-integrations or v2.0-beta picks it up via a unified write path)
- `consolidate_now` MCP tool / manual α trigger CLI → v2.0-integrations

---

## Cross-cutting conventions (same as Plan A)

- Test file location: `tests/v2/`. v1 tests must stay green (164 v1 + 136 v2 = 300 baseline from foundation tip; v2.0-alpha adds new tests, doesn't break anything).
- Type hints on all new public functions; `from __future__ import annotations` at top of every new file.
- Atomic writes: reuse `store.files.atomic_write_text` for any JSON/markdown writes.
- Time source: route every `datetime.now()` / `time.time()` through a per-module `_now()` helper for monkeypatch-ability.
- `git add -f` for files in `tests/`, `docs/`, etc. (gitignored on this branch). `src/` is NOT gitignored.
- Use Python 3.11+ env (`pet-pipeline` conda env or `uv run`). The `bambooAI` conda env is 3.10 and **fails** package install — don't use it.
- TDD per task: red → green → commit. Use `@superpowers:test-driven-development` discipline.
- Plan-template lint nits in test files (unused `pytest` / `Path` etc.) are deferred to the end-of-plan cleanup sweep (Task 17). Don't fix per-task.

---

## Phase 1 — Cost & token primitives

### Task 1: `cost.py` — token estimation + model pricing

**Files:**
- Create: `src/mnemosyne/cost.py`
- Test: `tests/v2/test_cost.py`

Pure-function helpers used by α to enforce pre-call token caps and post-call USD cost caps. Pricing is hard-coded for the v2-default models (`claude-haiku-4-5` from `[alpha].model`) — α won't auto-fetch live pricing in v2.0-alpha (stretch goal).

- [ ] **Step 1.1: Write failing test**

```python
# tests/v2/test_cost.py
from __future__ import annotations
import pytest
from mnemosyne import cost


def test_count_tokens_short():
    n = cost.count_tokens("hello world")
    assert n >= 2 and n <= 5  # tiktoken cl100k_base ~ 2-3 tokens


def test_count_tokens_long():
    text = "x" * 4000  # ~1000 tokens at 4 chars/token
    n = cost.count_tokens(text)
    assert 800 <= n <= 1200


def test_count_tokens_unicode():
    # CJK is variable; just check it returns a sensible positive int
    n = cost.count_tokens("你好世界" * 10)
    assert n > 0


def test_truncate_to_tokens_under_limit():
    text = "hello world"
    out = cost.truncate_to_tokens(text, 100)
    assert out == text  # unchanged


def test_truncate_to_tokens_over_limit():
    text = "lorem ipsum " * 1000  # ~3000 tokens
    out = cost.truncate_to_tokens(text, 50)
    n = cost.count_tokens(out)
    assert n <= 50


def test_estimate_cost_haiku():
    # claude-haiku-4-5: input $1/MTok, output $5/MTok (synthetic; hard-coded
    # in cost.py and may need to be updated when prices change)
    usd = cost.estimate_cost("claude-haiku-4-5", input_tokens=1000, output_tokens=500)
    # 1000/1M * 1.0 + 500/1M * 5.0 = 0.001 + 0.0025 = 0.0035
    assert 0.003 <= usd <= 0.004


def test_estimate_cost_unknown_model_falls_back():
    """For unknown models, estimate using a default price ladder so the
    caller still gets a number rather than a crash."""
    usd = cost.estimate_cost("does-not-exist-model", input_tokens=1000, output_tokens=500)
    assert usd > 0


def test_estimate_cost_zero_tokens():
    assert cost.estimate_cost("claude-haiku-4-5", input_tokens=0, output_tokens=0) == 0.0
```

- [ ] **Step 1.2: Run — verify red**

```bash
pytest tests/v2/test_cost.py -v
```

- [ ] **Step 1.3: Implement**

```python
# src/mnemosyne/cost.py
"""Token estimation + LLM cost calculation.

Both used by α (single-shot distillation) to enforce caps:
  - pre-call: truncate prompts to fit input-token cap
  - post-call: reject if measured cost > cost_cap_usd

Tokenization uses tiktoken's cl100k_base (also used by v1 context.py for
budget accounting); good-enough proxy across Claude/OpenAI families.

Pricing table is hard-coded for v2.0-alpha. Update prices manually when
LLM vendors change them. v2.1 may add an auto-refresh from litellm's
model_cost lookup.
"""

from __future__ import annotations

# Per-model price in USD per 1M tokens. (input_per_mtok, output_per_mtok)
# Values reflect mid-2026 list prices for the main alpha-eligible models.
# Unknown models fall through to a conservative default.
_PRICE_TABLE: dict[str, tuple[float, float]] = {
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-opus-4-7": (15.00, 75.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (3.00, 12.00),
    "deepseek/deepseek-chat": (0.27, 1.10),
}
_FALLBACK_PRICE = (5.00, 20.00)  # safe-ish overestimate for unknown models


_TOKENIZER = None


def _enc():
    global _TOKENIZER
    if _TOKENIZER is None:
        import tiktoken
        _TOKENIZER = tiktoken.get_encoding("cl100k_base")
    return _TOKENIZER


def count_tokens(text: str) -> int:
    """Token count via tiktoken cl100k_base. Used as a budget proxy."""
    if not text:
        return 0
    return len(_enc().encode(text))


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Truncate text to at most max_tokens. Returns text unchanged if under."""
    if max_tokens <= 0:
        return ""
    enc = _enc()
    ids = enc.encode(text)
    if len(ids) <= max_tokens:
        return text
    return enc.decode(ids[:max_tokens])


def estimate_cost(model: str, *, input_tokens: int, output_tokens: int) -> float:
    """Estimate USD cost for a single call. Unknown models use a fallback price."""
    in_price, out_price = _PRICE_TABLE.get(model, _FALLBACK_PRICE)
    return (input_tokens / 1_000_000.0) * in_price + (output_tokens / 1_000_000.0) * out_price
```

- [ ] **Step 1.4: Run — verify green**

```bash
pytest tests/v2/test_cost.py -v
```

- [ ] **Step 1.5: Commit**

```bash
git add src/mnemosyne/cost.py
git add -f tests/v2/test_cost.py
git commit -m "feat(v2-alpha): add cost module — token + USD estimation"
```

---

## Phase 2 — Prompt construction

### Task 2: `_alpha_prompt.py` — prompt template builder

**Files:**
- Create: `src/mnemosyne/_alpha_prompt.py`
- Test: `tests/v2/test_alpha_prompt.py`

Builds the α distillation prompt per spec §3.4 (chapter 4.4): manifest of project + user memories, recent notes window (since cursor), constraints, output format. Window slicing uses byte-offset cursor to skip already-distilled content.

- [ ] **Step 2.1: Write failing test**

```python
# tests/v2/test_alpha_prompt.py
from __future__ import annotations
import pytest
from mnemosyne import _alpha_prompt as ap


def test_build_prompt_has_required_sections():
    out = ap.build_distill_prompt(
        project_slug="my-app",
        today_iso="2026-04-30",
        project_manifest="- [auth.md](auth.md) — auth notes",
        user_manifest="- [feedback.md](feedback.md) — testing prefs",
        notes_window="user: hi\nagent: hello",
    )
    assert "my-app" in out
    assert "2026-04-30" in out
    assert "auth.md" in out
    assert "feedback.md" in out
    assert "user: hi" in out
    # Constraints
    assert 'layer="project"' in out
    assert "Confidence" in out or "confidence" in out
    assert "secret" in out.lower() or "API key" in out


def test_slice_notes_window_full_when_no_cursor():
    notes_path_content = "line 1\nline 2\nline 3\n"
    window = ap.slice_notes_window(notes_path_content, cursor_bytes=0, max_tokens=1000)
    assert "line 1" in window
    assert "line 3" in window


def test_slice_notes_window_skips_below_cursor():
    notes_path_content = "PRE\n" * 50 + "POST\n" * 50  # 200 + 250 = 450 bytes
    cursor = len(("PRE\n" * 50).encode("utf-8"))  # exactly at the boundary
    window = ap.slice_notes_window(notes_path_content, cursor_bytes=cursor, max_tokens=1000)
    assert "POST" in window
    assert "PRE" not in window


def test_slice_notes_window_token_truncates_tail_kept():
    """When window is too long, keep the TAIL (newest content)."""
    notes = "OLD line\n" * 100 + "NEW tail line\n" * 5
    window = ap.slice_notes_window(notes, cursor_bytes=0, max_tokens=20)
    # Tail (NEW) preserved; OLD truncated
    assert "NEW tail" in window
    # The token cap is small so OLD lines may be lost (acceptable)


def test_build_prompt_skip_empty_user_manifest():
    out = ap.build_distill_prompt(
        project_slug="p",
        today_iso="2026-04-30",
        project_manifest="- [a.md](a.md)",
        user_manifest="",
        notes_window="x",
    )
    # An empty user_manifest is OK; section may say "_(none)_" or similar
    assert "p" in out
    assert "x" in out
```

- [ ] **Step 2.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_prompt.py -v
```

- [ ] **Step 2.3: Implement**

```python
# src/mnemosyne/_alpha_prompt.py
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
    # Final precise truncate from the tail end
    if cost.count_tokens(text) > max_tokens:
        text = cost.truncate_to_tokens(text, max_tokens)
    return text
```

- [ ] **Step 2.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_prompt.py -v
```

- [ ] **Step 2.5: Commit**

```bash
git add src/mnemosyne/_alpha_prompt.py
git add -f tests/v2/test_alpha_prompt.py
git commit -m "feat(v2-alpha): add prompt template + notes-window slicer"
```

---

## Phase 3 — α core: threshold detection, manifest, applier

### Task 3: `alpha.py` skeleton — `_AlphaState` + threshold detection

**Files:**
- Create: `src/mnemosyne/alpha.py`
- Test: `tests/v2/test_alpha_threshold.py`

The threshold detection function returns True if any of three conditions is met:
- `notes.md` size ≥ `[hooks].session_threshold_bytes`
- turns since last distillation ≥ `[hooks].session_threshold_turns`
- minutes since last distillation ≥ `[hooks].session_threshold_minutes`

`_AlphaState` is the in-memory closure-scoped state per `_SessionCtx` instance.

- [ ] **Step 3.1: Write failing test**

```python
# tests/v2/test_alpha_threshold.py
from __future__ import annotations
import time, pytest
from mnemosyne import alpha


def test_threshold_bytes_triggers():
    s = alpha._AlphaState()
    s.last_distill_ts = time.time()
    s.turns_since_distill = 0
    assert alpha.should_distill(
        state=s,
        notes_size=40_000,  # > 32KB default
        bytes_threshold=32_768,
        turns_threshold=20,
        minutes_threshold=30,
    )


def test_threshold_turns_triggers():
    s = alpha._AlphaState()
    s.last_distill_ts = time.time()
    s.turns_since_distill = 25
    assert alpha.should_distill(
        state=s, notes_size=1000,
        bytes_threshold=32_768, turns_threshold=20, minutes_threshold=30,
    )


def test_threshold_minutes_triggers():
    s = alpha._AlphaState()
    s.last_distill_ts = time.time() - 31 * 60
    s.turns_since_distill = 0
    assert alpha.should_distill(
        state=s, notes_size=1000,
        bytes_threshold=32_768, turns_threshold=20, minutes_threshold=30,
    )


def test_threshold_below_all_no_trigger():
    s = alpha._AlphaState()
    s.last_distill_ts = time.time()
    s.turns_since_distill = 5
    assert not alpha.should_distill(
        state=s, notes_size=1000,
        bytes_threshold=32_768, turns_threshold=20, minutes_threshold=30,
    )


def test_state_initial_values():
    s = alpha._AlphaState()
    assert s.in_progress is False
    assert s.pending_context is None
    assert s.in_flight_threads == []
    assert s.turns_since_distill == 0
    assert s.last_distill_ts == 0.0
```

- [ ] **Step 3.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_threshold.py -v
```

- [ ] **Step 3.3: Implement**

```python
# src/mnemosyne/alpha.py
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
    pending_context: Any = None  # latest ContextSnapshot to run after current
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
```

- [ ] **Step 3.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_threshold.py -v
```

- [ ] **Step 3.5: Commit**

```bash
git add src/mnemosyne/alpha.py
git add -f tests/v2/test_alpha_threshold.py
git commit -m "feat(v2-alpha): add alpha skeleton — _AlphaState + should_distill"
```

---

### Task 4: `alpha.py` — manifest builder

**Files:**
- Modify: `src/mnemosyne/alpha.py`
- Test: append to `tests/v2/test_alpha_prompt.py`

`build_manifest(layer)` reads `.index.md` (truncated via `index_cap.truncate_index`) and appends per-file frontmatter descriptions.

- [ ] **Step 4.1: Append failing test**

```python
# tests/v2/test_alpha_prompt.py — append

def test_build_manifest_user_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import alpha, layers
    layers.ensure_layer_dirs(slug="abc")
    udir = layers.user_dir()
    (udir / ".index.md").write_text("- [feedback.md](feedback.md) — prefs\n")
    (udir / "feedback.md").write_text("---\ndescription: testing prefs\ntags: []\n---\n")
    manifest = alpha.build_manifest(layer="user")
    assert "feedback.md" in manifest
    assert "testing prefs" in manifest


def test_build_manifest_project_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import alpha, layers
    layers.ensure_layer_dirs(slug="abc")
    pmem = layers.project_memory_dir("abc")
    (pmem / ".index.md").write_text("- [auth.md](auth.md) — auth notes\n")
    (pmem / "auth.md").write_text("---\ndescription: auth\ntags: []\n---\n")
    manifest = alpha.build_manifest(layer="project", slug="abc")
    assert "auth.md" in manifest


def test_build_manifest_empty_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import alpha, layers
    layers.ensure_layer_dirs(slug="abc")
    manifest = alpha.build_manifest(layer="user")
    assert manifest == "" or "_(none)_" in manifest
```

- [ ] **Step 4.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_prompt.py -v -k manifest
```

- [ ] **Step 4.3: Implement (append to alpha.py)**

```python
# src/mnemosyne/alpha.py — append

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
```

- [ ] **Step 4.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_prompt.py -v -k manifest
```

- [ ] **Step 4.5: Commit**

```bash
git add src/mnemosyne/alpha.py
git add -f tests/v2/test_alpha_prompt.py
git commit -m "feat(v2-alpha): add manifest builder for project/user layers"
```

---

### Task 5: `alpha.py` — explicit_writes mutex check

**Files:**
- Modify: `src/mnemosyne/alpha.py`
- Test: `tests/v2/test_alpha_mutex.py`

Per spec §3.3 (chapter 4.3): if `m.write()` / `m.supersede()` ran during the cursor → present window, the agent already explicitly wrote — skip α and advance cursor to current. Reuses `Session.explicit_writes_since(ts)` from foundation.

- [ ] **Step 5.1: Write failing test**

```python
# tests/v2/test_alpha_mutex.py
from __future__ import annotations
import time, pytest
from mnemosyne import session as session_mod, layers
from mnemosyne.alpha import has_explicit_writes_since


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def test_no_explicit_writes_returns_false():
    s = session_mod.start_session(session_id="m1")
    assert not has_explicit_writes_since(s, since_ts=0)


def test_explicit_write_after_ts_returns_true():
    s = session_mod.start_session(session_id="m2")
    cutoff = time.time()
    time.sleep(0.01)
    s.record_explicit_write(target_path="x.md", uuid="u1")
    assert has_explicit_writes_since(s, since_ts=cutoff)


def test_explicit_write_before_ts_returns_false():
    s = session_mod.start_session(session_id="m3")
    s.record_explicit_write(target_path="x.md", uuid="u1")
    cutoff = time.time() + 1  # in the future
    assert not has_explicit_writes_since(s, since_ts=cutoff)
```

- [ ] **Step 5.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_mutex.py -v
```

- [ ] **Step 5.3: Implement (append to alpha.py)**

```python
# src/mnemosyne/alpha.py — append


def has_explicit_writes_since(session, since_ts: float) -> bool:
    """Skip α if agent already explicitly wrote during the cursor → now window
    (spec §3.3 / chapter 4.3 mutex). Just a thin wrapper around Session's
    explicit_writes_since for symmetry with other α helpers."""
    writes = session.explicit_writes_since(since_ts)
    return len(writes) > 0
```

- [ ] **Step 5.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_mutex.py -v
```

- [ ] **Step 5.5: Commit**

```bash
git add src/mnemosyne/alpha.py
git add -f tests/v2/test_alpha_mutex.py
git commit -m "feat(v2-alpha): add explicit_writes mutex helper"
```

---

## Phase 4 — α core: LLM caller + caps + applier

### Task 6: `alpha.py` — α LLM caller with pre-call truncation

**Files:**
- Modify: `src/mnemosyne/alpha.py`
- Test: `tests/v2/test_alpha_caps.py`

Wraps v1's `MemoryExtractor.extract` with pre-call prompt truncation (input ≤ `[alpha].max_input_tokens`). The LLM call itself is unchanged; the wrapper exists to enforce caps + collect token counts for the post-call cost check.

- [ ] **Step 6.1: Write failing test**

```python
# tests/v2/test_alpha_caps.py
from __future__ import annotations
import pytest
from mnemosyne import alpha


def test_call_alpha_truncates_input_to_cap(monkeypatch):
    """Pre-call: prompt longer than max_input_tokens is truncated before LLM call."""
    captured: dict = {}

    def fake_call(prompt: str, model: str):
        captured["prompt_tokens"] = len(prompt.split())  # rough
        captured["prompt_text"] = prompt
        return {"tool_calls": [], "input_tokens": 100, "output_tokens": 0}

    monkeypatch.setattr(alpha, "_invoke_llm", fake_call)

    big_prompt = ("hello " * 50_000)  # well over 12k tokens
    result = alpha.call_alpha(prompt=big_prompt, model="claude-haiku-4-5",
                              max_input_tokens=1000, max_output_tokens=500)
    assert "prompt_text" in captured
    # We can't precisely assert token count without re-tokenizing, but should
    # be much shorter than original
    assert len(captured["prompt_text"]) < len(big_prompt)


def test_call_alpha_returns_usage_dict(monkeypatch):
    def fake_call(prompt: str, model: str):
        return {"tool_calls": [], "input_tokens": 50, "output_tokens": 25}

    monkeypatch.setattr(alpha, "_invoke_llm", fake_call)
    result = alpha.call_alpha(prompt="hi", model="claude-haiku-4-5",
                              max_input_tokens=1000, max_output_tokens=500)
    assert result["input_tokens"] == 50
    assert result["output_tokens"] == 25
    assert "tool_calls" in result
```

- [ ] **Step 6.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_caps.py -v -k truncates_input or test_call_alpha_returns
```

- [ ] **Step 6.3: Implement (append to alpha.py)**

```python
# src/mnemosyne/alpha.py — append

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
    # _resolve_model() already handles the default-model fallback chain via
    # config.model_for("extractor") → models["default"]; just None-check here.
    model_cfg = me._resolve_model()
    if model_cfg is None:
        return {"tool_calls": [], "input_tokens": 0, "output_tokens": 0}
    # _call_llm returns the raw tool-call list. We measure usage locally since
    # v1's extractor doesn't surface it.
    raw_calls = me._call_llm(model_cfg, prompt)
    in_toks = cost.count_tokens(prompt)
    # Output tokens estimate: serialize the tool calls and tokenize. This is
    # an approximation — Claude's actual output tokens differ slightly from
    # JSON-serialized arg length — but post-call cost cap is signal not guard
    # (money already spent), so a few-percent imprecision is fine.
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
```

- [ ] **Step 6.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_caps.py -v -k truncates_input or test_call_alpha_returns
```

- [ ] **Step 6.5: Commit**

```bash
git add src/mnemosyne/alpha.py
git add -f tests/v2/test_alpha_caps.py
git commit -m "feat(v2-alpha): add LLM caller with pre-call token truncation"
```

---

### Task 7: `alpha.py` — post-call cost cap enforcement

**Files:**
- Modify: `src/mnemosyne/alpha.py`
- Test: append to `tests/v2/test_alpha_caps.py`

After the LLM call, compute USD cost. If over `cost_cap_usd`, return empty tool_calls + emit `alpha_cost_capped` event. Cursor MUST NOT advance (so the next tick retries the same window).

- [ ] **Step 7.1: Append failing test**

```python
# tests/v2/test_alpha_caps.py — append

def test_post_call_cost_cap_rejects(monkeypatch, tmp_path):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import paths

    def expensive_call(prompt: str, model: str):
        # 1M input tokens at $1/MTok = $1, way above 0.05 cap
        return {"tool_calls": [{"name": "write_memory", "input": {}}],
                "input_tokens": 1_000_000, "output_tokens": 0}

    monkeypatch.setattr(alpha, "_invoke_llm", expensive_call)

    result = alpha.call_alpha_with_caps(
        prompt="x" * 100, model="claude-haiku-4-5",
        max_input_tokens=10_000, max_output_tokens=500,
        cost_cap_usd=0.05,
    )
    assert result["tool_calls"] == []  # rejected
    assert result.get("rejected_for_cost") is True

    # Event recorded
    import json as _json
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [_json.loads(l)["kind"] for l in lines]
    assert "alpha_cost_capped" in kinds


def test_post_call_cost_cap_accepts_under_limit(monkeypatch, tmp_path):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))

    def cheap_call(prompt: str, model: str):
        return {"tool_calls": [{"name": "write_memory", "input": {"path": "topic-x.md", "content": "x"}}],
                "input_tokens": 100, "output_tokens": 50}

    monkeypatch.setattr(alpha, "_invoke_llm", cheap_call)

    result = alpha.call_alpha_with_caps(
        prompt="x" * 100, model="claude-haiku-4-5",
        max_input_tokens=10_000, max_output_tokens=500,
        cost_cap_usd=0.05,
    )
    assert len(result["tool_calls"]) == 1
    assert not result.get("rejected_for_cost")
```

- [ ] **Step 7.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_caps.py -v -k cost_cap
```

- [ ] **Step 7.3: Implement (append to alpha.py)**

```python
# src/mnemosyne/alpha.py — append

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
```

- [ ] **Step 7.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_caps.py -v -k cost_cap
```

- [ ] **Step 7.5: Commit**

```bash
git add src/mnemosyne/alpha.py
git add -f tests/v2/test_alpha_caps.py
git commit -m "feat(v2-alpha): add post-call cost cap with event emission"
```

---

### Task 8: `alpha.py` — applier (3 gates → entries.append_entry)

**Files:**
- Modify: `src/mnemosyne/alpha.py`
- Test: `tests/v2/test_alpha_applier.py`

Each tool_call from the LLM goes through:
1. Path validation (must be under project layer)
2. permissions.allow_write(layer="project", caller="alpha")
3. secrets.scan
4. confidence ≥ `[alpha].min_confidence`
5. entries.create_file (if not exists) + entries.append_entry

Returns `(applied_count, skipped_count)`.

- [ ] **Step 8.1: Write failing test**

```python
# tests/v2/test_alpha_applier.py
from __future__ import annotations
import json, pytest
from mnemosyne import alpha, paths


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    yield


def test_applier_writes_valid_call():
    tool_calls = [{
        "name": "write_memory",
        "input": {
            "path": "topic-test.md",
            "content": "this is a fact",
            "tags": ["t"],
            "confidence": 0.9,
        }
    }]
    applied, skipped = alpha.apply_results(
        tool_calls=tool_calls,
        slug="abc",
        min_confidence=0.7,
    )
    assert applied == 1
    assert skipped == 0


def test_applier_skips_low_confidence():
    tool_calls = [{
        "name": "write_memory",
        "input": {"path": "topic-x.md", "content": "x", "confidence": 0.5}
    }]
    applied, skipped = alpha.apply_results(
        tool_calls=tool_calls, slug="abc", min_confidence=0.7,
    )
    assert applied == 0 and skipped == 1


def test_applier_blocks_secret():
    tool_calls = [{
        "name": "write_memory",
        "input": {
            "path": "topic-x.md",
            "content": f"key=ghp_{'a' * 36}",
            "confidence": 0.9,
        }
    }]
    applied, skipped = alpha.apply_results(
        tool_calls=tool_calls, slug="abc", min_confidence=0.7,
    )
    assert applied == 0 and skipped == 1
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "alpha_secret_blocked" in kinds


def test_applier_skips_invalid_layer():
    """alpha caller can only write project — user-layer tool call rejected."""
    tool_calls = [{
        "name": "write_memory",
        "input": {
            "path": "user-x.md",
            "content": "x",
            "confidence": 0.9,
            "layer": "user",  # forbidden for alpha
        }
    }]
    applied, skipped = alpha.apply_results(
        tool_calls=tool_calls, slug="abc", min_confidence=0.7,
    )
    assert applied == 0 and skipped == 1


def test_applier_emits_committed_event():
    tool_calls = [{
        "name": "write_memory",
        "input": {"path": "topic-good.md", "content": "good fact", "confidence": 0.9}
    }]
    alpha.apply_results(tool_calls=tool_calls, slug="abc", min_confidence=0.7)
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "alpha_committed" in kinds
```

- [ ] **Step 8.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_applier.py -v
```

- [ ] **Step 8.3: Implement (append to alpha.py)**

```python
# src/mnemosyne/alpha.py — append

from . import permissions, secrets


def apply_results(
    *,
    tool_calls: list[dict],
    slug: str,
    min_confidence: float,
) -> tuple[int, int]:
    """Apply each tool_call through 3 gates (permissions → secrets → confidence)
    then write via entries.create_file + entries.append_entry. Returns
    (applied_count, skipped_count). Per-tool-call failures are logged as events
    but never raise to caller."""
    applied = 0
    skipped = 0
    for tc in tool_calls:
        if tc.get("name") != "write_memory":
            # supersede / unsupported — Plan A defers; skip for now
            skipped += 1
            continue
        inp = tc.get("input", {})
        if not isinstance(inp, dict):
            skipped += 1
            continue

        # alpha caller is locked to project layer
        layer = inp.get("layer", "project")
        if layer != "project":
            events.emit("alpha_invalid_layer", layer=layer, requested=True)
            skipped += 1
            continue

        path = inp.get("path", "")
        content = inp.get("content", "")
        tags = inp.get("tags", []) or []
        confidence = float(inp.get("confidence", 0.0))

        if not path or not content:
            skipped += 1
            continue

        # Gate 1: permissions
        d = permissions.allow_write("project", path, "alpha", slug=slug)
        if not d.allowed:
            events.emit("alpha_permission_blocked", path=path, reason=d.reason)
            skipped += 1
            continue

        # Gate 2: secrets
        matches = secrets.scan(content)
        if matches:
            events.emit("alpha_secret_blocked", path=path, rule_id=matches[0].rule_id)
            skipped += 1
            continue

        # Gate 3: confidence
        if confidence < min_confidence:
            events.emit("alpha_low_confidence", path=path, confidence=confidence,
                       threshold=min_confidence)
            skipped += 1
            continue

        # Apply via v1 entries pipeline (gets free FTS indexing).
        # IMPORTANT: entries.append_entry resolves via paths.memory_dir() which
        # redirects only post-migration. In α tests using fresh tmp_path the
        # marker says "no_v1" so memory_dir() returns the legacy <root>/memory/
        # — that is NOT the slug-keyed v2 location. We pre-resolve the target
        # under layers.project_memory_dir(slug) and write directly via the
        # files module (atomic_write_text), bypassing entries.create_file's
        # path resolution while still using the same frontmatter + heading
        # format. FTS indexing is restored by a follow-up fts.upsert_file
        # call so the entry is searchable.
        try:
            target_path = layers.project_memory_dir(slug) / path
            target_path.parent.mkdir(parents=True, exist_ok=True)

            from .store import entries as _entries, files as _files, fts as _fts
            from datetime import datetime, timezone
            import frontmatter as _fm

            if not target_path.exists():
                fm = _files.default_frontmatter(
                    description="α-distilled memory",
                    tags=tags,
                )
                _files.write_file(target_path, fm, body="")
                # Register the file with FTS (matches what entries.create_file does)
                conn = _fts.connect()
                try:
                    prefix = _files.validate_prefix(path)
                    _fts.upsert_file(conn, _fts.FileRow(
                        path=path, prefix=prefix,
                        description="α-distilled memory",
                        tags=" ".join(tags), status="active",
                        entry_count=0, created=fm["created"], updated=fm["updated"],
                        needs_compact=0,
                    ))
                    conn.commit()
                finally:
                    conn.close()

            ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
            eid = _entries.make_id(ts)
            heading = _files.render_heading(
                timestamp=ts, entry_id=eid, tags=tags,
                source="alpha", confidence=confidence,
            )
            post = _fm.load(target_path)
            body = content.strip()
            new_block = (f"\n\n{heading}\n{body}\n" if post.content.strip()
                        else f"{heading}\n{body}\n")
            post.content = (post.content.rstrip() + new_block) if post.content else new_block
            post.metadata["entry_count"] = int(post.metadata.get("entry_count", 0)) + 1
            post.metadata["updated"] = _files.today()
            _files.atomic_write_text(target_path, _fm.dumps(post) + "\n")

            # Sync FTS so m.search finds the entry. fts.insert_entry takes
            # kwargs (id NOT entry_id; prefix required).
            conn = _fts.connect()
            try:
                _fts.insert_entry(
                    conn,
                    id=eid, path=path, prefix=_files.validate_prefix(path),
                    timestamp=ts, tags=" ".join(tags), content=body,
                    source="alpha", confidence=confidence,
                )
                conn.commit()
            finally:
                conn.close()

            events.emit("alpha_committed", path=path, entry_id=eid,
                       layer="project", slug=slug, confidence=confidence)
            applied += 1
        except Exception as exc:  # noqa: BLE001
            events.emit("alpha_apply_failed", path=path, error=str(exc))
            skipped += 1

    return applied, skipped
```

- [ ] **Step 8.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_applier.py -v
```

- [ ] **Step 8.5: Commit**

```bash
git add src/mnemosyne/alpha.py
git add -f tests/v2/test_alpha_applier.py
git commit -m "feat(v2-alpha): add applier — 3 gates + entries pipeline routing"
```

---

## Phase 5 — Distill orchestrator + state machine

### Task 9: `alpha.py` — `distill_sync()` orchestrator

**Files:**
- Modify: `src/mnemosyne/alpha.py`
- Test: `tests/v2/test_alpha_distill.py`

The synchronous orchestrator: read notes window → check mutex → build manifest → build prompt → call_alpha_with_caps → apply_results → advance cursor (only on success). This is the function the async dispatcher will call inside its worker thread.

- [ ] **Step 9.1: Write failing test**

```python
# tests/v2/test_alpha_distill.py
from __future__ import annotations
import json, pytest
from mnemosyne import alpha, layers, paths, session as session_mod


@pytest.fixture
def session_with_notes(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs(slug="abc")
    s = session_mod.start_session(session_id="d1", project_slug="abc")
    s.append_note("user: I prefer ripgrep over grep\n")
    s.append_note("agent: noted\n")
    return s


def test_distill_sync_calls_llm_and_applies(monkeypatch, session_with_notes, tmp_path):
    """Happy path: LLM returns a tool call, applier writes it."""
    def fake_call(prompt: str, model: str):
        return {
            "tool_calls": [{
                "name": "write_memory",
                "input": {"path": "topic-distilled.md", "content": "user prefers ripgrep", "confidence": 0.9}
            }],
            "input_tokens": 200, "output_tokens": 50,
        }
    monkeypatch.setattr(alpha, "_invoke_llm", fake_call)

    cfg = type("Cfg", (), {})()
    cfg.model = "claude-haiku-4-5"
    cfg.min_confidence = 0.7
    cfg.max_input_tokens = 12_000
    cfg.max_output_tokens = 2_000
    cfg.cost_cap_usd = 0.05

    result = alpha.distill_sync(
        session=session_with_notes,
        slug="abc",
        alpha_config=cfg,
    )
    assert result.applied == 1
    assert result.skipped == 0
    assert result.cursor_advanced is True

    # File written
    pmem = layers.project_memory_dir("abc")
    assert (pmem / "topic-distilled.md").exists()


def test_distill_sync_skips_when_explicit_writes(monkeypatch, session_with_notes):
    """Mutex: if explicit_writes recorded after cursor, α skips LLM call."""
    monkeypatch.setattr(alpha, "_invoke_llm", lambda p, m: pytest.fail("LLM should not be called"))

    session_with_notes.record_explicit_write(target_path="x.md", uuid="u1")

    cfg = type("Cfg", (), {})()
    cfg.model = "claude-haiku-4-5"
    cfg.min_confidence = 0.7
    cfg.max_input_tokens = 12_000
    cfg.max_output_tokens = 2_000
    cfg.cost_cap_usd = 0.05

    result = alpha.distill_sync(
        session=session_with_notes, slug="abc", alpha_config=cfg,
    )
    assert result.applied == 0
    assert result.skipped == 0
    assert result.skipped_for_explicit_write is True
    assert result.cursor_advanced is True  # cursor STILL advances past the explicit-write window


def test_distill_sync_no_advance_on_cost_cap(monkeypatch, session_with_notes):
    """If cost cap rejects results, cursor must NOT advance (retry next tick)."""
    def expensive(p, m):
        return {"tool_calls": [{"name": "write_memory", "input": {}}],
                "input_tokens": 5_000_000, "output_tokens": 0}
    monkeypatch.setattr(alpha, "_invoke_llm", expensive)

    cfg = type("Cfg", (), {})()
    cfg.model = "claude-haiku-4-5"
    cfg.min_confidence = 0.7
    cfg.max_input_tokens = 12_000
    cfg.max_output_tokens = 2_000
    cfg.cost_cap_usd = 0.05

    result = alpha.distill_sync(
        session=session_with_notes, slug="abc", alpha_config=cfg,
    )
    assert result.cursor_advanced is False
    assert result.rejected_for_cost is True
```

- [ ] **Step 9.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_distill.py -v
```

- [ ] **Step 9.3: Implement (append to alpha.py)**

```python
# src/mnemosyne/alpha.py — append

from datetime import datetime, timezone
from . import _alpha_prompt as _prompt


@dataclass
class DistillResult:
    applied: int = 0
    skipped: int = 0
    cursor_advanced: bool = False
    rejected_for_cost: bool = False
    skipped_for_explicit_write: bool = False


def distill_sync(*, session, slug: str, alpha_config) -> DistillResult:
    """Sync orchestrator. Pure function in the sense that all side effects
    (file writes, events) happen via existing module functions; no hidden
    state. Return value tells caller whether to advance the cursor.

    `alpha_config` is duck-typed — anything with .model, .min_confidence,
    .max_input_tokens, .max_output_tokens, .cost_cap_usd works. Production:
    pass `Mnemosyne.config.alpha`.
    """
    notes_path = session.notes_path
    if not notes_path.exists():
        return DistillResult(cursor_advanced=False)

    notes_content = notes_path.read_text(encoding="utf-8")
    cursor = session.read_cursor()
    cursor_bytes = int(cursor.get("bytes", 0))

    # Mutex: skip if explicit_writes happened after cursor's recorded ts
    # (cursor_ts is implicitly "the moment the last successful α completed";
    # we approximate with the file mtime of .cursor.json or fall back to 0)
    cursor_ts = 0.0
    cursor_path = session.cursor_path
    if cursor_path.exists():
        cursor_ts = cursor_path.stat().st_mtime
    if has_explicit_writes_since(session, since_ts=cursor_ts):
        events.emit("alpha_skipped_by_explicit_write", sid=session.session_id)
        # cursor MUST advance to current end-of-notes so the next tick doesn't
        # reconsider the same already-handled window
        session.advance_cursor(byte_offset=len(notes_content.encode("utf-8")),
                              last_uuid=cursor.get("uuid"))
        return DistillResult(skipped_for_explicit_write=True, cursor_advanced=True)

    # Build prompt window
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    project_manifest = build_manifest(layer="project", slug=slug)
    user_manifest = build_manifest(layer="user")
    notes_window = _prompt.slice_notes_window(
        notes_content,
        cursor_bytes=cursor_bytes,
        max_tokens=8000,
    )
    prompt = _prompt.build_distill_prompt(
        project_slug=slug,
        today_iso=today_iso,
        project_manifest=project_manifest,
        user_manifest=user_manifest,
        notes_window=notes_window,
    )

    events.emit("alpha_started", sid=session.session_id, slug=slug,
               cursor_bytes=cursor_bytes, notes_size=len(notes_content.encode("utf-8")))

    result = call_alpha_with_caps(
        prompt=prompt,
        model=alpha_config.model,
        max_input_tokens=alpha_config.max_input_tokens,
        max_output_tokens=alpha_config.max_output_tokens,
        cost_cap_usd=alpha_config.cost_cap_usd,
    )

    if result.get("rejected_for_cost"):
        # cursor stays put — next tick retries
        return DistillResult(rejected_for_cost=True, cursor_advanced=False)

    applied, skipped = apply_results(
        tool_calls=result.get("tool_calls", []),
        slug=slug,
        min_confidence=alpha_config.min_confidence,
    )

    # Advance cursor on success (even if applied=0; the LLM ran on this window
    # and decided nothing was worth saving)
    session.advance_cursor(byte_offset=len(notes_content.encode("utf-8")),
                          last_uuid=cursor.get("uuid"))

    events.emit("alpha_completed", sid=session.session_id, slug=slug,
               applied=applied, skipped=skipped,
               actual_cost_usd=round(result.get("actual_cost_usd", 0.0), 4))

    return DistillResult(
        applied=applied, skipped=skipped, cursor_advanced=True,
    )
```

- [ ] **Step 9.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_distill.py -v
```

- [ ] **Step 9.5: Commit**

```bash
git add src/mnemosyne/alpha.py
git add -f tests/v2/test_alpha_distill.py
git commit -m "feat(v2-alpha): add distill_sync orchestrator with mutex + cost rollback"
```

---

### Task 10: `alpha.py` — `dispatch_async()` + state machine (trailing-run)

**Files:**
- Modify: `src/mnemosyne/alpha.py`
- Test: `tests/v2/test_alpha_state_machine.py`

The async dispatcher is the load-bearing piece of the state machine. Closures `_AlphaState`. When called while `in_progress`, stashes the `pending_context` (overwrite-style) and returns immediately. The current worker's `finally` block re-dispatches if `pending_context` is non-empty. This implements the claude-code "trailing-run merge" pattern.

- [ ] **Step 10.1: Write failing test**

```python
# tests/v2/test_alpha_state_machine.py
from __future__ import annotations
import threading, time, pytest
from mnemosyne import alpha


def test_dispatch_async_calls_distill():
    """Plain dispatch: state.in_progress flips True → False."""
    state = alpha._AlphaState()
    called = {"n": 0}

    def fake_distill(*, session, slug, alpha_config):
        called["n"] += 1
        return alpha.DistillResult(applied=1, cursor_advanced=True)

    cfg = type("Cfg", (), {})()
    ctx = type("Ctx", (), {})()
    ctx.session = object()
    ctx.slug = "abc"
    ctx.alpha_config = cfg

    alpha.dispatch_async(state=state, ctx=ctx, distill_fn=fake_distill)
    alpha.drain(state, timeout=5.0)

    assert called["n"] == 1
    assert state.in_progress is False


def test_dispatch_async_stashes_pending_during_in_progress():
    """When dispatch_async fires twice quickly, second is stashed and runs
    after first finishes."""
    state = alpha._AlphaState()
    call_log = []
    barrier = threading.Event()

    def slow_distill(*, session, slug, alpha_config):
        call_log.append(slug)
        if not barrier.is_set():
            time.sleep(0.2)
        return alpha.DistillResult(applied=0, cursor_advanced=True)

    cfg = type("Cfg", (), {})()
    ctx1 = type("Ctx", (), {})(); ctx1.session = object(); ctx1.slug = "first"; ctx1.alpha_config = cfg
    ctx2 = type("Ctx", (), {})(); ctx2.session = object(); ctx2.slug = "second"; ctx2.alpha_config = cfg
    ctx3 = type("Ctx", (), {})(); ctx3.session = object(); ctx3.slug = "third"; ctx3.alpha_config = cfg

    alpha.dispatch_async(state=state, ctx=ctx1, distill_fn=slow_distill)
    time.sleep(0.05)  # let first start
    alpha.dispatch_async(state=state, ctx=ctx2, distill_fn=slow_distill)
    alpha.dispatch_async(state=state, ctx=ctx3, distill_fn=slow_distill)  # overwrites pending

    barrier.set()
    alpha.drain(state, timeout=5.0)

    # Exactly two distills ran: first and the trailing (third overwrote second)
    assert len(call_log) == 2
    assert call_log[0] == "first"
    assert call_log[1] == "third"


def test_drain_returns_immediately_when_idle():
    state = alpha._AlphaState()
    start = time.time()
    alpha.drain(state, timeout=5.0)
    assert time.time() - start < 0.1


def test_drain_respects_timeout():
    state = alpha._AlphaState()

    def hang(*, session, slug, alpha_config):
        time.sleep(2.0)
        return alpha.DistillResult()

    cfg = type("Cfg", (), {})()
    ctx = type("Ctx", (), {})(); ctx.session = object(); ctx.slug = "x"; ctx.alpha_config = cfg
    alpha.dispatch_async(state=state, ctx=ctx, distill_fn=hang)

    start = time.time()
    alpha.drain(state, timeout=0.5)
    elapsed = time.time() - start
    assert 0.4 < elapsed < 0.8  # drain returned at the timeout, didn't wait full 2s
```

- [ ] **Step 10.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_state_machine.py -v
```

- [ ] **Step 10.3: Implement (append to alpha.py)**

```python
# src/mnemosyne/alpha.py — append


def dispatch_async(*, state: _AlphaState, ctx, distill_fn=distill_sync) -> None:
    """Fire-and-forget α dispatch with trailing-run merge.

    `ctx` is duck-typed — needs .session, .slug, .alpha_config attributes.
    `distill_fn` is the actual orchestrator (defaults to distill_sync; tests
    override).

    State machine:
      - in_progress=False → spawn worker thread; flip in_progress=True
      - in_progress=True  → stash ctx into pending_context (overwrites);
                            current worker's finally block re-dispatches.
      - drain() awaits all in_flight_threads with timeout.
    """
    with state.lock:
        if state.in_progress:
            state.pending_context = ctx
            return
        state.in_progress = True

    def _worker():
        try:
            distill_fn(
                session=ctx.session,
                slug=ctx.slug,
                alpha_config=ctx.alpha_config,
            )
        except Exception:  # noqa: BLE001
            # Best-effort: errors logged inside distill_fn (or its callees);
            # don't propagate from worker thread.
            pass
        finally:
            with state.lock:
                state.in_progress = False
                pending = state.pending_context
                state.pending_context = None
                # Prune dead threads to keep the list bounded across many
                # trailing runs in long-lived sessions.
                state.in_flight_threads = [
                    t for t in state.in_flight_threads if t.is_alive()
                ]
            if pending is not None:
                # Trailing run — recursive call, but state.in_progress is False
                # so this just spawns the next worker.
                dispatch_async(state=state, ctx=pending, distill_fn=distill_fn)

    t = threading.Thread(target=_worker, daemon=True, name=f"alpha-{ctx.slug}")
    state.in_flight_threads.append(t)
    t.start()


def drain(state: _AlphaState, *, timeout: float = 60.0) -> None:
    """Await all in_flight_threads with bounded timeout. Best-effort — if a
    worker is genuinely stuck past timeout, returns anyway (caller's process
    is exiting; daemon threads die with parent)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        alive = [t for t in state.in_flight_threads if t.is_alive()]
        if not alive:
            return
        remaining = max(0.0, deadline - time.time())
        for t in alive:
            slice_t = max(0.01, min(remaining, 0.1))
            t.join(slice_t)
            remaining = max(0.0, deadline - time.time())
            if remaining <= 0:
                break
```

- [ ] **Step 10.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_state_machine.py -v
```

- [ ] **Step 10.5: Commit**

```bash
git add src/mnemosyne/alpha.py
git add -f tests/v2/test_alpha_state_machine.py
git commit -m "feat(v2-alpha): add dispatch_async with trailing-run state machine + drain"
```

---

## Phase 6 — Wire into Session

### Task 11: `_SessionCtx.observe_turn` — threshold trigger + α dispatch

**Files:**
- Modify: `src/mnemosyne/__init__.py`
- Test: `tests/v2/test_alpha_session_integration.py`

`observe_turn(content=...)` (Plan A: append-only) now:
1. Appends note (existing behavior)
2. Increments `state.turns_since_distill`
3. Checks `should_distill(...)` against `[hooks].*` config
4. If true: `dispatch_async(state, ctx)` (fire-and-forget)
5. Returns immediately

State lives in the `_SessionCtx` instance (created in `__enter__`). `_SessionCtx.__exit__` will call `drain()` (next task).

- [ ] **Step 11.1: Write failing test**

```python
# tests/v2/test_alpha_session_integration.py
from __future__ import annotations
import json, pytest, time
from mnemosyne import Mnemosyne, alpha, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_observe_turn_below_threshold_does_not_dispatch(m, monkeypatch):
    calls = []
    def fake_distill(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult()
    monkeypatch.setattr(alpha, "distill_sync", fake_distill)

    with m.session(session_id="bt-1") as s:
        s.observe_turn(content="hi\n")  # 1 turn, 3 bytes — way below thresholds

    assert calls == []


def test_observe_turn_byte_threshold_dispatches(m, monkeypatch):
    calls = []
    def fake_distill(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult(applied=0, cursor_advanced=True)
    monkeypatch.setattr(alpha, "distill_sync", fake_distill)

    # Force tiny byte threshold
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 100)

    with m.session(session_id="bt-2") as s:
        s.observe_turn(content="x" * 200)  # exceeds 100 bytes

    # Drain happens on exit; assert dispatch fired at least once
    assert len(calls) >= 1


def test_observe_turn_turns_threshold_dispatches(m, monkeypatch):
    calls = []
    def fake_distill(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult(cursor_advanced=True)
    monkeypatch.setattr(alpha, "distill_sync", fake_distill)
    monkeypatch.setattr(m.config.hooks, "session_threshold_turns", 3)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 1_000_000)  # high

    with m.session(session_id="bt-3") as s:
        s.observe_turn(content="a\n")
        s.observe_turn(content="b\n")
        s.observe_turn(content="c\n")
        s.observe_turn(content="d\n")  # 4th turn → exceeds

    assert len(calls) >= 1


def test_observe_turn_does_not_block(m, monkeypatch):
    """observe_turn must return quickly even when α dispatches a slow distill."""
    def slow(*, session, slug, alpha_config):
        time.sleep(0.5)
        return alpha.DistillResult(cursor_advanced=True)
    monkeypatch.setattr(alpha, "distill_sync", slow)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 1)

    with m.session(session_id="bt-4") as s:
        start = time.time()
        s.observe_turn(content="trigger\n")
        elapsed = time.time() - start
        # 0.5s budget: thread spawn + first import paths can vary; tight but
        # forgiving enough for CI. observe_turn MUST NOT wait for the 0.5s sleep.
        assert elapsed < 0.4


def test_observe_turn_minutes_threshold_fires_on_idle_session(m, monkeypatch):
    """Wall-clock threshold MUST fire even on a fresh session that never
    crossed bytes/turns. This validates the `last_distill_ts = time.time()`
    seed in __enter__: without it, time-trigger never activates until first
    dispatch, which has to come from another threshold."""
    calls = []
    def fake(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult(cursor_advanced=True)
    monkeypatch.setattr(alpha, "distill_sync", fake)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 1_000_000)
    monkeypatch.setattr(m.config.hooks, "session_threshold_turns", 1_000_000)
    monkeypatch.setattr(m.config.hooks, "session_threshold_minutes", 30)

    with m.session(session_id="idle-1") as s:
        # Rewind seeded last_distill_ts to 31 min ago so the first observe_turn
        # crosses the wall-clock threshold despite tiny content + low turn count.
        s._alpha_state.last_distill_ts = time.time() - 31 * 60
        s.observe_turn(content="x\n")  # one tiny turn
        # __exit__ also force-dispatches once; assert at least one call observed
    assert len(calls) >= 1


def test_observe_turn_explicit_write_then_threshold_skips_llm(m, monkeypatch):
    """End-to-end mutex: m.remember (recorded as explicit_write) followed by
    enough turns to cross threshold → α dispatches but the orchestrator
    skips the LLM call entirely. Verifies the mutex path through observe_turn."""
    llm_calls = []
    def fake_invoke(prompt, model):
        llm_calls.append(model)
        return {"tool_calls": [], "input_tokens": 10, "output_tokens": 0}
    monkeypatch.setattr(alpha, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 50)

    with m.session(session_id="mutex-1") as s:
        s.remember("user prefers ripgrep", layer="user")  # records explicit_write
        s.observe_turn(content="x" * 100)  # crosses byte threshold → dispatch

    # α dispatched but skipped LLM (mutex)
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "alpha_skipped_by_explicit_write" in kinds
    # No LLM was actually invoked (mutex hit before the call_alpha_with_caps step)
    assert llm_calls == []
```

- [ ] **Step 11.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_session_integration.py -v
```

- [ ] **Step 11.3: Implement — modify `_SessionCtx`**

In `src/mnemosyne/__init__.py`, modify the `_SessionCtx` class:

**Naming reminders** (verified against actual `_SessionCtx` source — DO NOT improvise):
- `_SessionCtx` exposes `self._outer` (Mnemosyne instance) and `self._sess` (Session). Use `self._outer.config.hooks` / `self._outer.config.alpha` and `self._sess.project_slug`.
- DO NOT introduce `self._project_slug` or `_outer_self` — those don't exist.
- The class is defined at module-level in `__init__.py:657`. Modify the existing methods in place; don't replace the whole class.

(a) Modify `_SessionCtx.__enter__` to seed `_alpha_state` (and seed `last_distill_ts` so the wall-clock threshold can fire on a slow session that never crosses bytes/turns):

```python
            def __enter__(self):
                import time as _t
                from . import alpha as _alpha
                self._sess = session_mod.start_session(
                    session_id=self._sid,
                    project_slug=self._slug,
                    agent_id=self._agent_id,
                    host=self._host,
                )
                self._alpha_state = _alpha._AlphaState()
                # Seed last_distill_ts so the minutes-threshold can fire even
                # before any byte/turn dispatch — wall-clock threshold counts
                # from session start, not from "first α run".
                self._alpha_state.last_distill_ts = _t.time()
                return self
```

(Match the existing `__enter__` body line-for-line except for the `_alpha_state` additions. The fields `self._sid`, `self._slug`, `self._agent_id`, `self._host` are already set in `_SessionCtx.__init__` per the foundation plan; do not introduce new ones.)

(b) Replace `_SessionCtx.observe_turn` with the threshold-trigger version:

```python
            def observe_turn(self, *, content: str | None = None, **_kwargs) -> None:
                """Append to session notes; check threshold; dispatch α if hit.

                v2.0-alpha behavior: append + threshold check + fire-and-forget
                α dispatch. observe_turn returns immediately; α runs in a daemon
                thread tracked by `_alpha_state.in_flight_threads`.
                """
                if content is None:
                    return
                if self._sess is not None:
                    self._sess.append_note(content)

                import time as _t
                from . import alpha as _alpha

                self._alpha_state.turns_since_distill += 1

                # Read notes size for byte-threshold check
                try:
                    notes_size = self._sess.notes_path.stat().st_size
                except (OSError, AttributeError):
                    notes_size = 0

                hooks_cfg = self._outer.config.hooks
                if _alpha.should_distill(
                    state=self._alpha_state,
                    notes_size=notes_size,
                    bytes_threshold=hooks_cfg.session_threshold_bytes,
                    turns_threshold=hooks_cfg.session_threshold_turns,
                    minutes_threshold=hooks_cfg.session_threshold_minutes,
                ):
                    # Reset counters so the next dispatch threshold is fresh
                    self._alpha_state.turns_since_distill = 0
                    self._alpha_state.last_distill_ts = _t.time()

                    ctx = type("Ctx", (), {})()
                    ctx.session = self._sess
                    ctx.slug = self._sess.project_slug
                    ctx.alpha_config = self._outer.config.alpha
                    _alpha.dispatch_async(state=self._alpha_state, ctx=ctx)
```

(`time` is imported inside the method to avoid touching v1 module-level imports. The existing `_SessionCtx.observe_turn` from foundation has signature `(*, content: str | None = None, **_kwargs)` — preserve it exactly.)

- [ ] **Step 11.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_session_integration.py -v
```

- [ ] **Step 11.5: Commit**

```bash
git add src/mnemosyne/__init__.py
git add -f tests/v2/test_alpha_session_integration.py
git commit -m "feat(v2-alpha): observe_turn dispatches α at thresholds"
```

---

### Task 12: `_SessionCtx.__exit__` — drain α + force final distill

**Files:**
- Modify: `src/mnemosyne/__init__.py`
- Test: append to `tests/v2/test_alpha_session_integration.py`

On session end:
1. Force a final α dispatch (regardless of thresholds) — captures any tail content
2. `drain()` awaits in-flight (≤60s)
3. Call `session_mod.end_session(sid)` (existing v1 behavior)

- [ ] **Step 12.1: Append failing test**

```python
# tests/v2/test_alpha_session_integration.py — append

def test_session_exit_drains_alpha(m, monkeypatch):
    """All in-flight α threads must complete before __exit__ returns."""
    completed = []
    def slow(*, session, slug, alpha_config):
        import time as _t
        _t.sleep(0.3)
        completed.append(slug)
        return alpha.DistillResult(cursor_advanced=True)

    monkeypatch.setattr(alpha, "distill_sync", slow)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 1)

    import time as _t
    start = _t.time()
    with m.session(session_id="drain-1") as s:
        s.observe_turn(content="trigger\n")
        # don't wait inside; α should be running in background
    elapsed = _t.time() - start

    # __exit__ should have drained — completed should have exactly the dispatched run
    assert len(completed) >= 1
    # __exit__ blocked until α finished
    assert elapsed >= 0.3


def test_session_exit_forces_final_distill_even_below_threshold(m, monkeypatch):
    """Spec §3.3 / chapter 4.3: end_session forces a final α run regardless
    of thresholds, so tail content isn't lost."""
    calls = []
    def fake(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult(cursor_advanced=True)

    monkeypatch.setattr(alpha, "distill_sync", fake)

    with m.session(session_id="final-1") as s:
        s.observe_turn(content="just a tiny bit\n")

    assert len(calls) >= 1  # forced final dispatch
```

- [ ] **Step 12.2: Run — verify red**

```bash
pytest tests/v2/test_alpha_session_integration.py -v -k drain or test_session_exit_forces
```

- [ ] **Step 12.3: Implement — modify `_SessionCtx.__exit__`**

In `src/mnemosyne/__init__.py`, replace `_SessionCtx.__exit__`:

```python
            def __exit__(self, exc_type, exc, tb):
                from . import alpha as _alpha

                # Force a final α dispatch (regardless of thresholds) — captures
                # any tail content not yet distilled.
                if self._sess is not None:
                    ctx = type("Ctx", (), {})()
                    ctx.session = self._sess
                    ctx.slug = self._sess.project_slug
                    ctx.alpha_config = self._outer.config.alpha
                    _alpha.dispatch_async(state=self._alpha_state, ctx=ctx)
                    # Drain in-flight (60s soft timeout)
                    _alpha.drain(self._alpha_state, timeout=60.0)

                if self._sess is not None:
                    session_mod.end_session(self._sid)
                return False
```

(Naming: `self._outer` not `_outer_self`; `self._sess.project_slug` not `self._project_slug`. The existing foundation `__exit__` calls `session_mod.end_session(self._sid)` — keep the call but route it through the not-None guard so __exit__ stays robust if `__enter__` failed early.)

- [ ] **Step 12.4: Run — verify green**

```bash
pytest tests/v2/test_alpha_session_integration.py -v
```

- [ ] **Step 12.5: Commit**

```bash
git add src/mnemosyne/__init__.py
git add -f tests/v2/test_alpha_session_integration.py
git commit -m "feat(v2-alpha): session __exit__ forces final α + drains in-flight"
```

---

## Phase 7 — Smoke E2E + version

### Task 13: smoke E2E — full session round-trip with mocked LLM

**Files:**
- Create: `tests/v2/test_alpha_e2e.py`

End-to-end: session → multiple observe_turns → α auto-fires at threshold → tool call applied → entry written → searchable. Mocks litellm via `monkeypatch.setattr(alpha, "_invoke_llm", ...)`.

- [ ] **Step 13.1: Write the test**

```python
# tests/v2/test_alpha_e2e.py
from __future__ import annotations
import json, time, pytest
from mnemosyne import Mnemosyne, alpha, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_alpha_e2e_full_round_trip(m, monkeypatch):
    """Session → observe_turn (with content that should be distilled) → α fires
    → tool call applied → entry written → search hit."""
    fake_calls = {"n": 0}

    def fake_invoke(prompt: str, model: str):
        fake_calls["n"] += 1
        # LLM "decides" to write one fact
        return {
            "tool_calls": [{
                "name": "write_memory",
                "input": {
                    "path": "topic-prefs.md",
                    "content": "user prefers ripgrep over grep",
                    "tags": ["preference"],
                    "confidence": 0.9,
                },
            }],
            "input_tokens": 200,
            "output_tokens": 50,
        }

    monkeypatch.setattr(alpha, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 50)

    with m.session(session_id="e2e-1") as s:
        s.observe_turn(content="user: I always use ripgrep over grep, it's faster\n")
        s.observe_turn(content="agent: Good choice, ripgrep handles large repos better\n")
        # exit triggers final dispatch + drain

    # α was called at least once
    assert fake_calls["n"] >= 1

    # Entry was written
    hits = m.search("ripgrep", top_k=5)
    assert any("topic-prefs" in (h.get("path") or "") for h in hits), \
        f"expected topic-prefs hit; got {hits}"

    # Events: alpha_started + alpha_completed + alpha_committed
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    for required in ("alpha_started", "alpha_completed", "alpha_committed"):
        assert required in kinds, f"missing event {required!r} in {kinds}"


def test_alpha_e2e_secret_blocked(m, monkeypatch):
    """LLM returns a tool call with a secret → applier blocks it."""
    def fake_invoke(prompt: str, model: str):
        return {
            "tool_calls": [{
                "name": "write_memory",
                "input": {
                    "path": "topic-cfg.md",
                    "content": f"the api key is ghp_{'a' * 36}",
                    "confidence": 0.9,
                },
            }],
            "input_tokens": 100, "output_tokens": 30,
        }
    monkeypatch.setattr(alpha, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 50)

    with m.session(session_id="e2e-secret") as s:
        s.observe_turn(content="x" * 100)

    # alpha_secret_blocked recorded; topic-cfg.md was NOT written
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "alpha_secret_blocked" in kinds
```

- [ ] **Step 13.2: Run — verify green**

```bash
pytest tests/v2/test_alpha_e2e.py -v
```

(Should pass without any further implementation; this exercises Tasks 1-12.)

- [ ] **Step 13.3: Run full v1 + v2 sweep**

```bash
pytest tests/ -q
```

Expected: 300 v2.0-foundation baseline + ~50 v2.0-alpha new ≈ 350 passed
(actual count: cost 7 + alpha_prompt 5+3 + alpha_threshold 5 + alpha_mutex 3 +
alpha_caps 2+2 + alpha_applier 5 + alpha_distill 3 + alpha_state_machine 4 +
alpha_session_integration 4+2+3 + alpha_e2e 2 ≈ 50).

- [ ] **Step 13.4: Commit**

```bash
git add -f tests/v2/test_alpha_e2e.py
git commit -m "test(v2-alpha): smoke E2E — observe_turn → α → entry written"
```

---

### Task 14: regression sweep + lint cleanup

**Files:** various

- [ ] **Step 14.1: Full pytest**

```bash
pytest tests/ -v --tb=short
```

Expected: all v1 + v2 + v2-alpha tests green.

If anything regresses: STOP, diagnose using `@superpowers:systematic-debugging`. Most likely cause: `_SessionCtx` exception leaking from observe_turn dispatch.

- [ ] **Step 14.2: Lint autofix**

```bash
ruff check src/mnemosyne tests/v2 --select F401,F811,F841 --fix
```

- [ ] **Step 14.3: Manual cleanup if needed**

Pyright "unknown import symbol" warnings are environmental noise (stale cache); ignore. Fix only F401/F811/F841 that ruff didn't autofix.

- [ ] **Step 14.4: Final test sweep**

```bash
pytest tests/ -q
```

- [ ] **Step 14.5: Commit (only if there's anything to commit)**

```bash
git status
git add -f src/mnemosyne tests/v2
git commit -m "chore(v2-alpha): lint cleanup sweep"
```

---

### Task 15: bump version + CHANGELOG

**Files:**
- Modify: `pyproject.toml`
- Modify: `src/mnemosyne/__init__.py` (`__version__`)
- Modify: `CHANGELOG.md`
- Modify: `tests/test_core.py` (version assertion)

- [ ] **Step 15.1: Bump versions**

In `pyproject.toml`:
```toml
version = "2.0.0a2"
```

In `src/mnemosyne/__init__.py`:
```python
__version__ = "2.0.0a2"
```

In `tests/test_core.py`:
```python
assert __version__ == "2.0.0a2"
```

- [ ] **Step 15.2: Append CHANGELOG entry**

Insert before the existing `## [2.0.0a1]` line:

```markdown
## [2.0.0a2] — 2026-04-30 (v2.0-alpha)

α single-shot LLM distillation hot path lands. Sessions automatically
distill notes → project-layer memories at byte/turn/time thresholds,
behind 3 gates with pre-call token truncation + post-call cost rejection.

### Added
- `Mnemosyne.session(...)` `observe_turn` now auto-dispatches α at
  configurable thresholds (`[hooks].session_threshold_{bytes,turns,minutes}`).
  Default thresholds: 32KB / 20 turns / 30 min — any one fires the dispatch.
- α distill orchestrator (`alpha.distill_sync`) — reads notes window past
  cursor → builds project + user memory manifests → calls LLM (single-shot
  via `_invoke_llm`, defaults to `claude-haiku-4-5` per `[alpha].model`)
  → applies tool calls through 3 gates → writes via existing v1 entries
  pipeline (FTS-indexed) → advances cursor on success.
- Trailing-run state machine (`alpha.dispatch_async`) — fire-and-forget
  Thread dispatch with overwrite-pending semantic: while one α is running,
  newest incoming context overwrites any prior pending; finally-block of
  current worker re-dispatches once. Guarantees at most one trailing run
  regardless of how many `observe_turn` calls land mid-flight.
- `_SessionCtx.__exit__` forces a final α dispatch (regardless of
  thresholds) and drains in-flight Threads with 60s soft timeout.
- Pre-call truncation: prompt input tokens capped via
  `cost.truncate_to_tokens` to `[alpha].max_input_tokens` (default 12000).
  Post-call rejection: actual USD cost computed from token counts; if
  exceeds `[alpha].cost_cap_usd` (default $0.05), tool calls are dropped
  and cursor stays put for retry.
- Mutex skip: if `m.write()` / `m.supersede()` (recorded as
  `.explicit_writes.jsonl`) ran in the cursor → now window, α skips the
  LLM call entirely and advances cursor past the explicit-write window.
- New module `cost.py` — token estimation (tiktoken cl100k_base) +
  hard-coded model price table (`claude-haiku-4-5`, `claude-sonnet-4-6`,
  `claude-opus-4-7`, `gpt-4.1-mini`, `gpt-4.1`, `deepseek/deepseek-chat`).
- New events recorded in `.events.jsonl`:
  `alpha_started` / `alpha_completed` / `alpha_committed` /
  `alpha_skipped_by_explicit_write` / `alpha_secret_blocked` /
  `alpha_permission_blocked` / `alpha_low_confidence` / `alpha_apply_failed` /
  `alpha_invalid_layer` / `alpha_cost_capped`.

### Changed
- `_SessionCtx.observe_turn(content=...)` is no longer purely append-only;
  it now also runs threshold detection + α dispatch (asynchronously, so the
  call still returns in O(1)). Forward-compat keyword args (`messages=`,
  `tool_calls=`) added in v2.0-foundation remain unused for now —
  v2.0-integrations will wire those for Claude Code's structured turns.

### Not in this release (deferred)
- β mini agent loop / dream consolidation → v2.0-beta
- `scheduler.tick()` cross-process scheduler → v2.0-beta
- `setup-claude-code` / hook CLI / new MCP tools → v2.0-integrations
- User-layer FTS indexing (`remember(layer="user")` writes still NOT
  searchable in this release) → v2.0-integrations
- `consolidate_now` MCP tool / manual α trigger CLI → v2.0-integrations
```

- [ ] **Step 15.3: Verify**

```bash
python -c "import mnemosyne; print(mnemosyne.__version__)"
pytest tests/ -q
```

Expected: `2.0.0a2`; all tests green.

- [ ] **Step 15.4: Commit**

```bash
git add pyproject.toml src/mnemosyne/__init__.py tests/test_core.py
git add -f CHANGELOG.md
git commit -m "chore(v2-alpha): bump version to 2.0.0a2 + CHANGELOG"
```

---

## Definition of Done — v2.0-alpha

All of the following must be true:

- [ ] All 15 tasks committed on `v2.0-alpha` branch
- [ ] `pytest tests/` is fully green (164 v1 + 136 v2-foundation + ~60 v2-alpha)
- [ ] `ruff check src/mnemosyne tests/v2 --select F401,F811,F841` reports zero issues
- [ ] No real LLM calls: every test that exercises α monkeypatches `alpha._invoke_llm` (verify via `grep -rn "monkeypatch.setattr.*_invoke_llm" tests/v2/`)
- [ ] `m.session(...)` round-trip with content that crosses the byte threshold:
  - Emits `alpha_started`, `alpha_completed`, `alpha_committed` events
  - Writes a project-layer entry that's FTS-searchable via `m.search`
  - Cursor is advanced (`session.read_cursor()["bytes"] > 0` after distill)
- [ ] Hard caps:
  - Pre-call: prompt with > 12000 tokens is truncated before LLM call (verifiable via `cost.count_tokens` in test)
  - Post-call: a fake LLM that returns 5M input tokens triggers `alpha_cost_capped` and tool calls are dropped
- [ ] Mutex: `s.remember(...)` followed by enough turns to hit threshold → α dispatches but skips LLM (verifiable via `alpha_skipped_by_explicit_write` event)
- [ ] State machine: 3 rapid `observe_turn` calls at threshold while LLM is "slow" → exactly 2 distill calls (first + trailing); 2nd call's pending was overwritten by 3rd
- [ ] Drain: `with m.session(): observe_turn(...)` exits within 60s even if α is running; `__exit__` blocks until α finishes
- [ ] `pyproject.toml` version is `2.0.0a2`
- [ ] CHANGELOG entry present

---

## Notes for the executing engineer

- **Skill discipline**: TDD (red → green → commit) per task. Use `@superpowers:test-driven-development` if uncertain. Use `@superpowers:verification-before-completion` before claiming a task done.
- **Don't add β logic**: every time you're tempted to add scheduler.tick or β mini-agent-loop, that's v2.0-beta scope. Plan keeps α surface tight.
- **Don't refactor v1 extractor**: `MemoryExtractor.extract` stays as-is. We wrap it via `_invoke_llm` → `MemoryExtractor._call_llm` directly, bypassing the existing `extract` method's outer logic. This is intentional — α has its own state machine and prompt builder.
- **Threading discipline**: all α work runs in daemon threads (`Thread(daemon=True)`). Never use non-daemon threads for α — process exit must not hang waiting for α.
- **Mocking pattern**: tests `monkeypatch.setattr(alpha, "_invoke_llm", fake_call)`. The single indirection point is the contract that lets every α test stay LLM-free. Don't mock `MemoryExtractor` directly — it's behind `_invoke_llm`.
- **Cost cap is post-call only**: pre-call truncation handles input; the actual cost is computed from real token counts after the call. If the LLM returns a giant response, that's caught here.
- **Cursor advance on EXPLICIT_WRITE skip**: when α skips because of `explicit_writes_since`, the cursor STILL advances past the current notes content. Otherwise the next tick would re-skip the same window forever.
- **State.lock discipline**: any read-then-write of `state.in_progress` / `state.pending_context` must be inside `state.lock`. Don't introduce CAS-like patterns; the lock is cheap and correct.
- **Commit message style**: lowercase imperative subject; `feat(v2-alpha):` prefix for new features, `fix(v2-alpha):` for fixes, `test(v2-alpha):` / `chore(v2-alpha):` for the rest. Match foundation branch style.
