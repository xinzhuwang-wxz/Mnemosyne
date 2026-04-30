"""α — single-shot LLM distillation hot path (v2.0-alpha).

Pipeline:
  observe_turn → append note → check threshold
                    │
                    ├─ no: return (zero LLM)
                    └─ yes: dispatch_async(state, ctx)  (fire-and-forget Thread)
                              │
                              ├─ in_progress?  → stash pending_context (overwrite)
                              └─ no:
                                  thread → distill_sync → apply ExtractResults
                                  → cursor advance → finally: re-dispatch pending

Drain on session end awaits all in_flight Threads (60s timeout).

NO scheduler.tick(), NO β agent loop, NO Claude Code hook integration here —
those land in v2.0-beta and v2.0-integrations respectively.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class _AlphaState:
    """Per-_SessionCtx in-memory closure-scoped state."""

    in_progress: bool = False
    pending_context: Any = None
    in_flight_threads: list[threading.Thread] = field(default_factory=list)
    turns_since_distill: int = 0
    last_distill_ts: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock)


def should_distill(
    *,
    state: _AlphaState,
    notes_size: int,
    bytes_threshold: int,
    turns_threshold: int,
    minutes_threshold: int,
) -> bool:
    """True if any threshold is hit. Spec §3.3 / chapter 4.3."""
    if notes_size >= bytes_threshold:
        return True
    if state.turns_since_distill >= turns_threshold:
        return True
    if state.last_distill_ts > 0:
        elapsed_min = (time.time() - state.last_distill_ts) / 60.0
        if elapsed_min >= minutes_threshold:
            return True
    return False


from pathlib import Path
import frontmatter

from . import index_cap, layers


def build_manifest(*, layer: str, slug: str | None = None) -> str:
    """Read layer's .index.md (truncated) + frontmatter descriptions of its
    *.md files. Returns empty string if layer has no content yet."""
    if layer == "user":
        base = layers.user_dir()
    elif layer == "project":
        if slug is None:
            return ""
        base = layers.project_memory_dir(slug)
    else:
        return ""

    if not base.is_dir():
        return ""

    parts: list[str] = []

    index = base / ".index.md"
    if index.exists():
        raw = index.read_text(encoding="utf-8")
        parts.append(index_cap.truncate_index(raw).content)

    for md in sorted(base.glob("*.md")):
        if md.name == ".index.md":
            continue
        try:
            post = frontmatter.load(md)
            desc = post.metadata.get("description", "")
            if desc:
                parts.append(f"- {md.name}: {desc}")
            else:
                parts.append(f"- {md.name}")
        except (OSError, ValueError):
            continue

    return "\n".join(parts).strip()


def has_explicit_writes_since(session, since_ts: float) -> bool:
    """Skip α if agent already explicitly wrote during the cursor → now window
    (spec §3.3 / chapter 4.3 mutex). Thin wrapper around Session's
    explicit_writes_since for symmetry with other α helpers."""
    writes = session.explicit_writes_since(since_ts)
    return len(writes) > 0


from . import cost


def _invoke_llm(prompt: str, model: str) -> dict:
    """Indirect LLM call so tests can monkeypatch this single symbol.

    Production path: routes through v1's MemoryExtractor (which uses litellm).
    Returns dict with keys: tool_calls (list), input_tokens (int), output_tokens (int).
    """
    from .extractor import MemoryExtractor
    from .config import load as load_config

    cfg = load_config()
    me = MemoryExtractor(cfg)
    # MemoryExtractor stores its config as self._config (NOT self.cfg).
    # _resolve_model() handles the default-model fallback internally.
    model_cfg = me._resolve_model()
    if model_cfg is None:
        return {"tool_calls": [], "input_tokens": 0, "output_tokens": 0}
    raw_calls = me._call_llm(model_cfg, prompt)
    in_toks = cost.count_tokens(prompt)
    import json as _json
    out_text = _json.dumps(raw_calls)
    out_toks = cost.count_tokens(out_text)
    return {"tool_calls": raw_calls, "input_tokens": in_toks, "output_tokens": out_toks}


def call_alpha(
    *,
    prompt: str,
    model: str,
    max_input_tokens: int,
    max_output_tokens: int,
) -> dict:
    """Pre-call truncate prompt, invoke LLM, return raw tool_calls + usage.

    Caller is responsible for post-call cost check (estimate_cost) — this
    function just enforces the input-token cap and surfaces usage."""
    truncated = cost.truncate_to_tokens(prompt, max_input_tokens)
    result = _invoke_llm(truncated, model)
    return result


from . import events


def call_alpha_with_caps(
    *,
    prompt: str,
    model: str,
    max_input_tokens: int,
    max_output_tokens: int,
    cost_cap_usd: float,
) -> dict:
    """call_alpha + post-call cost cap. If actual cost > cap, reject results
    and emit `alpha_cost_capped` event. Caller must NOT advance cursor when
    rejected_for_cost is True."""
    raw = call_alpha(
        prompt=prompt, model=model,
        max_input_tokens=max_input_tokens,
        max_output_tokens=max_output_tokens,
    )
    actual_cost = cost.estimate_cost(
        model,
        input_tokens=raw.get("input_tokens", 0),
        output_tokens=raw.get("output_tokens", 0),
    )
    if actual_cost > cost_cap_usd:
        events.emit(
            "alpha_cost_capped",
            model=model,
            input_tokens=raw.get("input_tokens", 0),
            output_tokens=raw.get("output_tokens", 0),
            actual_cost_usd=round(actual_cost, 4),
            cost_cap_usd=cost_cap_usd,
        )
        return {
            "tool_calls": [],
            "input_tokens": raw.get("input_tokens", 0),
            "output_tokens": raw.get("output_tokens", 0),
            "actual_cost_usd": actual_cost,
            "rejected_for_cost": True,
        }
    return {
        "tool_calls": raw.get("tool_calls", []),
        "input_tokens": raw.get("input_tokens", 0),
        "output_tokens": raw.get("output_tokens", 0),
        "actual_cost_usd": actual_cost,
    }


from . import permissions, secrets


def apply_results(
    *,
    tool_calls: list[dict],
    slug: str,
    min_confidence: float,
) -> tuple[int, int]:
    """Apply each tool_call through 3 gates (permissions → secrets → confidence)
    then write via entries.create_file + entries.append_entry. Returns
    (applied_count, skipped_count). Per-tool-call failures are logged as events
    but never raise to caller."""
    applied = 0
    skipped = 0
    for tc in tool_calls:
        if tc.get("name") != "write_memory":
            skipped += 1
            continue
        inp = tc.get("input", {})
        if not isinstance(inp, dict):
            skipped += 1
            continue

        # alpha caller is locked to project layer
        layer = inp.get("layer", "project")
        if layer != "project":
            events.emit("alpha_invalid_layer", layer=layer, requested=True)
            skipped += 1
            continue

        path = inp.get("path", "")
        content = inp.get("content", "")
        tags = inp.get("tags", []) or []
        confidence = float(inp.get("confidence", 0.0))

        if not path or not content:
            skipped += 1
            continue

        # Gate 1: permissions
        d = permissions.allow_write("project", path, "alpha", slug=slug)
        if not d.allowed:
            events.emit("alpha_permission_blocked", path=path, reason=d.reason)
            skipped += 1
            continue

        # Gate 2: secrets
        matches = secrets.scan(content)
        if matches:
            events.emit("alpha_secret_blocked", path=path, rule_id=matches[0].rule_id)
            skipped += 1
            continue

        # Gate 3: confidence
        if confidence < min_confidence:
            events.emit("alpha_low_confidence", path=path, confidence=confidence,
                       threshold=min_confidence)
            skipped += 1
            continue

        # Apply: write directly to layers.project_memory_dir(slug) bypassing
        # paths.memory_dir() (which redirects only post-migration). FTS sync
        # via fts.upsert_file + fts.insert_entry to maintain m.search compat.
        try:
            target_path = layers.project_memory_dir(slug) / path
            target_path.parent.mkdir(parents=True, exist_ok=True)

            from .store import entries as _entries, files as _files, fts as _fts
            from datetime import datetime, timezone
            import frontmatter as _fm

            if not target_path.exists():
                fm = _files.default_frontmatter(
                    description="α-distilled memory",
                    tags=tags,
                )
                _files.write_file(target_path, fm, body="")
                conn = _fts.connect()
                try:
                    prefix = _files.validate_prefix(path)
                    _fts.upsert_file(conn, _fts.FileRow(
                        path=path, prefix=prefix,
                        description="α-distilled memory",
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
                source="alpha", confidence=confidence,
            )
            post = _fm.load(target_path)
            body = content.strip()
            new_block = (f"\n\n{heading}\n{body}\n" if post.content.strip()
                        else f"{heading}\n{body}\n")
            post.content = (post.content.rstrip() + new_block) if post.content else new_block
            post.metadata["entry_count"] = int(post.metadata.get("entry_count", 0)) + 1
            post.metadata["updated"] = _files.today()
            _files.atomic_write_text(target_path, _fm.dumps(post) + "\n")

            # Sync FTS — fts.insert_entry uses kwargs (id NOT entry_id; prefix required).
            conn = _fts.connect()
            try:
                _fts.insert_entry(
                    conn,
                    id=eid, path=path, prefix=_files.validate_prefix(path),
                    timestamp=ts, tags=" ".join(tags), content=body,
                    source="alpha", confidence=confidence,
                )
                conn.commit()
            finally:
                conn.close()

            events.emit("alpha_committed", path=path, entry_id=eid,
                       layer="project", slug=slug, confidence=confidence)
            applied += 1
        except Exception as exc:  # noqa: BLE001
            events.emit("alpha_apply_failed", path=path, error=str(exc))
            skipped += 1

    return applied, skipped


from datetime import datetime, timezone
from . import _alpha_prompt as _prompt


@dataclass
class DistillResult:
    applied: int = 0
    skipped: int = 0
    cursor_advanced: bool = False
    rejected_for_cost: bool = False
    skipped_for_explicit_write: bool = False


def distill_sync(*, session, slug: str, alpha_config) -> DistillResult:
    """Sync orchestrator. All side effects (file writes, events) happen via
    existing module functions; no hidden state. Return value tells caller
    whether to advance the cursor.

    `alpha_config` is duck-typed — anything with .model, .min_confidence,
    .max_input_tokens, .max_output_tokens, .cost_cap_usd works. Production:
    pass `Mnemosyne.config.alpha`.
    """
    notes_path = session.notes_path
    if not notes_path.exists():
        return DistillResult(cursor_advanced=False)

    notes_content = notes_path.read_text(encoding="utf-8")
    cursor = session.read_cursor()
    cursor_bytes = int(cursor.get("bytes", 0))

    cursor_ts = 0.0
    cursor_path = session.cursor_path
    if cursor_path.exists():
        cursor_ts = cursor_path.stat().st_mtime
    if has_explicit_writes_since(session, since_ts=cursor_ts):
        events.emit("alpha_skipped_by_explicit_write", sid=session.session_id)
        session.advance_cursor(byte_offset=len(notes_content.encode("utf-8")),
                              last_uuid=cursor.get("uuid"))
        return DistillResult(skipped_for_explicit_write=True, cursor_advanced=True)

    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    project_manifest = build_manifest(layer="project", slug=slug)
    user_manifest = build_manifest(layer="user")
    notes_window = _prompt.slice_notes_window(
        notes_content,
        cursor_bytes=cursor_bytes,
        max_tokens=8000,
    )
    prompt = _prompt.build_distill_prompt(
        project_slug=slug,
        today_iso=today_iso,
        project_manifest=project_manifest,
        user_manifest=user_manifest,
        notes_window=notes_window,
    )

    events.emit("alpha_started", sid=session.session_id, slug=slug,
               cursor_bytes=cursor_bytes, notes_size=len(notes_content.encode("utf-8")))

    result = call_alpha_with_caps(
        prompt=prompt,
        model=alpha_config.model,
        max_input_tokens=alpha_config.max_input_tokens,
        max_output_tokens=alpha_config.max_output_tokens,
        cost_cap_usd=alpha_config.cost_cap_usd,
    )

    if result.get("rejected_for_cost"):
        return DistillResult(rejected_for_cost=True, cursor_advanced=False)

    applied, skipped = apply_results(
        tool_calls=result.get("tool_calls", []),
        slug=slug,
        min_confidence=alpha_config.min_confidence,
    )

    session.advance_cursor(byte_offset=len(notes_content.encode("utf-8")),
                          last_uuid=cursor.get("uuid"))

    events.emit("alpha_completed", sid=session.session_id, slug=slug,
               applied=applied, skipped=skipped,
               actual_cost_usd=round(result.get("actual_cost_usd", 0.0), 4))

    return DistillResult(applied=applied, skipped=skipped, cursor_advanced=True)


def dispatch_async(*, state: _AlphaState, ctx, distill_fn=distill_sync) -> None:
    """Fire-and-forget α dispatch with trailing-run merge.

    `ctx` is duck-typed — needs .session, .slug, .alpha_config attributes.
    `distill_fn` is the actual orchestrator (defaults to distill_sync; tests
    override).

    State machine:
      - in_progress=False → spawn worker thread; flip in_progress=True
      - in_progress=True  → stash ctx into pending_context (overwrites);
                            current worker's finally block re-dispatches.
      - drain() awaits all in_flight_threads with timeout.
    """
    with state.lock:
        if state.in_progress:
            state.pending_context = ctx
            return
        state.in_progress = True

    def _worker():
        try:
            distill_fn(
                session=ctx.session,
                slug=ctx.slug,
                alpha_config=ctx.alpha_config,
            )
        except Exception:  # noqa: BLE001
            pass
        finally:
            with state.lock:
                state.in_progress = False
                pending = state.pending_context
                state.pending_context = None
                # Prune dead threads to keep list bounded across long sessions
                state.in_flight_threads = [
                    t for t in state.in_flight_threads if t.is_alive()
                ]
            if pending is not None:
                dispatch_async(state=state, ctx=pending, distill_fn=distill_fn)

    t = threading.Thread(target=_worker, daemon=True, name=f"alpha-{ctx.slug}")
    state.in_flight_threads.append(t)
    t.start()


def drain(state: _AlphaState, *, timeout: float = 60.0) -> None:
    """Await all in_flight_threads with bounded timeout. Best-effort — if a
    worker is genuinely stuck past timeout, returns anyway (caller's process
    is exiting; daemon threads die with parent)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        alive = [t for t in state.in_flight_threads if t.is_alive()]
        if not alive:
            return
        remaining = max(0.0, deadline - time.time())
        for t in alive:
            slice_t = max(0.01, min(remaining, 0.1))
            t.join(slice_t)
            remaining = max(0.0, deadline - time.time())
            if remaining <= 0:
                break
