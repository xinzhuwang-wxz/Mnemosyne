# Storage

Mnemosyne's storage layer is built on a hard rule: **markdown is canonical,
SQLite is derived.** Everything an agent or human writes ends up as
plain text under `~/.mnemosyne/memory/`, version-controlled by git.
The SQLite FTS5 index, the L0/L1 tier cache, and the `.index.md` table
of contents are all secondary — `m.fsck()` enforces the invariant and
`m.reindex(from_markdown=True)` rebuilds them from scratch in seconds.

This document is the contract: what's on disk, what its format is, and
what guarantees the canonical layer carries.

## Layout

```
~/.mnemosyne/                          ← MNEMOSYNE_ROOT (configurable)
  config.toml                          ← TOML, hand-editable
  index.db                             ← SQLite + FTS5 (derived; gitignored)
  .git/                                ← Auto-init on first run; commits use 'memory:' prefix
  .relations.json                      ← Bidirectional relation graph (in git)
  memory/
    .index.md                          ← Master TOC, 200-line / 25KB cap (in git)
    user-preferences.md                ← Canonical entries
    project-mnemosyne.md
    tool-cursor.md
    person-alice.md
    topic-rust.md
    org-anthropic.md
    event-2026-04-30.md                ← Daily rollups (mixed sources)
    .tiers/                            ← L0/L1 cache (gitignored, lazy)
      {entry_id}.l0.md                 ← ~20 tokens, one sentence
      {entry_id}.l1.md                 ← ~200 tokens, structured overview
  sources/                             ← Source-private (gitignored)
    <name>/
      raw/                             ← Optional ring buffer per source
```

Seven prefixes are enforced for top-level memory files:
`user-`, `project-`, `tool-`, `topic-`, `person-`, `org-`, `event-`.
Anything else is rejected at write time with a clear error.

## File format

Every memory file is a UTF-8 markdown document with YAML frontmatter
followed by a sequence of entries.

```markdown
---
created: '2026-04-30'
description: User editor and indentation preferences
entry_count: 2
needs_compact: false
status: active
tags:
- editor
- indentation
updated: '2026-04-30'
---

## [2026-04-30T12:00] {id: 20260430-1200-a1b2c3} #editor #indentation
User prefers tabs in TypeScript, spaces in Python.

## [2026-04-30T15:30] {id: 20260430-1530-d4e5f6} #editor
<!-- supersedes: 20260430-1200-a1b2c3; reason: switched to spaces everywhere -->
~~User prefers tabs in TypeScript, spaces in Python.~~
User now prefers spaces everywhere.
```

### Frontmatter schema

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `created`     | ISO-8601 date | yes | First-write date. Never updated. |
| `updated`     | ISO-8601 date | yes | Bumped on each new entry. |
| `description` | string | yes (on create) | Short purpose statement (~1 sentence). |
| `entry_count` | int | yes | Maintained by writer; checked by `fsck`. |
| `tags`        | list[string] | yes | File-level tags. |
| `status`      | enum | yes | `active` \| `dormant` \| `archived`. |
| `needs_compact` | bool | yes | Set when index pruning has cycled this file. |

### Entry shape

Each entry is a level-2 markdown heading followed by body text:

```
## [<ISO-8601 timestamp>] {id: <YYYYMMDD-HHMM-xxxxxx>} #<tag1> #<tag2> ...
<body>
```

- The `id` is generated as `{timestamp}-{6-hex-suffix}` and is globally
  unique within a store.
- Tags are space-separated `#name` tokens after the id.
- The body extends to the next `## ` heading or end-of-file.
- Per-entry `source: ...` and `confidence: ...` annotations are stored
  in SQLite, not in the markdown body. They round-trip through
  `m.read()` and `m.search()` results.

### Supersede semantics

Superseding an entry **never deletes** it. The new entry carries an
HTML comment recording the predecessor; the old body is wrapped in
strikethrough markers (`~~ ... ~~`) so a human reader sees the
historical context inline.

```markdown
## [2026-04-30T15:30] {id: 20260430-1530-...} #editor
<!-- supersedes: 20260430-1200-...; reason: <free text> -->
~~Old body~~
New body.
```

The chain is followed back via `m.history.provenance(entry_id)` and
flattened into evidence by `m.history.why(query)`. See
[history.md](./history.md).

## What's in git vs gitignored

The git layer commits only the canonical layer + sidecars:

| Path | In git? | Reason |
| --- | --- | --- |
| `memory/*.md` | ✅ | Canonical entries. |
| `memory/.index.md` | ✅ | TOC; the agent's contract. |
| `.relations.json` | ✅ | Bidirectional graph; not auto-derivable. |
| `config.toml` | ✅ | Per-user preferences. |
| `index.db` | ❌ | Derived; rebuild via `m.reindex(from_markdown=True)`. |
| `memory/.tiers/` | ❌ | Lazy cache; regenerated on demand. |
| `sources/*/raw/` | ❌ | Source-private archives (may include screenshots). |

Default `.gitignore` template installed by `m.git.init()` codifies
this list.

Commits are prefixed `memory: add` / `memory: supersede` /
`memory: compact` / `memory: source` / `memory: batch`, plus the
standard `chore:` / `docs:` / `feat:` / `fix:` for project-level
changes. The prefix is enforced by `store/git.py`'s `commit()`.

## `m.fsck()` — five invariants

`mnemosyne fsck` validates that the derived layer matches the canonical
layer:

1. **Markdown ↔ FTS5 entry count** — every entry parsed from markdown
   has exactly one row in `entries` with the same id.
2. **`.index.md` ↔ files** — every line in `.index.md` resolves to a
   file in `memory/`, and every active file appears in `.index.md`
   (or is below the LRU cutoff).
3. **`.relations.json` ↔ SQLite** — the JSON sidecar matches the
   `relations` table.
4. **`.tiers/` orphans** — every `.tiers/{id}.l0.md` / `.l1.md` has a
   corresponding live entry id.
5. **Git cleanliness** — `git status` shows no uncommitted derived
   files (the `.gitignore` is doing its job).

`fsck` returns a structured `FsckReport` with explicit failure codes
and repair suggestions. CLI exit non-zero on any failure.

```bash
$ mnemosyne fsck
✓ entry-count parity (markdown vs FTS5)
✓ .index.md ↔ files
✓ .relations.json sidecar
✓ .tiers/ orphans
✓ git clean
```

## `m.export(target_dir)`

Copies the canonical layer to a target directory:

```python
m.export("./backup")
```

Includes: `memory/*.md`, `memory/.index.md`, `.relations.json`,
`.git/`. Excludes: `index.db`, `memory/.tiers/`, `sources/*/raw/`.

A backup tarball plus `mnemosyne reindex --from-markdown` on a
different machine = full restore with no canonical-layer data loss.

## `m.reindex(from_markdown=True)`

Drops `index.db` and `memory/.tiers/`, walks `memory/*.md`, parses
every entry, repopulates the FTS5 index, and lazy-regenerates tiers
on next read.

```bash
$ mnemosyne reindex
Walking 18 markdown files...
✓ Reindexed 127 entries in 0.4s
```

Use this:
- After importing files manually (e.g. another store's backup).
- After git pull on a shared store.
- When `m.fsck()` flags drift.

## `.index.md` — the agent's contract

`memory/.index.md` is the single file every agent reads on startup.
Its hard cap is **200 lines** OR **25 KB**, whichever is smaller. Past
that, LRU pruning by hotness drops the lowest-attention entries (their
markdown stays; only their index visibility goes).

This is what `m.context.bootstrap(budget_tokens=N)` consumes — the
agent's table of contents fits in the same prompt as everything else.

The `.index.md` is auto-synced on every `m.write()` and
`m.supersede()`; you should never edit it by hand. If it goes out of
sync (rare), `mnemosyne reindex` rebuilds it.

## Atomicity and concurrency

- File writes use `os.replace()` so a crash mid-write leaves either the
  old or new bytes — never partial.
- A per-process `threading.Lock` (`store/files.py`) guards multi-thread
  access. Multi-process access is **not** locked at the file level; SQLite
  WAL mode handles concurrent FTS5 access, but markdown writes from
  separate processes can race — last-write-wins. Single-user assumption
  is documented in [privacy.md](./privacy.md).
- `fts.connect()` serializes its setup pragmas at the Python level
  (per-path lock) so concurrent connect calls don't race during
  initialization.

## Configuration

```toml
[store]
# memory_dir = ""        # defaults to ~/.mnemosyne/memory
# db_path = ""           # defaults to ~/.mnemosyne/index.db
soft_limit_tokens = 20000
hard_limit_tokens = 50000
```

`soft_limit_tokens` is per-file; exceeding it sets `needs_compact=True`
in the file's frontmatter. `hard_limit_tokens` is the upper bound at
which compact runs unconditionally (the auto-compactor handles this).

## See also

- [retrieval.md](./retrieval.md) — how stored entries are surfaced.
- [history.md](./history.md) — supersede chains and time-travel.
- [sources.md](./sources.md) — non-manual signal sources writing into
  the same canonical layer.
- [privacy.md](./privacy.md) — what's local, what could leave.
