# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased] — v0.2 internal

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
- v0.2 internal tag — foundation surfaced + agent-native primitives ready (this entry)
- v0.3 next: agentic auto router + 4 cheap extension points + relation-aware retrieval + token-budgeted search

[Unreleased]: https://github.com/USER/mnemosyne/compare/v0.1.0...HEAD
