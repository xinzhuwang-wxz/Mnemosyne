# Eval Harness

Mnemosyne ships a small eval harness so retrieval changes are evaluated
against a fixed corpus rather than vibes. The harness lives at
`tests/retrieval_eval/` and is invoked via:

```bash
mnemosyne eval
# or directly
.venv/bin/python -m tests.retrieval_eval.bench
```

This doc covers what the harness measures, the corpus layout, the
metrics, and how to add new queries or strategies.

## What it measures

Three numbers per strategy:

| Metric | Meaning |
| --- | --- |
| `recall@K` | Fraction of queries where ≥1 expected entry appears in top-K. |
| `MRR` | Mean reciprocal rank of the first relevant hit (or 0 if missed). |
| `mean_ms` | Mean wall-clock latency per query, milliseconds. |

`K` defaults to 5 (`--top-k 5`). Higher K = more forgiving recall;
lower K = stricter precision-leaning view.

## Corpus

```
tests/retrieval_eval/
  fixtures/
    seed_memories.md     ← 127 entries across 7 prefixes
    seed_relations.json  ← typed relations between selected entries
  queries/
    queries.jsonl        ← 30 queries with expected entry ids
  bench.py               ← runner
  conftest.py            ← seed_store fixture
```

The 127 entries cover all 7 prefixes (`user-`, `project-`, etc.)
with intentional supersede chains and relation links so the harness
exercises the full retrieval surface.

The 30 queries are hand-curated to span:
- Short keyword lookups (`"dark mode"`)
- Multi-word natural-language (`"how do I configure database"`)
- Temporal hints (`"latest meeting notes"`)
- Filter-shaped queries (`"author:alice"`-style)
- Adversarial near-misses (queries with no good answer)

## Running

```bash
# Default — bm25, hybrid, recent
mnemosyne eval

# Add auto strategy
mnemosyne eval --strategies bm25,hybrid,recent,auto

# A/B sweep on auto's flat-detection threshold
mnemosyne eval --strategies bm25,hybrid,recent,auto-ab
# Expands to: auto:0.7, auto:0.83, auto:0.9
```

Output is a fixed-width table:

```
strategy                    recall@K      MRR    mean_ms     n
------------------------------------------------------------
bm25                            0.60     0.32        0.5    30
hybrid                          0.60     0.32        0.5    30
recent                          0.27     0.00        0.6    30
auto(ratio=0.83)                0.60     0.32        2.0    30
```

## Interpreting results

**Recall@5 ≈ 0.60 on this corpus.** That's the absolute number of
hand-curated queries where the eval expects an entry; 60% find it in
top-5. Higher would mean a more forgiving query set (and less signal);
lower would mean stricter or more ambiguous queries.

**MRR ≈ 0.32.** When we hit, we typically hit at rank 2-3, not rank 1.
This is realistic for a small corpus where multiple entries share
keywords; rank 1 isn't always the "right" one even if both are
acceptable.

**`recent` recall is intentionally low (~0.27).** `recent` ignores
relevance entirely — it's the temporal feed. The harness includes it
as a sanity check: a strategy *worse* than `recent` is broken.

**`auto` matches `bm25`/`hybrid` on this corpus.** That's expected: the
clean fixture corpus doesn't trigger many escalations (zero results,
near-tied tops). Auto's win is on the long tail — see the
`forensics_demo.py` for a worked example.

**Latency: BM25 is sub-millisecond; auto is ~2ms.** Auto adds an
evaluate pass + sometimes a second retrieval. For tight benchmarks
where latency matters, force a fixed strategy.

## Contributing queries

Add to `tests/retrieval_eval/queries/queries.jsonl`. One query per line:

```json
{"id": "q31", "query": "how do we deploy", "expected": ["entry_id_1", "entry_id_2"]}
```

Fields:
- `id` — unique query id (e.g. `"q31"`).
- `query` — the natural-language query string.
- `expected` — list of entry ids that should appear in top-K. Order
  doesn't matter for `recall@K`; it does matter for MRR (first hit's
  rank wins).

Pull request guidelines:
- Add 1-5 queries per PR; each should target a specific behavior the
  current corpus doesn't exercise.
- Cite which strategy you'd expect to do well/badly. Eval failures are
  often more informative than passes.
- Keep the corpus stable — adding new entries means re-baselining.

## Adding a strategy

If you've registered a custom strategy via the
`@register_strategy("name")` decorator (see
[retrieval.md](./retrieval.md)), pass it through the harness:

```bash
mnemosyne eval --strategies bm25,my-custom-strategy
```

The bench dispatches to the strategy via the registry — no further
wiring needed.

## A/B sweeps

For knob tuning (the `auto` ratio threshold is the canonical example):

```bash
mnemosyne eval --strategies auto-ab
```

`auto-ab` is a special pseudo-strategy that the bench expands into a
sweep. Add new sweeps in `bench.py`'s `main()` if you need
parameterized strategy variants.

## Seed corpus regeneration

If you modify `seed_memories.md` (e.g. fix a typo), no further work
is needed — the bench re-seeds a fresh store on every run via
`tests/retrieval_eval/conftest.py`.

If you change the *number* of entries or the *shape* of queries, the
baseline numbers in the README and `docs/retrieval.md` need updating.
Run the eval, paste the new numbers in.

## CI integration

The GitHub Actions `eval` job runs the bench on every push and posts a
diff comment when results regress beyond a threshold. See
`.github/workflows/ci.yml`. The threshold is intentionally loose
(±5% on `recall@K`) — the corpus is small enough that micro-variations
are noise.

## Limitations

The bench is **not** a full evaluation framework:

- It uses a single synthetic corpus; real-world distributions will
  differ.
- It doesn't measure user satisfaction, only retrieval correctness.
- It treats recall@K as binary; partial-credit metrics
  (NDCG, ERR) are out of scope until the corpus grows.
- Latency is measured locally; remote / hosted backends will skew
  significantly.

When the public release lands and external corpora become available
(MTEB, BEIR domain subsets), the harness can absorb them. For now, the
seed corpus is the canonical benchmark — use it as a regression gate
during development.

## See also

- [retrieval.md](./retrieval.md) — how the strategies under test
  actually work.
- `tests/retrieval_eval/bench.py` — implementation.
- `tests/retrieval_eval/queries/queries.jsonl` — query corpus.
- `tests/retrieval_eval/fixtures/seed_memories.md` — entry corpus.
