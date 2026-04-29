"""Tests for relation-aware retrieval."""


def test_expand_relations_zero_unchanged(tmp_path, monkeypatch):
    """expand_relations=0 (default) returns same as no expansion."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    eid_a = m.write("user-a.md", "alpha content", description="a")
    eid_b = m.write("user-b.md", "beta content", description="b")
    from mnemosyne import relations
    relations.add_relation(eid_a, eid_b, rel_type="references")
    r0 = m.search("alpha", expand_relations=0)
    r_default = m.search("alpha")
    assert {x["id"] for x in r0} == {x["id"] for x in r_default}


def test_expand_relations_one_includes_neighbor(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    m = Mnemosyne()
    eid_a = m.write("user-a.md", "alpha content", description="a")
    eid_b = m.write("topic-z.md", "completely different topic", description="z")
    relations.add_relation(eid_a, eid_b, rel_type="references")
    results = m.search("alpha", expand_relations=1)
    ids = {r["id"] for r in results}
    assert eid_b in ids


def test_neighbors_dont_outrank_primary_hits(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    m = Mnemosyne()
    eid_a = m.write("user-a.md", "alpha alpha alpha primary", description="a")
    eid_b = m.write("topic-z.md", "secondary content", description="z")
    relations.add_relation(eid_a, eid_b, rel_type="references")
    results = m.search("alpha", expand_relations=1)
    assert results[0]["id"] == eid_a
