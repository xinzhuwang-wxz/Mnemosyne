"""β dream consolidation task — orchestrator.

Gathers recent session IDs (touched since last dream), builds the 4-phase
prompt, acquires project_<slug>.lock (mutex with α), runs the β mini agent
with bound tools, emits events.

Default schedule: every 24h, gated on ≥ dream_min_sessions recent sessions.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

from .. import _beta_agent, _beta_prompt, events, layers, locks, paths, scheduler


def _list_active_slugs() -> list[str]:
    """Discover project slugs by listing projects/<slug>/ directories."""
    proj_root = paths.root() / "projects"
    if not proj_root.is_dir():
        return []
    return [p.name for p in proj_root.iterdir() if p.is_dir()]


def _list_recent_sessions(slug: str, since_ms: float) -> list[str]:
    """Return session IDs whose dir mtime > since_ms (approximate "touched")."""
    sd_root = layers.sessions_dir()
    if not sd_root.is_dir():
        return []
    sids: list[tuple[float, str]] = []
    for child in sd_root.iterdir():
        if not child.is_dir():
            continue
        try:
            mt = child.stat().st_mtime * 1000.0
        except OSError:
            continue
        if mt > since_ms:
            sids.append((mt, child.name))
    sids.sort(reverse=True)
    return [s for _, s in sids]


def _build_tool_handlers(slug: str, mnemosyne_instance):
    return {
        "list_memories": lambda layer="project": _beta_agent.tool_list_memories(layer=layer, slug=slug),
        "read_memory": lambda path, layer="project": _beta_agent.tool_read_memory(slug=slug, path=path, layer=layer),
        "search_memory": lambda query, top_k=10: _beta_agent.tool_search_memory(
            mnemosyne_instance=mnemosyne_instance, query=query, top_k=top_k,
        ),
        "write_memory": lambda path, content, tags=None, confidence=0.6: _beta_agent.tool_write_memory(
            slug=slug, path=path, content=content, tags=tags, confidence=confidence,
        ),
        "supersede": lambda path, old_id, new_content, reason="": _beta_agent.tool_supersede(
            slug=slug, path=path, old_id=old_id, new_content=new_content, reason=reason,
        ),
        "prune_index": lambda line_indices: _beta_agent.tool_prune_index(
            slug=slug, line_indices=line_indices,
        ),
    }


def run_for_slug(
    *,
    slug: str,
    min_sessions: int = 5,
    max_turns: int = 5,
    cost_cap_usd: float = 0.50,
    model: str = "claude-sonnet-4-6",
) -> None:
    """Run dream consolidation for a single project slug."""
    dream_lock = layers.locks_dir() / "dream.lock"
    last_dream_ms = locks.read_lock_mtime(dream_lock)

    sids = _list_recent_sessions(slug, since_ms=last_dream_ms)
    if len(sids) < min_sessions:
        events.emit("dream_skipped_insufficient_sessions",
                   slug=slug, count=len(sids), min_required=min_sessions)
        return

    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prompt = _beta_prompt.build_dream_prompt(
        project_slug=slug, today_iso=today_iso, session_ids=sids,
    )

    project_lock = layers.locks_dir() / f"project_{slug}.lock"
    events.emit("dream_started", slug=slug, sessions=len(sids))

    try:
        with locks.FileLock(project_lock, timeout=120.0):
            from .. import Mnemosyne as _Mn
            m_inst = _Mn()
            handlers = _build_tool_handlers(slug, m_inst)
            result = _beta_agent.run_beta_agent(
                prompt=prompt,
                model=model,
                max_turns=max_turns,
                cost_cap_usd=cost_cap_usd,
                tool_handlers=handlers,
            )
        events.emit(
            "dream_completed",
            slug=slug, turns=result.turns,
            tool_calls=result.total_tool_calls,
            cost_usd=round(result.total_cost_usd, 4),
            cost_capped=result.cost_capped,
            max_turns_reached=result.max_turns_reached,
        )
    except TimeoutError as exc:
        events.emit("dream_lock_timeout", slug=slug, error=str(exc))
    except Exception as exc:  # noqa: BLE001
        events.emit("dream_failed", slug=slug, error=str(exc))


def run() -> None:
    """Scheduler runner: dream over each active project slug."""
    for slug in _list_active_slugs():
        run_for_slug(slug=slug)


def _has_ready_slug() -> bool:
    """Gate fn: True iff at least one project slug has ≥5 sessions touched
    since last dream. Without this gate, scheduler.tick() would acquire
    dream.lock and advance its mtime to "now" even when no slug is ready,
    blocking dream for a full 24h regardless of session accumulation."""
    dream_lock = layers.locks_dir() / "dream.lock"
    last_ms = locks.read_lock_mtime(dream_lock)
    for slug in _list_active_slugs():
        if len(_list_recent_sessions(slug, since_ms=last_ms)) >= 5:
            return True
    return False


def default_task() -> scheduler.ScheduledTask:
    return scheduler.ScheduledTask(
        name="dream",
        min_interval_seconds=24 * 3600.0,
        gate_fns=[_has_ready_slug],
        runner=run,
    )
