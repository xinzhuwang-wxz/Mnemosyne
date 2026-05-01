from __future__ import annotations
import json, time, pytest
from mnemosyne import paths, layers, session as session_mod, _beta_agent as ba
from mnemosyne._tasks import dream as dream_task


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs(slug="abc")
    yield


def _seed_sessions(slug: str, n: int):
    sids = []
    for i in range(n):
        sid = f"sess-{i}"
        s = session_mod.start_session(session_id=sid, project_slug=slug)
        s.append_note(f"note from session {i}\n")
        sids.append(sid)
    return sids


def test_run_dream_no_sessions_emits_skip():
    """No sessions → dream emits skip event, no agent call."""
    dream_task.run_for_slug(slug="abc", min_sessions=5)
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "dream_skipped_insufficient_sessions" in kinds


def test_run_dream_gathers_sessions(monkeypatch):
    """With ≥ min_sessions, dream runs the agent."""
    _seed_sessions("abc", 5)
    captured = {}
    def fake_agent(*, prompt, model, max_turns, cost_cap_usd, tool_handlers):
        captured["prompt"] = prompt
        captured["max_turns"] = max_turns
        return ba.BetaAgentResult(turns=2, total_tool_calls=1)
    monkeypatch.setattr(ba, "run_beta_agent", fake_agent)

    dream_task.run_for_slug(slug="abc", min_sessions=5)
    assert "prompt" in captured
    for i in range(5):
        assert f"sess-{i}" in captured["prompt"]


def test_run_dream_acquires_project_lock(monkeypatch):
    _seed_sessions("abc", 5)
    seen_lock_state = {}

    def fake_agent(*, prompt, model, max_turns, cost_cap_usd, tool_handlers):
        from mnemosyne import locks
        from mnemosyne.layers import locks_dir
        lock_path = locks_dir() / "project_abc.lock"
        seen_lock_state["exists"] = lock_path.exists()
        seen_lock_state["fresh"] = (
            time.time() * 1000.0 - locks.read_lock_mtime(lock_path)
        ) < 10_000
        return ba.BetaAgentResult(turns=1)
    monkeypatch.setattr(ba, "run_beta_agent", fake_agent)

    dream_task.run_for_slug(slug="abc", min_sessions=5)
    assert seen_lock_state.get("exists") is True
    assert seen_lock_state.get("fresh") is True


def test_run_dream_emits_completed(monkeypatch):
    _seed_sessions("abc", 5)
    monkeypatch.setattr(ba, "run_beta_agent", lambda **kw: ba.BetaAgentResult(turns=2, total_tool_calls=3))

    dream_task.run_for_slug(slug="abc", min_sessions=5)
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "dream_completed"
    assert last["slug"] == "abc"
    assert last["turns"] == 2


def test_default_task():
    t = dream_task.default_task()
    assert t.name == "dream"
    assert t.min_interval_seconds > 0
