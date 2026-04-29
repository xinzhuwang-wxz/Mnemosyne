# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased] — v0.3 internal

### Added
- Agentic `auto` retrieval router (`retrieval/agentic.py`) — picks initial strategy from query shape, evaluates structural signals (zero / few / flat), escalates per signal, records the decision path in `RetrievalResult.metadata`
- `[retrieval] strategy` default flipped to `"auto"`; `auto_ratio_threshold`/`auto_max_escalations`/`auto_budget_ms` config knobs
- `SearchContext` dataclass + plumb-through on `Mnemosyne.search` (forward-compat scaffolding for time-anchor / agent-id / visibility)
- `StructuredQuery` dataclass — accepts `text`/`must_have`/`must_not`/`after`/`min_confidence`; v0.3 implements only `text`, others ignored without error (forward-compat contract)
- `Predicate` protocol + 4 built-ins (`SourceIs`, `PathContains`, `After`, `MinConfidence`) — runtime-checkable, lambdas welcome; passed to `Mnemosyne.search(predicates=[...])`
- Strategy registry with `@register_strategy(name)` decorator + `get_strategy` / `list_strategies` (`retrieval/registry.py`)
- `RetrievalResult.metadata` open dict — extension point for custom strategies to record decision metadata
- `expand_relations` parameter on `Mnemosyne.search` and `HybridRetriever.search` — N-hop walk on the relation graph; configurable per-hop decay (`relation_decay`)
- `max_tokens` parameter — greedy tier-fill (top hits L1, descend to L0) within a token budget; per-entry token cache
- `tier_used` field on `ScoredEntry` and result dicts — exposes which tier was served
- `source` and `confidence` carried through retrieval all the way to the result dict
- MCP `search` tool gains `source_filter` / `max_tokens` / `expand_relations`; default strategy now `"auto"`
- MCP `read_memory` tool gains `tier` parameter (L2 default; L1 ~200 tok overview; L0 ~20 tok abstract)
- CLI `search` flags: `--source-filter`, `--max-tokens`, `--expand-relations`; renders extra `Tier` column when `--max-tokens > 0`
- Eval harness: `auto` strategy added to bench output; A/B ratio sweep across `auto_ratio_threshold ∈ {0.75, 0.83, 0.90}`
- Docs: `docs/retrieval.md` (~440 lines) — strategy menu, auto router decision tree, predicates, token budgets, relation expansion, custom strategies, config knobs, troubleshooting
- Docs: `docs/history.md` (~250 lines) — `m.history.why` / `as_of` / `provenance` with example transcripts
- Examples: `examples/forensics_demo.py` — runnable supersede chain demo for `why` and `as_of`
- Examples: `examples/bootstrap_pattern.py` — agent-loop integration for `m.context.bootstrap()`

### Changed
- `Mnemosyne.search` signature: now accepts `context`, `predicates`, `expand_relations`, `max_tokens` (all optional, backwards-compatible)
- CLI `search` rank display normalized to 0–1 (FTS5 BM25 raw scores were unreadable for humans)
- `ScoredEntry` gains `source`, `confidence`, `tier_used` fields (all defaulted)

### Fixed
- Litellm noise suppressed when no API key is configured — module-level imports in `tiers.py` (and friends) no longer print provider warnings during zero-config use

### Internal milestones
- v0.3 internal tag — agentic surface + extension framework + relation/token-budget retrieval shipped
- v0.4 next: judge as registered strategy, MCP `as_of` / `provenance` tools, batched git auto-commit, vector-strategy facade routing

## [v0.2-internal] — 2026-04-29

### Added
- Exception hierarchy: `MnemosyneError`, `RecoverableError`, `DegradedError`, `FatalError` with CLI exit-code mapping (1/1/2)
- `store/git.py`: thin git wrapper (init / commit / diff / log / show_blob / rev_at) with `memory:` prefix enforcement
- Auto-init git repo on `Mnemosyne()` instantiation (configurable via `[git]` section)
- `m.fsck()`: 5-check storage invariant validator (markdown ↔ FTS5, `.index.md` ↔ files, `.relations.json` sync, `.tiers/` orphans, git cleanliness)
- `m.export(target_dir)`: markdown-only canonical-files export (excludes SQLite, `.tiers/`, source raw archives)
- `m.reindex(from_markdown=True)`: drop SQLite + tier cache, rebuild from markdown
- Auto-syncing `.index.md` (hooks into `entries.create_file` / `append_entry`) with LRU cap enforcement
- `tiers.py` rewritten as per-entry persistent cache: `.tiers/{entry_id}.l0.md` and `.l1.md` with lazy LLM-or-deterministic generation; `invalidate(entry_id)` and `warm_all()`
- `context.py`: `bootstrap(budget_tokens)` token-budgeted agent prompt + `expand(entry_id, tier)` tier drilldown
- `provenance.py`: `provenance(entry_id)`, `why(query)`, `as_of(date)` (git-based with `--allow-degraded` fallback)
- `relations.expand(memory_id, depth=N)`: BFS recursive walker with cycle detection
- `Mnemosyne` facade namespaces: `m.context.*`, `m.history.*`, `m.relations.*`, `m.git.*` (flat methods preserved)
- `retrieval/embeddings.py`: pluggable backends (TF-IDF default, sentence-transformers via `[vector-st]`, OpenAI via `[vector-openai]`)
- `retrieval/vector.py`: accepts a `backend` parameter for pluggable embedding generation
- Eval harness at `tests/retrieval_eval/`: 127 seed entries across 7 prefixes + 30 ground-truth queries + `bench.py` (recall@K / MRR / latency)
- MCP tools: `why` (provenance-aware retrieval); `get_context` extended with `budget_tokens`
- New CLI commands: `diff`, `commit`, `log`, `fsck`, `export`, `reindex`, `bootstrap`, `expand`, `relate`, `why`, `as-of`, `warm-tiers`, `eval`
- `tiktoken` is now a hard dependency
- `tests/conftest.py`: shared session-scoped autouse fixture for isolated `MNEMOSYNE_ROOT`

### Changed
- `tiers.py` rewritten: directory-level → per-entry persistent cache; `generate_abstract`/`generate_overview` preserved as backward-compat shims
- `Mnemosyne.__init__()` extended with `context`/`history`/`relations`/`git` namespaces; auto git-init unless disabled
- `mcp_server.py` `_build_get_context` rewired to call `context.bootstrap()`; `get_context` MCP tool gains `budget_tokens` parameter
- `.gitignore` template installed by git auto-init excludes derived files (SQLite, `.tiers/`, source raw archives)
- `pyproject.toml`: added `tiktoken` core dep; new `vector-st` and `vector-openai` extras; legacy `vector` extra retained

### Fixed
- `test_core.py` module-level `os.environ` contamination → moved to a session autouse fixture
- `_handle_errors` in CLI now correctly re-raises `typer.Exit` / `typer.Abort` / `SystemExit` instead of remapping them to exit 2
- `store/git.py` `log()` no longer raises on empty repos (returns `[]`)
- Fresh-repo `git diff HEAD` is handled gracefully in fsck

### Internal milestones
- v0.2 internal tag — foundation surfaced + agent-native primitives ready
- v0.3 next: agentic auto router + 4 cheap extension points + relation-aware retrieval + token-budgeted search

[Unreleased]: https://github.com/USER/mnemosyne/compare/v0.2-internal...HEAD
[v0.2-internal]: https://github.com/USER/mnemosyne/compare/v0.1.0...v0.2-internal
