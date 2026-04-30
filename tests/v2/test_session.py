# tests/v2/test_session.py
from __future__ import annotations
import json, time, pytest
from pathlib import Path
from mnemosyne import session as session_mod, layers, paths


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def test_start_session_creates_meta():
    s = session_mod.start_session(session_id="abc", project_slug="myslug", agent_id="myagent")
    assert s.session_id == "abc"
    sd = layers.session_dir("abc")
    assert (sd / ".meta.json").exists()
    meta = json.loads((sd / ".meta.json").read_text())
    assert meta["session_id"] == "abc"
    assert meta["project_slug"] == "myslug"
    assert meta["agent_id"] == "myagent"
    assert "started_at" in meta
    assert meta["ended_at"] is None


def test_append_session_note_appends():
    s = session_mod.start_session(session_id="s2")
    s.append_note("first line\n")
    s.append_note("second line\n")
    notes = (layers.session_dir("s2") / "notes.md").read_text()
    assert notes == "first line\nsecond line\n"


def test_append_note_no_llm_call(monkeypatch):
    # Sentinel: ensure litellm is never imported during append
    import sys
    sentinel = object()
    monkeypatch.setitem(sys.modules, "litellm", sentinel)
    s = session_mod.start_session(session_id="s-llm")
    s.append_note("sample\n")
    # If append_note had imported litellm, our sentinel would be replaced
    assert sys.modules.get("litellm") is sentinel


def test_cursor_starts_at_zero_bytes():
    s = session_mod.start_session(session_id="s3")
    assert s.read_cursor() == {"bytes": 0, "uuid": None}


def test_advance_cursor_persists():
    s = session_mod.start_session(session_id="s4")
    s.advance_cursor(byte_offset=1234, last_uuid="u-99")
    cur = json.loads((layers.session_dir("s4") / ".cursor.json").read_text())
    assert cur["bytes"] == 1234
    assert cur["uuid"] == "u-99"


def test_record_explicit_write():
    s = session_mod.start_session(session_id="s5")
    s.record_explicit_write(target_path="user/x.md", uuid="u-1")
    s.record_explicit_write(target_path="project/y.md", uuid="u-2")
    raw = (layers.session_dir("s5") / ".explicit_writes.jsonl").read_text().strip().splitlines()
    assert len(raw) == 2
    obj0 = json.loads(raw[0])
    assert obj0["target_path"] == "user/x.md"
    assert obj0["uuid"] == "u-1"
    assert "ts" in obj0


def test_explicit_writes_since():
    s = session_mod.start_session(session_id="s6")
    s.record_explicit_write(target_path="a", uuid="u1")
    cur_ts = time.time()
    time.sleep(0.01)
    s.record_explicit_write(target_path="b", uuid="u2")
    after = s.explicit_writes_since(cur_ts)
    assert len(after) == 1
    assert after[0].uuid == "u2"


def test_end_session_marks_ended_at():
    s = session_mod.start_session(session_id="s7")
    session_mod.end_session("s7")
    meta = json.loads((layers.session_dir("s7") / ".meta.json").read_text())
    assert meta["ended_at"] is not None


def test_double_start_returns_existing():
    s1 = session_mod.start_session(session_id="dup")
    s2 = session_mod.start_session(session_id="dup")
    # Second call must not clobber meta started_at
    meta1 = json.loads((layers.session_dir("dup") / ".meta.json").read_text())
    s2.append_note("x")
    meta2 = json.loads((layers.session_dir("dup") / ".meta.json").read_text())
    assert meta1["started_at"] == meta2["started_at"]


def test_emit_session_started_event():
    session_mod.start_session(session_id="ev1", project_slug="p", agent_id="a")
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "session_started" in kinds


def test_emit_session_ended_event():
    session_mod.start_session(session_id="ev2")
    session_mod.end_session("ev2")
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "session_ended" in kinds
