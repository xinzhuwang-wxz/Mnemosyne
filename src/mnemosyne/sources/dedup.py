"""Cross-source fingerprint dedup window.

Daemon-lifetime in-memory only. Multi-process / cross-restart dedup is
out of scope — see spec §12 for the rationale (single-user assumption,
revisit if multi-agent shared store becomes a real use case).

Thread safety: ``allow`` is guarded by a single ``threading.Lock`` since
sources push from multiple worker threads through the same daemon's sink.
"""

from __future__ import annotations

import threading
import time as _time


class FingerprintWindow:
    """Rolling fingerprint window for cross-source dedup.

    Parameters
    ----------
    window_seconds:
        Time-to-live of each fingerprint. Default 3600 (1 hour) matches
        ``[sources] dedup_window_seconds``.

    Notes
    -----
    Pruning runs lazily on each ``allow`` call — the window stays bounded
    to the rate of distinct fingerprints in the active TTL, no background
    sweeper thread.
    """

    def __init__(self, window_seconds: int = 3600) -> None:
        self._window = window_seconds
        self._seen: dict[str, int] = {}
        self._lock = threading.Lock()

    def allow(self, fingerprint: str, *, ts: int | None = None) -> bool:
        """Return True if *fingerprint* is fresh; False if seen within the window.

        Parameters
        ----------
        fingerprint:
            Source-computed content hash.
        ts:
            Override for "now" in seconds-since-epoch. Tests pass this to
            avoid wall-clock dependence; real callers omit it.
        """
        now = ts if ts is not None else int(_time.time())
        with self._lock:
            self._prune(now)
            if fingerprint in self._seen:
                return False
            self._seen[fingerprint] = now
            return True

    def _prune(self, now: int) -> None:
        cutoff = now - self._window
        stale = [k for k, t in self._seen.items() if t < cutoff]
        for k in stale:
            del self._seen[k]

    def __len__(self) -> int:
        return len(self._seen)
