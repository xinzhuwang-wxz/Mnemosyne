# Sources

A *Source* is anything that emits Observations into Mnemosyne's memory
pipeline — screen captures, log tails, chat scrapers, mailbox pollers,
metric streams. The contract is small: implement a 4-method Protocol
and register your Source with the daemon. From there everything flows
through the same pipeline as a manual `m.write(...)` — extractor, dedup,
index, relations, retrieval — meaning **a Source's entries are
indistinguishable from manual writes once captured.**

This doc covers the protocol contract, the built-in pieces
(`MnemosyneSink`, `Daemon`, `LogTailSource`), how to write your own,
how to install the macOS screen-capture source, and the privacy defaults
you should know about.

For the storage and provenance side, see [storage.md](./storage.md) and
[history.md](./history.md). For retrieval, see [retrieval.md](./retrieval.md).

## Why a Source protocol

Three problems the protocol solves:

1. **Source-agnostic pipeline.** Manual writes, chat extractions, screen
   captures, log streams — all go through one entry point so they share
   dedup, extractor, supersede, index, and retrieval logic. The agent
   doesn't care where a memory came from.

2. **Local-first.** Sources run in-process, write to your local store,
   and never phone home. Anything heavier (Swift screen capture,
   browser extension) ships as a sibling package you opt into.

3. **Privacy defaults.** The protocol surfaces source state via
   `m.sources.health()` so you can always see what's running and what
   it has emitted. Screen capture (the highest-stakes source) ships
   with the screenshot bytes off by default.

## Protocol surface

Three pieces, all in `mnemosyne.sources.protocol`:

```python
from mnemosyne.sources.protocol import Observation, Sink, Source
```

### `Observation`

A single signal. Frozen-shape dataclass:

```python
@dataclass
class Observation:
    source: str                              # e.g. "screen", "chat", "log_tail"
    timestamp: str                           # ISO-8601
    fingerprint: str                         # source-computed content hash
    payload: dict                            # normalized fields
    raw: dict | None = None                  # source-private; not consumed by core
    hint_path: str | None = None             # 7-prefix target file (optional)
    hint_tags: list[str] = ()                # tags to attach to the entry
    confidence: float = 0.5                  # 0.0–1.0, default 0.5
```

**Forward-compat contract**: implementations MUST tolerate unknown fields
on Observation. We may add fields in v1.x; older callers continue to
work because every field has a default.

### `Sink` (Protocol)

Anything that absorbs Observations. The canonical one is
`MnemosyneSink`. Tests and adapters can supply their own (e.g. an
in-memory list sink).

```python
@runtime_checkable
class Sink(Protocol):
    def observe(self, obs: Observation) -> None: ...
```

`runtime_checkable` means a bare class with the right shape works —
no subclassing required.

### `Source` (Protocol)

A signal source. Implementations choose between push and pull:

- **Push**: `start(sink)` spawns a thread that calls `sink.observe(...)`
  as signals arrive.
- **Pull**: `poll()` returns an iterator of Observations; the daemon
  drives the cadence.

Most real-world sources are push.

```python
@runtime_checkable
class Source(Protocol):
    name: str
    def start(self, sink: Sink) -> None: ...
    def stop(self) -> None: ...
    def health(self) -> dict: ...
    def poll(self) -> Iterator[Observation] | None: ...
```

## How `MnemosyneSink` writes an observation

For each `observe(obs)`, the sink runs four steps:

1. **Cross-source dedup** via `FingerprintWindow`. If `obs.fingerprint`
   was seen within `[sources] dedup_window_seconds` (default 1 hour),
   the observation is dropped. This catches duplicates across sources
   (e.g. screen and chat both capturing the same Slack message).

2. **Render content** from `obs.payload`. The default template emits
   stable `key: value` lines (sorted). You can override per-source via
   `MnemosyneSink(templates={"screen": my_template_fn})`.

3. **Resolve target file**. If `obs.hint_path` is provided AND it starts
   with one of the 7 valid prefixes (`user-`, `project-`, `tool-`,
   `topic-`, `person-`, `org-`, `event-`), use it. Otherwise fall back
   to a daily rollup `event-{YYYY-MM-DD}.md`.

4. **Write** via `m.write(...)` — flowing through the same extractor /
   dedup / index / relations pipeline as a manual write.

Transient `sqlite3.OperationalError` (e.g. "database is locked" when
multiple sources push at once) is retried up to 5 times with exponential
backoff. Other exceptions are logged at WARNING and the observation is
dropped — the source thread keeps running.

## The daemon

`mnemosyne.sources.daemon.Daemon` owns the lifecycle of registered
sources. One supervisor thread per source. Supervision policy:

- **Restart on crash**: exponential backoff `initial * 2**failures`,
  capped at `backoff_max` (default 300s).
- **Disable after N failures**: after `max_failures` consecutive failures
  (default 5), the source is marked `state="disabled"` and the
  supervisor exits.
- **Healthy starts reset the failure counter.**

Lifecycle is in-process: one Python `Daemon` per process. Multi-process
coordination is out of scope (single-user assumption). If you need
multiple processes writing to the same store, run them with disjoint
sources or accept last-write-wins on rare conflicts (the markdown layer
uses atomic `os.replace`, so corruption is impossible — only ordering).

## Quick start: register a Source

```python
from mnemosyne import Mnemosyne
from mnemosyne.sources.demo_log import LogTailSource

m = Mnemosyne()
m.sources.register(LogTailSource("/var/log/myagent.log"))
m.sources.start()

# Inspect
print(m.sources.list())                # ['log_tail']
print(m.sources.health())              # {'log_tail': {'state': 'running', ...}}

# Stop cleanly
m.sources.stop()
```

CLI mirror:

```bash
mnemosyne sources list                 # registered sources
mnemosyne sources health               # per-source state, JSON via --json
mnemosyne sources start                # start all
mnemosyne sources stop                 # stop all
```

The CLI commands manage the **current process**. Registration happens
in your Python code (or via `mnemosyne screen --watch` for the Mac
source). The CLI doesn't auto-discover sources — the protocol is
explicit by design.

## Tutorial: a 30-line custom Source

`examples/custom_source_template.py` is a complete heartbeat source.
Stripped to essentials:

```python
import threading, time, hashlib
from datetime import datetime, timezone
from mnemosyne.sources.protocol import Observation, Sink

class HeartbeatSource:
    name = "heartbeat"

    def __init__(self, interval: float = 1.0):
        self._interval = interval
        self._stop = threading.Event()
        self._thread = None
        self._emitted = 0

    def start(self, sink: Sink) -> None:
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, args=(sink,), daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def health(self) -> dict:
        return {"emitted": self._emitted}

    def poll(self):
        return None

    def _loop(self, sink: Sink) -> None:
        while not self._stop.is_set():
            ts = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
            fp = hashlib.sha256(f"hb:{ts}".encode()).hexdigest()[:16]
            sink.observe(Observation(
                source=self.name, timestamp=ts, fingerprint=fp,
                payload={"emitted_at": ts},
            ))
            self._emitted += 1
            self._stop.wait(self._interval)
```

Convention notes:

- Spawn a worker thread in `start()`; return promptly. If `start()`
  raises, the daemon retries with backoff.
- Make `stop()` cooperative — set a flag, the worker observes it on
  the next iteration.
- `health()` returns a JSON-serializable snapshot. `mnemosyne sources
  health` surfaces this for operators.
- Fingerprints are content-derived hashes. For temporal sources where
  the same content recurs (heartbeats, polling), include the timestamp
  in the fingerprint so each tick is distinct.

## Built-in: `LogTailSource`

`mnemosyne.sources.demo_log.LogTailSource` tails a text file and emits
one Observation per non-blank line. Useful as:

- A generic adapter for agents that emit structured logs.
- The integration-test fixture for the source pipeline.
- A small reference implementation.

```python
from mnemosyne.sources.demo_log import LogTailSource

src = LogTailSource(
    "/var/log/agent.log",
    name="agent_log",      # default "log_tail"
    poll_interval=0.5,     # seconds
    seek_to_end=True,      # skip existing content
)
m.sources.register(src)
m.sources.start()
```

`seek_to_end=False` replays existing file content on start (useful for
backfill); the default `True` only emits new lines.

## The Mac source

`mnemosyne-source-mac` is a sibling PyPI package that wraps the
Swift-backed screen capture binary vendored from OpenChronicle. It
implements the `Source` protocol, so registering it is one line:

```python
import mnemosyne_source_mac

m.sources.register(mnemosyne_source_mac.MacSource())
m.sources.start()
```

CLI shim:

```bash
mnemosyne screen --watch
# Spawns the daemon, registers MacSource, runs until Ctrl-C.
```

If the package isn't installed, `mnemosyne screen` exits 1 with an
install hint. The Mac source is **macOS-only** and requires
Accessibility + Screen Recording permissions on first run.

**Privacy default — screenshot off**: see [privacy.md](./privacy.md).
The Mac source captures structured AX text (window titles, focused
elements, visible text) with screenshot bytes **disabled** by default.
You opt in via `[sources.mac] include_screenshot = true`.

## Sources reference

| Source | Package | Status | Notes |
| --- | --- | --- | --- |
| `LogTailSource` | core | shipping | Pure Python; no native deps. |
| `MacSource`     | `mnemosyne-source-mac` | sibling repo (v0.4) | Swift screen capture; macOS only; screenshot off by default. |
| (Linux X11)     | community | not started | Public protocol — implementations welcome. |
| (Browser)       | community | not started | Public protocol — implementations welcome. |
| (Slack)         | community | not started | Public protocol — implementations welcome. |

Cross-platform sources are explicitly **out of scope** for v0.4 and
v1.0; the protocol is published so others can implement.

## Configuration

Source-related knobs in `~/.mnemosyne/config.toml`:

```toml
[sources]
dedup_window_seconds = 3600   # cross-source fingerprint dedup window
raw_archive_days     = 7      # ring-buffer retention sources may use
enabled              = []     # reserved; not wired in v0.4
```

`MnemosyneSink` reads `dedup_window_seconds` automatically; sources
that store raw payloads honor `raw_archive_days` per their own
implementation. `enabled` is reserved for v1.x auto-start logic.

## Operational notes

**Multiple sources writing simultaneously** are safe — `fts.connect()`
serializes setup at the Python level and SQLite WAL mode handles
concurrent writes. Cross-source dedup runs on every observation.

**A source crashing** doesn't take the daemon down. The supervisor
restarts with backoff up to `max_failures`, then disables that one
source while leaving others running. `m.sources.health()` exposes the
state.

**Stop order matters**: `m.sources.stop()` calls each source's
`stop()` then joins the supervisor thread. If your source holds
external resources (file handles, network sockets), release them in
`stop()`.

**Inspecting decisions**: every observation that drops because of dedup
is logged at DEBUG. Run with `MNEMOSYNE_LOG=DEBUG` to see them.

## Out of scope (deferred to v1.x)

- **Subprocess isolation between sources** — current design is
  in-process; a memory leak in one source affects the daemon.
- **Plugin discovery via `entry_points`** — explicit
  `daemon.register(...)` only. Auto-discovery deferred until ≥2 sources
  prove the protocol.
- **Cross-process dedup persistence** — `FingerprintWindow` is
  daemon-lifetime; multi-process sources sharing a fingerprint store
  is v1.x.
- **Vision pipeline for screenshots** — raw bytes only, no OCR / VLM.

## See also

- [privacy.md](./privacy.md) — defaults and operator visibility.
- [storage.md](./storage.md) — what entries look like on disk.
- [retrieval.md](./retrieval.md) — how observations surface in `m.search`.
- `examples/log_tail_source_demo.py` — runnable end-to-end demo.
- `examples/custom_source_template.py` — protocol cookbook.
- `src/mnemosyne/sources/` — the implementation.
