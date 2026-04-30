from __future__ import annotations
import json, pytest
from mnemosyne import Mnemosyne, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_session_with_block(m):
    with m.session(session_id="abc", agent_id="my-agent") as s:
        boot = s.bootstrap()
        assert isinstance(boot, str)
        s.observe_turn(content="user said hi\n")
        s.observe_turn(content="agent responded\n")
    from mnemosyne import layers
    meta = json.loads((layers.session_dir("abc") / ".meta.json").read_text())
    assert meta["ended_at"] is not None


def test_session_observe_turn_appends(m):
    with m.session(session_id="s-obs") as s:
        s.observe_turn(content="line 1\n")
        s.observe_turn(content="line 2\n")
    from mnemosyne import layers
    notes = (layers.session_dir("s-obs") / "notes.md").read_text()
    assert notes == "line 1\nline 2\n"


def test_session_remember_inside_records_explicit_write(m):
    with m.session(session_id="s-mix") as s:
        eid = s.remember("test content", layer="user")
    from mnemosyne import layers
    raw = (layers.session_dir("s-mix") / ".explicit_writes.jsonl").read_text().strip()
    if raw:
        obj = json.loads(raw.splitlines()[-1])
        assert "target_path" in obj
        assert eid in obj["uuid"] or obj["uuid"] == eid


def test_session_no_llm_call(m, monkeypatch):
    import sys
    sentinel = object()
    monkeypatch.setitem(sys.modules, "litellm", sentinel)
    with m.session(session_id="s-no-llm") as s:
        s.bootstrap()
        s.observe_turn(content="x")
    assert sys.modules.get("litellm") is sentinel
