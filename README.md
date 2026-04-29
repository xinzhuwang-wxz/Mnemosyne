# Mnemosyne

Local-first, agent-agnostic memory infrastructure for AI agents.

Fuses the best memory system designs:
- **Claude Code's** INDEX.md + topic file architecture
- **OpenViking's** L0/L1/L2 tiered content + relation graph + hotness scoring
- **OpenChronicle's** Markdown + SQLite FTS5 + supersede semantics
- **Mem0's** hybrid vector + graph retrieval concepts
- **Hermes Agent's** zero-latency context injection

## Install

```bash
pip install -e .
# Or with all features:
pip install -e ".[all]"
```

## Quick Start

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()

# Write a memory
m.write("user-preferences.md", "User prefers dark mode.", tags=["prefs"],
        description="User preferences")

# Search memories
results = m.search("dark mode")

# List all files
for f in m.list_files():
    print(f"{f['path']}: {f['description']}")
```

## CLI

```bash
mnemosyne write --path "user-preferences.md" --content "..." --tags "pref,work"
mnemosyne read --path "user-preferences.md"
mnemosyne search "dark mode"
mnemosyne list
mnemosyne status
mnemosyne rebuild-index
```

## Architecture

```
memory/{space}/
  .index.md           ← Master index (200 lines, 25KB cap) — always loaded
  .relations.json     ← Bidirectional relation graph
  user/
    .abstract.md      ← L0: One-sentence summary (~20 tokens)
    .overview.md      ← L1: Structured overview (~200 tokens)
    profile.md        ← L2: Full content
    preferences.md
  project/
    {project-name}/
      .abstract.md
      .overview.md
      facts.md
  person/
  tool/
  topic/
  event/
    YYYY/MM/YYYY-MM-DD.md
```

## Retrieval Strategies

- `bm25` — FTS5 keyword search (fast, local)
- `hybrid` — BM25 + vector + hotness weighted combination
- `recent` — Newest-first chronological feed

## License

MIT
