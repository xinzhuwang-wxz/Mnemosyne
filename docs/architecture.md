# Architecture

Mnemosyne is structured as five layers (foundation → storage → intelligence → retrieval → interfaces). The full layered diagram and architecture description live in [`SPEC.md`](https://github.com/USER/mnemosyne/blob/main/SPEC.md) and [`docs/superpowers/specs/`](https://github.com/USER/mnemosyne/tree/main/docs/superpowers/specs).

## Six invariants (locked at v1.0)

1. **Plain-text files are canonical, SQLite is derived.** Markdown + `.index.md` + `.relations.json` are tracked in git; SQLite + `.tiers/` are derived and recomputable. `mnemosyne fsck` enforces consistency.
2. **`.index.md` is contract.** Auto-synced on every entry create/append; hard cap 200 lines / 25 KB; LRU pruning when full.
3. **Supersede never destroys.** Entries marked superseded with strikethrough + metadata tag; provenance chains queryable via `m.history.provenance`.
4. **L0/L1 persist on disk** at `.tiers/{entry_id}.{l0,l1}.md`. Lazy generation; LLM-backed when configured, deterministic fallback otherwise.
5. **Source-agnostic pipeline** — manual / chat / screen / future sources all flow through `m.write()` and the same dedup / extractor / index / relations machinery.
6. **Single retrieval surface** — `search` with `source_filter` parameter; no separate "screen search".

## Module map (v0.2)

```
mnemosyne/
  errors.py          Exception hierarchy
  paths.py           Filesystem layout
  config.py          TOML config (with [git], [retrieval], [retrieval.embedding] sections)
  store/             Markdown + SQLite + git
    files.py
    fts.py
    entries.py
    git.py           ← thin git wrapper (init/commit/diff/log)
  retrieval/         BM25 + vector + hybrid + judge
    bm25.py
    vector.py        ← pluggable embedding backend
    embeddings.py    ← TFIdf | sentence-transformers | OpenAI
    hybrid.py
    judge.py
  index.py           .index.md auto-sync + LRU cap
  tiers.py           Per-entry persistent L0/L1 cache
  relations.py       Typed relations graph + recursive expand
  hotness.py         Memory hotness scoring
  extractor.py       LLM-driven extraction
  compact.py         LLM-merged compaction
  context.py         bootstrap_prompt + tier expand
  provenance.py      provenance / why / as_of (git-based)
  _fsck.py           Storage invariant checker
  _namespaces.py     Facade namespaces
  mcp_server.py      MCP server (stdio/HTTP)
  cli.py             Typer CLI
```

For deep dives see the design specs at `docs/superpowers/specs/`.
