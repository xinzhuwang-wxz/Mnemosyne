"""Tests for provenance / why / as_of."""


def test_provenance_walks_supersede_chain(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import provenance
    from mnemosyne.store import entries, fts
    m = Mnemosyne()
    eid_v1 = m.write("topic-x.md", "v1 content", description="t")
    conn = fts.connect()
    eid_v2 = entries.supersede_entry(
        conn, name="topic-x.md", old_entry_id=eid_v1,
        new_content="v2 content", reason="update",
    )
    conn.close()
    tree = provenance.provenance(eid_v2)
    assert tree.entry.id == eid_v2
    assert any(p.id == eid_v1 for p in tree.supersedes_chain)


def test_why_returns_evidence_links(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import provenance
    m = Mnemosyne()
    m.write("user-prefs.md", "User prefers tabs over spaces.", description="prefs")
    links = provenance.why("tabs over spaces")
    assert links
    assert any("tabs" in link.matched_entry.body.lower() for link in links)


def test_as_of_strict_mode_raises_without_git(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.config import Config, GitConfig
    cfg = Config()
    cfg.git = GitConfig(auto_init=False)
    Mnemosyne(config=cfg)
    from mnemosyne import provenance
    from mnemosyne.errors import GitNotAvailable
    import pytest
    with pytest.raises(GitNotAvailable):
        provenance.as_of("2026-01-01", allow_degraded=False)


def test_as_of_degraded_mode_returns_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.config import Config, GitConfig
    cfg = Config()
    cfg.git = GitConfig(auto_init=False)
    m = Mnemosyne(config=cfg)
    m.write("user-old.md", "old fact", description="t")
    from mnemosyne import provenance
    snap = provenance.as_of("2030-01-01", allow_degraded=True)
    assert snap.degraded
    assert any("user-old.md" in p for p in snap.files.keys())
