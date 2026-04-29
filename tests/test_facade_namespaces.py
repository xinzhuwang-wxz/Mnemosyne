"""Tests for SDK facade namespacing."""


def test_context_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    m.write("user-x.md", "hi", description="t")
    p = m.context.bootstrap(budget_tokens=500)
    assert isinstance(p, str)


def test_history_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    m.write("user-x.md", "hi", description="t")
    links = m.history.why("hi")
    assert isinstance(links, list)


def test_relations_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    rel = m.relations.add("a", "b", rel_type="r")
    assert rel.source_id == "a"
    expanded = m.relations.expand("a", depth=1)
    assert "b" in expanded


def test_git_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()  # auto-inits git
    log = m.git.log()
    assert isinstance(log, list)


def test_flat_methods_still_work(tmp_path, monkeypatch):
    """Backward compat: flat methods continue to function."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    m.write("user-test.md", "old api", description="t")
    results = m.search("old api")
    assert results
