"""Provenance walks — `provenance(id)`, `why(query)`, `as_of(date)`.

Pure read-side module.  No new storage; walks existing supersede chains
in markdown frontmatter + relations in SQLite.  ``as_of`` uses git as
the authoritative source of historical state.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from . import paths
from . import relations as _rel
from .errors import GitNotAvailable
from .store import files as _files
from .store import fts as _fts
from .store import git as _git_store

logger = logging.getLogger("mnemosyne.provenance")


# ── Data model ────────────────────────────────────────────────────


@dataclass
class ProvenanceEntry:
    id: str
    timestamp: str
    path: str
    body: str
    superseded_by: str | None = None
    source: str = "manual"
    confidence: float = 1.0


@dataclass
class ProvenanceTree:
    entry: ProvenanceEntry
    supersedes_chain: list[ProvenanceEntry] = field(default_factory=list)
    derived_from: list[ProvenanceTree] = field(default_factory=list)
    references: list[ProvenanceTree] = field(default_factory=list)


@dataclass
class EvidenceLink:
    matched_entry: ProvenanceEntry
    evidence_chain: list[ProvenanceEntry]
    original_source_entry: ProvenanceEntry
    confidence: float


@dataclass
class MemorySnapshot:
    date: str
    sha: str | None
    files: dict[str, str]  # path → markdown content at that time
    degraded: bool = False

    def grep(self, query: str) -> list[str]:
        out = []
        for path, content in self.files.items():
            if query.lower() in content.lower():
                out.append(path)
        return out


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
        links.append(
            EvidenceLink(
                matched_entry=tree.entry,
                evidence_chain=tree.supersedes_chain,
                original_source_entry=original,
                confidence=tree.entry.confidence,
            )
        )
    return links


def as_of(date_iso: str, *, allow_degraded: bool = False) -> MemorySnapshot:
    """Return memory state as of *date_iso* (ISO-8601 date or datetime).

    Strict mode (default): uses git history.  Raises :class:`GitNotAvailable`
    if no git or no commit at-or-before *date_iso* unless *allow_degraded*.

    Degraded mode (*allow_degraded=True*): falls back to timestamp filter
    on current FTS5 state.  Compact-induced loss may apply.
    """
    if _git_store.is_available(paths.root()):
        sha = _git_store.rev_at(paths.root(), until=date_iso)
        if sha:
            return _snapshot_from_git(sha, date_iso)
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


# ── Internal helpers ──────────────────────────────────────────────


def _entry_lookup(entry_id: str) -> ProvenanceEntry | None:
    """Find an entry in markdown by id; returns ProvenanceEntry or None."""
    for path in _files.list_memory_files():
        parsed = _files.read_file(path)
        for e in parsed.entries:
            if e.id == entry_id:
                return ProvenanceEntry(
                    id=e.id,
                    timestamp=e.timestamp,
                    path=path.name,
                    body=e.body,
                    superseded_by=e.superseded_by,
                    source=e.source,
                    confidence=e.confidence,
                )
    return None


def _find_predecessor(entry_id: str) -> ProvenanceEntry | None:
    """Find the entry that *entry_id* superseded (its superseded_by points back)."""
    for path in _files.list_memory_files():
        parsed = _files.read_file(path)
        for e in parsed.entries:
            if e.superseded_by == entry_id:
                return ProvenanceEntry(
                    id=e.id,
                    timestamp=e.timestamp,
                    path=path.name,
                    body=e.body,
                    superseded_by=e.superseded_by,
                    source=e.source,
                    confidence=e.confidence,
                )
    return None


def _build_tree(entry_id: str, *, depth: int, max_depth: int, seen: set[str]) -> ProvenanceTree:
    if entry_id in seen or depth > max_depth:
        return ProvenanceTree(
            entry=ProvenanceEntry(
                id=entry_id,
                timestamp="",
                path="",
                body="(cycle/depth-cap)",
            )
        )
    seen.add(entry_id)

    entry = _entry_lookup(entry_id)
    if entry is None:
        return ProvenanceTree(
            entry=ProvenanceEntry(
                id=entry_id,
                timestamp="",
                path="",
                body="(not found)",
            )
        )
    tree = ProvenanceTree(entry=entry)

    # Walk supersede chain backward
    cur_id = entry_id
    while True:
        pred = _find_predecessor(cur_id)
        if pred is None:
            break
        tree.supersedes_chain.append(pred)
        cur_id = pred.id

    # Walk derived_from / references via relations module
    try:
        for rel in _rel.get_relations(entry_id, direction="incoming"):
            if rel.rel_type in ("derived_from", "references"):
                sub = _build_tree(rel.source_id, depth=depth + 1, max_depth=max_depth, seen=seen)
                if rel.rel_type == "derived_from":
                    tree.derived_from.append(sub)
                else:
                    tree.references.append(sub)
    except Exception as exc:  # noqa: BLE001
        logger.debug("relation lookup failed for %s: %s", entry_id, exc)

    return tree


def _snapshot_from_git(sha: str, date_iso: str = "") -> MemorySnapshot:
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
    return MemorySnapshot(date=date_iso, sha=sha, files=files)


def _snapshot_from_timestamp_filter(date_iso: str) -> MemorySnapshot:
    """Degraded fallback: filter entries with timestamp <= date."""
    files: dict[str, str] = {}
    for path in _files.list_memory_files():
        parsed = _files.read_file(path)
        kept = [e for e in parsed.entries if e.timestamp <= date_iso]
        if kept:
            body = "\n\n".join(e.heading_line + "\n" + e.body for e in kept)
            files[f"memory/{path.name}"] = body
    return MemorySnapshot(date=date_iso, sha=None, files=files, degraded=True)
