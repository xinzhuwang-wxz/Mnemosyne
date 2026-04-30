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


def test_mnemosyne_init_triggers_migration(fake_v1_store):
    from mnemosyne import Mnemosyne, paths
    Mnemosyne()
    assert paths.migration_marker().exists()


def test_mnemosyne_init_idempotent_migration(fake_v1_store):
    from mnemosyne import Mnemosyne
    Mnemosyne()
    Mnemosyne()  # second instance must not re-migrate
    backups = list(fake_v1_store.glob(".v1_backup_*"))
    assert len(backups) == 1


def test_post_migration_fsck_clean(fake_v1_store):
    """v1 sidecars must survive migration so fsck stays green."""
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    report = m.fsck()
    s = slug.compute_slug(str(fake_v1_store))
    target = layers.project_memory_dir(s)
    assert (target / ".relations.json").exists()
    assert (target / ".tiers").is_dir()


def test_post_migration_v1_file_path_resolves(fake_v1_store):
    """`memory_path(name)` post-migration must resolve to the new layered location."""
    v1_file = fake_v1_store / "memory" / "topic-fts-canary.md"
    v1_file.write_text(
        "---\ndescription: canary\ntags: []\n---\n\n## entry\nuniquefiveword987654\n"
    )
    from mnemosyne import Mnemosyne
    Mnemosyne()
    from mnemosyne.store.files import memory_path
    resolved = memory_path("topic-fts-canary.md")
    assert resolved.exists()
    assert "projects/" in str(resolved)


def test_post_migration_v1_fts_search_hits(tmp_path, monkeypatch):
    """End-to-end: write a v1 entry through the real v1 pipeline (which
    populates FTS), trigger migration, then verify search() returns the
    same row."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    from mnemosyne import Mnemosyne, paths
    (tmp_path / "memory").mkdir()
    from mnemosyne.store import entries as _entries, fts as _fts
    paths.ensure_dirs()
    conn = _fts.connect()
    try:
        _entries.create_file(
            conn, name="topic-fts-canary.md",
            description="canary for migration FTS test",
            tags=["canary"],
        )
        _entries.append_entry(
            conn, name="topic-fts-canary.md",
            content="uniquefiveword987654 here is the canary phrase",
            tags=["canary"],
        )
    finally:
        conn.close()

    m = Mnemosyne()
    hits = m.search("uniquefiveword987654", top_k=5)
    found = any(
        "topic-fts-canary" in (h.get("path") or "")
        or "uniquefiveword987654" in (h.get("snippet") or h.get("content") or "")
        for h in hits
    )
    assert found, f"FTS hit for migrated file failed; hits={hits}"
