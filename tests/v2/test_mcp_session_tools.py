# tests/v2/test_mcp_session_tools.py
from __future__ import annotations
import pytest


@pytest.fixture
def mcp_server(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    from mnemosyne import mcp_server as ms
    from mnemosyne.config import load as load_config
    return ms.create_server(config=load_config())


def _call_tool(mcp, name: str, **kwargs):
    """Invoke a registered MCP tool by name. Three lookup paths to handle:
    real FastMCP, the local _StubMCP (when mcp[mcp] not installed), and
    legacy attribute styles."""
    # Path 1: real FastMCP exposes registered tools via _tool_manager._tools
    # (each entry is a Tool with a .fn attribute holding the wrapped function).
    tm = getattr(mcp, "_tool_manager", None)
    if tm is not None:
        tools_map = getattr(tm, "_tools", None) or {}
        if name in tools_map:
            tool_obj = tools_map[name]
            fn = getattr(tool_obj, "fn", None) or tool_obj
            return fn(**kwargs)
    # Path 2: _StubMCP (and some FastMCP forks) put a plain dict at _tools / tools.
    tool_fns = getattr(mcp, "_tools", None) or getattr(mcp, "tools", None) or {}
    if hasattr(tool_fns, "items"):
        for n, fn in tool_fns.items():
            if n == name:
                return fn(**kwargs) if callable(fn) else getattr(fn, "fn", fn)(**kwargs)
    # Path 3: dir-walk fallback (oldest)
    for attr in dir(mcp):
        v = getattr(mcp, attr, None)
        if callable(v) and getattr(v, "__name__", "") == name:
            return v(**kwargs)
    raise RuntimeError(f"tool {name!r} not found")


def test_start_session_returns_bootstrap_text(mcp_server):
    out = _call_tool(mcp_server, "start_session", session_id="t1", agent_id="a1")
    # Returns dict with bootstrap text + session_id
    assert isinstance(out, dict)
    assert out["session_id"] == "t1"
    assert "bootstrap" in out
    assert isinstance(out["bootstrap"], str)


def test_end_session_marks_ended(mcp_server, tmp_path):
    _call_tool(mcp_server, "start_session", session_id="t2")
    out = _call_tool(mcp_server, "end_session", session_id="t2")
    assert isinstance(out, dict)
    assert out["session_id"] == "t2"
    # Session meta should now have ended_at set
    import json
    from mnemosyne import layers
    meta = json.loads((layers.session_dir("t2") / ".meta.json").read_text())
    assert meta["ended_at"] is not None


def test_end_session_unknown_returns_error(mcp_server):
    out = _call_tool(mcp_server, "end_session", session_id="never-started")
    # Should not crash; either error string or noop result with status flag
    assert isinstance(out, dict)


def test_append_session_note(mcp_server, tmp_path):
    _call_tool(mcp_server, "start_session", session_id="t3")
    out = _call_tool(mcp_server, "append_session_note",
                     session_id="t3", content="user: hello\n")
    assert out["status"] == "ok"
    from mnemosyne import layers
    notes = (layers.session_dir("t3") / "notes.md").read_text()
    assert "user: hello" in notes


def test_append_session_note_unknown_session(mcp_server):
    out = _call_tool(mcp_server, "append_session_note",
                     session_id="ghost", content="x")
    assert out["status"] == "unknown_session"


def test_remember_writes_user_layer(mcp_server, tmp_path):
    out = _call_tool(mcp_server, "remember",
                     content="我习惯用 ripgrep", layer="auto")
    assert out["status"] == "ok"
    assert "entry_id" in out
    from mnemosyne import layers
    user_files = list(layers.user_dir().glob("*.md"))
    assert len(user_files) >= 1


def test_remember_secret_blocked(mcp_server):
    out = _call_tool(mcp_server, "remember",
                     content=f"key=ghp_{'a' * 36}", layer="project")
    assert out["status"] == "blocked"


def test_consolidate_now_alpha_for_session(mcp_server, monkeypatch):
    """Calling consolidate_now with session_id triggers α distill_sync."""
    captured = {"session": None}
    def fake_distill_sync(*, session, slug, alpha_config):
        captured["session"] = session
        from mnemosyne.alpha import DistillResult
        return DistillResult(applied=1, cursor_advanced=True)
    monkeypatch.setattr("mnemosyne.alpha.distill_sync", fake_distill_sync)

    _call_tool(mcp_server, "start_session", session_id="t-cn")

    out = _call_tool(mcp_server, "consolidate_now", session_id="t-cn")
    assert out["status"] == "ok"
    assert out["mode"] == "alpha"
    assert captured["session"] is not None


def test_consolidate_now_beta_for_slug(mcp_server, monkeypatch):
    """Calling consolidate_now with project_slug triggers β dream."""
    captured = {"slug": None}
    def fake_run_for_slug(*, slug, **kw):
        captured["slug"] = slug
    monkeypatch.setattr("mnemosyne._tasks.dream.run_for_slug", fake_run_for_slug)

    out = _call_tool(mcp_server, "consolidate_now", project_slug="myproj")
    assert out["status"] == "ok"
    assert out["mode"] == "beta"
    assert captured["slug"] == "myproj"


def test_consolidate_now_no_args_returns_error(mcp_server):
    out = _call_tool(mcp_server, "consolidate_now")
    assert out["status"] == "error"
