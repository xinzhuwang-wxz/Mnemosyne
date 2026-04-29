"""Eval harness — run retrieval strategies on the seed corpus.

Usage:
    .venv/bin/python -m tests.retrieval_eval.bench --strategies bm25,hybrid

This module reads the seed corpus from ``tests/retrieval_eval/fixtures/`` and the
ground-truth queries from ``tests/retrieval_eval/queries/queries.jsonl``.  When
invoked as a script, it provisions a fresh temp store, seeds it from the
fixtures, and runs the requested strategies over the queries — printing
recall@K / MRR / mean latency.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

FIXTURE_DIR = Path(__file__).parent / "fixtures"
QUERIES_PATH = Path(__file__).parent / "queries" / "queries.jsonl"


@dataclass
class StrategyResult:
    strategy: str
    recall_at_k: float
    mrr: float
    mean_latency_ms: float
    n_queries: int


def _seed_store(store_dir: Path):
    """Provision a fresh Mnemosyne store from the eval fixtures."""
    os.environ["MNEMOSYNE_ROOT"] = str(store_dir)
    from mnemosyne import Mnemosyne
    from mnemosyne.paths import memory_dir

    m = Mnemosyne()
    md = memory_dir()
    md.mkdir(parents=True, exist_ok=True)

    seed_text = (FIXTURE_DIR / "seed_memories.md").read_text()
    current_file: str | None = None
    current_lines: list[str] = []

    def _flush():
        nonlocal current_file, current_lines
        if current_file and current_lines:
            (md / current_file).write_text("\n".join(current_lines))
        current_file = None
        current_lines = []

    for line in seed_text.splitlines():
        if line.startswith("=== FILE:") and line.endswith("==="):
            _flush()
            current_file = line[len("=== FILE:") : -3].strip()
        elif current_file is not None:
            current_lines.append(line)
    _flush()

    m.rebuild_index()

    rel_path = FIXTURE_DIR / "seed_relations.json"
    if rel_path.exists():
        from mnemosyne import relations as _rel

        for rel in json.loads(rel_path.read_text()):
            try:
                _rel.add_relation(
                    rel["source_id"],
                    rel["target_id"],
                    rel_type=rel.get("rel_type", "related_to"),
                    reason=rel.get("reason", ""),
                )
            except Exception:
                pass
    return m


def run_strategy(mnemosyne, queries: list[dict], strategy: str, top_k: int = 5) -> StrategyResult:
    hits = 0
    rr_sum = 0.0
    latencies: list[float] = []
    for q in queries:
        t0 = time.perf_counter()
        try:
            results = mnemosyne.search(q["query"], strategy=strategy, top_k=top_k)
        except Exception:
            results = []
        latencies.append((time.perf_counter() - t0) * 1000)
        result_ids = [r["id"] for r in results]
        expected = set(q.get("expected_ids", []))
        if not expected:
            # zero-result / temporal queries: count as a hit so they don't penalize
            hits += 1
            continue
        if expected & set(result_ids):
            hits += 1
        for rank, rid in enumerate(result_ids, start=1):
            if rid in expected:
                rr_sum += 1.0 / rank
                break
    n = len(queries)
    return StrategyResult(
        strategy=strategy,
        recall_at_k=hits / n if n else 0.0,
        mrr=rr_sum / n if n else 0.0,
        mean_latency_ms=sum(latencies) / n if n else 0.0,
        n_queries=n,
    )


def main():
    parser = argparse.ArgumentParser(description="Mnemosyne retrieval eval harness")
    parser.add_argument(
        "--strategies", default="bm25,hybrid,recent", help="Comma-separated strategy list"
    )
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument(
        "--store",
        type=str,
        default=None,
        help="Existing store dir; if omitted, a fresh seeded store is provisioned",
    )
    args = parser.parse_args()

    if args.store:
        os.environ["MNEMOSYNE_ROOT"] = args.store
        from mnemosyne import Mnemosyne

        m = Mnemosyne()
    else:
        store_dir = Path(tempfile.mkdtemp(prefix="mnemosyne_eval_"))
        m = _seed_store(store_dir)

    queries = [json.loads(line) for line in QUERIES_PATH.read_text().splitlines() if line.strip()]

    strategy_list = [s.strip() for s in args.strategies.split(",")]
    # Expand auto-ab pseudo-strategy into three ratio variants
    if "auto-ab" in strategy_list:
        new_list = []
        for s in strategy_list:
            if s == "auto-ab":
                for ratio in [0.7, 0.83, 0.9]:
                    new_list.append(f"auto:{ratio}")
            else:
                new_list.append(s)
        strategy_list = new_list

    print(f"{'strategy':25} {'recall@K':>10} {'MRR':>8} {'mean_ms':>10} {'n':>5}")
    print("-" * 60)
    for strat in strategy_list:
        if strat.startswith("auto:"):
            ratio = float(strat.split(":", 1)[1])
            m.config.retrieval.auto_ratio_threshold = ratio
            r = run_strategy(m, queries, "auto", top_k=args.top_k)
            label = f"auto(ratio={ratio:.2f})"
            print(
                f"{label:25} {r.recall_at_k:>10.2f} {r.mrr:>8.2f} "
                f"{r.mean_latency_ms:>10.1f} {r.n_queries:>5}"
            )
        else:
            r = run_strategy(m, queries, strat, top_k=args.top_k)
            print(
                f"{r.strategy:25} {r.recall_at_k:>10.2f} {r.mrr:>8.2f} "
                f"{r.mean_latency_ms:>10.1f} {r.n_queries:>5}"
            )


if __name__ == "__main__":
    main()
