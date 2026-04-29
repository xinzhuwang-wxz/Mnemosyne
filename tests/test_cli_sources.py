"""Tests for ``mnemosyne sources`` and ``mnemosyne screen`` CLI commands."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from mnemosyne.cli import app

runner = CliRunner()


def test_sources_list_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    result = runner.invoke(app, ["sources", "list"])
    assert result.exit_code == 0
    assert "No sources registered" in result.output


def test_sources_health_empty_human(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    result = runner.invoke(app, ["sources", "health"])
    assert result.exit_code == 0
    assert "No sources registered" in result.output


def test_sources_health_empty_json(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    result = runner.invoke(app, ["sources", "health", "--json"])
    assert result.exit_code == 0
    parsed = json.loads(result.output.strip())
    assert parsed == {}


def test_sources_start_stop_no_sources(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    r = runner.invoke(app, ["sources", "start"])
    assert r.exit_code == 0
    r = runner.invoke(app, ["sources", "stop"])
    assert r.exit_code == 0


def test_screen_without_mac_source_installed(tmp_path, monkeypatch):
    """If ``mnemosyne_source_mac`` is missing, ``screen`` exits 1 with a hint."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    # Force the import to fail by inserting a sentinel that raises.
    import sys

    monkeypatch.setitem(sys.modules, "mnemosyne_source_mac", None)
    result = runner.invoke(app, ["screen"])
    assert result.exit_code == 1
    assert "mnemosyne-source-mac" in result.output


def test_screen_no_watch_flag_when_installed(tmp_path, monkeypatch):
    """When the package is installed but --watch is omitted, just hint."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    import sys
    import types

    mod = types.ModuleType("mnemosyne_source_mac")
    monkeypatch.setitem(sys.modules, "mnemosyne_source_mac", mod)
    result = runner.invoke(app, ["screen"])
    assert result.exit_code == 0
    assert "--watch" in result.output
