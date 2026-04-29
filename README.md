# Mnemosyne

> Local-first, agent-agnostic memory infrastructure for AI agents.

**Status**: v0.4 alpha — actively developed, public stable release at v1.0.

Mnemosyne is the substrate agents use for persistent memory:

- 🧬 **Memory-as-source-code** — Markdown + git, agent and human share artifacts
- 🔬 **Supersede over overwrite** — timeline preserved, provenance debuggable
- 🌗 **Plain text is canonical** — SQLite is purely derived; `mnemosyne fsck` enforces this
- 🪞 **Index is contract** — `.index.md` is the agent's required-reading table of contents (200-line cap)
- 🧠 **Token cost is first-class** — `m.context.bootstrap(budget_tokens=2000)` returns budget-fitted prompts

## Quick start

```bash
# Zero-config (TF-IDF + BM25, no API keys needed)
pip install -e .

# Recommended (sentence-transformers + LLM extraction/compact + MCP)
pip install -e ".[all]"

# Initialize a memory directory (auto-creates ~/.mnemosyne/ + git repo)
mnemosyne status

# Write
mnemosyne write --path "user-preferences.md" \
                --content "User prefers tabs over spaces." \
                --description "User coding preferences"

# Search (default strategy: agentic auto router; flags below are optional)
mnemosyne search "tabs over spaces"
mnemosyne search "project status" --max-tokens 1500
mnemosyne search "auth bug" --expand-relations 2 --source-filter manual

# Bootstrap prompt for an agent
mnemosyne bootstrap --budget 2000
```

## Python SDK

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()  # auto-inits ~/.mnemosyne/, git repo, SQLite

# CRUD (flat methods, universal verbs)
m.write("user-preferences.md", "User prefers dark mode.", description="prefs")
results = m.search("dark mode")                          # default: agentic auto
m.supersede("user-preferences.md", old_id, "User now prefers light mode.")

# Retrieval surface (v0.3): predicates, token budgets, relation walks
from mnemosyne.retrieval.predicates import SourceIs, After
results = m.search(
    "auth changes",
    predicates=[SourceIs("manual"), After("2026-04-01")],
    max_tokens=1500,        # tier-fitted (L1/L0) within budget
    expand_relations=2,     # walk the relation graph 2 hops out
)

# Context (token-budgeted bootstrap for agent system messages)
prompt = m.context.bootstrap(budget_tokens=2000)
text   = m.context.expand(entry_id, tier="L1")  # L0 / L1 / L2

# History (provenance-aware debugging)
links = m.history.why("dark mode")              # evidence chain
snap  = m.history.as_of("2026-04-01")           # git-based time-travel
tree  = m.history.provenance(entry_id)          # full derivation tree

# Relations (typed graph + recursive expansion)
m.relations.add("entry_a", "entry_b", rel_type="derived_from")
neighbors = m.relations.expand("entry_a", depth=2)

# Storage invariants
report = m.fsck()                                # 5 invariant checks
m.export("./backup")                             # markdown + .relations.json (no SQLite)
m.reindex(from_markdown=True)                    # nuke SQLite, rebuild from md

# Git
m.git.commit("memory: add user prefs")           # prefix-enforced commits
m.git.diff()                                     # structured diff
m.git.log(limit=20)                              # parsed log with kind={add|supersede|...}
```

## Architecture

```
~/.mnemosyne/
  config.toml
  index.db                     ← SQLite + FTS5 (derived; .gitignore'd)
  .index.md                    ← Master index (200 lines / 25KB cap, always-loaded)
  .relations.json              ← Bidirectional relations sidecar (in git)
  .git/                        ← Auto-initialized; commits use 'memory: ' prefix
  memory/
    user-preferences.md        ← Flat namespace, prefix-validated
    project-mnemosyne.md
    tool-cursor.md
    person-alice.md
    topic-rust.md
    org-anthropic.md
    event-2026-04-29.md        ← Daily rollups (mixed sources)
    .tiers/                    ← L0/L1 cache, gitignored
      {entry_id}.l0.md         ← ~20 tokens, one sentence
      {entry_id}.l1.md         ← ~200 tokens, structured overview
```

Seven prefixes enforced: `user-`, `project-`, `tool-`, `topic-`, `person-`, `org-`, `event-`.

## CLI

```
write read list status                (CRUD)
search [--strategy auto|bm25|hybrid|recent]
       [--source-filter X] [--max-tokens N] [--expand-relations N]
fsck export reindex                   (storage invariants)
diff commit log                       (git wrapper)
bootstrap expand                      (token-budgeted context)
why as-of relate                      (provenance + relations)
extract compact warm-tiers            (intelligence)
sources list|health|start|stop        (signal sources)
screen --watch                        (mac screen capture; sibling pkg)
migrate from-openchronicle PATH       (port an OC store)
eval                                  (retrieval benchmark)
```

## MCP server (Claude Desktop / Cursor / Continue)

```bash
mnemosyne-mcp              # stdio (default)
mnemosyne-mcp --transport streamable-http
```

8 MCP tools: `list_memories`, `read_memory`, `search`, `recent_activity`, `get_context` (bootstrap), `write_memory`, `supersede_memory`, `why`.

In v0.3 `search` gained `source_filter` / `max_tokens` / `expand_relations` and now defaults to `strategy="auto"`; `read_memory` gained a `tier` parameter (L0 / L1 / L2).

## Retrieval

- **`auto`** — agentic router: 3-signal escalation (zero/few/flat), default since v0.3
- **`bm25`** — FTS5 keyword search (fastest)
- **`hybrid`** — BM25 + vector + hotness
- **`recent`** — chronological feed
- Pluggable embeddings: TF-IDF default; `[vector-st]` for sentence-transformers; `[vector-openai]` for OpenAI
- Custom strategies via the `@register_strategy` decorator — see [docs/retrieval.md](docs/retrieval.md)
- Predicates (post-retrieval filters), `max_tokens` (tier-fitted budgets), `expand_relations` (graph walks) — all in [docs/retrieval.md](docs/retrieval.md)

Eval baseline (30 queries / 127 seed entries):
```
strategy              recall@5   MRR    mean_ms
bm25                  0.60       0.32   0.5
hybrid                0.60       0.32   0.5
recent                0.27       0.00   0.6
auto (ratio=0.83)     0.60       0.32   2.0
```
Run yourself: `mnemosyne eval`

## Sources (v0.4)

Anything emitting structured signals can flow into Mnemosyne via the
`Source` protocol. The reference implementation is a 30-line log tail;
the proof-point is `mnemosyne-source-mac` (sibling repo) for screen
capture.

```python
from mnemosyne import Mnemosyne
from mnemosyne.sources.demo_log import LogTailSource

m = Mnemosyne()
m.sources.register(LogTailSource("/var/log/agent.log"))
m.sources.start()
# Log lines are now searchable + traceable via m.history.why
```

```bash
# Inspect
mnemosyne sources list
mnemosyne sources health --json

# macOS screen capture (requires sibling package)
pip install mnemosyne-source-mac
mnemosyne screen --watch
```

Migration:

```bash
mnemosyne migrate from-openchronicle ~/.openchronicle --dry-run
mnemosyne migrate from-openchronicle ~/.openchronicle
```

OC and Mnemosyne share the markdown format and 7-prefix layout, so
migration is file-level + reindex. Idempotent on re-runs.

See [docs/sources.md](docs/sources.md) for the protocol contract and
the custom-source cookbook.

## Privacy defaults

- All memory data lives under `~/.mnemosyne/` (or `MNEMOSYNE_ROOT`).
- No telemetry, no analytics, no auto-uploads.
- LLM calls are explicit and configurable; offline-by-default works.
- **Screen capture: screenshot bytes OFF by default**
  (`[sources.mac] include_screenshot = false`). Structured AX text
  flows; pixel data does not.
- `m.export()` excludes screenshots and source-private raw archives.

Full contract: [docs/privacy.md](docs/privacy.md).

## Roadmap

- **v0.2** — foundation surfacing + agent-native primitives + eval harness ✅
- **v0.3** — agentic auto retrieval router (3-signal escalation) + relation-aware retrieval + token-budgeted search + 4 cheap extension points ✅
- **v0.4 (now)** — Source/Sink/Daemon protocol + `LogTailSource` reference + `mnemosyne sources` CLI + OC migration + macOS CI lane + `docs/sources.md` + `docs/privacy.md` ✅. Sibling repo `mnemosyne-source-mac` (Swift screen capture) lands in parallel.
- **v1.0** — public PyPI release with full docs site + integration recipes (Claude Desktop / Cursor / Continue), comparison matrix, Hermes migration, deferred-backlog roadmap.

See [CHANGELOG](CHANGELOG.md), [docs/retrieval.md](docs/retrieval.md), [docs/history.md](docs/history.md), [docs/sources.md](docs/sources.md), [docs/privacy.md](docs/privacy.md), and [`docs/superpowers/specs/`](docs/superpowers/specs/) for design docs.

## License

MIT. See [LICENSE](LICENSE).
