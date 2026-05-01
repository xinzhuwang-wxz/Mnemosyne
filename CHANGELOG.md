# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0rc2] — 2026-05-01 (v2.0 release candidate — Claude Code protocol fix)

Fixes 4 protocol-layer bugs that prevented v2.0.0rc1's "install-and-forget"
promise from working under real Claude Code. Surfaced via in-conversation
dogfood test against `claude-code-main/src/utils/hooks.ts`. v2.0.0rc1's
mocked-CliRunner E2E test (`test_v2_full_round_trip`) couldn't see them
because it bypassed the subprocess + JSON-stdin/stdout boundary entirely.

### Fixed
- `mnemosyne setup-claude-code` now writes `~/.claude/settings.json` in the
  `[{matcher: "", hooks: [{type, command, timeout}]}]` shape Claude Code's
  zod schema requires. The previous flat `{type, command, timeout}` shape
  failed validation and Claude Code silently dropped all 3 hooks.
- `setup-claude-code` now writes the **absolute path** to the `mnemosyne`
  binary (`shutil.which` → `<sys.prefix>/bin/mnemosyne` fallback). Resolves
  the conda/uv install case where Claude Code's startup-shell PATH didn't
  include the env's `bin/`.
- `mnemosyne hook turn-end` now reads stdin as JSON and uses
  `last_assistant_message` as the turn content. The previous raw-stdin
  read meant Claude Code's JSON envelope was being written verbatim into
  `notes.md`, polluting α distillation input.
- `mnemosyne hook session-start | turn-end | session-end` now read
  `session_id` from stdin JSON (per Claude Code's `createBaseHookInput`
  contract) instead of `$CLAUDE_SESSION_ID`. The env var is rarely set;
  every hook was synthesizing a fallback id, decoupling from the real
  session.
- `mnemosyne hook session-start` now emits stdout as
  `{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":<bootstrap>}}`
  instead of raw markdown. Without this, Claude Code's `parseHookOutput`
  fell into "plainText" mode which displays the text but does **not**
  inject it into the system prompt — so v2.0 bootstrap was effectively
  invisible to the agent.

### Added
- `src/mnemosyne/_hook_protocol.py` — dedicated adapter for Claude Code's
  JSON-in/JSON-out protocol with backward-compat fallback for non-JSON
  stdin (manual `echo ... | mnemosyne hook turn-end` still works).
- `tests/v2/test_real_process_hooks.py` — 4 real-subprocess tests that
  spawn the actual `mnemosyne` binary with JSON stdin matching what
  Claude Code writes. These would have caught all 4 bugs above; we
  missed them in v2.0.0rc1 because every existing E2E test went through
  Typer's CliRunner, which bypasses the wire-level protocol.

### Test count
- v1: 164
- v2: 275 (γ baseline) + 4 (real-subprocess) = 279
- Total: 443 — up from 439

### Compatibility
- v2.0.0rc1 users who ran `mnemosyne setup-claude-code` should re-run it.
  `setup-claude-code` is idempotent and refreshes existing managed entries
  — running again converts the old flat schema in-place to the correct
  `[{matcher, hooks: [...]}]` form.
- The `$CLAUDE_SESSION_ID` env-var path is removed. If you wired any
  external scripts to set it before invoking `mnemosyne hook ...`, switch
  to piping JSON `{"session_id": "..."}` to stdin.

## [2.0.0rc1] — 2026-05-01 (v2.0 release candidate)

Final v2.0 milestone — closes the agent-native automatic memory story
introduced in 2.0.0a1/a2/a3. This release wires β to real litellm,
adds the 5 host-integration MCP tools, the Claude Code `setup-claude-code`
+ `hook` CLI subcommand, and a `doctor` diagnostic command.

### Added
- Real β LLM wiring via litellm tool-use (`_invoke_beta_llm` no longer a
  stub). Resolves model + API key from `[beta].model` config; translates
  internal message shape to OpenAI Chat format; parses `tool_calls`,
  token usage, and `finish_reason` back into our internal dict shape.
  Any litellm exception → safe halt (stop=True).
- `_beta_tool_schemas.py` — single source of truth for the 6 dream tools'
  OpenAI function-calling schemas, shared by `_invoke_beta_llm`.
- 5 new MCP tools (path B in spec §6.3):
  - `start_session(session_id, agent_id, host)` → bootstrap text
  - `append_session_note(session_id, content)` → manual transcript forwarding
  - `end_session(session_id)` → drains α + finalizes
  - `remember(content, layer, tags, confidence)` → fast-path write through gates
  - `consolidate_now(session_id?, project_slug?)` → manual α/β trigger
- 3 CLI hook subcommands (path A in spec §6.1):
  - `mnemosyne hook session-start` → prints bootstrap to stdout
  - `mnemosyne hook turn-end` → reads stdin → appends to session notes
  - `mnemosyne hook session-end` → drains α + ends session
- `mnemosyne setup-claude-code` (with `--dry-run` and `--uninstall`):
  idempotent install/uninstall of 3 hook entries in `~/.claude/settings.json`,
  using `_managed_by: "mnemosyne"` field markers so user-authored hooks
  coexist safely.
- `mnemosyne doctor` (with `--json`) — diagnostic dump: version, migration
  marker, locks present, last 10 events, registered scheduled tasks, Claude
  Code hook status. Sets `MNEMOSYNE_SCHEDULER_INLINE=0` internally so doctor
  itself never triggers a real tick.

### Changed
- `_beta_agent._invoke_beta_llm` is now production-ready. The β-T6 stub
  fallback (returning `stop=True` on any failure) is preserved as the
  exception path so β tests written for v2.0-beta still pass unchanged.
- `mcp_server.create_server` now registers 5 additional tool builders
  alongside the existing 8 v1 tools.
- `mnemosyne compact` CLI no longer crashes — fixed shape mismatch where it
  treated `compact_all()`'s `list[CompactionStats]` return as a single stats
  object (`AttributeError`); now aggregates via sum across the list.

### Documentation
- README.md / README_zh.md / README_ko.md updated with v2.0 quick start
  (`pip install + setup-claude-code` workflow), 3-layer model, and the 3
  write gates.

### Test count growth
- Foundation: 136 v2 tests (baseline)
- α: +50 (186)
- β: +50 (236)
- integrations: ~+40 (~276)
- Plus all 164 v1 tests still pass — full suite at 439/439.
- Zero flakiness across two consecutive full-suite runs.

### Closing v2.0
- v2.0.0a1 / a2 / a3 are intermediate alphas; 2.0.0rc1 is the first
  candidate for the public 2.0.0 release. Remaining open items for 2.0.0:
  - Multi-platform CI (currently dev-tested on macOS Darwin 25.3.0 + Linux)
  - Comprehensive API docs (mkdocs site)
  - User-layer FTS indexing (still deferred to 2.1)
  - User-layer auto promotion in dream (still deferred to 2.1)
  - Cross-process daemon (still deferred to 2.1; current
    `MNEMOSYNE_SCHEDULER_INLINE=0` env var is the production knob)

## [2.0.0a3] — 2026-04-30 (v2.0-beta)

β cold path lands. Embedded scheduler runs maintenance tasks between agent
turns; dream consolidation reviews recent sessions and updates project
memories via a multi-turn agent loop with a 6-tool surface.

### Added
- `scheduler.py` — task registry + `tick()` (lock-file-as-mtime pattern,
  port of claude-code's autoDream gate model). Tasks fire when min_interval
  has elapsed AND all gate_fns pass; cross-process mutex via FileLock; fail-
  safe rollback on runner exception.
- 4 built-in scheduled tasks:
  - `freshness` (every 6h) — scan access_log activity. No LLM. v1's
    hotness.compute_hotness is a pure function (no DB column to update);
    v2.1 may add a hotness_cache table.
  - `prune_session` (every 24h) — delete `sessions/<sid>/` with `ended_at`
    older than `[scheduler].session_retention_days` (default 7) plus orphan
    sessions (no `ended_at` but mtime > `orphan_session_days`, default 30).
  - `compact` (every 24h) — wraps v1 `compact.compact_all()`; emits
    `files_compacted` count from `len(list[CompactionStats])`.
  - `dream` (every 24h) — β consolidation; gated on ≥5 recent sessions
    via `_has_ready_slug` gate fn (prevents dream lock from advancing
    when no slug is actually ready).
- `_beta_agent.py` — multi-turn mini agent loop with tool dispatch.
  maxTurns=5, cost cap (default $0.50/project), `_invoke_beta_llm`
  monkeypatchable indirection for tests. Real litellm wiring is a v2.0-
  integrations TODO; current production behavior is `stop=True` no-op.
- 6 dream tools: `list_memories`, `read_memory`, `search_memory` (read-only;
  delegate to v1 retrieval), `write_memory`, `supersede`, `prune_index`
  (project-layer writes, all through 3 gates: permissions/secrets/confidence).
- `_beta_prompt.py` — fixed 4-phase consolidation template (Orient → Gather
  → Consolidate → Prune).
- `_tasks/dream.py` — orchestrator: gathers session IDs touched since last
  `dream.lock` mtime, builds prompt, acquires `project_<slug>.lock` (mutex
  with α writes), runs β agent with bound tools, emits events
  (`dream_started`/`completed`/`failed`/`skipped_insufficient_sessions`/
  `lock_timeout`).
- New events: `scheduler_task_fired` / `_failed`, `freshness_recomputed`,
  `prune_session_completed`, `compact_completed` / `_failed`, `dream_*`,
  `beta_committed` / `_secret_blocked` / `_permission_blocked` /
  `_low_confidence` / `_apply_failed` / `_superseded` / `_supersede_failed` /
  `_index_pruned` / `_index_prune_failed`.
- `Mnemosyne.__init__` now calls `scheduler.register_defaults() +
  scheduler.tick()` after migration. Set `MNEMOSYNE_SCHEDULER_INLINE=0`
  env var to disable inline tick (escape hatch for downstream consumers
  who wire real LLM before daemonizing).

### Changed
- α/β lock interaction: α's `_AlphaState.lock` is an in-process
  `threading.Lock` for the trailing-run state machine. β's
  `project_<slug>.lock` is a cross-process FileLock. They are
  independent; same-project α + β writes serialize via v1's
  per-path threading.Lock inside `_files.atomic_write_text`.
- `scheduler.tick()` clears the lock PID body after a successful runner so
  same-process re-entry within the holder-stale window is not blocked
  (mirrors the FileLock fix from v2.0-foundation T3).

### Not in this release (deferred)
- Cross-process daemon for non-agent-driven scheduler ticks → v2.0-integrations
- `setup-claude-code` / hook CLI / new MCP tools → v2.0-integrations
- `consolidate_now` MCP tool / manual β trigger CLI → v2.0-integrations
- User-layer FTS indexing / user-layer auto promotion → still deferred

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

## [2.0.0a1] — 2026-04-30 (v2.0-foundation alpha)

First v2.0 milestone — the no-LLM data foundation for "agent-native automatic
memory". 22 tasks executed via subagent-driven TDD; 136 v2 tests + 164 v1 tests
all green; zero LLM dependency in this release. α (single-shot distillation),
β (mini agent dream), Claude Code hooks, and new MCP tools land in subsequent
v2.0-alpha / v2.0-beta / v2.0-integrations plans.

### Added
- Three-layer storage: `~/.mnemosyne/{user/, projects/<slug>/, sessions/<sid>/}`
  with `cwd-hash` slug strategy (port of claude-code's project keying). Override
  via `MNEMOSYNE_PROJECT_SLUG` env or explicit argument.
- `Mnemosyne.session(...)` context manager — start_session / bootstrap /
  observe_turn / scoped remember / end_session with `.meta.json`, `notes.md`,
  `.cursor.json`, `.explicit_writes.jsonl` per-session contract.
- `Mnemosyne.remember(content, layer="auto"|"user"|"project")` — fast-path
  write with three gates: permissions whitelist (caller × layer matrix),
  gitleaks secret scanner (12 high-confidence rule classes, runtime-assembled
  Anthropic prefix), confidence threshold. `auto` heuristic detects first-person
  preference markers (`我习惯/我喜欢/...`, `I prefer/like/...`) → user layer;
  default project. Project-layer writes route through `entries.append_entry`
  for free FTS indexing.
- `Mnemosyne.search_since(timestamp, *, top_k, layers)` — mtime-filtered
  layered walk over user + project (post-migration redirect-aware).
- Three-layer bootstrap renderer with token budget split (user 30% /
  project_index 25% / project_recent 25% / project_hot 20%) and freshness
  injection (`<system-reminder>` for entries older than 1 day).
- `.index.md` 200-line / 25KB double cap (port of `truncateEntrypointContent`)
  with WARNING suffix naming which cap fired.
- Auto v1→v2 migration on first `Mnemosyne()` init: copies legacy
  `~/.mnemosyne/memory/` (including `.tiers/`, `.relations.json`, all sidecars)
  into `~/.mnemosyne/projects/<auto-slug>/memory/`, preserves backup at
  `.v1_backup_<ts>/`, idempotent via `.migrated_v1` marker. Failure-safe
  (copy-not-move; failure leaves v1 data in place to retry).
- `events.jsonl` append-only event log at `~/.mnemosyne/.events.jsonl` with
  microsecond-precision rotation (rename to `.events.<ts>.jsonl`, max 5
  rotations). Captures session_started/ended, remember_committed/blocked,
  migration_completed, alpha_secret_blocked (forward-compat).
- Lock primitive (`locks.try_acquire` / `locks.rollback` / `locks.FileLock`) —
  lock-file-as-mtime pattern (port of claude-code autoDream consolidationLock):
  mtime is `lastTaskRunAt`, body is holder PID, stale (mtime + dead PID) is
  reclaimable. `FileLock` is a spin-wait cross-process context manager that
  clears its PID body on exit so same-process re-entry is not self-blocked.
- Permissions whitelist (`permissions.allow_write`) — caller × layer matrix:
  alpha→project, beta→project, remember→any, sources→user/project,
  mcp_write→any (v1 compat). Includes path-traversal defense via
  `Path.resolve()` + `relative_to()`.
- Config schema additions: `[layers]` `[bootstrap]` `[hooks]` `[scheduler]`
  `[alpha]` `[beta]` `[secrets]`. α/β/scheduler are stub configs that ship
  early so hosts can write them before later plans wire the consumers.
- `tests/v2/` regression set — 136 tests covering all of the above, including
  sentinel tests that fail if any code path reaches `litellm` (Plan A
  guarantees zero LLM dependency).

### Changed
- `paths.memory_dir()` redirects to `projects/<auto-slug>/memory/` once the
  v1→v2 migration marker records `status: "migrated"` (transparent to all v1
  callers; pre-migration users keep the legacy `~/.mnemosyne/memory/` path).
- `context.bootstrap(...)` delegates to the new three-layer renderer
  post-migration (signature unchanged; v1 path preserved as fallback).
- `Mnemosyne.__init__` now auto-runs the v2 migration + `ensure_layer_dirs`
  on every instantiation. Both wrapped in silent-except guards so any failure
  degrades to a `logging.warning`, never to an exception in user code.

### Not in this release (deferred)
- α single-shot LLM distillation → v2.0-alpha plan
- β mini agent loop / `dream` consolidation → v2.0-beta plan
- `scheduler.tick()` (lock-file-as-mtime task scheduler) → v2.0-beta plan
- Claude Code `setup-claude-code` / `mnemosyne hook` CLI / new MCP tools
  → v2.0-integrations plan
- User-layer FTS indexing for `remember(layer="user")` writes → v2.0-alpha
- Per-project `.fts.db` split (currently still using single root `index.db`)
  → v2.0-alpha or v2.0-beta

## [1.0.0rc1] — 2026-04-30 (release candidate)

First public release candidate. The internal milestones below are
preserved verbatim for traceability; the v1.0 release notes summarize
the user-facing surface that ships.

### Highlights

- **Agent-native memory primitives** — `m.context.bootstrap(budget_tokens=N)`, `m.history.why(query)`, `m.history.as_of(date)`, `m.history.provenance(id)`, `m.relations.expand(id, depth=N)` — all on top of a markdown-canonical storage layer with auto-init git.
- **Agentic auto retrieval** — `m.search(query)` defaults to a 3-signal escalating router (zero/few/flat) with transparent decision metadata; pluggable strategies via `@register_strategy`; predicates, token budgets, and N-hop relation walks as first-class parameters.
- **Source ecosystem** — one `Source` / `Sink` / `Daemon` protocol; `LogTailSource` reference implementation in core; `mnemosyne-source-mac` sibling package for Swift-backed screen capture (screenshot bytes off by default, four-touchpoint visibility).
- **MCP-native** — 8 tools cover the read/write/context/provenance surface; tested with Claude Desktop, Cursor, Continue.
- **Migration** — first-class porters from OpenChronicle (`migrate from-openchronicle`, file-level + reindex) and Hermes Agent (`migrate from-hermes`, USER.md + MEMORY.md `§`-split with heuristic remap).
- **Eval harness** — 30 hand-curated queries against 127 seed entries; `mnemosyne eval` reproduces the published baseline.
- **Documentation site** — 12 doc pages covering architecture, storage, retrieval, history, sources, extractor, eval, migration, privacy, CLI, MCP, roadmap.
- **Privacy-first defaults** — local-only data, no telemetry, screenshot bytes opt-in. Full contract in `docs/privacy.md`.

### Internal milestone trail

- v0.2-internal (2026-04-29) — foundation: tiers, context, provenance, fsck, namespacing.
- v0.3-internal (2026-04-30) — agentic auto router, relation expansion, token budgets, extension points.
- v0.4-internal (2026-04-30) — Source protocol, daemon, OC migration, mac CI lane, sources/privacy docs.

The detailed Added/Changed/Fixed sections per internal milestone are
preserved below.

---

## [Unreleased] — v0.4 internal

### Added
- `sources/protocol.py` — `Observation` dataclass + `Sink` and `Source` `runtime_checkable` Protocols. Forward-compat contract: implementations tolerate unknown Observation fields.
- `sources/sink.py` — `MnemosyneSink`: cross-source dedup (`FingerprintWindow`) → render-with-template → 7-prefix path resolution → `m.write(...)`. Per-source content templates via `templates={"name": fn}`. Transient SQLite-lock retries with exponential backoff.
- `sources/dedup.py` — `FingerprintWindow`: in-memory rolling fingerprint dedup, daemon-lifetime, thread-safe.
- `sources/daemon.py` — `Daemon` with one supervisor thread per source, exponential backoff (`initial * 2**failures` capped at `backoff_max`), max-failure disable, `health()` snapshot, `wait_until_healthy(name)` for tests.
- `sources/demo_log.py` — `LogTailSource`: pure-Python reference Source that tails a text file and emits one Observation per line. Supports `seek_to_end=True` (default) or replay.
- `m.sources` namespace (`SourcesNS`): `register` / `start` / `stop` / `health` / `list`.
- `[sources]` config section: `dedup_window_seconds`, `raw_archive_days`, `enabled`.
- `migrate/openchronicle.py` — `run(oc_root)` ports an OpenChronicle store: copy `memory/*.md` (skip existing, validate prefix, ignore `index.md`), copy `.relations.json` if absent, then `m.reindex(from_markdown=True)`. Idempotent on re-runs. Returns structured `MigrationReport`.
- CLI: `mnemosyne sources list / health [--json] / start / stop`; `mnemosyne screen [--watch]` (delegates to `mnemosyne-source-mac`); `mnemosyne migrate from-openchronicle PATH [--dry-run]`.
- `.github/workflows/mac-test.yml` — placeholder macOS lane for the v0.4 source ecosystem.
- Docs: `docs/sources.md` (~360 lines) — Source protocol, MnemosyneSink behavior, daemon supervision, `LogTailSource` reference, custom-source tutorial, Mac source overview, sources reference table, configuration, operational notes.
- Docs: `docs/privacy.md` (~215 lines) — data locality, network egress, screen-capture defaults (screenshot off + four-touchpoint visibility policy), macOS permissions, `m.export()` exclusions, FAQ.
- Examples: `examples/log_tail_source_demo.py`, `examples/custom_source_template.py`.
- Test coverage: `test_source_protocol.py`, `test_dedup_window.py`, `test_sink.py`, `test_daemon.py`, `test_demo_source.py`, `test_cli_sources.py`, `test_oc_migration.py` + small OC fixture under `tests/fixtures/oc_store_small/`.

### Changed
- `store/fts.py` `connect()` — schema setup runs only when tables are absent. Concurrent connects to the same db are serialized by a per-path Python lock so `PRAGMA journal_mode=WAL` + `executescript(SCHEMA)` no longer race under multi-source contention. SQLite WAL mode handles concurrent *usage* fine; the race was specific to setup.

### Deferred (sibling repo + v1.0)
- `mnemosyne-source-mac` (sibling PyPI package) — Swift-backed macOS screen capture, vendored from OpenChronicle's `capture/` Swift component, four-touchpoint screenshot-off policy, `raw_archive` ring buffer. Independent versioning; `pip install mnemosyne-source-mac` opt-in. **Not in this branch.**
- `migrate from-hermes` — deferred to v1.0.
- MCP source tools — deferred to v1.0.
- Subprocess isolation between sources — deferred to v1.x.

### Internal milestones
- v0.4 internal tag — source ecosystem + OC migration + reference Source + mac CI lane.
- v1.0 next: public PyPI release.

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

[Unreleased]: https://github.com/xinzhuwang-wxz/Mnemosyne/compare/v0.2-internal...HEAD
[v0.2-internal]: https://github.com/xinzhuwang-wxz/Mnemosyne/compare/v0.1.0...v0.2-internal
