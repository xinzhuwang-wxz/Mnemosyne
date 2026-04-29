# Mnemosyne

> Agent-native, local-first memory infrastructure. Markdown is canonical,
> SQLite is derived, every retrieval decision is debuggable.

**Status**: v1.0.0rc1 — public release candidate.

```bash
pip install mnemosyne
mnemosyne write --path "user-preferences.md" \
                --content "I prefer concise answers." \
                --description "Communication preferences"
mnemosyne search "concise"
```

That's the 30-second version. The pages below explain why the
architecture is shaped the way it is and how to plug it into your
agent.

## Concepts

- [Architecture](architecture.md) — module map, six invariants, layer diagram.
- [Storage](storage.md) — markdown format, supersede semantics, `m.fsck()` contract.
- [Retrieval](retrieval.md) — auto router decision tree, predicates, custom strategies, eval data.
- [History](history.md) — `m.history.why` / `as_of` / `provenance` for forensics.
- [Sources](sources.md) — Source/Sink/Daemon protocol, `LogTailSource`, custom-source cookbook.
- [Extractor](extractor.md) — chat-transcript → entries, derivability principle, tuning.

## Reference

- [CLI](cli.md) — every command, flags, exit codes.
- [MCP](mcp.md) — 8 tools + Claude Desktop / Cursor / Continue setup recipes.
- [Eval](eval.md) — running the harness, interpreting results, contributing queries.
- [Migration](migration.md) — porting from OpenChronicle and Hermes.

## Operations

- [Privacy](privacy.md) — what's local, what could leave, screenshot-off defaults.
- [Roadmap](roadmap.md) — deferred backlog with explicit revisit triggers.

## See also

- [README](https://github.com/<your-github-username>/mnemosyne/blob/main/README.md) — quickstart + comparison matrix.
- [CHANGELOG](https://github.com/<your-github-username>/mnemosyne/blob/main/CHANGELOG.md) — release notes by milestone.
- [Examples](https://github.com/<your-github-username>/mnemosyne/tree/main/examples) — runnable Python demos and IDE setup guides.
