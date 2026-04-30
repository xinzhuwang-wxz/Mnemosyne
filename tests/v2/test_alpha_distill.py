from __future__ import annotations
import json, pytest
from mnemosyne import alpha, layers, paths, session as session_mod


@pytest.fixture
def session_with_notes(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs(slug="abc")
    s = session_mod.start_session(session_id="d1", project_slug="abc")
    s.append_note("user: I prefer ripgrep over grep\n")
    s.append_note("agent: noted\n")
    return s


def test_distill_sync_calls_llm_and_applies(monkeypatch, session_with_notes, tmp_path):
    """Happy path: LLM returns a tool call, applier writes it."""
    def fake_call(prompt: str, model: str):
        return {
            "tool_calls": [{
                "name": "write_memory",
                "input": {"path": "topic-distilled.md", "content": "user prefers ripgrep", "confidence": 0.9}
            }],
            "input_tokens": 200, "output_tokens": 50,
        }
    monkeypatch.setattr(alpha, "_invoke_llm", fake_call)

    cfg = type("Cfg", (), {})()
    cfg.model = "claude-haiku-4-5"
    cfg.min_confidence = 0.7
    cfg.max_input_tokens = 12_000
    cfg.max_output_tokens = 2_000
    cfg.cost_cap_usd = 0.05

    result = alpha.distill_sync(
        session=session_with_notes,
        slug="abc",
        alpha_config=cfg,
    )
    assert result.applied == 1
    assert result.skipped == 0
    assert result.cursor_advanced is True

    pmem = layers.project_memory_dir("abc")
    assert (pmem / "topic-distilled.md").exists()


def test_distill_sync_skips_when_explicit_writes(monkeypatch, session_with_notes):
    """Mutex: if explicit_writes recorded after cursor, α skips LLM call."""
    monkeypatch.setattr(alpha, "_invoke_llm", lambda p, m: pytest.fail("LLM should not be called"))

    session_with_notes.record_explicit_write(target_path="x.md", uuid="u1")

    cfg = type("Cfg", (), {})()
    cfg.model = "claude-haiku-4-5"
    cfg.min_confidence = 0.7
    cfg.max_input_tokens = 12_000
    cfg.max_output_tokens = 2_000
    cfg.cost_cap_usd = 0.05

    result = alpha.distill_sync(
        session=session_with_notes, slug="abc", alpha_config=cfg,
    )
    assert result.applied == 0
    assert result.skipped == 0
    assert result.skipped_for_explicit_write is True
    assert result.cursor_advanced is True


def test_distill_sync_no_advance_on_cost_cap(monkeypatch, session_with_notes):
    """If cost cap rejects results, cursor must NOT advance (retry next tick)."""
    def expensive(p, m):
        return {"tool_calls": [{"name": "write_memory", "input": {}}],
                "input_tokens": 5_000_000, "output_tokens": 0}
    monkeypatch.setattr(alpha, "_invoke_llm", expensive)

    cfg = type("Cfg", (), {})()
    cfg.model = "claude-haiku-4-5"
    cfg.min_confidence = 0.7
    cfg.max_input_tokens = 12_000
    cfg.max_output_tokens = 2_000
    cfg.cost_cap_usd = 0.05

    result = alpha.distill_sync(
        session=session_with_notes, slug="abc", alpha_config=cfg,
    )
    assert result.cursor_advanced is False
    assert result.rejected_for_cost is True
