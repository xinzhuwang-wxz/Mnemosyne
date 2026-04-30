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


def test_cli_compact_command_handles_list_return(monkeypatch, tmp_path):
    """Regression: cli compact() must aggregate list[CompactionStats], not treat it as one object.

    Before the fix, accessing stats.entries_before on a list raised AttributeError.
    """
    from typer.testing import CliRunner
    from mnemosyne.cli import app

    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))

    from mnemosyne.compact import CompactionStats  # type: ignore[attr-defined]

    fake_stats = [
        CompactionStats(path="a.md", entries_before=10, entries_after=5,
                        tokens_before=100, tokens_after=50, tokens_saved=50,
                        superseded_merged=0, fact_loss_ratio=0.0),
        CompactionStats(path="b.md", entries_before=8, entries_after=4,
                        tokens_before=80, tokens_after=40, tokens_saved=40,
                        superseded_merged=0, fact_loss_ratio=0.0),
    ]

    def fake_compact_all(*a, **kw):
        return fake_stats

    monkeypatch.setattr("mnemosyne.compact.compact_all", fake_compact_all)

    runner = CliRunner()
    result = runner.invoke(app, ["compact"])
    assert result.exit_code == 0, result.output
    # Should show aggregated totals: 18 → 9 entries, 90 tokens saved
    assert "18" in result.output
    assert "9" in result.output
    assert "90" in result.output
