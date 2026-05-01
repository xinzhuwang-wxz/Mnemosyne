# tests/v2/test_real_process_hooks.py
"""Real-subprocess hook protocol tests.

These spawn the actual `mnemosyne` binary with JSON stdin matching what
Claude Code writes (per claude-code-main/src/utils/hooks.ts). They validate
the wire-level contract that CliRunner-based tests cannot reach.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def hook_env(tmp_path):
    """Sandbox HOME + MNEMOSYNE_ROOT; return env dict for subprocess."""
    home = tmp_path / "home"
    home.mkdir()
    root = tmp_path / "mnemosyne"
    root.mkdir()
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["MNEMOSYNE_ROOT"] = str(root)
    # Don't let the spawned process pick up CLAUDE_SESSION_ID from outer env.
    env.pop("CLAUDE_SESSION_ID", None)
    return {"env": env, "home": home, "root": root}


def _mnemosyne_bin() -> str:
    """Resolve the absolute path to the `mnemosyne` console script.

    `shutil.which` checks PATH first; if not found, fall back to
    `<sys.prefix>/bin/mnemosyne` which works for venv / conda installs.
    """
    found = shutil.which("mnemosyne")
    if found:
        return found
    candidate = Path(sys.prefix) / "bin" / "mnemosyne"
    if candidate.exists():
        return str(candidate)
    pytest.skip("mnemosyne binary not on PATH; can't run real-subprocess tests")


def _run_hook(args: list[str], stdin_json: dict, env: dict, timeout: int = 15):
    """Spawn `mnemosyne <args>` with stdin = JSON-encoded `stdin_json`.

    Returns CompletedProcess (stdout/stderr captured, no check=).
    """
    bin_path = _mnemosyne_bin()
    return subprocess.run(
        [bin_path, *args],
        input=json.dumps(stdin_json) + "\n",
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )


# --- Bug 1: settings.json schema (covered in T2) ---


def test_setup_claude_code_writes_matcher_hooks_schema(hook_env):
    """`mnemosyne setup-claude-code` must produce settings.json in the
    [{matcher, hooks:[...]}] shape Claude Code's zod schema requires.
    Reference: claude-code-main/src/utils/settings/validationTips.ts:85."""
    bin_path = _mnemosyne_bin()
    result = subprocess.run(
        [bin_path, "setup-claude-code"],
        capture_output=True, text=True, env=hook_env["env"], timeout=15,
    )
    assert result.returncode == 0, result.stderr

    sf = hook_env["home"] / ".claude" / "settings.json"
    assert sf.exists()
    settings = json.loads(sf.read_text())

    for event in ("SessionStart", "Stop", "SessionEnd"):
        assert event in settings["hooks"], f"missing event {event}"
        entries = settings["hooks"][event]
        assert isinstance(entries, list) and len(entries) >= 1
        # Each entry must be a {matcher, hooks:[...]} pair, NOT a flat command dict.
        first = entries[0]
        assert "matcher" in first, (
            f"{event} entry missing 'matcher' key — flat-command schema is "
            f"rejected by Claude Code zod validation. Got: {first}"
        )
        assert "hooks" in first and isinstance(first["hooks"], list)
        # The actual command lives one level deeper.
        cmd_entry = first["hooks"][0]
        assert cmd_entry["type"] == "command"
        # Command must be an absolute path so Claude Code's spawn shell finds it.
        assert os.path.isabs(cmd_entry["command"].split()[0]), (
            f"command must start with absolute path, got: {cmd_entry['command']!r}"
        )


# --- Bug 2: SessionStart stdout JSON (covered in T4) ---


def test_session_start_emits_hook_specific_output_json(hook_env):
    """SessionStart hook stdout must be JSON with hookSpecificOutput.additionalContext.
    Reference: claude-code-main/src/utils/hooks.ts case 'SessionStart' →
        result.additionalContext = json.hookSpecificOutput.additionalContext"""
    stdin = {
        "session_id": "real-1",
        "transcript_path": str(hook_env["root"] / "fake-transcript.jsonl"),
        "cwd": str(hook_env["root"]),
        "hook_event_name": "SessionStart",
        "source": "startup",
    }
    result = _run_hook(["hook", "session-start"], stdin, hook_env["env"])
    assert result.returncode == 0, f"stderr: {result.stderr}"

    out = result.stdout.strip()
    assert out.startswith("{"), (
        f"SessionStart stdout must be JSON (Claude Code's parseHookOutput "
        f"falls back to plainText mode otherwise, which does NOT inject "
        f"into system prompt). Got: {out[:200]!r}"
    )
    data = json.loads(out)
    assert "hookSpecificOutput" in data
    hso = data["hookSpecificOutput"]
    assert hso["hookEventName"] == "SessionStart"
    assert "additionalContext" in hso
    bootstrap = hso["additionalContext"]
    # Bootstrap should contain the project marker string.
    assert "Mnemosyne Memory Bootstrap" in bootstrap
    assert isinstance(bootstrap, str) and len(bootstrap) > 20


# --- Bug 3 + 4: Stop hook reads JSON stdin and uses last_assistant_message ---


def test_stop_hook_reads_session_id_from_stdin_json(hook_env):
    """Stop hook must extract session_id from stdin JSON, not $CLAUDE_SESSION_ID.
    Reference: claude-code-main/src/utils/hooks.ts createBaseHookInput
        → returns {session_id, transcript_path, cwd, ...} written to child.stdin"""
    stdin = {
        "session_id": "real-stop-1",
        "transcript_path": str(hook_env["root"] / "fake-transcript.jsonl"),
        "cwd": str(hook_env["root"]),
        "hook_event_name": "Stop",
        "stop_hook_active": False,
        "last_assistant_message": "我已经把 auth.py 改用 httponly cookie 存 session token。",
    }
    # We deliberately do NOT set $CLAUDE_SESSION_ID — the hook must read from stdin.
    result = _run_hook(["hook", "turn-end"], stdin, hook_env["env"])
    assert result.returncode == 0, f"stderr: {result.stderr}"

    # The session must have been created with the stdin-provided id.
    session_dir = hook_env["root"] / "sessions" / "real-stop-1"
    assert session_dir.exists(), (
        f"Session dir not created with stdin-provided id 'real-stop-1'. "
        f"Got dirs: {list((hook_env['root']/'sessions').iterdir()) if (hook_env['root']/'sessions').exists() else 'NONE'}"
    )

    notes = (session_dir / "notes.md").read_text()
    # Notes must contain the assistant's actual message — NOT the raw JSON dump.
    assert "auth.py" in notes
    assert "httponly cookie" in notes
    # And must NOT contain the JSON envelope keys.
    assert "hook_event_name" not in notes, (
        f"notes.md contains the JSON envelope — turn-end is reading stdin raw "
        f"instead of parsing JSON and extracting last_assistant_message. "
        f"Content: {notes!r}"
    )


def test_session_end_finalizes_with_stdin_session_id(hook_env):
    """SessionEnd hook must finalize the session whose id is in stdin JSON.
    Verifies that .meta.json gets ended_at populated."""
    # First a session-start so there's a session to end
    start_stdin = {
        "session_id": "real-end-1",
        "transcript_path": "/tmp/x",
        "cwd": str(hook_env["root"]),
        "hook_event_name": "SessionStart",
        "source": "startup",
    }
    r1 = _run_hook(["hook", "session-start"], start_stdin, hook_env["env"])
    assert r1.returncode == 0, r1.stderr

    end_stdin = {
        "session_id": "real-end-1",
        "transcript_path": "/tmp/x",
        "cwd": str(hook_env["root"]),
        "hook_event_name": "SessionEnd",
        "reason": "exit",
    }
    r2 = _run_hook(["hook", "session-end"], end_stdin, hook_env["env"])
    assert r2.returncode == 0, r2.stderr

    meta_path = hook_env["root"] / "sessions" / "real-end-1" / ".meta.json"
    assert meta_path.exists()
    meta = json.loads(meta_path.read_text())
    assert meta.get("ended_at") is not None, (
        f"SessionEnd didn't finalize the session — meta.ended_at is None. "
        f"meta: {meta!r}"
    )
