from __future__ import annotations
from pathlib import Path
import os, pytest
from mnemosyne import layers


def test_user_dir_under_root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    assert layers.user_dir() == tmp_path / "user"


def test_project_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    assert layers.project_dir("abc12345") == tmp_path / "projects" / "abc12345"
    assert layers.project_memory_dir("abc12345") == tmp_path / "projects" / "abc12345" / "memory"


def test_sessions_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    assert layers.sessions_dir() == tmp_path / "sessions"
    assert layers.session_dir("sid-1") == tmp_path / "sessions" / "sid-1"


def test_locks_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    assert layers.locks_dir() == tmp_path / ".locks"


def test_resolve_in_layer_rejects_traversal(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    with pytest.raises(ValueError, match="outside layer"):
        layers.resolve_in_layer("user", "../../../etc/passwd")


def test_resolve_in_layer_accepts_clean(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    p = layers.resolve_in_layer("user", "feedback_testing.md")
    assert p == tmp_path / "user" / "feedback_testing.md"


def test_ensure_dirs_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    layers.ensure_layer_dirs(slug="abc12345")
    layers.ensure_layer_dirs(slug="abc12345")  # second call must not raise
    assert (tmp_path / "user").is_dir()
    assert (tmp_path / "projects" / "abc12345" / "memory").is_dir()
    assert (tmp_path / "sessions").is_dir()
    assert (tmp_path / ".locks").is_dir()
