<div align="center">

# Mnemosyne

**Agent-native cognitive infrastructure**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-green.svg)](https://python.org)
[![Status: v1.0.0rc1](https://img.shields.io/badge/Status-v1.0.0rc1-orange.svg)](#)

[English](README.md) · [中文](README_zh.md) · [한국어](README_ko.md)

</div>

---

## What is Mnemosyne

Making agents truly "remember" conversations, decisions, and preferences accumulated over months is a problem without a standard solution today.

As agents take on increasingly long-term, increasingly deep tasks—multi-day projects, cross-session assistants, partners deeply coupled to your work style—the constraint that "memory = opaque black box" hits a ceiling. You need visibility. You need control.

Mnemosyne's approach: treat agent memory as **infrastructure** rather than a feature—like git, like SQLite, like a compiler's foundation. It's not a "memory feature" inside some product. It's a lower layer that any agent can plug into, take control of, and debug with precision when something goes wrong.

This is what **agent-native cognitive infrastructure** means—memory is no longer a mysterious state hidden in a black box, but a cognitive foundation that you and your agent share, read, modify, and audit together.

---

## Why Mnemosyne

To deserve the label "infrastructure," the difference between infrastructure and features must be clear. Features can hide implementation details, bind to platforms, trade off with "it works, so never mind." Infrastructure cannot—it must survive inspection, replacement, audit, and migration. Three design choices determine Mnemosyne's "infrastructure" quality.

### 🧬 Memory as Source Code

Most memory systems hide memories in a database—you can't see them, can't change them, can't revert them. Mnemosyne inverts this: **memory is source code**.

Each memory is a Markdown file, following seven uniform prefixes (`user-` / `project-` / `tool-` / `topic-` / `person-` / `org-` / `event-`). Every write, update, and merge is a git commit with a normalized prefix in the message. You and your agent share the same source—you can edit `.md` files directly, and the agent sees it next time it reads; agent writes are reviewed with `git diff`; branching, reverting, merging—all standard engineering practices come built-in.

Memory is no longer a black box. It's a codebase you fully control. **This is the first standard for infrastructure: readable, modifiable, auditable.**

### 🔬 Supersede Rather Than Overwrite

Most memory systems update by overwriting: you tell an agent today "I like Taylor Swift," and it immediately forgets what it recorded yesterday about "I like XXX." Mnemosyne doesn't work that way—it **links old and new memories together**.

Old versions don't disappear. They remain in the file with strikethrough formatting, and a pointer connects them to their successor. At any moment you can ask: "How did this memory evolve to here?"—the system replays the entire replacement chain back to the original write, each hop timestamped with source and confidence.

This seemingly small design choice unlocks a critical ability: **when an agent gets the answer wrong, you can distinguish "the model is hallucinating" from "the memory was recorded that way."** The latter pinpoints exactly which write, when, and from where. **This is the second standard for infrastructure: history preserved, debuggable.**

### 🌗 Source is Markdown, Derived Layers Rebuild Instantly

Clone the repository to a new machine, run one rebuild command—SQLite indexes, vector caches, tier caches spring to life in seconds. The reason is simple: **none of these belong in git**.

Many memory systems treat the database as authoritative, exporting files as an afterthought. Mnemosyne reverses it: Markdown is the authority, all derived layers are disposable, discardable, and rebuildable. A consistency-check command enforces this invariant—when derived layers diverge from source, the problem is always in the derived layer.

The payoff is substantial: moving machines, backing up, collaborating, auditing—you only need to carry those `.md` files. No database export/import hassles, no cross-machine format incompatibilities, no risk of losing memory because an index is corrupted. **This is the third standard for infrastructure: rebuildable, portable, not platform-locked.**

---

## Core Technology and Innovation

Three principles of visibility turn Mnemosyne into infrastructure. Three capabilities below make it a **usable** infrastructure—not just a filing cabinet for storage, but a cognitive foundation agents can genuinely work with.

### Adaptive Retrieval — Multi-Signal Fusion with Auditable Decisions

**The stack**: BM25 (SQLite FTS5 with `unicode61 + remove_diacritics` tokenizer) + vector similarity (TF-IDF / sentence-transformers / OpenAI embeddings, pluggable) + access hotness (sigmoid × recency decay) + relation-graph expansion (decay-weighted BFS over `derived_from` / `references` / `supersedes`) + optional LLM judge (litellm, model-agnostic).

Mnemosyne doesn't make users pick a strategy — it lets **the agent pick one, run it, then diagnose the result**, retrying only when needed:

- **Stage 1: Strategy selection** (O(1) heuristic) — temporal queries → `recent`; short keyword queries → `bm25`; everything else → `hybrid` (weighted fusion of BM25 / vector / hotness).
- **Stage 2: Execute + diagnose** — after one pass, four structured signals are computed: `zero` (no results), `few` (sparse), `flat` (top scores bunched together), `healthy` (everything else).
- **Stage 3: Escalate by signal**:
  - `zero` — likely a too-strict filter; drop predicates, retry hybrid; fall back to `recent` if still empty
  - `few` — sparse signal; walk one more hop along the relation graph with decay
  - `flat` — top scores too close to distinguish; call the LLM judge to rerank top-K (no-op when no model is configured)
  - `healthy` — return as-is

Weights and thresholds (`hybrid` weights, `auto_ratio_threshold`, `relation_decay`, etc.) live under `[retrieval]` config, with defaults A/B-swept on an internal benchmark of 30 queries × 127 seed entries.

**Every decision is recorded in `RetrievalResult.metadata`** — `initial_strategy` / `escalated` / `escalation_path` / `final_strategy` / `confidence` / `total_latency_ms`, all preserved. Retrieval is no longer a black box but a reproducible, auditable process.

**How "thinking twice" doesn't slow the agent down** — this is the most realistic concern about agentic retrieval: diagnose-and-escalate sounds great, but if every query incurs an LLM call, the agent grinds to a halt. Mnemosyne's strategy:

- **Fast path is fully local**: BM25 (SQLite FTS5) is one native query, sub-millisecond; TF-IDF vectors run in numpy memory; hotness is a scalar SQL computation. None require the network.
- **Diagnosis itself is O(1)**: just a length check and a top-two score comparison — no extra retrieval cost.
- **Escalation is on-demand, not always-on**: `healthy` returns immediately; `zero` and `few` escalations are still local (re-running SQLite + relation BFS), no network calls.
- **The LLM judge fires only on `flat` AND when a model is configured** — without an LLM, the `flat` path short-circuits to the original ordering with zero latency overhead; with one, it only reranks top-K (default 5), so token cost is minimal.
- **Metadata caching**: per-entry tier token counts, relation-graph adjacency, and FTS5 schema initialization are all lazily cached; the hot path doesn't reinitialize. `fts.connect()` also takes a per-path Python lock to prevent SQLite setup races under concurrent multi-source writes.
- **Observability**: `total_latency_ms` is in every result's metadata — you can see which path slowed a given query at a glance.

**Eval baseline** (30 queries × 127 seed entries internal benchmark):

| Strategy | recall@5 | MRR | mean_ms |
|---|---|---|---|
| BM25 | 0.60 | 0.32 | 0.5 |
| Hybrid | 0.60 | 0.32 | 0.5 |
| Recent | 0.27 | 0.00 | 0.6 |
| **Auto (ratio=0.83)** | **0.60** | **0.32** | **2.0** |

Auto's 2 ms mean already includes diagnosis plus occasional relation-graph expansion. **Recall and MRR match the best fixed strategy** — that's expected. Auto's value lies in **edge cases of real query distributions** (zero results / over-strict filters / tied scores), where fixed strategies would fail.

**Extension points**: register custom strategies via the `@register_strategy("name")` decorator; the Predicate protocol (`runtime_checkable`) accepts any `(result: dict) -> bool` filter composition, with `SourceIs` / `PathContains` / `After` / `MinConfidence` built in.

### Any Signal Can Become Memory—One Protocol Connects All Sources

Memory shouldn't flow only from human hands. What's on screen, what runs in the terminal, what an agent does itself—these are all signals worth remembering long-term. But adding each new source means rewriting the whole pipeline: capture, dedup, template, write—reinventing wheels.

Mnemosyne proposes a minimal protocol: signal sources produce an "Observation" (one structured record). The rest—cross-source dedup, per-source rendering, target file parsing, main pipeline writes, indexing, relationship-graph maintenance—a unified Sink and Daemon handle.

Result: **writing a new signal source takes 30 lines of code**. Screen capture, chat extraction, email crawling, metrics streams—all flow into one pipeline, all enjoy the same dedup, retrieval, and historical replay.

> For screen capture we stand on OpenChronicle's shoulders—its macOS accessibility-tree capture is mature, and our sibling package `mnemosyne-source-mac` directly vendors its Swift binary. **The difference**: OpenChronicle keeps the screen signal in its own dedicated index and tools; Mnemosyne treats screen as one of many signal sources, all flowing through the same pipeline and benefiting from the same retrieval and forensics.

**Privacy by default**: screenshot bytes are off—only structured accessibility text flows in by default. This default is stated explicitly at four points, avoiding the failure mode of "user thought they turned it off but it was running."

### Forensics-Grade History—When an Agent Gets It Wrong, Find Out Why

Most memory systems leave you guessing when an agent answers wrong. Mnemosyne gives you three debugging angles:

**Trace a memory back to its source.** Given a query, the system finds the current most-relevant memory, then replays the replacement chain all the way to the original write—each hop timestamped with source and confidence. You immediately see: "This was extracted from a screen capture by the agent last week, never changed since" or "This entry has been overwritten three times, the original version said the opposite."

**Rewind to any point in time.** Through git history, the system precisely reconstructs the entire memory library at any past moment—not "I roughly remember it that way," but byte-for-byte accurate snapshots.

**Traverse the lineage tree.** One memory can be derived from, reference, or supersede another. Given an entry ID, the system traverses these edges and replays its entire "ancestry."

**The common value of these three perspectives**: when an agent gives a stale or wrong answer, you're not guessing "where did it hear that," you're pinpointing the exact write operation, source, and timestamp. The memory library stops being an un-debuggable black box when something goes wrong—it's as auditable as a code repository.

---

## Quick Start

### Method One: Manual Setup

```bash
git clone https://github.com/xinzhuwang-wxz/Mnemosyne.git
cd Mnemosyne

# Zero config (TF-IDF + BM25, no API key needed)
pip install -e .

# Recommended (vector retrieval + LLM extraction + MCP)
pip install -e ".[all]"

# Auto-creates ~/.mnemosyne/ + git repo + SQLite
mnemosyne status

# Write your first memory
mnemosyne write --path "user-preferences.md" \
                --content "User prefers concise replies" \
                --description "Communication preferences"

# Search
mnemosyne search "concise"
```

### Method Two: Claude Code One-Click

Paste this directly to [Claude Code](https://claude.ai/claude-code):

```
Clone https://github.com/xinzhuwang-wxz/Mnemosyne, install it, and register
mnemosyne-mcp as an MCP server in my Claude Desktop config. Then walk me through
using it to remember decisions we make in this conversation.
```

Claude Code will auto-clone, install, configure MCP, then show you how to call memory tools in conversation.

### Method Three: If You're an Agent

Clone to your work directory, `pip install -e .`, register `mnemosyne-mcp` as your MCP server, or import the Python SDK directly. Once wired, memory becomes part of your cognitive loop—call bootstrap once per session for context, write down decisions worth remembering, run a why-trace before giving suspicious answers—all without the user asking.

**Repository URL:** `https://github.com/xinzhuwang-wxz/Mnemosyne`

---

## v2.0 — Agent-native automatic memory

For Claude Code users, the easiest setup:

```bash
pip install mnemosyne
mnemosyne setup-claude-code
```

That's it. Mnemosyne now hooks into Claude Code's session lifecycle:
- conversation start: bootstrap context injected
- each turn: notes appended, α distillation auto-triggered at thresholds
- session end: final α + drain

For Python SDK users:

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()  # auto-migrates v1 stores; registers scheduler

with m.session(agent_id="my-agent") as s:
    boot = s.bootstrap()  # inject into your system prompt
    for turn in agent.loop():
        s.observe_turn(content=turn.text)
    # exit auto-drains α; β dream runs every 24h via scheduler
```

Three storage layers:
- `user/` — cross-project preferences (`m.remember(..., layer="user")`)
- `projects/<slug>/` — per-project facts (auto-distilled from session notes)
- `sessions/<sid>/` — append-only conversation logs (pruned after 7d)

Three write gates: permissions whitelist · gitleaks secret scanner ·
confidence threshold. Every write emits an event to `~/.mnemosyne/.events.jsonl`.

See `mnemosyne doctor` for a diagnostic dump. See
`docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md` for the full design.

---

## Architecture Overview

```
~/.mnemosyne/
  config.toml                ← Configuration (models, strategies, signal sources)
  index.db                   ← SQLite + FTS5 (derived layer; not in git)
  .git/                      ← Auto-initialized
  .relations.json            ← Relationship graph (in git)
  memory/
    .index.md                ← Max 200 lines, directory index (agents must read)
    user-*.md                ← 7-prefix flat namespace
    project-*.md / tool-*.md / topic-*.md / person-*.md / org-*.md
    event-YYYY-MM-DD.md      ← Daily summaries (mixed sources)
    .tiers/                  ← Summary cache (derived layer; not in git)
  sources/<name>/raw/        ← Signal source private archives (not in git)
```

Core invariants:

- Everything in git is Markdown text, no binaries or databases.
- Any SQLite / cache / index rebuilds from Markdown in seconds.
- File writes are atomic (`os.replace`), never partially-written state.
- Signal source private raw data (including potential screenshot bytes) stays out of git.

Integrity verifiable by one command: `mnemosyne fsck` runs five consistency checks; any drift triggers an alert with repair suggestions.

---

## CLI

```
write read list status                       (CRUD)
search [--strategy auto|bm25|hybrid|recent]
       [--source-filter X] [--max-tokens N] [--expand-relations N]
fsck export reindex                          (storage invariants)
diff commit log                              (git wrappers)
bootstrap expand                             (token-budgeted context)
why as-of relate                             (forensics + relationships)
extract compact warm-tiers                   (intelligence: extract / compress / cache-warm)
sources list|health|start|stop               (signal sources)
screen --watch                               (macOS screen capture; sibling package)
migrate from-openchronicle PATH              (migrate OC storage)
migrate from-hermes PATH                     (migrate Hermes storage)
eval                                         (retrieval baseline)
```

Full reference: `mnemosyne <cmd> --help`.

---

## MCP—Plug Into Any Tool-Calling Agent

```bash
mnemosyne-mcp                                # stdio (default for Claude Desktop / Cursor)
mnemosyne-mcp --transport streamable-http    # HTTP (for remote agents)
```

Eight tools: `list_memories`, `read_memory`, `search`, `recent_activity`, `get_context`, `write_memory`, `supersede_memory`, `why`.

---

## Stack

- **Storage**: Markdown files + SQLite + **FTS5 BM25** full-text index (extended with `source` / `confidence` / `superseded` columns)
- **Retrieval**: FTS5 BM25 + TF-IDF vectors (local by default, no API key) / sentence-transformers / OpenAI embeddings (pluggable) + recency scoring (sigmoid × recency) + optional LLM judge (adaptive router escalation when top scores are tied)
- **LLM Integration**: litellm (model-agnostic—Anthropic / OpenAI / DeepSeek / Ollama / any litellm-compatible provider)
- **Version Control**: Native git with normalized commit prefixes (`memory: add` / `supersede` / `compact` / `source` / `batch`)
- **Protocol**: MCP (Model Context Protocol, by Anthropic)

---

## License

MIT. See [LICENSE](LICENSE).
