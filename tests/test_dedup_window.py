"""Tests for sources/dedup.py — FingerprintWindow."""

from __future__ import annotations

from mnemosyne.sources.dedup import FingerprintWindow


def test_first_emit_allowed():
    win = FingerprintWindow(window_seconds=3600)
    assert win.allow("abc", ts=0) is True


def test_dup_within_window_blocked():
    win = FingerprintWindow(window_seconds=3600)
    assert win.allow("abc", ts=0) is True
    assert win.allow("abc", ts=1) is False
    assert win.allow("abc", ts=3599) is False


def test_dup_after_window_allowed():
    win = FingerprintWindow(window_seconds=3600)
    assert win.allow("abc", ts=0) is True
    assert win.allow("abc", ts=3601) is True


def test_isolates_keys():
    win = FingerprintWindow(window_seconds=60)
    assert win.allow("abc", ts=0) is True
    assert win.allow("def", ts=10) is True
    assert win.allow("abc", ts=20) is False
    assert win.allow("def", ts=20) is False


def test_pruning_keeps_window_bounded():
    win = FingerprintWindow(window_seconds=10)
    for i in range(100):
        win.allow(f"fp_{i}", ts=i)
    win.allow("fp_marker", ts=200)
    # Everything older than 190 should be evicted on the marker insert.
    assert len(win) <= 1


def test_uses_wall_clock_when_ts_omitted():
    win = FingerprintWindow(window_seconds=3600)
    assert win.allow("real-time-fp") is True
    assert win.allow("real-time-fp") is False


def test_default_window_matches_config_default():
    """The default 3600s should match SourcesConfig.dedup_window_seconds."""
    from mnemosyne.config import SourcesConfig

    win = FingerprintWindow()
    assert win._window == SourcesConfig().dedup_window_seconds
