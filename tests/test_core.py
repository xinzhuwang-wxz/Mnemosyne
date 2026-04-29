"""Tests for Mnemosyne core functionality."""

import tempfile
from pathlib import Path

import pytest

# Force test store root
import os
os.environ["MNEMOSYNE_ROOT"] = tempfile.mkdtemp(prefix="mnemosyne_test_")


def test_import():
    from mnemosyne import Mnemosyne, __version__
    assert __version__ == "0.1.0"


def test_write_and_read():
    from mnemosyne import Mnemosyne
    m = Mnemosyne()

    entry_id = m.write(
        "user-profile.md",
        "Test user, software engineer.",
        tags=["identity"],
        description="User profile for testing",
    )
    assert entry_id

    result = m.read("user-profile.md")
    assert result["entry_count"] == 1
    assert "Test user" in result["entries"][0]["body"]


def test_search():
    from mnemosyne import Mnemosyne
    m = Mnemosyne()

    m.write("tool-pytest.md", "Pytest is used for testing.", tags=["testing"],
            description="Pytest tool info")
    m.write("user-preferences.md", "User prefers pytest over unittest.", tags=["prefs"],
            description="User testing preferences")

    results = m.search("pytest testing")
    assert len(results) > 0
    assert any("pytest" in r["content"].lower() for r in results)


def test_list_files():
    from mnemosyne import Mnemosyne
    m = Mnemosyne()

    files = m.list_files()
    assert len(files) >= 2


def test_rebuild_index():
    from mnemosyne import Mnemosyne
    m = Mnemosyne()

    file_count, entry_count = m.rebuild_index()
    assert file_count >= 2
    assert entry_count >= 2


def test_supersede():
    from mnemosyne import Mnemosyne
    from mnemosyne.store import entries, fts, files as files_mod

    m = Mnemosyne()
    conn = fts.connect()

    # Create a file with initial entry
    old_id = m.write("topic-test-supersede.md", "Old information.", tags=["test"],
                     description="Test supersede semantics")

    # Supersede it
    new_id = entries.supersede_entry(
        conn, name="topic-test-supersede.md",
        old_entry_id=old_id, new_content="Updated information.",
        reason="Test supersede", tags=["test"],
    )
    conn.close()

    result = m.read("topic-test-supersede.md", tail_n=5)
    entries_list = result["entries"]

    # Should have 2 entries now (old struck + new)
    assert result["entry_count"] == 2


def test_hotness():
    from mnemosyne.hotness import compute_hotness
    from datetime import datetime, timezone, timedelta

    # Recent, high access
    now = datetime.now(timezone.utc)
    score = compute_hotness(100, now.isoformat())
    assert 0.9 < score <= 1.0

    # Old, low access — 30 days with 7-day half-life
    old = now - timedelta(days=30)
    score = compute_hotness(1, old.isoformat())
    assert score < 0.1
