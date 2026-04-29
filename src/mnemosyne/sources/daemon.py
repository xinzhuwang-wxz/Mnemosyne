"""Daemon — register / start / stop signal sources with supervision.

Lifecycle is in-process (one thread per registered source). Supervision
policy per spec §9.2:

- Exponential backoff between restart attempts: ``initial * 2**failures``
  capped at ``backoff_max``.
- After ``max_failures`` consecutive failures, the source is marked
  ``state="disabled"`` and the supervisor thread exits.
- Healthy starts reset the failure counter.

Out of scope (deferred to v0.4+):

- Subprocess isolation between sources.
- Cross-process coordination (one daemon per Python process).
- Plugin discovery via ``entry_points``.
"""

from __future__ import annotations

import logging
import threading
import time as _time
import traceback
from typing import Any

from .protocol import Sink, Source

logger = logging.getLogger("mnemosyne.sources.daemon")


class Daemon:
    """Lifecycle + supervision for a set of registered Sources.

    Parameters
    ----------
    sink:
        Where each Source's Observations land.
    backoff_initial:
        First-failure sleep, in seconds.
    backoff_max:
        Maximum sleep between restart attempts, in seconds.
    max_failures:
        Consecutive-failure cap; once exceeded, the source is disabled.
    """

    def __init__(
        self,
        *,
        sink: Sink,
        backoff_initial: float = 1.0,
        backoff_max: float = 300.0,
        max_failures: int = 5,
    ) -> None:
        self._sink = sink
        self._backoff_initial = backoff_initial
        self._backoff_max = backoff_max
        self._max_failures = max_failures

        self._sources: dict[str, Source] = {}
        self._threads: dict[str, threading.Thread] = {}
        self._state: dict[str, dict[str, Any]] = {}
        self._healthy_events: dict[str, threading.Event] = {}
        self._stop_flags: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    # ── Public API ────────────────────────────────────────────────

    def register(self, source: Source) -> None:
        """Add *source*. Idempotent on ``source.name``."""
        with self._lock:
            if source.name in self._sources:
                logger.debug("source %r already registered; replacing", source.name)
            self._sources[source.name] = source
            self._state[source.name] = {
                "state": "registered",
                "failure_count": 0,
                "last_error": None,
                "last_emit_ts": None,
            }
            self._healthy_events[source.name] = threading.Event()
            self._stop_flags[source.name] = threading.Event()

    def start_all(self) -> None:
        """Spawn a supervisor thread per registered source."""
        with self._lock:
            for name, src in self._sources.items():
                if name in self._threads and self._threads[name].is_alive():
                    continue
                t = threading.Thread(
                    target=self._supervise,
                    args=(src,),
                    name=f"mnemosyne-source-{name}",
                    daemon=True,
                )
                self._threads[name] = t
                t.start()

    def stop_all(self) -> None:
        """Signal every supervisor to stop, call ``source.stop()``, join threads."""
        for name, flag in list(self._stop_flags.items()):
            flag.set()
        for name, src in list(self._sources.items()):
            try:
                src.stop()
            except Exception as exc:
                logger.warning("source %r raised on stop: %s", name, exc)
            self._update_state(name, state="stopped")
        for name, t in list(self._threads.items()):
            t.join(timeout=2.0)

    def health(self) -> dict[str, dict[str, Any]]:
        """Return a snapshot of every source's state."""
        with self._lock:
            return {name: dict(state) for name, state in self._state.items()}

    def wait_until_healthy(self, name: str, *, timeout: float = 5.0) -> bool:
        """Block until source *name* enters ``state="running"`` or *timeout*."""
        evt = self._healthy_events.get(name)
        if evt is None:
            raise KeyError(name)
        return evt.wait(timeout=timeout)

    def join_all(self, *, timeout: float = 5.0) -> None:
        """Wait for every supervisor thread to exit, up to *timeout* total."""
        deadline = _time.monotonic() + timeout
        for t in self._threads.values():
            remaining = max(0.0, deadline - _time.monotonic())
            t.join(timeout=remaining)

    # ── Internal ──────────────────────────────────────────────────

    def _supervise(self, src: Source) -> None:
        name = src.name
        stop_flag = self._stop_flags[name]
        healthy_evt = self._healthy_events[name]
        failures = 0

        while not stop_flag.is_set():
            try:
                self._update_state(name, state="starting")
                src.start(self._sink)
                self._update_state(name, state="running", failure_count=0, last_error=None)
                healthy_evt.set()
                # `start()` returned cleanly; assume the source has its own
                # worker thread and is now running. Wait for stop signal.
                stop_flag.wait()
                self._update_state(name, state="stopped")
                return
            except Exception as exc:
                failures += 1
                err_str = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "source %r failed (attempt %d/%d): %s",
                    name,
                    failures,
                    self._max_failures,
                    err_str,
                )
                logger.debug("traceback:\n%s", traceback.format_exc())
                self._update_state(
                    name,
                    state="restarting",
                    failure_count=failures,
                    last_error=err_str,
                )
                if failures >= self._max_failures:
                    self._update_state(name, state="disabled")
                    logger.error(
                        "source %r disabled after %d consecutive failures",
                        name,
                        failures,
                    )
                    return
                sleep_s = min(self._backoff_initial * (2 ** (failures - 1)), self._backoff_max)
                if stop_flag.wait(timeout=sleep_s):
                    self._update_state(name, state="stopped")
                    return

    def _update_state(self, name: str, **fields) -> None:
        with self._lock:
            cur = self._state.setdefault(name, {})
            cur.update(fields)
