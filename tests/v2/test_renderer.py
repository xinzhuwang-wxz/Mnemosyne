# tests/v2/test_renderer.py
from __future__ import annotations
import time, pytest
from pathlib import Path
from mnemosyne import renderer, layers, slug, paths


def _seed(tmp_path):
    """Build a sample 3-layer store. Returns slug."""
    s = slug.project_slug()
    layers.ensure_layer_dirs(slug=s)

    # user layer
    (layers.user_dir() / ".index.md").write_text("- [feedback](feedback.md) — testing prefs\n")
    (layers.user_dir() / "feedback.md").write_text(
        "---\ndescription: testing\ntags: []\n---\n\n## entry\nuser prefers bun"
    )

    # project layer
    pmem = layers.project_memory_dir(s)
    (pmem / ".index.md").write_text("- [auth](auth.md) — auth notes\n")
    (pmem / "auth.md").write_text(
        "---\ndescription: auth\ntags: []\n---\n\n## entry\nuses oauth2"
    )

    # set old mtime on user/feedback.md to trigger freshness note
    old = time.time() - 30 * 86400
    import os
    os.utime(layers.user_dir() / "feedback.md", (old, old))
    return s


def test_bootstrap_returns_str(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    out = renderer.bootstrap(total_tokens=2000)
    assert isinstance(out, str)
    assert len(out) > 0


def test_bootstrap_includes_user_section(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    out = renderer.bootstrap()
    assert "User-level" in out or "User" in out
    assert "feedback.md" in out


def test_bootstrap_includes_project_section(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    out = renderer.bootstrap()
    assert "Project" in out or "auth" in out


def test_bootstrap_injects_freshness_for_old_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    out = renderer.bootstrap()
    assert "<system-reminder>" in out
    assert "30 days old" in out


def test_bootstrap_respects_token_budget_roughly(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    short = renderer.bootstrap(total_tokens=200)
    long = renderer.bootstrap(total_tokens=4000)
    # rough: 4 chars ≈ 1 token; budget 200 → ~800 chars; budget 4000 → ~16000 chars
    assert len(short) < len(long)


def test_bootstrap_truncates_index_over_cap(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    s = _seed(tmp_path)
    big_index = "\n".join(f"- [t{i}](t{i}.md) — line {i}" for i in range(300))
    (layers.project_memory_dir(s) / ".index.md").write_text(big_index)
    out = renderer.bootstrap()
    assert "WARNING" in out


def test_bootstrap_empty_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs(slug=slug.project_slug())
    # empty layers
    out = renderer.bootstrap()
    # should not raise; should produce a minimal frame
    assert "Mnemosyne" in out or "Memory" in out or out == "" or "User" in out


def test_bootstrap_no_llm_call(tmp_path, monkeypatch):
    """Bootstrap must never reach litellm. Sentinel-protect to be sure."""
    import sys
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    sentinel = object()
    monkeypatch.setitem(sys.modules, "litellm", sentinel)
    renderer.bootstrap()
    assert sys.modules.get("litellm") is sentinel


def test_v1_context_bootstrap_delegates(tmp_path, monkeypatch):
    """When migration has run, context.bootstrap routes to v2 renderer."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    from mnemosyne import context, layers, slug, paths as _paths
    import json
    s = slug.project_slug()
    layers.ensure_layer_dirs(slug=s)
    (layers.project_memory_dir(s) / ".index.md").write_text("- [x](x.md) — t\n")
    # Plant migration marker so context.bootstrap delegates
    _paths.migration_marker().write_text(json.dumps({"status": "migrated", "slug": s, "ts": "2026-04-30T00:00:00Z"}))
    out = context.bootstrap(budget_tokens=1000)
    assert isinstance(out, str)
    assert len(out) > 0
    # The v2 renderer prefixes with "# Mnemosyne Memory Bootstrap"
    assert "Mnemosyne Memory Bootstrap" in out
