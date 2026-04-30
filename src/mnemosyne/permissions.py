"""Layer × caller write whitelist (spec §7.2).

Caller matrix:
  alpha     → project only
  beta      → project only (user-promotion deferred to v2.1)
  remember  → any layer
  sources   → user/project (not session — sources aren't conversations)
  mcp_write → any layer (v1 compatibility)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import layers

Caller = Literal["alpha", "beta", "remember", "sources", "mcp_write"]
_LAYER_VALID = {"user", "project", "session"}

_CALLER_LAYERS: dict[str, set[str]] = {
    "alpha":     {"project"},
    "beta":      {"project"},
    "remember":  {"user", "project", "session"},
    "sources":   {"user", "project"},
    "mcp_write": {"user", "project", "session"},
}


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = ""


def allow_write(layer: str, path: str, caller: str, *, slug: str | None = None) -> Decision:
    if layer not in _LAYER_VALID:
        return Decision(False, f"unknown layer {layer!r}")

    allowed_layers = _CALLER_LAYERS.get(caller)
    if allowed_layers is None:
        return Decision(False, f"unknown caller {caller!r}")

    if layer not in allowed_layers:
        return Decision(False, f"caller {caller!r} cannot write to layer {layer!r}")

    try:
        if layer == "user":
            base = layers.user_dir()
            candidate = (base / path).resolve()
        elif layer == "session":
            base = layers.sessions_dir()
            candidate = (base / path).resolve()
        else:  # project
            if slug is None:
                return Decision(False, "project layer requires explicit slug")
            base = layers.project_memory_dir(slug)
            candidate = (base / path).resolve()
        candidate.relative_to(base.resolve())
    except ValueError:
        return Decision(False, f"path {path!r} resolves outside layer {layer!r}")
    except FileNotFoundError:
        pass

    return Decision(True)
