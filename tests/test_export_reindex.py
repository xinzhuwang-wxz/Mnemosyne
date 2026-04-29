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


def test_reindex_rebuilds_from_markdown(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.store import fts
    m = Mnemosyne()
    m.write("user-a.md", "alpha", description="a")
    m.write("user-b.md", "beta", description="b")

    # Wipe SQLite
    from mnemosyne.paths import index_db
    index_db().unlink()

    # Reindex
    file_count, entry_count = m.reindex(from_markdown=True)
    assert file_count == 2
    assert entry_count == 2

    # Verify search works
    results = m.search("alpha")
    assert any("alpha" in r["content"].lower() for r in results)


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


def test_cli_fsck_zero_exit_on_clean_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne().write("user-x.md", "x", description="x")
    import subprocess, os
    env = os.environ.copy()
    env["MNEMOSYNE_ROOT"] = str(tmp_path)
    result = subprocess.run([".venv/bin/mnemosyne", "fsck"], capture_output=True, text=True, env=env)
    assert result.returncode == 0
