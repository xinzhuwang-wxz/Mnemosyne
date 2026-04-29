"""Tests for sources/protocol.py — Observation, Sink, Source surface."""

from __future__ import annotations

from mnemosyne.sources.protocol import Observation, Sink, Source


def test_observation_required_fields():
    obs = Observation(
        source="demo",
        timestamp="2026-04-30T12:00:00",
        fingerprint="abc123",
        payload={"text": "hello"},
    )
    assert obs.source == "demo"
    assert obs.confidence == 0.5
    assert obs.raw is None
    assert obs.hint_path is None
    assert obs.hint_tags == []


def test_observation_carries_optional_fields():
    obs = Observation(
        source="screen",
        timestamp="2026-04-30T12:00:00",
        fingerprint="x",
        payload={"app": "Cursor"},
        raw={"private": "data"},
        hint_path="user-prefs.md",
        hint_tags=["editor"],
        confidence=0.9,
    )
    assert obs.raw == {"private": "data"}
    assert obs.hint_path == "user-prefs.md"
    assert obs.hint_tags == ["editor"]
    assert obs.confidence == 0.9


def test_sink_runtime_checkable():
    class TinySink:
        def observe(self, obs):
            self.last = obs

    s = TinySink()
    assert isinstance(s, Sink)


def test_source_runtime_checkable():
    class TinySource:
        name = "tiny"

        def start(self, sink):
            pass

        def stop(self):
            pass

        def health(self):
            return {"ok": True}

        def poll(self):
            return None

    src = TinySource()
    assert isinstance(src, Source)


def test_sink_protocol_rejects_non_observers():
    class NotASink:
        def write(self, x):
            pass

    assert not isinstance(NotASink(), Sink)


def test_source_protocol_requires_full_surface():
    class IncompleteSource:
        name = "x"

        def start(self, sink):
            pass

    assert not isinstance(IncompleteSource(), Source)
