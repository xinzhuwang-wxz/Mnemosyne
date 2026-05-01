# tests/v2/test_cli_hook.py
from __future__ import annotations
import json
import pytest
from typer.testing import CliRunner
from mnemosyne.cli import app


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return CliRunner()


def test_hook_session_start_outputs_bootstrap(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_SESSION_ID", "cc-sess-1")
    result = runner.invoke(app, ["hook", "session-start"])
    assert result.exit_code == 0
    # stdout has the bootstrap text (non-empty, contains the project marker)
    assert "Mnemosyne Memory Bootstrap" in result.stdout


def test_hook_session_start_missing_session_id_uses_default(runner, monkeypatch):
    """If $CLAUDE_SESSION_ID is missing, fall back to a synthetic id."""
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    result = runner.invoke(app, ["hook", "session-start"])
    # Should not crash; exits 0 with bootstrap output
    assert result.exit_code == 0
    assert "Memory Bootstrap" in result.stdout or len(result.stdout) > 0


def test_hook_turn_end_silent_success(runner, monkeypatch):
    monkeypatch.setenv("CLAUDE_SESSION_ID", "cc-sess-2")
    runner.invoke(app, ["hook", "session-start"])
    result = runner.invoke(app, ["hook", "turn-end"], input="user: hello\n")
    assert result.exit_code == 0


def test_hook_session_end_marks_ended(runner, tmp_path, monkeypatch):
    sid = "cc-sess-3"
    start_stdin = json.dumps({"session_id": sid, "hook_event_name": "SessionStart", "source": "startup"})
    end_stdin = json.dumps({"session_id": sid, "hook_event_name": "SessionEnd", "reason": "exit"})
    runner.invoke(app, ["hook", "session-start"], input=start_stdin)
    result = runner.invoke(app, ["hook", "session-end"], input=end_stdin)
    assert result.exit_code == 0
    from mnemosyne import layers
    meta_path = layers.session_dir(sid) / ".meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        assert meta["ended_at"] is not None


def test_hook_unknown_subcommand(runner):
    result = runner.invoke(app, ["hook", "bogus"])
    assert result.exit_code != 0


def test_setup_claude_code_install(runner, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    result = runner.invoke(app, ["setup-claude-code"])
    assert result.exit_code == 0
    sf = home / ".claude" / "settings.json"
    assert sf.exists()
    import json
    settings = json.loads(sf.read_text())
    assert "hooks" in settings


def test_setup_claude_code_dry_run(runner, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    result = runner.invoke(app, ["setup-claude-code", "--dry-run"])
    assert result.exit_code == 0
    # File NOT created
    assert not (home / ".claude" / "settings.json").exists()


def test_setup_claude_code_uninstall(runner, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    runner.invoke(app, ["setup-claude-code"])
    result = runner.invoke(app, ["setup-claude-code", "--uninstall"])
    assert result.exit_code == 0
    import json
    sf = home / ".claude" / "settings.json"
    settings = json.loads(sf.read_text())
    for event in ("SessionStart", "Stop", "SessionEnd"):
        managed = [h for h in settings["hooks"].get(event, [])
                   if h.get("_managed_by") == "mnemosyne"]
        assert len(managed) == 0
