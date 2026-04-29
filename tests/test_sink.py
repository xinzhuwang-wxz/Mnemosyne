"""Tests for sources/sink.py — MnemosyneSink behavior."""

from __future__ import annotations

from mnemosyne.sources.protocol import Observation
from mnemosyne.sources.sink import MnemosyneSink, default_template


def _obs(**overrides):
    base = {
        "source": "demo",
        "timestamp": "2026-04-30T12:00:00",
        "fingerprint": "fp-1",
        "payload": {"text": "hello world"},
    }
    base.update(overrides)
    return Observation(**base)


def test_default_template_sorts_keys_for_stability():
    obs = Observation(
        source="x",
        timestamp="t",
        fingerprint="f",
        payload={"b": 2, "a": 1},
    )
    out = default_template(obs)
    assert out.index("a:") < out.index("b:")


def test_default_template_handles_multiline_strings():
    obs = Observation(
        source="x",
        timestamp="t",
        fingerprint="f",
        payload={"body": "line1\nline2"},
    )
    out = default_template(obs)
    assert "body:" in out
    assert "  line1" in out
    assert "  line2" in out


def test_default_template_handles_empty_payload():
    obs = Observation(source="x", timestamp="t", fingerprint="f", payload={})
    out = default_template(obs)
    assert "x" in out and "t" in out


def test_sink_writes_through_facade(tmp_mnemo):
    sink = MnemosyneSink(tmp_mnemo)
    sink.observe(_obs(payload={"text": "needle in haystack"}))
    results = tmp_mnemo.search("needle in haystack")
    assert results, "observation should surface as a searchable entry"
    assert results[0]["source"] == "demo"


def test_sink_dedups_within_window(tmp_mnemo):
    sink = MnemosyneSink(tmp_mnemo, dedup_window_seconds=3600)
    sink.observe(_obs(fingerprint="dup", payload={"text": "same payload"}))
    sink.observe(_obs(fingerprint="dup", payload={"text": "same payload"}))
    results = tmp_mnemo.search("same payload")
    assert len(results) == 1


def test_sink_uses_hint_path_when_valid(tmp_mnemo):
    sink = MnemosyneSink(tmp_mnemo)
    sink.observe(_obs(hint_path="user-prefs.md", payload={"text": "hint test entry"}))
    results = tmp_mnemo.search("hint test entry")
    assert results
    assert results[0]["path"] == "user-prefs.md"


def test_sink_falls_back_to_event_rollup_when_hint_invalid(tmp_mnemo):
    sink = MnemosyneSink(tmp_mnemo)
    sink.observe(
        _obs(
            hint_path="invalid/no-prefix.md",
            timestamp="2026-04-30T12:00:00",
            payload={"text": "rollup test"},
        )
    )
    results = tmp_mnemo.search("rollup test")
    assert results
    assert results[0]["path"] == "event-2026-04-30.md"


def test_sink_falls_back_to_event_rollup_when_no_hint(tmp_mnemo):
    sink = MnemosyneSink(tmp_mnemo)
    sink.observe(_obs(timestamp="2026-04-30T15:00:00", payload={"text": "no-hint test"}))
    results = tmp_mnemo.search("no-hint test")
    assert results
    assert results[0]["path"] == "event-2026-04-30.md"


def test_sink_propagates_tags(tmp_mnemo):
    sink = MnemosyneSink(tmp_mnemo)
    sink.observe(
        _obs(
            hint_tags=["tagged-marker"],
            payload={"text": "tagged content"},
        )
    )
    results = tmp_mnemo.search("tagged-marker")
    assert results, "tag should be searchable"


def test_sink_carries_confidence_and_source_through(tmp_mnemo):
    sink = MnemosyneSink(tmp_mnemo)
    sink.observe(
        _obs(
            source="screen",
            confidence=0.42,
            payload={"text": "confidence test"},
        )
    )
    results = tmp_mnemo.search("confidence test")
    assert results
    assert results[0]["source"] == "screen"
    assert abs(results[0]["confidence"] - 0.42) < 1e-6


def test_sink_uses_per_source_template(tmp_mnemo):
    captured = []

    def custom(obs):
        captured.append(obs.source)
        return f"CUSTOM-MARKER {obs.payload.get('text', '')}"

    sink = MnemosyneSink(tmp_mnemo, templates={"screen": custom})
    sink.observe(_obs(source="screen", payload={"text": "templated"}))
    sink.observe(_obs(source="other", fingerprint="fp-2", payload={"text": "default"}))

    assert captured == ["screen"]
    results = tmp_mnemo.search("CUSTOM-MARKER")
    assert results, "custom template content should land in the store"


def test_sink_swallows_write_errors(tmp_mnemo, caplog):
    """A bad write must not crash the source thread."""
    import logging

    caplog.set_level(logging.WARNING, logger="mnemosyne.sources.sink")
    sink = MnemosyneSink(tmp_mnemo)
    # Force a write failure by shadowing m.write with a raiser.
    tmp_mnemo.write = lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("disk full"))
    sink.observe(_obs(payload={"text": "swallow me"}))
    assert any("sink.write failed" in rec.message for rec in caplog.records)
