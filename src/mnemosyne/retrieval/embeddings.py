"""Embedding backends — TF-IDF (default), sentence-transformers, OpenAI.

Selected via ``Config.retrieval.embedding_backend``.  Default is ``"tfidf"``
(zero-dependency, ships with core).  Recommended is ``"sentence-transformers"``
for serious use — install with ``pip install mnemosyne[vector-st]``.
"""

from __future__ import annotations

import logging
from typing import Protocol, runtime_checkable

from ..errors import DegradedError

logger = logging.getLogger("mnemosyne.embeddings")


@runtime_checkable
class EmbeddingBackend(Protocol):
    """Protocol any embedding backend must implement."""

    name: str

    def embed(self, text: str) -> list[float] | None: ...
    def embed_batch(self, texts: list[str]) -> list[list[float] | None]: ...


class TFIdfBackend:
    """TF-IDF vectorizer.  No external deps beyond numpy."""

    name = "tfidf"

    def __init__(self):
        self._vocab: dict[str, int] = {}
        self._idf: list[float] | None = None
        self._fitted = False

    def fit(self, corpus: list[str]) -> None:
        import math
        from collections import Counter
        for text in corpus:
            for tok in self._tokenize(text):
                if tok not in self._vocab:
                    self._vocab[tok] = len(self._vocab)
        n_docs = len(corpus)
        df = Counter()
        for text in corpus:
            seen = set(self._tokenize(text))
            for tok in seen:
                df[tok] += 1
        self._idf = [math.log((n_docs + 1) / (df[tok] + 1)) + 1
                     for tok, _ in sorted(self._vocab.items(), key=lambda kv: kv[1])]
        self._fitted = True

    def embed(self, text: str) -> list[float] | None:
        if not self._fitted or self._idf is None:
            return None
        from collections import Counter
        toks = self._tokenize(text)
        if not toks:
            return [0.0] * len(self._vocab)
        counts = Counter(toks)
        max_c = max(counts.values()) or 1
        vec = [0.0] * len(self._vocab)
        for tok, c in counts.items():
            if tok in self._vocab:
                idx = self._vocab[tok]
                vec[idx] = (c / max_c) * self._idf[idx]
        return vec

    def embed_batch(self, texts: list[str]) -> list[list[float] | None]:
        return [self.embed(t) for t in texts]

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        import re
        return [t for t in re.findall(r"\w+", text.lower()) if len(t) > 1]


class STBackend:
    """sentence-transformers local model.  Requires ``[vector-st]`` extra."""

    name = "sentence-transformers"

    def __init__(self, model: str = "all-MiniLM-L6-v2"):
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DegradedError(
                "sentence-transformers not installed; "
                "run: pip install mnemosyne[vector-st]"
            ) from exc
        self._model = SentenceTransformer(model)

    def embed(self, text: str) -> list[float] | None:
        return self._model.encode(text).tolist()

    def embed_batch(self, texts: list[str]) -> list[list[float] | None]:
        return [v.tolist() for v in self._model.encode(texts)]


class OpenAIBackend:
    """OpenAI embeddings.  Requires ``[vector-openai]`` extra and API key."""

    name = "openai"

    def __init__(self, model: str = "text-embedding-3-small", api_key: str | None = None):
        try:
            import openai  # type: ignore[import-not-found]  # noqa: F401
        except ImportError as exc:
            raise DegradedError(
                "openai package not installed; "
                "run: pip install mnemosyne[vector-openai]"
            ) from exc
        self._model = model
        self._api_key = api_key

    def embed(self, text: str) -> list[float] | None:
        try:
            import openai
            client = openai.OpenAI(api_key=self._api_key) if self._api_key else openai.OpenAI()
            resp = client.embeddings.create(model=self._model, input=text)
            return resp.data[0].embedding
        except Exception as exc:  # noqa: BLE001
            logger.warning("OpenAI embedding failed: %s", exc)
            return None

    def embed_batch(self, texts: list[str]) -> list[list[float] | None]:
        try:
            import openai
            client = openai.OpenAI(api_key=self._api_key) if self._api_key else openai.OpenAI()
            resp = client.embeddings.create(model=self._model, input=texts)
            return [d.embedding for d in resp.data]
        except Exception as exc:  # noqa: BLE001
            logger.warning("OpenAI batch embedding failed: %s", exc)
            return [None] * len(texts)


def get_backend(name: str = "tfidf", **kwargs) -> EmbeddingBackend:
    """Factory.  Falls back to TFIdfBackend on DegradedError."""
    name = (name or "tfidf").lower()
    try:
        if name == "tfidf":
            return TFIdfBackend()
        if name in ("sentence-transformers", "st"):
            return STBackend(**kwargs)
        if name == "openai":
            return OpenAIBackend(**kwargs)
    except DegradedError as exc:
        logger.warning("backend '%s' unavailable, falling back to tfidf: %s", name, exc)
        return TFIdfBackend()
    raise ValueError(f"unknown embedding backend: {name!r}")
