"""Mnemosyne hybrid retrieval module.

Provides multi-strategy memory retrieval combining BM25 keyword search,
TF-IDF vector similarity, LLM-based relevance judging, and access-based
hotness scoring.

Quick start
-----------
>>> from mnemosyne.retrieval import HybridRetriever
>>> retriever = HybridRetriever("index.db")
>>> result = retriever.search("user preferences", strategy="hybrid")
>>> for entry in result.results:
...     print(f"{entry.rank}. [{entry.scores.combined:.3f}] {entry.path}: {entry.content[:80]}")
"""

from __future__ import annotations

from mnemosyne.hotness import boost_results, compute_hotness, get_hotness
from mnemosyne.retrieval.bm25 import BM25Searcher, sanitize_fts5_query, search_bm25
from mnemosyne.retrieval.hybrid import (
    DEFAULT_WEIGHTS,
    HybridRetriever,
)
from mnemosyne.retrieval.judge import select_relevant
from mnemosyne.retrieval.models import (
    RetrievalResult,
    ScoreBreakdown,
    ScoredEntry,
)
from mnemosyne.retrieval.vector import (
    _NUMPY_AVAILABLE as VECTOR_AVAILABLE,
)
from mnemosyne.retrieval.vector import (
    _OPENAI_AVAILABLE as OPENAI_AVAILABLE,
)
from mnemosyne.retrieval.vector import (
    SimpleVectorIndex,
    embed_text,
    embed_text_openai,
    search_vector,
)

__all__ = [
    # Models
    "ScoredEntry",
    "ScoreBreakdown",
    "RetrievalResult",
    # BM25
    "BM25Searcher",
    "sanitize_fts5_query",
    "search_bm25",
    # Vector
    "SimpleVectorIndex",
    "embed_text",
    "embed_text_openai",
    "search_vector",
    "VECTOR_AVAILABLE",
    "OPENAI_AVAILABLE",
    # Judge
    "select_relevant",
    # Hybrid
    "HybridRetriever",
    "DEFAULT_WEIGHTS",
    # Hotness
    "compute_hotness",
    "get_hotness",
    "boost_results",
]
