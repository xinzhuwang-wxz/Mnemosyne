# Roadmap

What's deferred to post-v1.0, with explicit "when to revisit" triggers
so the backlog doesn't become a black hole.

This is not a promise schedule. v1.0 is the public stable release;
post-v1.0 work happens when the trigger conditions fire (real-user
feedback, dogfood limits hit, ecosystem pressure).

For shipped milestones see [CHANGELOG](https://github.com/<your-github-username>/mnemosyne/blob/main/CHANGELOG.md). For the
specific design decisions behind each item, see the v1.0 design spec
at `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md`.

---

## Agent-native primitives (7 deferred)

### 1. Reflection loop

**What:** an LLM self-audit pass that reads `.index.md` + recent
entries and surfaces stale, conflicting, or low-confidence memories
for human review.

**Why deferred:** the core retrieval / supersede / fsck stack already
covers the high-leverage failure modes. Reflection would add LLM cost
and a UX surface (review queue) that needs proof of demand first.

**Revisit when:** a dogfooded store reaches ≥1000 entries and we observe
agents giving stale answers despite valid newer entries existing.

### 2. Memory contract testing

**What:** `.test.md` files alongside `.md` ones; `mnemosyne test`
asserts retrieval expectations ("query X must surface entry Y in
top-3"). Like unit tests but for memory.

**Why deferred:** the eval harness covers the "did the store work for
the corpus" question. Per-store contract tests would help only when
multiple agents share a store and need shared expectations.

**Revisit when:** ≥2 agents are confirmed to share a single store in
production usage.

### 3. Hooks system

**What:** `pre_write` / `post_search` / `on_supersede` hooks for
extension. Like git hooks but for memory operations.

**Why deferred:** the Source protocol already gives community
implementers a clean extension surface for the write side. Read-side
extension via `register_strategy` covers retrieval. Hooks would add
ordering / failure-mode complexity for unclear gain.

**Revisit when:** ≥3 community sources or strategies request the same
extension point.

### 4. Pre-warm / working set

**What:** task-aware memory preloading. The agent declares "I'm
working on X" and Mnemosyne pre-fetches and tier-warms the relevant
entries.

**Why deferred:** the auto router + token-budget search already adapt
to the query at hand. Pre-warming would help only with very large
stores where retrieval latency dominates.

**Revisit when:** mean retrieval latency on real stores exceeds 100ms.

### 5. Multi-agent provenance

**What:** `agent_id` field on entries; per-agent retrieval weighting;
"who wrote this" audit trail.

**Why deferred:** v1.0 is single-user; the markdown layer doesn't
attribute writes. Adding `agent_id` is a schema change with
non-trivial migration implications.

**Revisit when:** ≥1 production deployment with ≥3 distinct agents
writing to the same store.

### 6. Adaptive memory organization

**What:** A-Mem (2024) style: the extractor's 7-prefix taxonomy
evolves based on usage patterns. New prefixes can be added; existing
prefixes can split / merge.

**Why deferred:** 7 prefixes are working for the dogfood case. Schema
evolution would need user controls (preview / approve / rollback) that
are a substantial UX investment.

**Revisit when:** the extractor produces ≥10% miscategorized entries
on a real corpus over a 30-day window.

### 7. Reflection trees + importance scoring

**What:** Stanford Generative Agents-style reflection: nightly the
LLM produces "reflections" (synthesized higher-level memories) and
scores entries by importance. Used by `compact` to prioritize.

**Why deferred:** `compact` works on a coarser signal today (token
budget + recency). Importance scoring would unlock smarter compaction
at the cost of a nightly LLM pass.

**Revisit when:** real-corpus compaction reduces ≤50% of file size on
files that *should* compact more aggressively.

---

## Complex retrieval dimensions (9 deferred)

These are query patterns the v1.0 retrieval stack doesn't cover.

### 1. Multi-modal queries

Image / audio / structured-data input as the query, not just text.
Requires embedding the modality and a cross-modal index.

**Revisit when:** at least one Source ships with non-text payload
(e.g. a future browser source capturing screenshots that warrant
search).

### 2. Conversational context awareness (deep)

The current `SearchContext.conversation_history` field is a
placeholder. Deep awareness means the retrieval understands the agent
has just been talking about X and shifts results accordingly.

**Revisit when:** dogfood agents report retrieving "obviously off-topic"
entries because the query was ambiguous in isolation.

### 3. Compositional / multi-hop joins

"Find entries about X that also reference Y." Requires either a
relational query language or graph-aware retrieval beyond
`expand_relations`.

**Revisit when:** a user asks the same composite query 3 times in a
month.

### 4. Cross-source verification

"Did the screen-captured 'decision' match the chat-captured one?"
Requires a Source-aware reconcile pass.

**Revisit when:** ≥2 sources are commonly active simultaneously and
divergence is observed.

### 5. Hypothetical / counterfactual

"What would I have remembered if X happened?" Requires the as_of
machinery + simulation hooks.

**Revisit when:** an audit / forensics use case requires it. Currently
`history.as_of` covers the historical-state question; counterfactual
adds simulation, which is a research problem.

### 6. Comparative ("find conflicts")

"Show me cases where memory A and memory B disagree." Heuristic
overlap detection + LLM disambiguation.

**Revisit when:** ≥1 user reports conflicting entries causing agent
confusion.

### 7. Stream / subscription queries

"Notify me when an entry matching X is written." Pub-sub on the write
side, integrated with `m.sources.health()`.

**Revisit when:** an agent wants to react to memory writes (e.g. an
auto-compactor variant that runs only on specific patterns).

### 8. Negation / exclusion

"Find entries about X that don't mention Y." FTS5 supports `NOT`
syntactically; the auto router doesn't currently leverage it.

**Revisit when:** the eval harness gets a negation-shaped query that
fails consistently.

### 9. Privacy-aware filtering

"Only return entries the current agent has visibility into."
Requires per-entry `visibility` fields (currently a SearchContext
placeholder) + access-control plumbing.

**Revisit when:** multi-agent provenance lands (item #5 above) and
the deployment requires segregation.

---

## Newly identified borrowable sources

Tracked but not adopted; revisit when the trigger conditions for the
items above naturally pull them in.

- **MemGPT / Letta** — working memory vs archival tiering. Could
  inform a future tier above L2 ("L3" persistent agent core).
- **Stanford Generative Agents** — reflection tree + importance
  scoring (item #7 above).
- **Cognee / GraphRAG** — knowledge-graph + memory hybrid retrieval.
  Relevant if the relation graph (`expand_relations`) outgrows simple
  decay-weighted neighbors.
- **A-Mem (2024)** — adaptive taxonomy (item #6 above).
- **Claude Code Skills / Hooks protocol** — hook timing, skill
  metadata (item #3 above).

---

## Open infrastructure questions

These came up in the v1.0 design spec and are still open:

| Question | Current state | When it becomes load-bearing |
| --- | --- | --- |
| **PyPI name availability** | `mnemosyne` may be taken. Fallbacks: `mnemosyne-memory`, `mnemosyne-ai`, `mnemo`. | Before v1.0 publishing — must resolve. |
| **Cross-process concurrency** | Single-process safe; multi-process is last-write-wins on the markdown layer. | When multiple agents on one machine share a store. Add `fcntl.flock` then. |
| **Config schema versioning** | No `config_version` field today; silent acceptance of unknown sections. | When v1.x adds breaking config changes. |
| **Subprocess isolation between sources** | In-process; one crash takes down the daemon (mitigated by backoff + max-failure disable). | When a Source's stability becomes a real-world concern (community Source ships unstable). |
| **`as_of` performance with deep git history** | Acceptable for forensics; reads every blob. | When deep-history `as_of` exceeds 1s on real corpora. |
| **Cross-source dedup window** | 1 hour default. | When dogfood with ≥2 active sources reveals duplicates. |

---

## Contributing to the roadmap

The roadmap isn't a wishlist — every item has a trigger condition.
If you want something prioritized:

1. **File an issue** describing the use case + which trigger fired.
2. **Reference the roadmap item** (e.g. "this is roadmap item §1
   reflection loop") so the scope is unambiguous.
3. **Document workarounds** you've already tried — that's the cheapest
   way to discover whether existing primitives are adequate.

PRs that implement deferred items are welcome but must include:
- The trigger condition that fired (with evidence).
- Tests that exercise the new behavior.
- Updates to this `docs/roadmap.md` moving the item to "shipped" or
  removing it.

## See also

- [CHANGELOG](https://github.com/<your-github-username>/mnemosyne/blob/main/CHANGELOG.md) — what's already shipped.
- v1.0 design spec — the original rationale for each deferral.
