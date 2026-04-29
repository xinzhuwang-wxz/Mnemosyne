"""Entry-level operations: create, append, supersede. Syncs FTS on every write.

Enhanced from OpenChronicle with source/confidence tracking and per-entry metadata.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path

import frontmatter

from . import files as files_mod
from . import fts


def _now_iso_minute() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M")


def make_id(timestamp: str) -> str:
    compact = timestamp.replace("-", "").replace(":", "").replace("T", "-")[:13]
    salt = hashlib.blake2s(os.urandom(8), digest_size=3).hexdigest()
    return f"{compact}-{salt}"


def create_file(conn: sqlite3.Connection, *, name: str, description: str, tags: list[str]) -> Path:
    if not description.strip():
        raise ValueError("description is required")
    prefix = files_mod.validate_prefix(name)
    path = files_mod.memory_path(name)
    with files_mod.file_lock(path):
        if path.exists():
            raise FileExistsError(f"{path.name} already exists")
        fm = files_mod.default_frontmatter(description=description, tags=tags)
        files_mod.write_file(path, fm, body="")
        fts.upsert_file(
            conn,
            fts.FileRow(
                path=path.name,
                prefix=prefix,
                description=description,
                tags=" ".join(tags),
                status="active",
                entry_count=0,
                created=fm["created"],
                updated=fm["updated"],
                needs_compact=0,
            ),
        )
    from .. import index as _index

    _index.on_file_created(path.name, l0_summary=description)
    return path


def append_entry(
    conn: sqlite3.Connection,
    *,
    name: str,
    content: str,
    tags: list[str],
    source: str = "manual",
    confidence: float = 1.0,
    soft_limit_tokens: int | None = None,
) -> str:
    path = files_mod.memory_path(name)
    if not path.exists():
        raise FileNotFoundError(f"{path.name} does not exist; call create_file first")
    prefix = files_mod.validate_prefix(name)
    ts = _now_iso_minute()
    entry_id = make_id(ts)
    heading = files_mod.render_heading(
        timestamp=ts,
        entry_id=entry_id,
        tags=tags,
        source=source,
        confidence=confidence,
    )
    body = content.strip()

    with files_mod.file_lock(path):
        post = frontmatter.load(path)
        current = post.content.rstrip()
        new_block = f"\n\n{heading}\n{body}\n" if current else f"{heading}\n{body}\n"
        post.content = current + new_block
        post.metadata["entry_count"] = int(post.metadata.get("entry_count", 0)) + 1
        post.metadata["updated"] = files_mod.today()

        if soft_limit_tokens is not None:
            est_tokens = len(post.content) // 4
            if est_tokens > soft_limit_tokens and not post.metadata.get("needs_compact"):
                post.metadata["needs_compact"] = True

        files_mod.atomic_write_text(path, frontmatter.dumps(post) + "\n")

        fts.insert_entry(
            conn,
            id=entry_id,
            path=path.name,
            prefix=prefix,
            timestamp=ts,
            tags=" ".join(tags),
            content=body,
            source=source,
            confidence=confidence,
        )
        fts.upsert_file(
            conn,
            fts.FileRow(
                path=path.name,
                prefix=prefix,
                description=str(post.metadata.get("description", "")),
                tags=" ".join(post.metadata.get("tags", []) or []),
                status=str(post.metadata.get("status", "active")),
                entry_count=int(post.metadata.get("entry_count", 0)),
                created=str(post.metadata.get("created", "")),
                updated=str(post.metadata.get("updated", "")),
                needs_compact=1 if post.metadata.get("needs_compact") else 0,
            ),
        )
        entry_count_val = int(post.metadata.get("entry_count", 0))
    if entry_count_val % 5 == 0:
        from .. import index as _index

        _index.on_file_updated(path.name)
    return entry_id


def supersede_entry(
    conn: sqlite3.Connection,
    *,
    name: str,
    old_entry_id: str,
    new_content: str,
    reason: str,
    tags: list[str] | None = None,
    source: str = "manual",
    confidence: float = 1.0,
) -> str:
    from .. import tiers as _tiers

    _tiers.invalidate(old_entry_id)

    path = files_mod.memory_path(name)
    if not path.exists():
        raise FileNotFoundError(path.name)

    with files_mod.file_lock(path):
        parsed = files_mod.read_file(path)
        target = next((e for e in parsed.entries if e.id == old_entry_id), None)
        if target is None:
            raise ValueError(f"entry {old_entry_id} not found in {path.name}")

        ts = _now_iso_minute()
        new_id = make_id(ts)
        new_heading = files_mod.render_heading(
            timestamp=ts,
            entry_id=new_id,
            tags=tags or target.tags,
            source=source,
            confidence=confidence,
        )

        text = path.read_text()
        old_heading = target.heading_line
        if f"superseded-by:{new_id}" not in old_heading:
            updated_heading = old_heading.rstrip() + f" #superseded-by:{new_id}"
            text = text.replace(old_heading, updated_heading, 1)
        if target.body and not target.body.startswith("~~"):
            striked = "~~" + target.body.strip() + "~~"
            text = text.replace(target.body, striked, 1)

        body = new_content.strip()
        new_block = (
            f"\n\n{new_heading}\n{body}\n<!-- supersedes: {old_entry_id}; reason: {reason} -->\n"
        )
        if not text.endswith("\n"):
            text += "\n"
        text += new_block

        post = frontmatter.loads(text)
        post.metadata["entry_count"] = int(post.metadata.get("entry_count", 0)) + 1
        post.metadata["updated"] = files_mod.today()
        files_mod.atomic_write_text(path, frontmatter.dumps(post) + "\n")

        fts.mark_superseded(conn, old_entry_id)
        prefix = files_mod.validate_prefix(name)
        fts.insert_entry(
            conn,
            id=new_id,
            path=path.name,
            prefix=prefix,
            timestamp=ts,
            tags=" ".join(tags or target.tags),
            content=body,
            source=source,
            confidence=confidence,
        )
        fts.upsert_file(
            conn,
            fts.FileRow(
                path=path.name,
                prefix=prefix,
                description=str(post.metadata.get("description", "")),
                tags=" ".join(post.metadata.get("tags", []) or []),
                status=str(post.metadata.get("status", "active")),
                entry_count=int(post.metadata.get("entry_count", 0)),
                created=str(post.metadata.get("created", "")),
                updated=str(post.metadata.get("updated", "")),
                needs_compact=1 if post.metadata.get("needs_compact") else 0,
            ),
        )
    return new_id


_STRIKE_RE = re.compile(r"~~(.+?)~~", re.DOTALL)


def rebuild_index(conn: sqlite3.Connection) -> tuple[int, int]:
    conn.execute("DELETE FROM entries")
    conn.execute("DELETE FROM files")
    file_count = 0
    entry_count = 0
    for path in files_mod.list_memory_files():
        try:
            prefix = files_mod.validate_prefix(path.name)
        except ValueError:
            continue
        parsed = files_mod.read_file(path)
        fts.upsert_file(
            conn,
            fts.FileRow(
                path=path.name,
                prefix=prefix,
                description=parsed.description,
                tags=" ".join(parsed.tags),
                status=parsed.status,
                entry_count=len(parsed.entries),
                created=parsed.created,
                updated=parsed.updated,
                needs_compact=1 if parsed.needs_compact else 0,
            ),
        )
        file_count += 1
        for e in parsed.entries:
            superseded = 1 if (e.superseded_by or _is_striked(e.body)) else 0
            body_clean = _strip_strike(e.body) if superseded else e.body
            fts.insert_entry(
                conn,
                id=e.id,
                path=path.name,
                prefix=prefix,
                timestamp=e.timestamp,
                tags=" ".join(e.tags),
                content=body_clean,
                source=e.source,
                confidence=e.confidence,
                superseded=superseded,
            )
            entry_count += 1
    return file_count, entry_count


def _is_striked(body: str) -> bool:
    s = body.strip()
    return s.startswith("~~") and s.endswith("~~")


def _strip_strike(body: str) -> str:
    return _STRIKE_RE.sub(r"\1", body)


def write_preset_files(conn: sqlite3.Connection) -> None:
    presets = {
        "user-profile.md": {
            "description": "User identity, background, and stable basic information",
            "tags": ["identity", "background"],
        },
        "user-preferences.md": {
            "description": "User preferences, habits, and working style",
            "tags": ["preferences"],
        },
    }
    for name, info in presets.items():
        if files_mod.memory_path(name).exists():
            continue
        with contextlib.suppress(FileExistsError):
            create_file(conn, name=name, description=info["description"], tags=info["tags"])
