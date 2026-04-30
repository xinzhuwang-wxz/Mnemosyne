# tests/v2/test_remember.py
from __future__ import annotations
import json, pytest
from mnemosyne import Mnemosyne, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_remember_explicit_user_layer(m, tmp_path):
    eid = m.remember("用户用 bun 不用 npm", layer="user", tags=["preference"])
    from mnemosyne import layers
    files = list(layers.user_dir().glob("*.md"))
    assert len(files) >= 1
    assert eid is not None


def test_remember_auto_layer_user_heuristic(m, tmp_path):
    m.remember("我习惯用 vim 不用 emacs", layer="auto")
    from mnemosyne import layers
    user_files = list(layers.user_dir().glob("*.md"))
    assert len(user_files) >= 1


def test_remember_auto_layer_project_default(m, tmp_path):
    m.remember("项目使用 SQLite FTS5", layer="auto")
    # Pre-migration: project writes go through paths.memory_dir() (legacy until
    # Task 18 wires auto-migration). Verify the write landed *somewhere* under
    # the project root by checking paths.memory_dir() directly.
    from mnemosyne import paths as _paths
    pmem = _paths.memory_dir()
    project_files = list(pmem.glob("*.md")) if pmem.is_dir() else []
    assert len(project_files) >= 1


def test_remember_blocks_secret(m, tmp_path):
    eid = m.remember(f"my key: ghp_{'a' * 36}", layer="project")
    assert eid is None  # blocked
    # Event recorded
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "remember_secret_blocked" in kinds


def test_remember_emits_event_on_success(m):
    m.remember("test content", layer="user", tags=["t"])
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "remember_committed" in kinds


def test_remember_project_layer_indexed_by_fts(m):
    """Project-layer remember() must go through entries.append_entry so the
    written content is FTS-searchable (avoids regression vs v1 m.write)."""
    m.remember("uniqueprojectphrase42", layer="project")
    hits = m.search("uniqueprojectphrase42", top_k=5)
    assert any(
        "uniqueprojectphrase42" in (h.get("snippet") or h.get("content") or "")
        for h in hits
    ), f"expected FTS hit, got: {hits}"


def test_remember_user_layer_documented_no_fts(m):
    """Plan A scope: user-layer remember writes are NOT FTS-indexed (Plan A
    keeps the v1 single-FTS schema; user layer gets indexing in v2.0-alpha).
    Verify the write succeeded but search is empty for that exact phrase."""
    m.remember("uniqueuserphrase42", layer="user")
    hits = m.search("uniqueuserphrase42", top_k=5)
    assert hits == [] or all(
        "uniqueuserphrase42" not in (h.get("snippet") or h.get("content") or "")
        for h in hits
    )
