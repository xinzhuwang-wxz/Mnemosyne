from __future__ import annotations
import json, time, pytest
from mnemosyne import events


def test_emit_writes_jsonline(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    events.emit("session_started", sid="abc", slug="my-app")
    raw = (tmp_path / ".events.jsonl").read_text().strip()
    obj = json.loads(raw)
    assert obj["kind"] == "session_started"
    assert obj["sid"] == "abc"
    assert obj["slug"] == "my-app"
    assert "ts" in obj


def test_emit_appends(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    events.emit("a")
    events.emit("b")
    lines = (tmp_path / ".events.jsonl").read_text().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["kind"] == "a"
    assert json.loads(lines[1])["kind"] == "b"


def test_rotation_at_threshold(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.setattr(events, "MAX_EVENTS_BYTES", 200)
    for i in range(20):
        events.emit("filler", payload="x" * 50, idx=i)
    rotated = list(tmp_path.glob(".events.*.jsonl"))
    assert len(rotated) >= 1
    cur = (tmp_path / ".events.jsonl").read_text()
    assert len(cur) < 1000


def test_rotation_keeps_at_most_5(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.setattr(events, "MAX_EVENTS_BYTES", 100)
    monkeypatch.setattr(events, "MAX_ROTATIONS", 3)
    for i in range(50):
        events.emit("x", idx=i, pad="y" * 80)
        time.sleep(0.001)
    rotated = list(tmp_path.glob(".events.*.jsonl"))
    assert len(rotated) <= 3


def test_emit_handles_unicode(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    events.emit("user_msg", text="你好")
    obj = json.loads((tmp_path / ".events.jsonl").read_text().strip())
    assert obj["text"] == "你好"


def test_rotation_no_filename_collision_under_burst(tmp_path, monkeypatch):
    """Rapid rotations (no sleep) must produce distinct filenames so a prior
    rotation isn't clobbered by os.replace."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.setattr(events, "MAX_EVENTS_BYTES", 50)
    monkeypatch.setattr(events, "MAX_ROTATIONS", 50)  # don't prune
    for i in range(30):
        events.emit("burst", idx=i, pad="z" * 60)
    rotated = list(tmp_path.glob(".events.*.jsonl"))
    # At least 2 distinct rotated files must exist (burst forces multiple rotations
    # within microseconds; without %f they'd collide on second-granularity)
    assert len(rotated) >= 2, f"expected ≥2 distinct rotated files, got {len(rotated)}"
    assert len({p.name for p in rotated}) == len(rotated)  # all unique
