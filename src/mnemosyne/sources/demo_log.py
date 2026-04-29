"""LogTailSource — a reference Source that tails a log file.

Pure Python, no external dependencies. Used as:

- The integration-test fixture for the source pipeline.
- The worked example in ``examples/custom_source_template.py``.
- A genuinely useful source for agents that emit structured logs you'd
  like in long-term memory.

Behavior: opens the file at construction, seeks to end on ``start()``,
spawns a worker thread that polls for new lines, and emits one
:class:`Observation` per non-empty line.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time as _time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .protocol import Observation, Sink

logger = logging.getLogger("mnemosyne.sources.log_tail")


class LogTailSource:
    """Tail a text file and emit one Observation per new line.

    Parameters
    ----------
    path:
        File to tail. Must exist at ``start()`` time.
    name:
        Source identifier. Default ``"log_tail"``; override when you run
        more than one log tail in the same daemon.
    poll_interval:
        Seconds between read attempts. Lower = lower latency, higher CPU.
    seek_to_end:
        If True (default) skip existing content; only emit new lines.
    """

    def __init__(
        self,
        path: Path | str,
        *,
        name: str = "log_tail",
        poll_interval: float = 0.5,
        seek_to_end: bool = True,
    ) -> None:
        self.name = name
        self._path = Path(path)
        self._poll = poll_interval
        self._seek_to_end = seek_to_end
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lines_emitted = 0
        self._last_emit_ts: Optional[str] = None
        self._errors = 0

    def start(self, sink: Sink) -> None:
        if not self._path.exists():
            raise FileNotFoundError(f"LogTailSource: {self._path} does not exist")
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, args=(sink,), name=f"log-tail-{self.name}", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def health(self) -> dict:
        return {
            "lines_emitted": self._lines_emitted,
            "last_emit_ts": self._last_emit_ts,
            "errors": self._errors,
            "path": str(self._path),
        }

    def poll(self) -> None:
        return None

    # ── Internal ──────────────────────────────────────────────────

    def _run(self, sink: Sink) -> None:
        try:
            with self._path.open("r", encoding="utf-8", errors="replace") as fh:
                if self._seek_to_end:
                    fh.seek(0, 2)
                while not self._stop.is_set():
                    line = fh.readline()
                    if not line:
                        if self._stop.wait(timeout=self._poll):
                            return
                        continue
                    line = line.rstrip("\n")
                    if not line.strip():
                        continue
                    self._emit(sink, line)
        except Exception as exc:
            self._errors += 1
            logger.warning("log-tail %r terminated: %s", self.name, exc)
            raise

    def _emit(self, sink: Sink, line: str) -> None:
        ts = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
        fp = hashlib.sha256(f"{self.name}:{line}".encode()).hexdigest()[:16]
        sink.observe(
            Observation(
                source=self.name,
                timestamp=ts,
                fingerprint=fp,
                payload={"line": line},
            )
        )
        self._lines_emitted += 1
        self._last_emit_ts = ts
