"""Tests for dogfood-driven UX fixes."""
import io
import sys


def test_bootstrap_no_litellm_noise_when_no_api_key(tmp_path, monkeypatch, capfd):
    """Running bootstrap without LLM config should produce clean stderr."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    from mnemosyne import Mnemosyne
    from mnemosyne import context, tiers

    m = Mnemosyne()
    eid = m.write("user-test.md", "hello world", description="t")
    # Force tier generation, which would trigger LLM if configured
    tiers.get_l0(eid, "hello world")
    prompt = context.bootstrap(budget_tokens=500)
    assert prompt

    captured = capfd.readouterr()
    # No litellm error spam
    assert "litellm" not in captured.err.lower()
    assert "Give Feedback" not in captured.err


def test_cli_search_rank_display_is_human_readable(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne().write("user-x.md", "alpha beta gamma", description="t")
    import subprocess, os
    env = os.environ.copy()
    env["MNEMOSYNE_ROOT"] = str(tmp_path)
    result = subprocess.run(
        [".venv/bin/mnemosyne", "search", "alpha"],
        capture_output=True, text=True, env=env,
        cwd="/Users/bamboo/Githubs/mnemosyne",
    )
    assert result.returncode == 0
    # No scientific notation in displayed rank
    assert "e+" not in result.stdout.lower()
    assert "e-" not in result.stdout.lower()
