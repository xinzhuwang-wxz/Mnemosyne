from __future__ import annotations
import json, os, pytest
from pathlib import Path
from mnemosyne.migrate import v2_layered
from mnemosyne import paths, layers, slug


@pytest.fixture
def fake_v1_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    v1_mem = tmp_path / "memory"
    v1_mem.mkdir()
    (v1_mem / "user-prefs.md").write_text("---\ndescription: test\ntags: []\n---\n")
    (v1_mem / "project-foo.md").write_text("---\ndescription: foo\ntags: []\n---\n")
    (v1_mem / ".tiers").mkdir()
    (v1_mem / ".tiers" / "L1.md").write_text("legacy tier summary")
    (v1_mem / ".relations.json").write_text('{"edges": []}')
    yield tmp_path


def test_no_v1_store_writes_marker(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    result = v2_layered.run_if_needed()
    assert result.status == "no_v1"
    marker = paths.migration_marker().read_text()
    assert json.loads(marker)["status"] == "no_v1"


def test_idempotent(fake_v1_store, monkeypatch):
    r1 = v2_layered.run_if_needed()
    assert r1.status == "migrated"
    r2 = v2_layered.run_if_needed()
    assert r2.status == "already_migrated"


def test_copies_to_project_layer(fake_v1_store):
    r = v2_layered.run_if_needed()
    s = slug.compute_slug(str(fake_v1_store))
    target = layers.project_memory_dir(s)
    assert (target / "user-prefs.md").exists()
    assert (target / "project-foo.md").exists()


def test_v1_dir_renamed_to_backup(fake_v1_store):
    v2_layered.run_if_needed()
    backups = list(fake_v1_store.glob(".v1_backup_*"))
    assert len(backups) == 1
    assert (backups[0] / "user-prefs.md").exists()
    assert not (fake_v1_store / "memory").exists()


def test_sidecars_preserved_in_migration(fake_v1_store):
    """v1 sidecars (.tiers/, .relations.json) must survive — fsck and
    relations modules depend on them post-migration."""
    v2_layered.run_if_needed()
    s = slug.compute_slug(str(fake_v1_store))
    target = layers.project_memory_dir(s)
    assert (target / ".tiers" / "L1.md").exists()
    assert (target / ".relations.json").exists()


def test_marker_records_count(fake_v1_store):
    v2_layered.run_if_needed()
    marker = json.loads(paths.migration_marker().read_text())
    assert marker["status"] == "migrated"
    assert marker["entries"] == 2  # only top-level *.md counted (sidecars excluded)
    assert "to" in marker
    assert "ts" in marker


def test_emit_event(fake_v1_store):
    v2_layered.run_if_needed()
    ev_lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in ev_lines]
    assert "migration_completed" in kinds


def test_failure_keeps_v1_intact(fake_v1_store, monkeypatch):
    """If copy fails mid-way, .migrated_v1 must NOT be written, and v1 dir
    must still exist for retry."""
    def boom(*a, **kw):
        raise OSError("disk full")
    monkeypatch.setattr(v2_layered, "_copy_tree", boom)
    with pytest.raises(OSError):
        v2_layered.run_if_needed()
    assert not paths.migration_marker().exists()
    assert (fake_v1_store / "memory").exists()


def test_memory_dir_redirects_post_migration(fake_v1_store):
    v2_layered.run_if_needed()
    s = slug.compute_slug(str(fake_v1_store))
    expected = layers.project_memory_dir(s)
    assert paths.memory_dir() == expected


def test_memory_dir_legacy_pre_migration(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    # No marker yet
    assert paths.memory_dir() == tmp_path / "memory"
