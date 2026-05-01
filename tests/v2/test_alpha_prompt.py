from __future__ import annotations
import pytest
from mnemosyne import _alpha_prompt as ap


def test_build_prompt_has_required_sections():
    out = ap.build_distill_prompt(
        project_slug="my-app",
        today_iso="2026-04-30",
        project_manifest="- [auth.md](auth.md) — auth notes",
        user_manifest="- [feedback.md](feedback.md) — testing prefs",
        notes_window="user: hi\nagent: hello",
    )
    assert "my-app" in out
    assert "2026-04-30" in out
    assert "auth.md" in out
    assert "feedback.md" in out
    assert "user: hi" in out
    assert 'layer="project"' in out
    assert "Confidence" in out or "confidence" in out
    assert "secret" in out.lower() or "API key" in out


def test_slice_notes_window_full_when_no_cursor():
    notes_path_content = "line 1\nline 2\nline 3\n"
    window = ap.slice_notes_window(notes_path_content, cursor_bytes=0, max_tokens=1000)
    assert "line 1" in window
    assert "line 3" in window


def test_slice_notes_window_skips_below_cursor():
    notes_path_content = "PRE\n" * 50 + "POST\n" * 50
    cursor = len(("PRE\n" * 50).encode("utf-8"))
    window = ap.slice_notes_window(notes_path_content, cursor_bytes=cursor, max_tokens=1000)
    assert "POST" in window
    assert "PRE" not in window


def test_slice_notes_window_token_truncates_tail_kept():
    """When window is too long, keep the TAIL (newest content)."""
    notes = "OLD line\n" * 100 + "NEW tail line\n" * 5
    window = ap.slice_notes_window(notes, cursor_bytes=0, max_tokens=20)
    assert "NEW tail" in window


def test_build_prompt_skip_empty_user_manifest():
    out = ap.build_distill_prompt(
        project_slug="p",
        today_iso="2026-04-30",
        project_manifest="- [a.md](a.md)",
        user_manifest="",
        notes_window="x",
    )
    assert "p" in out
    assert "x" in out


def test_build_manifest_user_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import alpha, layers
    layers.ensure_layer_dirs(slug="abc")
    udir = layers.user_dir()
    (udir / ".index.md").write_text("- [feedback.md](feedback.md) — prefs\n")
    (udir / "feedback.md").write_text("---\ndescription: testing prefs\ntags: []\n---\n")
    manifest = alpha.build_manifest(layer="user")
    assert "feedback.md" in manifest
    assert "testing prefs" in manifest


def test_build_manifest_project_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import alpha, layers
    layers.ensure_layer_dirs(slug="abc")
    pmem = layers.project_memory_dir("abc")
    (pmem / ".index.md").write_text("- [auth.md](auth.md) — auth notes\n")
    (pmem / "auth.md").write_text("---\ndescription: auth\ntags: []\n---\n")
    manifest = alpha.build_manifest(layer="project", slug="abc")
    assert "auth.md" in manifest


def test_build_manifest_empty_layer(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import alpha, layers
    layers.ensure_layer_dirs(slug="abc")
    manifest = alpha.build_manifest(layer="user")
    assert manifest == "" or "_(none)_" in manifest
