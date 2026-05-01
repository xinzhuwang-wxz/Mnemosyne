# tests/v2/test_claude_code_hooks.py
from __future__ import annotations
import json
import pytest
from pathlib import Path


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


def test_install_creates_settings_with_three_hooks(fake_home):
    from mnemosyne import _claude_code_hooks as cch
    cch.install()
    sf = fake_home / ".claude" / "settings.json"
    assert sf.exists()
    settings = json.loads(sf.read_text())
    hooks = settings["hooks"]
    for event in ("SessionStart", "Stop", "SessionEnd"):
        assert event in hooks
        managed = [block for block in hooks[event] if block.get("_managed_by") == "mnemosyne"]
        assert len(managed) == 1
        # Matcher block contract: matcher field present, hooks array with at least one command
        assert managed[0]["matcher"] == ""
        inner = managed[0]["hooks"]
        assert isinstance(inner, list) and len(inner) >= 1
        cmd = inner[0]["command"]
        assert "mnemosyne" in cmd
        assert any(cmd.endswith(suf) for suf in ("session-start", "turn-end", "session-end"))


def test_install_idempotent(fake_home):
    from mnemosyne import _claude_code_hooks as cch
    cch.install()
    cch.install()  # second call must not duplicate entries
    sf = fake_home / ".claude" / "settings.json"
    settings = json.loads(sf.read_text())
    for event in ("SessionStart", "Stop", "SessionEnd"):
        managed = [h for h in settings["hooks"][event] if h.get("_managed_by") == "mnemosyne"]
        assert len(managed) == 1


def test_install_preserves_user_hooks(fake_home):
    """Existing non-managed hooks must survive install."""
    from mnemosyne import _claude_code_hooks as cch
    sf = fake_home / ".claude" / "settings.json"
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps({
        "hooks": {
            "SessionStart": [
                {"type": "command", "command": "echo hi"},
            ],
        },
    }))
    cch.install()
    settings = json.loads(sf.read_text())
    hooks = settings["hooks"]["SessionStart"]
    # User's hook still present
    assert any(h.get("command") == "echo hi" for h in hooks)
    # Mnemosyne's hook also present
    assert any(h.get("_managed_by") == "mnemosyne" for h in hooks)


def test_uninstall_removes_only_managed_entries(fake_home):
    from mnemosyne import _claude_code_hooks as cch
    sf = fake_home / ".claude" / "settings.json"
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps({
        "hooks": {
            "SessionStart": [
                {"type": "command", "command": "echo hi"},
            ],
        },
    }))
    cch.install()
    cch.uninstall()
    settings = json.loads(sf.read_text())
    hooks = settings["hooks"].get("SessionStart", [])
    # User hook still there
    assert any(h.get("command") == "echo hi" for h in hooks)
    # Managed entry removed
    assert not any(h.get("_managed_by") == "mnemosyne" for h in hooks)


def test_install_dry_run_returns_diff(fake_home):
    from mnemosyne import _claude_code_hooks as cch
    diff = cch.install(dry_run=True)
    assert isinstance(diff, dict)
    assert "would_add" in diff
    sf = fake_home / ".claude" / "settings.json"
    # Dry run does NOT write the file
    assert not sf.exists()
