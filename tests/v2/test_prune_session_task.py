from __future__ import annotations
import json, time, os, pytest
from mnemosyne import paths, layers, session as session_mod
from mnemosyne._tasks import prune_session as prune_task


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def _mk_session(sid: str, *, ended_days_ago: float | None, mtime_days_ago: float):
    s = session_mod.start_session(session_id=sid)
    s.append_note("note\n")
    if ended_days_ago is not None:
        meta = json.loads(s.meta_path.read_text())
        from datetime import datetime, timedelta, timezone
        meta["ended_at"] = (datetime.now(timezone.utc) - timedelta(days=ended_days_ago)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        s.meta_path.write_text(json.dumps(meta))
    past = time.time() - mtime_days_ago * 86400
    os.utime(s.dir, (past, past))
    for child in s.dir.iterdir():
        os.utime(child, (past, past))
    return s.dir


def test_prunes_ended_session_past_retention():
    sd = _mk_session("old-ended", ended_days_ago=8.0, mtime_days_ago=8.0)
    assert sd.exists()
    prune_task.run(retention_days=7, orphan_days=30)
    assert not sd.exists()


def test_keeps_recent_ended_session():
    sd = _mk_session("recent-ended", ended_days_ago=3.0, mtime_days_ago=3.0)
    prune_task.run(retention_days=7, orphan_days=30)
    assert sd.exists()


def test_keeps_active_session():
    sd = _mk_session("active", ended_days_ago=None, mtime_days_ago=2.0)
    prune_task.run(retention_days=7, orphan_days=30)
    assert sd.exists()


def test_prunes_orphan_session_past_orphan_days():
    sd = _mk_session("orphan", ended_days_ago=None, mtime_days_ago=35.0)
    prune_task.run(retention_days=7, orphan_days=30)
    assert not sd.exists()


def test_emits_event_with_count():
    _mk_session("e1", ended_days_ago=10.0, mtime_days_ago=10.0)
    _mk_session("e2", ended_days_ago=10.0, mtime_days_ago=10.0)
    prune_task.run(retention_days=7, orphan_days=30)
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "prune_session_completed"
    assert last["pruned"] >= 2


def test_default_task():
    t = prune_task.default_task()
    assert t.name == "prune_session"
    assert t.min_interval_seconds > 0
