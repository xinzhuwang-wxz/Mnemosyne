# src/mnemosyne/session.py
"""Session lifecycle + per-session metadata contract.

Plan A scope:
  - .meta.json — created on start_session; ended_at set on end_session
  - notes.md — append-only conversation log
  - .cursor.json — distillation cursor (bytes + last uuid); written by α path
    in v2.0-alpha plan, but the read/advance API ships here so future plans
    don't change the contract.
  - .explicit_writes.jsonl — record of any direct m.write() / m.supersede()
    during the session; used by α to skip redundant distillation windows.

NO LLM calls in this module. NO threshold-triggered behavior in this plan.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from . import events, layers, slug


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class ExplicitWrite:
    ts: str
    uuid: str
    target_path: str

    @classmethod
    def from_dict(cls, d: dict) -> "ExplicitWrite":
        return cls(ts=d["ts"], uuid=d["uuid"], target_path=d["target_path"])


class Session:
    def __init__(self, session_id: str, project_slug: str, agent_id: str | None, host: str | None):
        self.session_id = session_id
        self.project_slug = project_slug
        self.agent_id = agent_id
        self.host = host
        self.dir = layers.session_dir(session_id)

    @property
    def meta_path(self) -> Path:
        return self.dir / ".meta.json"

    @property
    def notes_path(self) -> Path:
        return self.dir / "notes.md"

    @property
    def cursor_path(self) -> Path:
        return self.dir / ".cursor.json"

    @property
    def explicit_writes_path(self) -> Path:
        return self.dir / ".explicit_writes.jsonl"

    def append_note(self, content: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.notes_path, "a", encoding="utf-8") as f:
            f.write(content)

    def read_cursor(self) -> dict:
        if not self.cursor_path.exists():
            return {"bytes": 0, "uuid": None}
        try:
            return json.loads(self.cursor_path.read_text())
        except (OSError, ValueError):
            return {"bytes": 0, "uuid": None}

    def advance_cursor(self, *, byte_offset: int, last_uuid: str | None) -> None:
        self.cursor_path.parent.mkdir(parents=True, exist_ok=True)
        self.cursor_path.write_text(json.dumps({"bytes": byte_offset, "uuid": last_uuid}))

    def record_explicit_write(self, *, target_path: str, uuid: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"ts": _now_iso(), "uuid": uuid, "target_path": target_path}) + "\n"
        with open(self.explicit_writes_path, "a", encoding="utf-8") as f:
            f.write(line)

    def explicit_writes_since(self, ts_unix: float) -> list[ExplicitWrite]:
        if not self.explicit_writes_path.exists():
            return []
        out: list[ExplicitWrite] = []
        with open(self.explicit_writes_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    # ts is ISO; parse to compare. Cheap path: if string > ref, accept.
                    # For simplicity we parse to unix.
                    parsed = datetime.fromisoformat(obj["ts"].replace("Z", "+00:00"))
                    if parsed.timestamp() > ts_unix:
                        out.append(ExplicitWrite.from_dict(obj))
                except (ValueError, KeyError):
                    continue
        return out


def start_session(*, session_id: str, project_slug: str | None = None,
                  agent_id: str | None = None, host: str | None = None) -> Session:
    sd = layers.session_dir(session_id)
    sd.mkdir(parents=True, exist_ok=True)
    meta_path = sd / ".meta.json"

    actual_slug = project_slug or slug.project_slug()

    if not meta_path.exists():
        meta = {
            "session_id": session_id,
            "project_slug": actual_slug,
            "agent_id": agent_id,
            "host": host,
            "started_at": _now_iso(),
            "ended_at": None,
        }
        meta_path.write_text(json.dumps(meta, indent=2))
        events.emit("session_started", sid=session_id, slug=actual_slug,
                    agent_id=agent_id or "", host=host or "")

    return Session(session_id=session_id, project_slug=actual_slug,
                   agent_id=agent_id, host=host)


def end_session(session_id: str) -> None:
    sd = layers.session_dir(session_id)
    meta_path = sd / ".meta.json"
    if not meta_path.exists():
        return
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        return
    if meta.get("ended_at"):
        return
    meta["ended_at"] = _now_iso()
    meta_path.write_text(json.dumps(meta, indent=2))
    events.emit("session_ended", sid=session_id, slug=meta.get("project_slug", ""))
