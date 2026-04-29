# Mnemosyne v1.0 Design

> **Date**: 2026-04-29 | **Status**: Approved (brainstorming output) | **Authors**: bamboo + Claude (brainstorming)
>
> Validated v1.0 design for Mnemosyne — local-first, agent-agnostic memory infrastructure. Synthesizes 7 sections of brainstorming dialogue into the implementation contract for the v0.2 → v1.0 trajectory.

---

## 1. Executive summary

Mnemosyne already exists as a ~9,300-LOC alpha-stage Python package fusing ideas from Claude Code (MEMORY.md), OpenViking (L0/L1/L2 + hotness + relations), OpenChronicle (Markdown + SQLite + supersede), Mem0 (hybrid retrieval), and Hermes (memory tool API). The current state has solid plumbing but several "orphan modules" — code that is well-implemented yet not surfaced through the SDK / CLI / MCP. The README has architecture drift versus SPEC, tests are thin, and several aspirational features in SPEC have no code.

**This document describes the v1.0 endpoint**: a polished public release positioned as **agent-native cognitive infrastructure** — the substrate any agent uses for persistent memory. Not "another memory library." The differentiation is in five latent properties of the existing architecture that v1.0 will surface:

- **🧬 Memory-as-source-code** — Markdown + git, human and agent share the same artifacts
- **🔬 Supersede over overwrite** — timeline preserved, hallucinations debuggable
- **🌗 Dual-track storage** — Markdown is canonical, SQLite is purely derived
- **🪞 Index-as-context-contract** — `.index.md` is the agent's required-reading table of contents
- **🧠 Tier = token economics** — L0/L1/L2 makes token cost a first-class API parameter

Plus four new agent-native primitives, a Source protocol that elevates "screen capture" (vendored from OpenChronicle) to a generic signal-source contract, and an agentic auto-retrieval router that adapts query-by-query.

**Release shape**: internal milestones v0.2 → v0.3 → v0.4, single public PyPI release at v1.0.

---

## 2. Scope

### In scope (v1.0)

- Surfacing five latent properties through SDK / CLI / MCP (the **5 显化**)
- Four new agent-native primitives: bootstrap_prompt + auto-index sync, relation-aware retrieval, token-budgeted search, provenance/why/as-of
- Source protocol + `mnemosyne-source-mac` as first sibling-package implementation (vendoring OpenChronicle's `mac-ax-watcher`)
- Agentic auto retrieval router (4-tier escalation model)
- Four cheap extension points for forward compatibility (StructuredQuery, SearchContext, Predicate protocol, open metadata dict)
- Pluggable embedding backend (TF-IDF default, sentence-transformers via extra)
- Eval harness (`tests/retrieval_eval/`)
- Migration tooling for OpenChronicle and Hermes
- Polished release: docs/, examples/, README rewrite, CHANGELOG, CONTRIBUTING, LICENSE, mkdocs site

### Out of scope (deferred to v1.x)

Captured as **deferred backlog** in the SPEC for revisit after v1.0:

1. Reflection loop (LLM-driven self-audit of index)
2. Memory contract testing (`.test.md` files for retrieval assertions)
3. Hooks system (`pre_write` / `post_search` / `on_supersede`)
4. Pre-warm / working set
5. Multi-agent provenance (`agent_id` field + weighted retrieval)
6. Nine of sixteen future complex-retrieval dimensions: multi-modal queries, conversational context-awareness, compositional/multi-hop, cross-source verification, hypothetical/counterfactual, comparative, stream/subscription, negation, causal chains, privacy-aware filtering
7. Cross-platform sources (Linux dbus, Windows UIAutomation, browser extensions)
8. Vision pipeline for screenshots
9. Mem0 / Letta / MemGPT migration tools

### Guiding principle

**Foundation can be refactored to serve the narrative.** The user explicitly granted: if existing modules block the agent-native story, refactor them. Three places we know we'll exercise this:

- `Mnemosyne` facade — namespacing introduced in v0.2
- `tiers.py` L0/L1 — moves from in-memory functions to persistent files
- 7-prefix flat naming — preserved, but `event-*` files become daily rollups across all sources to handle screen-source volume without violating `store/files.py:122`'s slash-rejection invariant

---

## 3. Target architecture (v1.0 endpoint)

### 3.1 Module map

```
mnemosyne/                          ← core package (PyPI: mnemosyne)
  __init__.py                       ← refactored: facade with namespaces
  paths.py                          ← unchanged
  config.py                         ← +[sources] +[git] sections
  _db.py                            ← unchanged

  store/
    files.py                        ← unchanged (Markdown invariant locked)
    fts.py                          ← unchanged (FTS5 is derived)
    entries.py                      ← +emit derived_from on supersede
    git.py                          ← NEW: thin wrapper (init/add/commit/diff/log)

  retrieval/
    bm25.py / vector.py / models.py ← models.py extended for SearchContext, Predicate, StructuredQuery, metadata
    vector.py                       ← pluggable backend (TF-IDF / sentence-transformers / OpenAI)
    hybrid.py                       ← +expand_relations parameter, +max_tokens budget
    judge.py                        ← unchanged; auto-router exposes it
    agentic.py                      ← NEW: 4-tier escalating router (default strategy)

  index.py                          ← refactored: auto-sync hooks on entries.create_file/append_entry
  tiers.py                          ← refactored: L0/L1 persistent at .tiers/{entry_id}.{l0,l1}.md
  relations.py                      ← unchanged; SDK and MCP expose it
  hotness.py                        ← unchanged
  extractor.py                      ← minor: emit relations + provenance metadata
  compact.py                        ← graceful LLM fallback to deterministic merge
  context.py                        ← NEW: bootstrap_prompt(budget) with strict tiktoken accounting
  provenance.py                     ← NEW: provenance/why/as_of (as_of is git-based)

  sources/
    protocol.py                     ← NEW: Source / Observation / Sink dataclasses & Protocol
    daemon.py                       ← NEW: in-process coordinator + MnemosyneSink

  mcp_server.py                     ← +why tool; extend search/get_context/read_memory parameters
  cli.py                            ← +diff/commit/log/why/as-of/fsck/export/reindex/bootstrap/expand/relate/sources/screen/eval

mnemosyne-source-mac/               ← sibling package (PyPI: mnemosyne-source-mac)
  src/mnemosyne_source_mac/
    __init__.py                     ← MacScreenSource implements Source protocol
    watcher.py / ax_capture.py /
    s1_parser.py / event_dispatcher.py /
    screenshot.py / window_meta.py  ← vendored from OpenChronicle (MIT, attributed)
    raw_archive.py                  ← NEW: source-internal archive (replaces OC's capture-buffer)
  resources/
    mac-ax-watcher.swift            ← vendored from OC
    build-mac-ax-watcher.sh         ← vendored from OC
```

### 3.2 Locked invariants

1. **Plain-text files are canonical, SQLite is derived.** Markdown content + `.index.md` are authoritative. `.relations.json` is the **portable/git representation** of relations; SQLite's `relations` table is the **operational store** kept in sync — both are real, but only the JSON is portable across machines and entered into git. SQLite plus `.tiers/` plus access logs are reconstructable indices. `mnemosyne fsck` enforces consistency between the canonical layer and its derived indices.
2. **`.index.md` is contract.** Auto-synced on every entry creation; hard cap 200 lines / 25 KB; LRU pruning by hotness when full; agents always see fresh table-of-contents.
3. **Supersede never destroys.** Entries marked superseded with `~~strikethrough~~` and `#superseded-by:{id}`. Provenance chains queryable via `m.history.provenance()`.
4. **L0/L1 persist on disk.** Stored as `.tiers/{entry_id}.l0.md` / `.l1.md` (git-ignored). Lazy generation; LLM-backed when configured, deterministic fallback otherwise.
5. **Source-agnostic pipeline.** Every entry — manual / chat / screen / future sources — flows through `m.write()` and the same dedup / extractor / index / relations machinery.
6. **Single retrieval surface.** `search` with `source_filter` parameter — no separate "captures search" or "screen search" tool.

### 3.3 What's in git versus .gitignore

```
in git:                           in .gitignore:
  *.md                              *.db, *.db-shm, *.db-wal
  .index.md                         .tiers/
  .relations.json                   sources/<name>/raw/  (per-source archives)
```

This makes the plain-text canonical claim concrete: clone the repo, `mnemosyne reindex`, full functionality restored.

---

## 4. API surfaces

### 4.1 SDK (hybrid: flat for CRUD/search, namespaced for new capabilities)

```python
m = Mnemosyne()

# Flat (universal verbs, backward compatible, kept forever)
m.write(path, content, *, tags=None, source="manual", confidence=1.0, description=None) -> str
m.read(path, *, tail_n=10, since=None, until=None) -> dict
m.search(query, *, strategy="auto", top_k=10, source_filter=None, max_tokens=None,
         expand_relations=0, predicates=None, context=None) -> RetrievalResult
m.supersede(path, old_id, new_content, *, reason="", tags=None) -> str
m.list_files() -> list[FileSummary]
m.fsck() -> FsckReport
m.export(target_dir: Path) -> None
m.reindex(*, from_markdown=True) -> tuple[int, int]
m.compact() -> CompactStats
m.rebuild_index() -> tuple[int, int]
m.rebuild_memory_index() -> int

# Namespaces (new capabilities, organized by domain)
m.context.bootstrap(budget_tokens=2000, *, include_index=True, include_recent=5, include_hot=3) -> str
m.context.expand(entry_id, tier="L2") -> str

m.history.why(query, *, top_k=3) -> list[EvidenceLink]
m.history.as_of(date_iso) -> MemorySnapshot
m.history.provenance(entry_id, *, max_depth=5) -> ProvenanceTree

m.relations.add(source_id, target_id, *, rel_type="related_to", reason="", resource_uri="") -> Relation
m.relations.get(memory_id, *, direction="both") -> list[Relation]
m.relations.expand(memory_id, *, depth=2) -> list[str]
m.relations.delete(source_id, target_id, *, rel_type=None) -> int

m.git.init() -> None
m.git.commit(message, *, include_paths=None) -> str  # rejects messages without `memory:` prefix unless override
m.git.diff() -> StructuredDiff  # {added, superseded, modified_frontmatter}
m.git.log(*, path=None, limit=20) -> list[GitLogEntry]

m.sources.register(source: Source) -> None
m.sources.list() -> list[SourceInfo]
m.sources.start() -> None
m.sources.stop() -> None
m.sources.health() -> dict
```

### 4.2 CLI

```
# Existing (unchanged): write read list status rebuild-index rebuild-memory-index extract compact

# Search (extended parameters)
mnemosyne search QUERY [--strategy auto|bm25|vector|hybrid|judge|recent]
                       [--top K] [--source-filter screen|chat|manual]
                       [--max-tokens N] [--expand-relations N]

# Context (new)
mnemosyne bootstrap [--budget 2000] [--format text|json]
mnemosyne expand ENTRY_ID [--tier L0|L1|L2]

# History (new)
mnemosyne why "natural language query"
mnemosyne as-of YYYY-MM-DD [--allow-degraded]

# Relations (new)
mnemosyne relate ENTRY_A ENTRY_B --type derived_from --reason "..."

# Storage / git (new)
mnemosyne fsck
mnemosyne export PATH
mnemosyne reindex [--from-markdown]
mnemosyne diff
mnemosyne commit -m "memory: ..."
mnemosyne log [--path X] [--limit 20]

# Sources (new)
mnemosyne sources list
mnemosyne sources health
mnemosyne sources start / stop
mnemosyne screen --watch / --pause / --resume       # delegates to mnemosyne-source-mac

# Eval (new)
mnemosyne eval [--strategy auto|bm25|...] [--queries PATH]

# Migration (new)
mnemosyne migrate from-openchronicle PATH
mnemosyne migrate from-hermes PATH

# Existing: extract gains --apply flag to actually persist results
mnemosyne extract --messages-file F [--apply]
```

### 4.3 MCP tools (7 → 8)

Existing 7 retained: `list_memories`, `read_memory`, `search`, `recent_activity`, `get_context`, `write_memory`, `supersede_memory`.

**Extended parameters**:
- `search`: + `source_filter`, `max_tokens`, `expand_relations`
- `read_memory`: + `tier` (L0/L1/L2, default L2)
- `get_context`: + `budget_tokens` (default 2000) — repurposed as "bootstrap" without renaming

**New (1)**:
- `why` — provenance chain for a query: returns `[EvidenceLink]` with matched_entry, evidence_chain, original_source_entry, confidence

Total: 8 tools. Deliberately no separate `bootstrap` tool (would duplicate `get_context`); no separate `relate` tool (avoid agent decision overload — relations expressed via `write_memory` natural language or SDK/CLI).

---

## 5. The 5 显化 — implementation

### 5.1 🧬 Memory-as-source-code

`store/git.py`: thin subprocess wrapper. On `Mnemosyne.__init__()`, if `store_root/.git` absent and `config.git.auto_init=True` (default), runs `git init` and writes default `.gitignore` excluding derived files.

`m.git.commit(msg)`: enforces `memory:` prefix (configurable: `add` / `supersede` / `compact` / `source`); auto-stages markdown + `.index.md` + `.relations.json`; refuses to stage `.tiers/` / `*.db`.

`m.git.diff()` returns structured `{added: [entry_ids], superseded: [...], modified_frontmatter: [...]}`. `m.git.log()` parses commit prefixes for typed history.

**Auto-commit default mode**: `git.auto_commit_mode = "batched"` (default) — commits on threshold (10 writes) or idle timeout (5min). Alternatives: `"off"`, `"per-op"`. Commit message auto-generated as `memory: batch (3 add, 1 supersede)` etc.

### 5.2 🔬 Supersede manifestation — `provenance.py`

Pure read-side module; zero new storage. Walks existing supersede chains in markdown + relations in SQLite.

- `m.history.provenance(entry_id, max_depth=5) -> ProvenanceTree`: nested `{entry, supersedes_chain, derived_from, references}`.
- `m.history.why(query) -> list[EvidenceLink]`: top-3 hybrid hits → walk provenance → flatten to evidence trail.
- `m.history.as_of(date)`: **git-based reconstruction**. Resolves nearest commit ≤ date via `git rev-list --until=<date> -1 HEAD`, walks tree, parses each markdown blob, returns `MemorySnapshot`. Strict by default; `--allow-degraded` falls back to timestamp filter with explicit warning that compact-induced loss may apply. **When git is not available** (no `.git` directory or `git` binary missing), `as_of` automatically degrades to the timestamp-filter implementation with a `DegradedError`-equivalent log warning — it does **not** raise; the user gets approximate results plus a clear note. This matters because `as_of` lives in `m.history`, not `m.git`, and forensics use cases want graceful degradation.

### 5.3 🌗 Dual-track storage invariant — `fsck` / `export` / `reindex`

`m.fsck()` performs five checks:

1. Per-file entry count parsed from markdown == FTS5 row count
2. `.index.md` lines == `list_memory_files()` correspondence
3. `.relations.json` sidecar == SQLite `relations` table
4. Every `.tiers/*.l0.md` corresponds to a live entry id
5. `git status` shows no uncommitted derived files (i.e., the `.gitignore` is doing its job)

Returns structured `FsckReport`; CLI exits non-zero on any failure with repair suggestion.

`m.export(dir)`: copies `*.md` + `.git/` + `.relations.json` + `.index.md`, **explicitly excludes** SQLite, `.tiers/`, `sources/*/raw/`. Tarball plus `mnemosyne reindex` = full restore on a different machine.

`m.reindex(from_markdown=True)`: drops SQLite + `.tiers/`, walks markdown, rebuilds everything.

### 5.4 🪞 Index as contract — `index.py` refactor + `context.py` new

**`index.py` refactor**:
- `entries.create_file()` triggers `index._on_file_created(path, l0_summary)` — appends `- [Title](path) — {L0}` line.
- `entries.append_entry()` increments per-file counter; every Nth append (configurable `index.refresh_every=5`) refreshes that file's index line with current L1 summary.
- Cap enforcement (200 lines / 25 KB): trigger `_enforce_caps()` post-write. LRU prune lowest-hotness lines until back under cap; pruned files keep their `.md` content but lose index visibility; `needs_compact=True` flag set.

**`context.py` new module**:
- `bootstrap(budget_tokens=2000, ...)`: assembles `.index.md` summary → recent-N entries → high-hotness L1, all token-counted via `tiktoken` (now hard dependency). Strict budget enforcement via low-priority truncation.
- MCP `get_context(budget_tokens=...)` rewires to this.
- In-memory cache with mtime invalidation prevents re-parse on rapid bootstraps.

### 5.5 🧠 Tier-as-token-economics — `tiers.py` rewrite + retrieval extension

**`tiers.py` is a ground-up rewrite, not a surfacing.** The current `tiers.py` (~150 lines) operates at **directory level** with `.abstract.md` / `.overview.md` files generated heuristically. The v1.0 design replaces this with **per-entry** persistent files keyed by `entry_id`. Different storage layout, different invalidation semantics, different generation path. We frame this under "5 显化" because the property it serves (token-aware tiered access) is latent in the existing design — but the implementation is new code, not a refactor of existing functions. Calling this honestly:
- L0 → `.tiers/{entry_id}.l0.md` (~20 tokens, one sentence).
- L1 → `.tiers/{entry_id}.l1.md` (~150-200 tokens, structured overview).
- L2 → entry body in markdown file itself.
- Lazy generation on first read; cache to disk; LLM-backed if configured, deterministic truncation (sentence prefix + paragraph head) otherwise.
- Invalidation: supersede or compact triggers regeneration of affected entries.
- `mnemosyne warm-tiers` CLI for upfront generation.
- Token counts cached as `entry_id → l0_tokens / l1_tokens` columns in SQLite (`tiers` table) to avoid re-counting on hot path.

**`retrieval/hybrid.py` extension**:
- `search(query, max_tokens=None)`: greedy budget filling — top hit gets L1, descend to L0 when tight, extend to lower-ranked when loose.
- Result objects include `tier_used: "L0"|"L1"|"L2"` so agents know what they got.

---

## 6. The 4 new primitives — implementation

### 6.1 bootstrap_prompt + auto-index sync

Covered in §5.4. Concretely: `tiktoken` becomes a hard dependency (~34 KB package); `entries.create_file/append_entry` get hooks that maintain `.index.md` synchronously; LRU pruning by hotness when caps hit.

### 6.2 Relation-aware retrieval

`retrieval/hybrid.py` accepts `expand_relations: int = 0`:
1. Run hybrid → top-K candidates.
2. For each, call `relations.get_related(id, depth=N)`.
3. Append neighbors as L0 with score = original_score × `relation_decay^depth`.
4. Re-rank.

Defaults: `relation_decay = 0.7` (configurable), `expand_relations = 0` (opt-in via parameter or auto-router escalation).

Neighbors **do not compete for top rank** — they're supplementary. Original hits stay at top.

**Note**: `relations.get_related()` currently in the codebase only does depth-1 lookups. Depth-N expansion (used here and via `m.relations.expand(depth=N)`) is **new recursive code** to be added in v0.2 — not pure surfacing of existing functionality. Implementation: BFS over the relations graph with cycle detection, capped at the requested depth.

### 6.3 Token-budgeted search

§5.5 covers the algorithm. `tiktoken` is on the hot path; `tiers` table caches token counts.

### 6.4 Provenance / why / as_of

§5.2 covers semantics. Implementation note: `as_of` is git-based, refusing degraded mode by default. The `--allow-degraded` flag opts into timestamp-filter approximation with explicit warning.

---

## 7. Retrieval design — agentic auto router + extension points

### 7.1 Default strategy: `auto`

`m.search()` with no `strategy=` argument runs the agentic auto router (`retrieval/agentic.py`).

### 7.2 4-tier escalation model

```
TIER 1 — Fast initial pass (microseconds for analysis, 10-50ms for run)
  Analyze query (length, naturalness, temporal hints) + system state
  (vector backend? LLM available? entry count?) → pick cheapest viable strategy
  Run it → top-K candidates with normalized scores

TIER 2 — Quality evaluation (<5ms, statistical, no LLM)
  top-1 normalized score / score spread / result count / temporal relevance
  Healthy → return; unhealthy → escalate

TIER 3 — Adaptive escalation (action depends on failure mode)
  - Low scores (<0.4 across top-K)        → expand_relations 1-hop, retry; still low → 2-hop
  - Flat distribution (no clear winner)   → invoke LLM judge to rerank candidates
  - Zero results                          → upgrade BM25→hybrid / drop source_filter / widen time
  - Temporal hints unmatched              → fall back to recent within time window
  - Tiny store (<50 entries)              → return chronological

TIER 4 — Transparent return
  RetrievalResult.metadata = {
    initial_strategy, escalated, escalation_path,
    final_strategy, confidence, total_latency_ms
  }
```

Configuration in `config.toml`:

```toml
[retrieval.auto]
max_escalations = 2
budget_ms = 200          # soft latency budget
judge_min_query_tokens = 6
escalation_priority = ["expand_relations", "broaden_filters", "judge"]

[retrieval.auto.thresholds]
healthy_top_score = 0.7
weak_top_score = 0.4
healthy_spread = 0.2
ambiguous_spread = 0.05
```

Performance model (target):
- ~85% queries: tier 1 only, 10-50ms
- ~10%: tier 1 + relation expand, 50-150ms
- ~4%: tier 1 + expand + broaden, 100-250ms
- ~1%: tier 1 + judge, 500-1500ms

95th-percentile latency target: <250ms.

**Threshold values are initial estimates pending eval calibration at the v0.3 gate.** The numbers above (0.7 healthy, 0.4 weak, 0.2 spread, 0.05 ambiguous) are educated starting points based on RAG-literature norms and BM25/cosine score distributions; they will be re-tuned by running the eval harness over the seed query set during v0.3. Until then, treat them as defaults to be validated, not as final values. Note also that score normalization (min-max) is sensitive to result-set size: a normalized 0.7 means different things at K=3 vs K=300, so threshold robustness is itself a v0.3 deliverable.

### 7.3 Four cheap extension points (forward compatibility)

To prevent breaking changes when v1.x grows:

**(1) `query` accepts `str | StructuredQuery`**

```python
@dataclass
class StructuredQuery:
    text: str | None = None
    must_have: list[str] = field(default_factory=list)
    must_not: list[str] = field(default_factory=list)
    after: str | None = None
    min_confidence: float | None = None
```

v1.0 implements only `text`; the rest are placeholders.

**Forward-compat contract (locked at v1.0)**: any retrieval implementation receiving a `StructuredQuery` MUST pass through unrecognized fields without raising. This makes adding new fields in v1.x a non-breaking change for community-contributed strategies. Built-in strategies that don't yet honor a field should warn-once via log, not error.

**(2) `context: SearchContext | None = None`**

```python
@dataclass
class SearchContext:
    conversation_history: list[dict] | None = None
    current_task: str | None = None
    agent_id: str | None = None
    time_anchor: str | None = None
    visibility: list[str] | None = None
```

v1.0 uses only `time_anchor` (plumbed to as_of) and `current_task` (plumbed to strategy heuristic). Other fields preserved unused.

**(3) `predicates: list[Predicate] | None = None`**

```python
class Predicate(Protocol):
    def matches(self, entry: ScoredEntry) -> bool: ...
```

Built-ins for v1.0: `SourceIs`, `PathLike`, `AfterDate`, `MinConfidence`. Existing `source_filter` / `path_filter` keyword args lower internally to predicates for unified plumbing.

**(4) `RetrievalResult.metadata: dict[str, Any]` — open dict**

Schema unconstrained. Strategies are free to add fields. Future strategies (multi-hop, query rewrite, etc.) won't require API changes.

Plus: **strategy registry** (not enum) — `@register_strategy("auto")`-style decorator allows community-contributed strategies without core changes.

### 7.4 Pluggable embedding backend

`config.toml`:
```toml
[retrieval]
embedding_backend = "tfidf"  # default; "sentence-transformers" or "openai" with extras
embedding_model = "all-MiniLM-L6-v2"
```

| Backend | Install | Quality | Latency | Privacy |
|---|---|---|---|---|
| TF-IDF (default) | core | weak | 18ms | local |
| sentence-transformers | `pip install mnemosyne[vector-st]` (~80 MB) | strong | 25ms | local |
| OpenAI | `pip install mnemosyne[vector-openai]` + key | strong | varies | cloud |

README explicitly recommends `[vector-st]` for serious use.

### 7.5 Eval harness

```
tests/retrieval_eval/
  fixtures/
    seed_memories.md       # ~200 hand-curated entries across 7 prefixes
    seed_relations.json
  queries/
    queries.jsonl          # ~50 (query, expected_hit_ids) pairs
  bench.py                 # runs all strategies, reports recall@K / MRR / latency
```

CLI: `mnemosyne eval [--strategy auto|...]`. Output table goes into v1.0 README — quantitative differentiation versus competitors is part of the launch story.

---

## 8. Source protocol + mac source

### 8.1 Protocol (~80 LOC in `mnemosyne/sources/protocol.py`)

```python
@dataclass
class Observation:
    source: str
    timestamp: str
    fingerprint: str          # source-computed content hash for source-internal dedup
    payload: dict             # normalized: focused_element, visible_text, url, app, window_title
    raw: dict | None = None   # source-private; not consumed by core
    hint_path: str | None = None
    hint_tags: list[str] = field(default_factory=list)
    confidence: float = 0.5

class Sink(Protocol):
    def observe(self, obs: Observation) -> None: ...

@runtime_checkable
class Source(Protocol):
    name: str
    def start(self, sink: Sink) -> None: ...
    def stop(self) -> None: ...
    def health(self) -> dict: ...
    def poll(self) -> Iterator[Observation] | None: ...  # optional pull mode
```

### 8.2 Daemon and `MnemosyneSink`

`mnemosyne/sources/daemon.py`:
```python
class Daemon:
    def __init__(self, mnemosyne): ...
    def register(self, source: Source) -> None: ...
    def start_all(self) -> None: ...
    def stop_all(self) -> None: ...
```

`MnemosyneSink.observe(obs)` is the unification point. Every observation:
1. Cross-source dedup via fingerprint (rolling 1-hour window, configurable).
2. Convert payload → entry content (helper template per source type).
3. Resolve target file: `obs.hint_path` if given, else daily-rollup `event-{date}.md`.
4. `m.write(...)` — flowing through the same extractor/dedup/index/relations pipeline as manual or chat writes.

This delivers the **source-agnostic pipeline invariant** (§3.2 #5).

### 8.3 `mnemosyne-source-mac` (sibling PyPI package)

Independent repository / package, MIT-licensed. Vendors the bulk of OpenChronicle's `capture/` directory and the Swift binary. Adaptations from OC:

| OC behavior | mac source change |
|---|---|
| `scheduler.py` writes JSON to capture-buffer | Split: scheduling stays in source; writes redirect to `sink.observe(obs)` |
| `captures_fts` separate FTS5 table | Removed — Mnemosyne's `entries` FTS5 covers it |
| `mcp/captures.py` separate tools | Removed — merged into Mnemosyne's `search` / `get_context` |
| 7-day capture-buffer | Becomes `raw_archive.py` inside source; configurable retention; not part of Mnemosyne main store |
| Screenshot base64 in capture | **Default off** (`include_screenshot = false`); not consumed in v1.0; opt-in only |
| Content fingerprint dedup | Preserved as `Observation.fingerprint`; sink performs additional cross-source dedup |
| Heartbeat fallback | Preserved (default 10min) |

**Privacy default — screenshot off**: Documented at four touchpoints to prevent the "user thinks it's on" failure mode:
1. Watcher startup banner
2. `mnemosyne sources health` JSON output
3. `config.toml` comment
4. README "Privacy defaults" section + dedicated `docs/privacy.md`

CLI integration via `mnemosyne screen --watch` delegates to the package; clear install hint if missing.

### 8.4 Explicit non-goals for v1.0

- Cross-platform sources (Linux, Windows, browser, Slack) — protocol public so others can implement.
- Subprocess isolation between sources — current design is in-process; if a source crashes, daemon restarts whole.
- Plugin discovery via `entry_points` — explicit `daemon.register(...)` only.
- Vision pipeline for screenshots.

---

## 9. Cross-cutting

### 9.1 Testing

```
Unit (~80):       extractor, compact, judge, relations, hybrid, agentic, context, provenance, tiers, git, fsck
Integration (~15): markdown↔SQLite consistency, supersede chain → ProvenanceTree, fsck failure modes, write→index sync, source→sink→entry E2E
E2E (~5):         CLI full flow, MCP both transports, daemon with real mac source (CI-skipped)
Eval harness (1): tests/retrieval_eval/, gates each milestone
```

Test isolation: per-test `MNEMOSYNE_ROOT=$(mktemp -d)`. LLM tests mock litellm by default; `pytest -m live` runs against real API in dedicated CI job. Mac source tests `pytest -m mac`, macOS runner only.

### 9.2 Error semantics

All exceptions inherit from `MnemosyneError`. Three behavioral subclasses:
- `RecoverableError` — operation failed, state intact (e.g., file lock contention)
- `DegradedError` — operation completed with reduced functionality (e.g., LLM unavailable, deterministic fallback used)
- `FatalError` — data integrity suspect, halt (e.g., SQLite corruption)

CLI exit codes: 0 / 1 / 2 respectively.

Failure-mode handling:

| Failure | Behavior |
|---|---|
| LLM unreachable | extractor returns []+warn; compact deterministic merge; agentic skips judge |
| API key missing | startup hint via `mnemosyne status`; no stack trace |
| SQLite corrupt | detect on connect → `MnemosyneCorruption` + suggest `mnemosyne reindex` |
| git missing | `m.git.*` raises `GitNotAvailable`; auto-commit silent disable + log warn |
| `.index.md` over cap | auto LRU prune + `needs_compact=True` |
| Source crash | daemon exponential backoff restart (1s/4s/16s/up to 5min); 5 fails → disable + log |
| Disk full | atomic `os.replace` fails → original untouched; raise `OSError` |
| Markdown↔SQLite drift | `m.fsck()` reports + suggests `reindex --from-markdown` |

Logs: stderr human-readable by default; `MNEMOSYNE_LOG=json` switches to single-line JSON for agent frameworks.

### 9.3 Documentation

`docs/` site (mkdocs, deployed to GitHub Pages):

```
docs/
  architecture.md     Module map, six invariants, layer diagram
  retrieval.md        Auto-router decision tree, eval data, custom strategies
  storage.md          Markdown format, supersede semantics, fsck contract
  history.md          Provenance / why / as_of usage with debugging examples
  sources.md          Source protocol + tutorial: write your own source
  extractor.md        Extraction mechanism + derivability principle + tuning
  cli.md              Full CLI reference (auto-generated from typer)
  mcp.md              MCP tool reference + Claude Desktop / Cursor setup
  migration.md        From OpenChronicle and Hermes (v1.0 paths)
  eval.md             Running the harness, interpreting results, contributing queries
  privacy.md          Screen capture defaults, data locality commitments
  roadmap.md          Deferred backlog (7 primitives + 9 retrieval dimensions)
```

`examples/` (8-10 runnable):

```
quickstart.py
claude_desktop_setup.md
cursor_setup.md
continue_setup.md
chat_extraction.py
screen_capture_demo.py
custom_source_template.py     # the protocol-implementation cookbook
bootstrap_pattern.py           # bootstrap_prompt in your agent loop
forensics_demo.py              # why / as_of for hallucination archaeology
```

README structure (v1.0): hero paragraph + 60-second quickstart + architecture diagram + comparison matrix (vs Claude Code / OpenChronicle / Mem0 / Letta) + integration recipes + eval data table + troubleshooting + contributing.

### 9.4 Release engineering

GitHub Actions:
- `lint`: ruff
- `type`: pyright
- `test`: pytest (3.11, 3.12 matrix)
- `eval`: pytest tests/retrieval_eval/, post comparison table to PR
- `docs`: mkdocs build
- `mac-test`: macOS runner — Swift compile + mac source tests

PyPI: trusted publishing on GitHub Release tag. Core and `mnemosyne-source-mac` versioned independently (core upgrades don't force source upgrades).

CHANGELOG: keep-a-changelog format. Updated continuously during internal milestones for the team's own reference; aggregated and polished as the v1.0 release notes.

### 9.5 Migration

```
mnemosyne migrate from-openchronicle PATH
  Parses OC's compressed-memory markdown + chronicle JSON;
  remaps to 7-prefix Mnemosyne layout; ports relations.

mnemosyne migrate from-hermes PATH
  Parses Hermes's key-value memory.json;
  flat keys → user-* / project-* via heuristic.
```

Mem0 / Letta / MemGPT migrations: deferred backlog (`docs/migration.md` "TODO, contributions welcome").

---

## 10. Milestones (internal, single public v1.0)

```
v0.2 (internal tag)  →  v0.3 (internal tag)  →  v0.4 (internal tag)  →  v1.0 (PUBLIC)
```

No PyPI releases until v1.0. Internal milestones are git tags; dogfooding via `pip install -e .` from source. Aggressive refactoring permitted between internal milestones.

### v0.2 — Surface foundation

Deliverables: `store/git.py`, `index.py` refactor (auto-sync), `tiers.py` rewrite (persistent per-entry), `context.py`, `provenance.py`, facade namespacing, all new CLI commands except sources, vector backend pluggable, eval harness scaffolded with seed data, baseline numbers, LICENSE/CHANGELOG/CONTRIBUTING/mkdocs skeleton, GitHub Actions (lint+type+test), **`MnemosyneError` exception hierarchy** (`MnemosyneError` base + `RecoverableError` / `DegradedError` / `FatalError`) wired through CLI exit codes — foundational, other modules depend on it.

**Internal gate**: zero-config quickstart works; `fsck` green on a 100-entry sample; README architecture matches reality; eval baseline numbers exist.

### v0.3 — Agentic primitives

Deliverables: `retrieval/agentic.py` 4-tier router, `hybrid.py` extension (max_tokens, expand_relations, source_filter), 4 cheap extension points in models, `models.py` SearchContext / Predicate / StructuredQuery / metadata, MCP `why` tool + extended parameters, LLM-driven L0/L1 generation, `docs/retrieval.md` + `docs/history.md` + 2 examples (forensics_demo, bootstrap_pattern).

**Internal gate**: eval shows `auto` ≥ best fixed strategy on recall@5; `bootstrap_prompt(budget=2000)` strict-respects budget; `m.history.why()` works on dogfood store.

### v0.4 — Source ecosystem

Deliverables: `sources/protocol.py` + `daemon.py` + `MnemosyneSink`; `mnemosyne sources` / `mnemosyne screen` CLI; `mnemosyne-source-mac` package complete (vendored OC, Swift build, raw_archive, screenshot-default-off four-touchpoint signaling); `migrate from-openchronicle`; macOS CI job; `docs/sources.md` + `examples/custom_source_template.py`.

**Internal gate**: `mnemosyne screen --watch` on real Mac produces entries searchable by `m.search`, traceable by `m.history.why`; OC migration works end-to-end on author's own OC store.

### v1.0 — Public release

Deliverables: full `docs/` (10 pages); `examples/` complete (8-10); README hero rewrite (architecture diagram + comparison matrix + eval table + GIF demo); `migrate from-hermes` + `docs/migration.md`; `pyproject.toml` polish; PyPI trusted publishing; 1-2 launch blog posts; deferred backlog formalized in `docs/roadmap.md`.

**Public v1.0 gate**: a stranger goes from `pip install` to a working `mnemosyne search` result in 30 minutes; MCP works in Claude Desktop; eval data published; CHANGELOG complete; ≥3 external feedback signals (issues, stars, mentions).

### Continuous concerns

- CHANGELOG.md updated every PR (own use; polished at v1.0)
- Eval data refreshed every milestone
- Author dogfoods by replacing Hermes memory with Mnemosyne after each milestone
- Screenshot-off default re-stated in every release note (drift prevention)

---

## 11. Deferred backlog (formalized post-v1.0)

Captured here so they're not lost; revisit after v1.0 launch with real-user feedback as input.

**Agent-native primitives (7 deferred from this design's brainstorming)**:
1. Reflection loop — LLM self-audit of index for stale/conflicting entries
2. Memory contract testing — `.test.md` files; `mnemosyne test` asserts retrieval expectations
3. Hooks system — `pre_write` / `post_search` / `on_supersede`
4. Pre-warm / working set — task-aware memory preloading
5. Multi-agent provenance — `agent_id` field + per-agent retrieval weighting
6. Adaptive memory organization (A-Mem style) — extractor's 7-prefix taxonomy evolves with usage
7. Reflection trees + importance scoring (Stanford Generative Agents) — used by compact's intelligent merging

**Future complex retrieval dimensions (9 not covered in v1.0)**:
1. Multi-modal queries (image / audio / structured)
2. Conversational context awareness (deep)
3. Compositional / multi-hop joins
4. Cross-source verification
5. Hypothetical / counterfactual
6. Comparative ("find conflicts")
7. Stream / subscription queries
8. Negation / exclusion
9. Privacy-aware filtering

Each gets a "when to revisit" trigger condition in `docs/roadmap.md` so the backlog isn't a black hole.

**Newly identified borrowable sources (not in original SPEC §2)**:
- MemGPT / Letta — working memory vs archival tiering
- Stanford Generative Agents — reflection tree, importance scoring
- Cognee / GraphRAG — knowledge-graph + memory hybrid retrieval
- A-Mem (2024) — adaptive memory organization
- Claude Code Skills / Hooks protocol — hook timing, skill metadata

---

## 12. Open questions / future revisits

- **PyPI name availability**: the name `mnemosyne` is likely taken on PyPI. Check before v1.0 commits to it; fallback candidates: `mnemosyne-memory`, `mnemosyne-ai`, `mnemo`. README and CLI entry point may need to adjust accordingly. **This is a release blocker if not resolved before v1.0**.
- **Cross-process concurrency**: existing `threading.Lock` (`store/files.py:70-82`) protects single-process multi-thread access. **Multi-process** access (multiple agents writing to the same store from separate processes) is **not protected** — atomic `os.replace` prevents corruption but allows last-write-wins data loss. For v1.0, this is documented as a known limitation in `docs/privacy.md` (single-user assumption); v1.x can add `fcntl.flock` if multi-agent shared store becomes a real use case.
- **Config schema versioning between internal milestones**: as v0.2 → v0.3 → v0.4 add `[sources]`, `[git]`, `[retrieval.auto]` sections, the author's dogfooded config could silently break. Add a `config_version` field at v0.2; startup warning on mismatch + simple migration logic between known versions.
- **Subprocess isolation between sources**: currently in-process; revisit if dogfooding reveals stability issues from a single source crashing the daemon.
- **Strategy registry vs hardcoded enum**: locked as registry for forward compat; document the contract for community-contributed strategies in `docs/retrieval.md` once `mnemosyne-source-mac` is the proof point.
- **Cross-source dedup window**: 1 hour default (configurable). May be too aggressive once multiple sources active — revisit with eval data.
- **Token cache invalidation policy on supersede**: lazy regeneration assumed; if compact frequency increases, may need explicit pre-invalidation pass.
- **`as_of` performance with deep git history**: `git rev-list --until` is fast, but reading every blob may be slow for large stores. Acceptable for v1.0 (forensics is rare); optimize if it becomes a hot path.

---

## Appendix A — narrative anchors

How each architectural choice grounds an agent-native infrastructure claim:

| Claim | Architectural choice |
|---|---|
| "Memory is source code, agent and human share artifacts" | git default + structured commits + `m.git.*` SDK |
| "History is preserved, hallucinations are debuggable" | supersede semantics + `provenance.py` + git-based `as_of` |
| "Markdown is canonical, no platform lock-in" | invariant #1 + `fsck` + `export` excludes derived files |
| "Index is the agent's bootstrap contract" | auto-sync + 200-line cap + `bootstrap_prompt(budget)` |
| "Token cost is a first-class API parameter" | persistent L0/L1 + `max_tokens` parameter + `tier_used` field |
| "Any signal source can become memory" | Source protocol + `MnemosyneSink` unified pipeline |
| "Retrieval thinks twice when needed" | agentic 4-tier router + transparent `metadata` |

These anchors map 1:1 to the README's positioning section and the launch blog posts.
