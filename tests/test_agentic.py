"""Tests for the agentic auto router."""


def test_auto_returns_results_for_clear_query(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    m.write("user-x.md", "very specific unique term", description="t")
    results = m.search("very specific unique term", strategy="auto")
    assert results
    assert "specific" in results[0]["content"].lower()


def test_auto_metadata_records_no_escalation(tmp_path, monkeypatch):
    """Healthy query: tier 1 only, no escalation."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval import agentic

    m = Mnemosyne()
    m.write("user-x.md", "very specific unique term", description="t")
    result = agentic.search(m, "very specific unique term")
    assert result.metadata.get("escalated") is False
    assert result.metadata.get("initial_strategy") in ("bm25", "hybrid", "recent")


def test_auto_zero_results_escalates(tmp_path, monkeypatch):
    """Zero-result query should attempt escalation."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval import agentic

    m = Mnemosyne()
    m.write("user-x.md", "alpha beta", description="t")
    result = agentic.search(m, "completely unrelated zzzzzzzzz query")
    if not result.results:
        assert result.metadata.get("escalated") is True


def test_auto_recent_with_temporal_hint(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.retrieval import agentic

    m = Mnemosyne()
    m.write("user-x.md", "alpha", description="t")
    result = agentic.search(m, "what happened recently")
    assert "recent" in (result.metadata.get("final_strategy") or "")


# Isolated unit tests for _evaluate (per plan reviewer)


def test_evaluate_returns_zero_for_empty_results():
    from mnemosyne.retrieval.agentic import _evaluate

    assert _evaluate([], 0.83) == "zero"


def test_evaluate_returns_few_for_small_count():
    from mnemosyne.retrieval.agentic import _evaluate
    from mnemosyne.retrieval.models import ScoreBreakdown, ScoredEntry

    one = ScoredEntry(id="a", path="x.md", content="", scores=ScoreBreakdown(combined=1.0))
    assert _evaluate([one], 0.83) == "few"
    assert _evaluate([one, one], 0.83) == "few"


def test_evaluate_returns_flat_for_clustered_top_scores():
    from mnemosyne.retrieval.agentic import _evaluate
    from mnemosyne.retrieval.models import ScoreBreakdown, ScoredEntry

    es = [
        ScoredEntry(id="a", path="x.md", content="", scores=ScoreBreakdown(combined=1.0)),
        ScoredEntry(id="b", path="y.md", content="", scores=ScoreBreakdown(combined=0.95)),
        ScoredEntry(id="c", path="z.md", content="", scores=ScoreBreakdown(combined=0.9)),
    ]
    assert _evaluate(es, 0.83) == "flat"


def test_evaluate_returns_healthy_for_clear_winner():
    from mnemosyne.retrieval.agentic import _evaluate
    from mnemosyne.retrieval.models import ScoreBreakdown, ScoredEntry

    es = [
        ScoredEntry(id="a", path="x.md", content="", scores=ScoreBreakdown(combined=1.0)),
        ScoredEntry(id="b", path="y.md", content="", scores=ScoreBreakdown(combined=0.5)),
        ScoredEntry(id="c", path="z.md", content="", scores=ScoreBreakdown(combined=0.3)),
    ]
    assert _evaluate(es, 0.83) == "healthy"


def test_default_strategy_is_auto(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    assert m.config.retrieval.strategy == "auto"
