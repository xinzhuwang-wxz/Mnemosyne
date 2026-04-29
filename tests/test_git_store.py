"""Tests for the thin git wrapper."""
import os
import subprocess
import tempfile
from pathlib import Path

import pytest

from mnemosyne.store import git as git_store
from mnemosyne.errors import GitNotAvailable


@pytest.fixture
def git_repo(tmp_path):
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=True,
                   capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.local"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "test"], cwd=tmp_path, check=True)
    return tmp_path


def test_is_available_in_repo(git_repo):
    assert git_store.is_available(git_repo) is True


def test_is_available_outside_repo(tmp_path):
    assert git_store.is_available(tmp_path) is False


def test_init_idempotent(tmp_path):
    git_store.init(tmp_path)
    assert (tmp_path / ".git").exists()
    git_store.init(tmp_path)  # second call must not fail
    assert (tmp_path / ".git").exists()


def test_commit_with_prefix(git_repo):
    (git_repo / "user-test.md").write_text("---\ndescription: test\n---\n\nhello\n")
    sha = git_store.commit(git_repo, "memory: add user-test.md", paths=["user-test.md"])
    assert sha
    assert len(sha) == 40


def test_commit_rejects_missing_prefix(git_repo):
    (git_repo / "user-test.md").write_text("---\ndescription: test\n---\n")
    with pytest.raises(ValueError, match="must start with"):
        git_store.commit(git_repo, "no prefix here", paths=["user-test.md"])


def test_diff_returns_structured(git_repo):
    (git_repo / "user-test.md").write_text("---\ndescription: t\n---\nv1\n")
    git_store.commit(git_repo, "memory: add", paths=["user-test.md"])
    (git_repo / "user-test.md").write_text("---\ndescription: t\n---\nv2\n")
    diff = git_store.diff(git_repo)
    assert "user-test.md" in diff.modified


def test_log_parses_prefixes(git_repo):
    (git_repo / "user-a.md").write_text("a")
    git_store.commit(git_repo, "memory: add user-a.md", paths=["user-a.md"])
    (git_repo / "user-a.md").write_text("b")
    git_store.commit(git_repo, "memory: supersede user-a.md", paths=["user-a.md"])
    entries = git_store.log(git_repo, limit=10)
    assert len(entries) == 2
    assert entries[0].kind == "supersede"
    assert entries[1].kind == "add"


def test_mnemosyne_init_creates_repo(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne()
    assert (tmp_path / ".git").exists()
    assert (tmp_path / ".gitignore").exists()


def test_mnemosyne_init_skips_when_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.config import Config, GitConfig
    cfg = Config()
    cfg.git = GitConfig(auto_init=False)
    Mnemosyne(config=cfg)
    assert not (tmp_path / ".git").exists()


def test_cli_diff_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    import subprocess
    result = subprocess.run(
        [".venv/bin/mnemosyne", "diff"],
        capture_output=True, text=True,
        cwd="/Users/bamboo/Githubs/mnemosyne",
        env={**os.environ, "MNEMOSYNE_ROOT": str(tmp_path)},
    )
    assert result.returncode == 0


def test_cli_commit_rejects_bad_prefix(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    # First create the repo via Mnemosyne
    from mnemosyne import Mnemosyne
    Mnemosyne()
    # Add a tracked change
    (tmp_path / "memory" / "user-x.md").parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "memory" / "user-x.md").write_text("hi")
    import subprocess
    result = subprocess.run(
        [".venv/bin/mnemosyne", "commit", "-m", "no prefix"],
        capture_output=True, text=True,
        cwd="/Users/bamboo/Githubs/mnemosyne",
        env={**os.environ, "MNEMOSYNE_ROOT": str(tmp_path)},
    )
    assert result.returncode != 0
    assert "must start with" in (result.stdout + result.stderr)
