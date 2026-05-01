from __future__ import annotations
import json, pytest
from mnemosyne import _beta_agent as ba, layers, paths


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs(slug="abc")
    yield


def test_tool_write_memory_project_layer():
    result = ba.tool_write_memory(
        slug="abc", path="topic-newfact.md",
        content="this is a fact",
        tags=["t"], confidence=0.8,
    )
    assert "ok" in result.lower() or "written" in result.lower()
    target = layers.project_memory_dir("abc") / "topic-newfact.md"
    assert target.exists()


def test_tool_write_memory_secret_blocked():
    result = ba.tool_write_memory(
        slug="abc", path="topic-leak.md",
        content=f"key=ghp_{'a' * 36}",
        tags=[], confidence=0.9,
    )
    assert "secret" in result.lower() or "blocked" in result.lower()
    target = layers.project_memory_dir("abc") / "topic-leak.md"
    assert not target.exists()
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "beta_secret_blocked" in kinds


def test_tool_write_memory_low_confidence_blocked():
    result = ba.tool_write_memory(
        slug="abc", path="topic-lowc.md",
        content="x", tags=[], confidence=0.3,
        min_confidence=0.6,
    )
    assert "confidence" in result.lower() or "skipped" in result.lower()


def test_tool_supersede_calls_v1(monkeypatch):
    """tool_supersede delegates to entries.supersede_entry."""
    called = {"n": 0, "args": None}
    def fake_supersede(conn, **kw):
        called["n"] += 1
        called["args"] = kw
        return "new-entry-id"
    monkeypatch.setattr("mnemosyne.store.entries.supersede_entry", fake_supersede)

    pmem = layers.project_memory_dir("abc")
    (pmem / "topic-x.md").write_text("---\ndescription: x\ntags: []\n---\n")

    result = ba.tool_supersede(
        slug="abc", path="topic-x.md",
        old_id="oldid", new_content="updated",
        reason="superseded",
    )
    assert called["n"] == 1
    assert called["args"]["old_entry_id"] == "oldid"
    assert "supersede" in result.lower() or "ok" in result.lower()


def test_tool_prune_index_drops_lines():
    pmem = layers.project_memory_dir("abc")
    index = pmem / ".index.md"
    index.write_text("- A\n- B\n- C\n- D\n")

    result = ba.tool_prune_index(slug="abc", line_indices=[1, 3])
    assert index.read_text() == "- A\n- C\n"
    assert "pruned" in result.lower() or "ok" in result.lower()


def test_tool_prune_index_no_index():
    result = ba.tool_prune_index(slug="nonexistent", line_indices=[0])
    assert "error" in result.lower() or "not found" in result.lower()


def test_tool_write_memory_permission_blocked():
    """Layer not allowed for caller='beta' (e.g., user layer) rejected."""
    result = ba.tool_write_memory(
        slug="abc", path="user-x.md",
        content="x", tags=[], confidence=0.9,
        layer="user",
    )
    assert "permission" in result.lower() or "blocked" in result.lower()
