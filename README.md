# Mnemosyne

> Agent-native, local-first memory infrastructure. Markdown is canonical,
> SQLite is derived, and every retrieval decision is debuggable.

[English](README.md) · [中文](README_zh.md) · [한국어](README_ko.md)

**Status**: v1.0.0rc1 — public release candidate.

```bash
pip install mnemosyne
mnemosyne write --path "user-preferences.md" \
                --content "I prefer concise answers." \
                --description "Communication preferences"
mnemosyne search "concise"
```

That's the 30-second version. Everything else in this README explains
why the architecture is shaped the way it is and how to plug it into
your agent.

---

## What it is (and isn't)

Mnemosyne is the substrate any agent uses for persistent memory:

- 🧬 **Memory-as-source-code** — markdown + git, agent and human share artifacts.
- 🔬 **Supersede over overwrite** — every change preserves history; `m.history.why(query)` walks the chain.
- 🌗 **Plain text is canonical** — SQLite is derived; `m.fsck()` enforces the contract; `m.reindex(from_markdown=True)` rebuilds in seconds.
- 🪞 **Index is contract** — `.index.md` is a 200-line table of contents the agent reads on every turn; `m.context.bootstrap(budget_tokens=N)` packs it into your prompt.
- 🧠 **Token cost is first-class** — `m.search(..., max_tokens=1500)` returns tier-fitted (L0/L1/L2) results within budget.
- 🔌 **Source-agnostic** — one `Source` protocol; chat extraction, log tails, screen capture all flow through the same pipeline as manual writes.

It is **not**:

- A vector database. (FTS5 + TF-IDF + hotness; pluggable embeddings.)
- A hosted service. (Local-first, no telemetry, no auto-uploads.)
- A framework. (Library + CLI + MCP server. You compose, not extend.)
- An agent runtime. (It's the memory layer the runtime calls.)

---

## 60-second quickstart

```bash
# Zero-config (TF-IDF + BM25, no API keys needed)
pip install mnemosyne

# Recommended (sentence-transformers + LLM extraction + MCP)
pip install "mnemosyne[all]"

# Auto-creates ~/.mnemosyne/ + git repo + SQLite
mnemosyne status

# Write a memory
mnemosyne write --path "user-preferences.md" \
                --content "User prefers tabs in TS, spaces in Python." \
                --description "Editor preferences"

# Search (default strategy: agentic auto router)
mnemosyne search "tabs"

# Bootstrap prompt for an agent (token-budgeted)
mnemosyne bootstrap --budget 2000
```

Run `examples/quickstart.py` for the runnable Python version.

---

## Python SDK

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()  # auto-inits ~/.mnemosyne/, git repo, SQLite

# CRUD — flat methods, universal verbs
m.write("user-preferences.md", "User prefers dark mode.", description="prefs")
results = m.search("dark mode")                          # default: agentic auto
m.supersede("user-preferences.md", old_id, "User prefers light mode.")

# Predicates, token budgets, relation walks
from mnemosyne.retrieval.predicates import SourceIs, After
results = m.search(
    "auth changes",
    predicates=[SourceIs("manual"), After("2026-04-01")],
    max_tokens=1500,        # tier-fitted (L1/L0) within budget
    expand_relations=2,     # walk the relation graph 2 hops out
)

# Context — token-budgeted bootstrap for an agent system message
prompt = m.context.bootstrap(budget_tokens=2000)
text   = m.context.expand(entry_id, tier="L1")           # L0 / L1 / L2

# History — provenance-aware debugging
links = m.history.why("dark mode")                       # evidence chain
snap  = m.history.as_of("2026-04-01")                    # git-based time-travel
tree  = m.history.provenance(entry_id)                   # derivation tree

# Relations — typed graph + recursive expansion
m.relations.add("entry_a", "entry_b", rel_type="derived_from")
neighbors = m.relations.expand("entry_a", depth=2)

# Sources — non-manual signal pipeline
from mnemosyne.sources.demo_log import LogTailSource
m.sources.register(LogTailSource("/var/log/agent.log"))
m.sources.start()

# Storage invariants
report = m.fsck()                                        # 5 checks
m.export("./backup")                                     # markdown + git, no derived
m.reindex(from_markdown=True)                            # rebuild SQLite

# Git
m.git.commit("memory: add user prefs")                   # prefix-enforced
```

---

## Architecture

```
~/.mnemosyne/
  config.toml
  index.db                     ← SQLite + FTS5 (derived; .gitignore'd)
  .git/                        ← Auto-init; commits use 'memory:' prefix
  .relations.json              ← Bidirectional graph sidecar (in git)
  memory/
    .index.md                  ← 200-line cap; agent's required-reading TOC
    user-preferences.md        ← 7-prefix flat namespace
    project-mnemosyne.md
    tool-cursor.md
    person-alice.md
    topic-rust.md
    org-anthropic.md
    event-2026-04-30.md        ← Daily rollups (mixed sources)
    .tiers/                    ← L0/L1 cache (gitignored)
      {entry_id}.l0.md         ← ~20 tokens, one sentence
      {entry_id}.l1.md         ← ~200 tokens, structured overview
  sources/                     ← Source-private archives (gitignored)
    <name>/raw/
```

Seven prefixes enforced: `user-`, `project-`, `tool-`, `topic-`,
`person-`, `org-`, `event-`. Anything else rejected at write time.

See [docs/storage.md](docs/storage.md) for the full canonical-vs-derived
contract.

---

## Comparison

|  | Mnemosyne | Mem0 | Letta / MemGPT | OpenChronicle | Claude Code memory |
| --- | --- | --- | --- | --- | --- |
| Local-first | ✅ | ⚠ (hosted-default) | ✅ | ✅ | ✅ |
| Markdown canonical | ✅ | ❌ (vector-canonical) | ❌ (DB-canonical) | ✅ | ✅ |
| Git-based forensics | ✅ (`as_of`) | ❌ | ❌ | ⚠ partial | ❌ |
| Supersede preserves history | ✅ | ⚠ overwrite-default | ❌ | ✅ | ⚠ |
| Token-budgeted retrieval | ✅ (`max_tokens`) | ❌ | ⚠ (tiered, fixed) | ❌ | ❌ |
| Agentic adaptive retrieval | ✅ (auto router) | ❌ | ❌ | ❌ | ❌ |
| Pluggable signal sources | ✅ (Source protocol) | ❌ | ❌ | ⚠ (screen only) | ❌ |
| MCP-native | ✅ (8 tools) | ⚠ via plugin | ⚠ planned | ✅ | n/a |
| No-API-key offline mode | ✅ (TF-IDF + BM25) | ❌ | ❌ | ✅ | n/a |

The differentiation is consistency: Mnemosyne treats memory like
code (audit trail, plain text, derivability) and treats retrieval
like infrastructure (typed extensions, eval harness, debuggable
decisions). Most alternatives optimize for either persistence or
retrieval; few do both at the same architectural level.

---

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
migrate from-hermes PATH              (port a Hermes store)
eval                                  (retrieval benchmark)
```

Full reference: [docs/cli.md](docs/cli.md).

---

## MCP

```bash
mnemosyne-mcp                          # stdio (default)
mnemosyne-mcp --transport streamable-http
```

8 MCP tools: `list_memories`, `read_memory`, `search`, `recent_activity`,
`get_context` (bootstrap), `write_memory`, `supersede_memory`, `why`.

IDE setup recipes:
- **Claude Desktop** — [examples/claude_desktop_setup.md](examples/claude_desktop_setup.md)
- **Cursor** — [examples/cursor_setup.md](examples/cursor_setup.md)
- **Continue** — [examples/continue_setup.md](examples/continue_setup.md)

Full tool reference: [docs/mcp.md](docs/mcp.md).

---

## Retrieval

| Strategy | When to use | Cost |
| --- | --- | --- |
| `auto` | **Default.** Adaptive router; escalates per zero/few/flat signals. | 1–3 underlying searches. |
| `bm25` | Short keyword lookups. | One SQLite query. |
| `hybrid` | Natural-language queries needing recall + similarity. | BM25 + vector + hotness. |
| `recent` | "What did I capture today?" | One SQLite query. |

Eval baseline (30 queries / 127 seed entries):

```
strategy              recall@5   MRR    mean_ms
bm25                  0.60       0.32   0.5
hybrid                0.60       0.32   0.5
recent                0.27       0.00   0.6
auto (ratio=0.83)     0.60       0.32   2.0
```

`mnemosyne eval` reproduces these numbers locally.

Pluggable embeddings (TF-IDF default; `[vector-st]` /
`[vector-openai]` extras) and custom strategies via
`@register_strategy(...)`. Full surface in [docs/retrieval.md](docs/retrieval.md).

---

## Sources

Any signal stream becomes memory through the `Source` protocol:

```python
from mnemosyne import Mnemosyne
from mnemosyne.sources.demo_log import LogTailSource

m = Mnemosyne()
m.sources.register(LogTailSource("/var/log/agent.log"))
m.sources.start()
# Log lines are now searchable + traceable via m.history.why(...)
```

```bash
mnemosyne sources health --json     # operational visibility
pip install mnemosyne-source-mac    # macOS screen capture (sibling pkg)
mnemosyne screen --watch            # opt-in; screenshot bytes off by default
```

Write your own in 30 lines — see
[examples/custom_source_template.py](examples/custom_source_template.py)
and [docs/sources.md](docs/sources.md).

---

## Migration

Port existing memory stores:

```bash
mnemosyne migrate from-openchronicle ~/.openchronicle --dry-run
mnemosyne migrate from-openchronicle ~/.openchronicle
mnemosyne migrate from-hermes ~/.hermes
```

OC migration is file-level (shared markdown format). Hermes uses a
heuristic 7-prefix remap. See [docs/migration.md](docs/migration.md).

---

## Privacy defaults

- All memory data lives under `~/.mnemosyne/` (or `MNEMOSYNE_ROOT`).
- **No telemetry, no analytics, no auto-uploads.**
- LLM calls are explicit and configurable; fully offline mode works.
- **Screen capture: screenshot bytes OFF by default**
  (`[sources.mac] include_screenshot = false`). Structured AX text
  flows; pixel data does not unless you opt in.
- `m.export()` excludes screenshots and source-private raw archives.

Full contract: [docs/privacy.md](docs/privacy.md).

---

## Roadmap

- **v0.2** — foundation: tiers, context, provenance, fsck, namespacing ✅
- **v0.3** — agentic auto router, relation expansion, token budgets, extension points ✅
- **v0.4** — Source protocol, daemon, LogTailSource, OC migration, mac CI lane ✅
- **v1.0 (this release)** — full docs site, IDE recipes, comparison matrix, Hermes migration, public PyPI ✅
- **v1.x** — see [docs/roadmap.md](docs/roadmap.md) for the deferred backlog (7 primitives + 9 retrieval dimensions, each with explicit revisit triggers).

---

## Documentation

- [docs/architecture.md](docs/architecture.md) — module map, six invariants, layer diagram
- [docs/storage.md](docs/storage.md) — markdown format + supersede + fsck contract
- [docs/retrieval.md](docs/retrieval.md) — auto router decision tree, predicates, custom strategies
- [docs/history.md](docs/history.md) — provenance, why, as_of
- [docs/extractor.md](docs/extractor.md) — extraction mechanism + tuning
- [docs/sources.md](docs/sources.md) — Source protocol + custom-source cookbook
- [docs/cli.md](docs/cli.md) — full CLI reference
- [docs/mcp.md](docs/mcp.md) — MCP tools + Claude Desktop / Cursor / Continue setup
- [docs/eval.md](docs/eval.md) — eval harness usage
- [docs/migration.md](docs/migration.md) — OC + Hermes paths
- [docs/privacy.md](docs/privacy.md) — data locality + LLM egress contract
- [docs/roadmap.md](docs/roadmap.md) — deferred backlog with triggers

---

## Examples

- [`examples/quickstart.py`](examples/quickstart.py) — 60-second runnable demo
- [`examples/forensics_demo.py`](examples/forensics_demo.py) — `why` and `as_of` for hallucination archaeology
- [`examples/bootstrap_pattern.py`](examples/bootstrap_pattern.py) — `m.context.bootstrap()` in an agent loop
- [`examples/log_tail_source_demo.py`](examples/log_tail_source_demo.py) — log-file Source end-to-end
- [`examples/custom_source_template.py`](examples/custom_source_template.py) — write your own Source
- [`examples/chat_extraction.py`](examples/chat_extraction.py) — extractor walkthrough
- [`examples/claude_desktop_setup.md`](examples/claude_desktop_setup.md) / [`cursor_setup.md`](examples/cursor_setup.md) / [`continue_setup.md`](examples/continue_setup.md) — IDE recipes

---

## License

MIT. See [LICENSE](LICENSE).
