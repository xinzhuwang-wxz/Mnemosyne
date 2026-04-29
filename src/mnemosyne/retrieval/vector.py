"""Optional vector search with TF-IDF embeddings and cosine similarity.

Requires ``numpy`` for vector operations.  Falls back gracefully when numpy is
not installed, disabling vector search without crashing the caller.

Optional ``openai`` integration provides higher-quality embeddings via the
OpenAI API (requires an API key in the environment or config).
"""

from __future__ import annotations

import math
import re
import time
from collections import Counter

from mnemosyne.retrieval.embeddings import EmbeddingBackend, get_backend
from mnemosyne.retrieval.models import ScoreBreakdown, ScoredEntry

# ---------------------------------------------------------------------------
# Dependency checks
# ---------------------------------------------------------------------------

_NUMPY_AVAILABLE = False
try:
    import numpy as np

    _NUMPY_AVAILABLE = True
except ImportError:
    pass

_OPENAI_AVAILABLE = False
try:
    import openai  # noqa: F401

    _OPENAI_AVAILABLE = True
except ImportError:
    pass


# ---------------------------------------------------------------------------
# Text tokenisation helpers
# ---------------------------------------------------------------------------

# Very simple English stop-word set — kept small on purpose so the index
# doesn't grow too large while still filtering noise.
_STOP_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "he",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "that",
        "the",
        "to",
        "was",
        "were",
        "will",
        "with",
    }
)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+")


def _tokenize(text: str) -> list[str]:
    """Lowercase tokenisation with stop-word removal."""
    tokens = _TOKEN_RE.findall(text.lower())
    return [t for t in tokens if t not in _STOP_WORDS and len(t) > 1]


# ---------------------------------------------------------------------------
# TF-IDF embedding (no API required)
# ---------------------------------------------------------------------------


def embed_text(text: str) -> list[float]:
    """Create a simple bag-of-words TF-IDF vector for a single text.

    Uses sublinear TF scaling (``1 + log(tf)``) and cosine-normalises the
    result so the vector is a unit vector.  This is a *stateless* function —
    for corpus-aware IDF weighting use :class:`SimpleVectorIndex` which
    recomputes IDF across all stored documents.

    Parameters
    ----------
    text:
        Arbitrary natural-language text.

    Returns
    -------
    list[float]
        Normalised TF vector.  Returns an empty list for empty text.
    """
    tokens = _tokenize(text)
    if not tokens:
        return []

    tf = Counter(tokens)
    # Sublinear TF scaling
    scaled = {term: 1.0 + math.log(count) for term, count in tf.items()}

    # L2-normalise
    norm = math.sqrt(sum(v * v for v in scaled.values()))
    if norm == 0:
        return [0.0] * len(scaled)

    # Return as list in consistent key order
    keys = sorted(scaled.keys())
    return [scaled[k] / norm for k in keys]


# ---------------------------------------------------------------------------
# OpenAI embeddings (optional)
# ---------------------------------------------------------------------------


def embed_text_openai(
    text: str,
    *,
    model: str = "text-embedding-3-small",
    api_key: str | None = None,
) -> list[float]:
    """Create an embedding vector using the OpenAI API.

    Requires the ``openai`` package and a valid API key (set via the
    ``OPENAI_API_KEY`` environment variable or passed explicitly).

    Parameters
    ----------
    text:
        Text to embed.
    model:
        OpenAI embedding model name.
    api_key:
        API key override.  If *None*, uses the default ``openai`` client
        resolution (env var, etc.).

    Returns
    -------
    list[float]
        Embedding vector.

    Raises
    ------
    ImportError
        If ``openai`` is not installed.
    RuntimeError
        If the API call fails.
    """
    if not _OPENAI_AVAILABLE:
        raise ImportError(
            "openai package is required for embed_text_openai(). "
            "Install with: pip install mnemosyne[vector]"
        )
    import openai as oai

    client = oai.OpenAI(api_key=api_key) if api_key else oai.OpenAI()
    try:
        response = client.embeddings.create(model=model, input=text)
        return response.data[0].embedding
    except Exception as exc:
        raise RuntimeError(f"OpenAI embedding failed: {exc}") from exc


# ---------------------------------------------------------------------------
# SimpleVectorIndex
# ---------------------------------------------------------------------------


class SimpleVectorIndex:
    """In-memory vector index with TF-IDF embeddings and cosine similarity.

    Parameters
    ----------
    dim:
        Fixed vector dimension for the stored embeddings.  When using
        ``embed_text`` this is ignored (TF-IDF vectors are dynamically
        sized).  When using ``embed_text_openai``, ensure this matches
        the model's output dimension.
    """

    def __init__(
        self, dim: int | None = None, backend: EmbeddingBackend | None = None
    ) -> None:
        if not _NUMPY_AVAILABLE:
            raise ImportError(
                "numpy is required for SimpleVectorIndex. "
                "Install with: pip install mnemosyne[vector]"
            )
        self._dim = dim
        self._ids: list[str] = []
        self._texts: list[str] = []
        self._embeddings: list[np.ndarray] = []
        # Keep per-document token sets for corpus-level IDF computation.
        self._doc_tokens: list[set[str]] = []
        self._vocabulary: dict[str, int] = {}  # term -> dimension index
        self._idf: np.ndarray | None = None
        self._backend: EmbeddingBackend = backend if backend is not None else get_backend("tfidf")

    # ------------------------------------------------------------------
    # Index management
    # ------------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._ids)

    def add(self, id: str, text: str, embedding: list[float] | None = None) -> None:
        """Add a document to the index.

        Parameters
        ----------
        id:
            Unique identifier for the document (memory entry ID).
        text:
            Raw text content used for TF-IDF computation.
        embedding:
            Pre-computed embedding vector.  If *None*, a TF-IDF vector is
            computed from *text* (requires ``reindex()`` to be called after
            all additions for corpus-level IDF).
        """
        self._ids.append(id)
        self._texts.append(text)
        tokens = set(_tokenize(text))
        self._doc_tokens.append(tokens)

        if embedding is not None:
            emb = np.asarray(embedding, dtype=np.float64)
            if self._dim is not None and emb.shape[0] != self._dim:
                raise ValueError(f"Embedding dimension {emb.shape[0]} != index dim {self._dim}")
            self._dim = emb.shape[0]
            self._embeddings.append(emb)
        else:
            # Placeholder — caller should call reindex() after all adds.
            self._embeddings.append(np.array([], dtype=np.float64))

        self._idf = None  # invalidate cached IDF

    def reindex(self) -> None:
        """Recompute TF-IDF vectors for all documents using corpus-level IDF.

        Call this after adding documents with ``add(..., embedding=None)``
        to build proper TF-IDF embeddings from the accumulated corpus.
        """
        if not self._doc_tokens:
            return

        # Build vocabulary
        all_terms: set[str] = set()
        for tokens in self._doc_tokens:
            all_terms.update(tokens)
        self._vocabulary = {term: i for i, term in enumerate(sorted(all_terms))}

        n_docs = len(self._doc_tokens)
        # Compute IDF: log((N + 1) / (df + 1)) + 1  (smooth)
        df = Counter()
        for tokens in self._doc_tokens:
            df.update(tokens)
        idf = np.zeros(len(self._vocabulary), dtype=np.float64)
        for term, idx in self._vocabulary.items():
            idf[idx] = math.log((n_docs + 1) / (df.get(term, 0) + 1)) + 1.0
        self._idf = idf

        # Compute TF-IDF per document
        self._embeddings = []
        for i, text in enumerate(self._texts):
            tokens = _tokenize(text)
            tf = Counter(tokens)
            vec = np.zeros(len(self._vocabulary), dtype=np.float64)
            for term, count in tf.items():
                idx = self._vocabulary.get(term)
                if idx is not None:
                    vec[idx] = (1.0 + math.log(count)) * self._idf[idx]
            # L2-normalise
            norm = np.linalg.norm(vec)
            if norm > 0:
                vec /= norm
            self._embeddings.append(vec)
        self._dim = len(self._vocabulary)

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search(self, query_vector: list[float], top_k: int = 10) -> list[tuple[str, float]]:
        """Find the *top_k* nearest neighbours by cosine similarity.

        Parameters
        ----------
        query_vector:
            Query embedding vector.
        top_k:
            Maximum number of results to return.

        Returns
        -------
        list[tuple[str, float]]
            Sorted list of ``(id, cosine_similarity)``, best matches first.
        """
        if not self._embeddings:
            return []

        q = np.asarray(query_vector, dtype=np.float64)
        q_norm = np.linalg.norm(q)
        if q_norm == 0:
            return []

        # Normalise query
        q = q / q_norm

        scores: list[tuple[str, float]] = []
        for i, emb in enumerate(self._embeddings):
            if emb.shape[0] == 0:
                continue
            # Cosine similarity = dot product of normalised vectors
            e_norm = np.linalg.norm(emb)
            if e_norm == 0:
                continue
            sim = float(np.dot(q, emb) / e_norm)
            scores.append((self._ids[i], sim))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]

    def search_text(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        """Convenience: embed query text with corpus TF-IDF and search.

        Requires ``reindex()`` to have been called so the vocabulary is
        available.
        """
        if self._idf is None or not self._vocabulary:
            # No corpus IDF yet — fall back to simple TF vector
            vec = embed_text(query)
            if not vec:
                return []
            # Simple TF vector doesn't align with corpus dimensions;
            # use cosine similarity against raw embeddings directly.
            return self._search_with_simple_tf(query, top_k)

        tokens = _tokenize(query)
        if not tokens:
            return []

        tf = Counter(tokens)
        q = np.zeros(len(self._vocabulary), dtype=np.float64)
        for term, count in tf.items():
            idx = self._vocabulary.get(term)
            if idx is not None and self._idf[idx] > 0:
                q[idx] = (1.0 + math.log(count)) * self._idf[idx]

        norm = np.linalg.norm(q)
        if norm == 0:
            return []
        q = q / norm
        return self.search(q.tolist(), top_k=top_k)

    def _search_with_simple_tf(self, query: str, top_k: int) -> list[tuple[str, float]]:
        """Fallback search: embed query and each doc with simple TF, compare."""
        q_tokens = set(_tokenize(query))
        if not q_tokens:
            return []

        scores: list[tuple[str, float]] = []
        for i, text in enumerate(self._texts):
            d_tokens = self._doc_tokens[i]
            if not d_tokens or not q_tokens:
                continue
            intersection = q_tokens & d_tokens
            if not intersection:
                continue
            # Jaccard-like similarity
            union = q_tokens | d_tokens
            sim = len(intersection) / len(union)
            scores.append((self._ids[i], sim))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]


# ---------------------------------------------------------------------------
# High-level search pipeline
# ---------------------------------------------------------------------------


def search_vector(
    query: str,
    index: SimpleVectorIndex,
    top_k: int = 10,
) -> list[ScoredEntry]:
    """Full vector-search pipeline: embed → cosine similarity → ScoredEntry list.

    Parameters
    ----------
    query:
        Natural-language search query.
    index:
        Pre-built :class:`SimpleVectorIndex` with indexed documents.
    top_k:
        Maximum number of results.

    Returns
    -------
    list[ScoredEntry]
        Results ranked by cosine similarity (descending), each with
        ``scores.vector`` populated.
    """
    t0 = time.perf_counter()
    hits = index.search_text(query, top_k=top_k)
    latency_ms = (time.perf_counter() - t0) * 1000

    results: list[ScoredEntry] = []
    for rank, (doc_id, sim) in enumerate(hits, start=1):
        # Find the corresponding text
        try:
            idx = index._ids.index(doc_id)
            text = index._texts[idx]
        except (ValueError, IndexError):
            text = ""

        results.append(
            ScoredEntry(
                id=doc_id,
                path="",  # path not tracked in SimpleVectorIndex
                content=text,
                scores=ScoreBreakdown(vector=sim),
                rank=rank,
            )
        )

    return results
