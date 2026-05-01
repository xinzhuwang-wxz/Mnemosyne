"""Idempotent install/uninstall of Mnemosyne's Claude Code hook entries.

Writes 3 entries into `~/.claude/settings.json` under hooks.SessionStart /
.Stop / .SessionEnd. Each entry uses Claude Code's `[{matcher, hooks:[...]}]`
schema (per claude-code-main/src/utils/settings/validationTips.ts:85) and
carries `_managed_by: "mnemosyne"` on the matcher block so we can uninstall
them precisely without touching user-authored hooks.

settings.json uses standard JSON (no comments) — we rely on the field marker
rather than textual BEGIN/END to identify our region.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

_MARKER = "mnemosyne"

_DEFAULT_TIMEOUT_MS = {
    "SessionStart": 5000,
    "Stop": 2000,
    "SessionEnd": 60000,
}

_DEFAULT_SUBCOMMANDS = {
    "SessionStart": "hook session-start",
    "Stop": "hook turn-end",
    "SessionEnd": "hook session-end",
}


def settings_path() -> Path:
    home = Path(os.environ.get("HOME", str(Path.home())))
    return home / ".claude" / "settings.json"


def _resolve_mnemosyne_bin() -> str:
    """Absolute path to the `mnemosyne` console script.

    Claude Code's hook spawn uses the user's startup shell PATH, which under
    conda / uv installs may not include the env's `bin/`. Hardcoding the
    absolute path fixes that. Resolution order:
      1. `shutil.which("mnemosyne")`
      2. `<sys.prefix>/bin/mnemosyne` (works for venv + conda + pyenv)
      3. fallback to bare "mnemosyne" (lets the user fix their PATH manually)
    """
    found = shutil.which("mnemosyne")
    if found:
        return found
    candidate = Path(sys.prefix) / "bin" / "mnemosyne"
    if candidate.exists():
        return str(candidate)
    return "mnemosyne"


def _read_settings() -> dict:
    sf = settings_path()
    if not sf.exists():
        return {}
    try:
        return json.loads(sf.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _build_managed_matcher_block(event: str) -> dict:
    """Produce a `{matcher, hooks:[...]}` entry per Claude Code's schema.

    The `_managed_by` marker lives on the matcher block (not on the inner
    command dict) so `uninstall` can filter it out by inspecting top-level
    entries — same pattern as before, just one level higher.
    """
    bin_path = _resolve_mnemosyne_bin()
    sub = _DEFAULT_SUBCOMMANDS[event]
    return {
        "matcher": "",  # empty matcher = match everything, per Claude Code semantics
        "_managed_by": _MARKER,
        "hooks": [
            {
                "type": "command",
                "command": f"{bin_path} {sub}",
                "timeout": _DEFAULT_TIMEOUT_MS[event],
            }
        ],
    }


def install(*, dry_run: bool = False) -> dict:
    """Idempotently add Mnemosyne hooks. Returns a summary dict.

    dry_run=True: don't write — return what would change.
    """
    settings = _read_settings()
    hooks = settings.setdefault("hooks", {})

    summary: dict = {"would_add": [], "would_skip": []}

    for event in ("SessionStart", "Stop", "SessionEnd"):
        event_list = hooks.setdefault(event, [])
        managed_idx = [
            i for i, block in enumerate(event_list)
            if isinstance(block, dict) and block.get("_managed_by") == _MARKER
        ]
        if managed_idx:
            for idx in managed_idx:
                event_list[idx] = _build_managed_matcher_block(event)
            summary["would_skip"].append(event)
        else:
            event_list.append(_build_managed_matcher_block(event))
            summary["would_add"].append(event)

    if dry_run:
        return summary

    sf = settings_path()
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps(settings, indent=2) + "\n")
    return summary


def uninstall() -> dict:
    """Remove all entries with `_managed_by="mnemosyne"`. Returns a summary."""
    settings = _read_settings()
    hooks = settings.get("hooks", {})
    removed_per_event: dict[str, int] = {}

    for event, event_list in list(hooks.items()):
        if not isinstance(event_list, list):
            continue
        before = len(event_list)
        hooks[event] = [
            block for block in event_list
            if not (isinstance(block, dict) and block.get("_managed_by") == _MARKER)
        ]
        removed_per_event[event] = before - len(hooks[event])

    sf = settings_path()
    if sf.parent.exists():
        sf.write_text(json.dumps(settings, indent=2) + "\n")

    return {"removed": removed_per_event}
