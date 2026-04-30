# tests/v2/test_cli_doctor.py
from __future__ import annotations
import pytest
from typer.testing import CliRunner
from mnemosyne.cli import app


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return CliRunner()


def test_doctor_runs_clean(runner):
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    out = result.stdout
    assert "Mnemosyne" in out
    assert "version" in out.lower()


def test_doctor_reports_migration_status(runner):
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    out = result.stdout.lower()
    assert "migration" in out or "migrated" in out


def test_doctor_reports_scheduled_tasks(runner):
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    out = result.stdout.lower()
    # The 4 v2.0-beta default tasks should be listed
    for name in ("freshness", "prune_session", "compact", "dream"):
        assert name in out


def test_doctor_reports_claude_code_hook_status(runner, tmp_path, monkeypatch):
    """If hooks are installed, doctor reports them."""
    runner.invoke(app, ["setup-claude-code"])
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    out = result.stdout.lower()
    assert "claude" in out or "hook" in out


def test_doctor_json_output(runner):
    """Machine-readable mode for scripting."""
    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0
    import json
    data = json.loads(result.stdout)
    assert "version" in data
    assert "registered_tasks" in data
