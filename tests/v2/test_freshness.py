from __future__ import annotations
import time, pytest
from mnemosyne import freshness


def _mtime_n_days_ago(n: float) -> float:
    return time.time() - n * 86400


def test_age_days_today():
    assert freshness.memory_age_days(time.time()) == 0


def test_age_days_yesterday():
    assert freshness.memory_age_days(_mtime_n_days_ago(1.0)) == 1


def test_age_days_47():
    assert freshness.memory_age_days(_mtime_n_days_ago(47.5)) == 47


def test_age_days_negative_clamps_zero():
    """Future mtime (clock skew) clamps to 0."""
    assert freshness.memory_age_days(time.time() + 86400) == 0


@pytest.mark.parametrize("days, expected", [(0, "today"), (1, "yesterday"), (5, "5 days ago"), (47, "47 days ago")])
def test_humanized(days, expected):
    assert freshness.memory_age_humanized(_mtime_n_days_ago(days)) == expected


def test_freshness_note_empty_for_today_yesterday():
    assert freshness.freshness_note(time.time()) == ""
    assert freshness.freshness_note(_mtime_n_days_ago(1.0)) == ""


def test_freshness_note_for_old():
    note = freshness.freshness_note(_mtime_n_days_ago(47.5))
    assert "<system-reminder>" in note
    assert "47 days old" in note
    assert "Verify against current code" in note
    assert note.endswith("\n")


def test_freshness_note_30_day_threshold_not_special_in_v2_0():
    """v2.0 uses single threshold (>1d). v2.1 may differentiate."""
    n31 = freshness.freshness_note(_mtime_n_days_ago(31))
    n47 = freshness.freshness_note(_mtime_n_days_ago(47))
    assert "<system-reminder>" in n31 and "<system-reminder>" in n47
    assert "31 days old" in n31
    assert "47 days old" in n47
