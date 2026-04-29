"""Tests for export and reindex (dual-track storage invariants)."""
import shutil
from pathlib import Path


def test_export_excludes_derived(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path / "src_root"))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-test.md", "hello", description="test")
    target = tmp_path / "export_dest"
    m.export(target)
    # Markdown copied
    assert (target / "memory" / "user-test.md").exists()
    # SQLite NOT copied
    assert not list(target.glob("**/*.db"))
    # .tiers/ NOT copied
    assert not (target / "memory" / ".tiers").exists()


def test_export_includes_relations_json(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path / "src_root"))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    m = Mnemosyne()
    m.write("user-a.md", "a", description="a")
    m.write("user-b.md", "b", description="b")
    relations.add_relation("idA", "idB", rel_type="references")
    target = tmp_path / "export_dest"
    m.export(target)
    assert (target / "memory" / ".relations.json").exists()
