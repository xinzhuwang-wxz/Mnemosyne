"""Source protocol — Observation dataclass + Sink/Source Protocols.

See spec §8.1.

Forward-compat contract: implementations MUST tolerate unknown fields on
Observation — we may extend it in v1.x. Add fields only via dataclass
default values so older callers keep working.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass
class Observation:
    """A single signal emitted by a Source.

    Attributes
    ----------
    source:
        Source name (e.g. ``"screen"``, ``"chat"``, ``"log_tail"``).
    timestamp:
        ISO-8601 timestamp of when the signal was captured.
    fingerprint:
        Source-computed content hash; used by ``MnemosyneSink`` for
        cross-source dedup within a configurable rolling window.
    payload:
        Normalized fields. Common keys: ``focused_element``,
        ``visible_text``, ``url``, ``app``, ``window_title``, ``text``.
    raw:
        Source-private structured data; preserved through the pipeline
        but not consumed by core. ``None`` skips raw archival.
    hint_path:
        Suggested target file (must satisfy the 7-prefix invariant).
        If absent or invalid, the sink falls back to a daily rollup.
    hint_tags:
        Tags to attach to the resulting entry.
    confidence:
        Source's self-rated confidence (0.0–1.0). Default 0.5 reflects
        non-manual sources' inherent ambiguity.
    """

    source: str
    timestamp: str
    fingerprint: str
    payload: dict
    raw: dict | None = None
    hint_path: str | None = None
    hint_tags: list[str] = field(default_factory=list)
    confidence: float = 0.5


@runtime_checkable
class Sink(Protocol):
    """Anything that can absorb Observations.

    The canonical implementation is :class:`mnemosyne.sources.sink.MnemosyneSink`,
    but tests and adapters can supply their own (e.g. an in-memory list
    sink for assertions).
    """

    def observe(self, obs: Observation) -> None: ...


@runtime_checkable
class Source(Protocol):
    """A signal source that emits Observations to a Sink.

    Implementations choose between push and pull modes:
    - **Push**: ``start(sink)`` spawns a thread that calls
      ``sink.observe(obs)`` as signals arrive.
    - **Pull**: ``poll()`` returns an iterator of Observations; the
      caller (typically :class:`Daemon`) handles the cadence.

    A Source may implement both; the daemon prefers push if ``start``
    actually emits.
    """

    name: str

    def start(self, sink: Sink) -> None: ...
    def stop(self) -> None: ...
    def health(self) -> dict: ...
    def poll(self) -> Iterator[Observation] | None: ...
