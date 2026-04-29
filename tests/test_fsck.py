"""Tests for the storage invariant checker."""
import pytest


def test_fsck_clean_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-test.md", "hello", description="test", tags=["t"])
    report = m.fsck()
    assert report.ok is True
    assert all(c.passed for c in report.checks)


def test_fsck_detects_fts_drift(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.store import fts
    m = Mnemosyne()
    m.write("user-test.md", "hello", description="test")
    # Manually corrupt FTS5: delete a row
    conn = fts.connect()
    conn.execute("DELETE FROM entries")
    conn.commit()
    conn.close()
    report = m.fsck()
    assert report.ok is False
    assert any("entry" in c.name.lower() and not c.passed for c in report.checks)


def test_fsck_detects_index_md_drift(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-a.md", "a", description="a")
    m.write("user-b.md", "b", description="b")
    m.rebuild_memory_index()
    # Delete .index.md (lives at store root, not memory/)
    from mnemosyne.paths import root
    (root() / ".index.md").unlink()
    report = m.fsck()
    assert report.ok is False
