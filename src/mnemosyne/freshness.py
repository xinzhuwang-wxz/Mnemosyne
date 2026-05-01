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
