from __future__ import annotations
import json, time, pytest
from mnemosyne import Mnemosyne, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_v2_round_trip_no_llm(m, monkeypatch):
    """The full Plan A user journey, in one test, with NO LLM."""
    import sys
    sentinel = object()
    monkeypatch.setitem(sys.modules, "litellm", sentinel)

    with m.session(session_id="trip-1", agent_id="a") as s:
        boot = s.bootstrap(total_tokens=500)
        assert "Mnemosyne Memory Bootstrap" in boot

        eid = s.remember("我习惯用 ripgrep", layer="auto")
        assert eid is not None

        s.observe_turn(content="user: hi\n")
        s.observe_turn(content="agent: hello\n")

    cutoff = 0
    hits = m.search_since(cutoff, top_k=10)
    assert any("remembered.md" in (h.get("path") or "") for h in hits)

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    for required in ("session_started", "remember_committed", "session_ended"):
        assert required in kinds

    assert sys.modules.get("litellm") is sentinel


def test_v2_secret_blocked_in_session(m):
    """Session-bound remember of a secret is rejected."""
    with m.session(session_id="trip-2", agent_id="a") as s:
        eid = s.remember(f"key=ghp_{'a' * 36}", layer="project")
        assert eid is None
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "remember_secret_blocked" in kinds
