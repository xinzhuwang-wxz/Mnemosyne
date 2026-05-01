"""Project slug computation.

Default strategy: cwd-hash (blake2s of the absolute resolved path, first 12 hex).
Same shape as claude-code's project slug; deterministic across runs.

Override order:
  1. explicit= argument
  2. MNEMOSYNE_PROJECT_SLUG env var
  3. cwd-hash
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def compute_slug(path: str | os.PathLike) -> str:
    """blake2s(realpath(path), 6 bytes) → 12 hex chars."""
    p = Path(path).expanduser().resolve()
    digest = hashlib.blake2s(str(p).encode("utf-8"), digest_size=6).hexdigest()
    return digest


def project_slug(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    env = os.environ.get("MNEMOSYNE_PROJECT_SLUG")
    if env:
        return env
    return compute_slug(os.getcwd())
