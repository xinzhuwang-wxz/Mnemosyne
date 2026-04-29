"""MnemosyneSink — the unification point for non-manual signal sources.

Spec §8.2: every Observation, regardless of source, lands here. The sink
runs four steps for each one:

1. Cross-source dedup via :class:`FingerprintWindow`.
2. Render payload → markdown content (per-source template, kv default).
3. Resolve target file (``hint_path`` if valid, else daily-rollup
   ``event-{date}.md``).
4. ``m.write(...)`` — flowing through the same extractor / index /
   relations pipeline as a manual write.

The sink is intentionally thin. Anything more sophisticated
(per-source content templates, smart rollup naming, multi-tenant
routing) goes in the Source itself or in a wrapper sink.
"""

from __future__ import annotations

import logging
import sqlite3
import time as _time
from collections.abc import Callable
from typing import Any

from ..store.files import VALID_PREFIXES
from .dedup import FingerprintWindow
from .protocol import Observation

logger = logging.getLogger("mnemosyne.sources.sink")

ContentTemplate = Callable[[Observation], str]

_PER_PREFIX_DESCRIPTIONS = {
    "user-": "User signals captured by a Source.",
    "project-": "Project signals captured by a Source.",
    "tool-": "Tool-related signals captured by a Source.",
    "topic-": "Topic notes captured by a Source.",
    "person-": "Person-related signals captured by a Source.",
    "org-": "Organization signals captured by a Source.",
    "event-": "Daily rollup of mixed-source signals.",
}


def default_template(obs: Observation) -> str:
    """Render an Observation's payload as stable, sorted ``key: value`` lines.

    Stable ordering matters: sources can produce slightly different field
    sets over time, but a downstream extractor / dedup pass should still
    see a recognizable shape.
    """
    if not obs.payload:
        return f"({obs.source} signal at {obs.timestamp})"
    lines = []
    for key in sorted(obs.payload.keys()):
        val = obs.payload[key]
        if isinstance(val, str):
            text = val.strip()
            if "\n" in text:
                lines.append(f"{key}:")
                for line in text.splitlines():
                    lines.append(f"  {line}")
            else:
                lines.append(f"{key}: {text}")
        else:
            lines.append(f"{key}: {val}")
    return "\n".join(lines)


class MnemosyneSink:
    """Sink that converts Observations into Mnemosyne entries.

    Parameters
    ----------
    mnemosyne:
        The :class:`Mnemosyne` instance to write through.
    dedup_window_seconds:
        Override for the rolling dedup window. Defaults to
        ``mnemosyne.config.sources.dedup_window_seconds``.
    templates:
        Optional ``{source_name: callable}`` mapping; the callable
        receives an Observation and returns markdown content.
    """

    def __init__(
        self,
        mnemosyne: Any,
        *,
        dedup_window_seconds: int | None = None,
        templates: dict[str, ContentTemplate] | None = None,
    ) -> None:
        self._m = mnemosyne
        secs = (
            dedup_window_seconds
            if dedup_window_seconds is not None
            else mnemosyne.config.sources.dedup_window_seconds
        )
        self._dedup = FingerprintWindow(window_seconds=secs)
        self._templates: dict[str, ContentTemplate] = templates or {}

    # ── Public API ────────────────────────────────────────────────

    def observe(self, obs: Observation) -> None:
        """Absorb an observation. Idempotent on fingerprint within the window."""
        ts_epoch = self._timestamp_to_epoch(obs.timestamp)
        if not self._dedup.allow(obs.fingerprint, ts=ts_epoch):
            logger.debug("dedup hit: %s (source=%s)", obs.fingerprint[:12], obs.source)
            return

        content = self._render(obs)
        path = self._resolve_path(obs)
        description = _PER_PREFIX_DESCRIPTIONS.get(
            self._prefix_of(path), "Signals captured by a Source."
        )
        self._write_with_retry(path, content, obs, description)

    def _write_with_retry(
        self, path: str, content: str, obs: Observation, description: str, *, attempts: int = 5
    ) -> None:
        delay = 0.05
        for i in range(attempts):
            try:
                self._m.write(
                    path,
                    content,
                    tags=obs.hint_tags or None,
                    source=obs.source,
                    confidence=obs.confidence,
                    description=description,
                )
                return
            except sqlite3.OperationalError as exc:
                msg = str(exc).lower()
                if "locked" in msg or "busy" in msg:
                    if i < attempts - 1:
                        _time.sleep(delay)
                        delay = min(delay * 2, 1.0)
                        continue
                logger.warning(
                    "sink.write failed for source=%s path=%s: %s",
                    obs.source,
                    path,
                    exc,
                )
                return
            except Exception as exc:
                logger.warning(
                    "sink.write failed for source=%s path=%s: %s",
                    obs.source,
                    path,
                    exc,
                )
                return

    # ── Internal helpers ──────────────────────────────────────────

    def _render(self, obs: Observation) -> str:
        tmpl = self._templates.get(obs.source, default_template)
        return tmpl(obs)

    def _resolve_path(self, obs: Observation) -> str:
        if obs.hint_path:
            if any(obs.hint_path.startswith(p) for p in VALID_PREFIXES) and obs.hint_path.endswith(
                ".md"
            ):
                return obs.hint_path
            logger.debug(
                "ignoring invalid hint_path %r (not 7-prefix); falling back to daily rollup",
                obs.hint_path,
            )
        date_part = (obs.timestamp or "")[:10] or "unknown-date"
        return f"event-{date_part}.md"

    @staticmethod
    def _prefix_of(path: str) -> str:
        for p in VALID_PREFIXES:
            if path.startswith(p):
                return p
        return ""

    @staticmethod
    def _timestamp_to_epoch(ts: str) -> int:
        """Best-effort ISO-8601 → seconds-since-epoch.

        Falls back to 0 on parse failure; dedup still works because the
        same input always yields the same epoch (the fallback is constant).
        """
        from datetime import datetime

        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            return int(dt.timestamp())
        except (ValueError, TypeError):
            return 0
