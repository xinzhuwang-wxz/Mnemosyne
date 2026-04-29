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
