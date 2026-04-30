from __future__ import annotations
import json, pytest
from mnemosyne import paths, layers
from mnemosyne._tasks import compact as compact_task


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def test_run_compact_emits_event(monkeypatch):
    """Stub v1 compact_all to confirm it's called and event recorded.

    v1's compact_all returns list[CompactionStats]. We count list length.
    """
    called = {"n": 0}
    def fake_compact_all(*args, **kwargs):
        called["n"] += 1
        return [object(), object(), object()]
    monkeypatch.setattr("mnemosyne.compact.compact_all", fake_compact_all)

    compact_task.run()

    assert called["n"] == 1
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "compact_completed"
    assert last["files_compacted"] == 3


def test_run_compact_handles_failure(monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("disk error")
    monkeypatch.setattr("mnemosyne.compact.compact_all", boom)

    compact_task.run()
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "compact_failed"


def test_default_task():
    t = compact_task.default_task()
    assert t.name == "compact"
    assert t.min_interval_seconds > 0
