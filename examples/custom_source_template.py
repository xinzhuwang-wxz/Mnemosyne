"""Custom source template — write your own Mnemosyne signal source.

The ``Source`` protocol is small (4 methods) and ``runtime_checkable``,
so you don't need to subclass anything. Any class with the right shape
works.

This file shows the canonical layout: state, ``start``/``stop`` lifecycle,
emission, ``health`` reporting. It runs against an isolated temp store so
you can experiment without polluting your real memory.

Run:

    .venv/bin/python examples/custom_source_template.py
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from mnemosyne.sources.protocol import Observation, Sink


# ── 1. Implement the Source protocol ──────────────────────────────────


class HeartbeatSource:
    """Emits a heartbeat Observation every ``interval`` seconds.

    Trivial reference implementation. Replace the ``_emit_one`` body
    with your real signal extraction (chat scraper, mailbox poller,
    metric scraper, etc.).
    """

    # 1a. The protocol requires a ``name`` attribute. It's used as the
    # Observation.source value and as the daemon's registry key.
    name = "heartbeat"

    def __init__(self, interval: float = 1.0) -> None:
        self._interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._emitted = 0

    # 1b. ``start(sink)`` is called once, in a supervisor thread. The
    # convention is: spawn a worker thread that calls ``sink.observe()``
    # and return promptly. If start() raises, the daemon will retry with
    # exponential backoff.
    def start(self, sink: Sink) -> None:
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, args=(sink,), name=f"src-{self.name}", daemon=True
        )
        self._thread.start()

    # 1c. ``stop()`` must be cooperative — set a flag, let the worker
    # thread observe it on its next iteration, then return.
    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    # 1d. ``health()`` returns a JSON-serializable snapshot of state.
    # ``mnemosyne sources health`` surfaces this for operators.
    def health(self) -> dict:
        return {"emitted": self._emitted, "interval_s": self._interval}

    # 1e. ``poll()`` is for sources that prefer pull semantics. Push
    # sources can return None.
    def poll(self):
        return None

    # ── Internals ─────────────────────────────────────────────────────

    def _loop(self, sink: Sink) -> None:
        while not self._stop.is_set():
            self._emit_one(sink)
            if self._stop.wait(timeout=self._interval):
                return

    def _emit_one(self, sink: Sink) -> None:
        ts = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
        # Fingerprints are content-derived hashes. For a heartbeat we
        # include the timestamp so each tick is distinct (same content,
        # different fingerprint).
        fp = hashlib.sha256(f"hb:{ts}".encode()).hexdigest()[:16]
        sink.observe(
            Observation(
                source=self.name,
                timestamp=ts,
                fingerprint=fp,
                payload={
                    "kind": "heartbeat",
                    "emitted_at": ts,
                    "note": "demo signal — replace with real content",
                },
                confidence=0.5,
            )
        )
        self._emitted += 1


# ── 2. Run it through Mnemosyne ───────────────────────────────────────


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="mnemosyne-custom-source-"))
    os.environ["MNEMOSYNE_ROOT"] = str(tmp)

    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    print(f"Store root: {tmp}")

    src = HeartbeatSource(interval=0.3)
    m.sources.register(src)
    m.sources.start()
    m.sources._daemon.wait_until_healthy(src.name, timeout=2.0)
    print(f"Source state: {m.sources.health()[src.name]['state']}")

    # Let it tick a few times.
    time.sleep(1.2)
    m.sources.stop()

    print(f"\nHeartbeats emitted: {src.health()['emitted']}")
    print("\nEntries that landed:")
    for r in m.search("heartbeat", top_k=5):
        print(f"  {r['path']}: {r['content'][:80]}")

    print(f"\nTemp store left at: {tmp} (delete when done)")


if __name__ == "__main__":
    main()
