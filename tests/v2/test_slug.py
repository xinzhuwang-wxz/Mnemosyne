# tests/v2/test_slug.py
from __future__ import annotations
import os, pytest
from pathlib import Path
from mnemosyne import slug as slug_mod


def test_compute_slug_deterministic():
    s1 = slug_mod.compute_slug("/Users/x/repo")
    s2 = slug_mod.compute_slug("/Users/x/repo")
    assert s1 == s2


def test_compute_slug_different_paths_differ():
    assert slug_mod.compute_slug("/a") != slug_mod.compute_slug("/b")


def test_compute_slug_format():
    s = slug_mod.compute_slug("/Users/x/repo")
    assert len(s) == 12
    assert all(c in "0123456789abcdef" for c in s)


def test_compute_slug_normalises_trailing_slash():
    assert slug_mod.compute_slug("/a/b") == slug_mod.compute_slug("/a/b/")


def test_compute_slug_resolves_relative(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert slug_mod.compute_slug(".") == slug_mod.compute_slug(str(tmp_path))


def test_project_slug_uses_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert slug_mod.project_slug() == slug_mod.compute_slug(str(tmp_path))


def test_project_slug_explicit_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert slug_mod.project_slug(explicit="custom-slug") == "custom-slug"


def test_project_slug_env_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MNEMOSYNE_PROJECT_SLUG", "from-env")
    assert slug_mod.project_slug() == "from-env"
