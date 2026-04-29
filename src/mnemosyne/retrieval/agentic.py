"""Agentic auto retrieval router — structural signal escalation.

Replaces fixed-strategy choice with a multi-step adaptive process:

1. Run cheap strategy (BM25 if short keyword, hybrid if natural language,
   recent if temporal hint).
2. Evaluate results via 3 structural signals: zero / few / flat.
3. Escalate per signal; transparent metadata returned to caller.

See spec §7.1-7.2 (simplified per dogfood discussion 2026-04-30).
"""

from __future__ import annotations

import logging
import re
import time

from .models import RetrievalResult, ScoreBreakdown, ScoredEntry
from .registry import register_strategy

logger = logging.getLogger("mnemosyne.agentic")

TEMPORAL_WORDS_RE = re.compile(
    r"\b(recently|recent|latest|today|yesterday|last week|this week|今天|昨天|最近|刚)\b",
    re.IGNORECASE,
)


@register_strategy("auto")
class AgenticAutoStrategy:
    """Marker class for registry; entry point is the ``search`` function."""



def search(
    mnemosyne,
    query,
    *,
    top_k: int = 10,
    ratio_threshold: float = 0.83,
    predicates=None,
    expand_relations: int = 0,
    max_tokens=None,
    context=None,
) -> RetrievalResult:
    """Agentic auto retrieval — structural-signal escalation."""
    cfg = getattr(mnemosyne, "config", None)
    if cfg is not None:
        ratio_threshold = getattr(cfg.retrieval, "auto_ratio_threshold", ratio_threshold)

    t0 = time.perf_counter()
    metadata: dict = {
        "initial_strategy": "",
        "escalated": False,
        "escalation_path": [],
        "final_strategy": "",
        "confidence": "high",
    }

    # Tier 1: pick initial strategy
    has_temporal = bool(TEMPORAL_WORDS_RE.search(query))
    tokens = query.split()
    if has_temporal:
        initial = "recent"
    elif len(tokens) <= 2:
        initial = "bm25"
    else:
        initial = "hybrid"
    metadata["initial_strategy"] = initial

    results = _run(
        mnemosyne,
        query,
        initial,
        top_k=top_k,
        predicates=predicates,
        expand_relations=expand_relations,
        max_tokens=max_tokens,
    )

    # Tier 2: evaluate
    eval_signal = _evaluate(results, ratio_threshold)
    metadata["confidence"] = eval_signal

    # Tier 3: escalate
    if eval_signal == "healthy":
        metadata["final_strategy"] = initial
    else:
        metadata["escalated"] = True
        if eval_signal == "zero":
            results = _run(
                mnemosyne,
                query,
                "hybrid",
                top_k=top_k,
                predicates=None,  # drop predicates
                expand_relations=expand_relations,
                max_tokens=max_tokens,
            )
            metadata["escalation_path"].append(
                {"step": "broaden_filters", "reason": "zero results"}
            )
            if not results:
                results = _run(mnemosyne, query, "recent", top_k=top_k, max_tokens=max_tokens)
                metadata["escalation_path"].append(
                    {"step": "fallback_recent", "reason": "still zero after broaden"}
                )
                metadata["final_strategy"] = "hybrid+broaden+recent"
            else:
                metadata["final_strategy"] = "hybrid+broaden"
        elif eval_signal == "few":
            expanded = _run(
                mnemosyne,
                query,
                initial,
                top_k=top_k,
                predicates=predicates,
                expand_relations=max(1, expand_relations),
                max_tokens=max_tokens,
            )
            metadata["escalation_path"].append(
                {"step": "expand_relations", "depth": 1, "reason": "few results"}
            )
            if len(expanded) > len(results):
                results = expanded
                metadata["final_strategy"] = f"{initial}+expand1"
            else:
                # Expansion didn't help; treat original as best available
                metadata["escalated"] = False
                metadata["escalation_path"].clear()
                metadata["final_strategy"] = initial
        elif eval_signal == "flat":
            judge_results = _try_judge(mnemosyne, query, results, top_k=top_k)
            if judge_results is not None:
                results = judge_results
                metadata["escalation_path"].append({"step": "judge", "reason": "flat top-3"})
                metadata["final_strategy"] = f"{initial}+judge"
            else:
                metadata["final_strategy"] = initial

    metadata["total_latency_ms"] = (time.perf_counter() - t0) * 1000

    return RetrievalResult(
        query=query,
        results=results,
        strategy="auto",
        latency_ms=metadata["total_latency_ms"],
        metadata=metadata,
    )


def _run(
    mnemosyne, query, strategy, *, top_k, predicates=None, expand_relations=0, max_tokens=None
) -> list[ScoredEntry]:
    """Run a single strategy and convert dicts -> ScoredEntry."""
    # Recursion guard: agentic must never call back into "auto"
    assert strategy != "auto", "agentic._run received strategy='auto' — recursion guard"
    raw = mnemosyne.search(
        query,
        strategy=strategy,
        top_k=top_k,
        predicates=predicates,
        expand_relations=expand_relations,
        max_tokens=max_tokens,
    )
    out = []
    for r in raw:
        raw_rank = r.get("rank", 0) or 0
        combined = float(raw_rank)
        out.append(
            ScoredEntry(
                id=r["id"],
                path=r["path"],
                content=r.get("content", ""),
                timestamp=r.get("timestamp", None),
                scores=ScoreBreakdown(combined=combined),
                rank=int(combined),
                tier_used=r.get("tier_used", "L2"),
                source=r.get("source", "manual"),
                confidence=r.get("confidence", 1.0),
            )
        )
    return out


def _evaluate(results: list[ScoredEntry], ratio_threshold: float) -> str:
    """Return one of: 'healthy' | 'zero' | 'few' | 'flat'."""
    n = len(results)
    if n == 0:
        return "zero"
    if n < 3:
        return "few"
    s1 = abs(results[0].scores.combined) or 1.0
    s2 = abs(results[1].scores.combined)
    if s1 > 0 and (s2 / s1) >= ratio_threshold:
        return "flat"
    return "healthy"


def _try_judge(mnemosyne, query, candidates, *, top_k) -> list[ScoredEntry] | None:
    """Run LLM judge over candidates if configured; otherwise None.

    select_relevant(query, manifest, max_files=N, *, use_llm=None) -> list[str]
    """
    try:
        from .judge import select_relevant

        cfg = getattr(mnemosyne, "config", None)
        model = cfg.model_for("default") if cfg else None
        if model is None or not getattr(model, "model", None):
            return None
        manifest = [
            {"id": e.id, "path": e.path, "snippet": (e.content or "")[:200]} for e in candidates
        ]
        ranked_paths = select_relevant(query, manifest, max_files=top_k, use_llm=True)
        # select_relevant returns paths; map back to ScoredEntry by path
        order = {path: i for i, path in enumerate(ranked_paths)}
        return sorted(candidates, key=lambda e: order.get(e.path, 999))
    except Exception as exc:  # noqa: BLE001
        logger.debug("judge escalation unavailable: %s", exc)
        return None
