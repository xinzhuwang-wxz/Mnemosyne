from __future__ import annotations
import json, pytest
from mnemosyne import paths, layers
from mnemosyne._tasks import freshness as freshness_task


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def test_run_freshness_no_entries():
    """Running on an empty store must not crash; emits event."""
    freshness_task.run()
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "freshness_recomputed" in kinds


def test_run_freshness_emits_count(monkeypatch):
    """Event payload includes entries_recomputed count."""
    from mnemosyne._tasks import freshness as _f
    monkeypatch.setattr(_f, "_recompute_for_root", lambda root: 7)
    freshness_task.run()
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "freshness_recomputed"
    assert last["entries_recomputed"] == 7


def test_register_default_task():
    """The module exposes a `default_task()` factory matching scheduler.ScheduledTask."""
    t = freshness_task.default_task()
    assert t.name == "freshness"
    assert t.min_interval_seconds > 0
