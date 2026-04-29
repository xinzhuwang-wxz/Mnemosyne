# Retrieval

Mnemosyne's retrieval layer answers `m.search(query, ...)`. It selects entries
from the index by combining keyword search (FTS5 BM25), vector similarity,
recency, an optional LLM judge, and structural escalation rules. This document
is the reference for choosing a strategy, plumbing predicates and budgets,
extending the system with custom strategies, and tuning the knobs.

For the storage and provenance layer, see [history.md](./history.md). For the
overall architecture, see [architecture.md](./architecture.md).

## Quick start

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()

# Default: agentic auto router (recommended)
results = m.search("dark mode preferences")

# Explicit strategy
results = m.search("dark mode", strategy="bm25", top_k=5)

# With a post-filter predicate
from mnemosyne.retrieval.predicates import SourceIs
results = m.search("dark mode", predicates=[SourceIs("manual")])

# Token-budgeted (results auto-fitted with L0/L1/L2 tiers)
results = m.search("project status", max_tokens=1500)

# Walk the relation graph
results = m.search("auth bug", expand_relations=2)
```

The CLI mirrors every flag:

```bash
mnemosyne search "dark mode" --strategy auto --top 10
mnemosyne search "dark mode" --source-filter manual
mnemosyne search "project status" --max-tokens 1500
mnemosyne search "auth bug" --expand-relations 2
```

## Strategy menu

`m.search(strategy=...)` accepts the following values. Default is `"auto"`.

| Strategy | What it does | When to use | Cost |
| --- | --- | --- | --- |
| `auto`   | Adaptive router. Picks an initial strategy from query shape, evaluates the result set, and escalates per a 3-signal table (zero / few / flat). | **Default.** Use whenever you don't have a strong reason to pick something else. | 1 – 3 underlying searches; LLM judge optional. |
| `bm25`   | FTS5 BM25 keyword search over the canonical markdown body. | Short keyword-shaped queries, name lookups, exact-match style retrieval. | One SQLite query. Fastest. |
| `hybrid` | BM25 + TF-IDF vector cosine + access-based hotness, weighted blend. | Natural-language queries where you want recall *and* topical similarity. | BM25 + vector + hotness, all in-process. |
| `vector` | Pure vector similarity (TF-IDF by default; sentence-transformers or OpenAI via extras). | Conceptual / paraphrased queries where keywords don't match. | Vector index scan. Only reachable via `HybridRetriever.search(strategy="vector")` directly — the `m.search` facade currently treats unknown strategies as `bm25` unless `expand_relations` or `max_tokens` forces the hybrid path. |
| `recent` | Chronological feed of latest entries (no relevance scoring beyond timestamp). | Temporal queries: "what did I capture today?", "latest meeting notes". | One SQLite query. |

`judge` is **not** a top-level strategy — it's an LLM-based re-ranker that the
auto router invokes as an escalation step (see "Auto router" below). To call
it directly, use `mnemosyne.retrieval.judge.select_relevant(...)`.

### What gets returned

`m.search(...)` returns `list[dict]`. Each dict has at minimum:

```
id          str        Memory entry ID
path        str        Logical path (e.g. "user-prefs.md")
content     str        Body, truncated to 200 chars at the facade boundary
rank        int        1-indexed position
source      str        e.g. "manual", "screen", "chat"
confidence  float      0.0 – 1.0
tier_used   str        "L0" | "L1" | "L2" — what tier was actually served
```

When auto runs, additional `metadata` is attached to the underlying
`RetrievalResult`. The dict-level facade collapses results to the list above;
to inspect router decisions, drop down to `HybridRetriever` directly or
read the metadata dict on the `RetrievalResult` (see "Inspecting auto" below).

## Auto router

The auto router (`mnemosyne.retrieval.agentic.search`) is a three-tier process:

1. **Pick** an initial strategy from the query shape.
2. **Evaluate** the result set against three structural signals.
3. **Escalate** per signal. Escalations are bounded and transparent — every
   step is recorded in `RetrievalResult.metadata`.

### Decision tree

```mermaid
flowchart TD
    Q[Query] --> P{Shape?}
    P -->|"matches /recent|today|yesterday|最近|刚/i"| RECENT[strategy = recent]
    P -->|"≤ 2 tokens"| BM25[strategy = bm25]
    P -->|"otherwise"| HYBRID[strategy = hybrid]

    RECENT --> R1[Run]
    BM25 --> R1
    HYBRID --> R1

    R1 --> E{Evaluate}
    E -->|"n == 0"| ZERO[zero: drop predicates → hybrid]
    E -->|"n &lt; 3"| FEW[few: expand_relations += 1]
    E -->|"s2/s1 ≥ ratio_threshold"| FLAT[flat: LLM judge re-rank]
    E -->|"otherwise"| OK[healthy: return]

    ZERO -->|still empty| FALLBACK[recent fallback]
    ZERO --> OK
    FEW -->|expansion helps| OK
    FEW -->|no improvement| OK
    FLAT -->|judge available| OK
    FLAT -->|judge unavailable| OK
```

Plain English:

1. If the query contains a temporal word (English or Chinese), use `recent`.
2. Else if the query is ≤ 2 tokens, use `bm25` (it's a name/keyword lookup).
3. Otherwise use `hybrid`.

Then evaluate:

- **zero** — no results. Re-run with `hybrid` and predicates dropped (often
  the predicates were too tight). If still empty, fall back to `recent`.
- **few** — fewer than 3 results. Run again with `expand_relations=1` (or
  +1 if the caller already passed a value). Accept the expanded set only if
  it strictly grew.
- **flat** — top-3 are too close in score: `|s2| / |s1| >= ratio_threshold`
  (default `0.83`). Try the LLM judge to re-rank them. If no LLM is
  configured, keep the original order.
- **healthy** — return as-is.

The auto router never recurses into itself: `_run` asserts `strategy != "auto"`
to make sure we don't loop.

### Inspecting auto's decisions

Every auto search records what it did. To see it, call the retrieval module
directly instead of the facade:

```python
from mnemosyne.retrieval import agentic
result = agentic.search(m, "dark mode preferences", top_k=5)

print(result.metadata)
# {
#   "initial_strategy": "hybrid",
#   "escalated": True,
#   "escalation_path": [
#     {"step": "expand_relations", "depth": 1, "reason": "few results"}
#   ],
#   "final_strategy": "hybrid+expand1",
#   "confidence": "few",
#   "total_latency_ms": 18.4,
# }
```

Fields:

- `initial_strategy` — what the shape-pick chose.
- `final_strategy` — what was actually used after escalations (e.g.
  `"hybrid+expand1"`, `"hybrid+broaden+recent"`, `"bm25+judge"`).
- `escalated` — `True` if any escalation step ran.
- `escalation_path` — ordered list of `{step, reason, ...}` records.
- `confidence` — one of `healthy` / `zero` / `few` / `flat`. The signal that
  triggered (or didn't trigger) escalation.
- `total_latency_ms` — wall time for the full router pass.

## Predicates

Predicates are post-retrieval filters — callables `(result_dict) -> bool`. They
compose naturally and don't require subclassing.

```python
from mnemosyne.retrieval.predicates import (
    SourceIs, PathContains, After, MinConfidence,
)

results = m.search(
    "auth bug",
    predicates=[
        SourceIs("manual"),
        After("2026-04-01"),
        MinConfidence(0.7),
    ],
)
```

Built-ins:

| Predicate | Keeps results where | Notes |
| --- | --- | --- |
| `SourceIs(value)`        | `result["source"] == value` | Exact match. |
| `PathContains(substr)`   | `substr in result["path"]`  | Case-sensitive. |
| `After(iso_date)`        | `result["timestamp"] > iso_date` | Lexicographic compare; ISO-8601 sorts correctly. |
| `MinConfidence(thresh)`  | `result["confidence"] >= thresh` | Defaults to `1.0` when absent. |

Custom predicates need only implement `__call__(self, result: dict) -> bool`.
The `Predicate` protocol is `runtime_checkable`, so a bare lambda works:

```python
results = m.search("notes", predicates=[lambda r: "draft" not in r["path"]])
```

Predicates run **after** retrieval, so they shrink — never grow — the result
set. The auto router's `zero` escalation drops predicates on the retry to
recover when the predicate stack was the cause of an empty result.

## Token-budgeted search (`max_tokens`)

Pass `max_tokens` and Mnemosyne packs as many results as possible into your
budget by greedily serving tiers (L1 ~200 tok overview → L0 ~20 tok abstract)
from the top of the result list down.

```python
results = m.search("project status", max_tokens=1500)

for r in results:
    print(r["tier_used"], r["path"])
# L1 sprint-2026-04.md
# L1 release-checklist.md
# L1 retro-2026-03.md
# L0 archived/team-roster.md
```

Algorithm (see `hybrid._budget_fill`):

1. Walk results in rank order, top first.
2. Try to fit each entry as L1. If the running total stays ≤ budget, keep
   it as L1.
3. Otherwise, try L0 for the same entry. If that fits, keep it as L0.
4. If neither fits, stop — drop this and all remaining entries.

Two consequences worth knowing:

- Budget mode never serves L2 bodies. If you need the full markdown, omit
  `max_tokens` (or call `m.context.expand(entry_id, tier="L2")` for specific
  entries).
- The fill is greedy from the top, so the highest-ranked entries get L1
  while lower-ranked entries fall back to L0 — exactly the opposite of
  truncating the tail.

Token counts are cached per `(entry_id, tier)` to keep the budget fill off
the hot path. `tier_used` is set on each result so callers know which body
they got.

CLI:

```bash
mnemosyne search "project status" --max-tokens 1500
# Shows an extra "Tier" column when --max-tokens > 0.
```

## Relation expansion (`expand_relations`)

Pass `expand_relations=N` to walk the typed relation graph N hops out from
each primary hit. Neighbors are appended after the primary results, with
their score multiplied by `relation_decay ** N` (default decay 0.7).

```python
results = m.search("auth middleware", expand_relations=2)
# Primary BM25/hybrid hits, then up-to-2-hop neighbors via m.relations.*
```

Behavior:

- Cycles are detected (BFS with a visited set).
- Already-returned IDs are not re-added.
- The decay base is `[retrieval] relation_decay` in your config.
- Empty relation graphs are a no-op (you just get the primary hits back).

The auto router will set `expand_relations` to `max(1, caller_value)` on the
`few` escalation — so callers who explicitly pass 0 still get one hop of
expansion when the result set was thin.

## Custom strategies

The strategy registry (`mnemosyne.retrieval.registry`) lets you add a
strategy without touching core code.

```python
from mnemosyne.retrieval.registry import register_strategy

@register_strategy("priority-mailbox")
class PriorityMailboxStrategy:
    """Surface entries tagged #urgent before everything else."""

    def search(self, m, query: str, *, top_k: int = 10):
        urgent = m.search(query, strategy="bm25", top_k=top_k,
                          predicates=[lambda r: "urgent" in r["path"]])
        rest   = m.search(query, strategy="hybrid", top_k=top_k)
        # Merge with urgent first, dedup by id.
        seen = {r["id"] for r in urgent}
        return urgent + [r for r in rest if r["id"] not in seen]
```

Inspect what's registered:

```python
from mnemosyne.retrieval.registry import list_strategies, get_strategy

list_strategies()        # ['auto', 'priority-mailbox', ...]
get_strategy("auto")     # <class AgenticAutoStrategy>
```

The registry stores classes; how a class is called is up to the consumer.
The built-in `auto` strategy uses the registry only as a marker — its
entry point is the module-level `agentic.search` function. If you want a
fully drop-in replacement strategy that the facade dispatches to
automatically, wire it into `Mnemosyne.search` (or wrap the facade), since
core's branch table currently special-cases `auto` and falls through to
`HybridRetriever` for the others.

The registry is intentionally minimal: it gives you a name, a class, and
discovery. Anything more elaborate (priorities, version negotiation,
dynamic loading) is out of scope.

## Configuration

All retrieval tuning lives under `[retrieval]` in `~/.mnemosyne/config.toml`
(or the file pointed to by `MNEMOSYNE_CONFIG`).

```toml
[retrieval]
default_top_k             = 10
strategy                  = "auto"   # bm25 | vector | hybrid | recent | auto
bm25_weight               = 0.4
vector_weight             = 0.3
hotness_weight            = 0.3
hotness_half_life_days    = 7.0
filter_superseded_default = true
embedding_backend         = "tfidf"  # tfidf | sentence-transformers | openai
embedding_model           = "all-MiniLM-L6-v2"
relation_decay            = 0.7

# Auto-router-specific knobs
auto_ratio_threshold      = 0.83     # s2/s1 >= this is "flat"
auto_max_escalations      = 2        # reserved; current code escalates ≤ once per signal
auto_budget_ms            = 200      # reserved; for future budget-aware termination
```

| Knob | Purpose |
| --- | --- |
| `default_top_k` | Default `top_k` when callers don't pass one. |
| `strategy` | Default strategy. Ships as `"auto"`. |
| `bm25_weight` / `vector_weight` / `hotness_weight` | Hybrid blend. Should sum to 1.0 but aren't normalized for you. |
| `hotness_half_life_days` | How fast access-frequency boost decays. |
| `filter_superseded_default` | Hide entries that have been superseded by newer ones. |
| `embedding_backend` | TF-IDF (zero-config), or `sentence-transformers` / `openai` via extras. |
| `embedding_model` | Model name for the chosen backend. Ignored for `tfidf`. |
| `relation_decay` | Per-hop score multiplier in `expand_relations`. |
| `auto_ratio_threshold` | "Flat" cutoff. Lower → more aggressive judge escalation. |
| `auto_max_escalations` | Reserved. The current implementation escalates at most once per signal. |
| `auto_budget_ms` | Reserved. Future: hard wall-clock budget for the auto router. |

Per-call overrides win over config:

```python
m.search("query", strategy="bm25", top_k=3)
```

## Eval baseline

The harness lives at `tests/retrieval_eval/` with 127 seed entries across 7
prefixes and 30 ground-truth queries. Run it with:

```bash
mnemosyne eval
# or
.venv/bin/python -m tests.retrieval_eval.bench
```

Latest baseline (v0.3-internal candidate):

| strategy           | recall@5 | MRR  | mean_ms |
| ------------------ | -------- | ---- | ------- |
| bm25               | 0.60     | 0.32 | 0.5     |
| hybrid             | 0.60     | 0.32 | 0.5     |
| recent             | 0.27     | 0.00 | 0.6     |
| auto (ratio=0.83)  | 0.60     | 0.32 | 2.0     |

Read this carefully: on this seed corpus, `auto` matches `bm25`/`hybrid` on
recall and MRR while spending a few extra milliseconds on the evaluate-and-
escalate pass. The win is **not** that auto beats hybrid on a clean
benchmark; the win is that auto gracefully handles the long tail —
zero-result queries, sparse predicates, near-tied top results — that a
fixed strategy doesn't. The bench corpus is too clean to surface that
behavior; see `examples/forensics_demo.py` for a worked example where
escalation matters.

The bench also runs an A/B ratio sweep (`auto_ratio_threshold ∈ {0.75, 0.83,
0.90}`) to make threshold sensitivity visible.

## When to override the default

Stay on `auto` unless one of these applies:

- **You are profiling.** Auto adds an evaluate pass and may run a second
  retrieval. For tight benchmarks, force `bm25` or `hybrid`.
- **You are inside the auto path.** Custom strategies that call
  `m.search(...)` should pass an explicit non-`auto` strategy so the router
  doesn't recurse through your code.
- **You only want chronological order.** `recent` skips relevance scoring
  entirely; auto's temporal-word detection is heuristic and won't catch
  every case.
- **You're certain the query is keyword-shaped and want max speed.** `bm25`
  is one SQLite query; auto is at least one with an evaluation step.

## Troubleshooting

**"All my results are L0/L1 — where did the bodies go?"**
You passed `max_tokens` and the budget is too tight. Either raise the
budget or call `m.context.expand(entry_id, tier="L2")` for the entries you
want full bodies on.

**"I expected the LLM judge to run but it didn't."**
Judge requires a configured default model (`config.models["default"].model`
non-empty) *and* a flat top-3 (the `flat` evaluation signal). Lower
`auto_ratio_threshold` to make `flat` trigger more often, or check that
your `[models.default]` block actually has a `model` set.

**"I added a custom strategy with `@register_strategy(...)` but `m.search`
ignores it."** The facade's strategy branch table only knows about
`auto`/`bm25`/`hybrid`/`recent`/`vector`. The registry is for discovery and
for use by your own dispatch code — to make a registered strategy
callable from `m.search`, either extend the facade or call your strategy
class directly.

**"Why does `auto` sometimes return more than `top_k` results?"**
The `few`-signal escalation appends relation neighbors. The expanded list
can exceed the original `top_k` count by design — the goal is to surface
context the caller wouldn't have asked for explicitly. Re-slice client-side
if you need a strict cap.

## See also

- [history.md](./history.md) — provenance, time-travel, and `m.history.*`.
- [architecture.md](./architecture.md) — overall system layout.
- `examples/forensics_demo.py` — escalation in action.
- `examples/bootstrap_pattern.py` — `m.context.bootstrap()` in an agent loop.
- `tests/retrieval_eval/bench.py` — eval harness implementation.
