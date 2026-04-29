# Migration

How to port an existing memory store into Mnemosyne. Two paths ship
with the public release:

- **From OpenChronicle** — first-class; OC and Mnemosyne share the
  markdown format, so it's mostly file-level.
- **From Hermes** — landed in v1.0; parses Hermes's `memory.json`
  dotted-key namespace and applies a heuristic 7-prefix remap.

Other systems (Mem0, Letta, MemGPT) are tracked as "contributions
welcome" with the data shapes documented below.

## OpenChronicle

OC stores memories the same way Mnemosyne does — markdown files in
`memory/` with the same frontmatter shape and the same 7-prefix file
naming. The migration is "copy the canonical files, rebuild the
derived layer."

### Steps

```bash
# 1. Inspect first
mnemosyne migrate from-openchronicle ~/.openchronicle --dry-run
# Lists the files that would be copied / skipped.

# 2. Run for real
mnemosyne migrate from-openchronicle ~/.openchronicle
# Copies memory/*.md (skip existing, validate prefix, ignore index.md),
# copies .relations.json sidecar if absent, then m.reindex.

# 3. Verify
mnemosyne fsck
mnemosyne search "<something you remember writing on the OC side>"
```

### What's carried over

- All `memory/*.md` files with valid 7-prefix names.
- `.relations.json` sidecar (only if Mnemosyne doesn't already have one).
- File frontmatter, entry headings, supersede chains — preserved verbatim.

### What's NOT carried over

| Path | Why skipped |
| --- | --- |
| `index.db` | Derived; rebuilt from markdown via `m.reindex(from_markdown=True)`. |
| `capture-buffer/` | OC's screen-capture ring buffer; not part of the canonical store. |
| `logs/` | Operational logs, not memory. |
| `index.md` | Mnemosyne regenerates `.index.md` from current store state. |
| Files with non-7-prefix names | Logged as `skipped_invalid_prefix` in the report; user decides whether to rename and retry. |

### Idempotency

Re-running the migration on the same target is safe. Existing files
are reported under `skipped_exists` and never overwritten — if you
want to *replace* an entry, use `m.supersede(...)` directly after the
initial migration.

### When to use

- You're moving from OC to Mnemosyne wholesale.
- You want to consolidate two stores (run the migration in dry-run,
  cherry-pick files, copy by hand if needed).
- You're testing Mnemosyne against your existing data without
  abandoning OC yet — point Mnemosyne at a fresh `MNEMOSYNE_ROOT`,
  migrate, and run them in parallel.

### Limitations

- The current relation sidecar copy assumes both stores use the same
  `.relations.json` format. If you've heavily customized OC's, audit
  before copying.
- OC's `capture-buffer/` is intentionally dropped. To re-enable screen
  capture on the Mnemosyne side, install `mnemosyne-source-mac` and
  run `mnemosyne screen --watch`.

## Hermes

Hermes stores memories in a single `memory.json` with a dotted-key
namespace:

```json
{
  "user.preferences": [
    "User prefers tabs in TS, spaces in Python",
    "User uses dark mode"
  ],
  "project.alpha.decisions": [
    "Switching to Postgres for JSONB"
  ],
  "person.alice": [
    "Alice is the data lead"
  ]
}
```

### Steps

```bash
mnemosyne migrate from-hermes ~/.hermes --dry-run
mnemosyne migrate from-hermes ~/.hermes
mnemosyne fsck
```

### Heuristic 7-prefix remap

Mnemosyne's 7 prefixes are `user-`, `project-`, `tool-`, `topic-`,
`person-`, `org-`, `event-`. The Hermes migrator applies these rules
in order:

1. If the dotted key starts with one of the 7 names, use that prefix.
2. If the key matches a date pattern (`YYYY-MM-DD`), use `event-`.
3. If the key contains `team` / known org names, use `org-`.
4. If the key contains a single capitalized noun, use `person-`.
5. Default fallback: `topic-`.

The remapped filename is `<prefix>-<slug>.md` where the slug is the
dotted key with dots replaced by hyphens. So
`project.alpha.decisions` → `project-alpha-decisions.md`.

### What's carried over

- One `m.write(...)` call per list item in `memory.json`.
- Each entry tagged with `source="hermes"` so the original source is
  traceable via `m.history.why(...)`.
- Hermes's metadata (timestamps if present) is best-effort; missing
  timestamps default to migration-time.

### Limitations

- Hermes's flat structure has no native supersede chain. The migrator
  treats every list item as a fresh `append`. Re-running the migration
  *will* duplicate entries unless you point at a fresh store.
- Heuristic remap is exactly that — heuristic. Spot-check the output
  of `--dry-run` before committing.

## Other systems (contributions welcome)

These ship neither parser nor CLI command in v1.0; the data shapes
are documented so contributors can implement the migrators.

### Mem0

Mem0 stores memories as vector-indexed JSON records via its REST API
or its embedded modes (Qdrant / Chroma backends). Migration would:

1. Export Mem0 memories via its `client.get_all()` API.
2. Map Mem0's `user_id` / `agent_id` / `metadata` to Mnemosyne's
   tags + source field.
3. Apply the same 7-prefix heuristic as Hermes.
4. `m.write(...)` each one.

Contribution shape: a `src/mnemosyne/migrate/mem0.py` module + CLI
sub-command + fixture + tests.

### Letta (formerly MemGPT)

Letta stores agent state in a Postgres / SQLite backend with
distinct `core_memory_blocks`, `archival_memory`, and `recall_memory`
tables. Migration would:

1. Read `core_memory_blocks` → Mnemosyne `user-*.md` (the active
   identity / system blocks).
2. Read `archival_memory` → Mnemosyne `topic-*.md` (long-term knowledge).
3. Read `recall_memory` → Mnemosyne `event-*.md` daily rollups
   (interaction logs).

Contribution shape: same as Mem0, plus an SQLAlchemy session for the
read-side queries.

### MemGPT (legacy)

Pre-Letta MemGPT format. Same approach as Letta but reading from
JSON files rather than a database backend.

## Roundtripping

After migration, the canonical layer (markdown) is the source of truth.
You can:

- Run `m.export(target_dir)` to produce a portable backup that works
  on another machine.
- Commit `memory/`, `.relations.json`, and `.index.md` into a separate
  git repo to share state across teammates.
- Re-import via another `mnemosyne migrate from-...` if you ever go
  back the other way (write the reverse migrator if it doesn't exist).

The only thing that *doesn't* roundtrip is per-entry source-private
raw archives (e.g. screenshot bytes from `mnemosyne-source-mac`);
those are intentionally local-only.

## Troubleshooting

**"OpenChronicle root missing memory/ dir."**
The `--root` you passed isn't an OC root. OC layouts have
`memory/`, `config.toml`, and `index.db` at the top level. Inspect
with `ls -la <path>` and try again.

**"file 'X' must start with one of <prefixes>"**
The source store has files with non-conforming names. The migrator
skips them with a warning. Either:
1. Rename them on the source side and re-run, or
2. Manually `m.write(...)` the content with a valid prefix after
   the migration finishes.

**"Search returns nothing after migration."**
Run `mnemosyne fsck`. If the SQLite index didn't rebuild, run
`mnemosyne reindex --from-markdown` explicitly.

**"My screenshots from OC didn't come through."**
That's intentional — `capture-buffer/` is excluded. Re-enable screen
capture on the Mnemosyne side by installing `mnemosyne-source-mac`
and running `mnemosyne screen --watch`.

## See also

- [storage.md](./storage.md) — what the canonical layer looks like
  post-migration.
- [sources.md](./sources.md) — how to re-attach signal sources after
  migrating.
- `src/mnemosyne/migrate/openchronicle.py` — OC migrator implementation.
- `src/mnemosyne/migrate/hermes.py` — Hermes migrator (v1.0+).
