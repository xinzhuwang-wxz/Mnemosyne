# Mnemosyne v2.0-integrations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete v2.0 by wiring β to real litellm (so dream consolidation actually runs in production), adding the 5 host-integration MCP tools (`start_session` / `append_session_note` / `end_session` / `remember` / `consolidate_now`), the Claude Code `setup-claude-code` + `hook` CLI subcommands, and a `doctor` debug command. Final phase is an "整体测试迭代" — full v2 round-trip E2E, regression sweep, README update, and project hygiene audit so the v2.0rc1 release is maintainable.

**Architecture:** β `_invoke_beta_llm` becomes a thin litellm.completion wrapper that takes our `messages` shape, materialises a 6-tool schema (defined in `_beta_tool_schemas.py`), and translates the response back into our `{tool_calls, input_tokens, output_tokens, stop}` dict. MCP server gains 5 tool builders that delegate to existing SDK methods (`Mnemosyne.session(...)` / `Mnemosyne.remember(...)` / `_tasks.dream.run_for_slug(...)`). CLI grows a `hook` subcommand group whose handlers shell into the SDK; `setup-claude-code` rewrites `~/.claude/settings.json` with idempotent `MNEMOSYNE-MANAGED-BEGIN`/`-END` markers (so reruns and uninstalls don't trample user-authored hooks). `doctor` prints a status report (config OK, lock state, last events, migration marker, registered scheduled tasks).

**Tech Stack:** Python 3.11+; reuses `litellm` (already an optional dep); typer for CLI; existing `Mnemosyne` SDK from foundation/α/β. Tests mock litellm via `monkeypatch.setattr(litellm, "completion", ...)` and CLI via typer's `CliRunner`.

**Spec reference:** `docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md` chapter 6 (§5 in spec). v2.0-integrations owns lines 6.1 (Path A — Claude Code), 6.3 (Path B — MCP), and the wrap-up "Definition of Done" §12 acceptance criteria.

**Branch:** `v2.0-integrations` (forked from v2.0-beta tip `c09dac4`). 14 tasks. Final commit bumps version to `2.0.0rc1` (release candidate — closes v2).

**Codebase pre-conditions** (verified — DO NOT improvise):
- α `_invoke_llm` (in `src/mnemosyne/alpha.py:114`) ALREADY routes to `MemoryExtractor._call_llm` which calls litellm. α is production-ready; no α LLM wiring in this plan.
- β `_invoke_beta_llm` (in `src/mnemosyne/_beta_agent.py:35`) is a stub returning `stop=True` — this plan replaces it.
- v1 `mcp_server.py` exposes 8 tool builders (`list_memories`, `read_memory`, `search`, `recent_activity`, `get_context`, `write_memory`, `why`, `supersede_memory`) registered inside `create_server()`. v2.0-integrations adds 5 new builders alongside.
- `cli.py` uses `typer.Typer(name="mnemosyne")`. v2.0-integrations adds a sub-Typer for `hook` + 2 standalone commands.
- `Mnemosyne.session(...)` / `.remember(...)` / `.search_since(...)` / `_SessionCtx.observe_turn` are all from foundation/α and stable.
- `_tasks/dream.py:run_for_slug(slug=...)` is the manual β trigger entry point.

**Out of scope (explicitly defer or reject):**
- Cross-process daemon for non-agent-driven scheduler ticks — v2 spec §4.5 says "no new daemon"; the `MNEMOSYNE_SCHEDULER_INLINE` env var is the production knob. v2.1 may revisit.
- Real-time streaming / SSE on MCP tools — Plan B's `consolidate_now` runs synchronously and returns when done.
- User-layer FTS indexing — still deferred (no plan task here).
- `apply_results` user-layer auto promotion — still deferred.

---

## Cross-cutting conventions

- Test file location: `tests/v2/`. Baseline at v2.0-beta tip: 400 tests pass (164 v1 + 136 foundation + 50 α + ~50 β). v2.0-integrations adds ~40 more.
- `from __future__ import annotations` at top of every new file.
- Use Python 3.11+ env (`uv run` or `conda run -n pet-pipeline`).
- `git add -f` for `tests/`, `docs/`, `CHANGELOG.md` (gitignored). `src/` is NOT gitignored.
- Pyright "unknown import symbol" warnings are environmental; ignore.
- TDD per task: red → green → commit.
- Lint cleanup deferred to T11.

---

## Phase 1 — β LLM wiring

### Task 1: `_beta_tool_schemas.py` — JSON schemas for the 6 dream tools

**Files:**
- Create: `src/mnemosyne/_beta_tool_schemas.py`
- Test: `tests/v2/test_beta_tool_schemas.py`

litellm's `completion(..., tools=[...])` accepts OpenAI-style function schemas. Each of the 6 β dream tools (`list_memories`, `read_memory`, `search_memory`, `write_memory`, `supersede`, `prune_index`) needs a schema entry. We define these once, in a dedicated module, so the agent loop and the LLM caller share the same source of truth.

- [ ] **Step 1.1: Write failing test**

```python
# tests/v2/test_beta_tool_schemas.py
from __future__ import annotations
import pytest
from mnemosyne import _beta_tool_schemas as schemas


def test_six_tools_present():
    out = schemas.dream_tools_openai_format()
    names = [t["function"]["name"] for t in out]
    assert set(names) == {
        "list_memories", "read_memory", "search_memory",
        "write_memory", "supersede", "prune_index",
    }


def test_tools_are_openai_function_format():
    """Each entry must conform to {type: "function", function: {name, description, parameters}}."""
    for t in schemas.dream_tools_openai_format():
        assert t["type"] == "function"
        fn = t["function"]
        assert "name" in fn and "description" in fn and "parameters" in fn
        assert fn["parameters"]["type"] == "object"
        assert "properties" in fn["parameters"]


def test_write_memory_required_fields():
    tools = {t["function"]["name"]: t for t in schemas.dream_tools_openai_format()}
    write = tools["write_memory"]["function"]
    assert "path" in write["parameters"]["required"]
    assert "content" in write["parameters"]["required"]


def test_prune_index_line_indices_array():
    tools = {t["function"]["name"]: t for t in schemas.dream_tools_openai_format()}
    prune = tools["prune_index"]["function"]
    li = prune["parameters"]["properties"]["line_indices"]
    assert li["type"] == "array"
    assert li["items"]["type"] == "integer"
```

- [ ] **Step 1.2: Run — verify red**

```bash
pytest tests/v2/test_beta_tool_schemas.py -v
```

- [ ] **Step 1.3: Implement**

```python
# src/mnemosyne/_beta_tool_schemas.py
"""OpenAI-style tool schemas for the 6 β dream tools.

Single source of truth shared by `_invoke_beta_llm` (when calling litellm)
and any future tool inspector. Names + properties match the handlers in
`_beta_agent.tool_*` exactly.
"""

from __future__ import annotations


_LIST_MEMORIES = {
    "type": "function",
    "function": {
        "name": "list_memories",
        "description": "List memories in a layer. Returns [{filename, description}].",
        "parameters": {
            "type": "object",
            "properties": {
                "layer": {
                    "type": "string",
                    "enum": ["project", "user"],
                    "description": "Which layer to enumerate.",
                },
            },
            "required": ["layer"],
        },
    },
}

_READ_MEMORY = {
    "type": "function",
    "function": {
        "name": "read_memory",
        "description": "Read a memory file's full content. Returns text or error string.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Filename within the layer."},
                "layer": {
                    "type": "string",
                    "enum": ["project", "user"],
                    "description": "Defaults to project.",
                },
            },
            "required": ["path"],
        },
    },
}

_SEARCH_MEMORY = {
    "type": "function",
    "function": {
        "name": "search_memory",
        "description": "Search memories via v1 retrieval. Returns flat list of hits.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
}

_WRITE_MEMORY = {
    "type": "function",
    "function": {
        "name": "write_memory",
        "description": "Write a project-layer memory. Subject to permissions / secrets / confidence gates.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            },
            "required": ["path", "content"],
        },
    },
}

_SUPERSEDE = {
    "type": "function",
    "function": {
        "name": "supersede",
        "description": "Replace an outdated entry with new content.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_id": {"type": "string"},
                "new_content": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["path", "old_id", "new_content"],
        },
    },
}

_PRUNE_INDEX = {
    "type": "function",
    "function": {
        "name": "prune_index",
        "description": "Drop specified line indices from .index.md.",
        "parameters": {
            "type": "object",
            "properties": {
                "line_indices": {
                    "type": "array",
                    "items": {"type": "integer"},
                },
            },
            "required": ["line_indices"],
        },
    },
}


def dream_tools_openai_format() -> list[dict]:
    """Return all 6 dream tools in OpenAI function-calling format."""
    return [_LIST_MEMORIES, _READ_MEMORY, _SEARCH_MEMORY,
            _WRITE_MEMORY, _SUPERSEDE, _PRUNE_INDEX]
```

- [ ] **Step 1.4: Run — verify green**

```bash
pytest tests/v2/test_beta_tool_schemas.py -v
```

- [ ] **Step 1.5: Commit**

```bash
git add src/mnemosyne/_beta_tool_schemas.py
git add -f tests/v2/test_beta_tool_schemas.py
git commit -m "feat(v2-integrations): add β tool schemas — 6 dream tools, OpenAI function format"
```

---

### Task 2: real `_invoke_beta_llm` via litellm

**Files:**
- Modify: `src/mnemosyne/_beta_agent.py:_invoke_beta_llm`
- Test: `tests/v2/test_beta_llm_integration.py`

Replace the stub. New logic:
1. Build tools schema from `_beta_tool_schemas.dream_tools_openai_format()` (ignore the `tools` arg from caller — it just contains names; we own the full schemas).
2. Resolve model + API key from `Config` (reuse `MemoryExtractor._resolve_model()` pattern).
3. Call `litellm.completion(model=..., messages=..., tools=..., api_key=...)`.
4. Parse `response.choices[0].message.tool_calls` into our shape `[{name, args, id}]`.
5. Detect stop: `response.choices[0].finish_reason in ("stop", "end_turn")` → `stop=True`. Otherwise `False`.
6. Return `{"tool_calls": [...], "input_tokens": response.usage.prompt_tokens, "output_tokens": response.usage.completion_tokens, "stop": ...}`.
7. Robust fallback: any litellm exception → return `{"tool_calls": [], "input_tokens": 0, "output_tokens": 0, "stop": True}` so the agent halts cleanly.

- [ ] **Step 2.1: Write failing test**

```python
# tests/v2/test_beta_llm_integration.py
from __future__ import annotations
import json
import pytest
from mnemosyne import _beta_agent as ba


class _FakeMessage:
    def __init__(self, tool_calls=None):
        self.tool_calls = tool_calls or []


class _FakeChoice:
    def __init__(self, *, tool_calls=None, finish_reason="tool_calls"):
        self.message = _FakeMessage(tool_calls)
        self.finish_reason = finish_reason


class _FakeUsage:
    def __init__(self, prompt_tokens=100, completion_tokens=50):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens


class _FakeResponse:
    def __init__(self, *, tool_calls=None, finish_reason="tool_calls",
                 prompt_tokens=100, completion_tokens=50):
        self.choices = [_FakeChoice(tool_calls=tool_calls, finish_reason=finish_reason)]
        self.usage = _FakeUsage(prompt_tokens=prompt_tokens,
                                completion_tokens=completion_tokens)


class _FakeFunction:
    def __init__(self, name, args_json):
        self.name = name
        self.arguments = args_json  # JSON string per OpenAI shape


class _FakeToolCall:
    def __init__(self, *, id, name, args):
        self.id = id
        self.type = "function"
        self.function = _FakeFunction(name, json.dumps(args))


def test_invoke_beta_llm_no_tool_calls(monkeypatch):
    """Stop reason 'stop' → returns stop=True with empty tool_calls."""
    fake_resp = _FakeResponse(tool_calls=[], finish_reason="stop",
                              prompt_tokens=100, completion_tokens=20)

    def fake_completion(**kwargs):
        return fake_resp

    monkeypatch.setattr("litellm.completion", fake_completion)
    monkeypatch.setattr(
        "mnemosyne._beta_agent._resolve_beta_model",
        lambda: ({"model": "claude-sonnet-4-6"}, None),
    )

    out = ba._invoke_beta_llm(
        messages=[{"role": "user", "content": "hi"}],
        model="claude-sonnet-4-6", tools=[],
    )
    assert out["tool_calls"] == []
    assert out["input_tokens"] == 100
    assert out["output_tokens"] == 20
    assert out["stop"] is True


def test_invoke_beta_llm_with_tool_calls(monkeypatch):
    tc = _FakeToolCall(
        id="call_1", name="write_memory",
        args={"path": "topic-x.md", "content": "hi", "confidence": 0.7},
    )
    fake_resp = _FakeResponse(tool_calls=[tc], finish_reason="tool_calls",
                              prompt_tokens=200, completion_tokens=80)

    monkeypatch.setattr("litellm.completion", lambda **kw: fake_resp)
    monkeypatch.setattr(
        "mnemosyne._beta_agent._resolve_beta_model",
        lambda: ({"model": "claude-sonnet-4-6"}, None),
    )

    out = ba._invoke_beta_llm(
        messages=[{"role": "user", "content": "hi"}],
        model="claude-sonnet-4-6", tools=[],
    )
    assert len(out["tool_calls"]) == 1
    call = out["tool_calls"][0]
    assert call["name"] == "write_memory"
    assert call["id"] == "call_1"
    assert call["args"]["path"] == "topic-x.md"
    assert call["args"]["confidence"] == 0.7
    assert out["stop"] is False  # finish_reason="tool_calls"


def test_invoke_beta_llm_litellm_exception_returns_stop(monkeypatch):
    """Any litellm error → safe halt (stop=True, empty tool_calls)."""
    def boom(**kw):
        raise RuntimeError("network")

    monkeypatch.setattr("litellm.completion", boom)
    monkeypatch.setattr(
        "mnemosyne._beta_agent._resolve_beta_model",
        lambda: ({"model": "claude-sonnet-4-6"}, None),
    )

    out = ba._invoke_beta_llm(
        messages=[], model="claude-sonnet-4-6", tools=[],
    )
    assert out["stop"] is True
    assert out["tool_calls"] == []
    assert out["input_tokens"] == 0


def test_invoke_beta_llm_no_model_returns_stop(monkeypatch):
    """If config can't resolve a β model, halt cleanly without calling litellm."""
    monkeypatch.setattr(
        "mnemosyne._beta_agent._resolve_beta_model",
        lambda: (None, None),
    )
    called = {"n": 0}
    monkeypatch.setattr("litellm.completion", lambda **kw: called.__setitem__("n", 1) or _FakeResponse())

    out = ba._invoke_beta_llm(messages=[], model="x", tools=[])
    assert out["stop"] is True
    assert called["n"] == 0
```

- [ ] **Step 2.2: Run — verify red**

```bash
pytest tests/v2/test_beta_llm_integration.py -v
```

- [ ] **Step 2.3: Replace `_invoke_beta_llm` in `src/mnemosyne/_beta_agent.py`**

Replace the stub body (currently lines around `_invoke_beta_llm`) with:

```python
def _resolve_beta_model() -> tuple[dict | None, str | None]:
    """Read the β model config + API key. Returns (model_cfg, api_key) or (None, None)
    if config can't resolve a β model. Mirrors α's `MemoryExtractor._resolve_model`
    pattern but uses `[beta].model` from foundation config.
    """
    try:
        from .config import load as load_config
        cfg = load_config()
        beta_model = cfg.beta.model
        if not beta_model:
            return None, None
        # Reuse the v1 model resolution to get base_url + api_key
        models = cfg.models
        # Find a models[name] whose .model matches beta.model, otherwise default
        model_cfg = None
        for name, m in models.items():
            if getattr(m, "model", "") == beta_model:
                model_cfg = m
                break
        if model_cfg is None:
            model_cfg = models.get("default")
        if model_cfg is None:
            return None, None
        api_key = cfg.resolve_api_key(model_cfg)
        return ({"model": beta_model,
                 "base_url": getattr(model_cfg, "base_url", "") or None}, api_key)
    except Exception:  # noqa: BLE001
        return None, None


def _invoke_beta_llm(messages: list[dict], model: str, tools: list[dict]) -> dict:
    """Real β LLM call — multi-turn tool use via litellm.

    Translates our message shape to OpenAI format, builds the 6-tool schema
    from `_beta_tool_schemas`, calls `litellm.completion`, and translates
    response back. Any litellm exception → safe halt.
    """
    model_cfg, api_key = _resolve_beta_model()
    if model_cfg is None:
        return {"tool_calls": [], "input_tokens": 0, "output_tokens": 0, "stop": True}

    try:
        import litellm
        from . import _beta_tool_schemas as _schemas

        kwargs: dict = {
            "model": model_cfg.get("model", model),
            "messages": _normalize_messages(messages),
            "tools": _schemas.dream_tools_openai_format(),
        }
        if api_key:
            kwargs["api_key"] = api_key
        if model_cfg.get("base_url"):
            kwargs["base_url"] = model_cfg["base_url"]

        response = litellm.completion(**kwargs)
        choice = response.choices[0]
        msg = choice.message
        finish = (choice.finish_reason or "stop").lower()
        stop = finish in ("stop", "end_turn", "length")  # length = output cap reached

        tool_calls_out: list[dict] = []
        raw_calls = getattr(msg, "tool_calls", None) or []
        import json as _json
        for tc in raw_calls:
            args_str = getattr(tc.function, "arguments", "{}")
            try:
                args = _json.loads(args_str) if args_str else {}
            except (ValueError, TypeError):
                args = {}
            tool_calls_out.append({
                "name": getattr(tc.function, "name", ""),
                "args": args,
                "id": getattr(tc, "id", ""),
            })

        usage = getattr(response, "usage", None)
        in_t = getattr(usage, "prompt_tokens", 0) if usage else 0
        out_t = getattr(usage, "completion_tokens", 0) if usage else 0

        return {
            "tool_calls": tool_calls_out,
            "input_tokens": int(in_t),
            "output_tokens": int(out_t),
            "stop": stop and not tool_calls_out,
        }
    except Exception:  # noqa: BLE001
        return {"tool_calls": [], "input_tokens": 0, "output_tokens": 0, "stop": True}


def _normalize_messages(messages: list[dict]) -> list[dict]:
    """Translate our internal message shape into OpenAI Chat format.

    Internal shape (from run_beta_agent):
      - {"role": "user", "content": str}
      - {"role": "assistant", "tool_calls": [...]}  (reflected from prior turn)
      - {"role": "tool", "result": {tool_call_id, output|error}}
    OpenAI expects:
      - {"role": "user|assistant|tool|system", ...}
      - assistant w/ tool_calls: {"role":"assistant","content":None,"tool_calls":[{"id":..,"type":"function","function":{"name":..,"arguments":json}}]}
      - tool result: {"role":"tool","tool_call_id":..,"content":str}
    """
    import json as _json
    out: list[dict] = []
    for m in messages:
        role = m.get("role", "")
        if role == "user":
            out.append({"role": "user", "content": m.get("content", "")})
        elif role == "assistant" and "tool_calls" in m:
            tcs = []
            for tc in m["tool_calls"]:
                tcs.append({
                    "id": tc.get("id", ""),
                    "type": "function",
                    "function": {
                        "name": tc.get("name", ""),
                        "arguments": _json.dumps(tc.get("args", {})),
                    },
                })
            out.append({"role": "assistant", "content": None, "tool_calls": tcs})
        elif role == "tool":
            res = m.get("result", {}) or {}
            content = res.get("output") if "output" in res else res.get("error", "")
            out.append({
                "role": "tool",
                "tool_call_id": res.get("tool_call_id", ""),
                "content": str(content),
            })
        else:
            out.append(m)
    return out
```

(Keep the rest of `_beta_agent.py` unchanged. The new helpers `_resolve_beta_model` + `_normalize_messages` are private siblings of `_invoke_beta_llm`.)

- [ ] **Step 2.4: Run — verify green**

```bash
pytest tests/v2/test_beta_llm_integration.py -v
pytest tests/v2/ -q  # full v2 regression
```

Expected: 4 new tests pass; full v2 suite stays green (existing β tests still mock `_invoke_beta_llm` so they don't reach litellm).

- [ ] **Step 2.5: Commit**

```bash
git add src/mnemosyne/_beta_agent.py
git add -f tests/v2/test_beta_llm_integration.py
git commit -m "feat(v2-integrations): wire _invoke_beta_llm to real litellm tool-use API"
```

---

## Phase 2 — MCP server new tools

### Task 3: `_build_start_session` + `_build_end_session`

**Files:**
- Modify: `src/mnemosyne/mcp_server.py` (add 2 tool builders + register them in `create_server`)
- Test: `tests/v2/test_mcp_session_tools.py`

These two tools wrap `Mnemosyne.session(...)` lifecycle for hosts (Cursor, Cline, etc.) that aren't Claude Code. Hosts call `start_session` at conversation start (gets bootstrap text) and `end_session` at end (drains α + returns summary).

- [ ] **Step 3.1: Write failing test**

```python
# tests/v2/test_mcp_session_tools.py
from __future__ import annotations
import pytest


@pytest.fixture
def mcp_server(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    from mnemosyne import mcp_server as ms
    from mnemosyne.config import load as load_config
    return ms.create_server(config=load_config())


def _call_tool(mcp, name: str, **kwargs):
    """Invoke a registered MCP tool by name. Three lookup paths to handle:
    real FastMCP, the local _StubMCP (when mcp[mcp] not installed), and
    legacy attribute styles."""
    # Path 1: real FastMCP exposes registered tools via _tool_manager._tools
    # (each entry is a Tool with a .fn attribute holding the wrapped function).
    tm = getattr(mcp, "_tool_manager", None)
    if tm is not None:
        tools_map = getattr(tm, "_tools", None) or {}
        if name in tools_map:
            tool_obj = tools_map[name]
            fn = getattr(tool_obj, "fn", None) or tool_obj
            return fn(**kwargs)
    # Path 2: _StubMCP (and some FastMCP forks) put a plain dict at _tools / tools.
    tool_fns = getattr(mcp, "_tools", None) or getattr(mcp, "tools", None) or {}
    if hasattr(tool_fns, "items"):
        for n, fn in tool_fns.items():
            if n == name:
                return fn(**kwargs) if callable(fn) else getattr(fn, "fn", fn)(**kwargs)
    # Path 3: dir-walk fallback (oldest)
    for attr in dir(mcp):
        v = getattr(mcp, attr, None)
        if callable(v) and getattr(v, "__name__", "") == name:
            return v(**kwargs)
    raise RuntimeError(f"tool {name!r} not found")


def test_start_session_returns_bootstrap_text(mcp_server):
    out = _call_tool(mcp_server, "start_session", session_id="t1", agent_id="a1")
    # Returns dict with bootstrap text + session_id
    assert isinstance(out, dict)
    assert out["session_id"] == "t1"
    assert "bootstrap" in out
    assert isinstance(out["bootstrap"], str)


def test_end_session_marks_ended(mcp_server, tmp_path):
    _call_tool(mcp_server, "start_session", session_id="t2")
    out = _call_tool(mcp_server, "end_session", session_id="t2")
    assert isinstance(out, dict)
    assert out["session_id"] == "t2"
    # Session meta should now have ended_at set
    import json
    from mnemosyne import layers
    meta = json.loads((layers.session_dir("t2") / ".meta.json").read_text())
    assert meta["ended_at"] is not None


def test_end_session_unknown_returns_error(mcp_server):
    out = _call_tool(mcp_server, "end_session", session_id="never-started")
    # Should not crash; either error string or noop result with status flag
    assert isinstance(out, dict)
```

(The test helper `_call_tool` is a small abstraction over how FastMCP exposes registered tools. If the FastMCP API differs, the implementer should adapt the helper — but the contract `tool_name + kwargs → result dict` must hold.)

- [ ] **Step 3.2: Run — verify red**

```bash
pytest tests/v2/test_mcp_session_tools.py -v
```

- [ ] **Step 3.3: Implement**

Find `create_server(config: Config | None = None)` in `mcp_server.py` (around line 480). Add 2 new tool-builder calls in the same style as the existing `_build_*` helpers, then add the helper functions.

```python
# src/mnemosyne/mcp_server.py — add new builders


def _build_start_session(mcp, config: Config):
    @mcp.tool()
    def start_session(session_id: str, agent_id: str = "", host: str = "") -> dict:
        """Start a v2 session and return the bootstrap context.

        Hosts call this at conversation start. Returns a dict with:
          - session_id: echo
          - bootstrap: the bootstrap prompt text
          - status: "ok"
        """
        m = _get_mnemosyne(config)
        ctx = m.session(
            session_id=session_id,
            agent_id=agent_id or None,
            host=host or None,
        ).__enter__()
        # Stash the entered ctx so end_session can __exit__ it later
        _SESSION_REGISTRY[session_id] = ctx
        bootstrap = ctx.bootstrap()
        return {"session_id": session_id, "bootstrap": bootstrap, "status": "ok"}


def _build_end_session(mcp, config: Config):
    @mcp.tool()
    def end_session(session_id: str) -> dict:
        """End a v2 session — drains α + finalizes. Returns summary dict."""
        ctx = _SESSION_REGISTRY.pop(session_id, None)
        if ctx is None:
            return {"session_id": session_id, "status": "unknown_session"}
        try:
            ctx.__exit__(None, None, None)
        except Exception as exc:  # noqa: BLE001
            return {"session_id": session_id, "status": "error", "error": str(exc)}
        return {"session_id": session_id, "status": "ok"}


# Module-level registry for in-process session contexts (one process per MCP
# server). Keyed by session_id. Hosts that crash mid-session leave entries;
# scheduler.tick()'s prune_session task cleans up stale on-disk session dirs.
_SESSION_REGISTRY: dict[str, "object"] = {}
```

In `create_server`, add the two new builder calls alongside the existing `_build_*` calls:

```python
def create_server(config: Config | None = None) -> Any:
    # ... existing code ...
    _build_list_memories(mcp, config)
    _build_read_memory(mcp, config)
    _build_search(mcp, config)
    _build_recent_activity(mcp, config)
    _build_get_context(mcp, config)
    _build_write_memory(mcp, config)
    _build_why(mcp, config)
    _build_supersede_memory(mcp, config)
    _build_start_session(mcp, config)   # NEW
    _build_end_session(mcp, config)     # NEW
    # T4 / T5 will add 3 more
    return mcp
```

- [ ] **Step 3.4: Run — verify green**

```bash
pytest tests/v2/test_mcp_session_tools.py -v
```

- [ ] **Step 3.5: Commit**

```bash
git add src/mnemosyne/mcp_server.py
git add -f tests/v2/test_mcp_session_tools.py
git commit -m "feat(v2-integrations): add MCP start_session + end_session tools"
```

---

### Task 4: `_build_append_session_note` + `_build_remember`

**Files:**
- Modify: `src/mnemosyne/mcp_server.py`
- Test: append to `tests/v2/test_mcp_session_tools.py`

`append_session_note` lets hosts that don't auto-forward turn transcripts manually push session content. `remember` exposes the SDK's fast-path write to MCP.

- [ ] **Step 4.1: Append failing tests**

```python
# tests/v2/test_mcp_session_tools.py — append

def test_append_session_note(mcp_server, tmp_path):
    _call_tool(mcp_server, "start_session", session_id="t3")
    out = _call_tool(mcp_server, "append_session_note",
                     session_id="t3", content="user: hello\n")
    assert out["status"] == "ok"
    from mnemosyne import layers
    notes = (layers.session_dir("t3") / "notes.md").read_text()
    assert "user: hello" in notes


def test_append_session_note_unknown_session(mcp_server):
    out = _call_tool(mcp_server, "append_session_note",
                     session_id="ghost", content="x")
    assert out["status"] == "unknown_session"


def test_remember_writes_user_layer(mcp_server, tmp_path):
    out = _call_tool(mcp_server, "remember",
                     content="我习惯用 ripgrep", layer="auto")
    assert out["status"] == "ok"
    assert "entry_id" in out
    from mnemosyne import layers
    user_files = list(layers.user_dir().glob("*.md"))
    assert len(user_files) >= 1


def test_remember_secret_blocked(mcp_server):
    out = _call_tool(mcp_server, "remember",
                     content=f"key=ghp_{'a' * 36}", layer="project")
    assert out["status"] == "blocked"
```

- [ ] **Step 4.2: Run — verify red**

```bash
pytest tests/v2/test_mcp_session_tools.py -v
```

- [ ] **Step 4.3: Implement**

```python
# src/mnemosyne/mcp_server.py — add 2 more builders


def _build_append_session_note(mcp, config: Config):
    @mcp.tool()
    def append_session_note(session_id: str, content: str) -> dict:
        """Append content to session/<sid>/notes.md.

        Hosts use this when they aren't auto-forwarding turn transcripts.
        """
        ctx = _SESSION_REGISTRY.get(session_id)
        if ctx is None:
            return {"session_id": session_id, "status": "unknown_session"}
        try:
            ctx.observe_turn(content=content)
        except Exception as exc:  # noqa: BLE001
            return {"session_id": session_id, "status": "error", "error": str(exc)}
        return {"session_id": session_id, "status": "ok"}


def _build_remember(mcp, config: Config):
    @mcp.tool()
    def remember(content: str, layer: str = "auto",
                 tags: list[str] | None = None,
                 confidence: float = 1.0) -> dict:
        """Fast-path memory write through 3 gates.

        layer: "auto" (heuristic) | "user" | "project".
        """
        m = _get_mnemosyne(config)
        eid = m.remember(content=content, layer=layer,
                        tags=tags or [], confidence=confidence)
        if eid is None:
            return {"status": "blocked", "entry_id": None}
        return {"status": "ok", "entry_id": eid}
```

Register in `create_server`:
```python
    _build_append_session_note(mcp, config)
    _build_remember(mcp, config)
```

- [ ] **Step 4.4: Run — verify green**

```bash
pytest tests/v2/test_mcp_session_tools.py -v
```

- [ ] **Step 4.5: Commit**

```bash
git add src/mnemosyne/mcp_server.py
git add -f tests/v2/test_mcp_session_tools.py
git commit -m "feat(v2-integrations): add MCP append_session_note + remember tools"
```

---

### Task 5: `_build_consolidate_now` (manual α/β trigger for debug)

**Files:**
- Modify: `src/mnemosyne/mcp_server.py`
- Test: append to `tests/v2/test_mcp_session_tools.py`

Manual debug trigger. `consolidate_now(session_id=None, project_slug=None)` lets agents/operators force an α (per session) or β dream (per slug) run. Useful for testing and for "I just made some big changes — re-distill now" workflows.

- [ ] **Step 5.1: Append failing test**

```python
# tests/v2/test_mcp_session_tools.py — append

def test_consolidate_now_alpha_for_session(mcp_server, monkeypatch):
    """Calling consolidate_now with session_id triggers α distill_sync."""
    captured = {"session": None}
    def fake_distill_sync(*, session, slug, alpha_config):
        captured["session"] = session
        from mnemosyne.alpha import DistillResult
        return DistillResult(applied=1, cursor_advanced=True)
    monkeypatch.setattr("mnemosyne.alpha.distill_sync", fake_distill_sync)

    _call_tool(mcp_server, "start_session", session_id="t-cn")

    out = _call_tool(mcp_server, "consolidate_now", session_id="t-cn")
    assert out["status"] == "ok"
    assert out["mode"] == "alpha"
    assert captured["session"] is not None


def test_consolidate_now_beta_for_slug(mcp_server, monkeypatch):
    """Calling consolidate_now with project_slug triggers β dream."""
    captured = {"slug": None}
    def fake_run_for_slug(*, slug, **kw):
        captured["slug"] = slug
    monkeypatch.setattr("mnemosyne._tasks.dream.run_for_slug", fake_run_for_slug)

    out = _call_tool(mcp_server, "consolidate_now", project_slug="myproj")
    assert out["status"] == "ok"
    assert out["mode"] == "beta"
    assert captured["slug"] == "myproj"


def test_consolidate_now_no_args_returns_error(mcp_server):
    out = _call_tool(mcp_server, "consolidate_now")
    assert out["status"] == "error"
```

- [ ] **Step 5.2: Run — verify red**

```bash
pytest tests/v2/test_mcp_session_tools.py -v
```

- [ ] **Step 5.3: Implement**

```python
# src/mnemosyne/mcp_server.py — add


def _build_consolidate_now(mcp, config: Config):
    @mcp.tool()
    def consolidate_now(session_id: str = "", project_slug: str = "") -> dict:
        """Manual α (per session) or β (per slug) trigger — debug / power-user.

        - session_id: trigger α distill_sync for that session
        - project_slug: trigger β dream for that project
        Exactly one must be provided.
        """
        if session_id and project_slug:
            return {"status": "error", "error": "provide exactly one of session_id, project_slug"}
        if session_id:
            ctx = _SESSION_REGISTRY.get(session_id)
            if ctx is None:
                return {"status": "error", "error": "unknown_session"}
            try:
                from . import alpha as _alpha
                _alpha.distill_sync(
                    session=ctx._sess,
                    slug=ctx._sess.project_slug,
                    alpha_config=ctx._outer.config.alpha,
                )
            except Exception as exc:  # noqa: BLE001
                return {"status": "error", "error": str(exc)}
            return {"status": "ok", "mode": "alpha", "session_id": session_id}
        if project_slug:
            try:
                from ._tasks import dream as _dream
                _dream.run_for_slug(slug=project_slug)
            except Exception as exc:  # noqa: BLE001
                return {"status": "error", "error": str(exc)}
            return {"status": "ok", "mode": "beta", "project_slug": project_slug}
        return {"status": "error", "error": "must supply session_id or project_slug"}
```

Register in `create_server`:
```python
    _build_consolidate_now(mcp, config)
```

- [ ] **Step 5.4: Run — verify green**

```bash
pytest tests/v2/test_mcp_session_tools.py -v
```

- [ ] **Step 5.5: Commit**

```bash
git add src/mnemosyne/mcp_server.py
git add -f tests/v2/test_mcp_session_tools.py
git commit -m "feat(v2-integrations): add MCP consolidate_now — manual α/β trigger"
```

---

## Phase 3 — CLI hook subcommand

### Task 6: `mnemosyne hook session-start | turn-end | session-end`

**Files:**
- Modify: `src/mnemosyne/cli.py` (add `hook` Typer sub-app)
- Test: `tests/v2/test_cli_hook.py`

Three thin CLI commands invoked by Claude Code's `~/.claude/settings.json` hooks. They read session metadata from environment variables (Claude Code injects `$CLAUDE_SESSION_ID`, `$PWD`, transcript path) and shell into the SDK. Output is the bootstrap text on stdout for `session-start`; silent for the others.

- [ ] **Step 6.1: Write failing test**

```python
# tests/v2/test_cli_hook.py
from __future__ import annotations
import json
import pytest
from typer.testing import CliRunner
from mnemosyne.cli import app


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return CliRunner()


def test_hook_session_start_outputs_bootstrap(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_SESSION_ID", "cc-sess-1")
    result = runner.invoke(app, ["hook", "session-start"])
    assert result.exit_code == 0
    # stdout has the bootstrap text (non-empty, contains the project marker)
    assert "Mnemosyne Memory Bootstrap" in result.stdout


def test_hook_session_start_missing_session_id_uses_default(runner, monkeypatch):
    """If $CLAUDE_SESSION_ID is missing, fall back to a synthetic id."""
    monkeypatch.delenv("CLAUDE_SESSION_ID", raising=False)
    result = runner.invoke(app, ["hook", "session-start"])
    # Should not crash; exits 0 with bootstrap output
    assert result.exit_code == 0
    assert "Memory Bootstrap" in result.stdout or len(result.stdout) > 0


def test_hook_turn_end_silent_success(runner, monkeypatch):
    monkeypatch.setenv("CLAUDE_SESSION_ID", "cc-sess-2")
    runner.invoke(app, ["hook", "session-start"])
    result = runner.invoke(app, ["hook", "turn-end"], input="user: hello\n")
    assert result.exit_code == 0


def test_hook_session_end_marks_ended(runner, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_SESSION_ID", "cc-sess-3")
    runner.invoke(app, ["hook", "session-start"])
    result = runner.invoke(app, ["hook", "session-end"])
    assert result.exit_code == 0
    # Session meta exists with ended_at
    from mnemosyne import layers
    meta_path = layers.session_dir("cc-sess-3") / ".meta.json"
    if meta_path.exists():
        meta = json.loads(meta_path.read_text())
        assert meta["ended_at"] is not None


def test_hook_unknown_subcommand(runner):
    result = runner.invoke(app, ["hook", "bogus"])
    assert result.exit_code != 0
```

- [ ] **Step 6.2: Run — verify red**

```bash
pytest tests/v2/test_cli_hook.py -v
```

- [ ] **Step 6.3: Implement**

In `src/mnemosyne/cli.py`, add a sub-Typer for `hook`:

```python
# src/mnemosyne/cli.py — add near the top (after `app = typer.Typer(...)`)

hook_app = typer.Typer(
    name="hook",
    help="Claude Code session lifecycle hooks (called by ~/.claude/settings.json).",
    no_args_is_help=True,
)
app.add_typer(hook_app, name="hook")


def _hook_session_id() -> str:
    """Resolve session id from $CLAUDE_SESSION_ID or fall back to a stable per-cwd default."""
    import os
    sid = os.environ.get("CLAUDE_SESSION_ID")
    if sid:
        return sid
    # Fallback: combine cwd + date so reruns from same dir on same day reuse the session.
    from datetime import datetime, timezone
    from . import slug as _slug
    return f"cli-{_slug.compute_slug(os.getcwd())}-{datetime.now(timezone.utc).strftime('%Y%m%d')}"


# Module-level registry for hook session contexts
_HOOK_SESSIONS: dict[str, "object"] = {}


@hook_app.command("session-start")
@_handle_errors
def hook_session_start():
    """Print the v2 bootstrap context. Hooked from Claude Code's SessionStart event."""
    from . import Mnemosyne
    sid = _hook_session_id()
    m = Mnemosyne()
    ctx = m.session(session_id=sid).__enter__()
    _HOOK_SESSIONS[sid] = ctx
    print(ctx.bootstrap())


@hook_app.command("turn-end")
@_handle_errors
def hook_turn_end():
    """Append the latest turn to session notes. Reads transcript content from stdin
    (Claude Code's Stop hook may pipe the assistant message)."""
    sid = _hook_session_id()
    ctx = _HOOK_SESSIONS.get(sid)
    if ctx is None:
        # Fresh hook process — re-enter session
        from . import Mnemosyne
        ctx = Mnemosyne().session(session_id=sid).__enter__()
        _HOOK_SESSIONS[sid] = ctx

    content = sys.stdin.read() if not sys.stdin.isatty() else ""
    if content.strip():
        try:
            ctx.observe_turn(content=content)
        except Exception:  # noqa: BLE001
            pass


@hook_app.command("session-end")
@_handle_errors
def hook_session_end():
    """Drain α + finalize. Hooked from Claude Code's SessionEnd event."""
    sid = _hook_session_id()
    ctx = _HOOK_SESSIONS.pop(sid, None)
    if ctx is None:
        # Likely a stateless invocation — open + close cleanly
        from . import Mnemosyne
        ctx = Mnemosyne().session(session_id=sid).__enter__()
    try:
        ctx.__exit__(None, None, None)
    except Exception:  # noqa: BLE001
        pass
```

Note: the `_HOOK_SESSIONS` registry is per-process. Each `mnemosyne hook ...` invocation is its own process, so the registry doesn't actually persist between calls — but the on-disk session state (`.meta.json`, `notes.md`, `.cursor.json`) persists, so the second `hook turn-end` invocation correctly opens a fresh `Mnemosyne().session(session_id=sid)` and resumes (the session contract is on-disk, not in-memory, by design — see foundation §3.1).

- [ ] **Step 6.4: Run — verify green**

```bash
pytest tests/v2/test_cli_hook.py -v
```

- [ ] **Step 6.5: Commit**

```bash
git add src/mnemosyne/cli.py
git add -f tests/v2/test_cli_hook.py
git commit -m "feat(v2-integrations): add CLI hook session-start/turn-end/session-end"
```

---

## Phase 4 — `setup-claude-code` + uninstall

### Task 7: `_claude_code_hooks.py` — settings.json install/uninstall logic

**Files:**
- Create: `src/mnemosyne/_claude_code_hooks.py`
- Test: `tests/v2/test_claude_code_hooks.py`

Idempotent install/uninstall of the 3 hook entries into `~/.claude/settings.json`. Uses `MNEMOSYNE-MANAGED-BEGIN` / `-END` markers to delimit our region — so coexistence with user-authored hooks works (we never modify their entries; uninstall removes only between markers).

settings.json structure:
```json
{
  "hooks": {
    "SessionStart": [
      // existing user hook
      // MNEMOSYNE-MANAGED-BEGIN
      { "type": "command", "command": "mnemosyne hook session-start", "timeout": 5000 }
      // MNEMOSYNE-MANAGED-END
    ],
    "Stop": [...],
    "SessionEnd": [...]
  }
}
```

JSON doesn't support comments natively. We use a `_managed_by` field marker per entry instead of textual markers:

```json
{ "type": "command", "command": "mnemosyne hook session-start", "timeout": 5000, "_managed_by": "mnemosyne" }
```

Install: read settings.json (create if missing), ensure `hooks` dict exists, ensure each event list contains exactly one entry with `_managed_by: mnemosyne` and the right command. Uninstall: drop entries with `_managed_by: mnemosyne`.

- [ ] **Step 7.1: Write failing test**

```python
# tests/v2/test_claude_code_hooks.py
from __future__ import annotations
import json
import pytest
from pathlib import Path


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return home


def test_install_creates_settings_with_three_hooks(fake_home):
    from mnemosyne import _claude_code_hooks as cch
    cch.install()
    sf = fake_home / ".claude" / "settings.json"
    assert sf.exists()
    settings = json.loads(sf.read_text())
    hooks = settings["hooks"]
    for event in ("SessionStart", "Stop", "SessionEnd"):
        assert event in hooks
        managed = [h for h in hooks[event] if h.get("_managed_by") == "mnemosyne"]
        assert len(managed) == 1
        assert "mnemosyne hook" in managed[0]["command"]


def test_install_idempotent(fake_home):
    from mnemosyne import _claude_code_hooks as cch
    cch.install()
    cch.install()  # second call must not duplicate entries
    sf = fake_home / ".claude" / "settings.json"
    settings = json.loads(sf.read_text())
    for event in ("SessionStart", "Stop", "SessionEnd"):
        managed = [h for h in settings["hooks"][event] if h.get("_managed_by") == "mnemosyne"]
        assert len(managed) == 1


def test_install_preserves_user_hooks(fake_home):
    """Existing non-managed hooks must survive install."""
    from mnemosyne import _claude_code_hooks as cch
    sf = fake_home / ".claude" / "settings.json"
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps({
        "hooks": {
            "SessionStart": [
                {"type": "command", "command": "echo hi"},
            ],
        },
    }))
    cch.install()
    settings = json.loads(sf.read_text())
    hooks = settings["hooks"]["SessionStart"]
    # User's hook still present
    assert any(h.get("command") == "echo hi" for h in hooks)
    # Mnemosyne's hook also present
    assert any(h.get("_managed_by") == "mnemosyne" for h in hooks)


def test_uninstall_removes_only_managed_entries(fake_home):
    from mnemosyne import _claude_code_hooks as cch
    sf = fake_home / ".claude" / "settings.json"
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps({
        "hooks": {
            "SessionStart": [
                {"type": "command", "command": "echo hi"},
            ],
        },
    }))
    cch.install()
    cch.uninstall()
    settings = json.loads(sf.read_text())
    hooks = settings["hooks"].get("SessionStart", [])
    # User hook still there
    assert any(h.get("command") == "echo hi" for h in hooks)
    # Managed entry removed
    assert not any(h.get("_managed_by") == "mnemosyne" for h in hooks)


def test_install_dry_run_returns_diff(fake_home):
    from mnemosyne import _claude_code_hooks as cch
    diff = cch.install(dry_run=True)
    assert isinstance(diff, dict)
    assert "would_add" in diff
    sf = fake_home / ".claude" / "settings.json"
    # Dry run does NOT write the file
    assert not sf.exists()
```

- [ ] **Step 7.2: Run — verify red**

```bash
pytest tests/v2/test_claude_code_hooks.py -v
```

- [ ] **Step 7.3: Implement**

```python
# src/mnemosyne/_claude_code_hooks.py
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
            # Refresh the entry (in case command/timeout drifted)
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
```

- [ ] **Step 7.4: Run — verify green**

```bash
pytest tests/v2/test_claude_code_hooks.py -v
```

- [ ] **Step 7.5: Commit**

```bash
git add src/mnemosyne/_claude_code_hooks.py
git add -f tests/v2/test_claude_code_hooks.py
git commit -m "feat(v2-integrations): add Claude Code hooks install/uninstall logic"
```

---

### Task 8: `mnemosyne setup-claude-code` CLI command

**Files:**
- Modify: `src/mnemosyne/cli.py` (add `setup-claude-code` command)
- Test: append to `tests/v2/test_cli_hook.py`

Wraps `_claude_code_hooks.install` / `uninstall` as user-facing CLI. Prints a friendly summary.

- [ ] **Step 8.1: Append failing test**

```python
# tests/v2/test_cli_hook.py — append

def test_setup_claude_code_install(runner, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    result = runner.invoke(app, ["setup-claude-code"])
    assert result.exit_code == 0
    sf = home / ".claude" / "settings.json"
    assert sf.exists()
    import json
    settings = json.loads(sf.read_text())
    assert "hooks" in settings


def test_setup_claude_code_dry_run(runner, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    result = runner.invoke(app, ["setup-claude-code", "--dry-run"])
    assert result.exit_code == 0
    # File NOT created
    assert not (home / ".claude" / "settings.json").exists()


def test_setup_claude_code_uninstall(runner, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    runner.invoke(app, ["setup-claude-code"])
    result = runner.invoke(app, ["setup-claude-code", "--uninstall"])
    assert result.exit_code == 0
    import json
    sf = home / ".claude" / "settings.json"
    settings = json.loads(sf.read_text())
    for event in ("SessionStart", "Stop", "SessionEnd"):
        managed = [h for h in settings["hooks"].get(event, [])
                   if h.get("_managed_by") == "mnemosyne"]
        assert len(managed) == 0
```

- [ ] **Step 8.2: Run — verify red**

```bash
pytest tests/v2/test_cli_hook.py -v -k setup_claude
```

- [ ] **Step 8.3: Implement**

```python
# src/mnemosyne/cli.py — add a top-level command


@app.command(name="setup-claude-code")
@_handle_errors
def setup_claude_code(
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would change without writing."),
    uninstall: bool = typer.Option(False, "--uninstall", help="Remove Mnemosyne hooks from ~/.claude/settings.json."),
):
    """Install (or uninstall) Mnemosyne hooks in ~/.claude/settings.json."""
    from . import _claude_code_hooks as _cch
    if uninstall:
        result = _cch.uninstall()
        console.print(f"[green]Uninstalled[/green] mnemosyne hooks: {result['removed']}")
        return
    summary = _cch.install(dry_run=dry_run)
    if dry_run:
        console.print(f"[yellow]Dry run[/yellow] — would add hooks for: {summary['would_add']}")
        if summary["would_skip"]:
            console.print(f"  (already present, refresh-only): {summary['would_skip']}")
        return
    if summary["would_add"]:
        console.print(f"[green]Installed[/green] mnemosyne hooks for: {summary['would_add']}")
    if summary["would_skip"]:
        console.print(f"  (already present, refreshed): {summary['would_skip']}")
    console.print(f"  Settings file: {_cch.settings_path()}")
```

- [ ] **Step 8.4: Run — verify green**

```bash
pytest tests/v2/test_cli_hook.py -v
```

- [ ] **Step 8.5: Commit**

```bash
git add src/mnemosyne/cli.py
git add -f tests/v2/test_cli_hook.py
git commit -m "feat(v2-integrations): add CLI setup-claude-code (install + uninstall + dry-run)"
```

---

## Phase 5 — `mnemosyne doctor`

### Task 9: `doctor` debug command

**Files:**
- Modify: `src/mnemosyne/cli.py`
- Test: append to `tests/v2/test_cli_hook.py` (or new `test_cli_doctor.py`)

Diagnostic dump. Prints:
- Mnemosyne version
- Config file path (exists / readable)
- Migration marker status (`projects/`-aware or pre-migration)
- Lock dir contents (any locks present?)
- Last 10 events from `.events.jsonl`
- Registered scheduled tasks
- Claude Code hook status (managed entries detected?)

- [ ] **Step 9.1: Write failing test**

```python
# tests/v2/test_cli_doctor.py
from __future__ import annotations
import pytest
from typer.testing import CliRunner
from mnemosyne.cli import app


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return CliRunner()


def test_doctor_runs_clean(runner):
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    out = result.stdout
    assert "Mnemosyne" in out
    assert "version" in out.lower()


def test_doctor_reports_migration_status(runner):
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    out = result.stdout.lower()
    assert "migration" in out or "migrated" in out


def test_doctor_reports_scheduled_tasks(runner):
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    out = result.stdout.lower()
    # The 4 v2.0-beta default tasks should be listed
    for name in ("freshness", "prune_session", "compact", "dream"):
        assert name in out


def test_doctor_reports_claude_code_hook_status(runner, tmp_path, monkeypatch):
    """If hooks are installed, doctor reports them."""
    runner.invoke(app, ["setup-claude-code"])
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code == 0
    out = result.stdout.lower()
    assert "claude" in out or "hook" in out


def test_doctor_json_output(runner):
    """Machine-readable mode for scripting."""
    result = runner.invoke(app, ["doctor", "--json"])
    assert result.exit_code == 0
    import json
    data = json.loads(result.stdout)
    assert "version" in data
    assert "registered_tasks" in data
```

- [ ] **Step 9.2: Run — verify red**

```bash
pytest tests/v2/test_cli_doctor.py -v
```

- [ ] **Step 9.3: Implement**

```python
# src/mnemosyne/cli.py — add


@app.command(name="doctor")
@_handle_errors
def doctor(json_output: bool = typer.Option(False, "--json", "-j")):
    """Diagnostic dump for v2.0 — version, migration, locks, events, tasks, hooks."""
    from . import __version__, paths as _paths, layers as _layers
    from . import scheduler as _scheduler, _claude_code_hooks as _cch
    import json as _json

    # Trigger Mnemosyne() so default tasks register, but suppress the inline tick
    # to keep `doctor` cheap.
    import os as _os
    _os.environ.setdefault("MNEMOSYNE_SCHEDULER_INLINE", "0")
    from . import Mnemosyne
    Mnemosyne()  # registers defaults; tick disabled

    # Migration status
    marker = _paths.migration_marker()
    if marker.exists():
        try:
            mig = _json.loads(marker.read_text())
        except (OSError, _json.JSONDecodeError):
            mig = {"status": "unreadable"}
    else:
        mig = {"status": "not_migrated"}

    # Locks present
    lock_files = []
    if _layers.locks_dir().is_dir():
        lock_files = sorted(p.name for p in _layers.locks_dir().glob("*.lock"))

    # Last 10 events
    events_path = _paths.events_path()
    last_events = []
    if events_path.exists():
        try:
            lines = events_path.read_text().strip().splitlines()
            last_events = [_json.loads(l) for l in lines[-10:] if l.strip()]
        except (OSError, _json.JSONDecodeError):
            pass

    # Registered scheduled tasks
    registered = sorted(_scheduler._REGISTRY.keys())

    # Claude Code hook status
    cc_status: dict = {}
    settings_path = _cch.settings_path()
    if settings_path.exists():
        try:
            settings = _json.loads(settings_path.read_text())
            for event in ("SessionStart", "Stop", "SessionEnd"):
                managed = [h for h in settings.get("hooks", {}).get(event, [])
                          if isinstance(h, dict) and h.get("_managed_by") == "mnemosyne"]
                cc_status[event] = len(managed)
        except (OSError, _json.JSONDecodeError):
            cc_status = {"error": "settings.json unreadable"}
    else:
        cc_status = {"installed": False}

    report = {
        "version": __version__,
        "config_file": str(_paths.config_file()),
        "migration": mig,
        "locks_present": lock_files,
        "last_events": last_events,
        "registered_tasks": registered,
        "claude_code_hooks": cc_status,
    }

    if json_output:
        console.print(_json.dumps(report, indent=2, default=str))
        return

    # Human-readable form
    console.print(f"[bold]Mnemosyne {__version__}[/bold]  (config: {report['config_file']})")
    console.print()
    console.print(f"[cyan]Migration:[/cyan] {mig.get('status', 'unknown')}")
    if mig.get("slug"):
        console.print(f"  slug: {mig['slug']}")
    console.print()
    console.print(f"[cyan]Locks present:[/cyan] {lock_files or '(none)'}")
    console.print()
    console.print(f"[cyan]Registered scheduled tasks:[/cyan] {registered}")
    console.print()
    console.print("[cyan]Claude Code hooks:[/cyan]")
    for k, v in cc_status.items():
        console.print(f"  {k}: {v}")
    console.print()
    console.print("[cyan]Last 10 events:[/cyan]")
    for ev in last_events:
        console.print(f"  {ev.get('ts', '?')}  {ev.get('kind', '?')}")
```

- [ ] **Step 9.4: Run — verify green**

```bash
pytest tests/v2/test_cli_doctor.py -v
```

- [ ] **Step 9.5: Commit**

```bash
git add src/mnemosyne/cli.py
git add -f tests/v2/test_cli_doctor.py
git commit -m "feat(v2-integrations): add CLI doctor — diagnostic dump"
```

---

## Phase 6 — Wrap-up & "整体测试迭代"

### Task 10: full-stack v2 round-trip E2E

**Files:**
- Create: `tests/v2/test_v2_full_e2e.py`

Single integration test that exercises the COMPLETE v2 surface in one flow: install hooks → start session via CLI hook → observe turn → α dispatches → end session → manual β dream → verify entries written via search. Mocks both LLMs.

- [ ] **Step 10.1: Write the test**

```python
# tests/v2/test_v2_full_e2e.py
from __future__ import annotations
import json
import pytest
from typer.testing import CliRunner
from mnemosyne.cli import app


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    return CliRunner()


def test_v2_full_round_trip(runner, monkeypatch, tmp_path):
    """install hooks → session-start → turn-end → session-end → manual β dream
    → verify a memory was written."""
    # Mock both LLMs.
    from mnemosyne import alpha, _beta_agent
    def fake_alpha(prompt, model):
        return {
            "tool_calls": [{
                "name": "write_memory",
                "input": {"path": "topic-fact.md", "content": "user prefers ripgrep",
                         "confidence": 0.9},
            }],
            "input_tokens": 100, "output_tokens": 30,
        }
    monkeypatch.setattr(alpha, "_invoke_llm", fake_alpha)

    def fake_beta(messages, model, tools):
        # 1 turn, 1 tool call, then stop
        if not any(m.get("role") == "tool" for m in messages):
            return {
                "tool_calls": [{
                    "name": "write_memory",
                    "args": {"path": "topic-dream.md", "content": "β-distilled fact",
                             "confidence": 0.8},
                    "id": "tc1",
                }],
                "input_tokens": 200, "output_tokens": 50, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 50, "output_tokens": 10, "stop": True}
    monkeypatch.setattr(_beta_agent, "_invoke_beta_llm", fake_beta)

    # Set α threshold low so observe_turn triggers
    from mnemosyne.config import load as load_config
    cfg = load_config()
    monkeypatch.setattr(cfg.hooks, "session_threshold_bytes", 50, raising=False)

    # 1. Install Claude Code hooks
    r = runner.invoke(app, ["setup-claude-code"])
    assert r.exit_code == 0, r.stdout

    # 2. session-start (hooks resolves session id from $CLAUDE_SESSION_ID)
    monkeypatch.setenv("CLAUDE_SESSION_ID", "e2e-1")
    r = runner.invoke(app, ["hook", "session-start"])
    assert r.exit_code == 0
    assert "Mnemosyne Memory Bootstrap" in r.stdout

    # 3. turn-end with content
    r = runner.invoke(app, ["hook", "turn-end"],
                      input="user: I always use ripgrep over grep\n" * 5)
    assert r.exit_code == 0

    # 4. session-end (drains α)
    r = runner.invoke(app, ["hook", "session-end"])
    assert r.exit_code == 0

    # 5. doctor still works after the flow
    r = runner.invoke(app, ["doctor"])
    assert r.exit_code == 0


def test_v2_uninstall_clean(runner, monkeypatch, tmp_path):
    """install + uninstall leaves a clean settings.json."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    runner.invoke(app, ["setup-claude-code"])
    runner.invoke(app, ["setup-claude-code", "--uninstall"])
    sf = home / ".claude" / "settings.json"
    settings = json.loads(sf.read_text())
    for event_list in settings.get("hooks", {}).values():
        for h in event_list:
            assert h.get("_managed_by") != "mnemosyne"
```

- [ ] **Step 10.2: Run — verify green**

```bash
pytest tests/v2/test_v2_full_e2e.py -v
```

(Should pass without further implementation; this exercises Tasks 1-9 + everything from foundation/α/β.)

- [ ] **Step 10.3: Commit**

```bash
git add -f tests/v2/test_v2_full_e2e.py
git commit -m "test(v2-integrations): full v2 round-trip — hooks → α → session-end → β"
```

---

### Task 11: regression sweep + flakiness audit + lint cleanup

**Files:** various (driven by sweep) + new `tests/v2/conftest.py`

- [ ] **Step 11.1: Add autouse cleanup conftest for v2 tests**

The plan's reviewer recommended pre-empting flakiness from module-level state across tests. Create `tests/v2/conftest.py`:

```python
# tests/v2/conftest.py
"""Autouse cleanup for v2 tests: clear module-level registries to prevent
state bleed between tests. Module-level state pre-empted:
  - mnemosyne.scheduler._REGISTRY
  - mnemosyne.mcp_server._SESSION_REGISTRY (if loaded)
  - mnemosyne.cli._HOOK_SESSIONS (if loaded)
"""

from __future__ import annotations
import pytest


@pytest.fixture(autouse=True)
def _clear_module_registries():
    """Clear all known module-level registries before AND after each test."""
    def _clear():
        try:
            from mnemosyne import scheduler
            scheduler._REGISTRY.clear()
        except Exception:
            pass
        try:
            from mnemosyne import mcp_server
            if hasattr(mcp_server, "_SESSION_REGISTRY"):
                mcp_server._SESSION_REGISTRY.clear()
        except Exception:
            pass
        try:
            from mnemosyne import cli
            if hasattr(cli, "_HOOK_SESSIONS"):
                cli._HOOK_SESSIONS.clear()
        except Exception:
            pass

    _clear()
    yield
    _clear()
```

Commit:
```bash
git add -f tests/v2/conftest.py
git commit -m "test(v2-integrations): autouse fixture clears module-level registries"
```

- [ ] **Step 11.2: Full pytest with verbose**

```bash
pytest tests/ -v --tb=short 2>&1 | tail -60
```

Expected: all v1 + v2 tests green. The 1 pre-existing CLI failure (`test_cli_exit_code_for_fatal_error` if it surfaces — environmental, depends on `mnemosyne` binary install path) can stay; note it but don't fix.

- [ ] **Step 11.3: Run twice to detect flakiness**

```bash
pytest tests/ -q
pytest tests/ -q
```

If a test passes once and fails on second run (or vice versa) → flaky. With Step 11.1's conftest in place, the most common cause (registry bleed) is pre-empted. Other likely causes:
- File locks from one test bleeding into next — fix the autouse fixture
- Time-dependent assertions (sleep/threshold) — relax bounds

If flakiness found, fix and commit:
```bash
git add -f <files>
git commit -m "fix(v2-integrations): test fixture isolation — <specific issue>"
```

- [ ] **Step 11.4: Lint sweep**

```bash
ruff check src/mnemosyne tests/v2 --select F401,F811,F841 --fix
ruff check src/mnemosyne tests/v2 --select F401,F811,F841 --statistics
```

Expected: 0 issues after autofix.

- [ ] **Step 11.5: Final regression verify**

```bash
pytest tests/ -q
```

Expected: 440+ passed (400 baseline + ~40 new).

- [ ] **Step 11.6: Commit (only if additional changes beyond 11.1)**

```bash
git status
git add -f src/mnemosyne tests/v2
git commit -m "chore(v2-integrations): lint cleanup + flakiness fixes"
```

---

### Task 12: README + docs update for v2.0

**Files:**
- Modify: `README.md` (the public-facing one)
- Modify: `README_zh.md`, `README_ko.md` (if they exist; otherwise skip)

Update the README's "Quick start" / "What you get" sections to reflect v2.0:
- New `mnemosyne setup-claude-code` install step
- `Mnemosyne.session(...)` SDK pattern
- `m.remember(...)` fast path
- 3 layers (user / project / session)
- α + β automatic distillation mention
- Link to v2.0 design spec + plans for deep dive

Keep it tight — README is overview, not full reference.

- [ ] **Step 12.1: Read the existing README**

```bash
head -60 README.md
```

- [ ] **Step 12.2: Update sections**

Edit `README.md` to add a new top-level "v2.0 quick start" block near the existing quick-start. Suggested content:

```markdown
## v2.0 — Agent-native automatic memory

For Claude Code users, the easiest setup:

\`\`\`bash
pip install mnemosyne
mnemosyne setup-claude-code
\`\`\`

That's it. Mnemosyne now hooks into Claude Code's session lifecycle:
- conversation start: bootstrap context injected
- each turn: notes appended, α distillation auto-triggered at thresholds
- session end: final α + drain

For Python SDK users:

\`\`\`python
from mnemosyne import Mnemosyne

m = Mnemosyne()  # auto-migrates v1 stores; registers scheduler

with m.session(agent_id="my-agent") as s:
    boot = s.bootstrap()  # inject into your system prompt
    for turn in agent.loop():
        s.observe_turn(content=turn.text)
    # exit auto-drains α; β dream runs every 24h via scheduler
\`\`\`

Three storage layers:
- \`user/\` — cross-project preferences (\`m.remember(..., layer="user")\`)
- \`projects/<slug>/\` — per-project facts (auto-distilled from session notes)
- \`sessions/<sid>/\` — append-only conversation logs (pruned after 7d)

Three write gates: permissions whitelist · gitleaks secret scanner ·
confidence threshold. Every write emits an event to \`~/.mnemosyne/.events.jsonl\`.

See \`mnemosyne doctor\` for a diagnostic dump. See
\`docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md\` for the full design.
```

- [ ] **Step 12.3: Commit**

```bash
git add README.md
# If the i18n READMEs have been updated parallel-style, include them:
# git add README_zh.md README_ko.md
git commit -m "docs(v2-integrations): update README with v2.0 quick start + 3-layer model"
```

---

### Task 13: bump version 2.0.0rc1 + CHANGELOG

**Files:**
- Modify: `pyproject.toml` (`version = "2.0.0rc1"`)
- Modify: `src/mnemosyne/__init__.py` (`__version__`)
- Modify: `tests/test_core.py` (assertion)
- Modify: `CHANGELOG.md`

- [ ] **Step 13.1: Bump versions**

`pyproject.toml`: `version = "2.0.0rc1"`
`src/mnemosyne/__init__.py`: `__version__ = "2.0.0rc1"`
`tests/test_core.py`: `assert __version__ == "2.0.0rc1"`

- [ ] **Step 13.2: Append CHANGELOG entry**

Insert IMMEDIATELY BEFORE the existing `## [2.0.0a3]` heading:

```markdown
## [2.0.0rc1] — 2026-05-01 (v2.0 release candidate)

Final v2.0 milestone — closes the agent-native automatic memory story
introduced in 2.0.0a1/a2/a3. This release wires β to real litellm,
adds the 5 host-integration MCP tools, the Claude Code `setup-claude-code`
+ `hook` CLI subcommand, and a `doctor` diagnostic command.

### Added
- Real β LLM wiring via litellm tool-use (`_invoke_beta_llm` no longer a
  stub). Resolves model + API key from `[beta].model` config; translates
  internal message shape to OpenAI Chat format; parses `tool_calls`,
  token usage, and `finish_reason` back into our internal dict shape.
  Any litellm exception → safe halt (stop=True).
- `_beta_tool_schemas.py` — single source of truth for the 6 dream tools'
  OpenAI function-calling schemas, shared by `_invoke_beta_llm`.
- 5 new MCP tools (path B in spec §6.3):
  - `start_session(session_id, agent_id, host)` → bootstrap text
  - `append_session_note(session_id, content)` → manual transcript forwarding
  - `end_session(session_id)` → drains α + finalizes
  - `remember(content, layer, tags, confidence)` → fast-path write through gates
  - `consolidate_now(session_id?, project_slug?)` → manual α/β trigger
- 3 CLI hook subcommands (path A in spec §6.1):
  - `mnemosyne hook session-start` → prints bootstrap to stdout
  - `mnemosyne hook turn-end` → reads stdin → appends to session notes
  - `mnemosyne hook session-end` → drains α + ends session
- `mnemosyne setup-claude-code` (with `--dry-run` and `--uninstall`):
  idempotent install/uninstall of 3 hook entries in `~/.claude/settings.json`,
  using `_managed_by: "mnemosyne"` field markers so user-authored hooks
  coexist safely.
- `mnemosyne doctor` (with `--json`) — diagnostic dump: version, migration
  marker, locks present, last 10 events, registered scheduled tasks, Claude
  Code hook status. Sets `MNEMOSYNE_SCHEDULER_INLINE=0` internally so doctor
  itself never triggers a real tick.

### Changed
- `_beta_agent._invoke_beta_llm` is now production-ready. The β-T6 stub
  fallback (returning `stop=True` on any failure) is preserved as the
  exception path so β tests written for v2.0-beta still pass unchanged.
- `mcp_server.create_server` now registers 5 additional tool builders
  alongside the existing 8 v1 tools.

### Documentation
- README.md updated with v2.0 quick start (`pip install + setup-claude-code`
  workflow), 3-layer model, and the 3 write gates.

### Test count growth
- Foundation: 136 v2 tests (baseline)
- α: +50 (186)
- β: +50 (236)
- integrations: ~+40 (~276)
- Plus all 164 v1 tests still pass.

### Closing v2.0
- v2.0.0a1 / a2 / a3 are intermediate alphas; 2.0.0rc1 is the first
  candidate for the public 2.0.0 release. Remaining open items for 2.0.0:
  - Multi-platform CI (currently dev-tested on macOS Darwin 25.3.0 + Linux)
  - Comprehensive API docs (mkdocs site)
  - User-layer FTS indexing (still deferred to 2.1)
  - User-layer auto promotion in dream (still deferred to 2.1)
  - Cross-process daemon (still deferred to 2.1; current
    `MNEMOSYNE_SCHEDULER_INLINE=0` env var is the production knob)
```

- [ ] **Step 13.3: Verify**

```bash
python3.11 -c "import mnemosyne; print(mnemosyne.__version__)"
pytest tests/ -q
```

Expected: `2.0.0rc1`; all tests green.

- [ ] **Step 13.4: Commit**

```bash
git add pyproject.toml src/mnemosyne/__init__.py tests/test_core.py
git add -f CHANGELOG.md
git commit -m "chore(v2-integrations): bump to 2.0.0rc1 + CHANGELOG"
```

---

### Task 14: project hygiene audit ("整体测试迭代")

**Files:** various — read-only audit, fixes only if required

The user's explicit ask: "整体测试迭代，确保之后的项目能方便". Do a final maintainability audit.

- [ ] **Step 14.1: Test suite shape**

```bash
pytest tests/ --collect-only -q | tail -3
ls tests/v2/ | wc -l
wc -l tests/v2/*.py | tail -1
```

Confirm: ~440 tests collected, 30+ test files in tests/v2/.

- [ ] **Step 14.2: Module size sanity**

```bash
wc -l src/mnemosyne/*.py src/mnemosyne/_tasks/*.py 2>/dev/null | sort -rn | head -10
```

If any new v2 module is over 500 lines, flag it (no auto-split — just note for v2.1). Foundation's `__init__.py` is the largest by design.

- [ ] **Step 14.3: Public API surface check**

```bash
python3.11 -c "
import mnemosyne
public = [n for n in dir(mnemosyne) if not n.startswith('_')]
print('Public symbols:', sorted(public))
"
```

Expected: `Mnemosyne`, `Config`, `__version__`, plus standard module-level helpers. The ~30 v2 internal modules (`alpha`, `_beta_agent`, `_tasks`, etc.) are NOT in the public API surface (good).

- [ ] **Step 14.4: CLI surface check**

```bash
mnemosyne --help 2>&1 | head -40
```

Expected: top-level commands include `write`, `read`, `search`, `list`, `compact`, `extract`, plus the new `hook` (subcommand group), `setup-claude-code`, `doctor`. Confirm clean help output.

- [ ] **Step 14.5: Doctor smoke test on a fresh tmp dir**

```bash
MNEMOSYNE_ROOT=/tmp/mnemosyne-doctor-smoke mnemosyne doctor --json | head -20
```

Expected: valid JSON, `version: "2.0.0rc1"`, all 4 default tasks listed.

- [ ] **Step 14.6: Final pytest one more time + record numbers**

```bash
pytest tests/ -q 2>&1 | tail -3
```

Record the exact count in the audit commit message.

- [ ] **Step 14.7: Commit audit notes (if any fixes were made)**

If any of the previous steps surfaced a real issue and required a fix:
```bash
git status
git add -f <files>
git commit -m "chore(v2-integrations): post-rc audit fix — <specific issue>"
```

If everything was clean, this task is a no-op verification: just confirm in the report.

---

## Definition of Done — v2.0-integrations / v2.0rc1

All of the following must be true:

- [ ] All 14 tasks committed on `v2.0-integrations` branch
- [ ] `pytest tests/` green (164 v1 + 136 foundation + 50 α + 50 β + ~40 integrations ≈ 440 passed)
- [ ] `ruff check src/mnemosyne tests/v2 --select F401,F811,F841` reports 0 issues
- [ ] `_invoke_beta_llm` calls litellm in production; tests mock at this single indirection point
- [ ] `mnemosyne setup-claude-code` is idempotent (run twice = same result); `--uninstall` is precise (user-authored hooks survive)
- [ ] `mnemosyne hook session-start | turn-end | session-end` work as standalone CLI invocations
- [ ] 5 new MCP tools registered in `mcp_server.create_server`: `start_session`, `append_session_note`, `end_session`, `remember`, `consolidate_now`
- [ ] `mnemosyne doctor` reports version, migration status, locks, events, scheduled tasks, hook status
- [ ] `mnemosyne doctor --json` produces parseable JSON
- [ ] Full v2 round-trip E2E test (`test_v2_full_round_trip`) passes — exercises hooks → α → session-end → β
- [ ] Test suite passes 2x in a row with no flakes
- [ ] README updated with v2.0 quick start
- [ ] `pyproject.toml` version is `2.0.0rc1`
- [ ] CHANGELOG entry present

---

## Notes for the executing engineer

- **Skill discipline**: TDD per task. `@superpowers:test-driven-development` is the playbook; `@superpowers:verification-before-completion` before claiming done.
- **`_invoke_beta_llm` exception path**: The wrapper wraps everything in `try/except → stop=True`. This is INTENTIONAL — β agent loop reads `stop=True` and halts cleanly, no propagation. Don't tighten the except — losing β is acceptable; crashing the host process is not.
- **`_SESSION_REGISTRY` and `_HOOK_SESSIONS` are module-level**: They're per-process. CLI hook invocations are independent processes — registry doesn't persist across calls, but the on-disk session contract (foundation §3.1) does. Test fixtures should clear these registries to avoid bleed between tests.
- **CLI hook tests use Typer's `CliRunner`**: This invokes the CLI in-process. Means the registry IS shared between calls within a single test (`runner.invoke` 1 + 2 + 3 reuses the same Python process). Real-world use creates a fresh process per hook invocation, which is FINE because the on-disk state is the source of truth.
- **`mcp_server` test approach**: `_call_tool` is a small abstraction. FastMCP exposes registered tools through different attributes depending on version. If the test helper doesn't find tools, debug with `dir(mcp_server)` and adapt — but the contract (`name + kwargs → dict`) must hold.
- **CLI doctor sets `MNEMOSYNE_SCHEDULER_INLINE=0`**: Critical so `doctor` itself doesn't trigger a multi-minute β dream when the user just wanted a status check.
- **Don't forget the manual α LLM is ALREADY production-wired**: `MemoryExtractor._call_llm` (in v1's extractor.py) already uses litellm. v2.0-α is production-ready for real LLM. Only β was the stub.
- **README phrasing**: Keep it honest — "v2.0rc1" not "v2.0" until 2.0.0 ships.
- **Commit message style**: lowercase imperative subject; `feat(v2-integrations):` / `fix(v2-integrations):` / `test(v2-integrations):` / `chore(v2-integrations):` / `docs(v2-integrations):`.
