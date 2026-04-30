from __future__ import annotations
import pytest
from mnemosyne import _beta_agent as ba, layers, Mnemosyne


@pytest.fixture
def m_with_data(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    m = Mnemosyne()
    m.write("topic-foo.md", "the foo is bar", description="foo notes", tags=["x"])
    m.write("topic-baz.md", "baz exists", description="baz notes", tags=["y"])
    return m


def test_tool_list_memories_project(m_with_data):
    items = ba.tool_list_memories(layer="project", slug="abc")
    assert isinstance(items, list)


def test_tool_list_memories_uses_correct_dir(m_with_data, monkeypatch):
    """Stub layers.project_memory_dir to return the v1 dir so we can verify
    the tool reads from the right place."""
    from mnemosyne import paths as _paths
    actual_dir = _paths.memory_dir()
    monkeypatch.setattr(layers, "project_memory_dir", lambda slug: actual_dir)

    items = ba.tool_list_memories(layer="project", slug="anything")
    names = [i["filename"] for i in items]
    assert "topic-foo.md" in names


def test_tool_read_memory(m_with_data, monkeypatch):
    from mnemosyne import paths as _paths
    actual_dir = _paths.memory_dir()
    monkeypatch.setattr(layers, "project_memory_dir", lambda slug: actual_dir)

    content = ba.tool_read_memory(slug="x", path="topic-foo.md")
    assert "the foo is bar" in content


def test_tool_read_memory_missing(monkeypatch, tmp_path):
    """Reading a nonexistent file returns an error string."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    out = ba.tool_read_memory(slug="x", path="nope.md")
    assert "error" in out.lower() or "not found" in out.lower()


def test_tool_search_memory(m_with_data, monkeypatch):
    """tool_search_memory delegates to v1 retrieval."""
    hits = ba.tool_search_memory(mnemosyne_instance=m_with_data, query="foo", top_k=5)
    assert isinstance(hits, list)
    assert any(
        "foo" in (h.get("path") or h.get("snippet") or h.get("content") or "")
        for h in hits
    )
