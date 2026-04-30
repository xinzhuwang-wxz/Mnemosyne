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
        models = cfg.models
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


def tool_write_memory(
    *,
    slug: str,
    path: str,
    content: str,
    tags: list[str] | None = None,
    confidence: float = 0.0,
    layer: str = "project",
    min_confidence: float = 0.6,
) -> str:
    """β tool: write a project-layer memory. Goes through 3 gates +
    FTS sync (same pattern as α's apply_results)."""
    from . import events, permissions, secrets, layers as _layers

    tags = tags or []

    # Gate 1: permissions (caller="beta", layer-locked to project for v2.0)
    d = permissions.allow_write(layer, path, "beta", slug=slug)
    if not d.allowed:
        events.emit("beta_permission_blocked", path=path, reason=d.reason)
        return f"blocked: {d.reason}"

    # Gate 2: secrets
    matches = secrets.scan(content)
    if matches:
        events.emit("beta_secret_blocked", path=path, rule_id=matches[0].rule_id)
        return f"blocked: secret detected ({matches[0].rule_id})"

    # Gate 3: confidence
    if confidence < min_confidence:
        events.emit("beta_low_confidence", path=path, confidence=confidence,
                   threshold=min_confidence)
        return f"skipped: confidence {confidence} < threshold {min_confidence}"

    try:
        target_path = _layers.project_memory_dir(slug) / path
        target_path.parent.mkdir(parents=True, exist_ok=True)

        from .store import entries as _entries, files as _files, fts as _fts
        from datetime import datetime, timezone
        import frontmatter as _fm

        if not target_path.exists():
            fm = _files.default_frontmatter(
                description="β-distilled memory",
                tags=tags,
            )
            _files.write_file(target_path, fm, body="")
            conn = _fts.connect()
            try:
                prefix = _files.validate_prefix(path)
                _fts.upsert_file(conn, _fts.FileRow(
                    path=path, prefix=prefix,
                    description="β-distilled memory",
                    tags=" ".join(tags), status="active",
                    entry_count=0, created=fm["created"], updated=fm["updated"],
                    needs_compact=0,
                ))
                conn.commit()
            finally:
                conn.close()

        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        eid = _entries.make_id(ts)
        heading = _files.render_heading(
            timestamp=ts, entry_id=eid, tags=tags,
            source="beta", confidence=confidence,
        )
        post = _fm.load(target_path)
        body = content.strip()
        new_block = (f"\n\n{heading}\n{body}\n" if post.content.strip()
                    else f"{heading}\n{body}\n")
        post.content = (post.content.rstrip() + new_block) if post.content else new_block
        post.metadata["entry_count"] = int(post.metadata.get("entry_count", 0)) + 1
        post.metadata["updated"] = _files.today()
        _files.atomic_write_text(target_path, _fm.dumps(post) + "\n")

        conn = _fts.connect()
        try:
            _fts.insert_entry(
                conn,
                id=eid, path=path, prefix=_files.validate_prefix(path),
                timestamp=ts, tags=" ".join(tags), content=body,
                source="beta", confidence=confidence,
            )
            conn.commit()
        finally:
            conn.close()

        events.emit("beta_committed", path=path, entry_id=eid,
                   layer="project", slug=slug, confidence=confidence)
        return f"ok: written {path} (id={eid})"
    except Exception as exc:  # noqa: BLE001
        events.emit("beta_apply_failed", path=path, error=str(exc))
        return f"error: {exc}"


def tool_supersede(
    *,
    slug: str,
    path: str,
    old_id: str,
    new_content: str,
    reason: str = "",
    tags: list[str] | None = None,
    confidence: float = 0.7,
) -> str:
    """β tool: supersede an existing entry."""
    from . import events
    from .store import entries as _entries, fts as _fts

    try:
        conn = _fts.connect()
        try:
            new_eid = _entries.supersede_entry(
                conn,
                name=path,
                old_entry_id=old_id,
                new_content=new_content,
                reason=reason,
                tags=tags,
                source="beta",
                confidence=confidence,
            )
            conn.commit()
        finally:
            conn.close()
        events.emit("beta_superseded", path=path, old_id=old_id, new_id=new_eid,
                   slug=slug)
        return f"ok: superseded {old_id} → {new_eid}"
    except Exception as exc:  # noqa: BLE001
        events.emit("beta_supersede_failed", path=path, old_id=old_id, error=str(exc))
        return f"error: {exc}"


def tool_prune_index(*, slug: str, line_indices: list[int]) -> str:
    """β tool: remove specified line indices from project's .index.md."""
    from . import events, layers as _layers
    from .store.files import atomic_write_text

    index_path = _layers.project_memory_dir(slug) / ".index.md"
    if not index_path.exists():
        return f"error: .index.md not found for slug={slug}"

    try:
        lines = index_path.read_text(encoding="utf-8").split("\n")
        keep = [ln for i, ln in enumerate(lines) if i not in set(line_indices)]
        atomic_write_text(index_path, "\n".join(keep))
        events.emit("beta_index_pruned", slug=slug, removed=len(line_indices))
        return f"ok: pruned {len(line_indices)} lines"
    except Exception as exc:  # noqa: BLE001
        events.emit("beta_index_prune_failed", slug=slug, error=str(exc))
        return f"error: {exc}"
