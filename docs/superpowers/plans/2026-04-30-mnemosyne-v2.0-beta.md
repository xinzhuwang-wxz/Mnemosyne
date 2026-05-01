# Mnemosyne v2.0-beta Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the cold-path β layer on top of v2.0-foundation + v2.0-alpha. Introduces (a) the embedded `scheduler.tick()` function (lock-file-as-mtime, autoDream pattern) that runs maintenance tasks between agent turns, (b) three LLM-free tasks (freshness recompute, session pruning, project compact wrapping v1), and (c) β dream consolidation — a multi-turn mini agent that periodically reviews recent sessions, deduplicates project memories, supersedes stale ones, and prunes the `.index.md`.

**Architecture:** `scheduler.py` registers `ScheduledTask` entries with min-interval + optional gate checks; `tick()` reads `lastRunAt` from each task's lock-file mtime, fires whichever tasks pass their gates (synchronously inside the calling thread for now — cross-process daemon lives in v2.0-integrations). `_beta_agent.py` implements a maxTurns=5 LLM loop with a tool registry; six dream tools (`list_memories`, `read_memory`, `search_memory`, `write_memory`, `supersede`, `prune_index`) wire to existing v1 store APIs. `_tasks/dream.py` orchestrates: gathers session IDs touched since last consolidation, builds the 4-phase prompt, runs the β agent under a project-scoped FileLock (mutex with α), advances the dream lock mtime on success, rolls it back on failure.

**Tech Stack:** Python 3.11+ stdlib `threading.Lock` (no extra deps), reuses `litellm` (already optional), existing `locks.py` / `events.py` / `permissions.py` / `secrets.py` from foundation, existing `entries` / `fts` / `compact` / `hotness` from v1. Tests mock LLM via `monkeypatch.setattr(_beta_agent, "_invoke_beta_llm", ...)`.

**Spec reference:** `docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md` chapter 5 (§4 in spec). v2.0-beta owns lines 5.1–5.6 (scheduler-as-function, task registry, β tools, dream prompt, freshness/prune/compact tasks).

**Branch:** `v2.0-beta` (forked from v2.0-alpha tip `3f6d7e7`). 13 tasks. Final commit bumps version to `2.0.0a3`.

**Out of scope (deferred to v2.0-integrations):**
- Cross-process daemon for non-agent-driven ticks
- Claude Code `setup-claude-code` hooks / new MCP tools / `consolidate_now` CLI
- User-layer FTS indexing (still gated)
- User-layer auto promotion in dream (spec §5.4 explicitly defers; β only writes project)
- α scheduling via scheduler.tick() (α dispatches via SDK observe_turn, untouched here)

---

## Cross-cutting conventions (same as foundation/alpha)

- Test files in `tests/v2/`. Baseline: 350 tests pass at v2.0-alpha tip (164 v1 + 136 v2-foundation + 50 v2-alpha).
- `from __future__ import annotations` at top of every new file.
- Type hints on public functions.
- Time source: `time.time()` directly is fine (existing locks.py / alpha.py pattern); tests `monkeypatch.setattr` when needed.
- `git add -f` for `tests/`, `docs/` (gitignored on this branch). `src/` is NOT gitignored.
- Use Python 3.11+ env (`uv run` or `conda run -n pet-pipeline`). The `bambooAI` env is 3.10 and won't work.
- TDD per task: red → green → commit. Pyright "unknown import symbol" warnings are environmental noise (stale cache); ignore. Lint cleanup deferred to T13.

---

## Codebase pre-conditions (verified — DO NOT improvise)

- `src/mnemosyne/locks.py` exposes: `try_acquire(lock_path) -> float | None`, `rollback(lock_path, prior_mtime)`, `read_lock_mtime(lock_path) -> float`, `FileLock` ctx manager. mtime is in MILLISECONDS (from foundation).
- `src/mnemosyne/layers.py:locks_dir()` returns `~/.mnemosyne/.locks/`.
- `src/mnemosyne/events.py:emit(kind, **fields)` writes to `~/.mnemosyne/.events.jsonl`.
- `src/mnemosyne/alpha.py` exposes `_AlphaState`, `dispatch_async`, `drain`, `distill_sync`, `apply_results`, `call_alpha_with_caps`, etc. β reuses none of α's code paths but shares the same FileLock primitive.
- `src/mnemosyne/compact.py` (v1) exposes `compact_all() -> dict` and per-file `compact_file(path) -> result`.
- `src/mnemosyne/hotness.py` (v1) exposes `compute_hotness(...)` — recomputes per-entry hotness from access_log.
- `src/mnemosyne/store/entries.py` exposes `create_file`, `append_entry`, `supersede_entry`, `make_id`.
- `src/mnemosyne/store/fts.py` exposes `connect`, `search`, `recent`, `insert_entry`, `upsert_file`, `track_access`.
- v1 retrieval: `src/mnemosyne/retrieval/agentic.py` exposes `search(mnemosyne, query, top_k=, ...) -> list[ScoredEntry]`.
- `src/mnemosyne/session.py` exposes `Session` dataclass with `notes_path`, `meta_path`, `read_cursor`, `advance_cursor`. `session_id` is the dir name under `sessions/<sid>/`. ended_at is set by `end_session(sid)`.
- `_SessionCtx.__init__` (in `__init__.py`) stores `self._outer` (Mnemosyne) and `self._sess` (Session). Add new logic via __enter__/__exit__/observe_turn methods, not new attributes.

---

## Phase 1 — Scheduler

### Task 1: `scheduler.py` — task registry + `tick()` core

**Files:**
- Create: `src/mnemosyne/scheduler.py`
- Test: `tests/v2/test_scheduler.py`

`ScheduledTask` dataclass holds (name, lock_path, min_interval, gate_fns, runner). Module-level `_REGISTRY: dict[str, ScheduledTask]`. `register_task(task)` adds to registry; `tick()` iterates, reads each lock's mtime, computes elapsed, runs gate checks, fires `runner` if gates open. `tick()` is synchronous (runs in caller's thread) — non-blocking by virtue of cheap operations + bounded runner work; cross-process daemon for true async lives in v2.0-integrations.

- [ ] **Step 1.1: Write failing test**

```python
# tests/v2/test_scheduler.py
from __future__ import annotations
import time, pytest
from mnemosyne import scheduler, layers


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    layers.ensure_layer_dirs()
    # Reset registry between tests
    scheduler._REGISTRY.clear()
    yield


def test_register_task():
    t = scheduler.ScheduledTask(
        name="x", min_interval_seconds=10,
        gate_fns=[], runner=lambda: None,
    )
    scheduler.register_task(t)
    assert "x" in scheduler._REGISTRY


def test_tick_fires_first_run():
    """First call to tick() should fire (no prior mtime)."""
    fired = {"n": 0}
    scheduler.register_task(scheduler.ScheduledTask(
        name="t1", min_interval_seconds=60,
        gate_fns=[], runner=lambda: fired.__setitem__("n", fired["n"] + 1),
    ))
    scheduler.tick()
    assert fired["n"] == 1


def test_tick_skips_if_too_soon():
    """If lock mtime < interval ago, skip."""
    fired = {"n": 0}
    scheduler.register_task(scheduler.ScheduledTask(
        name="t2", min_interval_seconds=3600,
        gate_fns=[], runner=lambda: fired.__setitem__("n", fired["n"] + 1),
    ))
    scheduler.tick()
    scheduler.tick()  # second call should NOT fire
    assert fired["n"] == 1


def test_tick_fires_after_interval(monkeypatch):
    """If clock advances past interval, tick() fires again."""
    fired = {"n": 0}
    scheduler.register_task(scheduler.ScheduledTask(
        name="t3", min_interval_seconds=1,
        gate_fns=[], runner=lambda: fired.__setitem__("n", fired["n"] + 1),
    ))
    scheduler.tick()
    time.sleep(1.1)
    scheduler.tick()
    assert fired["n"] == 2


def test_tick_respects_gate_fns():
    """All gate fns must return True for runner to fire."""
    fired = {"n": 0}
    scheduler.register_task(scheduler.ScheduledTask(
        name="t4", min_interval_seconds=1,
        gate_fns=[lambda: False],  # always blocks
        runner=lambda: fired.__setitem__("n", fired["n"] + 1),
    ))
    scheduler.tick()
    assert fired["n"] == 0


def test_tick_runner_failure_does_not_propagate():
    """Runner exception is caught; lock mtime rolls back."""
    def boom():
        raise RuntimeError("task failed")
    scheduler.register_task(scheduler.ScheduledTask(
        name="t5", min_interval_seconds=1,
        gate_fns=[], runner=boom,
    ))
    # tick() should not raise
    scheduler.tick()
    # And next tick should re-fire (mtime rolled back so gate re-opens)
    fired = {"n": 0}
    scheduler._REGISTRY["t5"].runner = lambda: fired.__setitem__("n", fired["n"] + 1)
    time.sleep(1.1)
    scheduler.tick()
    assert fired["n"] == 1


def test_tick_emits_events():
    """tick() emits scheduler_task_fired / scheduler_task_failed."""
    import json
    from mnemosyne import paths
    scheduler.register_task(scheduler.ScheduledTask(
        name="t6", min_interval_seconds=1,
        gate_fns=[], runner=lambda: None,
    ))
    scheduler.tick()
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "scheduler_task_fired" in kinds
```

- [ ] **Step 1.2: Run — verify red**

```bash
pytest tests/v2/test_scheduler.py -v
```

- [ ] **Step 1.3: Implement**

```python
# src/mnemosyne/scheduler.py
"""Task scheduler — embedded function, fires from any entry point.

Pattern (port of claude-code autoDream):
  - Each task has a lock file at ~/.mnemosyne/.locks/<name>.lock
  - Lock mtime IS lastRunAt (epoch seconds); body holds runner PID
  - tick() iterates registered tasks; for each:
      * Read lock mtime → check elapsed >= min_interval
      * Check all gate_fns return True
      * try_acquire lock; if blocked (another process running it), skip
      * Run runner inside try/except; on failure, rollback lock mtime
      * Emit scheduler_task_fired / _failed events

NO cross-process daemon in v2.0-beta — tick() runs synchronously in caller's
thread (fast for cheap tasks; bounded for β dream via maxTurns + cost cap).
v2.0-integrations may add a long-running daemon entry point.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from . import events, layers, locks


@dataclass
class ScheduledTask:
    name: str
    min_interval_seconds: float
    gate_fns: list[Callable[[], bool]]
    runner: Callable[[], None]
    holder_stale_seconds: float = 3600.0  # 1h, matches HOLDER_STALE_MS in locks.py


# Module-level registry — keyed by task name
_REGISTRY: dict[str, ScheduledTask] = {}


def register_task(task: ScheduledTask) -> None:
    _REGISTRY[task.name] = task


def _lock_path(task_name: str):
    return layers.locks_dir() / f"{task_name}.lock"


def tick() -> None:
    """Iterate registry; fire ready tasks. Caller-thread synchronous.

    Fail-safe: a runner that raises does NOT propagate to caller; lock mtime
    rolls back so next tick can retry (modulo min_interval re-passing).
    """
    for task in list(_REGISTRY.values()):
        lock_path = _lock_path(task.name)

        # Min-interval gate: read lock mtime in ms, convert to seconds elapsed
        mtime_ms = locks.read_lock_mtime(lock_path)
        elapsed = (time.time() * 1000.0 - mtime_ms) / 1000.0 if mtime_ms > 0 else float("inf")
        if elapsed < task.min_interval_seconds:
            continue

        # Custom gate fns
        if not all(g() for g in task.gate_fns):
            continue

        # Cross-process mutex
        prior_mtime = locks.try_acquire(lock_path)
        if prior_mtime is None:
            # Another process is running this task
            continue

        events.emit("scheduler_task_fired", task=task.name)
        try:
            task.runner()
        except Exception as exc:  # noqa: BLE001
            events.emit("scheduler_task_failed", task=task.name, error=str(exc))
            locks.rollback(lock_path, prior_mtime)
        # On success: leave lock mtime at "now" (= lastRunAt)
```

- [ ] **Step 1.4: Run — verify green**

```bash
pytest tests/v2/test_scheduler.py -v
```

- [ ] **Step 1.5: Commit**

```bash
git add src/mnemosyne/scheduler.py
git add -f tests/v2/test_scheduler.py
git commit -m "feat(v2-beta): add scheduler — task registry + tick with lock-file-as-mtime"
```

---

## Phase 2 — LLM-free tasks

### Task 2: `_tasks/freshness.py` — recompute hotness/freshness

**Files:**
- Create: `src/mnemosyne/_tasks/__init__.py` (empty)
- Create: `src/mnemosyne/_tasks/freshness.py`
- Test: `tests/v2/test_freshness_task.py`

Recomputes hotness for entries whose access_log was touched since last run. Wraps v1's `hotness.compute_hotness()`. No LLM. Cheap. Default schedule: every 6 hours.

- [ ] **Step 2.1: Write failing test**

```python
# tests/v2/test_freshness_task.py
from __future__ import annotations
import json, pytest
from mnemosyne import paths, layers
from mnemosyne._tasks import freshness as freshness_task


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def test_run_freshness_no_entries():
    """Running on an empty store must not crash; emits event."""
    freshness_task.run()
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "freshness_recomputed" in kinds


def test_run_freshness_emits_count(monkeypatch):
    """Event payload includes entries_recomputed count."""
    # Stub the hotness recompute to return a known count
    from mnemosyne._tasks import freshness as _f
    monkeypatch.setattr(_f, "_recompute_for_root", lambda root: 7)
    freshness_task.run()
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "freshness_recomputed"
    assert last["entries_recomputed"] == 7


def test_register_default_task():
    """The module exposes a `default_task()` factory matching scheduler.ScheduledTask."""
    t = freshness_task.default_task()
    assert t.name == "freshness"
    assert t.min_interval_seconds > 0  # plan default 6h = 21600
```

- [ ] **Step 2.2: Run — verify red**

```bash
pytest tests/v2/test_freshness_task.py -v
```

- [ ] **Step 2.3: Implement**

Create `src/mnemosyne/_tasks/__init__.py` (empty file).

Create `src/mnemosyne/_tasks/freshness.py`:

```python
"""Freshness recompute task — recalculates hotness across the store.

Default schedule: every 6 hours. No LLM dependency. Wraps v1's
hotness.compute_hotness so any retrieval query gets fresh signals next time.
"""

from __future__ import annotations

from . import _shared  # noqa: F401  -- placeholder for future shared helpers
from .. import events, scheduler


def _recompute_for_root(root) -> int:
    """Return number of distinct entries that have access-log activity.

    Plan B note: v1's `hotness.compute_hotness()` is a PURE FUNCTION that
    takes scalars `(access_count, last_access, *, half_life_days)` and
    returns a float — there is no DB column to update. The "freshness
    recompute" is therefore a stat scan, not a write — emit the count of
    entries with access-log rows so operators can see activity, and let
    `hotness.get_hotness(memory_id)` continue to compute on demand.

    v2.1 may add a `hotness_cache` table; this task would then write to it.
    """
    try:
        from ..store import fts as _fts
        conn = _fts.connect()
        try:
            cur = conn.execute(
                "SELECT COUNT(DISTINCT memory_id) FROM access_log"
            )
            row = cur.fetchone()
            if row is None:
                return 0
            return int(row[0]) if row[0] is not None else 0
        finally:
            conn.close()
    except Exception:  # noqa: BLE001
        return 0


def run() -> None:
    """Scheduler runner — scan access-log for entry activity, emit count."""
    from .. import paths as _paths
    n = _recompute_for_root(_paths.root())
    events.emit("freshness_recomputed", entries_recomputed=n)


def default_task() -> scheduler.ScheduledTask:
    return scheduler.ScheduledTask(
        name="freshness",
        min_interval_seconds=6 * 3600.0,
        gate_fns=[],
        runner=run,
    )
```

Also create the placeholder shared module:

```python
# src/mnemosyne/_tasks/_shared.py
"""Shared helpers for scheduled tasks (placeholder for v2.0-beta)."""
```

- [ ] **Step 2.4: Run — verify green**

```bash
pytest tests/v2/test_freshness_task.py -v
```

- [ ] **Step 2.5: Commit**

```bash
git add src/mnemosyne/_tasks/__init__.py src/mnemosyne/_tasks/freshness.py src/mnemosyne/_tasks/_shared.py
git add -f tests/v2/test_freshness_task.py
git commit -m "feat(v2-beta): add freshness task — recompute hotness"
```

---

### Task 3: `_tasks/prune_session.py` — delete ended sessions ≥ retention_days

**Files:**
- Create: `src/mnemosyne/_tasks/prune_session.py`
- Test: `tests/v2/test_prune_session_task.py`

Reads `[scheduler].session_retention_days` (default 7) and `orphan_session_days` (default 30); deletes `sessions/<sid>/` directories whose `.meta.json` has `ended_at` set ≥ retention_days ago, plus any session whose mtime is older than `orphan_session_days` even without `ended_at` (orphan sessions where the host crashed before end_session).

- [ ] **Step 3.1: Write failing test**

```python
# tests/v2/test_prune_session_task.py
from __future__ import annotations
import json, time, os, pytest
from mnemosyne import paths, layers, session as session_mod
from mnemosyne._tasks import prune_session as prune_task


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def _mk_session(sid: str, *, ended_days_ago: float | None, mtime_days_ago: float):
    s = session_mod.start_session(session_id=sid)
    s.append_note("note\n")
    if ended_days_ago is not None:
        meta = json.loads(s.meta_path.read_text())
        # Backdate ended_at
        from datetime import datetime, timedelta, timezone
        meta["ended_at"] = (datetime.now(timezone.utc) - timedelta(days=ended_days_ago)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        s.meta_path.write_text(json.dumps(meta))
    # Backdate dir mtime
    past = time.time() - mtime_days_ago * 86400
    os.utime(s.dir, (past, past))
    for child in s.dir.iterdir():
        os.utime(child, (past, past))
    return s.dir


def test_prunes_ended_session_past_retention():
    sd = _mk_session("old-ended", ended_days_ago=8.0, mtime_days_ago=8.0)
    assert sd.exists()
    prune_task.run(retention_days=7, orphan_days=30)
    assert not sd.exists()


def test_keeps_recent_ended_session():
    sd = _mk_session("recent-ended", ended_days_ago=3.0, mtime_days_ago=3.0)
    prune_task.run(retention_days=7, orphan_days=30)
    assert sd.exists()


def test_keeps_active_session():
    """Session without ended_at and mtime < orphan threshold stays."""
    sd = _mk_session("active", ended_days_ago=None, mtime_days_ago=2.0)
    prune_task.run(retention_days=7, orphan_days=30)
    assert sd.exists()


def test_prunes_orphan_session_past_orphan_days():
    """Session without ended_at but mtime > orphan_days → prune."""
    sd = _mk_session("orphan", ended_days_ago=None, mtime_days_ago=35.0)
    prune_task.run(retention_days=7, orphan_days=30)
    assert not sd.exists()


def test_emits_event_with_count():
    _mk_session("e1", ended_days_ago=10.0, mtime_days_ago=10.0)
    _mk_session("e2", ended_days_ago=10.0, mtime_days_ago=10.0)
    prune_task.run(retention_days=7, orphan_days=30)
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "prune_session_completed"
    assert last["pruned"] >= 2


def test_default_task():
    t = prune_task.default_task()
    assert t.name == "prune_session"
    assert t.min_interval_seconds > 0
```

- [ ] **Step 3.2: Run — verify red**

```bash
pytest tests/v2/test_prune_session_task.py -v
```

- [ ] **Step 3.3: Implement**

```python
# src/mnemosyne/_tasks/prune_session.py
"""Session pruning task — delete ended sessions past retention."""

from __future__ import annotations

import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from .. import events, layers, scheduler


def _is_ended_past_retention(meta_path: Path, retention_seconds: float) -> bool:
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        return False
    ended_at = meta.get("ended_at")
    if not ended_at:
        return False
    try:
        ts = datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
        elapsed = time.time() - ts.timestamp()
        return elapsed >= retention_seconds
    except (ValueError, AttributeError):
        return False


def _is_orphan_past_threshold(session_dir: Path, orphan_seconds: float) -> bool:
    """No ended_at AND dir mtime older than orphan_seconds → orphan."""
    meta_path = session_dir / ".meta.json"
    try:
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    except (OSError, ValueError):
        meta = {}
    if meta.get("ended_at"):
        return False  # has ended_at — handled by retention path
    try:
        elapsed = time.time() - session_dir.stat().st_mtime
        return elapsed >= orphan_seconds
    except OSError:
        return False


def run(*, retention_days: int = 7, orphan_days: int = 30) -> None:
    """Delete sessions/<sid>/ directories that meet pruning criteria."""
    sd_root = layers.sessions_dir()
    if not sd_root.is_dir():
        events.emit("prune_session_completed", pruned=0)
        return

    pruned = 0
    retention_s = retention_days * 86400.0
    orphan_s = orphan_days * 86400.0

    for child in sd_root.iterdir():
        if not child.is_dir():
            continue
        meta_path = child / ".meta.json"

        if _is_ended_past_retention(meta_path, retention_s) or \
           _is_orphan_past_threshold(child, orphan_s):
            try:
                shutil.rmtree(child)
                pruned += 1
            except OSError:
                continue

    events.emit("prune_session_completed", pruned=pruned)


def default_task() -> scheduler.ScheduledTask:
    return scheduler.ScheduledTask(
        name="prune_session",
        min_interval_seconds=24 * 3600.0,
        gate_fns=[],
        runner=run,
    )
```

- [ ] **Step 3.4: Run — verify green**

```bash
pytest tests/v2/test_prune_session_task.py -v
```

- [ ] **Step 3.5: Commit**

```bash
git add src/mnemosyne/_tasks/prune_session.py
git add -f tests/v2/test_prune_session_task.py
git commit -m "feat(v2-beta): add prune_session task — retention + orphan cleanup"
```

---

### Task 4: `_tasks/compact.py` — wraps v1 `compact.compact_all()`

**Files:**
- Create: `src/mnemosyne/_tasks/compact.py`
- Test: `tests/v2/test_compact_task.py`

Wraps the existing v1 `compact.compact_all()` function as a scheduled task. Default interval 24h. No new logic — this just makes compact runnable from the scheduler.

- [ ] **Step 4.1: Write failing test**

```python
# tests/v2/test_compact_task.py
from __future__ import annotations
import json, pytest
from mnemosyne import paths, layers
from mnemosyne._tasks import compact as compact_task


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def test_run_compact_emits_event(monkeypatch):
    """Stub v1 compact_all to confirm it's called and event recorded.

    v1's compact_all returns list[CompactionStats] (verified at
    src/mnemosyne/compact.py:471). We just count list length.
    """
    called = {"n": 0}
    def fake_compact_all(*args, **kwargs):
        called["n"] += 1
        # Return 3 sentinel stat objects — only their count matters
        return [object(), object(), object()]
    monkeypatch.setattr("mnemosyne.compact.compact_all", fake_compact_all)

    compact_task.run()

    assert called["n"] == 1
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "compact_completed"
    assert last["files_compacted"] == 3


def test_run_compact_handles_failure(monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("disk error")
    monkeypatch.setattr("mnemosyne.compact.compact_all", boom)

    # run() should not raise (best-effort)
    compact_task.run()
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "compact_failed"


def test_default_task():
    t = compact_task.default_task()
    assert t.name == "compact"
    assert t.min_interval_seconds > 0
```

- [ ] **Step 4.2: Run — verify red**

```bash
pytest tests/v2/test_compact_task.py -v
```

- [ ] **Step 4.3: Implement**

```python
# src/mnemosyne/_tasks/compact.py
"""Compact task — wraps v1 compact.compact_all() as a scheduled runner."""

from __future__ import annotations

from .. import events, scheduler


def run() -> None:
    """Scheduler runner: invoke v1's compact pipeline. Best-effort.

    v1's compact_all returns `list[CompactionStats]` (one entry per file
    attempted). Count the list length for the event payload.
    """
    try:
        from .. import compact as _compact
        result = _compact.compact_all()
        files_compacted = len(result) if isinstance(result, list) else 0
        events.emit("compact_completed", files_compacted=files_compacted)
    except Exception as exc:  # noqa: BLE001
        events.emit("compact_failed", error=str(exc))


def default_task() -> scheduler.ScheduledTask:
    return scheduler.ScheduledTask(
        name="compact",
        min_interval_seconds=24 * 3600.0,
        gate_fns=[],
        runner=run,
    )
```

- [ ] **Step 4.4: Run — verify green**

```bash
pytest tests/v2/test_compact_task.py -v
```

- [ ] **Step 4.5: Commit**

```bash
git add src/mnemosyne/_tasks/compact.py
git add -f tests/v2/test_compact_task.py
git commit -m "feat(v2-beta): add compact task — wraps v1 compact_all"
```

---

## Phase 3 — β agent infrastructure

### Task 5: `_beta_prompt.py` — 4-phase dream consolidation template

**Files:**
- Create: `src/mnemosyne/_beta_prompt.py`
- Test: `tests/v2/test_beta_prompt.py`

Builds the dream consolidation prompt per spec §4.4 (chapter 5.4): 4-phase agent walkthrough (Orient → Gather → Consolidate → Prune). Recent session IDs and project slug are interpolated. Fixed template — not user-configurable.

- [ ] **Step 5.1: Write failing test**

```python
# tests/v2/test_beta_prompt.py
from __future__ import annotations
import pytest
from mnemosyne import _beta_prompt as bp


def test_build_dream_prompt_4_phases():
    out = bp.build_dream_prompt(
        project_slug="my-app",
        today_iso="2026-04-30",
        session_ids=["s1", "s2", "s3"],
    )
    assert "my-app" in out
    assert "2026-04-30" in out
    # 4 phases must appear
    assert "Orient" in out or "orient" in out.lower()
    assert "Gather" in out or "gather" in out.lower()
    assert "Consolidate" in out or "consolidate" in out.lower()
    assert "Prune" in out or "prune" in out.lower()
    # Tool list mentioned
    assert "list_memories" in out
    assert "read_memory" in out
    assert "search_memory" in out
    assert "write_memory" in out
    assert "supersede" in out
    assert "prune_index" in out
    # Sessions are listed
    assert "s1" in out and "s3" in out


def test_build_dream_prompt_no_sessions():
    """Empty session list still produces a valid prompt."""
    out = bp.build_dream_prompt(
        project_slug="empty",
        today_iso="2026-04-30",
        session_ids=[],
    )
    assert "empty" in out


def test_build_dream_prompt_constraints_listed():
    out = bp.build_dream_prompt(
        project_slug="x",
        today_iso="2026-04-30",
        session_ids=[],
    )
    # Project-only writes; max turns; cost cap; secret prohibition
    assert 'layer="project"' in out or "project layer" in out
    assert "secret" in out.lower() or "API key" in out
```

- [ ] **Step 5.2: Run — verify red**

```bash
pytest tests/v2/test_beta_prompt.py -v
```

- [ ] **Step 5.3: Implement**

```python
# src/mnemosyne/_beta_prompt.py
"""β dream consolidation prompt template — 4-phase agent walkthrough.

Per spec §4.4 (chapter 5.4): the dream agent reads recent session notes,
consolidates new facts into project memories, supersedes outdated ones,
and prunes the .index.md to fit caps.

Prompt is INTENTIONALLY fixed. Customizing it per-call opens behavior drift.
Configurable knobs are structured ([beta].min_confidence, max_turns, etc.).
"""

from __future__ import annotations


_PROMPT_TEMPLATE = """\
# Dream: Project `{project_slug}` Consolidation

You are performing a dream — a reflective pass over the project's memory
files. Synthesize what you've learned recently into durable, well-organized
memories so that future sessions can orient quickly.

## Today
{today_iso}

## Available tools
- `list_memories(layer)` → list of (filename, description)
- `read_memory(path)` → full file content
- `search_memory(query, top_k=10)` → list of relevant entries
- `write_memory(path, content, tags, confidence)` → write to project layer
- `supersede(old_id, new_content, reason)` → replace outdated entry
- `prune_index(line_indices)` → drop specified lines from .index.md

## Phase 1 — Orient
- Call `list_memories("project")` to see what's already there
- Call `read_memory(".index.md")` to read the index
- Skim 3-5 most-recently-touched topic files

## Phase 2 — Gather recent signal
{sessions_block}

For each session above, decide whether its notes contain durable facts not
already in project memories. Use `search_memory(...)` to verify novelty.

## Phase 3 — Consolidate
- Merge new signal into existing topic files via `supersede(...)` when
  outdated, or `write_memory(...)` for genuinely new facts.
- Convert relative dates ("yesterday") to absolute ({today_iso}).
- Confidence ≥ 0.6 only (lower than α since you have more context).

## Phase 4 — Prune & index
- Trim .index.md to ≤200 lines AND ≤25KB via `prune_index(line_indices)`.
- Demote verbose index lines (>200 chars) — move detail to topic file,
  shorten line.
- Remove pointers to stale/superseded memories.

## Constraints
- All writes constrained to `layer="project"` (no user-layer promotion in v2.0).
- All writes pass through secrets scanner + permissions check automatically.
- Do NOT write secrets (API keys, tokens, passwords, OAuth, .env values).
- maxTurns is bounded; if you can't finish, summarize what was done and exit.
"""

_NO_SESSIONS_HINT = "*(No recent sessions touched since last dream — skim existing memories for stale facts only.)*"


def build_dream_prompt(
    *,
    project_slug: str,
    today_iso: str,
    session_ids: list[str],
) -> str:
    if session_ids:
        sessions_block = "Recent session IDs (touched since last dream):\n" + "\n".join(
            f"- {sid}" for sid in session_ids
        )
    else:
        sessions_block = _NO_SESSIONS_HINT
    return _PROMPT_TEMPLATE.format(
        project_slug=project_slug,
        today_iso=today_iso,
        sessions_block=sessions_block,
    )
```

- [ ] **Step 5.4: Run — verify green**

```bash
pytest tests/v2/test_beta_prompt.py -v
```

- [ ] **Step 5.5: Commit**

```bash
git add src/mnemosyne/_beta_prompt.py
git add -f tests/v2/test_beta_prompt.py
git commit -m "feat(v2-beta): add dream consolidation prompt template"
```

---

### Task 6: `_beta_agent.py` — mini agent loop (multi-turn LLM + tool dispatch)

**Files:**
- Create: `src/mnemosyne/_beta_agent.py`
- Test: `tests/v2/test_beta_agent.py`

Implements a maxTurns-bounded agent loop. Each turn: LLM produces tool calls (or final stop signal); dispatch each tool; assemble tool_results; feed back to LLM; repeat. Tracks cumulative input/output tokens for cost cap. `_invoke_beta_llm` is the single monkeypatchable indirection point.

- [ ] **Step 6.1: Write failing test**

```python
# tests/v2/test_beta_agent.py
from __future__ import annotations
import pytest
from mnemosyne import _beta_agent as ba, cost


def test_single_turn_no_tools(monkeypatch):
    """LLM returns no tool calls → loop exits after 1 turn."""
    def fake_llm(messages, model, tools):
        return {"tool_calls": [], "input_tokens": 100, "output_tokens": 20, "stop": True}
    monkeypatch.setattr(ba, "_invoke_beta_llm", fake_llm)

    result = ba.run_beta_agent(
        prompt="hi",
        model="claude-sonnet-4-6",
        max_turns=5,
        cost_cap_usd=0.50,
        tool_handlers={"noop": lambda **kw: "ok"},
    )
    assert result.turns == 1
    assert result.total_tool_calls == 0
    assert not result.cost_capped


def test_multi_turn_dispatches_tools(monkeypatch):
    """LLM returns tool calls; agent dispatches them and feeds results back."""
    turn_count = {"n": 0}
    def fake_llm(messages, model, tools):
        turn_count["n"] += 1
        if turn_count["n"] == 1:
            return {
                "tool_calls": [{"name": "noop", "args": {"x": 1}, "id": "tc1"}],
                "input_tokens": 50, "output_tokens": 10, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 50, "output_tokens": 5, "stop": True}

    monkeypatch.setattr(ba, "_invoke_beta_llm", fake_llm)

    handler_calls = []
    def noop_handler(**kw):
        handler_calls.append(kw)
        return "did the thing"

    result = ba.run_beta_agent(
        prompt="hi",
        model="claude-sonnet-4-6",
        max_turns=5,
        cost_cap_usd=0.50,
        tool_handlers={"noop": noop_handler},
    )
    assert result.turns == 2
    assert result.total_tool_calls == 1
    assert handler_calls == [{"x": 1}]


def test_max_turns_caps(monkeypatch):
    """Even if LLM never says stop=True, agent halts at max_turns."""
    def loop_llm(messages, model, tools):
        return {
            "tool_calls": [{"name": "noop", "args": {}, "id": "x"}],
            "input_tokens": 100, "output_tokens": 10, "stop": False,
        }
    monkeypatch.setattr(ba, "_invoke_beta_llm", loop_llm)

    result = ba.run_beta_agent(
        prompt="hi",
        model="claude-sonnet-4-6",
        max_turns=3,
        cost_cap_usd=10.0,
        tool_handlers={"noop": lambda **kw: "x"},
    )
    assert result.turns == 3
    assert result.max_turns_reached


def test_cost_cap_halts(monkeypatch):
    """Cumulative cost > cap → agent stops mid-loop."""
    def expensive_llm(messages, model, tools):
        return {
            "tool_calls": [{"name": "noop", "args": {}, "id": "x"}],
            "input_tokens": 1_000_000, "output_tokens": 0, "stop": False,
        }
    monkeypatch.setattr(ba, "_invoke_beta_llm", expensive_llm)

    result = ba.run_beta_agent(
        prompt="hi",
        model="claude-haiku-4-5",  # input $1/MTok → $1 per call
        max_turns=10,
        cost_cap_usd=0.05,
        tool_handlers={"noop": lambda **kw: "x"},
    )
    # First call already exceeds cap → halts after 1 turn
    assert result.turns == 1
    assert result.cost_capped


def test_unknown_tool_returns_error_to_llm(monkeypatch):
    """LLM calls a tool not in handlers → agent reports error in tool_result."""
    seen_messages = []
    def llm(messages, model, tools):
        seen_messages.append(list(messages))
        if len(seen_messages) == 1:
            return {
                "tool_calls": [{"name": "ghost", "args": {}, "id": "g"}],
                "input_tokens": 10, "output_tokens": 5, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 10, "output_tokens": 5, "stop": True}
    monkeypatch.setattr(ba, "_invoke_beta_llm", llm)

    result = ba.run_beta_agent(
        prompt="hi", model="claude-sonnet-4-6",
        max_turns=5, cost_cap_usd=10.0,
        tool_handlers={},
    )
    # Second turn's input messages should contain a tool_result with error text
    assert any(
        "unknown_tool" in str(m).lower() or "unknown tool" in str(m).lower()
        for m in seen_messages[1]
    )
```

- [ ] **Step 6.2: Run — verify red**

```bash
pytest tests/v2/test_beta_agent.py -v
```

- [ ] **Step 6.3: Implement**

```python
# src/mnemosyne/_beta_agent.py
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
    """
    try:
        import litellm
    except ImportError:
        return {"tool_calls": [], "input_tokens": 0, "output_tokens": 0, "stop": True}

    # Plan B placeholder: actual litellm wiring is in the test path via
    # monkeypatch; production wiring lands in v2.0-integrations together with
    # the API-key resolution paths used by α. For now this returns stop=True
    # so production execution exits cleanly without making HTTP calls.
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

        # Append assistant message + tool_result blocks for next turn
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
```

- [ ] **Step 6.4: Run — verify green**

```bash
pytest tests/v2/test_beta_agent.py -v
```

- [ ] **Step 6.5: Commit**

```bash
git add src/mnemosyne/_beta_agent.py
git add -f tests/v2/test_beta_agent.py
git commit -m "feat(v2-beta): add mini agent loop — multi-turn + tool dispatch + cost cap"
```

---

### Task 7: β tools — `list_memories`, `read_memory`, `search_memory` (read-only)

**Files:**
- Modify: `src/mnemosyne/_beta_agent.py` (add tool functions)
- Test: `tests/v2/test_beta_tools_read.py`

Three read-only tools that the dream agent calls. They directly use foundation/v1 modules (`layers`, `_files.read_file`, `retrieval.agentic.search`).

- [ ] **Step 7.1: Write failing test**

```python
# tests/v2/test_beta_tools_read.py
from __future__ import annotations
import pytest
from mnemosyne import _beta_agent as ba, layers, Mnemosyne


@pytest.fixture
def m_with_data(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    m = Mnemosyne()
    m.write("topic-foo.md", "the foo is bar", description="foo notes", tags=["x"])
    m.write("topic-baz.md", "baz exists", description="baz notes", tags=["y"])
    return m


def test_tool_list_memories_project(m_with_data):
    items = ba.tool_list_memories(layer="project", slug="abc")
    # Returns list of {filename, description}
    assert isinstance(items, list)
    # Plan B initial: project_memory_dir(slug="abc") doesn't exist (writes
    # went to v1 memory_dir pre-redirect). The tool just walks layers root —
    # so for "abc" slug with no files, returns [].
    # In real usage caller passes the actual slug whose memory dir has files.


def test_tool_list_memories_uses_correct_dir(m_with_data, monkeypatch):
    """Stub layers.project_memory_dir to return the v1 dir so we can verify
    the tool reads from the right place."""
    from mnemosyne import paths as _paths
    actual_dir = _paths.memory_dir()
    monkeypatch.setattr(layers, "project_memory_dir", lambda slug: actual_dir)

    items = ba.tool_list_memories(layer="project", slug="anything")
    names = [i["filename"] for i in items]
    assert "topic-foo.md" in names


def test_tool_read_memory(m_with_data, monkeypatch):
    from mnemosyne import paths as _paths
    actual_dir = _paths.memory_dir()
    monkeypatch.setattr(layers, "project_memory_dir", lambda slug: actual_dir)

    content = ba.tool_read_memory(slug="x", path="topic-foo.md")
    assert "the foo is bar" in content


def test_tool_read_memory_missing(monkeypatch, tmp_path):
    """Reading a nonexistent file returns an error string."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    out = ba.tool_read_memory(slug="x", path="nope.md")
    assert "error" in out.lower() or "not found" in out.lower()


def test_tool_search_memory(m_with_data, monkeypatch):
    """tool_search_memory delegates to v1 retrieval."""
    hits = ba.tool_search_memory(mnemosyne_instance=m_with_data, query="foo", top_k=5)
    assert isinstance(hits, list)
    # Should find topic-foo.md based on content "the foo is bar"
    assert any(
        "foo" in (h.get("path") or h.get("snippet") or h.get("content") or "")
        for h in hits
    )
```

- [ ] **Step 7.2: Run — verify red**

```bash
pytest tests/v2/test_beta_tools_read.py -v
```

- [ ] **Step 7.3: Implement (append to `_beta_agent.py`)**

```python
# src/mnemosyne/_beta_agent.py — append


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
```

- [ ] **Step 7.4: Run — verify green**

```bash
pytest tests/v2/test_beta_tools_read.py -v
```

- [ ] **Step 7.5: Commit**

```bash
git add src/mnemosyne/_beta_agent.py
git add -f tests/v2/test_beta_tools_read.py
git commit -m "feat(v2-beta): add β read tools — list_memories / read_memory / search_memory"
```

---

### Task 8: β tools — `write_memory`, `supersede`, `prune_index` (write)

**Files:**
- Modify: `src/mnemosyne/_beta_agent.py`
- Test: `tests/v2/test_beta_tools_write.py`

Three write tools. `write_memory` uses the same path as α's `apply_results` (direct write to `layers.project_memory_dir(slug)/path` + FTS sync), but with caller="beta" for the permissions gate. `supersede` wraps `entries.supersede_entry`. `prune_index` modifies `.index.md` by removing specified line indices.

- [ ] **Step 8.1: Write failing test**

```python
# tests/v2/test_beta_tools_write.py
from __future__ import annotations
import json, pytest
from mnemosyne import _beta_agent as ba, layers, paths


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs(slug="abc")
    yield


def test_tool_write_memory_project_layer():
    result = ba.tool_write_memory(
        slug="abc", path="topic-newfact.md",
        content="this is a fact",
        tags=["t"], confidence=0.8,
    )
    assert "ok" in result.lower() or "written" in result.lower()
    target = layers.project_memory_dir("abc") / "topic-newfact.md"
    assert target.exists()


def test_tool_write_memory_secret_blocked():
    """Secret scanner rejects."""
    result = ba.tool_write_memory(
        slug="abc", path="topic-leak.md",
        content=f"key=ghp_{'a' * 36}",
        tags=[], confidence=0.9,
    )
    assert "secret" in result.lower() or "blocked" in result.lower()
    target = layers.project_memory_dir("abc") / "topic-leak.md"
    assert not target.exists()
    # Event recorded
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "beta_secret_blocked" in kinds


def test_tool_write_memory_low_confidence_blocked():
    """confidence < min_confidence rejects."""
    result = ba.tool_write_memory(
        slug="abc", path="topic-lowc.md",
        content="x", tags=[], confidence=0.3,
        min_confidence=0.6,
    )
    assert "confidence" in result.lower() or "skipped" in result.lower()


def test_tool_supersede_calls_v1(monkeypatch):
    """tool_supersede delegates to entries.supersede_entry."""
    called = {"n": 0, "args": None}
    def fake_supersede(conn, **kw):
        called["n"] += 1
        called["args"] = kw
        return "new-entry-id"
    monkeypatch.setattr("mnemosyne.store.entries.supersede_entry", fake_supersede)

    # Need a file to supersede in
    pmem = layers.project_memory_dir("abc")
    (pmem / "topic-x.md").write_text("---\ndescription: x\ntags: []\n---\n")

    result = ba.tool_supersede(
        slug="abc", path="topic-x.md",
        old_id="oldid", new_content="updated",
        reason="superseded",
    )
    assert called["n"] == 1
    assert called["args"]["old_entry_id"] == "oldid"
    assert "supersede" in result.lower() or "ok" in result.lower()


def test_tool_prune_index_drops_lines():
    pmem = layers.project_memory_dir("abc")
    index = pmem / ".index.md"
    index.write_text("- A\n- B\n- C\n- D\n")

    result = ba.tool_prune_index(slug="abc", line_indices=[1, 3])  # drop B and D
    assert index.read_text() == "- A\n- C\n"
    assert "pruned" in result.lower() or "ok" in result.lower()


def test_tool_prune_index_no_index():
    """Missing .index.md returns benign error string."""
    result = ba.tool_prune_index(slug="nonexistent", line_indices=[0])
    assert "error" in result.lower() or "not found" in result.lower()


def test_tool_write_memory_permission_blocked():
    """Layer not allowed for caller='beta' (e.g., user layer) rejected."""
    result = ba.tool_write_memory(
        slug="abc", path="user-x.md",
        content="x", tags=[], confidence=0.9,
        layer="user",
    )
    assert "permission" in result.lower() or "blocked" in result.lower()
```

- [ ] **Step 8.2: Run — verify red**

```bash
pytest tests/v2/test_beta_tools_write.py -v
```

- [ ] **Step 8.3: Implement (append to `_beta_agent.py`)**

```python
# src/mnemosyne/_beta_agent.py — append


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
```

- [ ] **Step 8.4: Run — verify green**

```bash
pytest tests/v2/test_beta_tools_write.py -v
```

- [ ] **Step 8.5: Commit**

```bash
git add src/mnemosyne/_beta_agent.py
git add -f tests/v2/test_beta_tools_write.py
git commit -m "feat(v2-beta): add β write tools — write_memory / supersede / prune_index"
```

---

## Phase 4 — Dream task

### Task 9: `_tasks/dream.py` — orchestrator

**Files:**
- Create: `src/mnemosyne/_tasks/dream.py`
- Test: `tests/v2/test_dream_task.py`

Glues everything: gathers session IDs touched since last dream, builds the prompt, acquires `project_<slug>.lock` (mutex with α), runs the β agent with bound tools, emits events. Default schedule: every 24h, gated on `dream_min_sessions ≥ 5` recent sessions.

- [ ] **Step 9.1: Write failing test**

```python
# tests/v2/test_dream_task.py
from __future__ import annotations
import json, time, pytest
from mnemosyne import paths, layers, session as session_mod, _beta_agent as ba
from mnemosyne._tasks import dream as dream_task


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs(slug="abc")
    yield


def _seed_sessions(slug: str, n: int):
    sids = []
    for i in range(n):
        sid = f"sess-{i}"
        s = session_mod.start_session(session_id=sid, project_slug=slug)
        s.append_note(f"note from session {i}\n")
        sids.append(sid)
    return sids


def test_run_dream_no_sessions_emits_skip():
    """No sessions → dream emits skip event, no agent call."""
    dream_task.run_for_slug(slug="abc", min_sessions=5)
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "dream_skipped_insufficient_sessions" in kinds


def test_run_dream_gathers_sessions(monkeypatch):
    """With ≥ min_sessions, dream runs the agent."""
    _seed_sessions("abc", 5)
    captured = {}
    def fake_agent(*, prompt, model, max_turns, cost_cap_usd, tool_handlers):
        captured["prompt"] = prompt
        captured["max_turns"] = max_turns
        return ba.BetaAgentResult(turns=2, total_tool_calls=1)
    monkeypatch.setattr(ba, "run_beta_agent", fake_agent)

    dream_task.run_for_slug(slug="abc", min_sessions=5)
    assert "prompt" in captured  # agent was actually called
    # Prompt mentions all 5 sessions
    for i in range(5):
        assert f"sess-{i}" in captured["prompt"]


def test_run_dream_acquires_project_lock(monkeypatch):
    """run_for_slug must hold project_<slug>.lock during agent run."""
    _seed_sessions("abc", 5)
    seen_lock_state = {}

    def fake_agent(*, prompt, model, max_turns, cost_cap_usd, tool_handlers):
        from mnemosyne import locks
        from mnemosyne.layers import locks_dir
        # When we're running, the project lock should be held (mtime ~ now)
        lock_path = locks_dir() / "project_abc.lock"
        seen_lock_state["exists"] = lock_path.exists()
        seen_lock_state["fresh"] = (
            time.time() * 1000.0 - locks.read_lock_mtime(lock_path)
        ) < 10_000  # within 10s
        return ba.BetaAgentResult(turns=1)
    monkeypatch.setattr(ba, "run_beta_agent", fake_agent)

    dream_task.run_for_slug(slug="abc", min_sessions=5)
    assert seen_lock_state.get("exists") is True
    assert seen_lock_state.get("fresh") is True


def test_run_dream_emits_completed(monkeypatch):
    _seed_sessions("abc", 5)
    monkeypatch.setattr(ba, "run_beta_agent", lambda **kw: ba.BetaAgentResult(turns=2, total_tool_calls=3))

    dream_task.run_for_slug(slug="abc", min_sessions=5)
    lines = paths.events_path().read_text().strip().splitlines()
    last = json.loads(lines[-1])
    assert last["kind"] == "dream_completed"
    assert last["slug"] == "abc"
    assert last["turns"] == 2


def test_default_task():
    t = dream_task.default_task()
    assert t.name == "dream"
    assert t.min_interval_seconds > 0
```

- [ ] **Step 9.2: Run — verify red**

```bash
pytest tests/v2/test_dream_task.py -v
```

- [ ] **Step 9.3: Implement**

```python
# src/mnemosyne/_tasks/dream.py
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
            # For Plan B: include all recent sessions; per-slug filter could
            # come later via meta.project_slug check.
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
            # Build tool handlers — needs a Mnemosyne instance for search_memory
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
    blocking dream for a full 24h regardless of session accumulation. With
    the gate, dream.lock mtime stays at last-real-dream until SOMETHING is
    actually ready to consolidate."""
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
```

- [ ] **Step 9.4: Run — verify green**

```bash
pytest tests/v2/test_dream_task.py -v
```

- [ ] **Step 9.5: Commit**

```bash
git add src/mnemosyne/_tasks/dream.py
git add -f tests/v2/test_dream_task.py
git commit -m "feat(v2-beta): add dream task — β agent + project lock + session gather"
```

---

## Phase 5 — Wire & E2E

### Task 10: register defaults + wire `Mnemosyne.__init__` to call `scheduler.tick()`

**Files:**
- Modify: `src/mnemosyne/scheduler.py` — add `register_defaults()` helper
- Modify: `src/mnemosyne/__init__.py` — call `scheduler.tick()` from `Mnemosyne.__init__`
- Test: `tests/v2/test_scheduler_integration.py`

`register_defaults()` registers freshness, prune_session, compact, dream tasks via each module's `default_task()` factory. Idempotent. `Mnemosyne.__init__` calls `scheduler.register_defaults() + scheduler.tick()` after migration runs (cheap stat per construction; gates handle the actual fire decision).

- [ ] **Step 10.1: Write failing test**

```python
# tests/v2/test_scheduler_integration.py
from __future__ import annotations
import pytest
from mnemosyne import Mnemosyne, scheduler


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    scheduler._REGISTRY.clear()
    return Mnemosyne()


def test_init_registers_default_tasks(m):
    """After Mnemosyne() construction, the default tasks are registered."""
    assert "freshness" in scheduler._REGISTRY
    assert "prune_session" in scheduler._REGISTRY
    assert "compact" in scheduler._REGISTRY
    assert "dream" in scheduler._REGISTRY


def test_register_defaults_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    scheduler._REGISTRY.clear()
    scheduler.register_defaults()
    n_first = len(scheduler._REGISTRY)
    scheduler.register_defaults()
    n_second = len(scheduler._REGISTRY)
    assert n_first == n_second


def test_init_does_not_block_on_tick(monkeypatch, tmp_path):
    """Mnemosyne() construction must complete quickly even with tasks registered."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    scheduler._REGISTRY.clear()

    import time as _t
    start = _t.time()
    Mnemosyne()
    elapsed = _t.time() - start
    assert elapsed < 2.0  # generous; should be much less in practice
```

- [ ] **Step 10.2: Run — verify red**

```bash
pytest tests/v2/test_scheduler_integration.py -v
```

- [ ] **Step 10.3: Implement**

(a) Append to `src/mnemosyne/scheduler.py`:

```python
def register_defaults() -> None:
    """Idempotently register the 4 built-in v2.0-beta tasks."""
    from ._tasks import freshness as _f
    from ._tasks import prune_session as _ps
    from ._tasks import compact as _c
    from ._tasks import dream as _d
    for factory in (_f.default_task, _ps.default_task, _c.default_task, _d.default_task):
        t = factory()
        if t.name not in _REGISTRY:
            register_task(t)
```

(b) Modify `src/mnemosyne/__init__.py: Mnemosyne.__init__`. After the existing v2 layer init block (lines ~53-59), add:

```python
        # v2 scheduler: register default tasks + best-effort tick.
        # tick() is cheap when nothing is due (one stat per task); when due,
        # tasks run synchronously in caller's thread. v2.0-beta keeps
        # `_invoke_beta_llm` as a no-op stub so dream's "synchronous in
        # __init__" cost is zero today; v2.0-integrations will wire real
        # litellm AND move the tick to a daemon thread (tracked in spec §4.5).
        # Until then, set MNEMOSYNE_SCHEDULER_INLINE=0 to skip the tick
        # entirely if a downstream consumer wires real LLM before daemonizing.
        try:
            import os as _os
            if _os.environ.get("MNEMOSYNE_SCHEDULER_INLINE", "1") != "0":
                from . import scheduler as _v2_scheduler
                _v2_scheduler.register_defaults()
                _v2_scheduler.tick()
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("mnemosyne").warning("v2 scheduler tick deferred: %s", exc)
```

- [ ] **Step 10.4: Run — verify green**

```bash
pytest tests/v2/test_scheduler_integration.py -v
pytest tests/v2/ -q  # full v2 regression
pytest tests/test_core.py -v  # v1 unchanged
```

Expected: all green. The dream task in default_task() registers but its gates ensure it doesn't actually fire on a fresh tmp_path (no sessions exist).

- [ ] **Step 10.5: Commit**

```bash
git add src/mnemosyne/scheduler.py src/mnemosyne/__init__.py
git add -f tests/v2/test_scheduler_integration.py
git commit -m "feat(v2-beta): wire Mnemosyne.__init__ to register_defaults + tick"
```

---

### Task 11: smoke E2E — scheduler runs full pipeline with mocked LLM

**Files:**
- Create: `tests/v2/test_beta_e2e.py`

End-to-end: instantiate Mnemosyne → seed sessions → mock β LLM → manually trigger dream task → verify entry written, lock mtime advanced, events recorded. Confirms scheduler + dream task + β agent + tools all integrate.

- [ ] **Step 11.1: Write the test**

```python
# tests/v2/test_beta_e2e.py
from __future__ import annotations
import json, time, pytest
from mnemosyne import (
    Mnemosyne, layers, paths, session as session_mod,
    scheduler, _beta_agent as ba,
)
from mnemosyne._tasks import dream as dream_task


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    scheduler._REGISTRY.clear()
    return Mnemosyne()


def test_beta_e2e_dream_writes_memory(m, monkeypatch):
    """Full pipeline: 5 sessions → mock LLM dream → β tool writes a memory."""
    # Seed 5 sessions
    from mnemosyne.slug import project_slug
    slug = project_slug()
    for i in range(5):
        s = session_mod.start_session(session_id=f"e2e-s{i}", project_slug=slug)
        s.append_note(f"important fact {i}: ripgrep is faster than grep\n")

    # Mock the β LLM to return a single write_memory call then stop
    turn_no = {"n": 0}
    def fake_llm(messages, model, tools):
        turn_no["n"] += 1
        if turn_no["n"] == 1:
            return {
                "tool_calls": [{
                    "name": "write_memory",
                    "args": {
                        "path": "topic-dream-note.md",
                        "content": "user prefers ripgrep, distilled by β",
                        "tags": ["preference"],
                        "confidence": 0.8,
                    },
                    "id": "tc1",
                }],
                "input_tokens": 200, "output_tokens": 50, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 50, "output_tokens": 5, "stop": True}
    monkeypatch.setattr(ba, "_invoke_beta_llm", fake_llm)

    dream_task.run_for_slug(slug=slug, min_sessions=5, max_turns=5,
                            cost_cap_usd=0.50, model="claude-sonnet-4-6")

    # File written
    target = layers.project_memory_dir(slug) / "topic-dream-note.md"
    assert target.exists(), f"expected {target} to exist"

    # Events: dream_started + beta_committed + dream_completed
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    for required in ("dream_started", "beta_committed", "dream_completed"):
        assert required in kinds, f"missing event {required!r} in {kinds}"


def test_beta_e2e_dream_skips_when_too_few_sessions(m, monkeypatch):
    """< min_sessions → dream skips, no LLM call."""
    monkeypatch.setattr(ba, "_invoke_beta_llm", lambda *a, **kw: pytest.fail("LLM should not be called"))

    dream_task.run_for_slug(slug="empty-slug", min_sessions=5)

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "dream_skipped_insufficient_sessions" in kinds


def test_beta_e2e_dream_secret_blocked(m, monkeypatch):
    """LLM emits a write with a secret → β tool rejects it; dream still completes."""
    from mnemosyne.slug import project_slug
    slug = project_slug()
    for i in range(5):
        s = session_mod.start_session(session_id=f"sec-{i}", project_slug=slug)
        s.append_note(f"some note {i}\n")

    def fake_llm(messages, model, tools):
        if not any(m.get("role") == "tool" for m in messages):
            return {
                "tool_calls": [{
                    "name": "write_memory",
                    "args": {
                        "path": "topic-leak.md",
                        "content": f"key=ghp_{'a' * 36}",
                        "confidence": 0.9,
                    },
                    "id": "tc1",
                }],
                "input_tokens": 100, "output_tokens": 30, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 30, "output_tokens": 5, "stop": True}
    monkeypatch.setattr(ba, "_invoke_beta_llm", fake_llm)

    dream_task.run_for_slug(slug=slug, min_sessions=5, max_turns=5,
                            cost_cap_usd=0.50, model="claude-sonnet-4-6")

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "beta_secret_blocked" in kinds
    assert "dream_completed" in kinds
    target = layers.project_memory_dir(slug) / "topic-leak.md"
    assert not target.exists()
```

- [ ] **Step 11.2: Run — verify green**

```bash
pytest tests/v2/test_beta_e2e.py -v
```

(Should pass without further implementation; this exercises Tasks 1-10.)

- [ ] **Step 11.3: Run full sweep**

```bash
pytest tests/ -q
```

Expected: 350 (v2.0-alpha baseline) + ~50 (β tests) ≈ ~400 passed.

- [ ] **Step 11.4: Commit**

```bash
git add -f tests/v2/test_beta_e2e.py
git commit -m "test(v2-beta): smoke E2E — dream pipeline writes memory with mocked LLM"
```

---

### Task 12: regression sweep + lint cleanup

**Files:** various

- [ ] **Step 12.1: Full pytest**

```bash
pytest tests/ -v --tb=short
```

If anything regresses: STOP and diagnose. Most likely cause: scheduler tick during Mnemosyne() init triggers a real task (e.g., dream) that wasn't mocked. Use `@superpowers:systematic-debugging`.

- [ ] **Step 12.2: Lint autofix**

```bash
ruff check src/mnemosyne tests/v2 --select F401,F811,F841 --fix
ruff check src/mnemosyne tests/v2 --select F401,F811,F841 --statistics
```

- [ ] **Step 12.3: Final test sweep**

```bash
pytest tests/ -q
```

- [ ] **Step 12.4: Commit (only if there's something to commit)**

```bash
git status
git add -f src/mnemosyne tests/v2
git commit -m "chore(v2-beta): lint cleanup sweep"
```

---

### Task 13: bump version + CHANGELOG

**Files:**
- Modify: `pyproject.toml`
- Modify: `src/mnemosyne/__init__.py` (`__version__`)
- Modify: `tests/test_core.py` (version assertion)
- Modify: `CHANGELOG.md`

- [ ] **Step 13.1: Bump versions**

`pyproject.toml`: `version = "2.0.0a3"`
`src/mnemosyne/__init__.py`: `__version__ = "2.0.0a3"`
`tests/test_core.py`: `assert __version__ == "2.0.0a3"`

- [ ] **Step 13.2: Append CHANGELOG entry**

Insert before the existing `## [2.0.0a2]` heading:

```markdown
## [2.0.0a3] — 2026-04-30 (v2.0-beta)

β cold path lands. Embedded scheduler runs maintenance tasks between agent
turns; dream consolidation reviews recent sessions and updates project
memories via a multi-turn agent loop with a 6-tool surface.

### Added
- `scheduler.py` — task registry + `tick()` (lock-file-as-mtime pattern,
  port of claude-code's autoDream gate model). Tasks fire when min_interval
  has elapsed AND all gate_fns pass; cross-process mutex via FileLock; fail-
  safe rollback on runner exception.
- 4 built-in scheduled tasks:
  - `freshness` (every 6h) — recompute hotness across all entries via v1
    `hotness.compute_hotness`. No LLM.
  - `prune_session` (every 24h) — delete `sessions/<sid>/` with `ended_at`
    older than `[scheduler].session_retention_days` (default 7) plus orphan
    sessions (no `ended_at` but mtime > `orphan_session_days`, default 30).
  - `compact` (every 24h) — wraps v1 `compact.compact_all()`.
  - `dream` (every 24h) — β consolidation; gated on ≥5 recent sessions.
- `_beta_agent.py` — multi-turn mini agent loop with tool dispatch.
  maxTurns=5, cost cap (default $0.50/project), `_invoke_beta_llm`
  monkeypatchable indirection for tests.
- 6 dream tools: `list_memories`, `read_memory`, `search_memory` (read-only;
  delegate to v1 retrieval), `write_memory`, `supersede`, `prune_index`
  (project-layer writes, all through 3 gates: permissions/secrets/confidence).
- `_beta_prompt.py` — fixed 4-phase consolidation template (Orient → Gather
  → Consolidate → Prune).
- `_tasks/dream.py` — orchestrator: gathers session IDs touched since last
  `dream.lock` mtime, builds prompt, acquires `project_<slug>.lock` (mutex
  with α), runs β agent, emits events (`dream_started`/`completed`/
  `failed`/`skipped_insufficient_sessions`/`lock_timeout`).
- New events: `scheduler_task_fired` / `_failed`, `freshness_recomputed`,
  `prune_session_completed`, `compact_completed` / `_failed`, `dream_*`,
  `beta_committed` / `_secret_blocked` / `_permission_blocked` /
  `_low_confidence` / `_apply_failed` / `_superseded` / `_supersede_failed` /
  `_index_pruned` / `_index_prune_failed`.
- `Mnemosyne.__init__` now calls `scheduler.register_defaults() +
  scheduler.tick()` after migration. Cheap when nothing is due; due tasks
  run synchronously in caller's thread.

### Changed
- `_AlphaState.lock` and `dream.lock` / `project_<slug>.lock` interaction:
  α's `dispatch_async` uses an in-process Threading.Lock; β's `dream` uses
  a cross-process FileLock on `project_<slug>.lock` shared with α's writes
  via the SDK. Same-project α + β writes serialize correctly via the file
  lock; v2.0-integrations will revisit if a daemon needs additional gating.

### Not in this release (deferred)
- Cross-process daemon for non-agent-driven scheduler ticks → v2.0-integrations
- `setup-claude-code` / hook CLI / new MCP tools → v2.0-integrations
- `consolidate_now` MCP tool / manual β trigger CLI → v2.0-integrations
- User-layer FTS indexing / user-layer auto promotion → still deferred
```

- [ ] **Step 13.3: Verify**

```bash
python3.11 -c "import mnemosyne; print(mnemosyne.__version__)"
pytest tests/ -q
```

Expected: `2.0.0a3`; all tests green.

- [ ] **Step 13.4: Commit**

```bash
git add pyproject.toml src/mnemosyne/__init__.py tests/test_core.py
git add -f CHANGELOG.md
git commit -m "chore(v2-beta): bump version to 2.0.0a3 + CHANGELOG"
```

---

## Definition of Done — v2.0-beta

All of the following must be true:

- [ ] All 13 tasks committed on `v2.0-beta` branch
- [ ] `pytest tests/` green (164 v1 + 136 v2-foundation + 50 v2-alpha + ~50 v2-beta ≈ 400 passed)
- [ ] `ruff check src/mnemosyne tests/v2 --select F401,F811,F841` reports 0 issues
- [ ] No real LLM calls in any β test (sentinel: every test that exercises β monkeypatches `_beta_agent._invoke_beta_llm`)
- [ ] `Mnemosyne()` instantiation registers all 4 default tasks and triggers `scheduler.tick()` (verifiable by inspecting `scheduler._REGISTRY` after construction)
- [ ] dream skips on < 5 sessions (event: `dream_skipped_insufficient_sessions`)
- [ ] dream acquires `project_<slug>.lock` during agent run (verifiable: lock file exists with fresh mtime mid-call)
- [ ] β `write_memory` blocks all 12 gitleaks rule classes (covered transitively by `secrets.py` tests + `test_beta_tools_write::test_tool_write_memory_secret_blocked`)
- [ ] β `prune_index` correctly drops specified line indices from `.index.md`
- [ ] β agent loop halts at `max_turns` even if LLM never says stop=True
- [ ] β agent loop halts when cumulative cost exceeds `cost_cap_usd`
- [ ] `pyproject.toml` version is `2.0.0a3`
- [ ] CHANGELOG entry present

---

## Notes for the executing engineer

- **Skill discipline**: TDD per task. `@superpowers:test-driven-development` is the playbook; `@superpowers:verification-before-completion` before claiming done.
- **Don't add v2.0-integrations logic**: every time you're tempted to wire a daemon, MCP tool, or Claude Code hook, that's later scope.
- **Don't refactor v1 modules**: `compact.py`, `hotness.py`, `entries.py`, `fts.py` stay as-is. β wraps them.
- **`_invoke_beta_llm` is the SINGLE indirection point**: every β test mocks this. Don't mock at deeper levels (litellm itself, or specific HTTP layers) — the test contract is the dict shape returned by `_invoke_beta_llm`.
- **Lock interaction with α**: α's `_AlphaState.lock` is an in-process `threading.Lock` for the trailing-run state machine. β's `project_<slug>.lock` is a cross-process FileLock. They are independent; α never touches the project file lock. Inside β's tool handlers, `tool_write_memory` calls `_files.atomic_write_text` which has v1's per-path threading.Lock — that's the actual shared mutex with α's writes when both run in the same process. Cross-process α + β collisions are impossible because α's worker threads live in a single process; β workers spawned by `scheduler.tick()` from a different process would correctly serialize via the `project_<slug>.lock` if needed.
- **Threading discipline**: dream runs synchronously in the caller's thread (the thread that called `Mnemosyne()` and triggered `scheduler.tick()`). For Plan B this is fine — dream is rare (24h gate). v2.0-integrations may move it to a daemon thread if frequency or duration warrants.
- **Mocking pattern**: tests `monkeypatch.setattr(_beta_agent, "_invoke_beta_llm", fake_llm)`. Production `_invoke_beta_llm` is currently a placeholder that returns stop=True (no real litellm wiring) — **this is intentional for v2.0-beta**. Real litellm wiring lands in v2.0-integrations together with the API-key resolution paths used by α. Document this clearly in CHANGELOG.
- **Commit message style**: `feat(v2-beta):`, `fix(v2-beta):`, `test(v2-beta):`, `chore(v2-beta):`. Match prior branches.
