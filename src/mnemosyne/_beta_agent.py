"""β mini agent loop — multi-turn LLM with tool dispatch.

Used by dream consolidation (and any future multi-turn cold-path β work).
LLM is invoked via `_invoke_beta_llm(messages, model, tools)` indirection
so tests can mock without touching litellm. Each turn:
  1. Call LLM
  2. Track token usage; if cumulative cost > cap, halt
  3. If LLM returned tool_calls, dispatch each via tool_handlers, build
     tool_result blocks, append to messages, continue
  4. If stop=True or no tool_calls, exit

Hard caps: max_turns (default 5 for dream), cost_cap_usd.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from . import cost


@dataclass
class BetaAgentResult:
    turns: int = 0
    total_tool_calls: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_cost_usd: float = 0.0
    cost_capped: bool = False
    max_turns_reached: bool = False
    tool_calls_per_turn: list[int] = None  # type: ignore[assignment]


def _invoke_beta_llm(messages: list[dict], model: str, tools: list[dict]) -> dict:
    """Indirect LLM call — single point that tests monkeypatch.

    Production: routes through litellm. Returns a dict with:
      - tool_calls: list of {name, args, id}
      - input_tokens: int
      - output_tokens: int
      - stop: bool (True if model wants to halt)

    Plan B placeholder: actual litellm wiring is in the test path via
    monkeypatch; production wiring lands in v2.0-integrations. For now
    this returns stop=True so production execution exits cleanly without
    making HTTP calls.
    """
    try:
        import litellm  # noqa: F401
    except ImportError:
        return {"tool_calls": [], "input_tokens": 0, "output_tokens": 0, "stop": True}

    return {"tool_calls": [], "input_tokens": 0, "output_tokens": 0, "stop": True}


def run_beta_agent(
    *,
    prompt: str,
    model: str,
    max_turns: int,
    cost_cap_usd: float,
    tool_handlers: dict[str, Callable[..., Any]],
) -> BetaAgentResult:
    """Run the multi-turn agent loop. tool_handlers maps tool name → callable
    that takes **kwargs and returns a JSON-serializable result string.

    Caller is responsible for invariants on the tool callables (e.g., gating
    via permissions / secrets scanner happens INSIDE individual handlers in
    Plan B; the agent loop itself is mechanism-only).
    """
    messages: list[dict] = [{"role": "user", "content": prompt}]
    tools_schema: list[dict] = [{"name": n} for n in tool_handlers]

    result = BetaAgentResult(tool_calls_per_turn=[])

    for turn_idx in range(max_turns):
        result.turns = turn_idx + 1
        llm_out = _invoke_beta_llm(messages, model, tools_schema)
        in_t = int(llm_out.get("input_tokens", 0))
        out_t = int(llm_out.get("output_tokens", 0))
        result.total_input_tokens += in_t
        result.total_output_tokens += out_t
        result.total_cost_usd = cost.estimate_cost(
            model,
            input_tokens=result.total_input_tokens,
            output_tokens=result.total_output_tokens,
        )
        if result.total_cost_usd > cost_cap_usd:
            result.cost_capped = True
            return result

        tool_calls = llm_out.get("tool_calls", []) or []
        result.tool_calls_per_turn.append(len(tool_calls))
        result.total_tool_calls += len(tool_calls)

        if not tool_calls or llm_out.get("stop"):
            return result

        messages.append({"role": "assistant", "tool_calls": tool_calls})
        for tc in tool_calls:
            name = tc.get("name", "")
            args = tc.get("args", {}) or {}
            tc_id = tc.get("id", "")
            handler = tool_handlers.get(name)
            if handler is None:
                tool_result = {
                    "tool_call_id": tc_id,
                    "error": f"unknown_tool: {name}",
                }
            else:
                try:
                    output = handler(**args)
                    tool_result = {"tool_call_id": tc_id, "output": output}
                except Exception as exc:  # noqa: BLE001
                    tool_result = {"tool_call_id": tc_id, "error": str(exc)}
            messages.append({"role": "tool", "result": tool_result})

    result.max_turns_reached = True
    return result


def tool_list_memories(*, layer: str, slug: str | None = None) -> list[dict]:
    """β tool: list memories in a layer. Returns [{filename, description}]."""
    from . import layers as _layers
    import frontmatter as _fm

    if layer == "user":
        base = _layers.user_dir()
    elif layer == "project" and slug:
        base = _layers.project_memory_dir(slug)
    else:
        return []

    if not base.is_dir():
        return []

    out: list[dict] = []
    for md in sorted(base.glob("*.md")):
        if md.name == ".index.md":
            continue
        try:
            post = _fm.load(md)
            out.append({
                "filename": md.name,
                "description": str(post.metadata.get("description", "")),
            })
        except (OSError, ValueError):
            out.append({"filename": md.name, "description": ""})
    return out


def tool_read_memory(*, slug: str, path: str, layer: str = "project") -> str:
    """β tool: read a memory file's content. Returns full text or error string."""
    from . import layers as _layers

    if layer == "user":
        base = _layers.user_dir()
    elif layer == "project":
        base = _layers.project_memory_dir(slug)
    else:
        return f"error: unknown layer {layer!r}"

    target = base / path
    try:
        return target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return f"error: file not found: {path}"
    except OSError as exc:
        return f"error: {exc}"


def tool_search_memory(*, mnemosyne_instance, query: str, top_k: int = 10) -> list[dict]:
    """β tool: search memories via v1 retrieval. Returns flat list of hits."""
    try:
        return mnemosyne_instance.search(query, top_k=top_k)
    except Exception as exc:  # noqa: BLE001
        return [{"error": str(exc)}]
