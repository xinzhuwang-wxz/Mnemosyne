"""Tests for OpenChronicle → Mnemosyne migration."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mnemosyne.migrate.openchronicle import run

FIXTURE = Path(__file__).parent / "fixtures" / "oc_store_small"


@pytest.fixture
def oc_fixture(tmp_path):
    """Copy the bundled OC fixture to a writable location."""
    dest = tmp_path / "oc"
    shutil.copytree(FIXTURE, dest)
    return dest


def test_dry_run_lists_files_without_writing(tmp_mnemo, oc_fixture):
    report = run(oc_fixture, dry_run=True, mnemosyne=tmp_mnemo)
    assert report.dry_run is True
    assert "user-preferences.md" in report.files_planned
    assert "project-openchronicle-memory.md" in report.files_planned
    assert "event-2026-04-29.md" in report.files_planned
    assert "index.md" not in report.files_planned  # explicitly skipped
    assert report.files_copied == []
    assert report.reindexed is False


def test_run_copies_valid_files(tmp_mnemo, oc_fixture):
    report = run(oc_fixture, mnemosyne=tmp_mnemo)
    assert "user-preferences.md" in report.files_copied
    assert "project-openchronicle-memory.md" in report.files_copied
    assert "event-2026-04-29.md" in report.files_copied
    assert "badname-no-prefix.md" in report.skipped_invalid_prefix
    assert report.reindexed is True


def test_migrated_entries_are_searchable(tmp_mnemo, oc_fixture):
    run(oc_fixture, mnemosyne=tmp_mnemo)
    results = tmp_mnemo.search("Feishu")
    assert results, "migrated content should surface via search"


def test_provenance_walks_migrated_entries(tmp_mnemo, oc_fixture):
    run(oc_fixture, mnemosyne=tmp_mnemo)
    links = tmp_mnemo.history.why("Feishu")
    assert links, "history.why should find at least one migrated entry"


def test_idempotent_skip_existing(tmp_mnemo, oc_fixture):
    run(oc_fixture, mnemosyne=tmp_mnemo)
    second = run(oc_fixture, mnemosyne=tmp_mnemo)
    assert second.files_copied == []
    assert "user-preferences.md" in second.skipped_exists


def test_missing_oc_root_raises(tmp_mnemo, tmp_path):
    with pytest.raises(FileNotFoundError):
        run(tmp_path / "no-such-thing", mnemosyne=tmp_mnemo)


def test_missing_memory_dir_raises(tmp_mnemo, tmp_path):
    bogus = tmp_path / "bogus_oc"
    bogus.mkdir()
    with pytest.raises(FileNotFoundError):
        run(bogus, mnemosyne=tmp_mnemo)


def test_relations_copied_when_only_in_source(tmp_mnemo, oc_fixture):
    rel = oc_fixture / ".relations.json"
    rel.write_text('{"version": 1, "relations": []}')
    report = run(oc_fixture, mnemosyne=tmp_mnemo)
    assert report.relations_copied is True


def test_summary_text_includes_counts(tmp_mnemo, oc_fixture):
    report = run(oc_fixture, mnemosyne=tmp_mnemo)
    text = report.summary()
    assert "copied" in text
    assert str(len(report.files_copied)) in text
