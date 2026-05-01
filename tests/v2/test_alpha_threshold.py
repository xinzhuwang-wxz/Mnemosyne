from __future__ import annotations
import time, pytest
from mnemosyne import alpha


def test_threshold_bytes_triggers():
    s = alpha._AlphaState()
    s.last_distill_ts = time.time()
    s.turns_since_distill = 0
    assert alpha.should_distill(
        state=s, notes_size=40_000,
        bytes_threshold=32_768, turns_threshold=20, minutes_threshold=30,
    )


def test_threshold_turns_triggers():
    s = alpha._AlphaState()
    s.last_distill_ts = time.time()
    s.turns_since_distill = 25
    assert alpha.should_distill(
        state=s, notes_size=1000,
        bytes_threshold=32_768, turns_threshold=20, minutes_threshold=30,
    )


def test_threshold_minutes_triggers():
    s = alpha._AlphaState()
    s.last_distill_ts = time.time() - 31 * 60
    s.turns_since_distill = 0
    assert alpha.should_distill(
        state=s, notes_size=1000,
        bytes_threshold=32_768, turns_threshold=20, minutes_threshold=30,
    )


def test_threshold_below_all_no_trigger():
    s = alpha._AlphaState()
    s.last_distill_ts = time.time()
    s.turns_since_distill = 5
    assert not alpha.should_distill(
        state=s, notes_size=1000,
        bytes_threshold=32_768, turns_threshold=20, minutes_threshold=30,
    )


def test_state_initial_values():
    s = alpha._AlphaState()
    assert s.in_progress is False
    assert s.pending_context is None
    assert s.in_flight_threads == []
    assert s.turns_since_distill == 0
    assert s.last_distill_ts == 0.0
