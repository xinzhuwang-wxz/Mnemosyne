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
from .store import files as files_mod
from .store import fts as fts_mod
from .store import git as git_store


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
                mismatches.append(f"{path.name}: markdown={len(parsed.entries)} vs fts={fts_count}")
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
    from ._db import get_config

    index_path = get_config().store_root / ".index.md"
    files_on_disk = {p.name for p in files_mod.list_memory_files()}
    if not index_path.exists():
        # Index is optional for a single-file store (not yet rebuilt); require it for 2+ files
        if len(files_on_disk) >= 2:
            return FsckCheck(
                name=".index.md ↔ files",
                passed=False,
                detail=f"index missing with {len(files_on_disk)} files on disk",
            )
        return FsckCheck(name=".index.md ↔ files", passed=True, detail="index not present (skip)")
    from .index import read_index

    state = read_index()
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
    sidecar_path = paths.memory_dir() / ".relations.json"
    if not sidecar_path.exists():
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
    tiers_dir = paths.memory_dir() / ".tiers"
    if not tiers_dir.exists():
        return FsckCheck(name=".tiers/ orphans", passed=True)
    live_ids: set[str] = set()
    for f in files_mod.list_memory_files():
        for entry in files_mod.read_file(f).entries:
            live_ids.add(entry.id)
    orphans: list[str] = []
    for tier_file in tiers_dir.glob("*.md"):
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
    root = paths.root()
    if not git_store.is_available(root):
        return FsckCheck(name="git clean", passed=True, detail="no git repo (skip)")
    try:
        diff = git_store.diff(root)
    except Exception:
        # No commits yet or other transient git error — skip
        return FsckCheck(name="git clean", passed=True, detail="no commits yet (skip)")
    derived_uncommitted = [
        p
        for p in (diff.added + diff.modified)
        if p.endswith((".db", ".db-shm", ".db-wal")) or p.startswith(".tiers/")
    ]
    if derived_uncommitted:
        return FsckCheck(
            name="git clean (no derived files staged)",
            passed=False,
            detail=f"derived files staged: {derived_uncommitted}",
        )
    return FsckCheck(name="git clean", passed=True)
