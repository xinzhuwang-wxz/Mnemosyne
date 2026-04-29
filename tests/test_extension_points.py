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
    from mnemosyne.retrieval.models import ScoredEntry, ScoreBreakdown
    e = ScoredEntry(id="x", path="x.md", content="", scores=ScoreBreakdown())
    assert e.source == "manual"
    assert e.confidence == 1.0
    e2 = ScoredEntry(id="y", path="y.md", content="", scores=ScoreBreakdown(),
                     source="screen", confidence=0.7)
    assert e2.source == "screen"
    assert e2.confidence == 0.7
