"""Three-layer path resolution for v2: user / project / session.

All paths anchor on `paths.root()` (~/.mnemosyne/ by default).
v2 introduces:
  user/                -- cross-project memories
  projects/<slug>/     -- per-project memories
  sessions/<sid>/      -- per-session append-only logs
  .locks/              -- file locks for cross-process coordination
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from . import paths

Layer = Literal["user", "project", "session"]


def user_dir() -> Path:
    return paths.root() / "user"


def project_dir(slug: str) -> Path:
    return paths.root() / "projects" / slug


def project_memory_dir(slug: str) -> Path:
    return project_dir(slug) / "memory"


def sessions_dir() -> Path:
    return paths.root() / "sessions"


def session_dir(sid: str) -> Path:
    return sessions_dir() / sid


def locks_dir() -> Path:
    return paths.root() / ".locks"


def resolve_in_layer(layer: Layer, name: str) -> Path:
    """Resolve `name` within the given layer; reject traversal."""
    if layer == "user":
        base = user_dir()
    elif layer == "session":
        base = sessions_dir()
    else:
        raise ValueError(f"resolve_in_layer requires explicit slug for project; use project_memory_dir(slug)/name")
    candidate = (base / name).resolve()
    base_resolved = base.resolve()
    try:
        candidate.relative_to(base_resolved)
    except ValueError as e:
        raise ValueError(f"path {name!r} resolves outside layer {layer!r}") from e
    return candidate


def ensure_layer_dirs(slug: str | None = None) -> None:
    """Create user/sessions/.locks; project_memory_dir only if slug given."""
    user_dir().mkdir(parents=True, exist_ok=True)
    sessions_dir().mkdir(parents=True, exist_ok=True)
    locks_dir().mkdir(parents=True, exist_ok=True)
    if slug:
        project_memory_dir(slug).mkdir(parents=True, exist_ok=True)
