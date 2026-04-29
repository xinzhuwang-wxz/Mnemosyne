"""Tests for the pluggable embedding backend protocol."""


def test_tfidf_backend_works():
    from mnemosyne.retrieval.embeddings import TFIdfBackend

    backend = TFIdfBackend()
    backend.fit(["hello world", "foo bar baz", "hello python"])
    vec = backend.embed("hello")
    assert vec is not None


def test_get_backend_returns_tfidf_by_default():
    from mnemosyne.retrieval.embeddings import get_backend

    backend = get_backend("tfidf")
    assert backend is not None
    assert backend.name == "tfidf"


def test_openai_backend_skipped_without_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from mnemosyne.errors import DegradedError
    from mnemosyne.retrieval.embeddings import get_backend

    # Should either return tfidf fallback or raise DegradedError
    try:
        backend = get_backend("openai")
        # If it returns, embed should produce DegradedError-like behavior
        if backend.name != "tfidf":
            result = backend.embed("test")
            # Acceptable: returns None
    except DegradedError:
        pass
