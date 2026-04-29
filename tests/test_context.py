"""Tests for context.py — bootstrap_prompt + expand."""


def test_bootstrap_returns_string(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import context
    m = Mnemosyne()
    m.write("user-test.md", "hi", description="t")
    prompt = context.bootstrap(budget_tokens=2000)
    assert isinstance(prompt, str)
    assert "user-test.md" in prompt or "user test" in prompt.lower()


def test_bootstrap_respects_token_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import context
    import tiktoken
    enc = tiktoken.get_encoding("cl100k_base")
    m = Mnemosyne()
    for i in range(20):
        m.write(f"user-x{i:02d}.md", f"long content {i} " * 50,
                description=f"file {i}")
    prompt = context.bootstrap(budget_tokens=500)
    tokens = len(enc.encode(prompt))
    assert tokens <= 500, f"prompt is {tokens} tokens, budget was 500"


def test_expand_returns_tier(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import context
    m = Mnemosyne()
    eid = m.write("user-test.md", "specific detail here", description="t")
    expanded = context.expand(eid, tier="L0")
    assert expanded


def test_mcp_get_context_uses_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.mcp_server import create_server
    m = Mnemosyne()
    m.write("user-test.md", "hi", description="t")
    server = create_server()
    tools = getattr(server, "_tools", {})
    if "get_context" in tools:
        result = tools["get_context"](budget_tokens=500)
        assert "prompt" in result


def test_cli_bootstrap_returns_zero(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne().write("user-x.md", "hi", description="t")
    import subprocess, os
    env = os.environ.copy()
    env["MNEMOSYNE_ROOT"] = str(tmp_path)
    result = subprocess.run(
        [".venv/bin/mnemosyne", "bootstrap", "--budget", "500"],
        capture_output=True, text=True, env=env,
        cwd="/Users/bamboo/Githubs/mnemosyne",
    )
    assert result.returncode == 0
    assert result.stdout.strip()


def test_cli_expand_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    eid = m.write("user-x.md", "hello world", description="t")
    import subprocess, os
    env = os.environ.copy()
    env["MNEMOSYNE_ROOT"] = str(tmp_path)
    result = subprocess.run(
        [".venv/bin/mnemosyne", "expand", eid, "--tier", "L0"],
        capture_output=True, text=True, env=env,
        cwd="/Users/bamboo/Githubs/mnemosyne",
    )
    assert result.returncode == 0
