"""Tests for Hermes → Mnemosyne migration."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from mnemosyne.migrate.hermes import remap_prefix, run

FIXTURE = Path(__file__).parent / "fixtures" / "hermes_store_small"


@pytest.fixture
def hermes_fixture(tmp_path):
    dest = tmp_path / "hermes"
    shutil.copytree(FIXTURE, dest)
    return dest


# ── remap_prefix unit tests ──────────────────────────────────────────


def test_remap_prefers_explicit_hint():
    assert remap_prefix("anything", hint_path="user-preferences.md") == "user-preferences.md"


def test_remap_ignores_invalid_hint():
    out = remap_prefix("text without other clues", hint_path="bogus.md")
    assert out != "bogus.md"
    assert any(
        out.startswith(p)
        for p in ("user-", "topic-", "project-", "tool-", "person-", "org-", "event-")
    )


def test_remap_date_to_event():
    assert remap_prefix("Met on 2026-04-15") == "event-2026-04-15.md"


def test_remap_preference_to_user():
    assert remap_prefix("User prefers concise replies") == "user-preferences.md"


def test_remap_org_to_org():
    assert remap_prefix("Team Hermes ships weekly").startswith("org-")


def test_remap_default_topic():
    out = remap_prefix("just an opaque sentence about technology")
    assert out.startswith("topic-")


# ── run() integration ────────────────────────────────────────────────


def test_dry_run_plans_only(tmp_mnemo, hermes_fixture):
    report = run(hermes_fixture, dry_run=True, mnemosyne=tmp_mnemo)
    assert report.dry_run is True
    assert report.memory_facts_planned == 5
    assert report.memory_facts_written == 5
    # Dry run still files things out per-target so the operator can preview
    assert sum(report.routed_to.values()) >= 1


def test_run_imports_user_md(tmp_mnemo, hermes_fixture):
    run(hermes_fixture, mnemosyne=tmp_mnemo)
    results = tmp_mnemo.search("Feishu")
    assert results, "USER.md content should be searchable after migration"
    assert any(r["path"] == "user-profile.md" for r in results)


def test_run_routes_facts_via_oc_hint(tmp_mnemo, hermes_fixture):
    run(hermes_fixture, mnemosyne=tmp_mnemo)
    results = tmp_mnemo.search("miniconda")
    assert any(r["path"] == "user-preferences.md" for r in results)


def test_run_routes_dated_fact_to_event(tmp_mnemo, hermes_fixture):
    run(hermes_fixture, mnemosyne=tmp_mnemo)
    results = tmp_mnemo.search("Alice")
    assert any(r["path"] == "event-2026-04-15.md" for r in results)


def test_idempotent_skips_duplicates(tmp_mnemo, hermes_fixture):
    run(hermes_fixture, mnemosyne=tmp_mnemo)
    second = run(hermes_fixture, mnemosyne=tmp_mnemo)
    assert second.memory_facts_skipped_dup >= 1
    assert second.memory_facts_written == 0


def test_missing_root_raises(tmp_mnemo, tmp_path):
    with pytest.raises(FileNotFoundError):
        run(tmp_path / "nope", mnemosyne=tmp_mnemo)


def test_missing_memories_dir_raises(tmp_mnemo, tmp_path):
    bogus = tmp_path / "bogus_hermes"
    bogus.mkdir()
    with pytest.raises(FileNotFoundError):
        run(bogus, mnemosyne=tmp_mnemo)


def test_summary_is_human_readable(tmp_mnemo, hermes_fixture):
    report = run(hermes_fixture, mnemosyne=tmp_mnemo)
    text = report.summary()
    assert "Hermes migration" in text
    assert "MEMORY.md written" in text
