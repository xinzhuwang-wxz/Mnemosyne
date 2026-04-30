"""Idempotent install/uninstall of Mnemosyne's Claude Code hook entries.

Writes 3 entries into `~/.claude/settings.json` under hooks.SessionStart /
.Stop / .SessionEnd. Each entry carries `_managed_by: "mnemosyne"` so we can
uninstall them precisely without touching user-authored hooks.

settings.json uses standard JSON (no comments) — we rely on the field marker
rather than textual BEGIN/END to identify our region.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

_MARKER = "mnemosyne"
_DEFAULT_TIMEOUT_MS = {
    "SessionStart": 5000,
    "Stop": 2000,
    "SessionEnd": 60000,
}
_DEFAULT_COMMANDS = {
    "SessionStart": "mnemosyne hook session-start",
    "Stop": "mnemosyne hook turn-end",
    "SessionEnd": "mnemosyne hook session-end",
}


def settings_path() -> Path:
    home = Path(os.environ.get("HOME", str(Path.home())))
    return home / ".claude" / "settings.json"


def _read_settings() -> dict:
    sf = settings_path()
    if not sf.exists():
        return {}
    try:
        return json.loads(sf.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _build_managed_entry(event: str) -> dict:
    return {
        "type": "command",
        "command": _DEFAULT_COMMANDS[event],
        "timeout": _DEFAULT_TIMEOUT_MS[event],
        "_managed_by": _MARKER,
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
        # Already managed?
        managed = [i for i, h in enumerate(event_list)
                   if isinstance(h, dict) and h.get("_managed_by") == _MARKER]
        if managed:
            for idx in managed:
                event_list[idx] = _build_managed_entry(event)
            summary["would_skip"].append(event)
        else:
            event_list.append(_build_managed_entry(event))
            summary["would_add"].append(event)

    if dry_run:
        return summary

    sf = settings_path()
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps(settings, indent=2) + "\n")
    return summary


def uninstall() -> dict:
    """Remove all entries with _managed_by="mnemosyne". Returns a summary."""
    settings = _read_settings()
    hooks = settings.get("hooks", {})
    removed_per_event: dict[str, int] = {}

    for event, event_list in list(hooks.items()):
        if not isinstance(event_list, list):
            continue
        before = len(event_list)
        hooks[event] = [
            h for h in event_list
            if not (isinstance(h, dict) and h.get("_managed_by") == _MARKER)
        ]
        removed_per_event[event] = before - len(hooks[event])

    sf = settings_path()
    if sf.parent.exists():
        sf.write_text(json.dumps(settings, indent=2) + "\n")

    return {"removed": removed_per_event}
