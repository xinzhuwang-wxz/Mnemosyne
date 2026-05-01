from __future__ import annotations
import time, pytest
from mnemosyne import Mnemosyne


def _populate(m, layer="project"):
    m.write("topic-a.md", "alpha content", description="topic A", tags=["x"])
    time.sleep(0.05)
    cutoff = time.time()
    time.sleep(0.05)
    m.write("topic-b.md", "beta content", description="topic B", tags=["x"])
    return cutoff


@pytest.fixture
def m_v2(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_search_since_returns_only_newer(m_v2):
    cutoff = _populate(m_v2)
    hits = m_v2.search_since(cutoff)
    paths = [h.get("path") or h.get("file") for h in hits]
    assert any("topic-b" in p for p in paths)
    assert not any("topic-a" in p for p in paths)


def test_search_since_zero_returns_all(m_v2):
    _populate(m_v2)
    hits = m_v2.search_since(0)
    assert len(hits) >= 2


def test_search_since_top_k(m_v2):
    _populate(m_v2)
    hits = m_v2.search_since(0, top_k=1)
    assert len(hits) == 1
