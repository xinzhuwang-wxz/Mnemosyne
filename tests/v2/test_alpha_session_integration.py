from __future__ import annotations
import json, pytest, time
from mnemosyne import Mnemosyne, alpha, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_observe_turn_below_threshold_does_not_dispatch(m, monkeypatch):
    calls = []
    def fake_distill(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult()
    monkeypatch.setattr(alpha, "distill_sync", fake_distill)

    with m.session(session_id="bt-1") as s:
        s.observe_turn(content="hi\n")

    assert calls == []


def test_observe_turn_byte_threshold_dispatches(m, monkeypatch):
    calls = []
    def fake_distill(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult(applied=0, cursor_advanced=True)
    monkeypatch.setattr(alpha, "distill_sync", fake_distill)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 100)

    with m.session(session_id="bt-2") as s:
        s.observe_turn(content="x" * 200)

    assert len(calls) >= 1


def test_observe_turn_turns_threshold_dispatches(m, monkeypatch):
    calls = []
    def fake_distill(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult(cursor_advanced=True)
    monkeypatch.setattr(alpha, "distill_sync", fake_distill)
    monkeypatch.setattr(m.config.hooks, "session_threshold_turns", 3)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 1_000_000)

    with m.session(session_id="bt-3") as s:
        s.observe_turn(content="a\n")
        s.observe_turn(content="b\n")
        s.observe_turn(content="c\n")
        s.observe_turn(content="d\n")

    assert len(calls) >= 1


def test_observe_turn_does_not_block(m, monkeypatch):
    """observe_turn must return quickly even when α dispatches a slow distill."""
    def slow(*, session, slug, alpha_config):
        time.sleep(0.5)
        return alpha.DistillResult(cursor_advanced=True)
    monkeypatch.setattr(alpha, "distill_sync", slow)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 1)

    with m.session(session_id="bt-4") as s:
        start = time.time()
        s.observe_turn(content="trigger\n")
        elapsed = time.time() - start
        assert elapsed < 0.4


def test_observe_turn_minutes_threshold_fires_on_idle_session(m, monkeypatch):
    """Wall-clock threshold MUST fire even on a fresh session that never
    crossed bytes/turns. Validates `last_distill_ts = time.time()` seed."""
    calls = []
    def fake(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult(cursor_advanced=True)
    monkeypatch.setattr(alpha, "distill_sync", fake)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 1_000_000)
    monkeypatch.setattr(m.config.hooks, "session_threshold_turns", 1_000_000)
    monkeypatch.setattr(m.config.hooks, "session_threshold_minutes", 30)

    with m.session(session_id="idle-1") as s:
        s._alpha_state.last_distill_ts = time.time() - 31 * 60
        s.observe_turn(content="x\n")
    assert len(calls) >= 1


def test_observe_turn_explicit_write_then_threshold_skips_llm(m, monkeypatch):
    """End-to-end mutex: m.remember + threshold trigger → α dispatches but
    skips LLM call."""
    llm_calls = []
    def fake_invoke(prompt, model):
        llm_calls.append(model)
        return {"tool_calls": [], "input_tokens": 10, "output_tokens": 0}
    monkeypatch.setattr(alpha, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 50)

    with m.session(session_id="mutex-1") as s:
        s.remember("user prefers ripgrep", layer="user")
        s.observe_turn(content="x" * 100)

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "alpha_skipped_by_explicit_write" in kinds
    assert llm_calls == []
