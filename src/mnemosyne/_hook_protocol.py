"""Adapter for Claude Code's hook stdin/stdout JSON protocol.

Reference: claude-code-main/src/utils/hooks.ts — Claude Code writes a
'\\n'-terminated JSON object to the hook's stdin and reads JSON back from
stdout. This module handles both directions.

Backward-compat: if stdin isn't valid JSON (e.g., manual invocation with
`echo "text" | mnemosyne hook turn-end`), we fall through to a bare-string
HookInput with last_assistant_message=<raw> so dev / tests still work.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass
class HookInput:
    """Normalized view of whatever arrived on stdin."""
    session_id: str
    transcript_path: str
    cwd: str
    hook_event_name: str  # "SessionStart" | "Stop" | "SessionEnd"
    source: str  # SessionStart only
    last_assistant_message: str  # Stop only
    raw: dict  # the full parsed JSON, for debug / future fields


def read_hook_input(default_event: str) -> HookInput:
    """Parse hook stdin into HookInput.

    Resolution rules:
      1. If stdin is a TTY (no piped input) → stub HookInput with synthesized sid.
      2. Read all of stdin. If parseable as JSON object → use its fields.
      3. Otherwise (bare text), treat it as last_assistant_message and
         synthesize the session id.
    """
    if sys.stdin.isatty():
        return _stub(default_event)

    raw_bytes = sys.stdin.read()
    raw = raw_bytes.strip()
    if not raw:
        return _stub(default_event)

    parsed: dict | None = None
    try:
        candidate = json.loads(raw)
        if isinstance(candidate, dict):
            parsed = candidate
    except (json.JSONDecodeError, ValueError):
        parsed = None

    if parsed is not None:
        return HookInput(
            session_id=str(parsed.get("session_id") or _synthesize_sid()),
            transcript_path=str(parsed.get("transcript_path") or ""),
            cwd=str(parsed.get("cwd") or os.getcwd()),
            hook_event_name=str(parsed.get("hook_event_name") or default_event),
            source=str(parsed.get("source") or ""),
            last_assistant_message=str(parsed.get("last_assistant_message") or ""),
            raw=parsed,
        )

    # Non-JSON stdin → treat as bare assistant message (manual invocations).
    return HookInput(
        session_id=_synthesize_sid(),
        transcript_path="",
        cwd=os.getcwd(),
        hook_event_name=default_event,
        source="",
        last_assistant_message=raw_bytes,  # preserve original (with newlines)
        raw={},
    )


def _stub(event: str) -> HookInput:
    return HookInput(
        session_id=_synthesize_sid(),
        transcript_path="",
        cwd=os.getcwd(),
        hook_event_name=event,
        source="",
        last_assistant_message="",
        raw={},
    )


def _synthesize_sid() -> str:
    """Stable per-cwd-per-day fallback session id.

    Used when Claude Code didn't inject a session id (e.g., manual CLI use).
    Same shape as the previous `_hook_session_id` in cli.py.
    """
    from . import slug as _slug
    return f"cli-{_slug.compute_slug(os.getcwd())}-{datetime.now(timezone.utc).strftime('%Y%m%d')}"


def emit_session_start_output(bootstrap: str) -> None:
    """Print the SessionStart hook's JSON-shaped stdout.

    Claude Code's parseHookOutput requires the stdout to start with `{` and
    decode to {hookSpecificOutput: {hookEventName: 'SessionStart',
    additionalContext: <text>}}. Anything else falls into `plainText` mode,
    which is shown to the user but NOT injected into the system prompt.
    """
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": bootstrap,
        }
    }
    sys.stdout.write(json.dumps(payload))
    sys.stdout.write("\n")
    sys.stdout.flush()
