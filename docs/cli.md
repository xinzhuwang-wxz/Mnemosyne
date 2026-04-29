# CLI Reference

Every Mnemosyne command, with synopsis, flags, exit codes, and an
example. Run `mnemosyne --help` or `mnemosyne <cmd> --help` for the
auto-generated Typer help; this page is the human-readable reference.

Exit codes:
- `0` — success
- `1` — recoverable / degraded error (data intact)
- `2` — fatal (data integrity suspect)

---

## CRUD

### `mnemosyne write`

```
mnemosyne write --path <name>.md --content "..." [--tags x,y]
                [--description "..."] [--source manual] [--confidence 1.0]
```

Write a memory entry. If the file doesn't exist, `--description` is
required. Path must start with one of the 7 prefixes
(`user-`/`project-`/`tool-`/`topic-`/`person-`/`org-`/`event-`).

```bash
mnemosyne write --path user-preferences.md \
  --content "User prefers tabs in TS, spaces in Python" \
  --description "Editor preferences" \
  --tags editor,indentation
```

### `mnemosyne read`

```
mnemosyne read --path <name>.md [--tail-n 10] [--json]
```

Print entries from a memory file. `--tail-n 0` returns all.

### `mnemosyne list`

```
mnemosyne list [--json]
```

List all memory files with descriptions, status, entry counts.

### `mnemosyne status`

Show store summary: file count, entry count, store root, git status,
LLM config presence.

---

## Search

### `mnemosyne search`

```
mnemosyne search "<query>"
  [--strategy auto|bm25|hybrid|recent]   # default: auto
  [--top 10]
  [--source-filter <name>]               # e.g. screen, manual, log_tail
  [--max-tokens N]                       # tier-fitted budget
  [--expand-relations N]                 # walk N relation hops
  [--json]
```

Default strategy is `auto` (agentic router). Output table normalizes
BM25 ranks to a 0–1 score; ★ marks the top result.

```bash
mnemosyne search "auth bug" --expand-relations 2
mnemosyne search "project status" --max-tokens 1500
mnemosyne search "dark mode" --source-filter manual --strategy bm25
```

### `mnemosyne eval`

Run the retrieval eval harness on the seed corpus.

```
mnemosyne eval [--strategies bm25,hybrid,recent,auto[-ab]] [--top-k 5]
```

`auto-ab` expands to a sweep across `auto_ratio_threshold ∈ {0.7, 0.83, 0.9}`.

---

## Storage invariants

### `mnemosyne fsck`

Validate the five canonical-vs-derived invariants. Exits non-zero on
any failure with a repair suggestion.

### `mnemosyne export <dir>`

Copy markdown + `.git/` + `.relations.json` + `.index.md` to `<dir>`.
Excludes SQLite, tier cache, source raw archives.

### `mnemosyne reindex`

```
mnemosyne reindex [--from-markdown]
```

Drop SQLite + tier cache; rebuild from markdown.

### `mnemosyne rebuild-index`

Lighter-weight version: rebuild only the FTS5 index from the existing
SQLite (does not re-parse markdown).

### `mnemosyne rebuild-memory-index`

Regenerate `memory/.index.md` from current store state.

---

## Git wrapper

### `mnemosyne diff`

Structured diff vs `HEAD`: added / modified / deleted entries.

### `mnemosyne commit`

```
mnemosyne commit [--message "memory: <prefix> ..."]
```

Stage `memory/` and commit. Message must start with one of the
allowed prefixes (`memory: add` / `memory: supersede` /
`memory: compact` / `memory: source` / `memory: batch` / `chore:` /
`docs:` / `feat:` / `fix:`).

### `mnemosyne log`

```
mnemosyne log [--limit 20] [--path memory/<file>]
```

Parsed git log with the `kind` of each commit derived from the prefix.

---

## Token-budgeted context

### `mnemosyne bootstrap`

```
mnemosyne bootstrap [--budget 2000]
```

Print the agent system-message bootstrap prompt: master index +
recent activity + high-attention L1s, all within the token budget.

### `mnemosyne expand`

```
mnemosyne expand <entry-id> [--tier L0|L1|L2]
```

Print the requested tier of an entry. L2 is the full body; L1 is a
~200-token overview; L0 is a ~20-token abstract.

### `mnemosyne warm-tiers`

Pre-generate L0/L1 caches for every entry. Reduces first-read latency
when the LLM is configured.

---

## Provenance + relations

### `mnemosyne why`

```
mnemosyne why "<query>"
```

Show evidence chains for the top hits: the matched (current) entry,
predecessors via supersede, and the original source entry. See
[history.md](./history.md).

### `mnemosyne as-of`

```
mnemosyne as-of <ISO-date> [--allow-degraded]
```

Reconstruct the store as it existed at the given date (git-based).
`--allow-degraded` falls back to a timestamp filter when no commit
exists at that date.

### `mnemosyne relate`

```
mnemosyne relate <source-id> <target-id> [--type derived_from|references|...] [--reason "..."]
```

Add a typed relation between two entries.

---

## Intelligence

### `mnemosyne extract`

```
mnemosyne extract --messages-file <chat.json> [--dry-run] [--json]
```

Run the extractor against a conversation transcript. See
[extractor.md](./extractor.md).

### `mnemosyne compact`

Run periodic compaction: merge superseded chains, archive
low-attention entries. Idempotent.

---

## Sources (v0.4)

### `mnemosyne sources list`

List registered Source names.

### `mnemosyne sources health`

```
mnemosyne sources health [--json]
```

Per-source state: `running` / `stopped` / `restarting` / `disabled` /
`registered`, with failure count and last error.

### `mnemosyne sources start`

Start every registered Source.

### `mnemosyne sources stop`

Stop every registered Source cleanly.

### `mnemosyne screen`

```
mnemosyne screen [--watch]
```

Delegates to `mnemosyne-source-mac` (sibling package). Without
`--watch`, prints status. With `--watch`, runs the daemon until SIGINT.
Exits 1 with an install hint if the package isn't installed.

---

## Migration (v0.4 / v1.0)

### `mnemosyne migrate from-openchronicle`

```
mnemosyne migrate from-openchronicle <oc-root> [--dry-run]
```

Port an OpenChronicle store. OC and Mnemosyne share the markdown
format and 7-prefix layout; migration is file-level + reindex.
Idempotent — re-runs skip files already on the target. See
[migration.md](./migration.md).

### `mnemosyne migrate from-hermes`

```
mnemosyne migrate from-hermes <hermes-root> [--dry-run]
```

Port a Hermes `memory.json`. Walks the dotted-key namespace and
applies a heuristic 7-prefix remap. v1.0+.

---

## Conventions

- Most commands accept `--json` for machine-readable output.
- `--help` works at any level: `mnemosyne --help`,
  `mnemosyne sources --help`, `mnemosyne search --help`.
- Long-running commands (`screen --watch`, `compact`) handle SIGINT
  cleanly.
- Override `MNEMOSYNE_ROOT` to use a non-default store dir; useful
  for tests, demos, dogfood across stores.

```bash
env MNEMOSYNE_ROOT=/tmp/demo .venv/bin/mnemosyne search "hello"
```

## See also

- [storage.md](./storage.md) — what each command reads/writes.
- [retrieval.md](./retrieval.md) — `search` semantics.
- [mcp.md](./mcp.md) — MCP equivalents for IDE / agent integration.
