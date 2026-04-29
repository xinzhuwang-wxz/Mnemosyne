# Mnemosyne v0.4 — Source Ecosystem Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Open up Mnemosyne to non-manual signal sources. Ship a Source/Sink/Daemon protocol so any signal stream (screen capture, chat scraper, log tail, browser history) can flow into the same extractor → dedup → index → relations pipeline as a manual write. Stand up `mnemosyne-source-mac` as the proof-point and reference implementation. Land OC migration so the author can replace the existing OpenChronicle store end-to-end.

**Architecture:** Two repos.

1. **`mnemosyne` (this repo):** new `sources/` subpackage (protocol, sink, daemon, demo source, OC migration). New CLI commands. macOS CI lane. Docs. **No Swift, no native macOS dependencies.**
2. **`mnemosyne-source-mac` (sibling, new repo):** vendors OpenChronicle's Swift `capture/` binary + `scheduler.py`. Implements the `Source` protocol so `Daemon.register(MacSource())` is the entire integration. Independent versioning, sibling PyPI package.

**Tech Stack:** Python 3.11+ (existing), no new hard deps in core. Mac source repo: Swift toolchain on macOS only.

**Reference spec:** `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md` §8 (Source protocol) and §9.5 (Migration).
**Previous plan:** `docs/superpowers/plans/2026-04-30-mnemosyne-v0.3-agentic.md`
**OC source available locally at:** `~/.hermes/OpenChronicle/` (read-only reference for vendoring).

---

## File Structure

### New files (this repo)
```
src/mnemosyne/
  sources/
    __init__.py
    protocol.py            # Observation / Sink / Source Protocols (~80 LOC)
    sink.py                # MnemosyneSink: dedup + payload→content + write
    daemon.py              # Daemon: register / start_all / stop_all / supervision
    dedup.py               # cross-source rolling fingerprint window
    demo_log.py            # pure-Python reference source (tails a file)
  migrate/
    __init__.py
    openchronicle.py       # OC compressed-memory + chronicle.json parser

tests/
  test_source_protocol.py  # Observation roundtrip, runtime_checkable
  test_sink.py             # dedup, path resolution, content templating
  test_daemon.py           # register/start/stop + supervised restart
  test_demo_source.py      # E2E: file tail → Observation → entry → search
  test_oc_migration.py     # parser + 7-prefix remap on a fixture OC store
  fixtures/
    oc_store_small/        # tiny OC fixture for migration tests

docs/
  sources.md               # protocol + tutorial: write your own source
  privacy.md               # screen-capture defaults, four-touchpoint policy

examples/
  custom_source_template.py  # protocol-implementation cookbook
  log_tail_source_demo.py    # runnable demo with mnemosyne/sources/demo_log.py

.github/workflows/
  mac-test.yml             # macOS runner — Swift compile + mac source tests
```

### Modified files (this repo)
```
src/mnemosyne/
  __init__.py              # +m.sources namespace
  _namespaces.py           # +SourcesNS (register, list, start, stop, health)
  cli.py                   # +sources / screen / migrate subcommands
  config.py                # +[sources] section (dedup window, raw archive retention)

CHANGELOG.md               # v0.4 entry
README.md                  # update: source ecosystem, mac source install hint, privacy default
```

### New sibling repo (separate work, not in this branch)
```
mnemosyne-source-mac/
  pyproject.toml           # depends on mnemosyne >= 0.4
  src/mnemosyne_source_mac/
    __init__.py            # exports MacSource
    source.py              # implements mnemosyne.sources.Source protocol
    scheduler.py           # vendored from OC, adapted to call sink.observe()
    raw_archive.py         # configurable-retention ring buffer
    capture/               # vendored OC Swift component (binary + sources)
  README.md                # screenshot-off banner; install + claude desktop hookup
  LICENSE                  # MIT
  .github/workflows/test.yml  # macOS-only
```

---

## Pre-flight

- [ ] **P1: Confirm v0.3 baseline still green**

```bash
.venv/bin/python -m pytest tests/ -v
```

Expected: 91/91 pass.

- [ ] **P2: Confirm starting point is at or after v0.3-internal tag**

```bash
git tag --list | grep v0.3-internal
git log --oneline -1
```

- [ ] **P3: Create v0.4 feature branch**

```bash
git switch -c v0.4-sources
```

- [ ] **P4: Snapshot the OC reference for vendoring**

```bash
ls ~/.hermes/OpenChronicle/src/openchronicle/capture/
ls ~/.hermes/OpenChronicle/src/openchronicle/scheduler.py
```

Confirm the local OC tree exists. Sibling repo work depends on it. If missing, halt and resolve before continuing.

---

## Phase 1: Source protocol — core (Tasks 1-5)

### Task 1: `sources/protocol.py` — Observation, Sink, Source

**Files:**
- Create: `src/mnemosyne/sources/__init__.py`
- Create: `src/mnemosyne/sources/protocol.py`
- Test: `tests/test_source_protocol.py`

- [ ] **Step 1: Write failing tests**

```python
# tests/test_source_protocol.py
from mnemosyne.sources.protocol import Observation, Sink, Source

def test_observation_required_fields():
    obs = Observation(source="demo", timestamp="2026-04-30T12:00:00",
                      fingerprint="abc123", payload={"text": "hello"})
    assert obs.confidence == 0.5
    assert obs.raw is None
    assert obs.hint_tags == []

def test_sink_runtime_checkable():
    class TinySink:
        def observe(self, obs): self.last = obs
    assert isinstance(TinySink(), Sink)

def test_source_runtime_checkable():
    class TinySource:
        name = "tiny"
        def start(self, sink): pass
        def stop(self): pass
        def health(self): return {"ok": True}
        def poll(self): return None
    assert isinstance(TinySource(), Source)
```

- [ ] **Step 2: Implement** `src/mnemosyne/sources/protocol.py`

```python
"""Source protocol — Observation dataclass + Sink/Source Protocols.

See spec §8.1.  Forward-compat contract: implementations MUST tolerate
unknown fields on Observation (we may extend it in v1.x).
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Iterator, Optional, Protocol, runtime_checkable

@dataclass
class Observation:
    source: str
    timestamp: str
    fingerprint: str
    payload: dict
    raw: Optional[dict] = None
    hint_path: Optional[str] = None
    hint_tags: list[str] = field(default_factory=list)
    confidence: float = 0.5

@runtime_checkable
class Sink(Protocol):
    def observe(self, obs: Observation) -> None: ...

@runtime_checkable
class Source(Protocol):
    name: str
    def start(self, sink: Sink) -> None: ...
    def stop(self) -> None: ...
    def health(self) -> dict: ...
    def poll(self) -> Optional[Iterator[Observation]]: ...
```

- [ ] **Step 3: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_source_protocol.py -v
git add src/mnemosyne/sources/__init__.py src/mnemosyne/sources/protocol.py tests/test_source_protocol.py
git commit -m "feat(sources): Observation + Sink/Source Protocol surface"
```

---

### Task 2: `sources/dedup.py` — cross-source fingerprint window

**Files:**
- Create: `src/mnemosyne/sources/dedup.py`
- Modify: `src/mnemosyne/config.py` (+`[sources] dedup_window_seconds = 3600`)
- Test: `tests/test_sink.py` (parts that test dedup; sink itself in Task 3)

- [ ] **Step 1: Write failing test for dedup window**

```python
# tests/test_sink.py (partial)
from mnemosyne.sources.dedup import FingerprintWindow

def test_dedup_window_first_wins():
    win = FingerprintWindow(window_seconds=3600)
    assert win.allow("abc", ts=0) is True
    assert win.allow("abc", ts=1) is False  # dup within window
    assert win.allow("abc", ts=3601) is True  # window expired

def test_dedup_window_isolates_keys():
    win = FingerprintWindow(window_seconds=60)
    assert win.allow("abc", ts=0) is True
    assert win.allow("def", ts=10) is True
```

- [ ] **Step 2: Implement** — single-process, in-memory `dict[str, int_seconds]`. On `allow()`, prune entries older than `window_seconds` from `now`. Return False if fingerprint seen within window, True otherwise. **No persistence across restarts** — daemon-lifetime only (intentional; cross-process dedup is out of scope per spec §12).

- [ ] **Step 3: Wire config**

In `config.py`:
```python
@dataclass
class SourcesConfig:
    dedup_window_seconds: int = 3600
    raw_archive_days: int = 7
    sources_enabled: list[str] = field(default_factory=list)
```

Add `sources: SourcesConfig` to `Config`.

- [ ] **Step 4: Run + commit**

```bash
git add src/mnemosyne/sources/dedup.py src/mnemosyne/config.py tests/test_sink.py
git commit -m "feat(sources): FingerprintWindow + [sources] config section"
```

---

### Task 3: `sources/sink.py` — `MnemosyneSink.observe()`

**Files:**
- Create: `src/mnemosyne/sources/sink.py`
- Test: `tests/test_sink.py` (extend)

`MnemosyneSink.observe(obs)` is the unification point. Steps for each Observation (per spec §8.2):

1. **Cross-source dedup** via `FingerprintWindow` keyed on `obs.fingerprint`.
2. **Render content** from `obs.payload` using a per-source template (default: pretty-printed key/value lines).
3. **Resolve target path** — `obs.hint_path` if it satisfies the 7-prefix invariant; else daily-rollup `event-{YYYY-MM-DD}.md`.
4. **Write** via `m.write(...)` so the existing extractor / index / relations pipeline runs unchanged.

- [ ] **Step 1: Failing tests**

```python
# tests/test_sink.py
def test_sink_writes_through_facade(tmp_mnemo):
    from mnemosyne.sources.sink import MnemosyneSink
    from mnemosyne.sources.protocol import Observation
    sink = MnemosyneSink(tmp_mnemo)
    obs = Observation(source="screen", timestamp="2026-04-30T12:00",
                      fingerprint="x1", payload={"text": "hello world", "app": "Cursor"})
    sink.observe(obs)
    results = tmp_mnemo.search("hello world")
    assert results, "observation should surface as a searchable entry"

def test_sink_dedups_within_window(tmp_mnemo):
    sink = MnemosyneSink(tmp_mnemo, dedup_window_seconds=3600)
    o = Observation(source="x", timestamp="t", fingerprint="dup",
                    payload={"text": "same"})
    sink.observe(o); sink.observe(o)
    n = len(tmp_mnemo.search("same"))
    assert n == 1, "second observation with same fingerprint must dedupe"

def test_sink_uses_hint_path_when_valid(tmp_mnemo):
    obs = Observation(source="s", timestamp="t", fingerprint="f",
                      payload={"text": "x"}, hint_path="user-notes.md")
    sink = MnemosyneSink(tmp_mnemo)
    sink.observe(obs)
    assert any(r["path"] == "user-notes.md" for r in tmp_mnemo.search("x"))

def test_sink_falls_back_to_event_rollup(tmp_mnemo):
    obs = Observation(source="s", timestamp="2026-04-30T12:00",
                      fingerprint="f", payload={"text": "y"})
    sink = MnemosyneSink(tmp_mnemo)
    sink.observe(obs)
    assert any(r["path"] == "event-2026-04-30.md" for r in tmp_mnemo.search("y"))
```

`tmp_mnemo` is a fixture in `tests/conftest.py` returning a fresh `Mnemosyne()` rooted in a temp dir.

- [ ] **Step 2: Implement** `MnemosyneSink`

```python
class MnemosyneSink:
    def __init__(self, mnemosyne, *, dedup_window_seconds: int | None = None,
                 templates: dict | None = None):
        self._m = mnemosyne
        secs = dedup_window_seconds or mnemosyne.config.sources.dedup_window_seconds
        self._dedup = FingerprintWindow(window_seconds=secs)
        self._templates = templates or {}

    def observe(self, obs: Observation) -> None:
        if not self._dedup.allow(obs.fingerprint, ts=_to_epoch(obs.timestamp)):
            return
        content = self._render(obs)
        path = self._resolve_path(obs)
        self._m.write(path, content, source=obs.source,
                      confidence=obs.confidence, tags=obs.hint_tags or None,
                      description=self._description_for(path))
```

`_render(obs)` looks up a template; default formats payload keys/values in a stable order so dedup-by-content also lines up.

`_resolve_path(obs)` validates `obs.hint_path` against `store.files.validate_prefix()`; on failure falls back to `f"event-{obs.timestamp[:10]}.md"`.

`_description_for(path)` returns a generic per-prefix description for new files (e.g. `"Daily rollup"` for `event-*.md`); existing files reuse their existing description so the validation in `m.write` doesn't trip.

- [ ] **Step 3: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_sink.py -v
git add src/mnemosyne/sources/sink.py tests/test_sink.py
git commit -m "feat(sources): MnemosyneSink — dedup + path resolution + write"
```

---

### Task 4: `sources/daemon.py` — register / start / stop + supervision

**Files:**
- Create: `src/mnemosyne/sources/daemon.py`
- Test: `tests/test_daemon.py`

Supervision policy (from spec §9.2): exponential backoff `1s / 4s / 16s / up to 5min`; **5 consecutive failures → disable + log warn**. Lifecycle is in-process; daemon thread per source via `threading.Thread`.

- [ ] **Step 1: Failing tests**

```python
def test_register_and_start(tmp_mnemo):
    from mnemosyne.sources.daemon import Daemon
    from mnemosyne.sources.sink import MnemosyneSink
    sink = MnemosyneSink(tmp_mnemo)
    daemon = Daemon(sink=sink)
    src = _FakeSource()
    daemon.register(src)
    daemon.start_all()
    assert src.started is True
    daemon.stop_all()
    assert src.stopped is True

def test_supervised_restart_on_crash(tmp_mnemo, monkeypatch):
    """Source raises on first start; daemon backoff-restarts."""
    src = _CrashOnceSource()
    daemon = Daemon(sink=MnemosyneSink(tmp_mnemo), backoff_initial=0.01)
    daemon.register(src)
    daemon.start_all()
    daemon.wait_until_healthy(src.name, timeout=2.0)
    daemon.stop_all()
    assert src.start_calls >= 2

def test_disable_after_n_failures(tmp_mnemo):
    src = _AlwaysCrashSource()
    daemon = Daemon(sink=MnemosyneSink(tmp_mnemo),
                    backoff_initial=0.001, max_failures=3)
    daemon.register(src)
    daemon.start_all()
    daemon.join_all(timeout=2.0)
    health = daemon.health()
    assert health[src.name]["state"] == "disabled"
    assert health[src.name]["failure_count"] >= 3
```

- [ ] **Step 2: Implement** — minimum viable supervisor:

```python
class Daemon:
    def __init__(self, *, sink, backoff_initial=1.0,
                 backoff_max=300.0, max_failures=5):
        self._sink = sink
        self._sources: dict[str, Source] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._state: dict[str, dict] = {}
        self._stop_flag = threading.Event()
        self._backoff_initial = backoff_initial
        self._backoff_max = backoff_max
        self._max_failures = max_failures

    def register(self, src: Source) -> None: ...
    def start_all(self) -> None: ...    # spawn one thread per source
    def stop_all(self) -> None: ...     # set _stop_flag, source.stop(), join
    def health(self) -> dict: ...       # {source_name: {state, failure_count, last_error, ...}}
    def join_all(self, timeout: float) -> None: ...
    def wait_until_healthy(self, name: str, timeout: float) -> None: ...
```

Each source runs in `_supervise(src)` which loops: `src.start(self._sink)`; on exception, log + sleep `min(backoff_initial * 2**failures, backoff_max)`; after `max_failures` consecutive failures, mark `state="disabled"` and exit.

- [ ] **Step 3: Run + commit**

```bash
git add src/mnemosyne/sources/daemon.py tests/test_daemon.py
git commit -m "feat(sources): Daemon with exponential-backoff supervision"
```

---

### Task 5: Facade integration — `m.sources.*`

**Files:**
- Modify: `src/mnemosyne/_namespaces.py` (+ `SourcesNS`)
- Modify: `src/mnemosyne/__init__.py` (instantiate `m.sources`)
- Test: `tests/test_facade_namespaces.py` (extend)

- [ ] **Step 1: Implement `SourcesNS`**

```python
class SourcesNS:
    def __init__(self, m):
        self._m = m
        self._daemon = None

    def _ensure(self):
        if self._daemon is None:
            from .sources.daemon import Daemon
            from .sources.sink import MnemosyneSink
            self._daemon = Daemon(sink=MnemosyneSink(self._m))
        return self._daemon

    def register(self, source) -> None:
        self._ensure().register(source)

    def start(self) -> None: self._ensure().start_all()
    def stop(self)  -> None: self._ensure().stop_all()
    def health(self) -> dict: return self._ensure().health()
    def list(self) -> list[str]:
        return list(self._ensure()._sources.keys())
```

- [ ] **Step 2: Wire in `Mnemosyne.__init__`**

```python
self.sources = SourcesNS(self)
```

- [ ] **Step 3: Run + commit**

```bash
.venv/bin/python -m pytest tests/test_facade_namespaces.py -v
git add src/mnemosyne/_namespaces.py src/mnemosyne/__init__.py tests/test_facade_namespaces.py
git commit -m "feat(sources): m.sources namespace (register/start/stop/health)"
```

---

## Phase 2: CLI surface (Tasks 6-8)

### Task 6: `mnemosyne sources` subcommand group

**Files:**
- Modify: `src/mnemosyne/cli.py`
- Test: integration test via `typer.testing.CliRunner` (extend `tests/test_core.py` or new `tests/test_cli_sources.py`)

CLI shape:
```
mnemosyne sources list           # registered source names
mnemosyne sources health         # JSON of m.sources.health()
mnemosyne sources start          # start_all
mnemosyne sources stop           # stop_all
```

- [ ] **Step 1: Add a Typer sub-app** in `cli.py` (matches the pattern Typer recommends for nested commands).

- [ ] **Step 2: Tests** for each command (just smoke — they only succeed if no source is registered yet, which is the realistic state without the mac repo).

- [ ] **Step 3: Run + commit**

```bash
git add src/mnemosyne/cli.py tests/test_cli_sources.py
git commit -m "feat(cli): mnemosyne sources list/health/start/stop"
```

---

### Task 7: `mnemosyne screen --watch` — delegated entry point

**Files:**
- Modify: `src/mnemosyne/cli.py`

The `screen` command is a thin shim: try to `import mnemosyne_source_mac`; if ImportError, print a clear install hint:

```
mnemosyne-source-mac is not installed.

  pip install mnemosyne-source-mac

This package provides the Swift-backed screen capture daemon.
See docs/sources.md for an overview of the source protocol.
```

If the import succeeds, instantiate `MacSource()`, register it on `m.sources`, call `start()`, then sleep until SIGINT and stop cleanly.

- [ ] **Step 1: Implement + test the missing-dependency path** (we can't test the success path here; that lives in the sibling repo).

- [ ] **Step 2: Run + commit**

```bash
git add src/mnemosyne/cli.py tests/test_cli_sources.py
git commit -m "feat(cli): mnemosyne screen --watch (delegates to mac source)"
```

---

### Task 8: `mnemosyne migrate from-openchronicle PATH`

**Files:**
- Modify: `src/mnemosyne/cli.py`
- (Migration logic itself lands in Phase 3.)

- [ ] **Step 1: Stub command that calls `mnemosyne.migrate.openchronicle.run(path)`** (the function is implemented in Task 9). Print a summary on completion: `migrated N entries, M relations, K files`.

- [ ] **Step 2: Commit when Phase 3 lands.** (Skip this commit until Task 11; commit `migrate/__init__.py` placeholder now if the import fails on a missing `migrate` package at this point.)

---

## Phase 3: OpenChronicle migration (Tasks 9-11)

### Task 9: OC parser

**Files:**
- Create: `src/mnemosyne/migrate/openchronicle.py`
- Create: `tests/fixtures/oc_store_small/` (a tiny fixture: 5-10 entries, 2 relations)
- Test: `tests/test_oc_migration.py`

Reference layout: OC stores live at `~/.openchronicle/` (per the user's local install). Files of interest:
- `compressed_memory/*.md` — OC's per-topic compressed markdown
- `chronicle.json` (or `chronicles/*.json`) — raw event stream
- `relations.json` — relation graph

Use the **read-only** local OC at `~/.hermes/OpenChronicle/` for reference; **don't** read the user's actual `~/.openchronicle/` from inside tests.

- [ ] **Step 1: Build a small fixture** under `tests/fixtures/oc_store_small/` from a redacted snippet of the user's store. Hand-curated, ~10 entries, all 7 prefixes covered or close to it.

- [ ] **Step 2: Implement `parse_oc_store(path: Path) -> OCStoreSnapshot`** — returns a list of `(target_path, content, source, confidence, tags, timestamp, supersedes_id)` tuples plus a list of relations.

- [ ] **Step 3: Test the parser** against the fixture: count of entries, prefix mapping, relation roundtrip.

---

### Task 10: 7-prefix remap heuristic

**Files:**
- Modify: `src/mnemosyne/migrate/openchronicle.py`
- Test: `tests/test_oc_migration.py` (extend)

Heuristic, in priority order:
1. If OC topic name already starts with one of the 7 prefixes (`user-`, `project-`, `tool-`, `topic-`, `person-`, `org-`, `event-`) → keep.
2. If the title matches `\d{4}-\d{2}-\d{2}` (date-shaped) → `event-` prefix.
3. If the title contains "team" / "company" / known org name → `org-`.
4. If the title contains a single capitalised proper-noun token → `person-`.
5. Default fallback → `topic-`.

- [ ] **Step 1: Tests** — table-driven with ~15 (input, expected_prefix) pairs.
- [ ] **Step 2: Implement** as a pure function `remap_prefix(oc_title: str) -> str`.

---

### Task 11: `run(path)` + CLI smoke test

**Files:**
- Modify: `src/mnemosyne/migrate/openchronicle.py`
- Modify: `src/mnemosyne/cli.py` (wire the stub from Task 8)

- [ ] **Step 1: `run(path: Path, *, dry_run: bool = False) -> MigrationReport`**

Walks the OC store, calls `m.write(...)` for each entry (use the `source="openchronicle"` tag so they're traceable), then `m.relations.add(...)` for each relation. Skip if target file already has an entry with the same content (idempotent re-runs).

- [ ] **Step 2: Smoke test** — point at the fixture; assert N entries written; `m.fsck()` green.

- [ ] **Step 3: Author dogfood test (manual, not in CI)**

```bash
.venv/bin/mnemosyne migrate from-openchronicle ~/.openchronicle --dry-run
.venv/bin/mnemosyne migrate from-openchronicle ~/.openchronicle
.venv/bin/mnemosyne fsck
```

Expected: dry-run prints planned writes; live run executes; fsck green; `m.search("...")` finds known content from the OC store.

- [ ] **Step 4: Commit**

```bash
git add src/mnemosyne/migrate/ src/mnemosyne/cli.py tests/test_oc_migration.py tests/fixtures/oc_store_small/
git commit -m "feat(migrate): from-openchronicle — parser + remap + cli"
```

---

## Phase 4: Reference source — `demo_log` (Tasks 12-14)

### Task 12: `sources/demo_log.py`

A pure-Python source that tails a log file. Used as the integration-test fixture and as the worked example in `examples/custom_source_template.py`.

**Files:**
- Create: `src/mnemosyne/sources/demo_log.py`

Behavior:
- `LogTailSource(path: Path, *, name: str = "log_tail", poll_interval: float = 1.0)`
- `start(sink)` — spawns a thread that opens the file, seeks to end, and on each new line emits an `Observation(source=self.name, timestamp=now_iso(), fingerprint=hash(line), payload={"line": line})`.
- `stop()` — sets a stop event; thread exits on next poll.
- `health()` — `{lines_emitted, last_emit_ts, errors}`.

- [ ] **Step 1: Implement** — ~60 lines.

---

### Task 13: E2E test — log tail → sink → entry → search → why

**Files:**
- Create: `tests/test_demo_source.py`

```python
def test_log_tail_e2e(tmp_path, tmp_mnemo):
    log = tmp_path / "agent.log"
    log.write_text("")
    src = LogTailSource(log, poll_interval=0.05)
    tmp_mnemo.sources.register(src)
    tmp_mnemo.sources.start()

    log.write_text("agent started: planning task X\n")
    time.sleep(0.3)

    results = tmp_mnemo.search("planning task X")
    assert results, "log line should be searchable"

    links = tmp_mnemo.history.why("planning task X")
    assert any(link.matched_entry.source == "log_tail" for link in links)

    tmp_mnemo.sources.stop()
```

- [ ] **Step 1: Test passes**.
- [ ] **Step 2: Commit demo source + test**.

---

### Task 14: `examples/custom_source_template.py` + `examples/log_tail_source_demo.py`

**Files:**
- Create: `examples/custom_source_template.py`
- Create: `examples/log_tail_source_demo.py`

`custom_source_template.py` is the cookbook: a fully commented stub `class MySource:` that explains every protocol method, with a `if __name__ == "__main__"` that registers it against an in-memory daemon and runs for 5 seconds.

`log_tail_source_demo.py` runs the real `LogTailSource` against a temp log file and prints the entries that show up in the store.

- [ ] **Run both, confirm clean output, commit.**

---

## Phase 5: Sibling repo `mnemosyne-source-mac` (Tasks 15-19)

> ⚠️ **These tasks happen in a NEW repo, not in this branch.** They're listed here for completeness; check them off as the sibling repo lands. The mac source can be developed in parallel with Phases 6-7 of this plan since it depends only on the published Source protocol from Phase 1.

### Task 15: New repo skeleton

- [ ] `git init mnemosyne-source-mac`
- [ ] `pyproject.toml`: name `mnemosyne-source-mac`, depends on `mnemosyne >= 0.4`.
- [ ] `LICENSE` (MIT, matching mnemosyne core).
- [ ] `README.md` with **screenshot-off banner at the top**, install instructions, Claude Desktop hookup snippet.
- [ ] `.github/workflows/test.yml` — `runs-on: macos-latest`.

### Task 16: Vendor OC's `capture/` directory

- [ ] Copy `~/.hermes/OpenChronicle/src/openchronicle/capture/` → `mnemosyne-source-mac/src/mnemosyne_source_mac/capture/` (preserve attribution headers).
- [ ] Copy `scheduler.py` from OC → `mnemosyne-source-mac/src/mnemosyne_source_mac/scheduler.py`.
- [ ] Note vendor SHA in a `VENDORED.md` file with date and source path.

### Task 17: Adapt `scheduler.py` to call `sink.observe()`

The OC scheduler writes JSON to a per-day capture buffer file. We replace that with:

```python
def _on_capture(self, capture_dict):
    obs = Observation(
        source="screen",
        timestamp=capture_dict["timestamp"],
        fingerprint=capture_dict["fingerprint"],  # OC already computes this
        payload={
            "focused_element": capture_dict.get("focused_element"),
            "visible_text":    capture_dict.get("visible_text"),
            "url":             capture_dict.get("url"),
            "app":             capture_dict.get("app"),
            "window_title":    capture_dict.get("window_title"),
        },
        raw=capture_dict if self._include_raw else None,
        confidence=0.5,
    )
    self._sink.observe(obs)
```

### Task 18: `raw_archive.py`

OC's 7-day capture-buffer becomes a configurable ring buffer **inside the source**, not part of mnemosyne core:
- `archive_dir`, `retention_days` from source config.
- Daemon-local; not synced; not in mnemosyne git repo.
- One JSON-lines file per day; older files purged on startup.

### Task 19: Privacy default — screenshot-off, four-touchpoint policy

Per spec §8.3:
1. **Watcher startup banner** — printed by `MacSource.start()`: `[mnemosyne-source-mac] screenshot capture is OFF (default). Set [sources.mac] include_screenshot=true to enable.`
2. **`mnemosyne sources health` JSON** — `mac.config.include_screenshot: false` field.
3. **`config.toml` comment** — `# include_screenshot: when true, captures full screenshots as base64; OFF by default. See docs/privacy.md.`
4. **`docs/privacy.md`** — covered in Phase 6 Task 22.

---

## Phase 6: CI + docs (Tasks 20-23)

### Task 20: macOS CI lane

**Files:**
- Create: `.github/workflows/mac-test.yml`

```yaml
name: mac-test
on: [push, pull_request]
jobs:
  test:
    runs-on: macos-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.11' }
      - run: pip install -e .[all]
      - run: pip install pytest
      - run: pytest tests/ -m mac -v
```

- [ ] **Step 1: Add `pytestmark = pytest.mark.mac`** to mac-only tests (none in core for now — placeholder for the sibling repo's integration tests).
- [ ] **Step 2: Confirm the existing non-mac tests still run on the default Linux runner.**

---

### Task 21: `docs/sources.md`

**Files:**
- Create: `docs/sources.md`

Coverage:
- Why a Source/Sink protocol — what problem it solves.
- The protocol surface (Observation / Sink / Source) with field-by-field descriptions.
- Sink behavior — dedup, content templating, path resolution, write path.
- Daemon behavior — register / start / stop / supervision policy.
- Tutorial: write your own source in 30 lines (the `LogTailSource` walkthrough).
- Reference table: existing sources.
- How to install `mnemosyne-source-mac`.
- Privacy defaults (screenshot off, four touchpoints).

Length target: ~400 lines.

---

### Task 22: `docs/privacy.md`

**Files:**
- Create: `docs/privacy.md`

Coverage:
- Data locality commitment — everything stays under `~/.mnemosyne/`.
- Screen capture defaults — screenshot off, opt-in only, four-touchpoint visibility.
- Config knobs that affect privacy (`raw_archive_days`, `include_screenshot`).
- What `m.export()` does and doesn't include.
- LLM call surface — when extractor / compact / judge talk to remote APIs, and how to disable.
- A short FAQ.

---

### Task 23: README + CHANGELOG updates

**Files:**
- Modify: `README.md`
- Modify: `CHANGELOG.md`

README updates:
- Add a "Sources" section with `mnemosyne sources` CLI snippet and a one-line install hint for `mnemosyne-source-mac`.
- Mention `mnemosyne migrate from-openchronicle`.
- Add a "Privacy defaults" section linking to `docs/privacy.md`.
- Update roadmap: mark v0.4 done, surface v1.0 deliverables.

CHANGELOG: a new `[Unreleased] — v0.4 internal` section above v0.3 with Added / Changed / Fixed groups.

---

## Phase 7: Lint + verification (Tasks 24-27)

### Task 24: Ruff format pass

```bash
.venv/bin/ruff format src/ tests/
.venv/bin/ruff check --fix src/ tests/
.venv/bin/python -m pytest tests/ -v
git commit -m "chore: ruff format + safe auto-fixes across v0.4 surface"
```

---

### Task 25: Full pytest

- [ ] **All tests green** (target: 105+ tests, up from v0.3's 91).
- [ ] **Eval harness still green** — `mnemosyne eval` produces the same auto-row numbers as v0.3 (no retrieval regressions).

---

### Task 26: E2E dogfood — log-tail source

```bash
rm -rf /tmp/v04_test && env MNEMOSYNE_ROOT=/tmp/v04_test \
  .venv/bin/python examples/log_tail_source_demo.py
env MNEMOSYNE_ROOT=/tmp/v04_test .venv/bin/mnemosyne sources health
env MNEMOSYNE_ROOT=/tmp/v04_test .venv/bin/mnemosyne search "planning"
env MNEMOSYNE_ROOT=/tmp/v04_test .venv/bin/mnemosyne fsck
```

Expected: log lines surface as searchable entries; sources health shows `log_tail` as healthy; fsck green.

---

### Task 27: Tag v0.4-internal

- [ ] **Step 1: Verify all gates** (Tasks 25-26 green).
- [ ] **Step 2: Tag**

```bash
git tag -a v0.4-internal -m "Internal milestone: source ecosystem + OC migration + reference source"
```

- [ ] **Step 3: Update memory of dogfood store with v0.4 notes** (optional).

---

## Verification gate (v0.4 internal)

- All tests pass (target: 105+ from v0.3's 91)
- `m.sources.register(LogTailSource(...))` E2E: writes searchable, traceable entries
- `mnemosyne migrate from-openchronicle` ports the author's own OC store; `m.fsck()` green afterward
- `mnemosyne sources health` returns structured JSON for an empty + non-empty source set
- README reflects v0.4 (sources section, privacy defaults, mac source install hint)
- `docs/sources.md` + `docs/privacy.md` exist and are accurate
- macOS CI lane configured (even if no mac-only tests yet on the core repo)
- Tag `v0.4-internal` exists
- Sibling repo `mnemosyne-source-mac` exists with vendored OC code, screenshot-off default, and a green CI run

---

## Out of scope (deferred to v1.0+)

- **Cross-platform sources** (Linux, Windows, browser, Slack) — protocol is public; community implementations welcome post-v1.0.
- **Subprocess isolation between sources** — current design is in-process; a crashing source can take the daemon down (mitigated by exponential backoff + max-failure-disable, but not isolated).
- **Plugin discovery via `entry_points`** — explicit `daemon.register(...)` only. Auto-discovery deferred to v1.x once the protocol is proven by ≥2 sources.
- **Vision pipeline for screenshots** — out of scope; raw bytes only, no OCR / VLM in v0.4.
- **Cross-process dedup persistence** — `FingerprintWindow` is daemon-lifetime; multi-process sources sharing a fingerprint store is v1.x.
- **`migrate from-hermes`** — deferred to v1.0 (the public release plan).
- **MCP source tools** — `m.sources.health()` only via Python/CLI; MCP exposure deferred to v1.0+ once the surface stabilizes.

---

## Reference

- v1.0 Design Spec: `docs/superpowers/specs/2026-04-29-mnemosyne-v1.0-design.md` §8 (Source protocol), §9.5 (Migration), §10 (Milestones)
- v0.2 Plan: `docs/superpowers/plans/2026-04-29-mnemosyne-v0.2-foundation.md`
- v0.3 Plan: `docs/superpowers/plans/2026-04-30-mnemosyne-v0.3-agentic.md`
- OC reference (read-only, do not modify): `~/.hermes/OpenChronicle/`
- Author's live OC store (for migration dogfood): `~/.openchronicle/`
- Dogfood mnemosyne store: `~/.mnemosyne-agent/`
