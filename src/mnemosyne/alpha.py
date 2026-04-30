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
