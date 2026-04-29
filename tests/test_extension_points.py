"""Tests for the 4 forward-compat extension points."""


def test_search_context_dataclass_has_expected_fields():
    from mnemosyne.retrieval.models import SearchContext

    ctx = SearchContext()
    assert ctx.conversation_history is None
    assert ctx.current_task is None
    assert ctx.agent_id is None
    assert ctx.time_anchor is None
    assert ctx.visibility is None


def test_search_accepts_context_parameter(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval.models import SearchContext

    m = Mnemosyne()
    m.write("user-x.md", "hello", description="t")
    ctx = SearchContext(current_task="finding user prefs")
    results = m.search("hello", context=ctx)
    assert results


def test_scored_entry_has_source_and_confidence_fields():
    """Required by Predicate built-ins (SourceIs, MinConfidence)."""
    from mnemosyne.retrieval.models import ScoreBreakdown, ScoredEntry

    e = ScoredEntry(id="x", path="x.md", content="", scores=ScoreBreakdown())
    assert e.source == "manual"
    assert e.confidence == 1.0
    e2 = ScoredEntry(
        id="y", path="y.md", content="", scores=ScoreBreakdown(), source="screen", confidence=0.7
    )
    assert e2.source == "screen"
    assert e2.confidence == 0.7


def test_structured_query_only_text_works(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval.models import StructuredQuery

    m = Mnemosyne()
    m.write("user-x.md", "hello world", description="t")
    sq = StructuredQuery(text="hello")
    results = m.search(sq)
    assert results


def test_structured_query_passes_through_unknown_fields_without_error():
    """Forward-compat contract: unknown fields don't crash."""
    from mnemosyne.retrieval.models import StructuredQuery

    sq = StructuredQuery(
        text="hello",
        must_have=["foo"],
        must_not=["bar"],
        after="2026-04-01",
        min_confidence=0.8,
    )
    assert sq.text == "hello"


def test_source_is_predicate(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval.predicates import SourceIs

    m = Mnemosyne()
    m.write("user-x.md", "alpha", description="t", source="manual")
    m.write("user-y.md", "alpha beta", description="t", source="screen")
    results = m.search("alpha", predicates=[SourceIs("screen")])
    assert results
    assert all(r["source"] == "screen" for r in results)


def test_min_confidence_predicate(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval.predicates import MinConfidence

    m = Mnemosyne()
    m.write("user-a.md", "alpha", description="t", confidence=0.5)
    m.write("user-b.md", "alpha beta", description="t", confidence=0.95)
    results = m.search("alpha", predicates=[MinConfidence(0.8)])
    assert results
    assert all(r["confidence"] >= 0.8 for r in results)


def test_retrieval_result_metadata_is_open_dict(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne.retrieval.models import RetrievalResult

    r = RetrievalResult(query="test", results=[], strategy="bm25", latency_ms=0.0)
    assert isinstance(r.metadata, dict)
    r.metadata["custom_field"] = 42
    assert r.metadata["custom_field"] == 42


def test_strategy_registry_round_trip():
    from mnemosyne.retrieval.registry import get_strategy, register_strategy

    @register_strategy("test_dummy")
    class DummyStrategy:
        def search(self, query, **kwargs):
            return []

    cls = get_strategy("test_dummy")
    assert cls is DummyStrategy
