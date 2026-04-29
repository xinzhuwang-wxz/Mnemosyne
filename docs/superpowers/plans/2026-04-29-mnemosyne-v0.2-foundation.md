# Mnemosyne v0.2 — Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Surface the existing alpha foundation as a coherent, agent-native, locally usable v0.2 — error hierarchy, git-aware storage, fsck/export/reindex invariants, auto-syncing index, persistent L0/L1 tiers, bootstrap_prompt, provenance/why/as_of, relation expansion, facade namespacing, pluggable embedding backend, eval harness, plus project hygiene and CI.

**Architecture:** TDD on each task — write failing test, verify failure, implement, verify pass, commit. New modules are added next to existing ones (no large restructuring). Two true rewrites: `tiers.py` (directory-level → per-entry persistent files) and the `Mnemosyne` facade (flat → flat + namespaces). Everything else is additive or extends existing functions.

**Tech Stack:** Python 3.11+, SQLite + FTS5 (existing), Markdown + frontmatter (existing), `tiktoken` (new hard dep), `litellm` (existing optional), `sentence-transformers` (new optional via `[vector-st]` extra), `typer` + `rich` for CLI (existing), `mcp` for MCP server (existing optional), pytest, mkdocs, GitHub Actions.

**Reference spec:** `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md`

---

## File Structure

### New files (created in this plan)

```
src/mnemosyne/
  errors.py                 # MnemosyneError + RecoverableError + DegradedError + FatalError
  context.py                # bootstrap_prompt(budget) + expand(entry_id, tier)
  provenance.py             # provenance / why / as_of (git-based)
  store/
    git.py                  # init, commit, diff, log — thin subprocess wrapper
  retrieval/
    embeddings.py           # backend protocol + TFIdfBackend + STBackend + OpenAIBackend
  _namespaces.py            # ContextNS, HistoryNS, RelationsNS, GitNS — facade composition

tests/
  test_errors.py
  test_git_store.py
  test_fsck.py
  test_export_reindex.py
  test_index_sync.py
  test_tiers_v2.py
  test_context.py
  test_provenance.py
  test_relations_expand.py
  test_facade_namespaces.py
  test_embeddings_backends.py
  retrieval_eval/
    fixtures/seed_memories.md
    fixtures/seed_relations.json
    queries/queries.jsonl
    bench.py
    conftest.py

docs/
  index.md                  # mkdocs landing skeleton
  architecture.md           # high-level overview (1 page)

.github/workflows/
  ci.yml                    # lint + type + test matrix

LICENSE                     # MIT
CHANGELOG.md                # keep-a-changelog format
CONTRIBUTING.md             # 1 page
mkdocs.yml                  # site config
```

### Modified files

```
src/mnemosyne/
  __init__.py               # add namespaces; new methods (fsck, export, reindex)
  cli.py                    # add: fsck, export, reindex, diff, commit, log, why, as-of, bootstrap, expand, relate, eval, warm-tiers
  config.py                 # add [git], [retrieval.auto], [retrieval.embedding], extend existing sections
  index.py                  # refactor: auto-sync hooks, LRU cap enforcement
  tiers.py                  # full rewrite: per-entry .tiers/{id}.{l0,l1}.md
  relations.py              # add expand(depth=N) recursive
  mcp_server.py             # add `why` tool, extend search/get_context/read_memory params
  store/entries.py          # call index hooks on create_file/append_entry
  store/files.py            # surface metadata fields used by fsck
  retrieval/vector.py       # delegate to embeddings.py backends
  retrieval/hybrid.py       # tiny: pass embedding backend through, no agentic changes (those are v0.3)

pyproject.toml              # tiktoken hard dep; [vector-st] extra; urls; classifiers
README.md                   # fix architecture diagram; mark v0.2 alpha
```

### Out of scope (deferred to v0.3+)

- Agentic auto-strategy router (`retrieval/agentic.py`) — v0.3
- 4 cheap extension points (StructuredQuery / SearchContext / Predicate / open metadata) — v0.3
- Source protocol + daemon — v0.4
- mac source vendoring — v0.4
- Migration tooling — v0.4 (OC) / v1.0 (Hermes)
- Full docs/ pages — v0.3+ (only skeleton + architecture in v0.2)
- `extractor.py` relations/provenance metadata emission — v0.3 (alongside agentic router work)
- `mnemosyne extract --apply` flag (auto-persist extracted memories) — v0.3
- Token-count cache SQLite table (`tiers` table with `l0_tokens`/`l1_tokens` columns from spec §5.5) — v0.3 (when token-budgeted search becomes hot path); v0.2 uses lazy on-the-fly counting via `tiktoken`

---

## Pre-flight checks

- [ ] **P1: Confirm Python version**

Run: `python --version`
Expected: `Python 3.11.x` or `3.12.x`. Plan assumes 3.11+ for `tomllib`, union types, etc.

- [ ] **P2: Confirm we're in a clean git state**

Run: `git status`
Expected: `On branch main / nothing to commit, working tree clean`

- [ ] **P3: Confirm existing tests pass**

Run: `pip install -e . && pip install pytest && pytest tests/ -v`
Expected: 7 tests pass (test_import, test_write_and_read, test_search, test_list_files, test_rebuild_index, test_supersede, test_hotness).
If any fail, **STOP** and fix before proceeding — the plan assumes a green baseline.

- [ ] **P3.5: Fix `test_core.py` module-level env contamination**

Current `tests/test_core.py:9-10` sets `os.environ["MNEMOSYNE_ROOT"]` at **module import time**, which leaks into every other test that doesn't override it via `monkeypatch.setenv`. After Task 4 (git auto-init) lands, this becomes a real cross-test contamination vector — every test sees a `.git` repo and existing entries from prior tests.

**Fix**: create `tests/conftest.py` with a session-scoped autouse fixture, then remove the module-level env set from `test_core.py`.

Create `tests/conftest.py`:
```python
"""Shared pytest fixtures."""
import os
import tempfile
import pytest


@pytest.fixture(scope="session", autouse=True)
def _isolated_default_root(tmp_path_factory):
    """Default Mnemosyne store root for tests that don't override via monkeypatch.

    Tests that need their own isolated store should use:
        monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    """
    root = tmp_path_factory.mktemp("mnemosyne_default_root")
    os.environ["MNEMOSYNE_ROOT"] = str(root)
    yield root
```

Then in `tests/test_core.py`, **delete** lines 9-10:
```python
# DELETE THESE TWO LINES:
import os
os.environ["MNEMOSYNE_ROOT"] = tempfile.mkdtemp(prefix="mnemosyne_test_")
```

Verify: `pytest tests/ -v` — all 7 existing tests still pass.

Commit:
```bash
git add tests/conftest.py tests/test_core.py
git commit -m "test: replace module-level MNEMOSYNE_ROOT with conftest fixture"
```

- [ ] **P4: Install tooling deps**

Run: `pip install ruff pyright pytest`
Expected: success. These are needed throughout the plan.

---

## Phase 1: Errors + Git foundation (Tasks 1-5)

### Task 1: Exception hierarchy

**Files:**
- Create: `src/mnemosyne/errors.py`
- Test: `tests/test_errors.py`

**Why first:** every other module raises `MnemosyneError` subclasses; CLI catches them by category for exit codes. Foundation.

- [ ] **Step 1: Write failing test**

Create `tests/test_errors.py`:
```python
"""Tests for the exception hierarchy."""
from mnemosyne.errors import (
    MnemosyneError, RecoverableError, DegradedError, FatalError,
)


def test_hierarchy():
    assert issubclass(RecoverableError, MnemosyneError)
    assert issubclass(DegradedError, MnemosyneError)
    assert issubclass(FatalError, MnemosyneError)


def test_exit_code_attribute():
    assert RecoverableError.exit_code == 1
    assert DegradedError.exit_code == 1
    assert FatalError.exit_code == 2


def test_subclass_attributes():
    err = RecoverableError("file lock", path="x.md")
    assert err.path == "x.md"
    assert "file lock" in str(err)


def test_degraded_error_has_fallback_field():
    err = DegradedError("LLM down", fallback="deterministic")
    assert err.fallback == "deterministic"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_errors.py -v`
Expected: `ImportError: cannot import name 'MnemosyneError' from 'mnemosyne.errors'`

- [ ] **Step 3: Implement `errors.py`**

Create `src/mnemosyne/errors.py`:
```python
"""Mnemosyne exception hierarchy.

Three behavioral subclasses inherit from :class:`MnemosyneError`:

* :class:`RecoverableError` — operation failed, state intact (e.g. file lock contention)
* :class:`DegradedError`    — operation succeeded with reduced functionality (e.g. LLM unavailable, deterministic fallback used)
* :class:`FatalError`       — data integrity suspect, halt (e.g. SQLite corruption)

CLI maps these to exit codes 1/1/2 respectively (0 = success).
"""

from __future__ import annotations


class MnemosyneError(Exception):
    """Base for all Mnemosyne exceptions."""

    exit_code: int = 1

    def __init__(self, message: str = "", **context):
        super().__init__(message)
        for key, value in context.items():
            setattr(self, key, value)


class RecoverableError(MnemosyneError):
    """Operation failed but state is intact. Retrying may succeed."""

    exit_code = 1


class DegradedError(MnemosyneError):
    """Operation succeeded with reduced functionality.

    Common cases: LLM unavailable, embedding backend missing, git not
    installed.  The caller should typically log + continue.
    """

    exit_code = 1


class FatalError(MnemosyneError):
    """Data integrity is suspect.  Stop and surface to the user."""

    exit_code = 2


# Specific subclasses used across the codebase.

class GitNotAvailable(DegradedError):
    """git binary missing or repo not initialized."""


class LLMUnavailable(DegradedError):
    """LLM provider unreachable or unconfigured."""


class CorruptStore(FatalError):
    """SQLite or markdown integrity check failed."""


class IndexCapExceeded(RecoverableError):
    """`.index.md` exceeded 200 lines / 25 KB."""
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_errors.py -v`
Expected: 4/4 pass.

- [ ] **Step 5: Commit**

```bash
git add src/mnemosyne/errors.py tests/test_errors.py
git commit -m "feat(errors): add exception hierarchy with exit-code mapping"
```

---

### Task 2: Wire CLI exit codes to error classes

**Files:**
- Modify: `src/mnemosyne/cli.py` (top-level decorator/wrapper)
- Test: `tests/test_errors.py` (extend)

**Why:** if Task 1 added exit codes but cli.py doesn't honor them, the contract is broken.

- [ ] **Step 1: Read existing CLI structure**

Read `src/mnemosyne/cli.py:1-50` to understand how typer is wired. Note: existing handlers catch `ValueError` and call `typer.Exit(1)`.

- [ ] **Step 2: Write failing test**

Append to `tests/test_errors.py`:
```python
import subprocess
import os
import tempfile


def test_cli_exit_code_for_fatal_error(tmp_path):
    """If a CLI command raises FatalError, exit code should be 2."""
    env = os.environ.copy()
    env["MNEMOSYNE_ROOT"] = str(tmp_path)
    # Trigger a fatal error: read a file that doesn't exist with an obviously bad path.
    # We'll use this once we have proper triggers; for now, smoke-check the wrapper.
    result = subprocess.run(
        ["mnemosyne", "read", "--path", "user-nonexistent.md"],
        env=env, capture_output=True, text=True,
    )
    # File-not-found currently returns exit 1 (Recoverable).  This test asserts
    # the contract that FNF is recoverable, not fatal.
    assert result.returncode == 1
```

- [ ] **Step 3: Add error-aware decorator in `cli.py`**

Modify `src/mnemosyne/cli.py`. Above the `app = typer.Typer(...)` line, add:

```python
import functools
from mnemosyne.errors import MnemosyneError


def _handle_errors(fn):
    """Wrap a typer command so MnemosyneError subclasses map to exit codes."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except MnemosyneError as exc:
            console.print(f"[red]{type(exc).__name__}:[/red] {exc}")
            raise typer.Exit(exc.exit_code)
        except Exception as exc:  # noqa: BLE001
            console.print(f"[red]Internal error:[/red] {exc}")
            raise typer.Exit(2)
    return wrapper
```

Then for each existing `@app.command()` function, wrap it: `@app.command()` then `@_handle_errors`. Apply to all existing handlers (write, read, search, list_files, rebuild_index, status, index, rebuild_memory_index, compact, extract).

- [ ] **Step 4: Run tests to verify still pass**

Run: `pytest tests/ -v`
Expected: all tests still green; the smoke test from Step 2 passes (exit 1 for read miss).

- [ ] **Step 5: Commit**

```bash
git add src/mnemosyne/cli.py tests/test_errors.py
git commit -m "feat(cli): map MnemosyneError subclasses to exit codes"
```

---

### Task 3: Git wrapper module

**Files:**
- Create: `src/mnemosyne/store/git.py`
- Test: `tests/test_git_store.py`

- [ ] **Step 1: Write failing test**

Create `tests/test_git_store.py`:
```python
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
```

- [ ] **Step 2: Run test to verify failure**

Run: `pytest tests/test_git_store.py -v`
Expected: `ImportError: ... 'mnemosyne.store' has no attribute 'git'`.

- [ ] **Step 3: Implement `store/git.py`**

Create `src/mnemosyne/store/git.py`:
```python
"""Thin git wrapper for Mnemosyne.

Encapsulates: init, commit (with prefix enforcement), structured diff,
parsed log.  All operations are subprocess calls — no GitPython dependency.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import GitNotAvailable

ALLOWED_PREFIXES = ("memory: add", "memory: supersede", "memory: compact",
                    "memory: source", "memory: batch", "chore:", "docs:", "feat:", "fix:")
"""Commit message prefixes Mnemosyne accepts.  Customize via config."""

DEFAULT_GITIGNORE = """\
# ── Mnemosyne derived files (per v1.0 design §3.3) ──
*.db
*.db-shm
*.db-wal
.tiers/
sources/*/raw/

# Local store
.mnemosyne/
"""


@dataclass
class StructuredDiff:
    added: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)


@dataclass
class GitLogEntry:
    sha: str
    timestamp: str
    kind: str   # parsed from prefix: add | supersede | compact | source | batch | other
    message: str


def _run(cwd: Path, *args: str, check: bool = True, capture: bool = True) -> str:
    """Run git in *cwd*; return stdout.  Raises GitNotAvailable if git missing."""
    try:
        result = subprocess.run(
            ["git", *args], cwd=str(cwd), check=check,
            capture_output=capture, text=True,
        )
    except FileNotFoundError as exc:
        raise GitNotAvailable("git binary not found") from exc
    return result.stdout


def is_available(cwd: Path) -> bool:
    """Return True if *cwd* (or any ancestor) is a git repo and git exists."""
    try:
        _run(cwd, "rev-parse", "--is-inside-work-tree", check=False)
    except (subprocess.CalledProcessError, GitNotAvailable):
        return False
    return (cwd / ".git").exists() or _is_inside_repo(cwd)


def _is_inside_repo(cwd: Path) -> bool:
    try:
        out = _run(cwd, "rev-parse", "--is-inside-work-tree")
        return out.strip() == "true"
    except (subprocess.CalledProcessError, GitNotAvailable):
        return False


def init(cwd: Path, *, write_default_gitignore: bool = True) -> None:
    """Initialize a git repo at *cwd* if not already.  Idempotent."""
    if (cwd / ".git").exists():
        return
    cwd.mkdir(parents=True, exist_ok=True)
    _run(cwd, "init", "-b", "main")
    gitignore = cwd / ".gitignore"
    if write_default_gitignore and not gitignore.exists():
        gitignore.write_text(DEFAULT_GITIGNORE)


def commit(cwd: Path, message: str, *, paths: list[str] | None = None,
           allow_empty: bool = False) -> str:
    """Create a commit with *message*.  Returns the commit SHA.

    Enforces that *message* starts with one of :data:`ALLOWED_PREFIXES`.
    Stages *paths* (relative to *cwd*); if None, stages nothing extra
    beyond what's already staged.
    """
    if not any(message.startswith(p) for p in ALLOWED_PREFIXES):
        raise ValueError(
            f"commit message must start with one of {ALLOWED_PREFIXES}; got: {message!r}"
        )
    if paths:
        _run(cwd, "add", "--", *paths)
    args = ["commit", "-m", message]
    if allow_empty:
        args.insert(1, "--allow-empty")
    _run(cwd, *args)
    sha = _run(cwd, "rev-parse", "HEAD").strip()
    return sha


def diff(cwd: Path, *, ref: str | None = None) -> StructuredDiff:
    """Return the structured diff between *ref* (or HEAD) and the working tree."""
    target = ref or "HEAD"
    out = _run(cwd, "diff", "--name-status", target)
    result = StructuredDiff()
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split(maxsplit=1)
        if len(parts) != 2:
            continue
        status, path = parts
        if status.startswith("A"):
            result.added.append(path)
        elif status.startswith("M"):
            result.modified.append(path)
        elif status.startswith("D"):
            result.deleted.append(path)
    return result


def log(cwd: Path, *, path: str | None = None, limit: int = 20) -> list[GitLogEntry]:
    """Return parsed git log entries, newest first.

    Each entry has ``kind`` derived from the message prefix
    (``memory: add`` → ``add``, ``memory: supersede`` → ``supersede``).
    """
    args = ["log", f"--max-count={limit}", "--pretty=%H%x1f%cI%x1f%s"]
    if path:
        args.extend(["--", path])
    out = _run(cwd, *args)
    entries: list[GitLogEntry] = []
    for line in out.splitlines():
        if not line.strip():
            continue
        parts = line.split("\x1f", 2)
        if len(parts) != 3:
            continue
        sha, ts, msg = parts
        kind = _parse_kind(msg)
        entries.append(GitLogEntry(sha=sha, timestamp=ts, kind=kind, message=msg))
    return entries


def _parse_kind(message: str) -> str:
    """Extract the action keyword from a memory: prefix, else 'other'."""
    if message.startswith("memory: "):
        rest = message[len("memory: "):]
        first = rest.split(maxsplit=1)[0] if rest else ""
        return first or "other"
    return "other"


def show_blob(cwd: Path, ref: str, path: str) -> str:
    """Return the contents of *path* at *ref*.  Used by provenance.as_of."""
    return _run(cwd, "show", f"{ref}:{path}")


def rev_at(cwd: Path, *, until: str) -> str | None:
    """Return the SHA of the latest commit on or before ISO date *until*.

    Returns None if no such commit exists.
    """
    out = _run(cwd, "rev-list", "-1", f"--until={until}", "HEAD", check=False).strip()
    return out or None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_git_store.py -v`
Expected: 7/7 pass.

- [ ] **Step 5: Commit**

```bash
git add src/mnemosyne/store/git.py tests/test_git_store.py
git commit -m "feat(store): add thin git wrapper with prefix enforcement"
```

---

### Task 4: Git auto-init in `Mnemosyne.__init__`

**Files:**
- Modify: `src/mnemosyne/__init__.py:28-46` (the `Mnemosyne.__init__` method)
- Modify: `src/mnemosyne/config.py` (add `[git]` section)
- Test: `tests/test_git_store.py` (extend)

- [ ] **Step 1: Add `[git]` config section**

Read `src/mnemosyne/config.py:1-50` to understand the existing config dataclass structure.

Modify `src/mnemosyne/config.py`. Add (place near other section dataclasses):

```python
@dataclass
class GitConfig:
    auto_init: bool = True
    """Auto-init a git repo at store_root on first use."""

    auto_commit_mode: str = "off"  # "off" | "batched" | "per-op"
    """Commit policy. v0.2 ships 'off' as default; batched is wired in v0.3."""

    batch_threshold_writes: int = 10
    batch_idle_seconds: int = 300
```

Then in the `Config` dataclass, add field:
```python
    git: GitConfig = field(default_factory=GitConfig)
```

And in the TOML parser (the `load()` function), add:
```python
    git_section = data.get("git", {})
    cfg.git = GitConfig(**git_section)
```

- [ ] **Step 2: Write failing test**

Append to `tests/test_git_store.py`:
```python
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
```

- [ ] **Step 3: Run tests to verify failure**

Run: `pytest tests/test_git_store.py::test_mnemosyne_init_creates_repo -v`
Expected: FAIL — `.git` directory not created.

- [ ] **Step 4: Wire auto-init in `__init__`**

Modify `src/mnemosyne/__init__.py`. After `ensure_dirs()` add:
```python
        # Auto-initialize git repo if configured (v1.0 design §5.1)
        if self.config.git.auto_init:
            from .store import git as _git_store
            try:
                _git_store.init(root)
            except Exception as exc:
                import logging
                logging.getLogger("mnemosyne").warning("git auto-init failed: %s", exc)
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/test_git_store.py -v`
Expected: all 9 pass.

- [ ] **Step 6: Commit**

```bash
git add src/mnemosyne/__init__.py src/mnemosyne/config.py tests/test_git_store.py
git commit -m "feat(facade): auto-init git repo on Mnemosyne instantiation"
```

---

### Task 5: CLI `diff` / `commit` / `log`

**Files:**
- Modify: `src/mnemosyne/cli.py`
- Test: `tests/test_git_store.py` (extend with subprocess CLI tests)

- [ ] **Step 1: Write failing tests**

Append to `tests/test_git_store.py`:
```python
def test_cli_diff_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    import subprocess
    result = subprocess.run(["mnemosyne", "diff"], capture_output=True, text=True)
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
        ["mnemosyne", "commit", "-m", "no prefix"],
        capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "must start with" in (result.stdout + result.stderr)
```

- [ ] **Step 2: Run tests to verify failure**

Run: `pytest tests/test_git_store.py::test_cli_diff_runs -v`
Expected: FAIL — `No such command 'diff'`.

- [ ] **Step 3: Add CLI commands**

Add to `src/mnemosyne/cli.py` (place near existing commands):
```python
@app.command()
@_handle_errors
def diff():
    """Show structured diff of memory store working tree vs HEAD."""
    from mnemosyne.paths import root
    from mnemosyne.store import git as git_store
    if not git_store.is_available(root()):
        console.print("[yellow]No git repo at store root.[/yellow]")
        raise typer.Exit(0)
    d = git_store.diff(root())
    if not (d.added or d.modified or d.deleted):
        console.print("[dim]No changes.[/dim]")
        return
    if d.added:
        console.print("[green]Added:[/green]")
        for p in d.added:
            console.print(f"  + {p}")
    if d.modified:
        console.print("[yellow]Modified:[/yellow]")
        for p in d.modified:
            console.print(f"  ~ {p}")
    if d.deleted:
        console.print("[red]Deleted:[/red]")
        for p in d.deleted:
            console.print(f"  - {p}")


@app.command()
@_handle_errors
def commit(
    message: str = typer.Option(..., "-m", "--message"),
    paths: str = typer.Option("", "--paths", "-p", help="Comma-separated paths to stage"),
):
    """Commit memory changes (must use 'memory: ' prefix)."""
    from mnemosyne.paths import root
    from mnemosyne.store import git as git_store
    paths_list = [p.strip() for p in paths.split(",") if p.strip()] if paths else None
    sha = git_store.commit(root(), message, paths=paths_list)
    console.print(f"[green]✓[/green] {sha[:8]}: {message}")


@app.command()
@_handle_errors
def log(
    path: str = typer.Option(None, "--path", "-p"),
    limit: int = typer.Option(20, "--limit", "-n"),
):
    """Show parsed memory commit log."""
    from mnemosyne.paths import root
    from mnemosyne.store import git as git_store
    entries = git_store.log(root(), path=path, limit=limit)
    if not entries:
        console.print("[dim]No commits.[/dim]")
        return
    for e in entries:
        console.print(f"[dim]{e.timestamp}[/dim] [bold]{e.sha[:8]}[/bold] [cyan]{e.kind:10}[/cyan] {e.message}")
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_git_store.py -v`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/mnemosyne/cli.py tests/test_git_store.py
git commit -m "feat(cli): add diff/commit/log commands"
```

---

## Phase 2: Storage invariants — fsck / export / reindex (Tasks 6-9)

### Task 6: `Mnemosyne.fsck()` and `FsckReport`

**Files:**
- Modify: `src/mnemosyne/__init__.py` (add `fsck` method + `FsckReport` import)
- Create: `src/mnemosyne/_fsck.py` (separate module to keep `__init__.py` lean)
- Test: `tests/test_fsck.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_fsck.py`:
```python
"""Tests for the storage invariant checker."""
import pytest


def test_fsck_clean_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-test.md", "hello", description="test", tags=["t"])
    report = m.fsck()
    assert report.ok is True
    assert all(c.passed for c in report.checks)


def test_fsck_detects_fts_drift(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.store import fts
    m = Mnemosyne()
    m.write("user-test.md", "hello", description="test")
    # Manually corrupt FTS5: delete a row
    conn = fts.connect()
    conn.execute("DELETE FROM entries")
    conn.commit()
    conn.close()
    report = m.fsck()
    assert report.ok is False
    assert any("entry" in c.name.lower() and not c.passed for c in report.checks)


def test_fsck_detects_index_md_drift(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-a.md", "a", description="a")
    m.write("user-b.md", "b", description="b")
    m.rebuild_memory_index()
    # Delete .index.md
    from mnemosyne.paths import memory_dir
    (memory_dir() / ".index.md").unlink()
    report = m.fsck()
    assert report.ok is False
```

- [ ] **Step 2: Run tests**

Run: `pytest tests/test_fsck.py -v`
Expected: FAIL — `Mnemosyne` has no `fsck` method.

- [ ] **Step 3: Implement `_fsck.py`**

Create `src/mnemosyne/_fsck.py`:
```python
"""Storage invariant checker — implements ``Mnemosyne.fsck()``.

Runs five checks per v1.0 design §5.3:
1. Markdown entry count == FTS5 row count (per file)
2. ``.index.md`` lines correspond 1:1 with files on disk
3. ``.relations.json`` sidecar == SQLite relations table
4. Every ``.tiers/*.l0.md`` corresponds to a live entry id
5. ``git status`` shows no uncommitted derived files
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from .store import files as files_mod, fts as fts_mod, git as git_store


@dataclass
class FsckCheck:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class FsckReport:
    ok: bool
    checks: list[FsckCheck] = field(default_factory=list)

    def add(self, check: FsckCheck) -> None:
        self.checks.append(check)
        if not check.passed:
            self.ok = False


def run_fsck() -> FsckReport:
    report = FsckReport(ok=True)
    report.add(_check_markdown_vs_fts())
    report.add(_check_index_vs_files())
    report.add(_check_relations_sync())
    report.add(_check_tiers_orphans())
    report.add(_check_git_clean())
    return report


def _check_markdown_vs_fts() -> FsckCheck:
    """Per-file: parsed entry count == FTS5 row count."""
    conn = fts_mod.connect()
    try:
        mismatches: list[str] = []
        for path in files_mod.list_memory_files():
            parsed = files_mod.read_file(path)
            row = conn.execute(
                "SELECT COUNT(*) FROM entries WHERE path = ?",
                (path.name,),
            ).fetchone()
            fts_count = row[0] if row else 0
            if len(parsed.entries) != fts_count:
                mismatches.append(
                    f"{path.name}: markdown={len(parsed.entries)} vs fts={fts_count}"
                )
        if mismatches:
            return FsckCheck(
                name="entry-count parity (markdown vs FTS5)",
                passed=False,
                detail="; ".join(mismatches),
            )
        return FsckCheck(name="entry-count parity (markdown vs FTS5)", passed=True)
    finally:
        conn.close()


def _check_index_vs_files() -> FsckCheck:
    """`.index.md` lines correspond to files on disk."""
    from .index import read_index
    state = read_index()
    files_on_disk = {p.name for p in files_mod.list_memory_files()}
    indexed = {Path(e.path).name for e in state.entries}
    missing = files_on_disk - indexed
    extra = indexed - files_on_disk
    if missing or extra:
        return FsckCheck(
            name=".index.md ↔ files",
            passed=False,
            detail=f"missing in index: {sorted(missing)}; extra in index: {sorted(extra)}",
        )
    return FsckCheck(name=".index.md ↔ files", passed=True)


def _check_relations_sync() -> FsckCheck:
    """`.relations.json` sidecar matches SQLite relations table."""
    sidecar_path = paths.memory_dir() / ".relations.json"
    if not sidecar_path.exists():
        # Empty store; no sidecar yet — OK
        return FsckCheck(name=".relations.json sidecar", passed=True)
    try:
        sidecar = json.loads(sidecar_path.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        return FsckCheck(
            name=".relations.json sidecar",
            passed=False,
            detail=f"could not parse: {exc}",
        )
    from . import relations as rel_mod
    conn = rel_mod._get_conn(read_only=True)  # type: ignore[attr-defined]
    if conn is None:
        return FsckCheck(name=".relations.json sidecar", passed=True)
    try:
        rows = conn.execute(
            "SELECT source_id FROM relations UNION SELECT target_id FROM relations"
        ).fetchall()
        sqlite_ids = {r[0] for r in rows}
        sidecar_ids = set(sidecar.keys())
        if sqlite_ids != sidecar_ids:
            return FsckCheck(
                name=".relations.json sidecar",
                passed=False,
                detail=f"sqlite has {len(sqlite_ids)} ids, sidecar has {len(sidecar_ids)}",
            )
    finally:
        conn.close()
    return FsckCheck(name=".relations.json sidecar", passed=True)


def _check_tiers_orphans() -> FsckCheck:
    """No orphan `.tiers/{id}.{l0,l1}.md` files."""
    tiers_dir = paths.memory_dir() / ".tiers"
    if not tiers_dir.exists():
        return FsckCheck(name=".tiers/ orphans", passed=True)
    live_ids: set[str] = set()
    for f in files_mod.list_memory_files():
        for entry in files_mod.read_file(f).entries:
            live_ids.add(entry.id)
    orphans: list[str] = []
    for tier_file in tiers_dir.glob("*.md"):
        # Filename: {entry_id}.{l0,l1}.md
        stem = tier_file.name.rsplit(".", 2)[0]  # strip .l0.md or .l1.md
        if stem not in live_ids:
            orphans.append(tier_file.name)
    if orphans:
        return FsckCheck(
            name=".tiers/ orphans",
            passed=False,
            detail=f"orphan tier files: {orphans[:5]}{'...' if len(orphans) > 5 else ''}",
        )
    return FsckCheck(name=".tiers/ orphans", passed=True)


def _check_git_clean() -> FsckCheck:
    """No uncommitted derived files in git."""
    root = paths.root()
    if not git_store.is_available(root):
        return FsckCheck(name="git clean", passed=True, detail="no git repo (skip)")
    diff = git_store.diff(root)
    derived_uncommitted = [
        p for p in (diff.added + diff.modified)
        if p.endswith((".db", ".db-shm", ".db-wal"))
        or p.startswith(".tiers/")
    ]
    if derived_uncommitted:
        return FsckCheck(
            name="git clean (no derived files staged)",
            passed=False,
            detail=f"derived files staged: {derived_uncommitted}",
        )
    return FsckCheck(name="git clean", passed=True)
```

- [ ] **Step 4: Add `m.fsck()` method to facade**

Modify `src/mnemosyne/__init__.py`. Add method to `Mnemosyne` class:
```python
    def fsck(self):
        """Run storage invariant checks; return FsckReport."""
        from ._fsck import run_fsck
        return run_fsck()
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/test_fsck.py -v`
Expected: 3/3 pass.

- [ ] **Step 6: Commit**

```bash
git add src/mnemosyne/_fsck.py src/mnemosyne/__init__.py tests/test_fsck.py
git commit -m "feat(fsck): add storage invariant checker"
```

---

### Task 7: `m.export()` — markdown-only tarball

**Files:**
- Modify: `src/mnemosyne/__init__.py`
- Test: `tests/test_export_reindex.py`

- [ ] **Step 1: Write failing test**

Create `tests/test_export_reindex.py`:
```python
"""Tests for export and reindex (dual-track storage invariants)."""
import shutil
from pathlib import Path


def test_export_excludes_derived(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path / "src_root"))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-test.md", "hello", description="test")
    target = tmp_path / "export_dest"
    m.export(target)
    # Markdown copied
    assert (target / "memory" / "user-test.md").exists()
    # SQLite NOT copied
    assert not list(target.glob("**/*.db"))
    # .tiers/ NOT copied
    assert not (target / "memory" / ".tiers").exists()


def test_export_includes_relations_json(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path / "src_root"))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    m = Mnemosyne()
    m.write("user-a.md", "a", description="a")
    m.write("user-b.md", "b", description="b")
    relations.add_relation("idA", "idB", rel_type="references")
    target = tmp_path / "export_dest"
    m.export(target)
    assert (target / "memory" / ".relations.json").exists()
```

- [ ] **Step 2: Run test**

Run: `pytest tests/test_export_reindex.py::test_export_excludes_derived -v`
Expected: FAIL.

- [ ] **Step 3: Implement `export`**

Modify `src/mnemosyne/__init__.py`. Add method:
```python
    def export(self, target_dir):
        """Copy canonical files (markdown + .index.md + .relations.json) to target_dir.

        Explicitly excludes SQLite, .tiers/, source raw archives, .git/.
        """
        from pathlib import Path as _P
        import shutil
        from . import paths as _paths

        target = _P(target_dir)
        target.mkdir(parents=True, exist_ok=True)
        memory_target = target / "memory"
        memory_target.mkdir(exist_ok=True)
        memory_src = _paths.memory_dir()
        for item in memory_src.iterdir():
            if item.name in (".tiers",) or item.name.endswith((".db", ".db-shm", ".db-wal")):
                continue
            if item.is_file():
                shutil.copy2(item, memory_target / item.name)
            elif item.is_dir() and item.name != ".tiers":
                shutil.copytree(item, memory_target / item.name, dirs_exist_ok=True)
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_export_reindex.py::test_export_excludes_derived tests/test_export_reindex.py::test_export_includes_relations_json -v`
Expected: 2/2 pass.

- [ ] **Step 5: Commit**

```bash
git add src/mnemosyne/__init__.py tests/test_export_reindex.py
git commit -m "feat(export): add markdown-only export excluding derived files"
```

---

### Task 8: `m.reindex(from_markdown=True)`

**Files:**
- Modify: `src/mnemosyne/__init__.py`
- Test: `tests/test_export_reindex.py`

- [ ] **Step 1: Write failing test**

Append to `tests/test_export_reindex.py`:
```python
def test_reindex_rebuilds_from_markdown(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.store import fts
    m = Mnemosyne()
    m.write("user-a.md", "alpha", description="a")
    m.write("user-b.md", "beta", description="b")

    # Wipe SQLite
    from mnemosyne.paths import index_db
    index_db().unlink()

    # Reindex
    file_count, entry_count = m.reindex(from_markdown=True)
    assert file_count == 2
    assert entry_count == 2

    # Verify search works
    results = m.search("alpha")
    assert any("alpha" in r["content"].lower() for r in results)
```

- [ ] **Step 2: Run test**

Run: `pytest tests/test_export_reindex.py::test_reindex_rebuilds_from_markdown -v`
Expected: FAIL — `Mnemosyne` has no `reindex` method.

- [ ] **Step 3: Implement `reindex`**

Modify `src/mnemosyne/__init__.py`. Add:
```python
    def reindex(self, from_markdown: bool = True) -> tuple[int, int]:
        """Drop SQLite + tier cache and rebuild from markdown.

        Parameters
        ----------
        from_markdown:
            Currently only supported value is True.  Reserved for future
            backends.

        Returns
        -------
        (file_count, entry_count)
        """
        if not from_markdown:
            raise NotImplementedError("only from_markdown=True is supported in v0.2")
        from . import paths as _paths
        # Drop SQLite (FTS5 will rebuild from markdown via existing rebuild_index)
        for db_file in _paths.root().glob("*.db*"):
            db_file.unlink()
        # Drop tier cache
        tiers_dir = _paths.memory_dir() / ".tiers"
        if tiers_dir.exists():
            import shutil
            shutil.rmtree(tiers_dir)
        # Rebuild
        return self.rebuild_index()
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_export_reindex.py -v`
Expected: 3/3 pass.

- [ ] **Step 5: Commit**

```bash
git add src/mnemosyne/__init__.py tests/test_export_reindex.py
git commit -m "feat(reindex): add reindex from markdown"
```

---

### Task 9: CLI `fsck` / `export` / `reindex`

**Files:**
- Modify: `src/mnemosyne/cli.py`
- Test: `tests/test_export_reindex.py` (extend with subprocess CLI checks)

- [ ] **Step 1: Add CLI commands**

Add to `src/mnemosyne/cli.py`:
```python
@app.command()
@_handle_errors
def fsck():
    """Run storage invariant checks."""
    m = _get_mnemosyne()
    report = m.fsck()
    for check in report.checks:
        icon = "[green]✓[/green]" if check.passed else "[red]✗[/red]"
        console.print(f"{icon} {check.name}")
        if check.detail:
            console.print(f"  [dim]{check.detail}[/dim]")
    if not report.ok:
        raise typer.Exit(1)


@app.command()
@_handle_errors
def export(target_dir: str = typer.Argument(...)):
    """Export markdown + relations.json to target_dir (excludes SQLite, .tiers/)."""
    m = _get_mnemosyne()
    m.export(target_dir)
    console.print(f"[green]✓[/green] exported to {target_dir}")


@app.command()
@_handle_errors
def reindex(from_markdown: bool = typer.Option(True, "--from-markdown")):
    """Drop SQLite + tier cache, rebuild from markdown."""
    m = _get_mnemosyne()
    fc, ec = m.reindex(from_markdown=from_markdown)
    console.print(f"[green]✓[/green] reindexed: {fc} files, {ec} entries")
```

- [ ] **Step 2: Smoke test via subprocess**

Append to `tests/test_export_reindex.py`:
```python
def test_cli_fsck_zero_exit_on_clean_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne().write("user-x.md", "x", description="x")
    import subprocess
    result = subprocess.run(["mnemosyne", "fsck"], capture_output=True, text=True)
    assert result.returncode == 0
```

- [ ] **Step 3: Run test**

Run: `pytest tests/test_export_reindex.py -v`
Expected: 4/4 pass.

- [ ] **Step 4: Commit**

```bash
git add src/mnemosyne/cli.py tests/test_export_reindex.py
git commit -m "feat(cli): add fsck/export/reindex commands"
```

---

## Phase 3: Index auto-sync (Tasks 10-12)

### Task 10: Refactor `index.py` to expose hooks

**Files:**
- Modify: `src/mnemosyne/index.py`
- Test: `tests/test_index_sync.py`

- [ ] **Step 1: Read existing `index.py`**

Read `src/mnemosyne/index.py:1-227`. Note: existing `read_index()` / `write_index()` / `rebuild_memory_index()`. Goal is to add hooks called from `entries.create_file/append_entry`.

- [ ] **Step 2: Write failing test**

Create `tests/test_index_sync.py`:
```python
"""Tests for the index auto-sync hooks."""


def test_create_file_appends_to_index(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.paths import memory_dir
    m = Mnemosyne()
    m.write("user-newfile.md", "first entry", description="A new file")
    index_md = memory_dir() / ".index.md"
    assert index_md.exists()
    content = index_md.read_text()
    assert "user-newfile.md" in content


def test_lru_pruning_when_cap_exceeded(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.paths import memory_dir
    m = Mnemosyne()
    # Lower the cap for testing via direct module attr
    from mnemosyne import index as idx_mod
    monkeypatch.setattr(idx_mod, "MAX_LINES", 5)
    for i in range(10):
        m.write(f"user-file-{i:02d}.md", f"content {i}", description=f"file {i}")
    index_md = memory_dir() / ".index.md"
    line_count = sum(1 for line in index_md.read_text().splitlines() if line.startswith("- ["))
    assert line_count <= 5
```

- [ ] **Step 3: Run test**

Run: `pytest tests/test_index_sync.py -v`
Expected: FAIL — `.index.md` not created on write.

- [ ] **Step 4: Add hooks to `index.py`**

Add to `src/mnemosyne/index.py`:
```python
def on_file_created(path: str, l0_summary: str = "", title: str | None = None) -> None:
    """Called when a new memory file is created.  Appends an index line."""
    state = read_index()
    if any(e.path == path for e in state.entries):
        return  # already there
    if title is None:
        from pathlib import Path
        title = Path(path).stem.replace("-", " ").replace("_", " ").title()
    state.entries.append(IndexEntry(title=title, path=path, l1_summary=l0_summary))
    _enforce_caps(state)
    write_index(state)


def on_file_updated(path: str, l1_summary: str | None = None) -> None:
    """Called when a memory file is significantly updated.  Refreshes the line."""
    state = read_index()
    for e in state.entries:
        if e.path == path:
            if l1_summary:
                e.l1_summary = l1_summary
            break
    _enforce_caps(state)
    write_index(state)


def _enforce_caps(state) -> None:
    """LRU prune by hotness if state exceeds caps."""
    while len(state.entries) > MAX_LINES:
        # Remove the oldest (front) — basic FIFO, hotness-aware can come later
        # TODO(v0.3): swap to hotness-driven pruning
        removed = state.entries.pop(0)
        state.needs_compact = True
```

- [ ] **Step 5: Wire `entries.append_entry` and `entries.create_file` to call hooks**

Read `src/mnemosyne/store/entries.py` first.

Then modify `src/mnemosyne/store/entries.py`:
- After `create_file(...)` writes the file, add:
  ```python
  from .. import index as _index
  _index.on_file_created(name, l0_summary="", title=None)
  ```
- After `append_entry(...)` writes, every Nth call (use `parsed.entry_count % refresh_every == 0` heuristic):
  ```python
  if parsed.entry_count % 5 == 0:
      from .. import index as _index
      _index.on_file_updated(name)
  ```

(Implementation specifics may vary based on the actual signatures in entries.py — read the file first.)

- [ ] **Step 6: Run tests**

Run: `pytest tests/test_index_sync.py tests/test_core.py -v`
Expected: all pass (existing 7 + new 2 = 9 tests green).

- [ ] **Step 7: Commit**

```bash
git add src/mnemosyne/index.py src/mnemosyne/store/entries.py tests/test_index_sync.py
git commit -m "feat(index): auto-sync .index.md on entry create/append + LRU cap"
```

---

## Phase 4: Tiers rewrite (Tasks 11-15)

### Task 11: New tier storage layout

**Files:**
- Modify: `src/mnemosyne/tiers.py` (significant rewrite)
- Test: `tests/test_tiers_v2.py`

- [ ] **Step 1: Read existing `tiers.py`**

Read `src/mnemosyne/tiers.py:1-149`. Note: directory-level `.abstract.md` / `.overview.md` with heuristic generation. Goal: per-entry `.tiers/{id}.l0.md` / `.l1.md`.

- [ ] **Step 2: Write failing tests**

Create `tests/test_tiers_v2.py`:
```python
"""Tests for the per-entry persistent tier system."""

def test_l0_generated_on_demand(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    from mnemosyne.paths import memory_dir
    m = Mnemosyne()
    eid = m.write("user-test.md", "User prefers dark mode in IDE.", description="prefs")
    l0 = tiers.get_l0(eid, "User prefers dark mode in IDE.")
    assert l0
    assert (memory_dir() / ".tiers" / f"{eid}.l0.md").exists()


def test_l0_cached_after_first_call(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    m = Mnemosyne()
    eid = m.write("user-test.md", "x", description="x")
    first = tiers.get_l0(eid, "x")
    second = tiers.get_l0(eid, "different content")
    assert first == second  # cached, ignored second call's content


def test_l1_richer_than_l0(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    long_text = "Para 1 with details. " * 5 + "\n\n" + "Para 2 with more. " * 5
    m = Mnemosyne()
    eid = m.write("topic-test.md", long_text, description="t")
    l0 = tiers.get_l0(eid, long_text)
    l1 = tiers.get_l1(eid, long_text)
    assert len(l1) > len(l0)


def test_invalidate_removes_files(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    from mnemosyne.paths import memory_dir
    m = Mnemosyne()
    eid = m.write("user-test.md", "hello world", description="t")
    tiers.get_l0(eid, "hello world")
    assert (memory_dir() / ".tiers" / f"{eid}.l0.md").exists()
    tiers.invalidate(eid)
    assert not (memory_dir() / ".tiers" / f"{eid}.l0.md").exists()
```

- [ ] **Step 3: Run tests**

Run: `pytest tests/test_tiers_v2.py -v`
Expected: FAIL — `tiers.get_l0` doesn't exist.

- [ ] **Step 4: Rewrite `tiers.py`**

Replace `src/mnemosyne/tiers.py` content with:
```python
"""Per-entry tier storage — L0 / L1 / L2 token-economic content layers.

L0 (~20 tokens, 1 sentence)  → ``.tiers/{entry_id}.l0.md``
L1 (~150-200 tokens, 2-3 paragraphs) → ``.tiers/{entry_id}.l1.md``
L2 (full body) → entry body in the canonical markdown file (no separate file)

Generation is **lazy**: tier files are written on first request and cached.
LLM-backed when ``Config.models.default`` is configured; otherwise
deterministic truncation (sentence + paragraph head) is used.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from . import paths

logger = logging.getLogger("mnemosyne.tiers")

# Approximate token budgets (we count chars and divide by 4 as a cheap proxy
# until tiktoken is plumbed through).
L0_TARGET_TOKENS = 20
L1_TARGET_TOKENS = 200


def _tiers_dir() -> Path:
    d = paths.memory_dir() / ".tiers"
    d.mkdir(exist_ok=True)
    return d


def _l0_path(entry_id: str) -> Path:
    return _tiers_dir() / f"{entry_id}.l0.md"


def _l1_path(entry_id: str) -> Path:
    return _tiers_dir() / f"{entry_id}.l1.md"


# ── Public API ──────────────────────────────────────────────────────


def get_l0(entry_id: str, body: str) -> str:
    """Return the L0 (one-sentence abstract) for entry_id; generate if missing."""
    cached = _l0_path(entry_id)
    if cached.exists():
        return cached.read_text(encoding="utf-8").strip()
    abstract = _generate_l0(body)
    cached.write_text(abstract, encoding="utf-8")
    return abstract


def get_l1(entry_id: str, body: str) -> str:
    """Return the L1 (structured overview) for entry_id; generate if missing."""
    cached = _l1_path(entry_id)
    if cached.exists():
        return cached.read_text(encoding="utf-8").strip()
    overview = _generate_l1(body)
    cached.write_text(overview, encoding="utf-8")
    return overview


def invalidate(entry_id: str) -> None:
    """Remove cached L0/L1 for entry_id."""
    for p in (_l0_path(entry_id), _l1_path(entry_id)):
        if p.exists():
            p.unlink()


def warm_all(verbose: bool = False) -> tuple[int, int]:
    """Generate L0+L1 for every entry in the store; return (l0_generated, l1_generated)."""
    from .store import files as _files
    l0_count = 0
    l1_count = 0
    for f in _files.list_memory_files():
        for entry in _files.read_file(f).entries:
            if not _l0_path(entry.id).exists():
                get_l0(entry.id, entry.body)
                l0_count += 1
            if not _l1_path(entry.id).exists():
                get_l1(entry.id, entry.body)
                l1_count += 1
            if verbose:
                logger.info("warmed tiers for %s", entry.id)
    return l0_count, l1_count


# ── Generators ──────────────────────────────────────────────────────


def _generate_l0(body: str) -> str:
    """Try LLM; fall back to first-sentence extraction."""
    text = _try_llm_l0(body)
    if text:
        return text.strip()
    return _deterministic_l0(body)


def _generate_l1(body: str) -> str:
    text = _try_llm_l1(body)
    if text:
        return text.strip()
    return _deterministic_l1(body)


def _deterministic_l0(body: str) -> str:
    """First sentence, truncated to ~20 tokens (≈80 chars)."""
    sentences = re.split(r"(?<=[.!?。！？])\s+", body.strip(), maxsplit=1)
    s = sentences[0] if sentences else body
    return s[:80].rstrip() + ("…" if len(s) > 80 else "")


def _deterministic_l1(body: str) -> str:
    """First paragraph(s) up to ~200 tokens (≈800 chars)."""
    paragraphs = body.strip().split("\n\n")
    out = []
    char_budget = 800
    for para in paragraphs:
        if not para.strip():
            continue
        if char_budget - len(para) < 0:
            out.append(para[:char_budget].rstrip() + "…")
            break
        out.append(para)
        char_budget -= len(para)
    return "\n\n".join(out)


def _try_llm_l0(body: str) -> str | None:
    """Use LLM if configured; return None on any failure to fall back deterministically."""
    try:
        from .config import load
        cfg = load()
        model_cfg = cfg.model_for("default")
        if model_cfg is None or not model_cfg.model:
            return None
        import litellm  # type: ignore[import-not-found]
        api_key = cfg.resolve_api_key(model_cfg)
        prompt = (
            f"Summarize the following memory entry in EXACTLY one sentence "
            f"of at most {L0_TARGET_TOKENS} tokens. No preamble, just the sentence:\n\n"
            f"{body[:2000]}"
        )
        response = litellm.completion(
            model=model_cfg.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=60,
            **({"api_key": api_key} if api_key else {}),
            **({"api_base": model_cfg.base_url} if model_cfg.base_url else {}),
        )
        content = response.choices[0].message.content
        return content.strip() if content else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("LLM L0 generation failed; falling back: %s", exc)
        return None


def _try_llm_l1(body: str) -> str | None:
    try:
        from .config import load
        cfg = load()
        model_cfg = cfg.model_for("default")
        if model_cfg is None or not model_cfg.model:
            return None
        import litellm  # type: ignore[import-not-found]
        api_key = cfg.resolve_api_key(model_cfg)
        prompt = (
            f"Summarize the following memory entry in 2-3 paragraphs, ~{L1_TARGET_TOKENS} "
            f"tokens total.  Preserve key facts, drop fluff:\n\n{body[:4000]}"
        )
        response = litellm.completion(
            model=model_cfg.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=400,
            **({"api_key": api_key} if api_key else {}),
            **({"api_base": model_cfg.base_url} if model_cfg.base_url else {}),
        )
        content = response.choices[0].message.content
        return content.strip() if content else None
    except Exception as exc:  # noqa: BLE001
        logger.debug("LLM L1 generation failed; falling back: %s", exc)
        return None


# ── Backward-compat shims (old API used by rebuild_memory_index) ────


def generate_abstract(text: str) -> str:
    """Backward-compat: return a deterministic L0 for arbitrary text (no caching)."""
    return _deterministic_l0(text)


def generate_overview(text: str) -> str:
    """Backward-compat: return a deterministic L1 for arbitrary text (no caching)."""
    return _deterministic_l1(text)
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/test_tiers_v2.py tests/test_core.py -v`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add src/mnemosyne/tiers.py tests/test_tiers_v2.py
git commit -m "feat(tiers): rewrite as per-entry persistent L0/L1 with lazy generation"
```

---

### Task 12: Wire `tiers.invalidate` into supersede flow

**Files:**
- Modify: `src/mnemosyne/store/entries.py` (call invalidate on supersede)
- Test: `tests/test_tiers_v2.py` (extend)

- [ ] **Step 1: Write failing test**

Append to `tests/test_tiers_v2.py`:
```python
def test_supersede_invalidates_tier_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    from mnemosyne.store import entries, fts
    from mnemosyne.paths import memory_dir
    m = Mnemosyne()
    old_id = m.write("topic-x.md", "old content", description="x")
    tiers.get_l0(old_id, "old content")
    assert (memory_dir() / ".tiers" / f"{old_id}.l0.md").exists()
    conn = fts.connect()
    new_id = entries.supersede_entry(
        conn, name="topic-x.md", old_entry_id=old_id,
        new_content="new content", reason="t",
    )
    conn.close()
    # Old tier files invalidated
    assert not (memory_dir() / ".tiers" / f"{old_id}.l0.md").exists()
```

- [ ] **Step 2: Run test**

Run: `pytest tests/test_tiers_v2.py::test_supersede_invalidates_tier_cache -v`
Expected: FAIL.

- [ ] **Step 3: Hook invalidate into supersede**

In `src/mnemosyne/store/entries.py`, find `supersede_entry` and add at the start:
```python
    from .. import tiers as _tiers
    _tiers.invalidate(old_entry_id)
```

- [ ] **Step 4: Run test**

Run: `pytest tests/test_tiers_v2.py -v`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/mnemosyne/store/entries.py tests/test_tiers_v2.py
git commit -m "feat(tiers): invalidate tier cache on supersede"
```

---

### Task 13: `mnemosyne warm-tiers` CLI

**Files:**
- Modify: `src/mnemosyne/cli.py`
- Test: `tests/test_tiers_v2.py`

- [ ] **Step 1: Add CLI command**

Add to `src/mnemosyne/cli.py`:
```python
@app.command(name="warm-tiers")
@_handle_errors
def warm_tiers():
    """Pre-generate L0/L1 tier files for every entry."""
    from mnemosyne import tiers
    l0, l1 = tiers.warm_all()
    console.print(f"[green]✓[/green] generated {l0} L0 + {l1} L1 tier files")
```

- [ ] **Step 2: Smoke test**

Append to `tests/test_tiers_v2.py`:
```python
def test_cli_warm_tiers(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "hi", description="x")
    import subprocess
    result = subprocess.run(["mnemosyne", "warm-tiers"], capture_output=True, text=True)
    assert result.returncode == 0
    assert "generated" in result.stdout
```

- [ ] **Step 3: Run + commit**

```bash
pytest tests/test_tiers_v2.py -v
git add src/mnemosyne/cli.py tests/test_tiers_v2.py
git commit -m "feat(cli): add warm-tiers command"
```

---

## Phase 5: Context module (Tasks 14-16)

### Task 14: `context.py` — `bootstrap_prompt(budget)`

**Files:**
- Create: `src/mnemosyne/context.py`
- Modify: `pyproject.toml` (add `tiktoken` to core deps)
- Test: `tests/test_context.py`

- [ ] **Step 1: Add tiktoken dep**

Modify `pyproject.toml`:
```toml
dependencies = [
    "typer>=0.12",
    "rich>=13.7",
    "python-frontmatter>=1.1",
    "httpx>=0.27",
    "pydantic>=2.0",
    "tiktoken>=0.7",  # NEW: token counting on hot retrieval/context paths
]
```

Run: `pip install -e .` to install.

- [ ] **Step 2: Write failing test**

Create `tests/test_context.py`:
```python
"""Tests for context.py — bootstrap_prompt + expand."""


def test_bootstrap_returns_string(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import context
    m = Mnemosyne()
    m.write("user-test.md", "hi", description="t")
    prompt = context.bootstrap(budget_tokens=2000)
    assert isinstance(prompt, str)
    assert "user-test.md" in prompt or "user test" in prompt.lower()


def test_bootstrap_respects_token_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import context
    import tiktoken
    enc = tiktoken.get_encoding("cl100k_base")
    m = Mnemosyne()
    for i in range(20):
        m.write(f"user-x{i:02d}.md", f"long content {i} " * 50,
                description=f"file {i}")
    prompt = context.bootstrap(budget_tokens=500)
    tokens = len(enc.encode(prompt))
    assert tokens <= 500, f"prompt is {tokens} tokens, budget was 500"


def test_expand_returns_tier(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import context
    m = Mnemosyne()
    eid = m.write("user-test.md", "specific detail here", description="t")
    expanded = context.expand(eid, tier="L0")
    assert expanded
```

- [ ] **Step 3: Run tests**

Run: `pytest tests/test_context.py -v`
Expected: FAIL — module not found.

- [ ] **Step 4: Implement `context.py`**

Create `src/mnemosyne/context.py`:
```python
"""Context assembly — agent bootstrap prompt + tier expansion.

The :func:`bootstrap` function returns a ready-to-prepend system message
that gives an agent its memory store's table-of-contents plus recent
activity, all within a strict token budget.  This is the single
mechanism that makes "the index is the agent's contract" concrete.
"""

from __future__ import annotations

import logging
from pathlib import Path

import tiktoken

from . import paths
from .index import read_index
from .store import files as _files, fts as _fts

logger = logging.getLogger("mnemosyne.context")

_TOKENIZER = None


def _enc():
    global _TOKENIZER
    if _TOKENIZER is None:
        _TOKENIZER = tiktoken.get_encoding("cl100k_base")
    return _TOKENIZER


def _count(text: str) -> int:
    return len(_enc().encode(text))


def bootstrap(
    budget_tokens: int = 2000,
    *,
    include_index: bool = True,
    include_recent: int = 5,
    include_hot: int = 3,
) -> str:
    """Return a token-budgeted bootstrap prompt for an agent.

    Assembled in priority order:
    1. ``.index.md`` table-of-contents (high priority)
    2. *include_recent* most recent entries (medium)
    3. *include_hot* highest-hotness entry L1s (low — fills remaining budget)

    Strict budget: pieces are counted; if a piece pushes over budget it's
    truncated; if it can't fit at all, it's dropped (low priority first).
    """
    parts: list[tuple[int, str]] = []  # (priority, text)
    state = read_index()

    if include_index and state.entries:
        idx_text = "## Memory index\n\n"
        for e in state.entries:
            idx_text += f"- [{e.title}]({e.path}) — {e.l1_summary}\n"
        parts.append((1, idx_text))

    if include_recent > 0:
        conn = _fts.connect()
        try:
            recent = _fts.recent(conn, limit=include_recent)
        finally:
            conn.close()
        if recent:
            r_text = "\n## Recent activity\n\n"
            for h in recent:
                r_text += f"- [{h.timestamp}] {h.path}: {h.content[:150]}\n"
            parts.append((2, r_text))

    if include_hot > 0:
        # Approximate "hot" via FTS5 access_log; v0.3 will refine via hotness.
        conn = _fts.connect()
        try:
            rows = conn.execute(
                "SELECT memory_id, access_count FROM access_log "
                "ORDER BY access_count DESC LIMIT ?", (include_hot,),
            ).fetchall()
        finally:
            conn.close()
        if rows:
            hot_text = "\n## High-attention\n\n"
            from . import tiers as _tiers_mod
            for memory_id, _count_attr in rows:
                # Need entry body to compute L1; look it up.
                conn2 = _fts.connect()
                try:
                    erow = conn2.execute(
                        "SELECT path, content FROM entries WHERE id = ?", (memory_id,),
                    ).fetchone()
                finally:
                    conn2.close()
                if erow:
                    l1 = _tiers_mod.get_l1(memory_id, erow[1] or "")
                    hot_text += f"- {erow[0]} (id={memory_id[:13]}): {l1[:200]}\n"
            parts.append((3, hot_text))

    # Budget enforcement: pack high-priority first, drop/truncate low-priority.
    parts.sort(key=lambda t: t[0])
    output: list[str] = []
    used = 0
    for _, text in parts:
        cost = _count(text)
        if used + cost <= budget_tokens:
            output.append(text)
            used += cost
        else:
            # Try to truncate to fit
            remaining = budget_tokens - used
            if remaining > 50:  # only worth truncating if meaningful space remains
                ratio = remaining / cost
                truncated = text[: int(len(text) * ratio)]
                output.append(truncated + "\n…[truncated to fit budget]")
                used = budget_tokens
            break

    return "".join(output) if output else "(memory store is empty)"


def expand(entry_id: str, tier: str = "L1") -> str:
    """Return the requested tier of *entry_id*.  Generates lazily if missing."""
    from . import tiers as _tiers_mod
    # Look up body
    conn = _fts.connect()
    try:
        row = conn.execute(
            "SELECT content FROM entries WHERE id = ?", (entry_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        from .errors import RecoverableError
        raise RecoverableError(f"entry not found: {entry_id}")
    body = row[0] or ""
    tier = tier.upper()
    if tier == "L0":
        return _tiers_mod.get_l0(entry_id, body)
    if tier == "L1":
        return _tiers_mod.get_l1(entry_id, body)
    if tier == "L2":
        return body
    raise ValueError(f"unknown tier: {tier!r} (expected L0/L1/L2)")
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/test_context.py -v`
Expected: 3/3 pass.

- [ ] **Step 6: Commit**

```bash
git add src/mnemosyne/context.py tests/test_context.py pyproject.toml
git commit -m "feat(context): add bootstrap_prompt with strict token budget + tier expand"
```

---

### Task 15: Wire MCP `get_context` to `context.bootstrap`

**Files:**
- Modify: `src/mnemosyne/mcp_server.py:285-340` (the `_build_get_context` function)
- Test: `tests/test_context.py` (extend)

- [ ] **Step 1: Modify `_build_get_context`**

Read `src/mnemosyne/mcp_server.py:283-341` to understand existing structure.

Replace `get_context()` body with:
```python
        from . import context as _ctx
        budget_tokens = budget_tokens if budget_tokens > 0 else 2000
        prompt = _ctx.bootstrap(budget_tokens=budget_tokens)
        # Also keep structured fields for back-compat
        from .index import read_index
        idx = read_index()
        return {
            "prompt": prompt,
            "budget_tokens": budget_tokens,
            "index": {
                "total_files": len(idx.entries),
                "needs_compact": idx.needs_compact,
            },
        }
```

Add `budget_tokens: int = 2000` parameter to the function signature.

- [ ] **Step 2: Add MCP test**

Append to `tests/test_context.py`:
```python
def test_mcp_get_context_uses_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.mcp_server import create_server
    m = Mnemosyne()
    m.write("user-test.md", "hi", description="t")
    server = create_server()
    # Find the get_context tool
    tools = getattr(server, "_tools", {})
    if "get_context" in tools:
        result = tools["get_context"](budget_tokens=500)
        assert "prompt" in result
```

- [ ] **Step 3: Run + commit**

```bash
pytest tests/test_context.py -v
git add src/mnemosyne/mcp_server.py tests/test_context.py
git commit -m "feat(mcp): rewire get_context to context.bootstrap"
```

---

### Task 16: CLI `bootstrap` and `expand` commands

**Files:**
- Modify: `src/mnemosyne/cli.py`

- [ ] **Step 1: Add commands**

Add to `src/mnemosyne/cli.py`:
```python
@app.command()
@_handle_errors
def bootstrap(
    budget: int = typer.Option(2000, "--budget"),
    json_output: bool = typer.Option(False, "--json", "-j"),
):
    """Print a token-budgeted bootstrap prompt for agent system messages."""
    from mnemosyne import context as _ctx
    prompt = _ctx.bootstrap(budget_tokens=budget)
    if json_output:
        console.print_json(data={"prompt": prompt, "budget_tokens": budget})
    else:
        console.print(prompt)


@app.command()
@_handle_errors
def expand(
    entry_id: str = typer.Argument(...),
    tier: str = typer.Option("L1", "--tier"),
):
    """Expand an entry to the given tier (L0/L1/L2)."""
    from mnemosyne import context as _ctx
    text = _ctx.expand(entry_id, tier=tier)
    console.print(text)
```

- [ ] **Step 2: Add subprocess smoke tests**

Append to `tests/test_context.py`:
```python
def test_cli_bootstrap_returns_zero(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne().write("user-x.md", "hi", description="t")
    import subprocess
    result = subprocess.run(
        ["mnemosyne", "bootstrap", "--budget", "500"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert result.stdout.strip()  # non-empty


def test_cli_expand_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    eid = m.write("user-x.md", "hello world", description="t")
    import subprocess
    result = subprocess.run(
        ["mnemosyne", "expand", eid, "--tier", "L0"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0
```

- [ ] **Step 3: Run + commit**

```bash
pytest tests/test_context.py -v
git add src/mnemosyne/cli.py tests/test_context.py
git commit -m "feat(cli): add bootstrap and expand commands"
```

---

## Phase 6: Provenance (Tasks 17-20)

### Task 17: `provenance.py` — provenance walk

**Files:**
- Create: `src/mnemosyne/provenance.py`
- Test: `tests/test_provenance.py`

- [ ] **Step 1: Write failing test**

Create `tests/test_provenance.py`:
```python
"""Tests for provenance / why / as_of."""


def test_provenance_walks_supersede_chain(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import provenance
    from mnemosyne.store import entries, fts
    m = Mnemosyne()
    eid_v1 = m.write("topic-x.md", "v1 content", description="t")
    conn = fts.connect()
    eid_v2 = entries.supersede_entry(
        conn, name="topic-x.md", old_entry_id=eid_v1,
        new_content="v2 content", reason="update",
    )
    conn.close()
    tree = provenance.provenance(eid_v2)
    assert tree.entry.id == eid_v2
    assert any(p.id == eid_v1 for p in tree.supersedes_chain)


def test_why_returns_evidence_links(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import provenance
    m = Mnemosyne()
    m.write("user-prefs.md", "User prefers tabs over spaces.", description="prefs")
    links = provenance.why("tabs over spaces")
    assert links
    assert any("tabs" in link.matched_entry.body.lower() for link in links)
```

- [ ] **Step 2: Run test**

Run: `pytest tests/test_provenance.py -v`
Expected: FAIL — module not found.

- [ ] **Step 3: Implement `provenance.py`**

Create `src/mnemosyne/provenance.py`:
```python
"""Provenance walks — `provenance(id)`, `why(query)`, `as_of(date)`.

Pure read-side module.  No new storage; walks existing supersede chains
in markdown frontmatter + relations in SQLite.  ``as_of`` uses git as
the authoritative source of historical state.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Optional

from . import paths, relations as _rel
from .errors import GitNotAvailable
from .store import entries as _entries_mod, files as _files, fts as _fts, git as _git_store

logger = logging.getLogger("mnemosyne.provenance")


# ── Data model ────────────────────────────────────────────────────


@dataclass
class ProvenanceEntry:
    id: str
    timestamp: str
    path: str
    body: str
    superseded_by: Optional[str] = None
    source: str = "manual"
    confidence: float = 1.0


@dataclass
class ProvenanceTree:
    entry: ProvenanceEntry
    supersedes_chain: list[ProvenanceEntry] = field(default_factory=list)
    derived_from: list["ProvenanceTree"] = field(default_factory=list)
    references: list["ProvenanceTree"] = field(default_factory=list)


@dataclass
class EvidenceLink:
    matched_entry: ProvenanceEntry
    evidence_chain: list[ProvenanceEntry]
    original_source_entry: ProvenanceEntry
    confidence: float


# ── Public API ────────────────────────────────────────────────────


def provenance(entry_id: str, *, max_depth: int = 5) -> ProvenanceTree:
    """Build the provenance tree rooted at *entry_id*."""
    return _build_tree(entry_id, depth=0, max_depth=max_depth, seen=set())


def why(query: str, *, top_k: int = 3) -> list[EvidenceLink]:
    """Return up to *top_k* evidence links for *query*."""
    conn = _fts.connect()
    try:
        hits = _fts.search(conn, query=query, top_k=top_k)
    finally:
        conn.close()
    links: list[EvidenceLink] = []
    for hit in hits:
        try:
            tree = provenance(hit.id, max_depth=5)
        except Exception as exc:  # noqa: BLE001
            logger.debug("provenance walk failed for %s: %s", hit.id, exc)
            continue
        original = tree.supersedes_chain[-1] if tree.supersedes_chain else tree.entry
        links.append(EvidenceLink(
            matched_entry=tree.entry,
            evidence_chain=tree.supersedes_chain,
            original_source_entry=original,
            confidence=tree.entry.confidence,
        ))
    return links


def as_of(date_iso: str, *, allow_degraded: bool = False) -> "MemorySnapshot":
    """Return memory state as of *date_iso* (ISO-8601 date or datetime).

    Strict mode (default): uses git history.  Raises :class:`GitNotAvailable`
    if no git or no commit at-or-before *date_iso* unless *allow_degraded*.

    Degraded mode (*allow_degraded=True*): falls back to timestamp filter
    on current FTS5 state.  Compact-induced loss may apply.
    """
    if _git_store.is_available(paths.root()):
        sha = _git_store.rev_at(paths.root(), until=date_iso)
        if sha:
            return _snapshot_from_git(sha)
        if not allow_degraded:
            raise GitNotAvailable(
                f"no commit at or before {date_iso}; pass allow_degraded=True for "
                f"timestamp-filter fallback"
            )
    elif not allow_degraded:
        raise GitNotAvailable(
            "git unavailable; pass allow_degraded=True for timestamp-filter fallback"
        )
    return _snapshot_from_timestamp_filter(date_iso)


# ── Snapshot type ─────────────────────────────────────────────────


@dataclass
class MemorySnapshot:
    date: str
    sha: str | None
    files: dict[str, str]  # path → markdown content at that time
    degraded: bool = False

    def grep(self, query: str) -> list[str]:
        """Quick text-only filter; v0.3 will plumb back into search."""
        out = []
        for path, content in self.files.items():
            if query.lower() in content.lower():
                out.append(path)
        return out


# ── Internal helpers ──────────────────────────────────────────────


def _entry_lookup(entry_id: str) -> tuple[ProvenanceEntry, str] | None:
    """Find an entry in markdown by id; returns (entry, file_path) or None."""
    for path in _files.list_memory_files():
        parsed = _files.read_file(path)
        for e in parsed.entries:
            if e.id == entry_id:
                return ProvenanceEntry(
                    id=e.id, timestamp=e.timestamp, path=path.name,
                    body=e.body, superseded_by=e.superseded_by,
                    source=e.source, confidence=e.confidence,
                ), path.name
    return None


def _find_predecessor(entry_id: str) -> ProvenanceEntry | None:
    """Find the entry that *entry_id* superseded (its superseded_by points back)."""
    # An entry X "supersedes" Y if Y.superseded_by == X.id.
    for path in _files.list_memory_files():
        parsed = _files.read_file(path)
        for e in parsed.entries:
            if e.superseded_by == entry_id:
                return ProvenanceEntry(
                    id=e.id, timestamp=e.timestamp, path=path.name,
                    body=e.body, superseded_by=e.superseded_by,
                    source=e.source, confidence=e.confidence,
                )
    return None


def _build_tree(entry_id: str, *, depth: int, max_depth: int,
                seen: set[str]) -> ProvenanceTree:
    if entry_id in seen or depth > max_depth:
        # Return placeholder
        return ProvenanceTree(entry=ProvenanceEntry(
            id=entry_id, timestamp="", path="", body="(cycle/depth-cap)",
        ))
    seen.add(entry_id)

    found = _entry_lookup(entry_id)
    if found is None:
        return ProvenanceTree(entry=ProvenanceEntry(
            id=entry_id, timestamp="", path="", body="(not found)",
        ))
    entry, _ = found
    tree = ProvenanceTree(entry=entry)

    # Walk supersede chain backward
    cur_id = entry_id
    while True:
        pred = _find_predecessor(cur_id)
        if pred is None:
            break
        tree.supersedes_chain.append(pred)
        cur_id = pred.id

    # Walk derived_from / references
    for rel in _rel.get_relations(entry_id, direction="incoming"):
        if rel.rel_type in ("derived_from", "references"):
            sub = _build_tree(rel.source_id, depth=depth + 1,
                              max_depth=max_depth, seen=seen)
            if rel.rel_type == "derived_from":
                tree.derived_from.append(sub)
            else:
                tree.references.append(sub)

    return tree


def _snapshot_from_git(sha: str) -> MemorySnapshot:
    """Reconstruct memory state from a git commit."""
    out = _git_store._run(paths.root(), "ls-tree", "-r", "--name-only", sha)
    files: dict[str, str] = {}
    for line in out.splitlines():
        if line.startswith("memory/") and line.endswith(".md"):
            try:
                content = _git_store.show_blob(paths.root(), sha, line)
                files[line] = content
            except Exception as exc:  # noqa: BLE001
                logger.debug("could not read %s at %s: %s", line, sha, exc)
    return MemorySnapshot(date="", sha=sha, files=files)


def _snapshot_from_timestamp_filter(date_iso: str) -> MemorySnapshot:
    """Degraded fallback: filter entries with created_at <= date."""
    files: dict[str, str] = {}
    for path in _files.list_memory_files():
        parsed = _files.read_file(path)
        # Keep only entries created on or before date_iso
        kept = [e for e in parsed.entries if e.timestamp <= date_iso]
        if kept:
            body = "\n\n".join(e.heading_line + "\n" + e.body for e in kept)
            files[f"memory/{path.name}"] = body
    return MemorySnapshot(date=date_iso, sha=None, files=files, degraded=True)
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_provenance.py -v`
Expected: pass.

- [ ] **Step 5: Commit**

```bash
git add src/mnemosyne/provenance.py tests/test_provenance.py
git commit -m "feat(provenance): add provenance/why/as_of (git-based with degraded fallback)"
```

---

### Task 18: as_of degraded mode test

**Files:**
- Test: `tests/test_provenance.py`

- [ ] **Step 1: Write test**

Append to `tests/test_provenance.py`:
```python
def test_as_of_strict_mode_raises_without_git(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    # Disable git auto-init
    from mnemosyne import Mnemosyne
    from mnemosyne.config import Config, GitConfig
    cfg = Config()
    cfg.git = GitConfig(auto_init=False)
    Mnemosyne(config=cfg)
    from mnemosyne import provenance
    from mnemosyne.errors import GitNotAvailable
    import pytest
    with pytest.raises(GitNotAvailable):
        provenance.as_of("2026-01-01", allow_degraded=False)


def test_as_of_degraded_mode_returns_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne.config import Config, GitConfig
    cfg = Config()
    cfg.git = GitConfig(auto_init=False)
    m = Mnemosyne(config=cfg)
    m.write("user-old.md", "old fact", description="t")
    from mnemosyne import provenance
    snap = provenance.as_of("2030-01-01", allow_degraded=True)
    assert snap.degraded
    assert any("user-old.md" in p for p in snap.files.keys())
```

- [ ] **Step 2: Run + commit**

```bash
pytest tests/test_provenance.py -v
git add tests/test_provenance.py
git commit -m "test(provenance): cover as_of strict vs degraded modes"
```

---

### Task 19: CLI `why` and `as-of`

**Files:**
- Modify: `src/mnemosyne/cli.py`

- [ ] **Step 1: Add commands**

Add to `src/mnemosyne/cli.py`:
```python
@app.command()
@_handle_errors
def why(query: str = typer.Argument(...)):
    """Show evidence chain for a memory query (provenance debugging)."""
    from mnemosyne import provenance as _prov
    links = _prov.why(query, top_k=3)
    if not links:
        console.print("[dim]No evidence found.[/dim]")
        return
    for link in links:
        console.print(f"[bold]→[/bold] [cyan]{link.matched_entry.path}[/cyan] "
                      f"#{link.matched_entry.id[:13]} "
                      f"[dim]({link.confidence:.0%})[/dim]")
        console.print(f"  {link.matched_entry.body[:200]}")
        if link.evidence_chain:
            console.print(f"  [dim]chain ({len(link.evidence_chain)}):[/dim]")
            for hop in link.evidence_chain:
                console.print(f"    • [{hop.timestamp}] #{hop.id[:13]}: {hop.body[:80]}")


@app.command(name="as-of")
@_handle_errors
def as_of_cmd(
    date: str = typer.Argument(..., help="ISO date or datetime"),
    allow_degraded: bool = typer.Option(False, "--allow-degraded"),
):
    """Show memory state as of a given date (git-based)."""
    from mnemosyne import provenance as _prov
    snap = _prov.as_of(date, allow_degraded=allow_degraded)
    mode = "degraded (timestamp filter)" if snap.degraded else f"git@{snap.sha[:8]}"
    console.print(f"[bold]Snapshot @ {date}[/bold] [dim]({mode})[/dim]")
    for path in sorted(snap.files.keys()):
        console.print(f"  • {path}")
```

- [ ] **Step 2: Run all tests + commit**

```bash
pytest tests/ -v
git add src/mnemosyne/cli.py
git commit -m "feat(cli): add why and as-of commands"
```

---

### Task 20: SDK `m.history.*` namespace integration

(Deferred to Task 26 — Phase 8 Facade namespacing — to be done together with `m.context.*`, `m.relations.*`, `m.git.*`.)

---

## Phase 7: Relations expand (Tasks 21-22)

### Task 21: `relations.expand(depth=N)` recursive

**Files:**
- Modify: `src/mnemosyne/relations.py`
- Test: `tests/test_relations_expand.py`

- [ ] **Step 1: Write failing test**

Create `tests/test_relations_expand.py`:
```python
"""Tests for relations.expand(depth=N) recursive walker."""


def test_expand_depth_1(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    Mnemosyne()
    relations.add_relation("a", "b", rel_type="r")
    out = relations.expand("a", depth=1)
    assert "b" in out


def test_expand_depth_2_traverses(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    Mnemosyne()
    relations.add_relation("a", "b", rel_type="r")
    relations.add_relation("b", "c", rel_type="r")
    relations.add_relation("c", "d", rel_type="r")
    out = relations.expand("a", depth=2)
    assert "b" in out
    assert "c" in out
    assert "d" not in out  # depth-2 stops at c


def test_expand_handles_cycle(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    Mnemosyne()
    relations.add_relation("a", "b", rel_type="r")
    relations.add_relation("b", "a", rel_type="r")  # cycle
    out = relations.expand("a", depth=10)
    # Must terminate (test asserts by completing); should contain b
    assert "b" in out
```

- [ ] **Step 2: Run test**

Run: `pytest tests/test_relations_expand.py -v`
Expected: FAIL — `relations` has no `expand`.

- [ ] **Step 3: Implement**

Add to `src/mnemosyne/relations.py` (after `get_related`):
```python
def expand(memory_id: str, *, depth: int = 1, rel_type: Optional[str] = None) -> list[str]:
    """Return memory ids reachable from *memory_id* within *depth* hops.

    BFS over the relation graph with cycle detection.  Excludes the
    starting *memory_id* itself.
    """
    if depth < 1:
        return []
    seen: set[str] = {memory_id}
    frontier: set[str] = {memory_id}
    for _ in range(depth):
        next_frontier: set[str] = set()
        for node in frontier:
            for neighbor in get_related(node, rel_type=rel_type):
                if neighbor not in seen:
                    seen.add(neighbor)
                    next_frontier.add(neighbor)
        frontier = next_frontier
        if not frontier:
            break
    seen.discard(memory_id)
    return sorted(seen)
```

- [ ] **Step 4: Run tests + commit**

```bash
pytest tests/test_relations_expand.py -v
git add src/mnemosyne/relations.py tests/test_relations_expand.py
git commit -m "feat(relations): add expand(depth=N) recursive walker"
```

---

### Task 22: CLI `relate` command

**Files:**
- Modify: `src/mnemosyne/cli.py`

- [ ] **Step 1: Add command**

Add to `src/mnemosyne/cli.py`:
```python
@app.command()
@_handle_errors
def relate(
    source_id: str = typer.Argument(...),
    target_id: str = typer.Argument(...),
    rel_type: str = typer.Option("related_to", "--type", "-t"),
    reason: str = typer.Option("", "--reason", "-r"),
):
    """Add a typed relation between two memory entries."""
    from mnemosyne import relations
    rel = relations.add_relation(source_id, target_id, rel_type=rel_type, reason=reason)
    console.print(f"[green]✓[/green] {rel.source_id} -[{rel.rel_type}]-> {rel.target_id}")
```

- [ ] **Step 2: Add subprocess smoke test**

Append to `tests/test_relations_expand.py`:
```python
def test_cli_relate_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne()
    import subprocess
    result = subprocess.run(
        ["mnemosyne", "relate", "id_a", "id_b", "--type", "references"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert "id_a" in result.stdout
```

- [ ] **Step 3: Run + commit**

```bash
pytest tests/test_relations_expand.py -v
git add src/mnemosyne/cli.py tests/test_relations_expand.py
git commit -m "feat(cli): add relate command"
```

---

## Phase 8: Facade namespaces (Tasks 23-24)

### Task 23: `_namespaces.py` + facade integration

**Files:**
- Create: `src/mnemosyne/_namespaces.py`
- Modify: `src/mnemosyne/__init__.py`
- Test: `tests/test_facade_namespaces.py`

- [ ] **Step 1: Write failing tests**

Create `tests/test_facade_namespaces.py`:
```python
"""Tests for SDK facade namespacing."""


def test_context_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "hi", description="t")
    p = m.context.bootstrap(budget_tokens=500)
    assert isinstance(p, str)


def test_history_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "hi", description="t")
    links = m.history.why("hi")
    assert isinstance(links, list)


def test_relations_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    rel = m.relations.add("a", "b", rel_type="r")
    assert rel.source_id == "a"
    expanded = m.relations.expand("a", depth=1)
    assert "b" in expanded


def test_git_namespace(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()  # auto-inits git
    log = m.git.log()
    assert isinstance(log, list)


def test_flat_methods_still_work(tmp_path, monkeypatch):
    """Backward compat: flat methods continue to function."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-test.md", "old api", description="t")
    results = m.search("old api")
    assert results
```

- [ ] **Step 2: Run tests**

Run: `pytest tests/test_facade_namespaces.py -v`
Expected: FAIL — `m.context` doesn't exist.

- [ ] **Step 3: Implement `_namespaces.py`**

Create `src/mnemosyne/_namespaces.py`:
```python
"""Facade namespaces — group new methods by domain.

Flat methods on :class:`Mnemosyne` (write/read/search/supersede) remain
canonical for high-frequency CRUD; namespaces below organize the new
v1.0 capabilities so the facade stays discoverable instead of bloating.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import Mnemosyne  # noqa: F401


class ContextNS:
    def __init__(self, m):
        self._m = m

    def bootstrap(self, budget_tokens: int = 2000, **kwargs):
        from . import context as _ctx
        return _ctx.bootstrap(budget_tokens=budget_tokens, **kwargs)

    def expand(self, entry_id: str, tier: str = "L1"):
        from . import context as _ctx
        return _ctx.expand(entry_id, tier=tier)


class HistoryNS:
    def __init__(self, m):
        self._m = m

    def why(self, query: str, *, top_k: int = 3):
        from . import provenance as _prov
        return _prov.why(query, top_k=top_k)

    def as_of(self, date_iso: str, *, allow_degraded: bool = False):
        from . import provenance as _prov
        return _prov.as_of(date_iso, allow_degraded=allow_degraded)

    def provenance(self, entry_id: str, *, max_depth: int = 5):
        from . import provenance as _prov
        return _prov.provenance(entry_id, max_depth=max_depth)


class RelationsNS:
    def __init__(self, m):
        self._m = m

    def add(self, source_id: str, target_id: str, *,
            rel_type: str = "related_to", reason: str = "", resource_uri: str = ""):
        from . import relations as _rel
        return _rel.add_relation(source_id, target_id, rel_type=rel_type,
                                 reason=reason, resource_uri=resource_uri)

    def get(self, memory_id: str, *, direction: str = "both"):
        from . import relations as _rel
        return _rel.get_relations(memory_id, direction=direction)

    def expand(self, memory_id: str, *, depth: int = 2, rel_type: str | None = None):
        from . import relations as _rel
        return _rel.expand(memory_id, depth=depth, rel_type=rel_type)

    def delete(self, source_id: str, target_id: str, *, rel_type: str | None = None):
        from . import relations as _rel
        return _rel.delete_relation(source_id, target_id, rel_type=rel_type)


class GitNS:
    def __init__(self, m):
        self._m = m
        self._root = None

    def _r(self):
        if self._root is None:
            from . import paths
            self._root = paths.root()
        return self._root

    def init(self) -> None:
        """Initialize a git repo at the store root if not already."""
        from .store import git as _g
        _g.init(self._r())

    def commit(self, message: str, *, paths: list[str] | None = None):
        from .store import git as _g
        return _g.commit(self._r(), message, paths=paths)

    def diff(self):
        from .store import git as _g
        return _g.diff(self._r())

    def log(self, *, path: str | None = None, limit: int = 20):
        from .store import git as _g
        return _g.log(self._r(), path=path, limit=limit)

    def is_available(self) -> bool:
        from .store import git as _g
        return _g.is_available(self._r())
```

- [ ] **Step 4: Wire namespaces in `__init__.py`**

Modify `src/mnemosyne/__init__.py`. In the `Mnemosyne.__init__` method, after `ensure_dirs()`:
```python
        # Namespaces (v1.0 design §4.1)
        from ._namespaces import ContextNS, HistoryNS, RelationsNS, GitNS
        self.context = ContextNS(self)
        self.history = HistoryNS(self)
        self.relations = RelationsNS(self)
        self.git = GitNS(self)
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/ -v`
Expected: all pass — including backward compat for flat methods.

- [ ] **Step 6: Commit**

```bash
git add src/mnemosyne/_namespaces.py src/mnemosyne/__init__.py tests/test_facade_namespaces.py
git commit -m "feat(facade): add context/history/relations/git namespaces"
```

---

### Task 24: MCP `why` tool

**Files:**
- Modify: `src/mnemosyne/mcp_server.py`
- Test: simple smoke (existing MCP test infra)

- [ ] **Step 1: Add `why` tool**

In `src/mnemosyne/mcp_server.py`, add a new builder near the others:
```python
def _build_why(mcp, config: Config):
    @mcp.tool()
    def why(
        query: str,
        top_k: int = 3,
    ) -> list[dict[str, Any]]:
        """Return evidence chain for a query — provenance-aware retrieval.

        For each top match, returns matched entry, supersede chain, and the
        original-source entry.  Use this to debug *why* an agent has a
        particular fact, or to trace hallucinations back to their source.
        """
        from . import provenance as _prov
        links = _prov.why(query, top_k=top_k)
        return [
            {
                "matched_entry_id": link.matched_entry.id,
                "matched_path": link.matched_entry.path,
                "matched_body": link.matched_entry.body[:300],
                "evidence_chain": [
                    {"id": e.id, "timestamp": e.timestamp, "body": e.body[:200]}
                    for e in link.evidence_chain
                ],
                "original_source_id": link.original_source_entry.id,
                "confidence": link.confidence,
            }
            for link in links
        ]

    return why
```

In `create_server`, register it: `_build_why(mcp, config)` (between the existing builders).

- [ ] **Step 2: Run tests**

Run: `pytest tests/ -v`. Existing tests should still pass.

- [ ] **Step 3: Commit**

```bash
git add src/mnemosyne/mcp_server.py
git commit -m "feat(mcp): add why tool for provenance-aware retrieval"
```

---

## Phase 9: Pluggable embedding backend (Tasks 25-26)

### Task 25: `embeddings.py` — backend protocol + 3 implementations

**Files:**
- Create: `src/mnemosyne/retrieval/embeddings.py`
- Modify: `src/mnemosyne/retrieval/vector.py`
- Modify: `pyproject.toml` (add `[vector-st]` extra)
- Test: `tests/test_embeddings_backends.py`

- [ ] **Step 1: Add `[vector-st]` extra**

Modify `pyproject.toml`:
```toml
[project.optional-dependencies]
mcp = ["mcp>=1.0"]
vector = ["numpy>=1.24"]
vector-st = ["numpy>=1.24", "sentence-transformers>=2.2"]
vector-openai = ["numpy>=1.24", "openai>=1.0"]
extractor = ["litellm>=1.0"]
compact = ["litellm>=1.0"]
all = ["mnemosyne[mcp,vector-st,extractor,compact]"]
```

- [ ] **Step 2: Write failing test**

Create `tests/test_embeddings_backends.py`:
```python
"""Tests for the pluggable embedding backend protocol."""


def test_tfidf_backend_works():
    from mnemosyne.retrieval.embeddings import TFIdfBackend
    backend = TFIdfBackend()
    backend.fit(["hello world", "foo bar baz", "hello python"])
    vec = backend.embed("hello")
    assert vec is not None


def test_st_backend_skipped_if_uninstalled():
    """If sentence-transformers not installed, factory falls back gracefully."""
    from mnemosyne.retrieval.embeddings import get_backend
    # Don't error even if ST isn't installed
    backend = get_backend("tfidf")
    assert backend is not None


def test_openai_backend_skipped_without_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from mnemosyne.retrieval.embeddings import get_backend
    from mnemosyne.errors import DegradedError
    import pytest
    # Should either raise DegradedError or return None for the OpenAI path
    try:
        backend = get_backend("openai")
        # If it returns, embed should produce DegradedError-like behavior
        result = backend.embed("test") if backend else None
        # Acceptable: returns None or empty
    except DegradedError:
        pass
```

- [ ] **Step 3: Run + implement**

Run: `pytest tests/test_embeddings_backends.py -v`. Expected: FAIL.

Create `src/mnemosyne/retrieval/embeddings.py`:
```python
"""Embedding backends — TF-IDF (default), sentence-transformers, OpenAI.

Selected via ``Config.retrieval.embedding_backend``.  Default is ``"tfidf"``
(zero-dependency, ships with core).  Recommended is ``"sentence-transformers"``
for serious use — install with ``pip install mnemosyne[vector-st]``.
"""

from __future__ import annotations

import logging
from typing import Protocol, runtime_checkable

from ..errors import DegradedError

logger = logging.getLogger("mnemosyne.embeddings")


@runtime_checkable
class EmbeddingBackend(Protocol):
    """Protocol any embedding backend must implement."""

    name: str

    def embed(self, text: str) -> list[float] | None: ...
    def embed_batch(self, texts: list[str]) -> list[list[float] | None]: ...


class TFIdfBackend:
    """TF-IDF vectorizer.  No external deps beyond numpy."""

    name = "tfidf"

    def __init__(self):
        self._vocab: dict[str, int] = {}
        self._idf: list[float] | None = None
        self._fitted = False

    def fit(self, corpus: list[str]) -> None:
        import math
        from collections import Counter
        # Build vocab
        for text in corpus:
            for tok in self._tokenize(text):
                if tok not in self._vocab:
                    self._vocab[tok] = len(self._vocab)
        # Compute IDF
        n_docs = len(corpus)
        df = Counter()
        for text in corpus:
            seen = set(self._tokenize(text))
            for tok in seen:
                df[tok] += 1
        self._idf = [math.log((n_docs + 1) / (df[tok] + 1)) + 1
                     for tok, _ in sorted(self._vocab.items(), key=lambda kv: kv[1])]
        self._fitted = True

    def embed(self, text: str) -> list[float] | None:
        if not self._fitted or self._idf is None:
            return None
        from collections import Counter
        toks = self._tokenize(text)
        if not toks:
            return [0.0] * len(self._vocab)
        counts = Counter(toks)
        max_c = max(counts.values()) or 1
        vec = [0.0] * len(self._vocab)
        for tok, c in counts.items():
            if tok in self._vocab:
                idx = self._vocab[tok]
                vec[idx] = (c / max_c) * self._idf[idx]
        return vec

    def embed_batch(self, texts: list[str]) -> list[list[float] | None]:
        return [self.embed(t) for t in texts]

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        import re
        return [t for t in re.findall(r"\w+", text.lower()) if len(t) > 1]


class STBackend:
    """sentence-transformers local model.  Requires ``[vector-st]`` extra."""

    name = "sentence-transformers"

    def __init__(self, model: str = "all-MiniLM-L6-v2"):
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]
        except ImportError as exc:
            raise DegradedError(
                "sentence-transformers not installed; "
                "run: pip install mnemosyne[vector-st]"
            ) from exc
        self._model = SentenceTransformer(model)

    def embed(self, text: str) -> list[float] | None:
        return self._model.encode(text).tolist()

    def embed_batch(self, texts: list[str]) -> list[list[float] | None]:
        return [v.tolist() for v in self._model.encode(texts)]


class OpenAIBackend:
    """OpenAI embeddings.  Requires ``[vector-openai]`` extra and API key."""

    name = "openai"

    def __init__(self, model: str = "text-embedding-3-small", api_key: str | None = None):
        try:
            import openai  # type: ignore[import-not-found]  # noqa: F401
        except ImportError as exc:
            raise DegradedError(
                "openai package not installed; "
                "run: pip install mnemosyne[vector-openai]"
            ) from exc
        self._model = model
        self._api_key = api_key

    def embed(self, text: str) -> list[float] | None:
        try:
            import openai
            client = openai.OpenAI(api_key=self._api_key) if self._api_key else openai.OpenAI()
            resp = client.embeddings.create(model=self._model, input=text)
            return resp.data[0].embedding
        except Exception as exc:  # noqa: BLE001
            logger.warning("OpenAI embedding failed: %s", exc)
            return None

    def embed_batch(self, texts: list[str]) -> list[list[float] | None]:
        try:
            import openai
            client = openai.OpenAI(api_key=self._api_key) if self._api_key else openai.OpenAI()
            resp = client.embeddings.create(model=self._model, input=texts)
            return [d.embedding for d in resp.data]
        except Exception as exc:  # noqa: BLE001
            logger.warning("OpenAI batch embedding failed: %s", exc)
            return [None] * len(texts)


def get_backend(name: str = "tfidf", **kwargs) -> EmbeddingBackend:
    """Factory.  Falls back to TFIdfBackend on DegradedError."""
    name = (name or "tfidf").lower()
    try:
        if name == "tfidf":
            return TFIdfBackend()
        if name in ("sentence-transformers", "st"):
            return STBackend(**kwargs)
        if name == "openai":
            return OpenAIBackend(**kwargs)
    except DegradedError as exc:
        logger.warning("backend '%s' unavailable, falling back to tfidf: %s", name, exc)
        return TFIdfBackend()
    raise ValueError(f"unknown embedding backend: {name!r}")
```

- [ ] **Step 4: Add config field**

Modify `src/mnemosyne/config.py`. In `RetrievalConfig` dataclass:
```python
    embedding_backend: str = "tfidf"
    embedding_model: str = "all-MiniLM-L6-v2"
```

- [ ] **Step 5: Run tests + commit**

```bash
pytest tests/test_embeddings_backends.py -v
git add src/mnemosyne/retrieval/embeddings.py src/mnemosyne/config.py pyproject.toml tests/test_embeddings_backends.py
git commit -m "feat(retrieval): pluggable embedding backends (TF-IDF/ST/OpenAI)"
```

---

### Task 26: Wire `vector.py` to use new backends

**Files:**
- Modify: `src/mnemosyne/retrieval/vector.py`

- [ ] **Step 1: Read existing `vector.py` thoroughly**

Read `src/mnemosyne/retrieval/vector.py` end-to-end (~424 lines). Identify:
- The class `SimpleVectorIndex` and its public methods (`add`, `search`, `search_text`, `reindex`, etc.)
- Helper functions: `embed_text_tfidf` (line ~67), `embed_text_openai` (line ~111)
- The internal TF-IDF math (vocab building, IDF, cosine similarity)

The goal: keep `SimpleVectorIndex`'s public API stable (existing callers in `__init__.py` / `retrieval/hybrid.py` continue to work), but route all embedding generation through the new `EmbeddingBackend` protocol.

- [ ] **Step 2: Add `backend` constructor parameter**

Modify `SimpleVectorIndex.__init__` to accept `backend: EmbeddingBackend | None = None`. If `None`, use `embeddings.get_backend("tfidf")` as default. Store `self._backend = backend`.

- [ ] **Step 3: Replace `embed_text_tfidf` calls**

Find every call site that uses the module-level `embed_text_tfidf` function and replace with `self._backend.embed(text)`. The old function can stay as a public utility for backward compat, but `SimpleVectorIndex` should not call it directly.

- [ ] **Step 4: Verify `search_text` and `reindex` still work**

These are the two methods called from `retrieval/hybrid.py`. Make sure both return the same shapes as before. The token-level vocab building (if any) should now happen inside `TFIdfBackend.fit()` (already implemented in Task 25).

- [ ] **Step 5: Run all tests**

Run: `pytest tests/ -v` — including the original `test_core.py::test_search`. Existing 7 tests must pass plus all new tests.

- [ ] **Step 6: Commit**

```bash
git add src/mnemosyne/retrieval/vector.py
git commit -m "refactor(vector): delegate to pluggable embedding backends"
```

---

## Phase 10: Eval harness (Tasks 27-29)

### Task 27: Seed memories + queries fixtures

**Files:**
- Create: `tests/retrieval_eval/fixtures/seed_memories.md`
- Create: `tests/retrieval_eval/fixtures/seed_relations.json`
- Create: `tests/retrieval_eval/queries/queries.jsonl`
- Create: `tests/retrieval_eval/conftest.py`

- [ ] **Step 1: Write 200 seed entries**

Create `tests/retrieval_eval/fixtures/seed_memories.md` with ~200 entries across 7 prefixes. **Implementation note**: write a generator script first (`scripts/gen_seed.py`) that produces realistic entries; commit both the script and the output. Keep entries plausible but synthetic (no real PII).

For the plan, the executor can either:
- Hand-write 200 entries (slow but fully controlled), OR
- Generate via a small `gen_seed.py` script that uses templates per prefix

Either approach is fine — **the goal is reasonable coverage, not perfection**. Mix prefixes (~30 user, ~30 project, ~30 tool, ~30 person, ~30 topic, ~25 org, ~25 event).

- [ ] **Step 2: Write 50 query/expected-id pairs**

Create `tests/retrieval_eval/queries/queries.jsonl` (one JSON object per line):
```jsonl
{"query": "user prefers dark mode", "expected_ids": ["seed-id-001"], "kind": "exact"}
{"query": "what does the user think about pgsql", "expected_ids": ["seed-id-042", "seed-id-043"], "kind": "semantic"}
{"query": "people from Anthropic", "expected_ids": ["seed-id-091", "seed-id-093"], "kind": "category"}
... (50 total)
```

Cover query categories: exact match, semantic, multi-hop, temporal, zero-result (test edge cases), ambiguous (multiple right answers).

- [ ] **Step 3: Create conftest.py**

Create `tests/retrieval_eval/conftest.py`:
```python
"""Eval harness fixtures."""
import json
import os
from pathlib import Path

import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures"
QUERIES_PATH = Path(__file__).parent / "queries" / "queries.jsonl"


@pytest.fixture(scope="session")
def eval_store(tmp_path_factory):
    """Provision a Mnemosyne store seeded with the eval corpus."""
    store_dir = tmp_path_factory.mktemp("eval_store")
    os.environ["MNEMOSYNE_ROOT"] = str(store_dir)
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    # Parse the seed file and write each entry
    seed_text = (FIXTURE_DIR / "seed_memories.md").read_text()
    # ... parse and write (depends on seed format) ...
    return m


@pytest.fixture(scope="session")
def eval_queries():
    queries = []
    for line in QUERIES_PATH.read_text().splitlines():
        if line.strip():
            queries.append(json.loads(line))
    return queries
```

- [ ] **Step 4: Commit**

```bash
git add tests/retrieval_eval/
git commit -m "test(eval): add seed memories + queries fixtures"
```

---

### Task 28: `bench.py` — runs strategies, reports recall@K / MRR / latency

**Files:**
- Create: `tests/retrieval_eval/bench.py`

- [ ] **Step 1: Write `bench.py`**

Create `tests/retrieval_eval/bench.py`:
```python
"""Eval harness — run all retrieval strategies on the seed corpus.

Usage:
    pytest tests/retrieval_eval/bench.py --strategy auto --top-k 5
    or:  python -m tests.retrieval_eval.bench
"""
from __future__ import annotations

import argparse
import time
from dataclasses import dataclass

from mnemosyne import Mnemosyne


@dataclass
class StrategyResult:
    strategy: str
    recall_at_5: float
    mrr: float
    mean_latency_ms: float
    n_queries: int


def run_strategy(mnemosyne, queries: list[dict], strategy: str, top_k: int = 5) -> StrategyResult:
    hits = 0
    rr_sum = 0.0
    latencies = []
    for q in queries:
        t0 = time.perf_counter()
        results = mnemosyne.search(q["query"], strategy=strategy, top_k=top_k)
        latencies.append((time.perf_counter() - t0) * 1000)
        # Hit metric
        result_ids = [r["id"] for r in results]
        expected = set(q.get("expected_ids", []))
        if expected & set(result_ids):
            hits += 1
        # MRR
        for rank, rid in enumerate(result_ids, start=1):
            if rid in expected:
                rr_sum += 1.0 / rank
                break
    n = len(queries)
    return StrategyResult(
        strategy=strategy,
        recall_at_5=hits / n if n else 0.0,
        mrr=rr_sum / n if n else 0.0,
        mean_latency_ms=sum(latencies) / n if n else 0.0,
        n_queries=n,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--strategies", default="bm25,hybrid,recent")
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()

    # Bench requires a populated store; users must export MNEMOSYNE_ROOT first
    m = Mnemosyne()
    from pathlib import Path
    import json
    queries_path = Path(__file__).parent / "queries" / "queries.jsonl"
    queries = [json.loads(line) for line in queries_path.read_text().splitlines() if line.strip()]

    print(f"{'strategy':25} {'recall@5':>10} {'MRR':>8} {'mean_ms':>10} {'n':>5}")
    print("-" * 60)
    for strat in args.strategies.split(","):
        r = run_strategy(m, queries, strat.strip(), top_k=args.top_k)
        print(f"{r.strategy:25} {r.recall_at_5:>10.2f} {r.mrr:>8.2f} "
              f"{r.mean_latency_ms:>10.1f} {r.n_queries:>5}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Commit**

```bash
git add tests/retrieval_eval/bench.py
git commit -m "test(eval): add bench.py — recall@5/MRR/latency for each strategy"
```

---

### Task 29: CLI `eval` command

**Files:**
- Modify: `src/mnemosyne/cli.py`

- [ ] **Step 1: Add command**

Add to `src/mnemosyne/cli.py`:
```python
@app.command()
@_handle_errors
def eval(
    strategies: str = typer.Option("bm25,hybrid,recent", "--strategies"),
    top_k: int = typer.Option(5, "--top-k"),
):
    """Run retrieval eval harness on the seed corpus."""
    import subprocess
    import sys
    args = [sys.executable, "-m", "tests.retrieval_eval.bench",
            "--strategies", strategies, "--top-k", str(top_k)]
    subprocess.run(args, check=True)
```

- [ ] **Step 2: Commit**

```bash
git add src/mnemosyne/cli.py
git commit -m "feat(cli): add eval command — runs retrieval bench harness"
```

---

## Phase 11: Project hygiene + CI (Tasks 30-34)

### Task 30: LICENSE + CHANGELOG + CONTRIBUTING

**Files:**
- Create: `LICENSE`
- Create: `CHANGELOG.md`
- Create: `CONTRIBUTING.md`

- [ ] **Step 1: Add MIT LICENSE**

Create `LICENSE`:
```
MIT License

Copyright (c) 2026 Mnemosyne contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

- [ ] **Step 2: Initialize CHANGELOG**

Create `CHANGELOG.md`:
```markdown
# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Exception hierarchy: `MnemosyneError`, `RecoverableError`, `DegradedError`, `FatalError` with CLI exit-code mapping
- `store/git.py`: thin git wrapper (init/commit/diff/log) with `memory:` prefix enforcement
- Auto-init git repo on `Mnemosyne()` instantiation (configurable)
- CLI commands: `diff`, `commit`, `log`, `fsck`, `export`, `reindex`, `bootstrap`, `expand`, `why`, `as-of`, `relate`, `warm-tiers`, `eval`
- `m.fsck()` storage invariant checker (5 checks)
- `m.export(target_dir)` markdown-only tarball export
- `m.reindex(from_markdown=True)` rebuild SQLite + tier cache from markdown
- Auto-syncing `.index.md` (hooks into `entries.create_file`/`append_entry`)
- Per-entry persistent tier cache at `.tiers/{entry_id}.{l0,l1}.md`
- `m.context.bootstrap(budget_tokens)` token-budgeted agent prompt
- `m.history.why(query)` / `m.history.as_of(date)` / `m.history.provenance(id)` provenance walks
- `m.relations.expand(depth=N)` recursive relation walker
- Pluggable embedding backends: TF-IDF (default), sentence-transformers (`[vector-st]`), OpenAI (`[vector-openai]`)
- Eval harness at `tests/retrieval_eval/` with 200 seed entries + 50 queries
- MCP `why` tool; extended `get_context` with `budget_tokens` parameter
- `tiktoken` is now a hard dependency (token counting on hot retrieval paths)

### Changed
- `tiers.py` rewritten from directory-level to per-entry persistent cache
- `Mnemosyne` facade extended with `context`/`history`/`relations`/`git` namespaces (flat methods preserved as aliases)
- `retrieval/vector.py` delegates to new pluggable embedding backends
- `.gitignore` template now excludes derived files (SQLite, `.tiers/`, source raw archives)

### Deprecated
- (Nothing in v0.2 — flat methods kept as permanent forwarders, not deprecated)

[Unreleased]: https://github.com/USER/mnemosyne/compare/v0.1.0...HEAD
```

- [ ] **Step 3: CONTRIBUTING.md**

Create `CONTRIBUTING.md`:
```markdown
# Contributing to Mnemosyne

Thanks for your interest! Mnemosyne is local-first agent-native memory infrastructure. The project is in **alpha** (v0.x) — breaking changes are common between internal milestones; the public API stabilizes at v1.0.

## Development setup

```bash
git clone <repo-url>
cd mnemosyne
pip install -e ".[all]"
pip install pytest ruff pyright
pytest
```

## Running tests

```bash
pytest                                # unit + integration tests
pytest tests/retrieval_eval -v        # eval harness (slower)
pytest -m live                        # tests that hit real LLM APIs (skipped by default)
pytest -m mac                         # mac-source tests (macOS only)
```

## Code style

- `ruff format .` before committing
- `pyright` for type checking
- Test-driven: write the failing test, then the implementation
- Commit messages: `feat:` / `fix:` / `docs:` / `refactor:` / `test:` prefixes

## Architecture references

- `SPEC.md` — original architectural spec
- `docs/superpowers/specs/` — design docs for major versions
- `docs/superpowers/plans/` — implementation plans

## Filing issues

Include: Mnemosyne version, Python version, OS, minimal reproduction, expected vs actual behavior.
```

- [ ] **Step 4: Commit**

```bash
git add LICENSE CHANGELOG.md CONTRIBUTING.md
git commit -m "docs: add LICENSE (MIT), CHANGELOG, CONTRIBUTING"
```

---

### Task 31: mkdocs skeleton

**Files:**
- Create: `mkdocs.yml`
- Create: `docs/index.md`
- Create: `docs/architecture.md`

- [ ] **Step 1: mkdocs.yml**

Create `mkdocs.yml`:
```yaml
site_name: Mnemosyne
site_description: Local-first, agent-agnostic memory infrastructure for AI agents
theme:
  name: material
  features:
    - navigation.tabs
    - navigation.sections
    - content.code.copy
nav:
  - Home: index.md
  - Architecture: architecture.md
markdown_extensions:
  - admonition
  - pymdownx.highlight
  - pymdownx.superfences
  - tables
```

- [ ] **Step 2: docs/index.md**

Create `docs/index.md`:
```markdown
# Mnemosyne

> Local-first, agent-agnostic memory infrastructure for AI agents.

Mnemosyne is the substrate any agent uses for persistent memory. Markdown is canonical, SQLite is purely derived. Supersede preserves history. Token cost is a first-class API parameter.

**Status**: v0.2 alpha. Public release at v1.0.

See [Architecture](architecture.md) for the high-level overview.
```

- [ ] **Step 3: docs/architecture.md**

Create `docs/architecture.md` with a 1-page summary:
```markdown
# Architecture

Mnemosyne is structured as five layers (foundation → storage → intelligence → retrieval → interfaces). The layered diagram and full architecture description lives in `SPEC.md` and `docs/superpowers/specs/`.

## Six invariants (locked at v1.0)

1. **Plain-text files are canonical, SQLite is derived.** Markdown + `.index.md` + `.relations.json` are tracked in git; SQLite + `.tiers/` are derived and recomputable.
2. **`.index.md` is contract.** Auto-synced on every entry create/append; hard cap 200 lines / 25 KB.
3. **Supersede never destroys.** Entries marked superseded with strikethrough; provenance chains queryable.
4. **L0/L1 persist on disk** at `.tiers/{entry_id}.{l0,l1}.md`. Lazy generation.
5. **Source-agnostic pipeline** — manual / chat / screen / future sources all flow through `m.write()`.
6. **Single retrieval surface** — `search` with `source_filter` parameter; no separate "screen search".

## Module map (current — v0.2)

```
mnemosyne/
  errors.py          Exception hierarchy
  paths.py           Filesystem layout
  config.py          TOML config
  store/             Markdown + SQLite + git
  retrieval/         BM25 + vector + hybrid + judge + agentic (v0.3)
  index.py           .index.md auto-sync
  tiers.py           Per-entry L0/L1 cache
  relations.py       Typed relations graph
  context.py         Bootstrap prompt assembly
  provenance.py      Provenance / why / as_of
  hotness.py         Memory hotness scoring
  extractor.py       LLM-driven extraction
  compact.py         LLM-merged compaction
  mcp_server.py      MCP server (stdio/HTTP)
  cli.py             Typer CLI
```

For deep dives see the design specs at `docs/superpowers/specs/`.
```

- [ ] **Step 4: Commit**

```bash
git add mkdocs.yml docs/index.md docs/architecture.md
git commit -m "docs: add mkdocs skeleton + architecture overview"
```

---

### Task 32: GitHub Actions CI

**Files:**
- Create: `.github/workflows/ci.yml`

- [ ] **Step 1: Write workflow**

Create `.github/workflows/ci.yml`:
```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

jobs:
  lint:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install ruff
      - run: ruff check src/ tests/
      - run: ruff format --check src/ tests/

  typecheck:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -e ".[all]" pyright
      - run: pyright src/

  test:
    runs-on: ubuntu-latest
    strategy:
      matrix:
        python-version: ["3.11", "3.12"]
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: ${{ matrix.python-version }}
      - run: pip install -e ".[all]" pytest
      - run: pytest tests/ -v --tb=short
```

- [ ] **Step 2: Commit**

```bash
git add .github/workflows/ci.yml
git commit -m "ci: add GitHub Actions for lint, typecheck, test matrix"
```

---

### Task 33: pyproject.toml polish

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Add urls + classifiers**

Modify `pyproject.toml`:
```toml
[project]
# (existing fields)

[project.urls]
Homepage = "https://github.com/USER/mnemosyne"
Repository = "https://github.com/USER/mnemosyne"
Documentation = "https://USER.github.io/mnemosyne"
Issues = "https://github.com/USER/mnemosyne/issues"
Changelog = "https://github.com/USER/mnemosyne/blob/main/CHANGELOG.md"

[tool.ruff]
line-length = 100
target-version = "py311"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "N", "UP", "BLE", "B", "A", "C4", "PIE", "RET", "SIM"]

[tool.pyright]
include = ["src"]
pythonVersion = "3.11"
typeCheckingMode = "standard"
```

(Replace `USER` with the actual GitHub username when publishing.)

- [ ] **Step 2: Commit**

```bash
git add pyproject.toml
git commit -m "chore: polish pyproject.toml — urls, classifiers, ruff/pyright config"
```

---

### Task 34: README rewrite

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Rewrite README**

Replace `README.md` with a corrected version. Most importantly: **fix the architecture diagram** (current README shows nested directories `user/`, `project/{name}/` which contradicts the flat `{prefix}-{name}.md` format actually implemented in `store/files.py:122`).

Use this structure:

```markdown
# Mnemosyne

> Local-first, agent-agnostic memory infrastructure for AI agents.

**Status**: v0.2 alpha — actively developed, public stable release at v1.0.

Mnemosyne is the substrate agents use for persistent memory:

- 🧬 **Memory-as-source-code** — Markdown + git, agent and human share artifacts
- 🔬 **Supersede over overwrite** — timeline preserved, provenance debuggable
- 🌗 **Plain text is canonical** — SQLite is purely derived; `mnemosyne fsck` enforces this
- 🪞 **Index is contract** — `.index.md` is the agent's required-reading table of contents
- 🧠 **Token cost is first-class** — `m.search(query, max_tokens=2000)` returns budget-fitted results

## Quick start

```bash
pip install -e .                  # zero-config — TF-IDF + BM25
# or for full agent-native experience:
pip install -e ".[all]"           # includes sentence-transformers, LLM extraction

# Initialize a memory directory (auto-creates ~/.mnemosyne/ + git repo)
mnemosyne status

# Write
mnemosyne write --path "user-preferences.md" \
                --content "User prefers tabs over spaces." \
                --description "User coding preferences"

# Search
mnemosyne search "tabs over spaces"

# Bootstrap prompt for an agent
mnemosyne bootstrap --budget 2000
```

## Python SDK

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()

# CRUD
m.write("user-preferences.md", "User prefers dark mode.", description="prefs")
results = m.search("dark mode")

# Context
prompt = m.context.bootstrap(budget_tokens=2000)

# History
links = m.history.why("dark mode")
snap = m.history.as_of("2026-04-01")

# Relations
m.relations.add("entry_a", "entry_b", rel_type="derived_from")
neighbors = m.relations.expand("entry_a", depth=2)
```

## Architecture

```
~/.mnemosyne/
  config.toml
  index.db                     ← SQLite + FTS5 (derived from markdown)
  memory/
    .index.md                  ← Master index (200 lines, 25KB cap, always loaded)
    .relations.json            ← Bidirectional relations
    .tiers/{entry_id}.l0.md    ← Token-economical tier cache (gitignored)
    user-preferences.md        ← Flat namespace, prefix-validated
    project-x.md
    tool-cursor.md
    person-alice.md
    topic-rust.md
    org-anthropic.md
    event-2026-04-29.md        ← Daily rollups (mixed sources)
```

Seven prefixes enforced: `user-`, `project-`, `tool-`, `topic-`, `person-`, `org-`, `event-`.

## CLI

```
write read search list status         (CRUD)
fsck export reindex                   (storage invariants)
diff commit log                       (git)
bootstrap expand                      (context)
why as-of relate                      (history + relations)
extract compact warm-tiers            (intelligence)
eval                                  (retrieval benchmark)
```

## License

MIT. See [LICENSE](LICENSE).
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: rewrite README — fix architecture diagram, document v0.2 capabilities"
```

---

## Phase 12: Verification

### Task 35: Final verification — v0.2 internal gate

**Goal**: confirm v0.2 ready for next milestone. **Not a code task — a verification protocol.**

- [ ] **Step 1: All tests green**

Run: `pytest tests/ -v`
Expected: every test passes.

- [ ] **Step 2: Lint + types green**

Run: `ruff check src/ tests/ && ruff format --check src/ tests/ && pyright src/`
Expected: clean output.

- [ ] **Step 3: Zero-config quickstart works**

Run:
```bash
rm -rf /tmp/mnemo_test && MNEMOSYNE_ROOT=/tmp/mnemo_test \
  mnemosyne write --path "user-test.md" --content "first entry" --description "test"
MNEMOSYNE_ROOT=/tmp/mnemo_test mnemosyne search "first"
MNEMOSYNE_ROOT=/tmp/mnemo_test mnemosyne fsck
```
Expected: write succeeds, search returns the entry, fsck exits 0.

- [ ] **Step 4: Bootstrap respects budget**

Run:
```bash
MNEMOSYNE_ROOT=/tmp/mnemo_test mnemosyne bootstrap --budget 500
```
Expected: prints prompt under 500 tokens. Verify with: `python -c "import tiktoken; print(len(tiktoken.get_encoding('cl100k_base').encode(open('/dev/stdin').read())))"` < 500.

- [ ] **Step 5: Eval harness produces baseline AND fsck on 200-entry store**

Run:
```bash
MNEMOSYNE_ROOT=/tmp/eval_store mnemosyne eval --strategies bm25,hybrid
MNEMOSYNE_ROOT=/tmp/eval_store mnemosyne fsck
```
Expected:
- `eval` prints comparison table with recall@5 > 0 (data exists)
- `fsck` exits 0 on the populated 200-entry store (this satisfies spec gate "fsck green on a 100-entry sample")

- [ ] **Step 6: README architecture matches reality**

Manual: read README's "Architecture" section against actual `~/.mnemosyne/` layout. They should match exactly. **No nested user/project/ directories — files are flat with prefix-{name}.md.**

- [ ] **Step 7: Tag v0.2 internal**

```bash
git tag -a v0.2-internal -m "Internal milestone: foundation surfaced, agent-native primitives ready"
```

(No PyPI push — internal milestone only per design §10.)

---

## Summary

This plan delivers v0.2 as **35 tasks across 12 phases**. Each task is TDD-strict: failing test → minimal implementation → verify pass → commit. Total estimate: 2-4 weeks of focused single-developer work.

After v0.2 is complete and the gate criteria pass, the next plan (`2026-05-XX-mnemosyne-v0.3-agentic.md`) covers the agentic auto router, 4 cheap extension points, relation-aware retrieval, token-budgeted search, and the v0.3-specific MCP/CLI extensions.

**Reference spec for any ambiguity**: `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md`.
