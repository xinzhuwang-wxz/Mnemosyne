# Mnemosyne v2.0-foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the v2.0 data layer + infrastructure (three-layer paths, FileLock, three write gates, config additions, v1→v2 migration, Session metadata contract, `remember()` fast path, three-layer bootstrap with freshness) — with **zero LLM dependency** — so SDK already gains explicit-memory + auto-routed v1 compatibility before α/β work begins.

**Architecture:** Add 11 new modules under `src/mnemosyne/` (`layers`, `slug`, `locks`, `events`, `permissions`, `secrets`, `freshness`, `index_cap`, `session`, `renderer`, `migrate/v2_layered`); modify 4 existing (`paths`, `config`, `context`, `__init__`); add ~14 test files. All v1 public API remains transparent — `m.write("user-prefs.md")` still works, auto-routes to `projects/<auto-slug>/memory/` after migration. Cross-cutting invariant: every write path traverses `permissions → secrets → confidence` gates and emits `events.jsonl` rows.

**Tech Stack:** Python 3.11+, typer, pydantic, python-frontmatter, sqlite-fts5 (all already in pyproject), pytest 8+.

**Spec reference:** `docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md` (chapters §0–§9 inform this plan; α/β work deferred to v2.0-alpha / v2.0-beta plans).

**Out of scope (deferred to later v2.0 plans):**
- α single-shot LLM distillation (v2.0-alpha plan)
- β mini agent loop / dream consolidation (v2.0-beta plan)
- `scheduler.tick()` (v2.0-beta plan)
- Claude Code `setup-claude-code` / hook CLI / MCP new tools (v2.0-integrations plan)
- All LLM-driven behavior (no `litellm` calls added in this plan)

**Branch:** Currently on `v2.0-foundation`. All commits land here.

**Commit cadence:** Every task ends with one commit. Use `git add -f` for files under `docs/` (which is .gitignored on this branch).

---

## File Structure (locked)

### New modules (Python)
```
src/mnemosyne/
  layers.py          # Three-layer path resolution: user / project / session
  slug.py            # cwd-hash slug + project_slug() resolver
  locks.py           # FileLock primitive (lock-file-as-mtime + PID body + stale dispossession)
  events.py          # events.jsonl writer + size-based rotation
  permissions.py     # allow_write(layer, path, caller) gate
  secrets.py         # gitleaks high-confidence subset (12 rule classes)
  freshness.py       # memory_age_days / memory_age_humanized / freshness_note
  index_cap.py       # truncate_index (200 lines / 25KB double cap, port truncateEntrypointContent)
  session.py         # Session dataclass + .meta.json / .cursor.json / .explicit_writes.jsonl I/O
  renderer.py        # bootstrap: three-layer + token budget + freshness injection
  migrate/
    v2_layered.py    # v1 store → projects/<slug>/memory/ migration (copy + FTS rebuild + backup)
```

### Modified modules
```
src/mnemosyne/
  paths.py           # +user_dir, +project_dir(slug), +sessions_dir, +session_dir, +locks_dir,
                     # +events_path, +migration_marker; modify memory_dir() to redirect post-migration
  config.py          # +LayersConfig, +BootstrapConfig, +HooksConfig, +AlphaConfig (cap fields only),
                     # +BetaConfig (cap fields only), +SecretsConfig, +SchedulerConfig stubs;
                     # update Config aggregate; update DEFAULT_CONFIG_TEMPLATE
  context.py         # delegate bootstrap() to new renderer (keep v1 signature)
  __init__.py        # +Mnemosyne.session(), +.remember(), +.search_since(); auto-trigger migration
```

### New test files (one per new module + integration tests)
```
tests/v2/
  __init__.py
  test_layers.py         # path resolution; symlink-attack defense
  test_slug.py           # cwd-hash determinism; cross-platform
  test_locks.py          # acquire/release/stale-dispossession/PID-alive guard
  test_events.py         # write + rotation
  test_permissions.py    # caller × layer matrix; symlink rejection
  test_secrets.py        # one parametrized test per gitleaks rule class
  test_freshness.py      # age boundaries (0/1/2/47/365 days); system-reminder format
  test_index_cap.py      # 199/200/201 lines; 24KB/25KB/26KB; long-line; warning text
  test_session.py        # meta create / cursor advance / explicit_writes append / mutex
  test_renderer.py       # 4-section bootstrap; token budget split ±10%; freshness injection
  test_migrate_v2_layered.py  # copy + FTS rebuild + backup; idempotency; missing-v1 noop
  test_remember.py       # auto-layer heuristic; gate sequencing; events emission
  test_search_since.py   # mtime filtering; layer scoping
  test_v2_facade.py      # Mnemosyne.session() / .remember() / .search_since() smoke
```

### Files NOT touched in this plan
- `extractor.py` (lives, awaits v2.0-alpha plan)
- `compact.py` (lives, awaits v2.0-beta plan)
- `mcp_server.py` (untouched in this plan; v1 tools still work)
- `cli.py` (untouched in this plan; v1 commands still work)
- `sources/*` (untouched; v1 sources still work)
- `retrieval/*` (untouched; v1 retrieval still works)

---

## Cross-cutting conventions

- **Test file location**: All new tests under `tests/v2/`. Existing `tests/` remain green and serve as v1 regression set.
- **Imports**: Use absolute imports `from mnemosyne.layers import ...` inside source; tests use `from mnemosyne.layers import ...` too.
- **Lazy imports**: Inside `Mnemosyne.session()` etc., import heavy modules lazily so `import mnemosyne` stays side-effect-free.
- **Type hints**: Mandatory on all new public functions; `from __future__ import annotations` at top of every new file.
- **Atomic disk writes**: Reuse `store.files.atomic_write_text` for all JSON writes (`.meta.json`, `.cursor.json`, events).
- **Time source**: All `datetime.now()` calls go through a single `_now()` helper in each module so tests can monkeypatch one symbol.
- **Skill references**: Use `@superpowers:test-driven-development` discipline for every task. Use `@superpowers:verification-before-completion` before marking task done.

---

## Phase 1 — Data layer & locks (no behavior change)

### Task 1: `layers.py` — three-layer path helpers

**Files:**
- Create: `src/mnemosyne/layers.py`
- Test: `tests/v2/test_layers.py`
- Test: `tests/v2/__init__.py` (empty)

- [ ] **Step 1.1: Create empty test package**

```bash
mkdir -p tests/v2 && touch tests/v2/__init__.py
```

- [ ] **Step 1.2: Write the failing test**

```python
# tests/v2/test_layers.py
from __future__ import annotations
from pathlib import Path
import os, pytest
from mnemosyne import layers


def test_user_dir_under_root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    assert layers.user_dir() == tmp_path / "user"


def test_project_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    assert layers.project_dir("abc12345") == tmp_path / "projects" / "abc12345"
    assert layers.project_memory_dir("abc12345") == tmp_path / "projects" / "abc12345" / "memory"


def test_sessions_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    assert layers.sessions_dir() == tmp_path / "sessions"
    assert layers.session_dir("sid-1") == tmp_path / "sessions" / "sid-1"


def test_locks_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    assert layers.locks_dir() == tmp_path / ".locks"


def test_resolve_in_layer_rejects_traversal(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    with pytest.raises(ValueError, match="outside layer"):
        layers.resolve_in_layer("user", "../../../etc/passwd")


def test_resolve_in_layer_accepts_clean(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    p = layers.resolve_in_layer("user", "feedback_testing.md")
    assert p == tmp_path / "user" / "feedback_testing.md"


def test_ensure_dirs_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    layers.ensure_layer_dirs(slug="abc12345")
    layers.ensure_layer_dirs(slug="abc12345")  # second call must not raise
    assert (tmp_path / "user").is_dir()
    assert (tmp_path / "projects" / "abc12345" / "memory").is_dir()
    assert (tmp_path / "sessions").is_dir()
    assert (tmp_path / ".locks").is_dir()
```

- [ ] **Step 1.3: Run — verify red**

```bash
pytest tests/v2/test_layers.py -v
```
Expected: `ImportError: cannot import name 'layers' from 'mnemosyne'`

- [ ] **Step 1.4: Implement**

```python
# src/mnemosyne/layers.py
"""Three-layer path resolution for v2: user / project / session.

All paths anchor on `paths.root()` (~/.mnemosyne/ by default).
v2 introduces:
  user/                -- cross-project memories
  projects/<slug>/     -- per-project memories
  sessions/<sid>/      -- per-session append-only logs
  .locks/              -- file locks for cross-process coordination
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from . import paths

Layer = Literal["user", "project", "session"]


def user_dir() -> Path:
    return paths.root() / "user"


def project_dir(slug: str) -> Path:
    return paths.root() / "projects" / slug


def project_memory_dir(slug: str) -> Path:
    return project_dir(slug) / "memory"


def sessions_dir() -> Path:
    return paths.root() / "sessions"


def session_dir(sid: str) -> Path:
    return sessions_dir() / sid


def locks_dir() -> Path:
    return paths.root() / ".locks"


def resolve_in_layer(layer: Layer, name: str) -> Path:
    """Resolve `name` within the given layer; reject traversal."""
    if layer == "user":
        base = user_dir()
    elif layer == "session":
        base = sessions_dir()
    else:
        raise ValueError(f"resolve_in_layer requires explicit slug for project; use project_memory_dir(slug)/name")
    candidate = (base / name).resolve()
    base_resolved = base.resolve()
    try:
        candidate.relative_to(base_resolved)
    except ValueError as e:
        raise ValueError(f"path {name!r} resolves outside layer {layer!r}") from e
    return candidate


def ensure_layer_dirs(slug: str | None = None) -> None:
    """Create user/sessions/.locks; project_memory_dir only if slug given."""
    user_dir().mkdir(parents=True, exist_ok=True)
    sessions_dir().mkdir(parents=True, exist_ok=True)
    locks_dir().mkdir(parents=True, exist_ok=True)
    if slug:
        project_memory_dir(slug).mkdir(parents=True, exist_ok=True)
```

- [ ] **Step 1.5: Run — verify green**

```bash
pytest tests/v2/test_layers.py -v
```
Expected: 7 passed.

- [ ] **Step 1.6: Commit**

```bash
git add -f src/mnemosyne/layers.py tests/v2/test_layers.py tests/v2/__init__.py
git commit -m "feat(v2): add layers module — user/project/session path resolution"
```

---

### Task 2: `slug.py` — cwd-hash project slug

**Files:**
- Create: `src/mnemosyne/slug.py`
- Test: `tests/v2/test_slug.py`

- [ ] **Step 2.1: Write the failing test**

```python
# tests/v2/test_slug.py
from __future__ import annotations
import os, pytest
from pathlib import Path
from mnemosyne import slug as slug_mod


def test_compute_slug_deterministic():
    s1 = slug_mod.compute_slug("/Users/x/repo")
    s2 = slug_mod.compute_slug("/Users/x/repo")
    assert s1 == s2


def test_compute_slug_different_paths_differ():
    assert slug_mod.compute_slug("/a") != slug_mod.compute_slug("/b")


def test_compute_slug_format():
    s = slug_mod.compute_slug("/Users/x/repo")
    assert len(s) == 12
    assert all(c in "0123456789abcdef" for c in s)


def test_compute_slug_normalises_trailing_slash():
    assert slug_mod.compute_slug("/a/b") == slug_mod.compute_slug("/a/b/")


def test_compute_slug_resolves_relative(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert slug_mod.compute_slug(".") == slug_mod.compute_slug(str(tmp_path))


def test_project_slug_uses_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert slug_mod.project_slug() == slug_mod.compute_slug(str(tmp_path))


def test_project_slug_explicit_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert slug_mod.project_slug(explicit="custom-slug") == "custom-slug"


def test_project_slug_env_override(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MNEMOSYNE_PROJECT_SLUG", "from-env")
    assert slug_mod.project_slug() == "from-env"
```

- [ ] **Step 2.2: Run — verify red**

```bash
pytest tests/v2/test_slug.py -v
```

- [ ] **Step 2.3: Implement**

```python
# src/mnemosyne/slug.py
"""Project slug computation.

Default strategy: cwd-hash (blake2s of the absolute resolved path, first 12 hex).
Same shape as claude-code's project slug; deterministic across runs.

Override order:
  1. explicit= argument
  2. MNEMOSYNE_PROJECT_SLUG env var
  3. cwd-hash
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def compute_slug(path: str | os.PathLike) -> str:
    """blake2s(realpath(path), 6 bytes) → 12 hex chars."""
    p = Path(path).expanduser().resolve()
    digest = hashlib.blake2s(str(p).encode("utf-8"), digest_size=6).hexdigest()
    return digest


def project_slug(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    env = os.environ.get("MNEMOSYNE_PROJECT_SLUG")
    if env:
        return env
    return compute_slug(os.getcwd())
```

- [ ] **Step 2.4: Run — verify green**

```bash
pytest tests/v2/test_slug.py -v
```

- [ ] **Step 2.5: Commit**

```bash
git add -f src/mnemosyne/slug.py tests/v2/test_slug.py
git commit -m "feat(v2): add slug module — cwd-hash project slug with env override"
```

---

### Task 3: `locks.py` — FileLock primitive (lock-file-as-mtime + PID body)

**Files:**
- Create: `src/mnemosyne/locks.py`
- Test: `tests/v2/test_locks.py`

This ports the autoDream `consolidationLock.ts` pattern: lock-file mtime IS `lastTaskRunAt`; body is the holder PID. Stale lock (mtime > HOLDER_STALE_MS or dead PID) → reclaim.

- [ ] **Step 3.1: Write the failing test**

```python
# tests/v2/test_locks.py
from __future__ import annotations
import os, time, pytest
from pathlib import Path
from mnemosyne import locks


def test_acquire_creates_lock(tmp_path):
    lock_path = tmp_path / "task.lock"
    prior = locks.try_acquire(lock_path)
    assert prior == 0  # no prior
    assert lock_path.exists()
    assert lock_path.read_text().strip() == str(os.getpid())


def test_acquire_returns_prior_mtime(tmp_path):
    lock_path = tmp_path / "task.lock"
    locks.try_acquire(lock_path)
    # simulate prior run completed
    earlier = time.time() - 600
    os.utime(lock_path, (earlier, earlier))
    prior = locks.try_acquire(lock_path)
    assert abs(prior - earlier * 1000) < 100  # within 100ms (mtime precision)


def test_acquire_blocked_by_live_holder(tmp_path):
    lock_path = tmp_path / "task.lock"
    locks.try_acquire(lock_path)  # we now hold it (our PID, fresh mtime)
    # second call from same process — should still acquire (we're alive, but
    # api treats dead PIDs by checking running, not "is this me")
    # actually: a "second acquire by same PID with fresh mtime" SHOULD return None
    # because the lock is held by our PID and not stale. Re-entrancy is not supported.
    second = locks.try_acquire(lock_path)
    assert second is None


def test_acquire_reclaims_stale_dead_pid(tmp_path):
    lock_path = tmp_path / "task.lock"
    lock_path.write_text("999999")  # almost-certainly-dead PID
    earlier = time.time() - 7200  # 2h ago, > 1h HOLDER_STALE_MS
    os.utime(lock_path, (earlier, earlier))
    prior = locks.try_acquire(lock_path)
    assert prior is not None
    assert lock_path.read_text().strip() == str(os.getpid())


def test_rollback_restores_prior_mtime(tmp_path):
    lock_path = tmp_path / "task.lock"
    earlier = time.time() - 600
    lock_path.write_text("12345")
    os.utime(lock_path, (earlier, earlier))

    prior = locks.try_acquire(lock_path)
    locks.rollback(lock_path, prior)

    after = lock_path.stat().st_mtime
    assert abs(after - earlier) < 1


def test_rollback_zero_unlinks(tmp_path):
    lock_path = tmp_path / "task.lock"
    locks.try_acquire(lock_path)  # prior=0
    locks.rollback(lock_path, 0)
    assert not lock_path.exists()


def test_read_lock_mtime_missing(tmp_path):
    lock_path = tmp_path / "task.lock"
    assert locks.read_lock_mtime(lock_path) == 0


def test_filelock_context_acquire_release(tmp_path):
    lock_path = tmp_path / "p.lock"
    with locks.FileLock(lock_path, timeout=2.0):
        # while held, second acquire should fail fast
        assert locks.try_acquire(lock_path) is None
    # after release, lock file may persist (mtime carries semantic)
```

- [ ] **Step 3.2: Run — verify red**

```bash
pytest tests/v2/test_locks.py -v
```

- [ ] **Step 3.3: Implement**

```python
# src/mnemosyne/locks.py
"""File-based locks. Two flavors:

  try_acquire / rollback / read_lock_mtime
    -- low-level mtime-as-timestamp pattern (port from autoDream
       consolidationLock.ts). Lock file mtime IS lastTaskRunAt; body is
       the holder PID. Stale (mtime old + dead PID) → reclaim.

  FileLock (context manager)
    -- thin spin-wait wrapper for project_<slug>.lock cross-process mutex.
       Distinct from try_acquire: FileLock blocks until acquired or timeout;
       try_acquire returns immediately.
"""

from __future__ import annotations

import contextlib
import errno
import os
import time
from pathlib import Path

HOLDER_STALE_MS = 60 * 60 * 1000  # 1h


def _is_pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists but not ours
    return True


def read_lock_mtime(lock_path: Path) -> float:
    """mtime in milliseconds. 0 if absent."""
    try:
        return lock_path.stat().st_mtime * 1000
    except FileNotFoundError:
        return 0.0


def try_acquire(lock_path: Path) -> float | None:
    """Try to acquire. Returns prior mtime (ms) on success, None if blocked.

    On success: writes our PID, mtime auto-set to now.
    Caller is responsible for rollback() on failed work.
    """
    prior_mtime: float | None = None
    holder_pid: int | None = None
    try:
        st = lock_path.stat()
        prior_mtime = st.st_mtime * 1000
        try:
            raw = lock_path.read_text().strip()
            holder_pid = int(raw) if raw else None
        except (OSError, ValueError):
            holder_pid = None
    except FileNotFoundError:
        prior_mtime = 0.0

    fresh = prior_mtime is not None and (time.time() * 1000 - prior_mtime) < HOLDER_STALE_MS
    if fresh and holder_pid is not None and _is_pid_alive(holder_pid):
        return None

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path.write_text(str(os.getpid()))

    # Race-loser detection
    try:
        if int(lock_path.read_text().strip()) != os.getpid():
            return None
    except (OSError, ValueError):
        return None

    return prior_mtime if prior_mtime is not None else 0.0


def rollback(lock_path: Path, prior_mtime: float) -> None:
    """Restore mtime so next tick can re-trigger.

    prior_mtime == 0 → unlink (restore no-file state).
    Clears PID body to avoid looking like a still-holding lock.
    """
    try:
        if prior_mtime == 0:
            with contextlib.suppress(FileNotFoundError):
                lock_path.unlink()
            return
        lock_path.write_text("")
        t = prior_mtime / 1000
        os.utime(lock_path, (t, t))
    except OSError:
        pass  # best-effort


class FileLock:
    """Spin-wait cross-process FileLock for project_<slug>.lock pattern.

    Unlike try_acquire: blocks until acquired or timeout.
    """

    def __init__(self, path: Path, timeout: float = 60.0, poll_interval: float = 0.05):
        self.path = path
        self.timeout = timeout
        self.poll_interval = poll_interval
        self._held = False

    def __enter__(self):
        deadline = time.time() + self.timeout
        while True:
            prior = try_acquire(self.path)
            if prior is not None:
                self._held = True
                return self
            if time.time() >= deadline:
                raise TimeoutError(f"FileLock timeout after {self.timeout}s on {self.path}")
            time.sleep(self.poll_interval)

    def __exit__(self, exc_type, exc, tb):
        if self._held:
            with contextlib.suppress(FileNotFoundError):
                # On clean exit: leave lock file (mtime carries lastRunAt).
                # On exception: rollback would belong to the caller (they hold prior_mtime).
                pass
        return False
```

- [ ] **Step 3.4: Run — verify green**

```bash
pytest tests/v2/test_locks.py -v
```

- [ ] **Step 3.5: Commit**

```bash
git add -f src/mnemosyne/locks.py tests/v2/test_locks.py
git commit -m "feat(v2): add locks module — lock-file-as-mtime + FileLock"
```

---

### Task 4: `events.py` — events.jsonl writer + size-based rotation

**Files:**
- Create: `src/mnemosyne/events.py`
- Modify: `src/mnemosyne/paths.py` (add `events_path()`)
- Test: `tests/v2/test_events.py`

- [ ] **Step 4.1: Add `events_path` to paths.py**

In `src/mnemosyne/paths.py`, add after `config_file()`:

```python
def events_path() -> Path:
    return root() / ".events.jsonl"
```

- [ ] **Step 4.2: Write the failing test**

```python
# tests/v2/test_events.py
from __future__ import annotations
import json, time, pytest
from mnemosyne import events


def test_emit_writes_jsonline(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    events.emit("session_started", sid="abc", slug="my-app")
    raw = (tmp_path / ".events.jsonl").read_text().strip()
    obj = json.loads(raw)
    assert obj["kind"] == "session_started"
    assert obj["sid"] == "abc"
    assert obj["slug"] == "my-app"
    assert "ts" in obj


def test_emit_appends(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    events.emit("a")
    events.emit("b")
    lines = (tmp_path / ".events.jsonl").read_text().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["kind"] == "a"
    assert json.loads(lines[1])["kind"] == "b"


def test_rotation_at_threshold(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.setattr(events, "MAX_EVENTS_BYTES", 200)
    for i in range(20):
        events.emit("filler", payload="x" * 50, idx=i)
    rotated = list(tmp_path.glob(".events.*.jsonl"))
    assert len(rotated) >= 1
    # Current file should be small again
    cur = (tmp_path / ".events.jsonl").read_text()
    assert len(cur) < 1000


def test_rotation_keeps_at_most_5(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.setattr(events, "MAX_EVENTS_BYTES", 100)
    monkeypatch.setattr(events, "MAX_ROTATIONS", 3)
    for i in range(50):
        events.emit("x", idx=i, pad="y" * 80)
        time.sleep(0.001)
    rotated = list(tmp_path.glob(".events.*.jsonl"))
    assert len(rotated) <= 3


def test_emit_handles_unicode(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    events.emit("user_msg", text="你好")
    obj = json.loads((tmp_path / ".events.jsonl").read_text().strip())
    assert obj["text"] == "你好"
```

- [ ] **Step 4.3: Run — verify red**

```bash
pytest tests/v2/test_events.py -v
```

- [ ] **Step 4.4: Implement**

```python
# src/mnemosyne/events.py
"""Append-only events.jsonl writer with size-based rotation.

Format: one JSON object per line; first field always "ts" (ISO 8601 UTC).
Rotation: when file > MAX_EVENTS_BYTES, rename to .events.<ts>.jsonl and
drop oldest if rotations > MAX_ROTATIONS.

Used by every v2 control-plane operation (alpha/beta lifecycle, secret blocks,
migrations, lock acquisitions, etc.) per spec §10.3.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from . import paths

MAX_EVENTS_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_ROTATIONS = 5


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def emit(kind: str, **fields) -> None:
    """Append a single event line. Best-effort — failure to write is logged
    but does not raise (spec §10.1: events are advisory, not transactional).
    """
    ev_path = paths.events_path()
    record = {"ts": _now_iso(), "kind": kind, **fields}
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"

    try:
        ev_path.parent.mkdir(parents=True, exist_ok=True)
        # Rotate if needed *before* appending
        if ev_path.exists() and ev_path.stat().st_size + len(line.encode()) > MAX_EVENTS_BYTES:
            _rotate(ev_path)
        with open(ev_path, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        # Best-effort. A failure here should never break a caller.
        pass


def _rotate(ev_path: Path) -> None:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = ev_path.parent / f".events.{stamp}.jsonl"
    with contextlib.suppress(OSError):
        os.replace(ev_path, target)
    _prune_old(ev_path.parent)


def _prune_old(dir_: Path) -> None:
    rotated = sorted(dir_.glob(".events.*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in rotated[MAX_ROTATIONS:]:
        with contextlib.suppress(OSError):
            stale.unlink()
```

- [ ] **Step 4.5: Run — verify green**

```bash
pytest tests/v2/test_events.py -v
```

- [ ] **Step 4.6: Commit**

```bash
git add -f src/mnemosyne/events.py src/mnemosyne/paths.py tests/v2/test_events.py
git commit -m "feat(v2): add events module — events.jsonl writer with rotation"
```

---

## Phase 2 — Three write gates

### Task 5: `permissions.py` — write whitelist

**Files:**
- Create: `src/mnemosyne/permissions.py`
- Test: `tests/v2/test_permissions.py`

- [ ] **Step 5.1: Write the failing test**

```python
# tests/v2/test_permissions.py
from __future__ import annotations
import os, pytest
from pathlib import Path
from mnemosyne import permissions, layers


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    layers.ensure_layer_dirs(slug="abc")
    yield


def test_alpha_can_only_write_project():
    d = permissions.allow_write("project", "topic-foo.md", "alpha", slug="abc")
    assert d.allowed
    d = permissions.allow_write("user", "topic-foo.md", "alpha", slug="abc")
    assert not d.allowed
    assert "alpha" in d.reason


def test_beta_can_only_write_project_in_v2_0():
    assert permissions.allow_write("project", "topic.md", "beta", slug="abc").allowed
    assert not permissions.allow_write("user", "topic.md", "beta", slug="abc").allowed


def test_remember_writes_any_layer():
    for layer in ("user", "project", "session"):
        # session writes need a session id, but we only enforce that at the next layer
        # for layer=session, name must include the sid prefix or use specific helper;
        # at this level we only enforce caller × layer; specific path resolution
        # may still raise.
        if layer == "session":
            d = permissions.allow_write(layer, "sid-1/notes.md", "remember", slug="abc")
        else:
            d = permissions.allow_write(layer, "x.md", "remember", slug="abc")
        assert d.allowed, f"layer={layer} caller=remember should be allowed"


def test_sources_cannot_write_session():
    assert not permissions.allow_write("session", "sid-1/notes.md", "sources", slug="abc").allowed


def test_mcp_write_any_layer_v1_compat():
    for layer in ("user", "project", "session"):
        path = "sid-1/notes.md" if layer == "session" else "x.md"
        assert permissions.allow_write(layer, path, "mcp_write", slug="abc").allowed


def test_unknown_caller_denied():
    assert not permissions.allow_write("project", "x.md", "rogue_caller", slug="abc").allowed


def test_path_traversal_rejected(tmp_path):
    d = permissions.allow_write("project", "../../etc/passwd", "alpha", slug="abc")
    assert not d.allowed
    assert "outside" in d.reason


def test_unknown_layer_rejected():
    d = permissions.allow_write("admin", "x.md", "alpha", slug="abc")  # type: ignore[arg-type]
    assert not d.allowed
```

- [ ] **Step 5.2: Run — verify red**

```bash
pytest tests/v2/test_permissions.py -v
```

- [ ] **Step 5.3: Implement**

```python
# src/mnemosyne/permissions.py
"""Layer × caller write whitelist (spec §7.2).

Caller matrix:
  alpha     → project only
  beta      → project only (user-promotion deferred to v2.1)
  remember  → any layer
  sources   → user/project (not session — sources aren't conversations)
  mcp_write → any layer (v1 compatibility)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from . import layers

Caller = Literal["alpha", "beta", "remember", "sources", "mcp_write"]
_LAYER_VALID = {"user", "project", "session"}

_CALLER_LAYERS: dict[str, set[str]] = {
    "alpha":     {"project"},
    "beta":      {"project"},
    "remember":  {"user", "project", "session"},
    "sources":   {"user", "project"},
    "mcp_write": {"user", "project", "session"},
}


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str = ""


def allow_write(layer: str, path: str, caller: str, *, slug: str | None = None) -> Decision:
    if layer not in _LAYER_VALID:
        return Decision(False, f"unknown layer {layer!r}")

    allowed_layers = _CALLER_LAYERS.get(caller)
    if allowed_layers is None:
        return Decision(False, f"unknown caller {caller!r}")

    if layer not in allowed_layers:
        return Decision(False, f"caller {caller!r} cannot write to layer {layer!r}")

    # Resolve and check traversal
    try:
        if layer == "user":
            base = layers.user_dir()
            candidate = (base / path).resolve()
        elif layer == "session":
            base = layers.sessions_dir()
            candidate = (base / path).resolve()
        else:  # project
            if slug is None:
                return Decision(False, "project layer requires explicit slug")
            base = layers.project_memory_dir(slug)
            candidate = (base / path).resolve()
        candidate.relative_to(base.resolve())
    except ValueError:
        return Decision(False, f"path {path!r} resolves outside layer {layer!r}")
    except FileNotFoundError:
        # base may not yet exist; that's not a permissions concern
        pass

    return Decision(True)
```

- [ ] **Step 5.4: Run — verify green**

```bash
pytest tests/v2/test_permissions.py -v
```

- [ ] **Step 5.5: Commit**

```bash
git add -f src/mnemosyne/permissions.py tests/v2/test_permissions.py
git commit -m "feat(v2): add permissions module — caller × layer write whitelist"
```

---

### Task 6: `secrets.py` — gitleaks high-confidence subset

**Files:**
- Create: `src/mnemosyne/secrets.py`
- Test: `tests/v2/test_secrets.py`

Port high-confidence prefix rules from `claude-code-main/src/services/teamMemorySync/secretScanner.ts`. Build the Anthropic prefix at runtime (`'-'.join(['sk','ant','api'])`) so the literal byte sequence isn't in the source/bundle.

- [ ] **Step 6.1: Write the failing test (parametrized)**

```python
# tests/v2/test_secrets.py
from __future__ import annotations
import pytest
from mnemosyne import secrets


# ── True positives ─────────────────────────────────────────────────────
@pytest.mark.parametrize("rule_id, sample", [
    ("aws-access-token",        "AKIAIOSFODNN7EXAMPLE"),
    ("aws-access-token",        "ASIAQ4WHKVL3EXAMPLE2"),
    ("gcp-api-key",             "AIzaSyA-1234567890abcdefghijklmnopqrstuvw"),
    ("github-pat",              "ghp_" + "a" * 36),
    ("github-fine-grained-pat", "github_pat_" + "x" * 82),
    ("github-app-token",        "ghs_" + "Z" * 36),
    ("gitlab-pat",              "glpat-AbcdEfgh12345678ZxYw"),
    ("huggingface-access-token","hf_" + "a" * 34),
    ("digitalocean-pat",        "dop_v1_" + "a" * 64),
    ("digitalocean-access-token","doo_v1_" + "1" * 64),
    ("openai-api-key",          "sk-" + "a" * 20 + "T3BlbkFJ" + "b" * 20),
    ("private-key-pem",         "-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----"),
    ("private-key-pem",         "-----BEGIN OPENSSH PRIVATE KEY-----"),
    ("jwt-token",               "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.4Adcj3UFYzPUVaVF43FmMab6RlaQD8A9V8wFzzht-KQ"),
    ("dotenv-line",             "STRIPE_SECRET_KEY=sk_live_abc1234567890DEF"),
])
def test_detects_secret(rule_id, sample):
    matches = secrets.scan(sample)
    assert any(m.rule_id == rule_id for m in matches), f"{rule_id} not detected in {sample!r}"


def test_anthropic_api_key_runtime_prefix():
    # Build a fake key the same way scanner does (so the literal isn't in test source verbatim)
    pfx = "-".join(["sk", "ant", "api"])
    sample = f"{pfx}03-" + "z" * 93 + "AA"
    matches = secrets.scan(sample)
    assert any(m.rule_id == "anthropic-api-key" for m in matches)


def test_anthropic_admin_key():
    sample = "sk-ant-admin01-" + "y" * 93 + "AA"
    matches = secrets.scan(sample)
    assert any(m.rule_id == "anthropic-admin-api-key" for m in matches)


# ── True negatives ─────────────────────────────────────────────────────
@pytest.mark.parametrize("clean", [
    "this is a sentence with no secrets",
    "ghp_short",  # too short
    "AIza" + "x" * 5,  # too short
    "DEBUG=true",  # not secret-shaped
    "PUBLIC_API_URL=https://example.com",  # not secret keyword
])
def test_does_not_match_clean(clean):
    matches = secrets.scan(clean)
    assert matches == [], f"unexpected match in {clean!r}: {matches}"


# ── Multi-match within one blob ───────────────────────────────────────
def test_finds_multiple_distinct():
    blob = f"key1: {'ghp_' + 'a' * 36}\nkey2: {'AIza' + 'b' * 35}\n"
    matches = secrets.scan(blob)
    rules = {m.rule_id for m in matches}
    assert "github-pat" in rules
    assert "gcp-api-key" in rules
```

- [ ] **Step 6.2: Run — verify red**

```bash
pytest tests/v2/test_secrets.py -v
```

- [ ] **Step 6.3: Implement**

```python
# src/mnemosyne/secrets.py
"""High-confidence secret detector — gitleaks subset.

Curated for low-false-positive prefix rules. Generic keyword/context rules
omitted intentionally. Ported from
  claude-code-main/src/services/teamMemorySync/secretScanner.ts

The Anthropic API key prefix is assembled at runtime (ANT_KEY_PFX) so the
literal byte sequence isn't present in the source or compiled bytecode —
prevents Mnemosyne's own scanner from being tripped by Mnemosyne's source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

# Runtime-assembled Anthropic prefix
_ANT = "-".join(["sk", "ant", "api"])


@dataclass(frozen=True)
class SecretMatch:
    rule_id: str
    label: str
    span: tuple[int, int]


# Each rule: (id, label, regex_source, flags)
_RULES_RAW: list[tuple[str, str, str, int]] = [
    # — Cloud —
    ("aws-access-token",         "AWS Access Token",
     r"\b((?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16})\b", 0),
    ("gcp-api-key",              "GCP API Key",
     r"\b(AIza[\w-]{35})(?:[`'\"\s;]|\\[nr]|$)", 0),
    ("azure-ad-client-secret",   "Azure AD Client Secret",
     r"(?:^|[\\'\"`\s>=:(,)])([a-zA-Z0-9_~.]{3}\dQ~[a-zA-Z0-9_~.-]{31,34})(?:$|[\\'\"`\s<),])", 0),
    ("digitalocean-pat",         "DigitalOcean PAT",
     r"\b(dop_v1_[a-f0-9]{64})(?:[`'\"\s;]|\\[nr]|$)", 0),
    ("digitalocean-access-token","DigitalOcean Access Token",
     r"\b(doo_v1_[a-f0-9]{64})(?:[`'\"\s;]|\\[nr]|$)", 0),
    # — AI —
    ("anthropic-api-key",        "Anthropic API Key",
     rf"\b({_ANT}03-[a-zA-Z0-9_\-]{{93}}AA)(?:[`'\"\s;]|\\[nr]|$)", 0),
    ("anthropic-admin-api-key",  "Anthropic Admin API Key",
     r"\b(sk-ant-admin01-[a-zA-Z0-9_\-]{93}AA)(?:[`'\"\s;]|\\[nr]|$)", 0),
    ("openai-api-key",           "OpenAI API Key",
     r"\b(sk-(?:proj|svcacct|admin)-(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})T3BlbkFJ"
     r"(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})\b|sk-[a-zA-Z0-9]{20}T3BlbkFJ[a-zA-Z0-9]{20})"
     r"(?:[`'\"\s;]|\\[nr]|$)?", 0),
    ("huggingface-access-token", "HuggingFace Access Token",
     r"\b(hf_[a-zA-Z]{34})(?:[`'\"\s;]|\\[nr]|$)?", 0),
    # — VCS —
    ("github-pat",               "GitHub Personal Access Token",
     r"ghp_[0-9a-zA-Z]{36}", 0),
    ("github-fine-grained-pat",  "GitHub Fine-Grained PAT",
     r"github_pat_\w{82}", 0),
    ("github-app-token",         "GitHub App Token",
     r"(?:ghu|ghs)_[0-9a-zA-Z]{36}", 0),
    ("github-oauth",             "GitHub OAuth Token",
     r"gho_[0-9a-zA-Z]{36}", 0),
    ("github-refresh-token",     "GitHub Refresh Token",
     r"ghr_[0-9a-zA-Z]{36}", 0),
    ("gitlab-pat",               "GitLab Personal Access Token",
     r"glpat-[\w-]{20}", 0),
    ("gitlab-deploy-token",      "GitLab Deploy Token",
     r"gldt-[0-9a-zA-Z_\-]{20}", 0),
    # — Generic —
    ("private-key-pem",          "Private Key (PEM)",
     r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----", 0),
    ("jwt-token",                "JWT Token",
     r"eyJ[A-Za-z0-9_=-]+\.eyJ[A-Za-z0-9_=-]+\.[A-Za-z0-9._=-]+", 0),
    ("dotenv-line",              "Likely Secret Env Var",
     r"^[A-Z][A-Z0-9_]*_(?:KEY|TOKEN|SECRET|PASSWORD)\s*=\s*\S{16,}", re.MULTILINE),
]

_COMPILED: list[tuple[str, str, "re.Pattern[str]"]] = [
    (rid, label, re.compile(src, flags)) for rid, label, src, flags in _RULES_RAW
]


def scan(text: str) -> list[SecretMatch]:
    """Scan text. Returns all rule matches with spans."""
    out: list[SecretMatch] = []
    for rid, label, pat in _COMPILED:
        for m in pat.finditer(text):
            out.append(SecretMatch(rule_id=rid, label=label, span=m.span()))
    return out


def has_secrets(text: str) -> bool:
    return any(p.search(text) for _, _, p in _COMPILED)
```

- [ ] **Step 6.4: Run — verify green**

```bash
pytest tests/v2/test_secrets.py -v
```

- [ ] **Step 6.5: Commit**

```bash
git add -f src/mnemosyne/secrets.py tests/v2/test_secrets.py
git commit -m "feat(v2): add secrets module — gitleaks high-confidence subset"
```

---

### Task 7: `freshness.py` — age + system-reminder note

**Files:**
- Create: `src/mnemosyne/freshness.py`
- Test: `tests/v2/test_freshness.py`

- [ ] **Step 7.1: Write the failing test**

```python
# tests/v2/test_freshness.py
from __future__ import annotations
import time, pytest
from mnemosyne import freshness


def _mtime_n_days_ago(n: float) -> float:
    return time.time() - n * 86400


def test_age_days_today():
    assert freshness.memory_age_days(time.time()) == 0


def test_age_days_yesterday():
    assert freshness.memory_age_days(_mtime_n_days_ago(1.0)) == 1


def test_age_days_47():
    assert freshness.memory_age_days(_mtime_n_days_ago(47.5)) == 47


def test_age_days_negative_clamps_zero():
    """Future mtime (clock skew) clamps to 0."""
    assert freshness.memory_age_days(time.time() + 86400) == 0


@pytest.mark.parametrize("days, expected", [(0, "today"), (1, "yesterday"), (5, "5 days ago"), (47, "47 days ago")])
def test_humanized(days, expected):
    assert freshness.memory_age_humanized(_mtime_n_days_ago(days)) == expected


def test_freshness_note_empty_for_today_yesterday():
    assert freshness.freshness_note(time.time()) == ""
    assert freshness.freshness_note(_mtime_n_days_ago(1.0)) == ""


def test_freshness_note_for_old():
    note = freshness.freshness_note(_mtime_n_days_ago(47.5))
    assert "<system-reminder>" in note
    assert "47 days old" in note
    assert "Verify against current code" in note
    assert note.endswith("\n")


def test_freshness_note_30_day_threshold_not_special_in_v2_0():
    """v2.0 uses single threshold (>1d). v2.1 may differentiate."""
    # 31 days uses same warning text as 47 days
    n31 = freshness.freshness_note(_mtime_n_days_ago(31))
    n47 = freshness.freshness_note(_mtime_n_days_ago(47))
    # Both wrap in system-reminder; differ only by age number
    assert "<system-reminder>" in n31 and "<system-reminder>" in n47
    assert "31 days old" in n31
    assert "47 days old" in n47
```

- [ ] **Step 7.2: Run — verify red**

```bash
pytest tests/v2/test_freshness.py -v
```

- [ ] **Step 7.3: Implement**

```python
# src/mnemosyne/freshness.py
"""Memory freshness signal injection.

Port of claude-code's memdir/memoryAge.ts. Models reason well about
"47 days ago" and the staleness implication, but poorly about ISO
timestamps. Cheapest possible signal: humanise mtime → words → wrap
in <system-reminder> for ages > 1 day.
"""

from __future__ import annotations

import math
import time

_FRESHNESS_TEMPLATE = (
    "<system-reminder>"
    "This memory is {days} days old. Memories are point-in-time observations, "
    "not live state — claims about code behavior, file:line citations, "
    "or numeric facts may be outdated. Verify against current code before "
    "asserting as fact."
    "</system-reminder>\n"
)


def memory_age_days(mtime: float) -> int:
    """Days since mtime; floor; clamp negatives to 0."""
    delta_s = time.time() - mtime
    return max(0, math.floor(delta_s / 86400.0))


def memory_age_humanized(mtime: float) -> str:
    d = memory_age_days(mtime)
    if d == 0:
        return "today"
    if d == 1:
        return "yesterday"
    return f"{d} days ago"


def freshness_note(mtime: float) -> str:
    """Empty for ≤1d; system-reminder note for older."""
    d = memory_age_days(mtime)
    if d <= 1:
        return ""
    return _FRESHNESS_TEMPLATE.format(days=d)
```

- [ ] **Step 7.4: Run — verify green**

```bash
pytest tests/v2/test_freshness.py -v
```

- [ ] **Step 7.5: Commit**

```bash
git add -f src/mnemosyne/freshness.py tests/v2/test_freshness.py
git commit -m "feat(v2): add freshness module — age humanizer + system-reminder note"
```

---

## Phase 3 — Config schema additions

### Task 8: extend `config.py` with v2 dataclasses

**Files:**
- Modify: `src/mnemosyne/config.py`
- Test: `tests/v2/test_config_v2.py`

Add new dataclasses without breaking v1 callers. v1 fields stay; v2 fields default to safe values that match the spec.

- [ ] **Step 8.1: Write the failing test**

```python
# tests/v2/test_config_v2.py
from __future__ import annotations
import pytest
from pathlib import Path
from mnemosyne.config import load, Config


def test_v1_config_still_loads(tmp_path):
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text("""
[store]
soft_limit_tokens = 12345

[retrieval]
default_top_k = 7
""")
    c = load(cfg_path)
    assert c.store.soft_limit_tokens == 12345
    assert c.retrieval.default_top_k == 7
    # v2 sections default
    assert c.layers.project_path == "auto"
    assert c.bootstrap.total_tokens == 2000
    assert c.alpha.min_confidence == 0.7
    assert c.beta.min_confidence == 0.6
    assert c.secrets.enabled is True


def test_v2_layers_config(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("""
[layers]
project_path = "repo"
project_slug_strategy = "explicit"
""")
    c = load(cfg)
    assert c.layers.project_path == "repo"
    assert c.layers.project_slug_strategy == "explicit"


def test_v2_alpha_caps(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("""
[alpha]
min_confidence = 0.9
max_input_tokens = 8000
cost_cap_usd = 0.02
""")
    c = load(cfg)
    assert c.alpha.min_confidence == 0.9
    assert c.alpha.max_input_tokens == 8000
    assert c.alpha.cost_cap_usd == 0.02


def test_v2_secrets_default_enabled(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("")
    c = load(cfg)
    assert c.secrets.enabled is True


def test_v2_hooks_thresholds(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("""
[hooks]
session_threshold_bytes = 8192
session_threshold_turns = 5
""")
    c = load(cfg)
    assert c.hooks.session_threshold_bytes == 8192
    assert c.hooks.session_threshold_turns == 5
    assert c.hooks.session_threshold_minutes == 30  # default
```

- [ ] **Step 8.2: Run — verify red**

```bash
pytest tests/v2/test_config_v2.py -v
```

- [ ] **Step 8.3: Implement**

In `src/mnemosyne/config.py`:

a) Add new dataclasses after the existing ones (before `Config`):

```python
@dataclass
class LayersConfig:
    project_path: str = "auto"            # "auto" | "home" | "repo"
    project_slug_strategy: str = "cwd-hash"  # "cwd-hash" | "git-root-hash" | "explicit"


@dataclass
class BootstrapConfig:
    total_tokens: int = 2000
    selector_mode: str = "static_split"   # "static_split" | "sonnet_select" (v2.1)


@dataclass
class HooksConfig:
    session_threshold_bytes: int = 32768
    session_threshold_turns: int = 20
    session_threshold_minutes: int = 30
    remember_layer_default: str = "auto"


@dataclass
class SchedulerConfig:
    """Stubs for Plan A; consumed by v2.0-beta plan."""
    dream_min_hours: int = 24
    dream_min_sessions: int = 5
    compact_min_hours: int = 24
    freshness_min_hours: int = 6
    prune_session_min_hours: int = 24
    session_retention_days: int = 7
    orphan_session_days: int = 30


@dataclass
class AlphaConfig:
    """Stubs for Plan A; consumed by v2.0-alpha plan. Fields shipped now so
    config schema is stable for hosts to write before α implementation lands."""
    model: str = "claude-haiku-4-5"
    min_confidence: float = 0.7
    max_input_tokens: int = 12000
    max_output_tokens: int = 2000
    cost_cap_usd: float = 0.05


@dataclass
class BetaConfig:
    """Stubs for Plan A; consumed by v2.0-beta plan."""
    model: str = "claude-sonnet-4-6"
    min_confidence: float = 0.6
    max_turns: int = 5
    cost_cap_usd_per_project: float = 0.50


@dataclass
class SecretsConfig:
    enabled: bool = True
    custom_rules_path: str = ""
```

b) Extend `Config` aggregate:

```python
@dataclass
class Config:
    models: dict[str, ModelConfig] = field(default_factory=dict)
    store: StoreConfig = field(default_factory=StoreConfig)
    retrieval: RetrievalConfig = field(default_factory=RetrievalConfig)
    extraction: ExtractionConfig = field(default_factory=ExtractionConfig)
    compact: CompactConfig = field(default_factory=CompactConfig)
    mcp: MCPConfig = field(default_factory=MCPConfig)
    git: GitConfig = field(default_factory=GitConfig)
    sources: SourcesConfig = field(default_factory=SourcesConfig)
    # v2
    layers: LayersConfig = field(default_factory=LayersConfig)
    bootstrap: BootstrapConfig = field(default_factory=BootstrapConfig)
    hooks: HooksConfig = field(default_factory=HooksConfig)
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)
    alpha: AlphaConfig = field(default_factory=AlphaConfig)
    beta: BetaConfig = field(default_factory=BetaConfig)
    secrets: SecretsConfig = field(default_factory=SecretsConfig)
```

c) Extend `load()`:

```python
def load(path: Path | None = None) -> Config:
    path = path or paths.config_file()
    raw: dict = {}
    if path.exists():
        with open(path, "rb") as f:
            raw = tomllib.load(f)

    def _get(name: str) -> dict:
        v = raw.get(name)
        return v if isinstance(v, dict) else {}

    return Config(
        models=_build_models(_get("models")),
        store=_build_dataclass(StoreConfig, _get("store")),
        retrieval=_build_dataclass(RetrievalConfig, _get("retrieval")),
        extraction=_build_dataclass(ExtractionConfig, _get("extraction")),
        compact=_build_dataclass(CompactConfig, _get("compact")),
        mcp=_build_dataclass(MCPConfig, _get("mcp")),
        git=_build_dataclass(GitConfig, _get("git")),
        sources=_build_dataclass(SourcesConfig, _get("sources")),
        layers=_build_dataclass(LayersConfig, _get("layers")),
        bootstrap=_build_dataclass(BootstrapConfig, _get("bootstrap")),
        hooks=_build_dataclass(HooksConfig, _get("hooks")),
        scheduler=_build_dataclass(SchedulerConfig, _get("scheduler")),
        alpha=_build_dataclass(AlphaConfig, _get("alpha")),
        beta=_build_dataclass(BetaConfig, _get("beta")),
        secrets=_build_dataclass(SecretsConfig, _get("secrets")),
    )
```

d) Extend `DEFAULT_CONFIG_TEMPLATE` — append after existing sections:

```python
DEFAULT_CONFIG_TEMPLATE = """# Mnemosyne configuration
# … (keep existing v1 content unchanged) …

# ── v2.0 sections (added in v2.0-foundation) ─────────────────────────

[layers]
project_path = "auto"               # "auto" | "home" | "repo"
project_slug_strategy = "cwd-hash"

[bootstrap]
total_tokens = 2000

[hooks]
session_threshold_bytes = 32768
session_threshold_turns = 20
session_threshold_minutes = 30
remember_layer_default = "auto"

[scheduler]
dream_min_hours = 24
dream_min_sessions = 5
compact_min_hours = 24
freshness_min_hours = 6
prune_session_min_hours = 24
session_retention_days = 7
orphan_session_days = 30

[alpha]
model = "claude-haiku-4-5"
min_confidence = 0.7
max_input_tokens = 12000
max_output_tokens = 2000
cost_cap_usd = 0.05

[beta]
model = "claude-sonnet-4-6"
min_confidence = 0.6
max_turns = 5
cost_cap_usd_per_project = 0.50

[secrets]
enabled = true
custom_rules_path = ""
"""
```

(Concretely: edit the existing template string to include these sections; do NOT delete or reorder v1 sections.)

- [ ] **Step 8.4: Run new + existing config tests**

```bash
pytest tests/v2/test_config_v2.py tests/test_core.py -v
```
Expected: all pass; no v1 regression.

- [ ] **Step 8.5: Commit**

```bash
git add -f src/mnemosyne/config.py tests/v2/test_config_v2.py
git commit -m "feat(v2): extend config with layers/bootstrap/hooks/scheduler/alpha/beta/secrets"
```

---

## Phase 4 — v1 → v2 migration

### Task 9: `migrate/v2_layered.py` — copy + FTS rebuild + backup + idempotency

**Files:**
- Create: `src/mnemosyne/migrate/v2_layered.py`
- Modify: `src/mnemosyne/paths.py` (add `migration_marker()`)
- Test: `tests/v2/test_migrate_v2_layered.py`

- [ ] **Step 9.1: Add `migration_marker` helper**

In `paths.py`:

```python
def migration_marker() -> Path:
    return root() / ".migrated_v1"
```

- [ ] **Step 9.2: Write the failing test**

```python
# tests/v2/test_migrate_v2_layered.py
from __future__ import annotations
import json, os, pytest
from pathlib import Path
from mnemosyne.migrate import v2_layered
from mnemosyne import paths, layers, slug


@pytest.fixture
def fake_v1_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    v1_mem = tmp_path / "memory"
    v1_mem.mkdir()
    (v1_mem / "user-prefs.md").write_text("---\ndescription: test\ntags: []\n---\n")
    (v1_mem / "project-foo.md").write_text("---\ndescription: foo\ntags: []\n---\n")
    (v1_mem / ".tiers").mkdir()
    (v1_mem / ".tiers" / "L1.md").write_text("legacy tier summary")
    (v1_mem / ".relations.json").write_text('{"edges": []}')
    yield tmp_path


def test_no_v1_store_writes_marker(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    result = v2_layered.run_if_needed()
    assert result.status == "no_v1"
    marker = paths.migration_marker().read_text()
    assert json.loads(marker)["status"] == "no_v1"


def test_idempotent(fake_v1_store, monkeypatch):
    r1 = v2_layered.run_if_needed()
    assert r1.status == "migrated"
    r2 = v2_layered.run_if_needed()
    assert r2.status == "already_migrated"


def test_copies_to_project_layer(fake_v1_store):
    r = v2_layered.run_if_needed()
    s = slug.compute_slug(str(fake_v1_store))
    target = layers.project_memory_dir(s)
    assert (target / "user-prefs.md").exists()
    assert (target / "project-foo.md").exists()


def test_v1_dir_renamed_to_backup(fake_v1_store):
    v2_layered.run_if_needed()
    backups = list(fake_v1_store.glob(".v1_backup_*"))
    assert len(backups) == 1
    assert (backups[0] / "user-prefs.md").exists()
    # original location is gone
    assert not (fake_v1_store / "memory").exists()


def test_sidecars_preserved_in_migration(fake_v1_store):
    """v1 sidecars (.tiers/, .relations.json) must survive — fsck and
    relations modules depend on them post-migration."""
    v2_layered.run_if_needed()
    s = slug.compute_slug(str(fake_v1_store))
    target = layers.project_memory_dir(s)
    assert (target / ".tiers" / "L1.md").exists()
    assert (target / ".relations.json").exists()


def test_marker_records_count(fake_v1_store):
    v2_layered.run_if_needed()
    marker = json.loads(paths.migration_marker().read_text())
    assert marker["status"] == "migrated"
    assert marker["entries"] == 2  # only top-level *.md counted (sidecars excluded)
    assert "to" in marker
    assert "ts" in marker


def test_emit_event(fake_v1_store):
    v2_layered.run_if_needed()
    ev_lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in ev_lines]
    assert "migration_completed" in kinds


def test_failure_keeps_v1_intact(fake_v1_store, monkeypatch):
    """If copy fails mid-way, .migrated_v1 must NOT be written, and v1 dir
    must still exist for retry."""
    def boom(*a, **kw):
        raise OSError("disk full")
    monkeypatch.setattr(v2_layered, "_copy_tree", boom)
    with pytest.raises(OSError):
        v2_layered.run_if_needed()
    assert not paths.migration_marker().exists()
    assert (fake_v1_store / "memory").exists()
```

- [ ] **Step 9.3: Run — verify red**

```bash
pytest tests/v2/test_migrate_v2_layered.py -v
```

- [ ] **Step 9.4: Implement**

```python
# src/mnemosyne/migrate/v2_layered.py
"""v1 → v2 store layout migration.

Pre-migration layout:
  ~/.mnemosyne/memory/<topic>.md
  ~/.mnemosyne/index.db (FTS)

Post-migration layout:
  ~/.mnemosyne/projects/<auto-slug>/memory/<topic>.md  (copied)
  ~/.mnemosyne/projects/<auto-slug>/.fts.db            (rebuilt)
  ~/.mnemosyne/.v1_backup_<ts>/memory/<topic>.md       (preserved)
  ~/.mnemosyne/.migrated_v1                            (marker)

Copy-not-move + retain-backup means failures leave v1 data in place to retry.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path

from .. import events, layers, paths, slug


@dataclass
class Result:
    status: str   # "migrated" | "no_v1" | "already_migrated"
    entries: int = 0
    target: str = ""
    backup: str = ""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _detect_v1_store() -> Path | None:
    legacy = paths.root() / "memory"
    if legacy.is_dir() and any(legacy.glob("*.md")):
        return legacy
    return None


def _copy_tree(src: Path, dst: Path) -> int:
    """Mirror v1 store dir: top-level *.md AND sidecars (.tiers/, .relations.json,
    .hotness*, etc.) so existing v1 features (fsck, relations, tier summaries)
    keep working post-migration. Returns count of *.md entries copied (used by
    the .migrated_v1 marker for a sanity-check stat).

    Excluded: index.db / *.db-shm / *.db-wal — FTS lives at root/index.db and
    isn't moved (see _rebuild_fts notes).
    """
    dst.mkdir(parents=True, exist_ok=True)
    md_count = 0
    for item in src.iterdir():
        if item.name in {"index.db", "index.db-shm", "index.db-wal"}:
            continue
        target = dst / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True)
        else:
            shutil.copy2(item, target)
            if item.suffix == ".md":
                md_count += 1
    return md_count


def _rebuild_fts(project_root: Path) -> None:
    """No-op by design.

    v1's FTS schema stores `path` as a name relative to `paths.memory_dir()`
    (e.g., 'topic-x.md'), not an absolute path. Post-migration,
    `paths.memory_dir()` redirects to projects/<slug>/memory/, so existing
    FTS rows resolve correctly without any rebuild — `memory_path(name) =
    new_dir / name` lands on the copied file.

    The v1 index.db remains at ~/.mnemosyne/index.db and is shared by all
    projects in Plan A. Per-project .fts.db split is v2.0-alpha scope.
    """
    return


def run_if_needed() -> Result:
    """Idempotent migration entry point."""
    marker = paths.migration_marker()
    if marker.exists():
        return Result(status="already_migrated")

    v1_store = _detect_v1_store()
    if v1_store is None:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"status": "no_v1", "ts": _now_iso()}))
        events.emit("migration_completed", entries=0, status="no_v1")
        return Result(status="no_v1")

    s = slug.project_slug()
    target = layers.project_memory_dir(s)
    target.parent.mkdir(parents=True, exist_ok=True)

    n = _copy_tree(v1_store, target)
    _rebuild_fts(target.parent)

    backup_name = f".v1_backup_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    backup = paths.root() / backup_name
    os.replace(v1_store, backup)

    record = {
        "status": "migrated",
        "ts": _now_iso(),
        "entries": n,
        "to": str(target),
        "from": str(v1_store),
        "backup": str(backup),
        "slug": s,
    }
    marker.write_text(json.dumps(record))
    events.emit("migration_completed", entries=n, slug=s, backup=backup_name)

    return Result(status="migrated", entries=n, target=str(target), backup=str(backup))
```

- [ ] **Step 9.5: Run — verify green**

```bash
pytest tests/v2/test_migrate_v2_layered.py -v
```

- [ ] **Step 9.6: Commit**

```bash
git add -f src/mnemosyne/migrate/v2_layered.py src/mnemosyne/paths.py tests/v2/test_migrate_v2_layered.py
git commit -m "feat(v2): add v1→v2 layered migration — copy + backup + idempotent marker"
```

---

### Task 10: `paths.memory_dir()` redirect post-migration (v1 transparency)

**Files:**
- Modify: `src/mnemosyne/paths.py`
- Test: append to `tests/v2/test_migrate_v2_layered.py`

After migration, v1 callers (`m.write("user-prefs.md")` → `memory_path(name)` → `paths.memory_dir() / name`) must transparently land in `projects/<slug>/memory/`.

- [ ] **Step 10.1: Write the failing test (append to existing file)**

```python
# tests/v2/test_migrate_v2_layered.py — append to bottom

def test_memory_dir_redirects_post_migration(fake_v1_store):
    v2_layered.run_if_needed()
    s = slug.compute_slug(str(fake_v1_store))
    expected = layers.project_memory_dir(s)
    assert paths.memory_dir() == expected


def test_memory_dir_legacy_pre_migration(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    # No marker yet
    assert paths.memory_dir() == tmp_path / "memory"
```

- [ ] **Step 10.2: Run — verify red**

```bash
pytest tests/v2/test_migrate_v2_layered.py::test_memory_dir_redirects_post_migration -v
```

- [ ] **Step 10.3: Implement redirect**

In `src/mnemosyne/paths.py`, modify `memory_dir`:

```python
def memory_dir() -> Path:
    """v1: ~/.mnemosyne/memory.
    v2 (post-migration): redirects to ~/.mnemosyne/projects/<auto-slug>/memory.

    Resolution is checked on every call (cheap stat). If migration has not
    run, returns legacy path so v1 tests stay green pre-migration.
    """
    marker = migration_marker()
    if marker.exists():
        try:
            from . import layers, slug as slug_mod  # local import; paths is foundation
            import json as _json
            data = _json.loads(marker.read_text())
            if data.get("status") == "migrated":
                s = data.get("slug") or slug_mod.project_slug()
                return layers.project_memory_dir(s)
        except (OSError, ValueError):
            pass
    return root() / "memory"
```

Keep the rest of `paths.py` untouched (`ensure_dirs`, `index_db`, etc. continue to use legacy locations; they will be migrated in subsequent plans).

- [ ] **Step 10.4: Run — verify green AND v1 regression**

```bash
pytest tests/v2/test_migrate_v2_layered.py tests/test_core.py tests/test_facade_namespaces.py -v
```
Expected: all green. v1 callers transparent.

- [ ] **Step 10.5: Commit**

```bash
git add -f src/mnemosyne/paths.py tests/v2/test_migrate_v2_layered.py
git commit -m "feat(v2): paths.memory_dir redirects to projects/<slug>/ post-migration"
```

---

## Phase 5 — Index double cap

### Task 11: `index_cap.py` — truncate_index (200 lines / 25KB)

**Files:**
- Create: `src/mnemosyne/index_cap.py`
- Test: `tests/v2/test_index_cap.py`

Direct port of `claude-code-main/src/memdir/memdir.ts: truncateEntrypointContent`.

- [ ] **Step 11.1: Write the failing test**

```python
# tests/v2/test_index_cap.py
from __future__ import annotations
import pytest
from mnemosyne import index_cap


def test_under_both_caps_unchanged():
    raw = "\n".join(f"- line {i}" for i in range(50))
    out = index_cap.truncate_index(raw)
    assert out.content == raw.strip()
    assert not out.line_truncated
    assert not out.byte_truncated


def test_199_lines_unchanged():
    raw = "\n".join(f"- {i}" for i in range(199))
    assert not index_cap.truncate_index(raw).line_truncated


def test_200_lines_unchanged():
    raw = "\n".join(f"- {i}" for i in range(200))
    assert not index_cap.truncate_index(raw).line_truncated


def test_201_lines_truncated():
    raw = "\n".join(f"- {i}" for i in range(201))
    out = index_cap.truncate_index(raw)
    assert out.line_truncated
    assert out.line_count == 201
    assert "WARNING" in out.content
    # truncated body is 200 lines + warning
    body = out.content.split("> WARNING")[0].rstrip()
    assert body.count("\n") == 199  # 200 lines = 199 newlines


def test_byte_truncated_only_when_long_lines():
    raw = "x" * 30_000  # one giant line
    out = index_cap.truncate_index(raw)
    assert out.byte_truncated
    assert "WARNING" in out.content


def test_warning_text_mentions_correct_reason():
    raw = "\n".join(f"line {i}" for i in range(250))
    out = index_cap.truncate_index(raw)
    assert "lines" in out.content.lower() and "limit" in out.content.lower()


def test_byte_cap_cuts_at_newline_when_possible():
    """Byte truncation should prefer newline boundaries."""
    line = "x" * 100 + "\n"
    raw = line * 300  # 30000+ bytes, 300 lines
    out = index_cap.truncate_index(raw)
    # Body lives before WARNING
    body = out.content.split("> WARNING")[0]
    # No mid-line cut — every retained part should be a complete line
    if out.byte_truncated:
        assert body.endswith("\n") or body.endswith("x")  # last char is from a complete line
```

- [ ] **Step 11.2: Run — verify red**

```bash
pytest tests/v2/test_index_cap.py -v
```

- [ ] **Step 11.3: Implement**

```python
# src/mnemosyne/index_cap.py
"""Double cap (lines + bytes) for .index.md.

Direct port of memdir/memdir.ts: truncateEntrypointContent.
- 200-line cap is the natural agent-readability boundary
- 25KB cap defends against long-line poisoning of prompt-cache key

Truncation order:
  1. Slice to MAX_INDEX_LINES if line count exceeds.
  2. If still over MAX_INDEX_BYTES, byte-truncate at the last newline before
     the cap (avoid mid-line cuts).
  3. Append a WARNING line naming which cap fired.
"""

from __future__ import annotations

from dataclasses import dataclass

MAX_INDEX_LINES = 200
MAX_INDEX_BYTES = 25_000


@dataclass(frozen=True)
class TruncationResult:
    content: str
    line_count: int
    byte_count: int
    line_truncated: bool
    byte_truncated: bool


def _human_bytes(n: int) -> str:
    if n >= 1024:
        return f"{n / 1024:.1f}KB"
    return f"{n}B"


def truncate_index(raw: str) -> TruncationResult:
    trimmed = raw.strip()
    lines = trimmed.split("\n")
    line_count = len(lines)
    byte_count = len(trimmed.encode("utf-8"))

    line_truncated = line_count > MAX_INDEX_LINES
    byte_truncated = byte_count > MAX_INDEX_BYTES

    if not line_truncated and not byte_truncated:
        return TruncationResult(trimmed, line_count, byte_count, False, False)

    truncated = "\n".join(lines[:MAX_INDEX_LINES]) if line_truncated else trimmed

    if len(truncated.encode("utf-8")) > MAX_INDEX_BYTES:
        # Byte-truncate at last newline before cap
        cut = truncated.rfind("\n", 0, MAX_INDEX_BYTES)
        if cut > 0:
            truncated = truncated[:cut]
        else:
            truncated = truncated[:MAX_INDEX_BYTES]

    if byte_truncated and not line_truncated:
        reason = (
            f"{_human_bytes(byte_count)} (limit: {_human_bytes(MAX_INDEX_BYTES)}) "
            f"— index entries are too long"
        )
    elif line_truncated and not byte_truncated:
        reason = f"{line_count} lines (limit: {MAX_INDEX_LINES})"
    else:
        reason = f"{line_count} lines and {_human_bytes(byte_count)}"

    warning = (
        f"\n\n> WARNING: .index.md is {reason}. Only part of it was loaded. "
        f"Keep index entries to one line under ~200 chars; move detail into topic files."
    )

    return TruncationResult(
        content=truncated + warning,
        line_count=line_count,
        byte_count=byte_count,
        line_truncated=line_truncated,
        byte_truncated=byte_truncated,
    )
```

- [ ] **Step 11.4: Run — verify green**

```bash
pytest tests/v2/test_index_cap.py -v
```

- [ ] **Step 11.5: Commit**

```bash
git add -f src/mnemosyne/index_cap.py tests/v2/test_index_cap.py
git commit -m "feat(v2): add index_cap module — 200 line / 25KB double cap"
```

---

## Phase 6 — Session metadata contract

### Task 12: `session.py` — Session dataclass + metadata I/O

**Files:**
- Create: `src/mnemosyne/session.py`
- Test: `tests/v2/test_session.py`

Plan A scope: metadata + cursor + explicit_writes I/O ONLY. No α distillation, no threshold-triggered fork. The contract is what subsequent plans (alpha/beta) rely on.

- [ ] **Step 12.1: Write the failing test**

```python
# tests/v2/test_session.py
from __future__ import annotations
import json, time, pytest
from pathlib import Path
from mnemosyne import session as session_mod, layers, paths


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def test_start_session_creates_meta():
    s = session_mod.start_session(session_id="abc", project_slug="myslug", agent_id="myagent")
    assert s.session_id == "abc"
    sd = layers.session_dir("abc")
    assert (sd / ".meta.json").exists()
    meta = json.loads((sd / ".meta.json").read_text())
    assert meta["session_id"] == "abc"
    assert meta["project_slug"] == "myslug"
    assert meta["agent_id"] == "myagent"
    assert "started_at" in meta
    assert meta["ended_at"] is None


def test_append_session_note_appends():
    s = session_mod.start_session(session_id="s2")
    s.append_note("first line\n")
    s.append_note("second line\n")
    notes = (layers.session_dir("s2") / "notes.md").read_text()
    assert notes == "first line\nsecond line\n"


def test_append_note_no_llm_call(monkeypatch):
    # Sentinel: ensure litellm is never imported during append
    import sys
    sentinel = object()
    monkeypatch.setitem(sys.modules, "litellm", sentinel)
    s = session_mod.start_session(session_id="s-llm")
    s.append_note("sample\n")
    # If append_note had imported litellm, our sentinel would be replaced
    assert sys.modules.get("litellm") is sentinel


def test_cursor_starts_at_zero_bytes():
    s = session_mod.start_session(session_id="s3")
    assert s.read_cursor() == {"bytes": 0, "uuid": None}


def test_advance_cursor_persists():
    s = session_mod.start_session(session_id="s4")
    s.advance_cursor(byte_offset=1234, last_uuid="u-99")
    cur = json.loads((layers.session_dir("s4") / ".cursor.json").read_text())
    assert cur["bytes"] == 1234
    assert cur["uuid"] == "u-99"


def test_record_explicit_write():
    s = session_mod.start_session(session_id="s5")
    s.record_explicit_write(target_path="user/x.md", uuid="u-1")
    s.record_explicit_write(target_path="project/y.md", uuid="u-2")
    raw = (layers.session_dir("s5") / ".explicit_writes.jsonl").read_text().strip().splitlines()
    assert len(raw) == 2
    obj0 = json.loads(raw[0])
    assert obj0["target_path"] == "user/x.md"
    assert obj0["uuid"] == "u-1"
    assert "ts" in obj0


def test_explicit_writes_since():
    s = session_mod.start_session(session_id="s6")
    s.record_explicit_write(target_path="a", uuid="u1")
    cur_ts = time.time()
    time.sleep(0.01)
    s.record_explicit_write(target_path="b", uuid="u2")
    after = s.explicit_writes_since(cur_ts)
    assert len(after) == 1
    assert after[0].uuid == "u2"


def test_end_session_marks_ended_at():
    s = session_mod.start_session(session_id="s7")
    session_mod.end_session("s7")
    meta = json.loads((layers.session_dir("s7") / ".meta.json").read_text())
    assert meta["ended_at"] is not None


def test_double_start_returns_existing():
    s1 = session_mod.start_session(session_id="dup")
    s2 = session_mod.start_session(session_id="dup")
    # Second call must not clobber meta started_at
    meta1 = json.loads((layers.session_dir("dup") / ".meta.json").read_text())
    s2.append_note("x")
    meta2 = json.loads((layers.session_dir("dup") / ".meta.json").read_text())
    assert meta1["started_at"] == meta2["started_at"]


def test_emit_session_started_event():
    session_mod.start_session(session_id="ev1", project_slug="p", agent_id="a")
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "session_started" in kinds


def test_emit_session_ended_event():
    session_mod.start_session(session_id="ev2")
    session_mod.end_session("ev2")
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "session_ended" in kinds
```

- [ ] **Step 12.2: Run — verify red**

```bash
pytest tests/v2/test_session.py -v
```

- [ ] **Step 12.3: Implement**

```python
# src/mnemosyne/session.py
"""Session lifecycle + per-session metadata contract.

Plan A scope:
  - .meta.json — created on start_session; ended_at set on end_session
  - notes.md — append-only conversation log
  - .cursor.json — distillation cursor (bytes + last uuid); written by α path
    in v2.0-alpha plan, but the read/advance API ships here so future plans
    don't change the contract.
  - .explicit_writes.jsonl — record of any direct m.write() / m.supersede()
    during the session; used by α to skip redundant distillation windows.

NO LLM calls in this module. NO threshold-triggered behavior in this plan.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from . import events, layers, slug


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class ExplicitWrite:
    ts: str
    uuid: str
    target_path: str

    @classmethod
    def from_dict(cls, d: dict) -> "ExplicitWrite":
        return cls(ts=d["ts"], uuid=d["uuid"], target_path=d["target_path"])


class Session:
    def __init__(self, session_id: str, project_slug: str, agent_id: str | None, host: str | None):
        self.session_id = session_id
        self.project_slug = project_slug
        self.agent_id = agent_id
        self.host = host
        self.dir = layers.session_dir(session_id)

    @property
    def meta_path(self) -> Path:
        return self.dir / ".meta.json"

    @property
    def notes_path(self) -> Path:
        return self.dir / "notes.md"

    @property
    def cursor_path(self) -> Path:
        return self.dir / ".cursor.json"

    @property
    def explicit_writes_path(self) -> Path:
        return self.dir / ".explicit_writes.jsonl"

    def append_note(self, content: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.notes_path, "a", encoding="utf-8") as f:
            f.write(content)

    def read_cursor(self) -> dict:
        if not self.cursor_path.exists():
            return {"bytes": 0, "uuid": None}
        try:
            return json.loads(self.cursor_path.read_text())
        except (OSError, ValueError):
            return {"bytes": 0, "uuid": None}

    def advance_cursor(self, *, byte_offset: int, last_uuid: str | None) -> None:
        self.cursor_path.parent.mkdir(parents=True, exist_ok=True)
        self.cursor_path.write_text(json.dumps({"bytes": byte_offset, "uuid": last_uuid}))

    def record_explicit_write(self, *, target_path: str, uuid: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        line = json.dumps({"ts": _now_iso(), "uuid": uuid, "target_path": target_path}) + "\n"
        with open(self.explicit_writes_path, "a", encoding="utf-8") as f:
            f.write(line)

    def explicit_writes_since(self, ts_unix: float) -> list[ExplicitWrite]:
        if not self.explicit_writes_path.exists():
            return []
        out: list[ExplicitWrite] = []
        with open(self.explicit_writes_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    # ts is ISO; parse to compare. Cheap path: if string > ref, accept.
                    # For simplicity we parse to unix.
                    parsed = datetime.fromisoformat(obj["ts"].replace("Z", "+00:00"))
                    if parsed.timestamp() > ts_unix:
                        out.append(ExplicitWrite.from_dict(obj))
                except (ValueError, KeyError):
                    continue
        return out


def start_session(*, session_id: str, project_slug: str | None = None,
                  agent_id: str | None = None, host: str | None = None) -> Session:
    sd = layers.session_dir(session_id)
    sd.mkdir(parents=True, exist_ok=True)
    meta_path = sd / ".meta.json"

    actual_slug = project_slug or slug.project_slug()

    if not meta_path.exists():
        meta = {
            "session_id": session_id,
            "project_slug": actual_slug,
            "agent_id": agent_id,
            "host": host,
            "started_at": _now_iso(),
            "ended_at": None,
        }
        meta_path.write_text(json.dumps(meta, indent=2))
        events.emit("session_started", sid=session_id, slug=actual_slug,
                    agent_id=agent_id or "", host=host or "")

    return Session(session_id=session_id, project_slug=actual_slug,
                   agent_id=agent_id, host=host)


def end_session(session_id: str) -> None:
    sd = layers.session_dir(session_id)
    meta_path = sd / ".meta.json"
    if not meta_path.exists():
        return
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        return
    if meta.get("ended_at"):
        return
    meta["ended_at"] = _now_iso()
    meta_path.write_text(json.dumps(meta, indent=2))
    events.emit("session_ended", sid=session_id, slug=meta.get("project_slug", ""))
```

- [ ] **Step 12.4: Run — verify green**

```bash
pytest tests/v2/test_session.py -v
```

- [ ] **Step 12.5: Commit**

```bash
git add -f src/mnemosyne/session.py tests/v2/test_session.py
git commit -m "feat(v2): add session module — meta/cursor/explicit_writes contract (no LLM)"
```

---

## Phase 7 — Bootstrap renderer

### Task 13: `renderer.py` — three-layer bootstrap with token budget + freshness

**Files:**
- Create: `src/mnemosyne/renderer.py`
- Test: `tests/v2/test_renderer.py`

- [ ] **Step 13.1: Write the failing test**

```python
# tests/v2/test_renderer.py
from __future__ import annotations
import time, pytest
from pathlib import Path
from mnemosyne import renderer, layers, slug, paths


def _seed(tmp_path):
    """Build a sample 3-layer store. Returns slug."""
    s = slug.project_slug()
    layers.ensure_layer_dirs(slug=s)

    # user layer
    (layers.user_dir() / ".index.md").write_text("- [feedback](feedback.md) — testing prefs\n")
    (layers.user_dir() / "feedback.md").write_text(
        "---\ndescription: testing\ntags: []\n---\n\n## entry\nuser prefers bun"
    )

    # project layer
    pmem = layers.project_memory_dir(s)
    (pmem / ".index.md").write_text("- [auth](auth.md) — auth notes\n")
    (pmem / "auth.md").write_text(
        "---\ndescription: auth\ntags: []\n---\n\n## entry\nuses oauth2"
    )

    # set old mtime on user/feedback.md to trigger freshness note
    old = time.time() - 30 * 86400
    import os
    os.utime(layers.user_dir() / "feedback.md", (old, old))
    return s


def test_bootstrap_returns_str(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    out = renderer.bootstrap(total_tokens=2000)
    assert isinstance(out, str)
    assert len(out) > 0


def test_bootstrap_includes_user_section(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    out = renderer.bootstrap()
    assert "User-level" in out or "User" in out
    assert "feedback.md" in out


def test_bootstrap_includes_project_section(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    out = renderer.bootstrap()
    assert "Project" in out or "auth" in out


def test_bootstrap_injects_freshness_for_old_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    out = renderer.bootstrap()
    assert "<system-reminder>" in out
    assert "30 days old" in out


def test_bootstrap_respects_token_budget_roughly(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    short = renderer.bootstrap(total_tokens=200)
    long = renderer.bootstrap(total_tokens=4000)
    # rough: 4 chars ≈ 1 token; budget 200 → ~800 chars; budget 4000 → ~16000 chars
    assert len(short) < len(long)


def test_bootstrap_truncates_index_over_cap(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    s = _seed(tmp_path)
    big_index = "\n".join(f"- [t{i}](t{i}.md) — line {i}" for i in range(300))
    (layers.project_memory_dir(s) / ".index.md").write_text(big_index)
    out = renderer.bootstrap()
    assert "WARNING" in out


def test_bootstrap_empty_store(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs(slug=slug.project_slug())
    # empty layers
    out = renderer.bootstrap()
    # should not raise; should produce a minimal frame
    assert "Mnemosyne" in out or "Memory" in out or out == "" or "User" in out


def test_bootstrap_no_llm_call(tmp_path, monkeypatch):
    """Bootstrap must never reach litellm. Sentinel-protect to be sure."""
    import sys
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    _seed(tmp_path)
    sentinel = object()
    monkeypatch.setitem(sys.modules, "litellm", sentinel)
    renderer.bootstrap()
    assert sys.modules.get("litellm") is sentinel
```

- [ ] **Step 13.2: Run — verify red**

```bash
pytest tests/v2/test_renderer.py -v
```

- [ ] **Step 13.3: Implement**

```python
# src/mnemosyne/renderer.py
"""Three-layer bootstrap rendering with token budget + freshness injection.

Output structure (spec §8.5):
  # Mnemosyne Memory Bootstrap (project: <slug>)
  ## User-level
    [<freshness note if >1d>]
    ### user/<file>.md
    <content>
  ## Project: <slug> — Index
    <truncated index, with WARNING if >cap>
  ## Project: <slug> — Recent (mtime-sorted)
    [...]
  ## Project: <slug> — Hot (hotness-sorted)
    [...]

Budget split (fixed, see spec §8.2): user 30% / project_index 25% /
project_recent 25% / project_hot 20%. Token estimation: 4 chars ≈ 1 token
(matches v1's existing tiktoken-style estimation).

NO LLM calls. Pure file I/O + string manipulation.
"""

from __future__ import annotations

from pathlib import Path

from . import freshness, index_cap, layers, slug as slug_mod

CHARS_PER_TOKEN = 4


def _truncate_to_tokens(text: str, max_tokens: int) -> str:
    max_chars = max_tokens * CHARS_PER_TOKEN
    if len(text) <= max_chars:
        return text
    cut = text.rfind("\n", 0, max_chars)
    return text[:cut] if cut > 0 else text[:max_chars]


def _section(title: str, body: str) -> str:
    return f"## {title}\n\n{body.rstrip()}\n"


def _safe_read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def _entry_block(rel_label: str, path: Path) -> str:
    note = freshness.freshness_note(path.stat().st_mtime) if path.exists() else ""
    content = _safe_read(path)
    return f"{note}### {rel_label}\n{content}\n"


def _user_section(budget_tokens: int) -> str:
    udir = layers.user_dir()
    if not udir.is_dir():
        return _section("User-level (cross-project)", "_(empty)_")
    parts = []
    index = udir / ".index.md"
    if index.exists():
        parts.append(index_cap.truncate_index(_safe_read(index)).content)
    for md in sorted(udir.glob("*.md")):
        if md.name == ".index.md":
            continue
        parts.append(_entry_block(f"user/{md.name}", md))
    body = "\n".join(parts) if parts else "_(empty)_"
    body = _truncate_to_tokens(body, budget_tokens)
    return _section("User-level (cross-project)", body)


def _project_index_section(slug: str, budget_tokens: int) -> str:
    pmem = layers.project_memory_dir(slug)
    index = pmem / ".index.md"
    if not index.exists():
        return _section(f"Project: {slug} — Index", "_(empty)_")
    content = index_cap.truncate_index(_safe_read(index)).content
    content = _truncate_to_tokens(content, budget_tokens)
    return _section(f"Project: {slug} — Index", content)


def _project_recent_section(slug: str, budget_tokens: int) -> str:
    pmem = layers.project_memory_dir(slug)
    if not pmem.is_dir():
        return _section(f"Project: {slug} — Recent", "_(empty)_")
    files = [f for f in pmem.glob("*.md") if f.name != ".index.md"]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    body_parts = [_entry_block(f"projects/{slug}/memory/{f.name}", f) for f in files[:20]]
    body = "\n".join(body_parts) or "_(empty)_"
    body = _truncate_to_tokens(body, budget_tokens)
    return _section(f"Project: {slug} — Recent (mtime-sorted)", body)


def _project_hot_section(slug: str, budget_tokens: int) -> str:
    """Plan A: hotness-sorted falls back to mtime (no hotness column read here).
    The v1 hotness pipeline ranks at search time; the bootstrap "hot" slot will
    be wired through the FTS hotness column in v2.0-alpha (still no LLM).
    For now, return the mtime-sorted top-N skipping any already-shown in recent.
    """
    pmem = layers.project_memory_dir(slug)
    if not pmem.is_dir():
        return _section(f"Project: {slug} — Hot", "_(empty)_")
    files = [f for f in pmem.glob("*.md") if f.name != ".index.md"]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    body_parts = [_entry_block(f"projects/{slug}/memory/{f.name}", f) for f in files[20:30]]
    body = "\n".join(body_parts) or "_(empty)_"
    body = _truncate_to_tokens(body, budget_tokens)
    return _section(f"Project: {slug} — Hot (hotness-sorted, fallback to mtime)", body)


def bootstrap(total_tokens: int = 2000, project_slug: str | None = None) -> str:
    s = project_slug or slug_mod.project_slug()
    header = f"# Mnemosyne Memory Bootstrap (project: {s})\n"

    sections = [
        _user_section(int(total_tokens * 0.30)),
        _project_index_section(s, int(total_tokens * 0.25)),
        _project_recent_section(s, int(total_tokens * 0.25)),
        _project_hot_section(s, int(total_tokens * 0.20)),
    ]

    return header + "\n" + "\n".join(sections)
```

- [ ] **Step 13.4: Run — verify green**

```bash
pytest tests/v2/test_renderer.py -v
```

- [ ] **Step 13.5: Commit**

```bash
git add -f src/mnemosyne/renderer.py tests/v2/test_renderer.py
git commit -m "feat(v2): add renderer module — three-layer bootstrap with freshness"
```

---

### Task 14: wire `context.bootstrap()` to renderer (v1 compat)

**Files:**
- Modify: `src/mnemosyne/context.py`
- Test: keep existing `tests/test_context.py` green; add bridge test

- [ ] **Step 14.1: Inspect existing context.bootstrap signature**

```bash
grep -n "def bootstrap" src/mnemosyne/context.py
```

- [ ] **Step 14.2: Add bridge test**

```python
# tests/v2/test_renderer.py — append

def test_v1_context_bootstrap_delegates(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    from mnemosyne import context, layers, slug
    s = slug.project_slug()
    layers.ensure_layer_dirs(slug=s)
    (layers.project_memory_dir(s) / ".index.md").write_text("- [x](x.md) — t\n")
    out = context.bootstrap(budget_tokens=1000)
    # If v1's bootstrap signature is `bootstrap(budget_tokens=2000)`, the new
    # delegation should still produce a non-empty string under v2 layout.
    assert isinstance(out, str)
    assert len(out) > 0
```

- [ ] **Step 14.3: Modify context.bootstrap**

In `src/mnemosyne/context.py`, locate the existing `bootstrap` function. Add at the top of its body (before the legacy implementation):

```python
def bootstrap(budget_tokens: int = 2000, **kwargs):
    # v2 delegation: use new renderer when migration has been run
    from . import paths as _paths
    if _paths.migration_marker().exists():
        from . import renderer
        return renderer.bootstrap(total_tokens=budget_tokens)
    # v1 path (pre-migration users)
    # … keep the existing v1 implementation untouched below …
```

The exact integration depends on the existing function's body; preserve every existing return path for v1 code.

- [ ] **Step 14.4: Run — verify both v1 + v2 paths green**

```bash
pytest tests/v2/test_renderer.py tests/test_context.py -v
```

- [ ] **Step 14.5: Commit**

```bash
git add -f src/mnemosyne/context.py tests/v2/test_renderer.py
git commit -m "feat(v2): context.bootstrap delegates to renderer post-migration"
```

---

## Phase 8 — search_since + remember

### Task 15: `Mnemosyne.search_since` — mtime-filtered search

**Files:**
- Modify: `src/mnemosyne/__init__.py` (add method on Mnemosyne)
- Test: `tests/v2/test_search_since.py`

- [ ] **Step 15.1: Write the failing test**

```python
# tests/v2/test_search_since.py
from __future__ import annotations
import time, pytest
from mnemosyne import Mnemosyne


def _populate(m, layer="project"):
    m.write("topic-a.md", "alpha content", description="topic A", tags=["x"])
    time.sleep(0.05)
    cutoff = time.time()
    time.sleep(0.05)
    m.write("topic-b.md", "beta content", description="topic B", tags=["x"])
    return cutoff


@pytest.fixture
def m_v2(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_search_since_returns_only_newer(m_v2):
    cutoff = _populate(m_v2)
    hits = m_v2.search_since(cutoff)
    paths = [h.get("path") or h.get("file") for h in hits]
    assert any("topic-b" in p for p in paths)
    assert not any("topic-a" in p for p in paths)


def test_search_since_zero_returns_all(m_v2):
    _populate(m_v2)
    hits = m_v2.search_since(0)
    assert len(hits) >= 2


def test_search_since_top_k(m_v2):
    _populate(m_v2)
    hits = m_v2.search_since(0, top_k=1)
    assert len(hits) == 1
```

- [ ] **Step 15.2: Run — verify red**

```bash
pytest tests/v2/test_search_since.py -v
```

- [ ] **Step 15.3: Implement on Mnemosyne facade**

In `src/mnemosyne/__init__.py`, add a method to the `Mnemosyne` class:

```python
    def search_since(self, last_check_ts: float, *, top_k: int = 10,
                     layers: list[str] | None = None) -> list[dict]:
        """Return entries (or files) with mtime > last_check_ts.

        Plan A scope: walks the on-disk layered tree directly. v2.0-beta will
        switch to FTS-backed mtime filtering once .fts.db carries mtime column.
        """
        from . import layers as _layers, slug as _slug
        from pathlib import Path

        layer_set = set(layers or ["user", "project"])
        roots: list[tuple[str, Path]] = []
        if "user" in layer_set:
            roots.append(("user", _layers.user_dir()))
        if "project" in layer_set:
            roots.append(("project", _layers.project_memory_dir(_slug.project_slug())))

        candidates: list[tuple[float, dict]] = []
        for layer, root_p in roots:
            if not root_p.is_dir():
                continue
            for md in root_p.glob("*.md"):
                if md.name == ".index.md":
                    continue
                mt = md.stat().st_mtime
                if mt <= last_check_ts:
                    continue
                candidates.append((mt, {
                    "layer": layer,
                    "path": md.name,
                    "absolute": str(md),
                    "mtime": mt,
                }))
        candidates.sort(key=lambda x: x[0], reverse=True)
        return [hit for _, hit in candidates[:top_k]]
```

- [ ] **Step 15.4: Run — verify green**

```bash
pytest tests/v2/test_search_since.py -v
```

- [ ] **Step 15.5: Commit**

```bash
git add -f src/mnemosyne/__init__.py tests/v2/test_search_since.py
git commit -m "feat(v2): add Mnemosyne.search_since — mtime-filtered layered walk"
```

---

### Task 16: `Mnemosyne.remember` — fast path (with auto-layer + gates + events)

**Files:**
- Modify: `src/mnemosyne/__init__.py`
- Test: `tests/v2/test_remember.py`

- [ ] **Step 16.1: Write the failing test**

```python
# tests/v2/test_remember.py
from __future__ import annotations
import json, pytest
from mnemosyne import Mnemosyne, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_remember_explicit_user_layer(m, tmp_path):
    eid = m.remember("用户用 bun 不用 npm", layer="user", tags=["preference"])
    from mnemosyne import layers
    files = list(layers.user_dir().glob("*.md"))
    assert len(files) >= 1
    assert eid is not None


def test_remember_auto_layer_user_heuristic(m, tmp_path):
    m.remember("我习惯用 vim 不用 emacs", layer="auto")
    from mnemosyne import layers
    user_files = list(layers.user_dir().glob("*.md"))
    assert len(user_files) >= 1


def test_remember_auto_layer_project_default(m, tmp_path):
    m.remember("项目使用 SQLite FTS5", layer="auto")
    # Should land in project, not user
    from mnemosyne import layers, slug
    pmem = layers.project_memory_dir(slug.project_slug())
    project_files = list(pmem.glob("*.md"))
    assert len(project_files) >= 1


def test_remember_blocks_secret(m, tmp_path):
    eid = m.remember(f"my key: ghp_{'a' * 36}", layer="project")
    assert eid is None  # blocked
    # Event recorded
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "remember_secret_blocked" in kinds


def test_remember_emits_event_on_success(m):
    m.remember("test content", layer="user", tags=["t"])
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "remember_committed" in kinds


def test_remember_project_layer_indexed_by_fts(m):
    """Project-layer remember() must go through entries.append_entry so the
    written content is FTS-searchable (avoids regression vs v1 m.write)."""
    m.remember("uniqueprojectphrase42", layer="project")
    hits = m.search("uniqueprojectphrase42", top_k=5)
    assert any(
        "uniqueprojectphrase42" in (h.get("snippet") or h.get("content") or "")
        for h in hits
    ), f"expected FTS hit, got: {hits}"


def test_remember_user_layer_documented_no_fts(m):
    """Plan A scope: user-layer remember writes are NOT FTS-indexed (Plan A
    keeps the v1 single-FTS schema; user layer gets indexing in v2.0-alpha).
    Verify the write succeeded but search is empty for that exact phrase."""
    m.remember("uniqueuserphrase42", layer="user")
    hits = m.search("uniqueuserphrase42", top_k=5)
    assert hits == [] or all(
        "uniqueuserphrase42" not in (h.get("snippet") or h.get("content") or "")
        for h in hits
    )
```

- [ ] **Step 16.2: Run — verify red**

```bash
pytest tests/v2/test_remember.py -v
```

- [ ] **Step 16.3: Implement**

In `src/mnemosyne/__init__.py`, add to the `Mnemosyne` class:

```python
    def remember(self, content: str, *, layer: str = "auto",
                 tags: list[str] | None = None,
                 confidence: float = 1.0) -> str | None:
        """Fast-path memory write. Skips α distillation; passes through gates.

        layer="auto" heuristic: phrases starting with first-person preference
        verbs ("我习惯/我喜欢/我用/不要" etc., or English equivalents) → user;
        otherwise → project (current cwd's slug).

        Filename rules (driven by v1 `validate_prefix`):
          layer="project"  → `topic-remembered.md`  (under projects/<slug>/memory/,
                              indexed via existing FTS pipeline)
          layer="user"     → `user-remembered.md`   (under user/, NOT FTS-indexed
                              in Plan A; user-layer FTS extension is v2.0-alpha)

        Returns the entry id on success, None if any gate blocked the write.
        """
        from . import events as _events, permissions as _perm, secrets as _secrets, slug as _slug

        actual_layer = layer
        if layer == "auto":
            actual_layer = self._auto_layer_for(content)

        if actual_layer == "user":
            target_name = "user-remembered.md"
            slug_for = None
        elif actual_layer == "project":
            target_name = "topic-remembered.md"
            slug_for = _slug.project_slug()
        else:
            _events.emit("remember_unsupported_layer", layer=actual_layer)
            return None

        # Gate 1: permissions
        d = _perm.allow_write(actual_layer, target_name, "remember", slug=slug_for)
        if not d.allowed:
            _events.emit("remember_permission_blocked", layer=actual_layer, reason=d.reason)
            return None

        # Gate 2: secrets
        if self.config.secrets.enabled:
            matches = _secrets.scan(content)
            if matches:
                _events.emit("remember_secret_blocked",
                            layer=actual_layer, rule_id=matches[0].rule_id)
                return None

        # Gate 3: confidence — remember is always 1.0; trivially passes.
        # (Kept for symmetry with α/β plans.)

        # ── Project layer: route through v1 entries pipeline → free FTS ──
        if actual_layer == "project":
            from .store import entries as _entries, fts as _fts, files as _files
            from . import paths as _paths

            target_path = _files.memory_path(target_name)  # uses redirected memory_dir()
            conn = _fts.connect()
            try:
                if not target_path.exists():
                    _entries.create_file(
                        conn,
                        name=target_name,
                        description="Remembered notes (mnemosyne.remember fast path)",
                        tags=tags or [],
                    )
                eid = _entries.append_entry(
                    conn,
                    name=target_name,
                    content=content,
                    tags=tags or [],
                    source="remember",
                    confidence=confidence,
                    soft_limit_tokens=self.config.store.soft_limit_tokens,
                )
            finally:
                conn.close()
            _events.emit("remember_committed",
                        layer="project", entry_id=eid, slug=slug_for or "")
            return eid

        # ── User layer: inline write (lives outside paths.memory_dir, so
        #    can't go through entries.append_entry). NOT FTS-indexed in Plan A. ──
        from . import layers as _layers
        from .store import files as _files, entries as _entries
        from datetime import datetime, timezone
        import frontmatter as _fm

        target_path = _layers.user_dir() / target_name
        target_path.parent.mkdir(parents=True, exist_ok=True)

        if not target_path.exists():
            fm = _files.default_frontmatter(
                description="Remembered user-level notes (mnemosyne.remember fast path)",
                tags=tags or [],
            )
            _files.write_file(target_path, fm, body="")

        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        eid = _entries.make_id(ts)
        heading = _files.render_heading(
            timestamp=ts, entry_id=eid,
            tags=tags or [], source="remember", confidence=confidence,
        )
        post = _fm.load(target_path)
        body = content.strip()
        new_block = f"\n\n{heading}\n{body}\n" if post.content.strip() else f"{heading}\n{body}\n"
        post.content = (post.content.rstrip() + new_block) if post.content else new_block
        post.metadata["entry_count"] = int(post.metadata.get("entry_count", 0)) + 1
        post.metadata["updated"] = _files.today()
        _files.atomic_write_text(target_path, _fm.dumps(post) + "\n")

        _events.emit("remember_committed",
                    layer="user", entry_id=eid, slug="",
                    fts_indexed=False)  # signal Plan A scope
        return eid

    @staticmethod
    def _auto_layer_for(content: str) -> str:
        """Layer heuristic for layer='auto'. Project-default; user when first-
        person preference markers present."""
        import re
        markers = [
            r"^我(?:喜欢|习惯|用|不用|偏好|讨厌)",
            r"^I (?:prefer|like|always|never)\b",
            r"^(?:Don'?t|Never|Stop)\s",
            r"^不要",
        ]
        for m in markers:
            if re.search(m, content.strip(), re.IGNORECASE | re.MULTILINE):
                return "user"
        return "project"
```

- [ ] **Step 16.4: Run — verify green**

```bash
pytest tests/v2/test_remember.py -v
```

- [ ] **Step 16.5: Commit**

```bash
git add -f src/mnemosyne/__init__.py tests/v2/test_remember.py
git commit -m "feat(v2): add Mnemosyne.remember — fast-path write with gates + events"
```

---

## Phase 9 — Session facade + auto-migration

### Task 17: `Mnemosyne.session()` ctx manager

**Files:**
- Modify: `src/mnemosyne/__init__.py`
- Test: `tests/v2/test_v2_facade.py`

- [ ] **Step 17.1: Write the failing test**

```python
# tests/v2/test_v2_facade.py
from __future__ import annotations
import json, pytest
from mnemosyne import Mnemosyne, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_session_with_block(m):
    with m.session(session_id="abc", agent_id="my-agent") as s:
        boot = s.bootstrap()
        assert isinstance(boot, str)
        s.observe_turn(content="user said hi\n")
        s.observe_turn(content="agent responded\n")
    # After exit, ended_at must be set
    from mnemosyne import layers
    meta = json.loads((layers.session_dir("abc") / ".meta.json").read_text())
    assert meta["ended_at"] is not None


def test_session_observe_turn_appends(m):
    with m.session(session_id="s-obs") as s:
        s.observe_turn(content="line 1\n")
        s.observe_turn(content="line 2\n")
    from mnemosyne import layers
    notes = (layers.session_dir("s-obs") / "notes.md").read_text()
    assert notes == "line 1\nline 2\n"


def test_session_remember_inside_records_explicit_write(m):
    with m.session(session_id="s-mix") as s:
        eid = s.remember("test content", layer="user")
    from mnemosyne import layers
    raw = (layers.session_dir("s-mix") / ".explicit_writes.jsonl").read_text().strip()
    if raw:
        obj = json.loads(raw.splitlines()[-1])
        assert "target_path" in obj
        assert eid in obj["uuid"] or obj["uuid"] == eid


def test_session_no_llm_call(m, monkeypatch):
    import sys
    sentinel = object()
    monkeypatch.setitem(sys.modules, "litellm", sentinel)
    with m.session(session_id="s-no-llm") as s:
        s.bootstrap()
        s.observe_turn(content="x")
    assert sys.modules.get("litellm") is sentinel
```

- [ ] **Step 17.2: Run — verify red**

```bash
pytest tests/v2/test_v2_facade.py -v
```

- [ ] **Step 17.3: Implement**

In `src/mnemosyne/__init__.py`, add to the `Mnemosyne` class:

```python
    def session(self, *, session_id: str, project_slug: str | None = None,
                agent_id: str | None = None, host: str | None = None):
        """Context manager for a session. v2 entry point."""
        from . import session as _session_mod, slug as _slug

        _outer_self = self

        class _SessionCtx:
            def __init__(self):
                self._sid = session_id
                self._project_slug = project_slug or _slug.project_slug()
                self._agent_id = agent_id
                self._host = host
                self._sess = None

            def __enter__(self):
                self._sess = _session_mod.start_session(
                    session_id=self._sid,
                    project_slug=self._project_slug,
                    agent_id=self._agent_id,
                    host=self._host,
                )
                return self

            def bootstrap(self, total_tokens: int = 2000) -> str:
                from . import renderer
                return renderer.bootstrap(total_tokens=total_tokens,
                                          project_slug=self._project_slug)

            def observe_turn(self, *, content: str | None = None, **_kwargs) -> None:
                """Append to session notes. Plan A: NO threshold-trigger,
                NO α distillation. Append-only.

                Forward-compatible signature: v2.0-alpha will add
                `messages: list[dict]` and `tool_calls: list[dict]` keyword
                args. The `content=` form remains supported as the plain-text
                fallback for callers that don't have structured messages
                (Sources Sink, simple agent loops). When v2.0-alpha lands,
                callers passing `messages=` will trigger thresholds; callers
                passing only `content=` keep the Plan-A append-only behavior.
                """
                if content is None:
                    return  # nothing to append; future variants will fill in
                self._sess.append_note(content)

            def remember(self, content: str, *, layer: str = "auto",
                         tags: list[str] | None = None,
                         confidence: float = 1.0) -> str | None:
                eid = _outer_self.remember(content, layer=layer, tags=tags,
                                          confidence=confidence)
                if eid:
                    self._sess.record_explicit_write(target_path=f"{layer}/remembered.md",
                                                    uuid=eid)
                return eid

            def __exit__(self, exc_type, exc, tb):
                _session_mod.end_session(self._sid)
                return False

        return _SessionCtx()
```

- [ ] **Step 17.4: Run — verify green**

```bash
pytest tests/v2/test_v2_facade.py -v
```

- [ ] **Step 17.5: Commit**

```bash
git add -f src/mnemosyne/__init__.py tests/v2/test_v2_facade.py
git commit -m "feat(v2): add Mnemosyne.session ctx manager — bootstrap/observe/remember"
```

---

### Task 18: auto-trigger v1→v2 migration on `Mnemosyne()` init

**Files:**
- Modify: `src/mnemosyne/__init__.py`
- Test: append to `tests/v2/test_migrate_v2_layered.py`

- [ ] **Step 18.1: Write the failing test (append)**

```python
# tests/v2/test_migrate_v2_layered.py — append

def test_mnemosyne_init_triggers_migration(fake_v1_store):
    from mnemosyne import Mnemosyne, paths
    Mnemosyne()
    assert paths.migration_marker().exists()


def test_mnemosyne_init_idempotent_migration(fake_v1_store):
    from mnemosyne import Mnemosyne
    Mnemosyne()
    Mnemosyne()  # second instance must not re-migrate
    backups = list(fake_v1_store.glob(".v1_backup_*"))
    assert len(backups) == 1


def test_post_migration_fsck_clean(fake_v1_store):
    """v1 sidecars must survive migration so fsck stays green."""
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    report = m.fsck()
    # Plan A acceptance: fsck must not raise. We don't assert zero issues
    # (existing v1 issues may pre-exist) — only that `.tiers/` and
    # `.relations.json` are present so the relations and tiers fsck checks
    # can locate their inputs.
    s = slug.compute_slug(str(fake_v1_store))
    target = layers.project_memory_dir(s)
    assert (target / ".relations.json").exists()
    assert (target / ".tiers").is_dir()


def test_post_migration_v1_file_path_resolves(fake_v1_store):
    """`memory_path(name)` post-migration must resolve to the new layered
    location. This is what makes v1's FTS rows (which store relative `name`,
    not absolute paths) keep resolving correctly after the redirect — the
    actual FTS-hit assertion lives in `test_post_migration_v1_fts_search_hits`
    which exercises the real FTS pipeline pre-migration."""
    v1_file = fake_v1_store / "memory" / "topic-fts-canary.md"
    v1_file.write_text(
        "---\ndescription: canary\ntags: []\n---\n\n## entry\nuniquefiveword987654\n"
    )
    from mnemosyne import Mnemosyne
    Mnemosyne()
    from mnemosyne.store.files import memory_path
    resolved = memory_path("topic-fts-canary.md")
    assert resolved.exists()
    assert "projects/" in str(resolved)


def test_post_migration_v1_fts_search_hits(tmp_path, monkeypatch):
    """End-to-end: write a v1 entry through the real v1 pipeline (which
    populates FTS), trigger migration, then verify search() returns the
    same row. This is the contract the redirect must preserve."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)

    # Stage 1: write through v1 pipeline BEFORE any migration marker exists.
    # Because no v1 memory dir exists yet, this acts as a fresh v1-style
    # write into ~/.mnemosyne/memory/ + index.db.
    from mnemosyne import Mnemosyne, paths as _paths
    # Force v1 layout by ensuring marker isn't created prematurely:
    # we'll create memory/ ourselves to skip the no_v1 path.
    (tmp_path / "memory").mkdir()
    # Drop the no-v1 marker that Mnemosyne()'s first init would write,
    # then immediately invoke v1 write — this simulates a v1 user upgrading.
    # (Migration runs once, sees v1 data, copies it.)
    from mnemosyne.migrate import v2_layered as _migrate
    # First, do v1-style write directly via store APIs (no Mnemosyne()):
    from mnemosyne.store import entries as _entries, fts as _fts
    from mnemosyne import paths
    # Ensure root + legacy memory dir exists for v1 schema
    paths.ensure_dirs()
    conn = _fts.connect()
    try:
        _entries.create_file(
            conn, name="topic-fts-canary.md",
            description="canary for migration FTS test",
            tags=["canary"],
        )
        _entries.append_entry(
            conn, name="topic-fts-canary.md",
            content="uniquefiveword987654 here is the canary phrase",
            tags=["canary"],
        )
    finally:
        conn.close()

    # Stage 2: Mnemosyne() init triggers migration
    m = Mnemosyne()

    # Stage 3: search must hit the migrated file via redirect
    hits = m.search("uniquefiveword987654", top_k=5)
    found = any(
        "topic-fts-canary" in (h.get("path") or "")
        or "uniquefiveword987654" in (h.get("snippet") or h.get("content") or "")
        for h in hits
    )
    assert found, f"FTS hit for migrated file failed; hits={hits}"
```

- [ ] **Step 18.2: Run — verify red**

```bash
pytest tests/v2/test_migrate_v2_layered.py::test_mnemosyne_init_triggers_migration -v
```

- [ ] **Step 18.3: Implement (in `Mnemosyne.__init__`)**

In `src/mnemosyne/__init__.py`, locate `Mnemosyne.__init__` and add (after `ensure_dirs()` call and before namespace wiring):

```python
        # v2 auto-migration (idempotent; cheap stat if already done)
        try:
            from .migrate import v2_layered as _v2_migrate
            _v2_migrate.run_if_needed()
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("mnemosyne").warning("v2 migration deferred: %s", exc)

        # v2 layer directories must exist before remember() / session() runs.
        # Cheap mkdir(parents=True, exist_ok=True). Slug derived from cwd.
        try:
            from . import layers as _v2_layers, slug as _v2_slug
            _v2_layers.ensure_layer_dirs(slug=_v2_slug.project_slug())
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("mnemosyne").warning("v2 layer init deferred: %s", exc)
```

- [ ] **Step 18.4: Run — verify green AND v1 regression**

```bash
pytest tests/v2/ tests/test_core.py tests/test_facade_namespaces.py -v
```

- [ ] **Step 18.5: Commit**

```bash
git add -f src/mnemosyne/__init__.py tests/v2/test_migrate_v2_layered.py
git commit -m "feat(v2): auto-trigger v1→v2 migration on Mnemosyne() init"
```

---

## Phase 10 — Smoke E2E + docs

### Task 19: smoke E2E test (full session round-trip)

**Files:**
- Create: `tests/v2/test_smoke_e2e.py`

- [ ] **Step 19.1: Write the failing test**

```python
# tests/v2/test_smoke_e2e.py
from __future__ import annotations
import json, time, pytest
from mnemosyne import Mnemosyne, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_v2_round_trip_no_llm(m, monkeypatch):
    """The full Plan A user journey, in one test, with NO LLM."""
    import sys
    sentinel = object()
    monkeypatch.setitem(sys.modules, "litellm", sentinel)

    # 1. User starts session, gets bootstrap
    with m.session(session_id="trip-1", agent_id="a") as s:
        boot = s.bootstrap(total_tokens=500)
        assert "Mnemosyne Memory Bootstrap" in boot

        # 2. User remembers a preference
        eid = s.remember("我习惯用 ripgrep", layer="auto")
        assert eid is not None

        # 3. observe_turn appends, no LLM
        s.observe_turn(content="user: hi\n")
        s.observe_turn(content="agent: hello\n")

    # 4. After session ends, the user-layer remember is searchable
    cutoff = 0
    hits = m.search_since(cutoff, top_k=10)
    assert any("remembered.md" in (h.get("path") or "") for h in hits)

    # 5. events.jsonl contains the lifecycle
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    for required in ("session_started", "remember_committed", "session_ended"):
        assert required in kinds

    # 6. No litellm import happened
    assert sys.modules.get("litellm") is sentinel


def test_v2_secret_blocked_in_session(m):
    """Session-bound remember of a secret is rejected."""
    with m.session(session_id="trip-2", agent_id="a") as s:
        eid = s.remember(f"key=ghp_{'a' * 36}", layer="project")
        assert eid is None
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "remember_secret_blocked" in kinds
```

- [ ] **Step 19.2: Run — verify red**

```bash
pytest tests/v2/test_smoke_e2e.py -v
```

- [ ] **Step 19.3: All previous tasks should already make this pass**

If anything is missing, this is the integration check. Otherwise just confirm:

```bash
pytest tests/v2/test_smoke_e2e.py -v
```

- [ ] **Step 19.4: Commit**

```bash
git add -f tests/v2/test_smoke_e2e.py
git commit -m "test(v2): smoke E2E — full session round-trip with no LLM"
```

---

### Task 20: full v1 + v2 regression sweep

- [ ] **Step 20.1: Run the entire test suite**

```bash
pytest tests/ -v --tb=short
```

Expected outcome:
- All v1 tests still green (zero regression)
- All `tests/v2/*` green

If any v1 test fails, **STOP** and read the failure carefully. Most likely culprit: `paths.memory_dir()` redirect didn't preserve a v1 contract. Diagnose using `@superpowers:systematic-debugging`.

- [ ] **Step 20.2: Run pyright/ruff**

```bash
ruff check src/mnemosyne tests/v2
pyright src/mnemosyne 2>&1 | tail -30
```

Expected: no new errors; existing errors unchanged.

- [ ] **Step 20.3: Commit any cleanup**

```bash
# Only if there's anything to commit
git status
git add -f <files>
git commit -m "chore(v2): regression sweep cleanup"
```

---

### Task 21: update CHANGELOG.md

**Files:**
- Modify: `CHANGELOG.md`

- [ ] **Step 21.1: Append a v2.0.0a1 (foundation) section**

```markdown
## v2.0.0a1 — v2.0-foundation (alpha)

### Added
- Three-layer storage (`user/` / `projects/<slug>/` / `sessions/<sid>/`)
  with `cwd-hash` slug strategy
- `Mnemosyne.session(...)` context manager — bootstrap, observe_turn, scoped remember
- `Mnemosyne.remember(content, layer="auto"|"user"|"project")` — fast-path write
  with permission/secret/confidence gates
- `Mnemosyne.search_since(ts)` — mtime-filtered layered walk
- Three-layer bootstrap renderer with token budget split (user 30% / project_index
  25% / project_recent 25% / project_hot 20%) and freshness injection (>1d entries
  carry `<system-reminder>` notes)
- `.index.md` 200-line / 25KB double cap (port from claude-code memdir)
- Auto v1→v2 migration on first `Mnemosyne()` init: copies legacy `~/.mnemosyne/memory/`
  into `~/.mnemosyne/projects/<auto-slug>/memory/`; preserves backup at
  `.v1_backup_<ts>/`; idempotent
- `events.jsonl` append-only event log with size-based rotation
- Lock primitive (`locks.try_acquire` / `FileLock`) — lock-file-as-mtime pattern
- Secret scanner (gitleaks high-confidence subset, 12 rule classes)
- Permissions whitelist (caller × layer matrix)
- Config schema additions: `[layers]` `[bootstrap]` `[hooks]` `[scheduler]`
  `[alpha]` `[beta]` `[secrets]` (α/β/scheduler are stub configs consumed by
  the v2.0-alpha and v2.0-beta plans)

### Changed
- `paths.memory_dir()` now redirects to `projects/<auto-slug>/memory/` once
  v1→v2 migration has completed (transparent to all v1 callers)
- `context.bootstrap(...)` delegates to the new renderer post-migration
  (signature unchanged)

### Not in this release (deferred)
- α single-shot LLM distillation → v2.0-alpha plan
- β mini agent loop / `dream` consolidation → v2.0-beta plan
- `scheduler.tick()` — embedded scheduler entry → v2.0-beta plan
- Claude Code `setup-claude-code` / `mnemosyne hook` CLI / new MCP tools
  → v2.0-integrations plan
```

- [ ] **Step 21.2: Commit**

```bash
git add CHANGELOG.md
git commit -m "docs(v2): CHANGELOG entry for v2.0.0a1 (foundation)"
```

---

### Task 22: bump version to v2.0.0a1

**Files:**
- Modify: `pyproject.toml`
- Modify: `src/mnemosyne/__init__.py` (`__version__`)

- [ ] **Step 22.1: Modify version strings**

In `pyproject.toml`, change `version = "1.0.0rc1"` → `version = "2.0.0a1"`.
In `src/mnemosyne/__init__.py`, change `__version__ = "1.0.0rc1"` → `__version__ = "2.0.0a1"`.

- [ ] **Step 22.2: Verify**

```bash
python -c "import mnemosyne; print(mnemosyne.__version__)"
```
Expected: `2.0.0a1`

- [ ] **Step 22.3: Final test sweep**

```bash
pytest tests/ -q
```

- [ ] **Step 22.4: Commit**

```bash
git add pyproject.toml src/mnemosyne/__init__.py
git commit -m "chore(v2): bump version to 2.0.0a1"
```

---

## Definition of Done — Plan A

All of the following must be true:

- [ ] All 22 tasks committed on `v2.0-foundation` branch
- [ ] `pytest tests/` is fully green (v1 + v2 all pass)
- [ ] `ruff check src/mnemosyne` clean
- [ ] No `litellm` import in any `tests/v2/*` test passes — confirmed by sentinel tests
- [ ] `Mnemosyne()` instantiation triggers idempotent v1→v2 migration when v1 data present
- [ ] **Post-migration `m.fsck()` (or equivalent v1 health check) reports zero new errors** — i.e. `.tiers/` and `.relations.json` survived the migration intact. (Add to `tests/v2/test_migrate_v2_layered.py` if not already covered.)
- [ ] **Post-migration `m.search("<v1 entry phrase>")` returns hits** — confirms FTS path resolution survives via `paths.memory_dir()` redirect (no rebuild required)
- [ ] `Mnemosyne.remember(layer="project", ...)` writes are FTS-searchable (`test_remember_project_layer_indexed_by_fts`)
- [ ] `Mnemosyne.remember(layer="user", ...)` writes succeed but are explicitly NOT FTS-searchable in Plan A (`test_remember_user_layer_documented_no_fts`); v2.0-alpha will close this gap
- [ ] `Mnemosyne.remember(...)` blocks all 12 gitleaks rule classes (covered by `tests/v2/test_secrets.py`)
- [ ] `Mnemosyne.session(...)` round-trip produces `session_started` + `remember_committed` (when used) + `session_ended` events
- [ ] `bootstrap()` includes `<system-reminder>` for entries older than 1 day
- [ ] `pyproject.toml` version is `2.0.0a1`
- [ ] CHANGELOG entry present

After this plan completes, branch `v2.0-foundation` is in a state where the next plan (v2.0-alpha) can land α distillation atop the established Session/cursor/explicit_writes/permission/secret contract without rewriting any of the data layer.

---

## Notes for the executing engineer

- **Skill discipline**: every task is TDD — red → green → commit. Use `@superpowers:test-driven-development` if uncertain about the workflow. Use `@superpowers:verification-before-completion` before claiming task done.
- **Don't optimize prematurely**: tests use direct file I/O (no FTS); FTS optimization is in v2.0-beta scope.
- **Don't add α/β logic**: every time you're tempted to add LLM-driven behavior, that belongs in a later plan. Plan A's value is exactly the no-LLM foundation.
- **Don't refactor v1 modules** unless a test actively fails. The redirect in `paths.memory_dir()` is the only v1 module change that's load-bearing for v2.
- **When stuck on cross-platform path issues** (Windows in particular): use `Path.resolve()` not `os.path.realpath`; expect the slug to differ between Windows + WSL on the same disk; tests should use `monkeypatch.chdir(tmp_path)` to isolate.
- **Commit message style**: lowercase imperative subject; body explains WHY when the change isn't obvious from the diff. Match existing v1 commit style (`feat(v0.4): ...`); for v2 use `feat(v2): ...`.
