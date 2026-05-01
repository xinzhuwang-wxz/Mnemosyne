# Mnemosyne v2.0 — Claude Code Hook Protocol Fix Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the 4 protocol-layer bugs that prevent v2.0.0rc1's "install-and-forget" promise from working under real Claude Code. Without these fixes, `mnemosyne setup-claude-code` produces a `settings.json` that fails Claude Code's schema validation, hooks never load, and even if loaded, bootstrap text is never injected into context and turn-end gets fed raw JSON garbage instead of the assistant's last message.

**Architecture:** A single new module `src/mnemosyne/_hook_protocol.py` holds the JSON-in / JSON-out adapter. `cli.py` hook commands use it for both directions. `_claude_code_hooks.py` rewrites its `settings.json` schema to the real `[{matcher, hooks: [...]}]` shape and uses the absolute `mnemosyne` binary path. A single new test file `tests/v2/test_real_process_hooks.py` runs 4 tests by spawning the actual `mnemosyne` binary as a subprocess with realistic JSON stdin — mirroring how Claude Code calls hooks for real.

**Tech Stack:** Python 3.11+; `subprocess.run` with `input=` and `check=False` for the new tests; `json` for protocol; `shutil.which` for binary resolution. No new dependencies.

**Branch:** `v2.0-claudecode-protocol` (forked from `v2.0-integrations` tip `10817fa`). 4 tasks. Final commit bumps version to `2.0.0rc2`.

**Reference:**
- `dogfood report` (in-conversation, 2026-05-01) — diagnoses each bug with line-level evidence from `/Users/bamboo/Githubs/TEST/claude-code-main/src/utils/hooks.ts` and `sessionStart.ts`.
- v2.0 design spec: `docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md` §6.1 (Path A — Claude Code).

**Codebase pre-conditions** (verified — DO NOT improvise):
- `mnemosyne hook session-start | turn-end | session-end` exist in `src/mnemosyne/cli.py` (γ-T6 added them, lines 88–134 approx.). Currently:
  - read `os.environ.get("CLAUDE_SESSION_ID")` for sid
  - `print(ctx.bootstrap())` for SessionStart output
  - `_sys.stdin.read()` raw for turn-end content
- `_claude_code_hooks.py` (γ-T7) uses field-marker `_managed_by: "mnemosyne"` to identify managed entries. Current `_build_managed_entry` returns flat `{type, command, timeout, _managed_by}`.
- `Mnemosyne()` / `m.session(session_id=...)` SDK is verified working in dogfood — bug is purely in the CLI adapter.
- The `mnemosyne` binary is installed by `pip install mnemosyne` to `<env>/bin/mnemosyne` (verified: `/Users/bamboo/.miniconda3/envs/pet-pipeline/bin/mnemosyne` in dev env).

**Real Claude Code hook protocol** (extracted from `claude-code-main/src/utils/hooks.ts`):

settings.json schema:
```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "",
        "hooks": [
          {"type": "command", "command": "<absolute path>", "timeout": 5000}
        ]
      }
    ]
  }
}
```

stdin to hook process (JSON, `'\n'`-terminated):
```json
{"session_id":"...","transcript_path":"...","cwd":"...","hook_event_name":"SessionStart","source":"startup"}
```
For Stop: same envelope plus `"stop_hook_active": false, "last_assistant_message": "..."`.

Expected stdout from SessionStart hook (JSON):
```json
{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"<bootstrap text>"}}
```

(Stop / SessionEnd may be silent — empty stdout is fine. Non-JSON stdout falls through to "plainText" mode which Claude Code displays as a notice but does NOT inject into system prompt.)

---

## Cross-cutting conventions

- Test file location: `tests/v2/`. Baseline at v2.0-integrations tip: 439 tests.
- `from __future__ import annotations` at top of every new file.
- Python 3.11+ env: `conda run -n pet-pipeline` for tests.
- `git add -f` for `tests/v2/`, `docs/`, `CHANGELOG.md` (gitignored).
- Pyright "unknown import symbol" warnings are environmental; ignore.
- TDD: red → green → commit per task.
- DO NOT touch v1 hook code — only the v2 hook commands and `_claude_code_hooks.py`.

---

## Task 1: Real-subprocess E2E test scaffold (red)

**Files:**
- Create: `tests/v2/test_real_process_hooks.py`

This task adds the test infrastructure — running the actual `mnemosyne` binary as a subprocess with JSON stdin, the way Claude Code calls hooks for real. All 4 tests should be **RED** at the end of T1 (because the bugs aren't fixed yet); T2/T3/T4 turn them green one by one.

**Why subprocess and not CliRunner:** CliRunner.invoke calls Python functions directly — it doesn't write to a pipe, doesn't fork a process, and doesn't go through the JSON protocol. Our 439 existing tests all pass that way and STILL miss every protocol-layer bug. The real Claude Code launches the binary with `child.stdin.write(jsonInput + '\n', 'utf8')` then reads stdout. Our test must do the same.

- [ ] **Step 1.1: Write the test file**

```python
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
```

- [ ] **Step 1.2: Run — verify red**

```bash
conda run -n pet-pipeline pytest tests/v2/test_real_process_hooks.py -v
```

Expected: ALL 4 tests fail. The exact failure modes (good red diagnostics):
- `test_setup_claude_code_writes_matcher_hooks_schema` — `KeyError: 'matcher'`
- `test_session_start_emits_hook_specific_output_json` — `out.startswith("{")` is False (raw markdown starts with `#`)
- `test_stop_hook_reads_session_id_from_stdin_json` — Session dir not at `real-stop-1` (cli falls back to `cli-<slug>-<date>`)
- `test_session_end_finalizes_with_stdin_session_id` — same root cause as above

If a test fails for an UNRELATED reason (e.g., `mnemosyne` binary not on PATH → skip is fine; import error → bug in the test itself), fix the test before proceeding.

- [ ] **Step 1.3: Commit (red is green for this task)**

```bash
git add -f tests/v2/test_real_process_hooks.py
git commit -m "test(v2-claudecode): real-subprocess hook protocol tests (4 reds — proxies for bugs T2/T3/T4)"
```

---

## Task 2: Fix `settings.json` schema + use absolute binary path

**Files:**
- Modify: `src/mnemosyne/_claude_code_hooks.py`
- Existing tests: `tests/v2/test_claude_code_hooks.py` will need 1 surgical update.

The real Claude Code zod schema requires each event entry to be a `{matcher, hooks: [...]}` pair. Our flat `{type, command, timeout}` form fails validation; Claude Code logs a settings error and **all 3 hooks silently never load**. Also `"command": "mnemosyne hook session-start"` relies on `mnemosyne` being on Claude Code's startup-shell PATH — fragile under conda/uv. Use the absolute path from `shutil.which`.

- [ ] **Step 2.1: Modify `_claude_code_hooks.py`**

Replace `_build_managed_entry` with a `_build_managed_matcher_block` (returns the new shape), and rework `install` / `uninstall` to handle `[{matcher, hooks:[...]}]` entries. Add a helper `_resolve_mnemosyne_bin()`.

Replace the relevant section:

```python
import shutil
import sys
from pathlib import Path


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


def _build_managed_matcher_block(event: str) -> dict:
    """Produce a {matcher, hooks:[...]} entry per Claude Code's settings.json schema.

    Reference: claude-code-main/src/utils/settings/validationTips.ts:85
        "Hooks use a matcher + hooks array."
    """
    bin_path = _resolve_mnemosyne_bin()
    sub = _DEFAULT_SUBCOMMANDS[event]
    return {
        "matcher": "",  # empty matcher = "match everything", per Claude Code semantics
        "_managed_by": _MARKER,  # marker on the matcher block itself
        "hooks": [
            {
                "type": "command",
                "command": f"{bin_path} {sub}",
                "timeout": _DEFAULT_TIMEOUT_MS[event],
            }
        ],
    }


_DEFAULT_SUBCOMMANDS = {
    "SessionStart": "hook session-start",
    "Stop": "hook turn-end",
    "SessionEnd": "hook session-end",
}
```

(Remove the old `_DEFAULT_COMMANDS` constant and the old `_build_managed_entry` function.)

Rewrite `install`:

```python
def install(*, dry_run: bool = False) -> dict:
    """Idempotently add Mnemosyne hooks. Returns a summary dict."""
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
```

`uninstall` already filters dicts by `_managed_by` — verify it still works because the marker is now on the matcher block (top-level entry). The existing line:
```python
hooks[event] = [h for h in event_list if not (isinstance(h, dict) and h.get("_managed_by") == _MARKER)]
```
…continues to work unchanged because each top-level entry is the matcher block dict. **Verify by reading after edit; no further change needed unless logic differs.**

- [ ] **Step 2.2: Update existing test in `tests/v2/test_claude_code_hooks.py`**

The 5 existing γ-T7 tests assert the OLD flat-command shape. Most still work (uninstall, dry-run, idempotency, preservation), BUT `test_install_creates_settings_with_three_hooks` does:
```python
assert "mnemosyne hook" in managed[0]["command"]
```
…on the matcher-block dict, which now has no `command` key. Update to dive one level:
```python
managed = [h for h in hooks[event] if h.get("_managed_by") == "mnemosyne"]
assert len(managed) == 1
inner_hooks = managed[0]["hooks"]
assert len(inner_hooks) == 1
assert "mnemosyne hook" in inner_hooks[0]["command"] or inner_hooks[0]["command"].endswith(("session-start", "turn-end", "session-end"))
```

(Also: after changing the schema, the `test_install_preserves_user_hooks` test puts a flat user hook `{"type": "command", "command": "echo hi"}` directly into `SessionStart`. Claude Code's real schema would reject that user hook too — but our install code just appends our matcher-block alongside. The test still passes, but document in the implementation: **mnemosyne does not modify user-authored entries**. If the user has flat entries, that's their config; we don't second-guess.)

- [ ] **Step 2.3: Run**

```bash
conda run -n pet-pipeline pytest tests/v2/test_claude_code_hooks.py tests/v2/test_real_process_hooks.py::test_setup_claude_code_writes_matcher_hooks_schema -v
```

Expected: 5 γ-T7 tests pass; 1 of 4 T1 reds turns GREEN. The other 3 T1 tests still fail (T3/T4 will fix them).

- [ ] **Step 2.4: Commit**

```bash
git add src/mnemosyne/_claude_code_hooks.py
git add -f tests/v2/test_claude_code_hooks.py
git commit -m "fix(v2-claudecode): settings.json schema + absolute mnemosyne path"
```

---

## Task 3: Hook stdin JSON parsing — extract session_id + last_assistant_message + transcript_path

**Files:**
- Create: `src/mnemosyne/_hook_protocol.py`
- Modify: `src/mnemosyne/cli.py` (3 hook commands)

The 3 hook commands currently read `$CLAUDE_SESSION_ID` (often unset under real Claude Code, which writes to stdin instead). And `turn-end` reads stdin **raw** — but Claude Code writes a JSON envelope with `last_assistant_message`. We need a small adapter module that handles both cases (real JSON + bare-string fallback for backward compat with manual invocations).

- [ ] **Step 3.1: Create `_hook_protocol.py`**

```python
# src/mnemosyne/_hook_protocol.py
"""Adapter for Claude Code's hook stdin/stdout JSON protocol.

Reference: claude-code-main/src/utils/hooks.ts — Claude Code writes a
'\n'-terminated JSON object to the hook's stdin and reads JSON back from
stdout. This module handles both directions.

Backward-compat: if stdin isn't valid JSON (e.g., manual invocation with
`echo "text" | mnemosyne hook turn-end`), we fall through to a bare-string
HookInput with `last_assistant_message=<raw>` so dev / tests still work.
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
      1. If stdin is a TTY (no piped input), produce a stub HookInput with
         a synthesized session_id (so manual `mnemosyne hook ...` from a
         terminal doesn't crash).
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
```

- [ ] **Step 3.2: Modify `cli.py` hook commands**

Replace the existing `_hook_session_id`, `hook_session_start`, `hook_turn_end`, `hook_session_end` to use `_hook_protocol`. (Keep the `_HOOK_SESSIONS` registry — same purpose.)

```python
# In src/mnemosyne/cli.py — replace the 4 functions

# Remove _hook_session_id() entirely; it's now _hook_protocol._synthesize_sid (private).


@hook_app.command("session-start")
@_handle_errors
def hook_session_start():
    """Bootstrap context for Claude Code SessionStart event."""
    from . import Mnemosyne
    from . import _hook_protocol as _hp

    inp = _hp.read_hook_input("SessionStart")
    m = Mnemosyne()
    ctx = m.session(session_id=inp.session_id).__enter__()
    _HOOK_SESSIONS[inp.session_id] = ctx
    _hp.emit_session_start_output(ctx.bootstrap())


@hook_app.command("turn-end")
@_handle_errors
def hook_turn_end():
    """Append last assistant message to session notes; Claude Code Stop event."""
    from . import _hook_protocol as _hp

    inp = _hp.read_hook_input("Stop")
    ctx = _HOOK_SESSIONS.get(inp.session_id)
    if ctx is None:
        from . import Mnemosyne
        ctx = Mnemosyne().session(session_id=inp.session_id).__enter__()
        _HOOK_SESSIONS[inp.session_id] = ctx

    content = inp.last_assistant_message.strip()
    if content:
        try:
            ctx.observe_turn(content=inp.last_assistant_message)
        except Exception:  # noqa: BLE001
            pass


@hook_app.command("session-end")
@_handle_errors
def hook_session_end():
    """Drain α + finalize; Claude Code SessionEnd event."""
    from . import _hook_protocol as _hp

    inp = _hp.read_hook_input("SessionEnd")
    ctx = _HOOK_SESSIONS.pop(inp.session_id, None)
    if ctx is None:
        from . import Mnemosyne
        ctx = Mnemosyne().session(session_id=inp.session_id).__enter__()
    try:
        ctx.__exit__(None, None, None)
    except Exception:  # noqa: BLE001
        pass
```

(Note: `hook_session_start` no longer prints with `print(...)`. The new `_hp.emit_session_start_output` writes the JSON envelope.)

- [ ] **Step 3.3: Run — verify reds turn green progressively**

```bash
conda run -n pet-pipeline pytest tests/v2/test_real_process_hooks.py -v
conda run -n pet-pipeline pytest tests/v2/ -q
```

Expected after T3:
- `test_stop_hook_reads_session_id_from_stdin_json` — GREEN
- `test_session_end_finalizes_with_stdin_session_id` — GREEN
- `test_session_start_emits_hook_specific_output_json` — STILL RED (T4 fixes; assertion is on stdout JSON which we DID start emitting — actually this might already be green after step 3.2 because we added `emit_session_start_output`). If green, that's fine — T4 just becomes a no-op confirmation.
- `test_setup_claude_code_writes_matcher_hooks_schema` — already green from T2

The 5 existing γ-T6 CliRunner-based hook tests need to still pass. The CliRunner.invoke approach injects `input=...` into stdin; verify by running `pytest tests/v2/test_cli_hook.py -v`. If a test broke because of the JSON-vs-text shift:
- `test_hook_session_start_outputs_bootstrap` asserts `"Mnemosyne Memory Bootstrap" in result.stdout` — still works because the JSON envelope's `additionalContext` field embeds the bootstrap text.
- `test_hook_turn_end_silent_success` passes plain `"user: hello\n"` — that's not JSON; the protocol module's bare-string fallback treats it as `last_assistant_message`, so notes.md still grows. ✓
- `test_hook_session_end_marks_ended` — uses `monkeypatch.setenv("CLAUDE_SESSION_ID", "cc-sess-3")` AND no stdin. Our new code ignores `$CLAUDE_SESSION_ID`. The test will FAIL because session id will become `cli-<slug>-<date>`, not `cc-sess-3`.

**Decision:** update that test to pass session id via stdin instead of env var:
```python
def test_hook_session_end_marks_ended(runner, tmp_path, monkeypatch):
    """End-to-end: session-start → session-end via stdin JSON."""
    sid = "cc-sess-3"
    start_stdin = json.dumps({"session_id": sid, "hook_event_name": "SessionStart", "source": "startup"})
    end_stdin = json.dumps({"session_id": sid, "hook_event_name": "SessionEnd", "reason": "exit"})
    runner.invoke(app, ["hook", "session-start"], input=start_stdin)
    result = runner.invoke(app, ["hook", "session-end"], input=end_stdin)
    assert result.exit_code == 0
    from mnemosyne import layers
    meta_path = layers.session_dir(sid) / ".meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        assert meta["ended_at"] is not None
```

Same pattern for `test_hook_session_start_missing_session_id_uses_default` — the invariant becomes: when stdin has no session_id, the fallback synthetic id is used. Update the test to remove the `monkeypatch.delenv("CLAUDE_SESSION_ID")` line (env var is no longer consulted).

- [ ] **Step 3.4: Commit**

```bash
git add src/mnemosyne/_hook_protocol.py src/mnemosyne/cli.py
git add -f tests/v2/test_cli_hook.py
git commit -m "fix(v2-claudecode): hook stdin parses Claude Code JSON envelope (session_id, last_assistant_message)"
```

---

## Task 4: Verify SessionStart stdout JSON + final E2E sweep + 2.0.0rc2

**Files:**
- (no production code changes — T3 already added `emit_session_start_output`; T4 is verification + version bump)
- Modify: `pyproject.toml`, `src/mnemosyne/__init__.py`, `tests/test_core.py`, `CHANGELOG.md`

- [ ] **Step 4.1: Confirm `test_session_start_emits_hook_specific_output_json` is green**

```bash
conda run -n pet-pipeline pytest tests/v2/test_real_process_hooks.py::test_session_start_emits_hook_specific_output_json -v
```

If RED: investigate — likely `_handle_errors` wrapper or rich console is printing to stdout before the JSON. The fix is to ensure `emit_session_start_output` is the only stdout writer in that command. (The `@_handle_errors` decorator catches exceptions and writes to stderr; should be fine.)

If green: proceed.

- [ ] **Step 4.2: Full real-subprocess sweep**

```bash
conda run -n pet-pipeline pytest tests/v2/test_real_process_hooks.py -v
```

Expected: 4/4 GREEN.

- [ ] **Step 4.3: Full repo regression — twice**

```bash
conda run -n pet-pipeline pytest tests/ -q
conda run -n pet-pipeline pytest tests/ -q
```

Expected: same pass count both runs. Pass count = 439 (baseline) + 4 (real-process) = **443**.

If any γ-T6/T8 test broke from the protocol shift, fix it (most likely candidate: tests that asserted the OLD `print(bootstrap)` plain-text behavior — now bootstrap is wrapped in JSON envelope, so `"Mnemosyne Memory Bootstrap" in result.stdout` still works because JSON.dumps preserves the text inside `additionalContext`).

- [ ] **Step 4.4: Hand-verify in a sandbox once more**

```bash
rm -rf /tmp/dogfood-rc2-{home,root}
mkdir -p /tmp/dogfood-rc2-{home,root}

HOME=/tmp/dogfood-rc2-home MNEMOSYNE_ROOT=/tmp/dogfood-rc2-root \
  conda run -n pet-pipeline mnemosyne setup-claude-code

cat /tmp/dogfood-rc2-home/.claude/settings.json | python -m json.tool
# Verify: SessionStart entry has "matcher" key, "hooks" array, command is absolute path

echo '{"session_id":"smoke","transcript_path":"/tmp/x","cwd":"/tmp","hook_event_name":"SessionStart","source":"startup"}' \
  | HOME=/tmp/dogfood-rc2-home MNEMOSYNE_ROOT=/tmp/dogfood-rc2-root \
    conda run -n pet-pipeline mnemosyne hook session-start \
  | python -c "import json, sys; data=json.loads(sys.stdin.read()); print('parsed OK:', list(data.keys())); print('inner:', data['hookSpecificOutput'])"
# Verify: prints "parsed OK: ['hookSpecificOutput']" and inner has hookEventName + additionalContext

rm -rf /tmp/dogfood-rc2-{home,root}
```

If any of those manual checks fails, debug before continuing.

- [ ] **Step 4.5: Bump version to 2.0.0rc2**

Edit:
- `pyproject.toml`: `version = "2.0.0rc1"` → `"2.0.0rc2"`
- `src/mnemosyne/__init__.py`: `__version__ = "2.0.0rc1"` → `"2.0.0rc2"`
- `tests/test_core.py`: `assert __version__ == "2.0.0rc1"` → `"2.0.0rc2"`

- [ ] **Step 4.6: Append CHANGELOG entry**

Insert IMMEDIATELY BEFORE the existing `## [2.0.0rc1]` heading:

```markdown
## [2.0.0rc2] — 2026-05-01 (v2.0 release candidate — Claude Code protocol fix)

Fixes 4 protocol-layer bugs that prevented v2.0.0rc1's "install-and-forget"
promise from working under real Claude Code. Surfaced via in-conversation
dogfood test against `claude-code-main/src/utils/hooks.ts`. v2.0.0rc1's
mocked-CliRunner E2E test (`test_v2_full_round_trip`) couldn't see them
because it bypassed the subprocess + JSON-stdin/stdout boundary entirely.

### Fixed
- `mnemosyne setup-claude-code` now writes `~/.claude/settings.json` in the
  `[{matcher: "", hooks: [{type, command, timeout}]}]` shape Claude Code's
  zod schema requires. The previous flat `{type, command, timeout}` shape
  failed validation and Claude Code silently dropped all 3 hooks.
- `setup-claude-code` now writes the **absolute path** to the `mnemosyne`
  binary (`shutil.which` → `<sys.prefix>/bin/mnemosyne` fallback). Resolves
  the conda/uv install case where Claude Code's startup-shell PATH didn't
  include the env's `bin/`.
- `mnemosyne hook turn-end` now reads stdin as JSON and uses
  `last_assistant_message` as the turn content. The previous raw-stdin
  read meant Claude Code's JSON envelope was being written verbatim into
  `notes.md`, polluting α distillation input.
- `mnemosyne hook session-start | turn-end | session-end` now read
  `session_id` from stdin JSON (per Claude Code's `createBaseHookInput`
  contract) instead of `$CLAUDE_SESSION_ID`. The env var is rarely set;
  every hook was synthesizing a fallback id, decoupling from the real
  session.
- `mnemosyne hook session-start` now emits stdout as
  `{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":<bootstrap>}}`
  instead of raw markdown. Without this, Claude Code's `parseHookOutput`
  fell into "plainText" mode which displays the text but does **not**
  inject it into the system prompt — so v2.0 bootstrap was effectively
  invisible to the agent.

### Added
- `src/mnemosyne/_hook_protocol.py` — dedicated adapter for Claude Code's
  JSON-in/JSON-out protocol with backward-compat fallback for non-JSON
  stdin (manual `echo ... | mnemosyne hook turn-end` still works).
- `tests/v2/test_real_process_hooks.py` — 4 real-subprocess tests that
  spawn the actual `mnemosyne` binary with JSON stdin matching what
  Claude Code writes. These would have caught all 4 bugs above; we
  missed them in v2.0.0rc1 because every existing E2E test went through
  Typer's CliRunner, which bypasses the wire-level protocol.

### Test count
- v1: 164
- v2: 275 (γ baseline) + 4 (real-subprocess) = 279
- Total: 443 — up from 439

### Compatibility
- v2.0.0rc1 users who ran `mnemosyne setup-claude-code` should re-run it.
  `setup-claude-code` is idempotent and refreshes existing managed entries
  — running again converts the old flat schema in-place to the correct
  `[{matcher, hooks: [...]}]` form.
- The `$CLAUDE_SESSION_ID` env-var path is removed. If you wired any
  external scripts to set it before invoking `mnemosyne hook ...`, switch
  to piping JSON `{"session_id": "..."}` to stdin.
```

- [ ] **Step 4.7: Final regression + commit**

```bash
conda run -n pet-pipeline pytest tests/ -q
```

Expected: 443/443 green.

```bash
git add pyproject.toml src/mnemosyne/__init__.py
git add -f tests/test_core.py CHANGELOG.md
git commit -m "chore(v2-claudecode): bump 2.0.0rc2 + CHANGELOG"
```

---

## Definition of Done — v2.0-claudecode-protocol / 2.0.0rc2

- [ ] All 4 tasks committed on `v2.0-claudecode-protocol` branch
- [ ] `tests/v2/test_real_process_hooks.py` — all 4 GREEN
- [ ] `pytest tests/` — 443 green; runs twice with no flake
- [ ] `mnemosyne setup-claude-code` writes `[{matcher, hooks:[...]}]` schema with absolute binary path
- [ ] `mnemosyne hook session-start` emits `{hookSpecificOutput:{hookEventName,additionalContext}}` on stdout
- [ ] `mnemosyne hook turn-end` reads JSON stdin, uses `last_assistant_message`, and writes that into `notes.md` (no JSON envelope leakage)
- [ ] All 3 hooks read `session_id` from stdin JSON
- [ ] Hand-verified once in a sandbox dir
- [ ] CHANGELOG `## [2.0.0rc2]` entry written
- [ ] Version `2.0.0rc2` synchronized in pyproject.toml + `__init__.py` + `test_core.py`
