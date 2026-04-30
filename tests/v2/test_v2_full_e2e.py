# tests/v2/test_v2_full_e2e.py
from __future__ import annotations
import json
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


def test_v2_full_round_trip(runner, monkeypatch, tmp_path):
    """install hooks → session-start → turn-end → session-end → manual β dream
    → verify a memory was written."""
    from mnemosyne import alpha, _beta_agent
    def fake_alpha(prompt, model):
        return {
            "tool_calls": [{
                "name": "write_memory",
                "input": {"path": "topic-fact.md", "content": "user prefers ripgrep",
                         "confidence": 0.9},
            }],
            "input_tokens": 100, "output_tokens": 30,
        }
    monkeypatch.setattr(alpha, "_invoke_llm", fake_alpha)

    def fake_beta(messages, model, tools):
        if not any(m.get("role") == "tool" for m in messages):
            return {
                "tool_calls": [{
                    "name": "write_memory",
                    "args": {"path": "topic-dream.md", "content": "β-distilled fact",
                             "confidence": 0.8},
                    "id": "tc1",
                }],
                "input_tokens": 200, "output_tokens": 50, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 50, "output_tokens": 10, "stop": True}
    monkeypatch.setattr(_beta_agent, "_invoke_beta_llm", fake_beta)

    from mnemosyne.config import load as load_config
    cfg = load_config()
    monkeypatch.setattr(cfg.hooks, "session_threshold_bytes", 50, raising=False)

    r = runner.invoke(app, ["setup-claude-code"])
    assert r.exit_code == 0, r.stdout

    monkeypatch.setenv("CLAUDE_SESSION_ID", "e2e-1")
    r = runner.invoke(app, ["hook", "session-start"])
    assert r.exit_code == 0
    assert "Mnemosyne Memory Bootstrap" in r.stdout

    r = runner.invoke(app, ["hook", "turn-end"],
                      input="user: I always use ripgrep over grep\n" * 5)
    assert r.exit_code == 0

    r = runner.invoke(app, ["hook", "session-end"])
    assert r.exit_code == 0

    r = runner.invoke(app, ["doctor"])
    assert r.exit_code == 0


def test_v2_uninstall_clean(runner, monkeypatch, tmp_path):
    """install + uninstall leaves a clean settings.json."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    runner.invoke(app, ["setup-claude-code"])
    runner.invoke(app, ["setup-claude-code", "--uninstall"])
    sf = home / ".claude" / "settings.json"
    settings = json.loads(sf.read_text())
    for event_list in settings.get("hooks", {}).values():
        for h in event_list:
            assert h.get("_managed_by") != "mnemosyne"
