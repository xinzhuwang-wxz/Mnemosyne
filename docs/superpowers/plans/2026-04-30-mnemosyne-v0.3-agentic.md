# Mnemosyne v0.3 — Agentic Retrieval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver agent-native retrieval — auto-strategy router, relation-aware retrieval, token-budgeted search, and forward-compatibility extension points — on top of v0.2's foundation. Plus dogfood-driven UX fixes and CHANGELOG/README updates.

**Architecture:** Most v0.3 work is **extension** of existing modules, not new modules. The single new module is `retrieval/agentic.py` (the auto router). Everything else extends `retrieval/hybrid.py`, `retrieval/models.py`, `mcp_server.py`, `cli.py`, `tiers.py`. Backward compatibility maintained — `m.search(query)` continues to work; just gets smarter.

**Tech Stack:** Python 3.11+ (existing), no new hard dependencies. Same TDD discipline as v0.2.

**Reference spec:** `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md` §6.2-7.4
**Previous plan:** `docs/superpowers/plans/2026-04-29-mnemosyne-v0.2-foundation.md`
**Dogfood notes:** `~/.mnemosyne-agent/` (the controller's own memory store, populated 2026-04-30)

---

## File Structure

### New files
```
src/mnemosyne/
  retrieval/
    agentic.py            # 4-tier auto router with structural signals

tests/
  test_agentic.py         # router behavior + escalation paths
  test_extension_points.py # StructuredQuery / SearchContext / Predicate
  test_relation_aware.py  # expand_relations parameter
  test_token_budget.py    # max_tokens parameter
  test_dogfood_fixes.py   # litellm silence, rank display

docs/
  retrieval.md            # auto router decision tree, eval data, custom strategies
  history.md              # provenance / why / as_of usage

examples/
  forensics_demo.py       # why / as_of for hallucination archeology
  bootstrap_pattern.py    # bootstrap_prompt in your agent loop
```

### Modified files
```
src/mnemosyne/
  __init__.py             # search default strategy "auto"; expose new params
  retrieval/
    models.py             # +SearchContext +StructuredQuery +Predicate +metadata schema
    hybrid.py             # +expand_relations +max_tokens +tier_used
  tiers.py                # _try_llm_l0/l1 silent fail when no API key
  mcp_server.py           # search +source_filter/max_tokens/expand_relations; read_memory +tier
  cli.py                  # search flags; pretty rank display
  config.py               # +[retrieval.auto] section
  
tests/retrieval_eval/
  bench.py                # +auto strategy; +ratio A/B comparison

CHANGELOG.md              # v0.3 entry
README.md                 # update eval table + retrieval section
```

---

## Pre-flight

- [ ] **P1: Confirm v0.2 baseline still green**

Run: `.venv/bin/python -m pytest tests/ -v`
Expected: 60/60 pass.

- [ ] **P2: Confirm starting point is v0.2-internal tag**

Run: `git log --oneline -1` and `git tag --list | grep v0.2`
Expected: HEAD is at or near v0.2-internal; tag exists.

- [ ] **P3: Create v0.3 feature branch**

Run: `git switch -c v0.3-agentic`

---

## Phase 1: Dogfood fixes (Tasks 1-2)

### Task 1: Suppress litellm noise in zero-config mode

**Files:**
- Modify: `src/mnemosyne/tiers.py:_try_llm_l0`, `_try_llm_l1`
- Modify: `src/mnemosyne/extractor.py` (any litellm logging)
- Modify: `src/mnemosyne/compact.py` (any litellm logging)
- Test: `tests/test_dogfood_fixes.py`

**Background:** Dogfood reveal — running `mnemosyne bootstrap` with no API key prints `Give Feedback / Get Help: https://github.com/BerriAI/litellm/issues/new` and a noisy stack to stderr before falling back to deterministic generation. Output is correct but feels broken.

- [ ] **Step 1: Write failing test**

Create `tests/test_dogfood_fixes.py`:
```python
"""Tests for dogfood-driven UX fixes."""
import io
import sys


def test_bootstrap_no_litellm_noise_when_no_api_key(tmp_path, monkeypatch, capfd):
    """Running bootstrap without LLM config should produce clean stderr."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    from mnemosyne import Mnemosyne
    from mnemosyne import context, tiers

    m = Mnemosyne()
    eid = m.write("user-test.md", "hello world", description="t")
    # Force tier generation, which would trigger LLM if configured
    tiers.get_l0(eid, "hello world")
    prompt = context.bootstrap(budget_tokens=500)
    assert prompt
    
    captured = capfd.readouterr()
    # No litellm error spam
    assert "litellm" not in captured.err.lower()
    assert "Give Feedback" not in captured.err
```

- [ ] **Step 2: Run test to verify failure**

Run: `.venv/bin/python -m pytest tests/test_dogfood_fixes.py::test_bootstrap_no_litellm_noise_when_no_api_key -v`
Expected: FAIL — "litellm" found in stderr.

- [ ] **Step 3: Fix `tiers.py`**

In `src/mnemosyne/tiers.py`, modify `_try_llm_l0` and `_try_llm_l1`. The early-return path needs to check **before** importing litellm or making any call. Current code:

```python
def _try_llm_l0(body: str) -> str | None:
    try:
        from .config import load
        cfg = load()
        model_cfg = cfg.model_for("default")
        if model_cfg is None or not model_cfg.model:
            return None
        import litellm  # ← this triggers litellm's own logging
        ...
```

Change to gate the litellm import behind explicit API key presence + suppress litellm's verbose mode:

```python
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
        import litellm
        # Suppress litellm's verbose logging globally for our calls
        litellm.suppress_debug_info = True
        ...
        response = litellm.completion(**kwargs)
        ...
    except Exception as exc:
        logger.debug("LLM L0 generation failed; falling back: %s", exc)
        return None
```

Apply the same pattern to `_try_llm_l1`.

- [ ] **Step 4: Apply same pattern to extractor.py and compact.py if they import litellm at module load time**

Read `src/mnemosyne/extractor.py` and `src/mnemosyne/compact.py`. If they import litellm at module level, move the import inside the call site behind the `api_key` check.

- [ ] **Step 5: Run tests**

Run: `.venv/bin/python -m pytest tests/test_dogfood_fixes.py tests/ -v`
Expected: all pass; no litellm noise in test output for the no-API-key case.

- [ ] **Step 6: Commit**

```bash
git add src/mnemosyne/tiers.py src/mnemosyne/extractor.py src/mnemosyne/compact.py tests/test_dogfood_fixes.py
git commit -m "fix(tiers): suppress litellm noise when no API key configured"
```

---

### Task 2: Pretty rank display in CLI search

**Files:**
- Modify: `src/mnemosyne/cli.py` (the `search` command's table rendering)
- Test: `tests/test_dogfood_fixes.py` (extend)

**Background:** Current CLI `search` shows raw FTS5 BM25 rank as `-2.38e+00` — unreadable. Format to a normalized 0-1 score with "★" indicator for top hit.

- [ ] **Step 1: Write failing test**

Append to `tests/test_dogfood_fixes.py`:
```python
def test_cli_search_rank_display_is_human_readable(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne().write("user-x.md", "alpha beta gamma", description="t")
    import subprocess, os
    env = os.environ.copy()
    env["MNEMOSYNE_ROOT"] = str(tmp_path)
    result = subprocess.run(
        [".venv/bin/mnemosyne", "search", "alpha"],
        capture_output=True, text=True, env=env,
    )
    assert result.returncode == 0
    # No scientific notation in displayed rank
    assert "e+" not in result.stdout.lower()
    assert "e-" not in result.stdout.lower()
```

- [ ] **Step 2: Run + implement**

Run test to verify failure (raw scientific notation in output).

In `src/mnemosyne/cli.py` `search` command, normalize the rank for display:

```python
# After getting `results`, normalize rank for display:
ranks = [r.get("rank", r.get("combined", 0)) or 0 for r in results]
if ranks:
    min_r, max_r = min(ranks), max(ranks)
    span = max_r - min_r if max_r != min_r else 1.0

for i, r in enumerate(results):
    raw = r.get("rank", r.get("combined", 0)) or 0
    # Normalize to 0-1 (higher = better). FTS5 BM25 is negative-better, so invert.
    if span > 0:
        score = 1.0 - ((raw - min_r) / span)  # invert for "higher = better"
    else:
        score = 1.0
    star = "★" if i == 0 else " "
    rank_str = f"{star} {score:.2f}"
    table.add_row(rank_str, r["id"][:13], r["path"], (r.get("content", "") or "")[:120])
```

- [ ] **Step 3: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_dogfood_fixes.py -v
git add src/mnemosyne/cli.py tests/test_dogfood_fixes.py
git commit -m "fix(cli): pretty rank display — normalized 0-1 score instead of raw BM25"
```

---

## Phase 2: Extension framework (Tasks 3-7)

### Task 3: `SearchContext` dataclass + plumb-through

**Files:**
- Modify: `src/mnemosyne/retrieval/models.py` (add SearchContext)
- Modify: `src/mnemosyne/__init__.py` (Mnemosyne.search accepts context= parameter)
- Modify: `src/mnemosyne/retrieval/hybrid.py` (HybridRetriever.search accepts context)
- Test: `tests/test_extension_points.py`

**Background:** From spec §7.3 extension point #2. v0.3 implements only `time_anchor` (plumbs to `as_of`) and `current_task` (logs but unused). Other fields are placeholders for v0.x.

- [ ] **Step 1: Write failing test**

Create `tests/test_extension_points.py`:
```python
"""Tests for the 4 forward-compat extension points."""


def test_search_context_dataclass_has_expected_fields():
    from mnemosyne.retrieval.models import SearchContext
    ctx = SearchContext()
    assert ctx.conversation_history is None
    assert ctx.current_task is None
    assert ctx.agent_id is None
    assert ctx.time_anchor is None
    assert ctx.visibility is None


def test_search_accepts_context_parameter(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval.models import SearchContext
    m = Mnemosyne()
    m.write("user-x.md", "hello", description="t")
    ctx = SearchContext(current_task="finding user prefs")
    results = m.search("hello", context=ctx)
    assert results
```

- [ ] **Step 2: Implement `SearchContext`**

Add to `src/mnemosyne/retrieval/models.py`:
```python
from dataclasses import dataclass, field

@dataclass
class SearchContext:
    """Optional retrieval context (forward-compat scaffolding).

    v0.3 implements only ``time_anchor`` (plumbs to as_of) and
    ``current_task`` (logged for future heuristics).  Other fields are
    placeholders that the API accepts but doesn't act on yet.

    See spec §7.3 extension point #2.
    """
    conversation_history: list[dict] | None = None
    current_task: str | None = None
    agent_id: str | None = None
    time_anchor: str | None = None
    visibility: list[str] | None = None
```

- [ ] **Step 3: Plumb through `Mnemosyne.search` → `HybridRetriever.search`**

In `src/mnemosyne/__init__.py`, modify `search` signature to accept `context: SearchContext | None = None` and pass it down. In `retrieval/hybrid.py`, `HybridRetriever.search` accepts `context` and (for v0.3) just stores it on the result metadata. Don't act on it yet.

- [ ] **Step 4: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_extension_points.py -v
git add src/mnemosyne/retrieval/models.py src/mnemosyne/__init__.py src/mnemosyne/retrieval/hybrid.py tests/test_extension_points.py
git commit -m "feat(retrieval): add SearchContext extension point (forward compat)"
```

---

### Task 4: `StructuredQuery` placeholder

**Files:**
- Modify: `src/mnemosyne/retrieval/models.py`
- Modify: `src/mnemosyne/__init__.py` (search query: str | StructuredQuery)
- Test: `tests/test_extension_points.py`

- [ ] **Step 1: Write test**

Append to `tests/test_extension_points.py`:
```python
def test_structured_query_only_text_works(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval.models import StructuredQuery
    m = Mnemosyne()
    m.write("user-x.md", "hello world", description="t")
    sq = StructuredQuery(text="hello")
    results = m.search(sq)
    assert results


def test_structured_query_passes_through_unknown_fields_without_error():
    """Forward-compat contract: unknown fields don't crash."""
    from mnemosyne.retrieval.models import StructuredQuery
    # In v0.3, must_have/must_not/after/min_confidence are placeholders.
    # Constructing them must not raise.
    sq = StructuredQuery(
        text="hello",
        must_have=["foo"],
        must_not=["bar"],
        after="2026-04-01",
        min_confidence=0.8,
    )
    assert sq.text == "hello"
```

- [ ] **Step 2: Implement**

Add to `src/mnemosyne/retrieval/models.py`:
```python
@dataclass
class StructuredQuery:
    """Structured query placeholder (forward-compat scaffolding).

    v0.3 implements only ``text``; the remaining fields are accepted
    without error but ignored.  Future versions add real predicate
    handling.  See spec §7.3 extension point #1.

    Forward-compat contract: implementations MUST pass through
    unrecognized fields without raising.
    """
    text: str | None = None
    must_have: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)
    after: str | None = None
    min_confidence: float | None = None
```

In `Mnemosyne.search`, accept `query: str | StructuredQuery`. If `StructuredQuery`, extract `.text` and pass through (ignore other fields with a single log.debug).

- [ ] **Step 3: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_extension_points.py -v
git add src/mnemosyne/retrieval/models.py src/mnemosyne/__init__.py tests/test_extension_points.py
git commit -m "feat(retrieval): accept StructuredQuery (text-only impl, fields preserved)"
```

---

### Task 5: `Predicate` protocol + 4 built-ins

**Files:**
- Create: `src/mnemosyne/retrieval/predicates.py`
- Modify: `src/mnemosyne/__init__.py` (search predicates= param)
- Modify: `src/mnemosyne/retrieval/hybrid.py` (apply predicates after retrieval)
- Test: `tests/test_extension_points.py`

- [ ] **Step 1: Write tests**

Append to `tests/test_extension_points.py`:
```python
def test_source_is_predicate(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval.predicates import SourceIs
    m = Mnemosyne()
    m.write("user-x.md", "alpha", description="t", source="manual")
    m.write("user-y.md", "alpha beta", description="t", source="screen")
    results = m.search("alpha", predicates=[SourceIs("screen")])
    assert results
    assert all(r["source"] == "screen" for r in results)


def test_min_confidence_predicate(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval.predicates import MinConfidence
    m = Mnemosyne()
    m.write("user-a.md", "alpha", description="t", confidence=0.5)
    m.write("user-b.md", "alpha beta", description="t", confidence=0.95)
    results = m.search("alpha", predicates=[MinConfidence(0.8)])
    assert results
    assert all(r["confidence"] >= 0.8 for r in results)
```

- [ ] **Step 2: Implement `predicates.py`**

Create `src/mnemosyne/retrieval/predicates.py`:
```python
"""Built-in retrieval predicates.

A :class:`Predicate` is any callable returning bool given a
:class:`ScoredEntry`.  Used as ``m.search(query, predicates=[...])`` to
filter results post-retrieval.  See spec §7.3 extension point #3.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from .models import ScoredEntry


@runtime_checkable
class Predicate(Protocol):
    """Predicate protocol — any object with a ``matches`` method."""
    def matches(self, entry: ScoredEntry) -> bool: ...


class SourceIs:
    def __init__(self, source: str):
        self.source = source

    def matches(self, entry: ScoredEntry) -> bool:
        return getattr(entry, "source", None) == self.source


class PathLike:
    def __init__(self, pattern: str):
        self.pattern = pattern

    def matches(self, entry: ScoredEntry) -> bool:
        from fnmatch import fnmatch
        return fnmatch(entry.path or "", self.pattern)


class AfterDate:
    def __init__(self, iso_date: str):
        self.iso_date = iso_date

    def matches(self, entry: ScoredEntry) -> bool:
        ts = getattr(entry, "timestamp", "") or ""
        return ts >= self.iso_date


class MinConfidence:
    def __init__(self, threshold: float):
        self.threshold = threshold

    def matches(self, entry: ScoredEntry) -> bool:
        c = getattr(entry, "confidence", 1.0)
        return c is None or c >= self.threshold


def apply_all(entries: list[ScoredEntry], predicates: list[Predicate] | None) -> list[ScoredEntry]:
    """Filter entries through all predicates (AND semantics)."""
    if not predicates:
        return entries
    return [e for e in entries if all(p.matches(e) for p in predicates)]
```

NOTE: `ScoredEntry` may not have `source`/`confidence` attributes today — check `retrieval/models.py`. If missing, add them with defaults `source: str = "manual"` and `confidence: float = 1.0` (the data is already in the FTS5 entries table; the join just needs to populate them).

- [ ] **Step 3: Plumb `predicates` parameter through**

`Mnemosyne.search` accepts `predicates: list[Predicate] | None = None`. Pass to `HybridRetriever.search`. In hybrid, after primary retrieval and before final ranking, call `apply_all(results, predicates)`.

Also: convert existing `source_filter: str` keyword (used in MCP) to internally lower to `predicates=[SourceIs(source_filter)]` for unified plumbing.

- [ ] **Step 4: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_extension_points.py -v
git add src/mnemosyne/retrieval/predicates.py src/mnemosyne/__init__.py src/mnemosyne/retrieval/hybrid.py src/mnemosyne/retrieval/models.py tests/test_extension_points.py
git commit -m "feat(retrieval): Predicate protocol with 4 built-ins (Source/Path/After/MinConf)"
```

---

### Task 6: Open metadata dict on RetrievalResult

**Files:**
- Modify: `src/mnemosyne/retrieval/models.py` (verify `metadata: dict` exists or add)
- Test: `tests/test_extension_points.py`

**Background:** Spec §7.3 extension point #4 — `RetrievalResult.metadata` must be a free-form dict so future strategies can add fields without API changes. Likely already present from v0.2 work; confirm.

- [ ] **Step 1: Read `retrieval/models.py`**

Confirm `RetrievalResult` has `metadata: dict[str, Any] = field(default_factory=dict)`. If missing, add it.

- [ ] **Step 2: Write/update test**

Append to `tests/test_extension_points.py`:
```python
def test_retrieval_result_metadata_is_open_dict(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne.retrieval.models import RetrievalResult
    r = RetrievalResult(query="test", results=[], strategy="bm25", latency_ms=0.0)
    assert isinstance(r.metadata, dict)
    # Open schema — anything can be set
    r.metadata["custom_field"] = 42
    assert r.metadata["custom_field"] == 42
```

- [ ] **Step 3: Run + commit (if changes needed)**

```bash
.venv/bin/python -m pytest tests/test_extension_points.py -v
git add src/mnemosyne/retrieval/models.py tests/test_extension_points.py
git commit -m "feat(retrieval): RetrievalResult.metadata is an open dict (extension point)"
```

If `metadata` already existed, the commit is just the test addition with message `test(retrieval): assert metadata is an open dict`.

---

### Task 7: Strategy registry pattern

**Files:**
- Create: `src/mnemosyne/retrieval/registry.py`
- Test: `tests/test_extension_points.py`

**Background:** Spec §7.3 — strategies should be a registry (decorator-based) not a hardcoded enum, so future strategies (community-contributed) don't require core changes.

- [ ] **Step 1: Write test**

Append to `tests/test_extension_points.py`:
```python
def test_strategy_registry_round_trip():
    from mnemosyne.retrieval.registry import register_strategy, get_strategy

    @register_strategy("test_dummy")
    class DummyStrategy:
        def search(self, query, **kwargs):
            return []

    cls = get_strategy("test_dummy")
    assert cls is DummyStrategy
```

- [ ] **Step 2: Implement**

Create `src/mnemosyne/retrieval/registry.py`:
```python
"""Strategy registry — decorator-based lookup for retrieval strategies.

Allows community / experimental strategies to be added without modifying
the core router.  See spec §7.3.
"""

from __future__ import annotations

from typing import Callable, TypeVar

T = TypeVar("T")
_REGISTRY: dict[str, type] = {}


def register_strategy(name: str) -> Callable[[type], type]:
    """Decorator: register a strategy class under *name*."""
    def deco(cls: type) -> type:
        _REGISTRY[name] = cls
        return cls
    return deco


def get_strategy(name: str) -> type | None:
    return _REGISTRY.get(name)


def list_strategies() -> list[str]:
    return sorted(_REGISTRY.keys())
```

NOTE: v0.3 doesn't *require* core strategies to migrate to the registry — it just provides the seam. The agentic auto router (Task 13) will register itself with `@register_strategy("auto")` as the proof point.

- [ ] **Step 3: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_extension_points.py -v
git add src/mnemosyne/retrieval/registry.py tests/test_extension_points.py
git commit -m "feat(retrieval): strategy registry decorator (extension point)"
```

---

## Phase 3: Relation-aware retrieval (Tasks 8-9)

### Task 8: `expand_relations` parameter on `HybridRetriever.search`

**Files:**
- Modify: `src/mnemosyne/retrieval/hybrid.py`
- Modify: `src/mnemosyne/config.py` (add relation_decay default)
- Test: `tests/test_relation_aware.py`

**Background:** Spec §6.2. Take top-K hits, walk neighbors via `relations.expand(id, depth=N)`, append as L0 with score = original_score × `relation_decay^depth`. Neighbors don't compete for top rank.

- [ ] **Step 1: Write tests**

Create `tests/test_relation_aware.py`:
```python
"""Tests for relation-aware retrieval."""


def test_expand_relations_zero_unchanged(tmp_path, monkeypatch):
    """expand_relations=0 (default) returns same as no expansion."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    eid_a = m.write("user-a.md", "alpha content", description="a")
    eid_b = m.write("user-b.md", "beta content", description="b")
    from mnemosyne import relations
    relations.add_relation(eid_a, eid_b, rel_type="references")
    r0 = m.search("alpha", expand_relations=0)
    r_default = m.search("alpha")
    assert {x["id"] for x in r0} == {x["id"] for x in r_default}


def test_expand_relations_one_includes_neighbor(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    m = Mnemosyne()
    eid_a = m.write("user-a.md", "alpha content", description="a")
    eid_b = m.write("topic-z.md", "completely different topic", description="z")
    # Connect a→b explicitly
    relations.add_relation(eid_a, eid_b, rel_type="references")
    results = m.search("alpha", expand_relations=1)
    ids = {r["id"] for r in results}
    # The neighbor `eid_b` should be in results even though it doesn't match "alpha"
    assert eid_b in ids


def test_neighbors_dont_outrank_primary_hits(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    m = Mnemosyne()
    eid_a = m.write("user-a.md", "alpha alpha alpha primary", description="a")
    eid_b = m.write("topic-z.md", "secondary content", description="z")
    relations.add_relation(eid_a, eid_b, rel_type="references")
    results = m.search("alpha", expand_relations=1)
    # Primary hit `eid_a` should be at rank 1 (top); neighbors come after
    assert results[0]["id"] == eid_a
```

- [ ] **Step 2: Implement**

In `src/mnemosyne/retrieval/hybrid.py` `HybridRetriever.search`:

After the existing top-K retrieval and ranking, before returning, add (note: `HybridRetriever.search` does NOT have a `conn` in scope — must open one):
```python
if expand_relations > 0:
    from .. import relations as _rel
    decay = self._weights.get("relation_decay", 0.7)
    primary_ids = {e.id for e in results}
    neighbor_entries: list[ScoredEntry] = []
    conn = self._connect()  # NEW: open our own connection for neighbor lookup
    try:
        for primary in list(results):  # snapshot before mutation
            neighbors = _rel.expand(primary.id, depth=expand_relations)
            for nid in neighbors:
                if nid in primary_ids:
                    continue
                primary_ids.add(nid)
                # Look up neighbor in FTS to get content/path
                row = conn.execute(
                    "SELECT id, path, content, timestamp, source, confidence FROM entries WHERE id = ?",
                    (nid,),
                ).fetchone()
                if not row:
                    continue
                penalty = decay ** expand_relations
                neighbor = ScoredEntry(
                    id=row["id"], path=row["path"], content=row["content"] or "",
                    timestamp=row["timestamp"],
                    scores=ScoreBreakdown(combined=primary.scores.combined * penalty),
                    rank=0,  # filled below
                    source=row["source"] if "source" in row.keys() else "manual",
                    confidence=row["confidence"] if "confidence" in row.keys() else 1.0,
                )
                neighbor_entries.append(neighbor)
    finally:
        conn.close()
    # Append neighbors AFTER primary hits (don't compete)
    for n in neighbor_entries:
        results.append(n)
    for i, e in enumerate(results, start=1):
        e.rank = i
```

Add the `expand_relations: int = 0` parameter to `HybridRetriever.search` and `Mnemosyne.search`.

In `config.py` `RetrievalConfig`, add:
```python
    relation_decay: float = 0.7
```

- [ ] **Step 3: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_relation_aware.py -v
git add src/mnemosyne/retrieval/hybrid.py src/mnemosyne/__init__.py src/mnemosyne/config.py tests/test_relation_aware.py
git commit -m "feat(retrieval): expand_relations parameter for graph-aware search"
```

---

### Task 9: Edge cases — relation decay configurable, empty graphs, cycles

**Files:**
- Test: `tests/test_relation_aware.py` (extend)

- [ ] **Step 1: Add edge case tests**

Append to `tests/test_relation_aware.py`:
```python
def test_relation_decay_configurable(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.config import Config
    cfg = Config()
    cfg.retrieval.relation_decay = 0.1  # severe decay
    m = Mnemosyne(config=cfg)
    eid_a = m.write("user-a.md", "alpha", description="a")
    eid_b = m.write("user-b.md", "beta", description="b")
    from mnemosyne import relations
    relations.add_relation(eid_a, eid_b, rel_type="references")
    results = m.search("alpha", expand_relations=2)
    # eid_b should still be there but heavily down-ranked
    ids = [r["id"] for r in results]
    assert eid_a in ids
    if eid_b in ids:
        assert ids.index(eid_b) > ids.index(eid_a)


def test_expand_handles_empty_graph(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "alpha content", description="t")
    # No relations added
    results = m.search("alpha", expand_relations=2)
    assert results
```

- [ ] **Step 2: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_relation_aware.py -v
git add tests/test_relation_aware.py
git commit -m "test(relation-aware): cover decay config + empty-graph edge cases"
```

---

## Phase 4: Token-budgeted search (Tasks 10-12)

### Task 10: `max_tokens` parameter + greedy tier fill

**Files:**
- Modify: `src/mnemosyne/retrieval/hybrid.py`
- Modify: `src/mnemosyne/retrieval/models.py` (add `tier_used` field on ScoredEntry)
- Test: `tests/test_token_budget.py`

- [ ] **Step 1: Write tests**

Create `tests/test_token_budget.py`:
```python
"""Tests for token-budgeted search."""


def test_max_tokens_none_returns_default(tmp_path, monkeypatch):
    """No budget → default top-K behavior unchanged."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    for i in range(5):
        m.write(f"user-x{i}.md", f"alpha content {i}", description=f"t{i}")
    r = m.search("alpha")
    assert len(r) > 0


def test_max_tokens_respected(tmp_path, monkeypatch):
    """Budget = X → returned content total ≤ X tokens."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    import tiktoken
    enc = tiktoken.get_encoding("cl100k_base")
    m = Mnemosyne()
    for i in range(20):
        m.write(f"user-x{i:02d}.md", f"alpha content {i} " * 50, description=f"t{i}")
    results = m.search("alpha", max_tokens=200)
    total = sum(len(enc.encode(r.get("content", "") or "")) for r in results)
    # Allow 20% slack for L0/L1 metadata overhead
    assert total <= 240


def test_tier_used_field_present(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "alpha beta gamma", description="t")
    results = m.search("alpha", max_tokens=100)
    assert results
    assert "tier_used" in results[0]
    assert results[0]["tier_used"] in ("L0", "L1", "L2")
```

- [ ] **Step 2: Implement**

In `src/mnemosyne/retrieval/models.py`, add **THREE** new fields to `ScoredEntry` (all needed for v0.3 — `source`/`confidence` for predicates and FTS round-trip, `tier_used` for budget-fill):
```python
    tier_used: str = "L2"     # "L0" | "L1" | "L2"
    source: str = "manual"    # FTS column; needed by SourceIs predicate + agentic._run
    confidence: float = 1.0   # FTS column; needed by MinConfidence predicate
```

These fields exist on the `entries` FTS5 table but were not previously surfaced through `ScoredEntry`. **Adding all three here is a hard prerequisite for Tasks 5 (predicates) and 13 (agentic router) — do not split.**

In `src/mnemosyne/retrieval/hybrid.py` `HybridRetriever.search`, after ranking and before return, when `max_tokens` is given:
```python
def _budget_fill(results: list[ScoredEntry], max_tokens: int) -> list[ScoredEntry]:
    import tiktoken
    from .. import tiers
    enc = tiktoken.get_encoding("cl100k_base")
    used = 0
    out: list[ScoredEntry] = []
    for entry in results:
        # Try L1 first
        l1 = tiers.get_l1(entry.id, entry.content or "")
        l1_cost = len(enc.encode(l1))
        if used + l1_cost <= max_tokens:
            entry.content = l1
            entry.tier_used = "L1"
            used += l1_cost
            out.append(entry)
            continue
        # Drop to L0
        l0 = tiers.get_l0(entry.id, entry.content or "")
        l0_cost = len(enc.encode(l0))
        if used + l0_cost <= max_tokens:
            entry.content = l0
            entry.tier_used = "L0"
            used += l0_cost
            out.append(entry)
            continue
        # No room
        break
    return out

# In .search() method:
if max_tokens is not None and max_tokens > 0:
    results = _budget_fill(results, max_tokens)
```

Add `max_tokens: int | None = None` to `HybridRetriever.search` signature and `Mnemosyne.search` signature. The `Mnemosyne.search` return needs to include `tier_used` in the dict it builds.

- [ ] **Step 3: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_token_budget.py -v
git add src/mnemosyne/retrieval/hybrid.py src/mnemosyne/retrieval/models.py src/mnemosyne/__init__.py tests/test_token_budget.py
git commit -m "feat(retrieval): max_tokens parameter — greedy L1→L0 budget fill"
```

---

### Task 11: Token cache for performance

**Files:**
- Modify: `src/mnemosyne/tiers.py` (cache token counts in module-level dict)

**Background:** `_budget_fill` calls `tiktoken.encode()` once per result per tier; on hot search paths this is expensive. Cache `entry_id → (l0_tokens, l1_tokens)` in memory.

- [ ] **Step 1: Add token cache**

In `src/mnemosyne/tiers.py`:
```python
_TOKEN_CACHE: dict[str, dict[str, int]] = {}  # entry_id → {"L0": n, "L1": n}


def count_tokens(entry_id: str, tier: str, body: str) -> int:
    """Return token count for a tier, cached per entry_id."""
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
    cache_entry[tier] = n
    return n


# Invalidate cache on supersede
_orig_invalidate = invalidate

def invalidate(entry_id: str) -> None:
    _TOKEN_CACHE.pop(entry_id, None)
    _orig_invalidate(entry_id)
```

Then in `hybrid.py:_budget_fill`, replace `len(enc.encode(...))` calls with `tiers.count_tokens(...)`.

- [ ] **Step 2: Commit**

```bash
.venv/bin/python -m pytest tests/test_token_budget.py tests/ -v
git add src/mnemosyne/tiers.py src/mnemosyne/retrieval/hybrid.py
git commit -m "perf(tiers): cache token counts to keep budget-fill off the hot path"
```

---

### Task 12: Token-budget tests for edge cases

**Files:**
- Test: `tests/test_token_budget.py` (extend)

- [ ] **Step 1: Add edge cases**

Append:
```python
def test_max_tokens_zero_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "hello", description="t")
    r = m.search("hello", max_tokens=0)
    assert r == []


def test_max_tokens_huge_returns_full(tmp_path, monkeypatch):
    """Budget much larger than corpus → all top-K returned with L1."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    for i in range(3):
        m.write(f"user-x{i}.md", f"alpha {i}", description=f"t{i}")
    r = m.search("alpha", max_tokens=100000)
    assert len(r) >= 3
    # All should use L1 tier
    assert all(x["tier_used"] in ("L1", "L2") for x in r)
```

- [ ] **Step 2: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_token_budget.py -v
git add tests/test_token_budget.py
git commit -m "test(token-budget): cover zero-budget and oversized-budget edges"
```

---

## Phase 5: Agentic auto router (Tasks 13-16)

### Task 13: `retrieval/agentic.py` with structural signals

**Files:**
- Create: `src/mnemosyne/retrieval/agentic.py`
- Modify: `src/mnemosyne/config.py` (`[retrieval.auto]` section)
- Test: `tests/test_agentic.py`

**Background:** Per the discussion 2026-04-30 (recorded in dogfood at `topic-agentic-router.md`), thresholds-on-normalized-scores are nonsense. v0.3 uses **3 structural signals + 1 estimable ratio**:

| Signal | Trigger | Action |
|---|---|---|
| Zero results from initial strategy | `len(results) == 0` | Try broader strategy (BM25 → hybrid; drop source filters) |
| Few results | `len(results) < 3` | Expand relations 1 hop |
| Flat top-3 | `top-2 / top-1 ≥ 0.83` (configurable) | Invoke LLM judge if available |
| Temporal hint mismatch | query has time word AND no recent | Fall back to recent within window |

The 0.83 ratio is the only number — set as default, eval calibrates later.

- [ ] **Step 1: Write tests**

Create `tests/test_agentic.py`:
```python
"""Tests for the agentic auto router."""


def test_auto_returns_results_for_clear_query(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "very specific unique term", description="t")
    results = m.search("very specific unique term", strategy="auto")
    assert results
    assert "specific" in results[0]["content"].lower()


def test_auto_metadata_records_no_escalation(tmp_path, monkeypatch):
    """Healthy query: tier 1 only, no escalation."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval import agentic
    m = Mnemosyne()
    m.write("user-x.md", "very specific unique term", description="t")
    result = agentic.search(m, "very specific unique term")
    assert result.metadata.get("escalated") is False
    assert result.metadata.get("initial_strategy") in ("bm25", "hybrid")


def test_auto_zero_results_escalates(tmp_path, monkeypatch):
    """Zero-result query should attempt escalation (and likely still fail, but visibly)."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval import agentic
    m = Mnemosyne()
    m.write("user-x.md", "alpha beta", description="t")
    result = agentic.search(m, "completely unrelated zzzzzzzzz query")
    # Whether or not it found anything, it should have tried to escalate
    if not result.results:
        assert result.metadata.get("escalated") is True


def test_auto_recent_with_temporal_hint(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval import agentic
    m = Mnemosyne()
    m.write("user-x.md", "alpha", description="t")
    result = agentic.search(m, "what happened recently")
    # The router should have either run recent or escalated to it
    assert "recent" in (result.metadata.get("final_strategy") or "")


def test_evaluate_returns_zero_for_empty_results():
    """_evaluate isolated unit test: zero results."""
    from mnemosyne.retrieval.agentic import _evaluate
    assert _evaluate([], 0.83) == "zero"


def test_evaluate_returns_few_for_small_count():
    """_evaluate isolated unit test: 1-2 results = few."""
    from mnemosyne.retrieval.agentic import _evaluate
    from mnemosyne.retrieval.models import ScoredEntry, ScoreBreakdown
    one = ScoredEntry(id="a", path="x.md", content="", scores=ScoreBreakdown(combined=1.0))
    assert _evaluate([one], 0.83) == "few"
    assert _evaluate([one, one], 0.83) == "few"


def test_evaluate_returns_flat_for_clustered_top_scores():
    """_evaluate isolated unit test: top-2 score >= ratio * top-1."""
    from mnemosyne.retrieval.agentic import _evaluate
    from mnemosyne.retrieval.models import ScoredEntry, ScoreBreakdown
    es = [
        ScoredEntry(id="a", path="x.md", content="", scores=ScoreBreakdown(combined=1.0)),
        ScoredEntry(id="b", path="y.md", content="", scores=ScoreBreakdown(combined=0.95)),
        ScoredEntry(id="c", path="z.md", content="", scores=ScoreBreakdown(combined=0.9)),
    ]
    # 0.95 / 1.0 = 0.95 >= 0.83 → flat
    assert _evaluate(es, 0.83) == "flat"


def test_evaluate_returns_healthy_for_clear_winner():
    """_evaluate isolated unit test: top-1 dominates."""
    from mnemosyne.retrieval.agentic import _evaluate
    from mnemosyne.retrieval.models import ScoredEntry, ScoreBreakdown
    es = [
        ScoredEntry(id="a", path="x.md", content="", scores=ScoreBreakdown(combined=1.0)),
        ScoredEntry(id="b", path="y.md", content="", scores=ScoreBreakdown(combined=0.5)),
        ScoredEntry(id="c", path="z.md", content="", scores=ScoreBreakdown(combined=0.3)),
    ]
    # 0.5 / 1.0 = 0.5 < 0.83 → healthy
    assert _evaluate(es, 0.83) == "healthy"
```

- [ ] **Step 2: Implement `agentic.py`**

Create `src/mnemosyne/retrieval/agentic.py`:
```python
"""Agentic auto retrieval router — structural signal escalation.

Replaces fixed-strategy choice with a multi-step adaptive process:

1. Run cheap strategy (BM25 if short keyword, hybrid if natural language).
2. Evaluate results via 3 structural signals:
   - zero results
   - few results (<3)
   - flat top-3 (top-2 score / top-1 score >= ratio_threshold, default 0.83)
3. Escalate when signal triggers; transparent metadata returned to caller.

See spec §7.1-7.2 (simplified per dogfood discussion 2026-04-30).
"""

from __future__ import annotations

import logging
import re
import time

from .models import RetrievalResult, ScoredEntry
from .registry import register_strategy

logger = logging.getLogger("mnemosyne.agentic")

TEMPORAL_WORDS_RE = re.compile(
    r"\b(recent|latest|today|yesterday|last week|this week|今天|昨天|最近|刚)\b",
    re.IGNORECASE,
)


@register_strategy("auto")
class AgenticAutoStrategy:
    """Marker class for registry; the actual entry point is the ``search`` function."""
    pass


def search(mnemosyne, query, *, top_k: int = 10, ratio_threshold: float = 0.83,
           predicates=None, expand_relations: int = 0, max_tokens=None,
           context=None) -> RetrievalResult:
    """Agentic auto retrieval.

    Returns RetrievalResult with .metadata populated:
        {"initial_strategy": str, "escalated": bool, "escalation_path": list,
         "final_strategy": str, "confidence": str, "total_latency_ms": float}
    """
    # Read agentic config
    cfg = getattr(mnemosyne, "config", None)
    if cfg is not None:
        ratio_threshold = getattr(cfg.retrieval, "auto_ratio_threshold", ratio_threshold)

    t0 = time.perf_counter()
    metadata: dict = {
        "initial_strategy": "",
        "escalated": False,
        "escalation_path": [],
        "final_strategy": "",
        "confidence": "high",
    }

    # ── Tier 1: pick initial strategy ──
    has_temporal = bool(TEMPORAL_WORDS_RE.search(query))
    tokens = query.split()
    if has_temporal:
        initial = "recent"
    elif len(tokens) <= 2:
        initial = "bm25"
    else:
        initial = "hybrid"
    metadata["initial_strategy"] = initial

    # Run initial
    results = _run(mnemosyne, query, initial, top_k=top_k,
                   predicates=predicates, expand_relations=expand_relations,
                   max_tokens=max_tokens)

    # ── Tier 2: evaluate ──
    eval_signal = _evaluate(results, ratio_threshold)
    metadata["confidence"] = eval_signal

    # ── Tier 3: escalate ──
    if eval_signal == "healthy":
        metadata["final_strategy"] = initial
    else:
        metadata["escalated"] = True
        if eval_signal == "zero":
            # Try broadening: drop predicates, escalate strategy
            results = _run(mnemosyne, query, "hybrid", top_k=top_k,
                           predicates=None, expand_relations=expand_relations,
                           max_tokens=max_tokens)
            metadata["escalation_path"].append({"step": "broaden_filters",
                                                 "reason": "zero results"})
            if not results:
                results = _run(mnemosyne, query, "recent", top_k=top_k,
                               max_tokens=max_tokens)
                metadata["escalation_path"].append({"step": "fallback_recent",
                                                     "reason": "still zero after broaden"})
            metadata["final_strategy"] = "hybrid+broaden"
        elif eval_signal == "few":
            results = _run(mnemosyne, query, initial, top_k=top_k,
                           predicates=predicates,
                           expand_relations=max(1, expand_relations),
                           max_tokens=max_tokens)
            metadata["escalation_path"].append({"step": "expand_relations",
                                                 "depth": 1,
                                                 "reason": "few results"})
            metadata["final_strategy"] = f"{initial}+expand1"
        elif eval_signal == "flat":
            judge_results = _try_judge(mnemosyne, query, results, top_k=top_k)
            if judge_results is not None:
                results = judge_results
                metadata["escalation_path"].append({"step": "judge",
                                                     "reason": "flat top-3"})
                metadata["final_strategy"] = f"{initial}+judge"
            else:
                metadata["final_strategy"] = initial  # judge unavailable

    # ── Tier 4: return ──
    metadata["total_latency_ms"] = (time.perf_counter() - t0) * 1000

    return RetrievalResult(
        query=query,
        results=results,
        strategy="auto",
        latency_ms=metadata["total_latency_ms"],
        metadata=metadata,
    )


def _run(mnemosyne, query, strategy, *, top_k, predicates=None,
         expand_relations=0, max_tokens=None) -> list[ScoredEntry]:
    """Run a single strategy via the underlying SDK and return ScoredEntry list."""
    # Recursion guard: agentic router must never call back into "auto"
    assert strategy != "auto", "agentic._run received strategy='auto' — recursion guard"
    raw = mnemosyne.search(
        query, strategy=strategy, top_k=top_k,
        predicates=predicates, expand_relations=expand_relations,
        max_tokens=max_tokens,
    )
    # Convert dict results back to ScoredEntry-shaped objects for uniform handling.
    # (mnemosyne.search returns dicts.)
    from .models import ScoreBreakdown
    out = []
    for r in raw:
        out.append(ScoredEntry(
            id=r["id"], path=r["path"], content=r.get("content", ""),
            timestamp=r.get("timestamp", ""),
            scores=ScoreBreakdown(combined=r.get("rank", 0) or 0),
            rank=r.get("rank", 0) or 0,
            tier_used=r.get("tier_used", "L2"),
        ))
    return out


def _evaluate(results: list[ScoredEntry], ratio_threshold: float) -> str:
    """Return one of: 'healthy' | 'zero' | 'few' | 'flat'."""
    n = len(results)
    if n == 0:
        return "zero"
    if n < 3:
        return "few"
    # Check flatness: top-2 / top-1
    s1 = abs(results[0].scores.combined) or 1.0
    s2 = abs(results[1].scores.combined)
    if s1 > 0 and (s2 / s1) >= ratio_threshold:
        return "flat"
    return "healthy"


def _try_judge(mnemosyne, query, candidates, *, top_k) -> list[ScoredEntry] | None:
    """Run LLM judge over candidates if configured; otherwise return None.

    NOTE: Read `src/mnemosyne/retrieval/judge.py` first — the actual signature
    is ``select_relevant(query, manifest, max_files=N, *, use_llm=None)`` where
    `manifest` items have specific shape requirements. Adapt to the real API,
    not what's sketched below.
    """
    try:
        from .judge import select_relevant
        cfg = getattr(mnemosyne, "config", None)
        model = cfg.model_for("default") if cfg else None
        if model is None or not getattr(model, "model", None):
            return None
        # Convert to manifest format judge expects (check judge.py for exact shape)
        manifest = [
            {"id": e.id, "path": e.path, "snippet": (e.content or "")[:200]}
            for e in candidates
        ]
        # Real signature: select_relevant(query, manifest, max_files=top_k, use_llm=True)
        # Verify against current judge.py and adapt; this is a sketch.
        ranked_ids = select_relevant(query, manifest, max_files=top_k, use_llm=True)
        # Re-order candidates by judge ranking
        order = {mid: i for i, mid in enumerate(ranked_ids)}
        return sorted(candidates, key=lambda e: order.get(e.id, 999))
    except Exception as exc:  # noqa: BLE001
        logger.debug("judge escalation unavailable: %s", exc)
        return None
```

NOTE: `judge.select_relevant` may have a slightly different signature than I've assumed; read `src/mnemosyne/retrieval/judge.py` and adapt.

- [ ] **Step 3: Add `[retrieval.auto]` config section**

In `config.py` `RetrievalConfig`:
```python
    auto_ratio_threshold: float = 0.83
    auto_max_escalations: int = 2
    auto_budget_ms: int = 200
```

- [ ] **Step 4: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_agentic.py -v
git add src/mnemosyne/retrieval/agentic.py src/mnemosyne/config.py tests/test_agentic.py
git commit -m "feat(retrieval): agentic auto router with structural signal escalation"
```

---

### Task 14: Wire `auto` as default strategy

**Files:**
- Modify: `src/mnemosyne/__init__.py` (Mnemosyne.search dispatches to agentic when strategy="auto")
- Modify: `src/mnemosyne/config.py` (`retrieval.strategy` default → "auto")
- Test: `tests/test_agentic.py`

- [ ] **Step 1: Update default**

In `src/mnemosyne/config.py` `RetrievalConfig`:
```python
    strategy: str = "auto"  # was "hybrid"
```

In `src/mnemosyne/__init__.py` `Mnemosyne.search`:
```python
    def search(self, query, top_k=None, strategy=None, **kwargs):
        strategy = strategy or self.config.retrieval.strategy
        if strategy == "auto":
            from .retrieval import agentic
            result = agentic.search(self, query, top_k=top_k or self.config.retrieval.default_top_k, **kwargs)
            return [
                {"id": e.id, "path": e.path, "content": (e.content or "")[:200],
                 "rank": e.rank, "source": getattr(e, "source", "manual"),
                 "confidence": getattr(e, "confidence", 1.0),
                 "tier_used": getattr(e, "tier_used", "L2")}
                for e in result.results
            ]
        # Else fall through to existing logic
        ...existing...
```

- [ ] **Step 2: Add test**

Append to `tests/test_agentic.py`:
```python
def test_default_strategy_is_auto(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    assert m.config.retrieval.strategy == "auto"
```

- [ ] **Step 3: Run all tests + commit**

```bash
.venv/bin/python -m pytest tests/ -v
git add src/mnemosyne/__init__.py src/mnemosyne/config.py tests/test_agentic.py
git commit -m "feat(retrieval): default strategy is now 'auto' (agentic router)"
```

---

### Task 15: Eval harness adds `auto` strategy + ratio A/B

**Files:**
- Modify: `tests/retrieval_eval/bench.py`

- [ ] **Step 1: Update bench.py**

Add support for testing `auto` and the ratio A/B:
```python
# In main(), if --strategies includes "auto-ab", run auto with 3 different ratio thresholds
if "auto-ab" in args.strategies:
    for ratio in [0.7, 0.83, 0.9]:
        # Patch ratio via config
        m_cfg = m.config
        m_cfg.retrieval.auto_ratio_threshold = ratio
        r = run_strategy(m, queries, "auto", top_k=args.top_k)
        print(f"auto(ratio={ratio:.2f}){'':10} {r.recall_at_k:>10.2f} {r.mrr:>8.2f} "
              f"{r.mean_latency_ms:>10.1f} {r.n_queries:>5}")
```

- [ ] **Step 2: Smoke + commit**

```bash
.venv/bin/python -m tests.retrieval_eval.bench --strategies auto,bm25,hybrid
git add tests/retrieval_eval/bench.py
git commit -m "test(eval): add auto strategy + ratio A/B comparison"
```

---

### Task 16: Update README eval table with v0.3 numbers

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Run final eval**

```bash
.venv/bin/python -m tests.retrieval_eval.bench --strategies bm25,hybrid,auto > /tmp/v03_eval.txt
cat /tmp/v03_eval.txt
```

- [ ] **Step 2: Update README's "Retrieval" section** with the new auto row.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs(readme): update eval baseline with v0.3 auto strategy"
```

---

## Phase 6: MCP + CLI surface (Tasks 17-19)

### Task 17: MCP `search` tool extended parameters

**Files:**
- Modify: `src/mnemosyne/mcp_server.py`

- [ ] **Step 1: Extend `_build_search`**

Add `source_filter: str = ""`, `max_tokens: int = 0`, `expand_relations: int = 0` parameters. Wire to `m.search(...)`.

- [ ] **Step 2: Run all tests + commit**

```bash
.venv/bin/python -m pytest tests/ -v
git add src/mnemosyne/mcp_server.py
git commit -m "feat(mcp): search tool gains source_filter/max_tokens/expand_relations"
```

---

### Task 18: MCP `read_memory` adds `tier` parameter

**Files:**
- Modify: `src/mnemosyne/mcp_server.py`

- [ ] **Step 1: Extend `_build_read_memory`**

Add `tier: str = "L2"`. When tier ≠ L2, after reading the file, replace each entry's body with `tiers.get_l0`/`get_l1`.

- [ ] **Step 2: Run + commit**

```bash
git add src/mnemosyne/mcp_server.py
git commit -m "feat(mcp): read_memory tool gains tier parameter (L0/L1/L2)"
```

---

### Task 19: CLI `search` flags

**Files:**
- Modify: `src/mnemosyne/cli.py`

- [ ] **Step 1: Add flags**

In CLI `search` command, add:
```python
source_filter: str = typer.Option("", "--source-filter"),
max_tokens: int = typer.Option(0, "--max-tokens"),
expand_relations: int = typer.Option(0, "--expand-relations"),
```

Pass kwargs through. When `--max-tokens > 0`, the table should show `tier_used` column.

- [ ] **Step 2: Run + commit**

```bash
git add src/mnemosyne/cli.py
git commit -m "feat(cli): search flags for source-filter/max-tokens/expand-relations"
```

---

## Phase 7: Docs + Examples (Tasks 20-23)

### Task 20: `docs/retrieval.md`

**Files:**
- Create: `docs/retrieval.md`

Content covers:
- Strategy menu (bm25/hybrid/recent/auto/judge)
- Auto router decision tree (text + Mermaid diagram)
- Eval data table (from bench.py output)
- How to register a custom strategy (registry + decorator example)
- Config knobs (`[retrieval]` and `[retrieval.auto]`)

Length target: ~500 lines.

- [ ] **Commit**

```bash
git add docs/retrieval.md
git commit -m "docs: add docs/retrieval.md — auto router + custom strategies"
```

---

### Task 21: `docs/history.md`

Covers `m.history.why`, `m.history.as_of`, `m.history.provenance` with example transcripts.

- [ ] **Commit**

```bash
git add docs/history.md
git commit -m "docs: add docs/history.md — provenance and time-travel"
```

---

### Task 22: `examples/forensics_demo.py`

A runnable script that:
1. Sets up a small store with deliberate supersede chains
2. Calls `m.history.why("query")` → prints evidence chain
3. Calls `m.history.as_of("yesterday")` → prints snapshot

- [ ] **Commit**

```bash
git add examples/forensics_demo.py
git commit -m "examples: add forensics_demo — why and as_of in action"
```

---

### Task 23: `examples/bootstrap_pattern.py`

Demonstrates plugging `m.context.bootstrap()` into an agent loop's system message.

- [ ] **Commit**

```bash
git add examples/bootstrap_pattern.py
git commit -m "examples: add bootstrap_pattern — agent loop integration"
```

---

## Phase 8: Lint + verification (Tasks 24-27)

### Task 24: Ruff format pass

**Files:**
- All v0.2/v0.3 modified files

- [ ] **Step 1: Auto-format**

```bash
.venv/bin/ruff format src/ tests/
.venv/bin/ruff check --fix src/ tests/
```

- [ ] **Step 2: Verify tests still pass**

```bash
.venv/bin/python -m pytest tests/ -v
```

- [ ] **Step 3: Commit**

```bash
git add -u
git commit -m "chore: ruff format + safe auto-fixes across v0.3 surface"
```

---

### Task 25: Update CHANGELOG

**Files:**
- Modify: `CHANGELOG.md`

Add v0.3 internal section above the unreleased section. Cover all v0.3 deliverables.

- [ ] **Commit**

```bash
git add CHANGELOG.md
git commit -m "docs(changelog): v0.3 internal — agentic retrieval + extension points"
```

---

### Task 26: Update README

**Files:**
- Modify: `README.md`

Add v0.3 features to the feature list (auto router, predicates, token-budget). Update the Roadmap section to mark v0.3 ✅. Mention dogfood-driven UX fixes.

- [ ] **Commit**

```bash
git add README.md
git commit -m "docs(readme): document v0.3 features + fixed roadmap status"
```

---

### Task 27: Verification + tag

- [ ] **Step 1: All tests green**

```bash
.venv/bin/python -m pytest tests/ -v
```

- [ ] **Step 2: Lint + types green**

```bash
.venv/bin/ruff check src/ tests/
.venv/bin/ruff format --check src/ tests/
```

- [ ] **Step 3: Zero-config quickstart with auto**

```bash
rm -rf /tmp/v03_test && env MNEMOSYNE_ROOT=/tmp/v03_test \
  .venv/bin/mnemosyne write --path "user-test.md" --content "hello world" --description "test"
env MNEMOSYNE_ROOT=/tmp/v03_test .venv/bin/mnemosyne search "hello"  # uses auto by default
env MNEMOSYNE_ROOT=/tmp/v03_test .venv/bin/mnemosyne fsck
```

Expected: search uses auto, returns the entry, fsck green.

- [ ] **Step 4: Litellm noise check**

```bash
unset OPENAI_API_KEY DEEPSEEK_API_KEY ANTHROPIC_API_KEY
env MNEMOSYNE_ROOT=/tmp/v03_test .venv/bin/mnemosyne bootstrap --budget 500 2>&1 | grep -i litellm
```

Expected: no output (no litellm noise).

- [ ] **Step 5: Eval baseline updated**

Run final eval and confirm `auto` row appears in bench output and matches README.

- [ ] **Step 6: Tag v0.3-internal**

```bash
git tag -a v0.3-internal -m "Internal milestone: agentic retrieval + extension points + dogfood fixes"
```

---

## Verification gate (v0.3 internal)

- All tests pass (target: 80+ from v0.2's 60)
- `mnemosyne search` defaults to auto router
- Bootstrap with no API key produces no litellm noise
- Eval data shows auto strategy results (recall@5 / MRR / mean_ms / cost)
- README + CHANGELOG reflect v0.3
- Tag `v0.3-internal` exists

---

## Out of scope (deferred to v0.4+)

- **Source 协议 + mac source** → v0.4 (next plan)
- **Migration tooling (OC + Hermes)** → v0.4 / v1.0
- **MCP `relate` tool** → v1.0+ (decided not to add per spec §4.3)
- **Strategy registry adoption by core strategies** → only `auto` registers in v0.3; bm25/hybrid/judge use registry in v1.0+
- **`extractor.py` emits relations on extract** → v0.4 candidate (currently a "minor" item from spec)
- **Reflection / memory-test / hooks / pre-warm** → deferred backlog (post-v1.0 retro)

---

## Reference

- v1.0 Design Spec: `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md`
- v0.2 Plan: `docs/superpowers/plans/2026-04-29-mnemosyne-v0.2-foundation.md`
- Dogfood store: `~/.mnemosyne-agent/`
