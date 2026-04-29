# Mnemosyne v1.0 — Public Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Take v0.4 (`source ecosystem internal`) and ship a public v1.0 release that a stranger can `pip install` and use in 30 minutes. The architecture work is done; v1.0 is **polish, narrative, and packaging** plus the user-required release operations (PyPI publishing, public GitHub release, blog posts).

**Architecture:** No new modules. v1.0 fills out documentation, examples, README, and release engineering on top of v0.4's foundation. The single substantive *code* change is `migrate from-hermes`; everything else is doc + config + meta.

**Tech Stack:** Python 3.11+, no new dependencies.

**Reference spec:** `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md` §9 (cross-cutting), §10 (milestones).
**Previous plan:** `docs/superpowers/plans/2026-04-30-mnemosyne-v0.4-sources.md`
**Sibling repo handoff:** `docs/superpowers/plans/v0.4-sibling-repo-handoff.md`

**Public v1.0 gate (from spec §10):** a stranger goes from `pip install` to a working `mnemosyne search` result in 30 minutes; MCP works in Claude Desktop; eval data published; CHANGELOG complete; ≥3 external feedback signals (issues/stars/mentions) — the last being post-launch.

---

## Boundary: autonomous vs. human-required

This plan splits into two parts:

**Autonomous (Phases 1-5):** all polish that an agent can verify in this repo — docs, examples, README rewrite, `pyproject.toml`, CHANGELOG aggregation, `migrate from-hermes` (if Hermes store available locally), `v1.0-rc1` local tag.

**Human-required (Phase 6):** PyPI trusted publishing, public GitHub release, blog post final voice, screenshot/GIF assets for README. Phase 6 is a punch list, not implementation steps.

The agent should execute Phases 1-5 to completion and produce a clear handoff for Phase 6. Don't bypass the boundary.

---

## File Structure

### New files (this branch)
```
docs/
  storage.md           # markdown format + supersede + fsck contract
  extractor.md         # extraction mechanism + derivability + tuning
  cli.md               # full CLI reference (auto-gen friendly)
  mcp.md               # MCP tool reference + Claude Desktop / Cursor / Continue
  eval.md              # running the harness, interpreting, contributing queries
  migration.md         # from-openchronicle + from-hermes paths
  roadmap.md           # deferred backlog (7 primitives + 9 retrieval dimensions)

examples/
  quickstart.py        # 60-second runnable demo
  chat_extraction.py   # extractor on a fake transcript
  claude_desktop_setup.md
  cursor_setup.md
  continue_setup.md

src/mnemosyne/
  migrate/
    hermes.py          # parse Hermes memory.json + heuristic 7-prefix remap

tests/
  test_hermes_migration.py
  fixtures/hermes_store_small/
```

### Modified files
```
README.md              # hero rewrite + comparison matrix + integration recipes
CHANGELOG.md           # aggregated v0.2 + v0.3 + v0.4 → v1.0 release notes
pyproject.toml         # version 1.0.0rc1, classifiers, project metadata polish
docs/index.md          # link to all the new docs pages
src/mnemosyne/cli.py   # +migrate from-hermes subcommand
```

---

## Pre-flight

- [ ] **P1: Confirm v0.4 baseline still green**

```bash
.venv/bin/python -m pytest tests/ -q
```

Expected: 150/150 pass.

- [ ] **P2: Confirm starting point is at or after v0.4-internal tag**

```bash
git tag --list | grep v0.4-internal
```

- [ ] **P3: Branch already created (v1.0-public).**

---

## Phase 1: Documentation site (Tasks 1-7)

### Task 1: `docs/storage.md`

**Coverage:** markdown format, frontmatter schema, entry shape (`## [ts]
{id} #tags`), supersede semantics, file naming (7 prefixes), `m.fsck()`
contract, `m.export()`/`m.reindex()` invariants, what's in git vs derived.

**Length target:** ~300 lines.

- [ ] Commit: `docs: add docs/storage.md — canonical markdown layer`

---

### Task 2: `docs/extractor.md`

**Coverage:** what extractor does (chat → entries), tool-loop mechanism,
prompt + model knobs (`[extraction]`), derivability principle (extracted
content always reconstructible from source archive), tuning recipes
(threshold, dedup window).

**Length target:** ~250 lines.

- [ ] Commit: `docs: add docs/extractor.md — extraction mechanism + tuning`

---

### Task 3: `docs/cli.md`

**Coverage:** every CLI command with synopsis, flags, exit codes, an
example. Auto-generation hint at the bottom (Typer's `--help`).

**Length target:** ~400 lines (one section per command).

- [ ] Commit: `docs: add docs/cli.md — full CLI reference`

---

### Task 4: `docs/mcp.md`

**Coverage:** every MCP tool with input/output JSON shape, Claude Desktop
setup snippet (`claude_desktop_config.json`), Cursor setup, Continue
setup, `streamable-http` vs stdio, troubleshooting.

**Length target:** ~350 lines.

- [ ] Commit: `docs: add docs/mcp.md — MCP tool reference + IDE setup`

---

### Task 5: `docs/eval.md`

**Coverage:** what the eval harness does, fixture corpus, query format,
running it (CLI + `--strategies`), interpreting recall@K / MRR /
mean_ms, contributing new queries, A/B-ing strategies.

**Length target:** ~200 lines.

- [ ] Commit: `docs: add docs/eval.md — eval harness usage`

---

### Task 6: `docs/migration.md`

**Coverage:** OC migration walkthrough (already implemented in v0.4),
Hermes migration (new in v1.0; depends on Task 9), Mem0/Letta/MemGPT as
"contributions welcome" with the data shapes documented.

**Length target:** ~250 lines.

- [ ] Commit: `docs: add docs/migration.md — from-openchronicle + from-hermes`

---

### Task 7: `docs/roadmap.md`

**Coverage:** the deferred backlog from v1.0 spec §11 — 7 deferred
primitives, 9 deferred retrieval dimensions, with "when to revisit"
trigger conditions for each.

**Length target:** ~200 lines.

- [ ] Commit: `docs: add docs/roadmap.md — deferred backlog with triggers`

---

## Phase 2: Examples (Tasks 8-12)

### Task 8: `examples/quickstart.py`

A single runnable file that takes a stranger from zero to a working
search result. Sets up an isolated tmp store, writes 3 entries,
demonstrates `m.search`, `m.context.bootstrap`, `m.history.why`. Prints
the temp dir at end.

**Length target:** ~80 lines.

- [ ] Commit: `examples: add quickstart — 60-second demo`

---

### Task 9: `examples/chat_extraction.py`

Demonstrates the extractor on a fake Anthropic-format chat transcript.
Falls back gracefully when no LLM is configured (just prints what
*would* happen).

**Length target:** ~100 lines.

- [ ] Commit: `examples: add chat_extraction — extractor walkthrough`

---

### Task 10: `examples/claude_desktop_setup.md`

Step-by-step for adding mnemosyne-mcp to `claude_desktop_config.json`,
verifying the connection, checking `recent_activity`. Screenshots are
human-required — note placeholders in the doc.

**Length target:** ~80 lines.

- [ ] Commit: `examples: add claude_desktop_setup`

---

### Task 11: `examples/cursor_setup.md`

Same shape as Task 10 but for Cursor. Cursor's MCP support uses
`.cursor/mcp.json` per project + `~/.cursor/mcp.json` for global.

- [ ] Commit: `examples: add cursor_setup`

---

### Task 12: `examples/continue_setup.md`

Same shape; Continue's `~/.continue/config.json`.

- [ ] Commit: `examples: add continue_setup`

---

## Phase 3: README rewrite (Task 13)

### Task 13: README hero + comparison matrix + integration recipes

**Sections:**
1. Hero paragraph (one strong sentence: what Mnemosyne is, what it isn't)
2. Architecture diagram (the existing one — refresh if needed)
3. 60-second quickstart (synced with `examples/quickstart.py`)
4. Comparison matrix vs Claude Code memory / OpenChronicle / Mem0 / Letta
5. Integration recipes — Claude Desktop / Cursor / Continue (link to
   `examples/*_setup.md`)
6. Eval data table (synced from `mnemosyne eval` output)
7. Roadmap (link to `docs/roadmap.md` for deferred items)
8. Troubleshooting (linked to `docs/*.md` per area)
9. Contributing (link to CONTRIBUTING.md)

**GIF / screenshot placeholders:** mark explicitly so the human-side
follow-up work is obvious. The README must NOT ship with a "screenshot
TBD" — either include the placeholder with a clear marker or omit.

**Length target:** ~250 lines.

- [ ] Commit: `docs(readme): v1.0 hero — comparison matrix + integration recipes`

---

## Phase 4: `migrate from-hermes` (Tasks 14-16)

### Task 14: Hermes parser

**Files:**
- Create: `src/mnemosyne/migrate/hermes.py`
- Create: `tests/fixtures/hermes_store_small/`

Hermes stores memories as a single `memory.json`:

```json
{
  "user.preferences": ["User prefers dark mode", "User uses tabs"],
  "project.alpha": ["Switching to Postgres"],
  ...
}
```

(Verify against the user's actual `~/.hermes/` layout before assuming
this format.)

The parser walks the dotted-key namespace, applies the same heuristic
7-prefix remap as the OC migrator (Task 10 of v0.4 plan), and produces
one entry per list item.

- [ ] **Step 1: Inspect** `~/.hermes/` to confirm the actual layout.
- [ ] **Step 2: Build the fixture.**
- [ ] **Step 3: Write the parser + heuristic remap.**
- [ ] **Step 4: Tests.**

---

### Task 15: CLI wiring

Add `mnemosyne migrate from-hermes PATH [--dry-run]` mirroring the OC
sibling command.

- [ ] Commit: `feat(migrate): from-hermes — parser + heuristic + CLI`

---

### Task 16: Manual dogfood (skip in autonomous run)

This step requires running the migration against the user's real
`~/.hermes/` store, which is private data. Document the command in
`docs/migration.md` with a clear "run yourself" hint.

---

## Phase 5: Release engineering (Tasks 17-21)

### Task 17: `pyproject.toml` polish

- Bump `version = "1.0.0rc1"`.
- Add full set of `classifiers` (Python versions, OS, license, status).
- Add `[project.urls]` (Homepage, Documentation, Issues, Changelog).
- Tighten optional-dependency groups.

- [ ] Commit: `chore: pyproject.toml — v1.0.0rc1 metadata polish`

---

### Task 18: Aggregated CHANGELOG

Roll v0.2 + v0.3 + v0.4 sections into a single `## [1.0.0]` heading
with grouped Added / Changed / Fixed (preserve attribution to internal
milestones in a comment block).

- [ ] Commit: `docs(changelog): aggregate v0.2-0.4 into v1.0 release notes`

---

### Task 19: Full verification battery

```bash
.venv/bin/python -m pytest tests/ -v          # all tests
.venv/bin/ruff check src/ tests/              # lint clean
.venv/bin/ruff format --check src/ tests/     # format clean
.venv/bin/pyright src/                        # types clean
.venv/bin/python examples/quickstart.py       # quickstart works
.venv/bin/python examples/log_tail_source_demo.py
.venv/bin/python examples/forensics_demo.py
.venv/bin/python examples/bootstrap_pattern.py
.venv/bin/python examples/custom_source_template.py
.venv/bin/python examples/chat_extraction.py
.venv/bin/mnemosyne eval                      # eval baseline reproduces
```

Each green = check off. Pyright failures are acceptable if pre-existing
and unrelated to v1.0 changes; document in CHANGELOG.

- [ ] Capture command output to confirm.

---

### Task 20: Local tag `v1.0-rc1`

```bash
git tag -a v1.0-rc1 -m "Release candidate 1: full docs site, all examples runnable, CHANGELOG aggregated"
```

- [ ] **Do not push the tag.** Public release happens in Phase 6.

---

### Task 21: Phase 6 handoff document

Write `docs/superpowers/plans/v1.0-public-release-handoff.md` listing
exactly what the user needs to do to ship v1.0 publicly:

1. Push `v1.0-public` branch and `v1.0-rc1` tag.
2. PyPI trusted publishing — link to PyPI's docs, `name = mnemosyne`
   availability check.
3. GitHub Release on `v1.0-rc1` tag → triggers PyPI publish.
4. README screenshots / GIF assets — recommend Asciinema for terminal
   demos.
5. Blog post (1-2): launch announcement; technical deep-dive optional.
6. Public release tag (`v1.0.0`) once rc1 has 24-48h soak time.
7. Announcement targets — HN, lobsters, r/LocalLLaMA, Twitter, Bluesky.

- [ ] Commit: `docs: handoff for v1.0 public release operations`

---

## Phase 6: Public release operations (HUMAN-REQUIRED)

> **Out of autonomous scope.** Listed here for completeness; checked off
> by the human releaser, not by an agent.

- [ ] **PyPI name check** — confirm `mnemosyne` is available; fall back
  to `mnemosyne-memory` / `mnemosyne-ai` if taken.
- [ ] **PyPI trusted publishing** — configure GitHub Actions OIDC →
  PyPI; first publish on `v1.0-rc1` tag push.
- [ ] **Public GitHub release** — release notes pulled from CHANGELOG
  v1.0 section; attach `dist/*` artifacts.
- [ ] **README assets** — record an Asciinema cast for the 60-second
  quickstart; embed.
- [ ] **Launch posts** — finalize hero blog post (Mnemosyne as
  agent-native infrastructure); optional deep-dive on agentic
  retrieval.
- [ ] **Public v1.0 tag** — once rc1 has soaked 24-48h with no critical
  issues, tag `v1.0.0` and push.

---

## Verification gate (v1.0)

- All tests pass (target: 150+ from v0.4)
- Eval baseline matches v0.3/v0.4 (no regressions)
- All 5 examples (`quickstart`, `forensics_demo`, `bootstrap_pattern`,
  `log_tail_source_demo`, `custom_source_template`, `chat_extraction`)
  run cleanly
- All 11 docs pages exist + cross-link correctly
  (`architecture` / `retrieval` / `history` / `storage` / `extractor` /
  `cli` / `mcp` / `eval` / `migration` / `privacy` / `sources` /
  `roadmap`)
- README hero + comparison + integration recipes
- `pyproject.toml` v1.0.0rc1 metadata complete
- CHANGELOG v1.0 aggregated section
- Local `v1.0-rc1` tag

---

## Out of scope (post-v1.0)

Per spec §11 deferred backlog:

- Reflection loop, memory contract testing, hooks system, pre-warm /
  working set, multi-agent provenance (`agent_id`), adaptive memory
  organization, reflection trees + importance scoring.
- Multi-modal queries, deep conversational context, compositional joins,
  cross-source verification, hypothetical / counterfactual,
  comparative ("find conflicts"), stream / subscription queries,
  negation / exclusion, privacy-aware filtering.

Each gets a "when to revisit" trigger in `docs/roadmap.md`.

---

## Reference

- v1.0 Design Spec: `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md`
- v0.2 Plan: `docs/superpowers/plans/2026-04-29-mnemosyne-v0.2-foundation.md`
- v0.3 Plan: `docs/superpowers/plans/2026-04-30-mnemosyne-v0.3-agentic.md`
- v0.4 Plan: `docs/superpowers/plans/2026-04-30-mnemosyne-v0.4-sources.md`
- v0.4 Sibling Repo Handoff: `docs/superpowers/plans/v0.4-sibling-repo-handoff.md`
