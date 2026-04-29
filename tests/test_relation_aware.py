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


def test_relation_decay_configurable(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.config import Config
    cfg = Config()
    cfg.retrieval.relation_decay = 0.1
    m = Mnemosyne(config=cfg)
    eid_a = m.write("user-a.md", "alpha", description="a")
    eid_b = m.write("user-b.md", "beta", description="b")
    from mnemosyne import relations
    relations.add_relation(eid_a, eid_b, rel_type="references")
    results = m.search("alpha", expand_relations=2)
    ids = [r["id"] for r in results]
    assert eid_a in ids
    if eid_b in ids:
        assert ids.index(eid_b) > ids.index(eid_a)


def test_expand_handles_empty_graph(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "alpha content", description="t")
    results = m.search("alpha", expand_relations=2)
    assert results


def test_expand_handles_cycle(tmp_path, monkeypatch):
    """A->B->A cycle must terminate."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    m = Mnemosyne()
    eid_a = m.write("user-a.md", "alpha", description="a")
    eid_b = m.write("user-b.md", "beta", description="b")
    relations.add_relation(eid_a, eid_b, rel_type="r")
    relations.add_relation(eid_b, eid_a, rel_type="r")  # cycle
    # Must not infinite-loop
    results = m.search("alpha", expand_relations=10)
    ids = {r["id"] for r in results}
    assert eid_a in ids
