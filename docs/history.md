# History — provenance and time-travel

Mnemosyne treats every entry as part of a chain of decisions. When you
`supersede(...)` an old entry, the new one carries a `superseded_by`
pointer; when you derive an entry from another, the relations graph
records `derived_from` / `references`. Together with git, that's enough
to answer three forensic questions:

- `m.history.why(query)` — *why is this in memory?*
- `m.history.as_of(date)` — *what did memory look like on that day?*
- `m.history.provenance(entry_id)` — *how was this entry built?*

This document covers each, with example transcripts. For retrieval (which
runs over the *current* state of memory), see [retrieval.md](./retrieval.md).

## When you'd use this

- A teammate asks "where did the dark-mode preference come from?" — `why`.
- You're debugging an agent that gave a stale answer — `as_of` to a few
  days ago, regrep, see what it would have read.
- You want to know which screen-capture extracted the entry that's now
  driving a decision — `provenance` walks the chain back to the original
  source.

The cost: every entry written via `m.write` / `m.supersede` is committed
to a git repo under `~/.mnemosyne/memory/`. That repo is the audit trail.

## `m.history.why(query, top_k=3)`

Returns up to `top_k` `EvidenceLink` records — for each top FTS5 hit, the
walk back through the supersede chain to the original write.

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()

# Seed: a preference that changed twice over time.
e1 = m.write("user-prefs.md", "User prefers tabs.", description="prefs")
e2 = m.supersede("user-prefs.md", e1, "User prefers spaces.")
e3 = m.supersede("user-prefs.md", e2, "User prefers spaces — confirmed in 1:1.")

links = m.history.why("indentation preference")
for link in links:
    print(f"matched : {link.matched_entry.body[:60]}")
    print(f"original: {link.original_source_entry.body[:60]}")
    print(f"chain   : {len(link.evidence_chain)} predecessors")
    print()
```

Output:

```
matched : User prefers spaces — confirmed in 1:1.
original: User prefers tabs.
chain   : 2 predecessors
```

Fields on each `EvidenceLink`:

| Field | Type | Meaning |
| --- | --- | --- |
| `matched_entry`         | `ProvenanceEntry` | The entry that matched the query. Always the *current* one (because FTS5 only indexes the latest in a supersede chain). |
| `evidence_chain`        | `list[ProvenanceEntry]` | Predecessors in supersede order, oldest last. |
| `original_source_entry` | `ProvenanceEntry` | The bottom of the chain — the original write. |
| `confidence`            | `float` | Carried from `matched_entry.confidence`. |

`why` is a convenience wrapper around `provenance` plus a BM25 search;
both pieces are exposed if you want a different query strategy.

## `m.history.as_of(date_iso, allow_degraded=False)`

Returns a `MemorySnapshot` of the markdown files at the requested date.
Strict mode (default) uses git: it finds the latest commit at-or-before
the date and reconstructs the markdown bodies from blob contents.

```python
snap = m.history.as_of("2026-04-15")
print(f"git sha   : {snap.sha}")
print(f"degraded  : {snap.degraded}")
print(f"file count: {len(snap.files)}")

# Grep the snapshot
matches = snap.grep("dark mode")
for path in matches:
    print(path)
```

Output (example):

```
git sha   : f3a91c2e1d8b...
degraded  : False
file count: 18
memory/user-prefs.md
memory/ui-decisions.md
```

`MemorySnapshot.files` is a `dict[path -> markdown_content]` — the full
text of every memory file as it existed at `sha`. `grep(query)` returns
paths whose content matches (case-insensitive substring).

### Strict vs. degraded

| Mode | Behavior | When you'd want it |
| --- | --- | --- |
| Strict (default) | Looks up the git commit at-or-before `date_iso`. Raises `GitNotAvailable` if no git or no commit before that date. | Audit / forensics where you need exact historical bytes. |
| Degraded (`allow_degraded=True`) | Falls back to filtering current FTS5 entries by `timestamp <= date_iso`. | Quick what-if exploration; or when git was disabled / pruned. |

```python
from mnemosyne.errors import GitNotAvailable

try:
    snap = m.history.as_of("1999-01-01")
except GitNotAvailable:
    snap = m.history.as_of("1999-01-01", allow_degraded=True)
    assert snap.degraded is True
    assert snap.sha is None
```

Caveats for degraded mode:

- Only entries still present in the current store are visible. Anything
  removed by `compact` or `m.delete` is gone.
- The snapshot is reconstructed from per-entry timestamps, so the file
  ordering is approximate.
- `degraded=True` is set on the returned snapshot — check it if you
  branch on the result.

### Git is the source of truth

`as_of` works because `Mnemosyne()` auto-inits a git repo at
`~/.mnemosyne/memory/` and commits on writes (per the `[git]` section of
your config). If you've disabled auto-init or skipped commits, strict
mode will tell you so:

```python
m.history.as_of("2026-04-15")
# GitNotAvailable: git unavailable; pass allow_degraded=True for timestamp-filter fallback
```

To see what commits the strict resolver is considering:

```bash
mnemosyne log --limit 20
# or directly
git -C ~/.mnemosyne/memory log --oneline -20
```

## `m.history.provenance(entry_id, max_depth=5)`

Returns a `ProvenanceTree` rooted at the entry. The tree captures three
kinds of history:

- **`supersedes_chain`** — flat list of predecessors, walked back via
  `superseded_by` pointers in markdown frontmatter.
- **`derived_from`** — sub-trees for each entry the root was derived from
  (recursive walk via the relation graph, capped at `max_depth`).
- **`references`** — sub-trees for each `references` relation.

```python
tree = m.history.provenance(e3)

print(f"entry  : {tree.entry.body[:60]}")
print(f"chain  :")
for i, pred in enumerate(tree.supersedes_chain, 1):
    print(f"  {i}. [{pred.timestamp[:10]}] {pred.body[:60]}")
print(f"derived from {len(tree.derived_from)} entries")
print(f"references   {len(tree.references)} entries")
```

Output:

```
entry  : User prefers spaces — confirmed in 1:1.
chain  :
  1. [2026-04-12] User prefers spaces.
  2. [2026-04-01] User prefers tabs.
derived from 0 entries
references   0 entries
```

### Recursion safety

`_build_tree` uses a `seen` set — cycles in the relation graph short-
circuit to a placeholder entry with body `"(cycle/depth-cap)"`. Hitting
`max_depth` produces the same placeholder. Look for that string if your
tree is unexpectedly shallow.

### Path resolution

`ProvenanceEntry.path` is the **filename** (e.g. `"user-prefs.md"`), not
a full filesystem path. To open the actual file, prefix with your
configured memory directory:

```python
from mnemosyne import paths
full = paths.memory_dir() / tree.entry.path
```

## CLI mirrors

Every history method has a CLI surface:

```bash
mnemosyne why "indentation preference"
mnemosyne as-of 2026-04-15
mnemosyne as-of 2026-04-15 --allow-degraded
# provenance is exposed via the MCP `why` tool; CLI access via Python.
```

## MCP

Agents calling Mnemosyne over MCP get a single `why` tool that wraps
the same logic:

```jsonc
// MCP tool call
{"name": "why", "arguments": {"query": "indentation preference", "top_k": 3}}
// → returns evidence chains as JSON
```

`as_of` and `provenance` are not yet exposed as MCP tools; they're
available via the Python API only. (Tracked for v0.4 — the data model
already supports it; we just haven't picked a JSON shape we like.)

## How this composes with retrieval

`history.*` reads existing state — it never writes. You can stack it on
top of any retrieval result:

```python
results = m.search("auth bug", strategy="auto")
for r in results[:3]:
    tree = m.history.provenance(r["id"])
    if tree.supersedes_chain:
        print(f"{r['path']}: {len(tree.supersedes_chain)} predecessors")
```

A common pattern: after the auto router picks a result, walk
`provenance` to surface the original source entry. That's what
`examples/forensics_demo.py` demonstrates end-to-end.

## See also

- [retrieval.md](./retrieval.md) — how the search side picks results.
- [architecture.md](./architecture.md) — overall system layout.
- `examples/forensics_demo.py` — `why` and `as_of` in action.
- `src/mnemosyne/provenance.py` — the implementation.
