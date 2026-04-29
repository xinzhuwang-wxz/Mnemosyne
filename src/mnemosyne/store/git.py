"""Thin git wrapper for Mnemosyne.

Encapsulates: init, commit (with prefix enforcement), structured diff,
parsed log.  All operations are subprocess calls — no GitPython dependency.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import GitNotAvailable

ALLOWED_PREFIXES = (
    "memory: add",
    "memory: supersede",
    "memory: compact",
    "memory: source",
    "memory: batch",
    "chore:",
    "docs:",
    "feat:",
    "fix:",
)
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
    kind: str  # parsed from prefix: add | supersede | compact | source | batch | other
    message: str


def _run(cwd: Path, *args: str, check: bool = True, capture: bool = True) -> str:
    """Run git in *cwd*; return stdout.  Raises GitNotAvailable if git missing."""
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            check=check,
            capture_output=capture,
            text=True,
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


def commit(
    cwd: Path, message: str, *, paths: list[str] | None = None, allow_empty: bool = False
) -> str:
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
    try:
        out = _run(cwd, *args)
    except subprocess.CalledProcessError as exc:
        # Empty repo (no commits yet) returns exit code 128
        if "does not have any commits" in (exc.stderr or ""):
            return []
        raise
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
        rest = message[len("memory: ") :]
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
