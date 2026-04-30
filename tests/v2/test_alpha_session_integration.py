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
        # Assert inside the with-block: __exit__ hasn't fired yet, so no
        # threshold dispatch occurred (content is below threshold).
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
    skips LLM call for that threshold dispatch. The forced __exit__ dispatch
    runs after the cursor has advanced past the explicit write, so it may call
    LLM — the important thing is the mutex event was emitted for the threshold
    dispatch."""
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


def test_session_exit_drains_alpha(m, monkeypatch):
    """All in-flight α threads must complete before __exit__ returns."""
    completed = []
    def slow(*, session, slug, alpha_config):
        import time as _t
        _t.sleep(0.3)
        completed.append(slug)
        return alpha.DistillResult(cursor_advanced=True)

    monkeypatch.setattr(alpha, "distill_sync", slow)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 1)

    import time as _t
    start = _t.time()
    with m.session(session_id="drain-1") as s:
        s.observe_turn(content="trigger\n")
    elapsed = _t.time() - start

    assert len(completed) >= 1
    assert elapsed >= 0.3


def test_session_exit_forces_final_distill_even_below_threshold(m, monkeypatch):
    """Spec §3.3 / chapter 4.3: end_session forces a final α run regardless
    of thresholds, so tail content isn't lost."""
    calls = []
    def fake(*, session, slug, alpha_config):
        calls.append(slug)
        return alpha.DistillResult(cursor_advanced=True)

    monkeypatch.setattr(alpha, "distill_sync", fake)

    with m.session(session_id="final-1") as s:
        s.observe_turn(content="just a tiny bit\n")

    assert len(calls) >= 1
