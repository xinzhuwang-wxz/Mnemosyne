"""Tests for sources/daemon.py — lifecycle and supervision policy."""

from __future__ import annotations

import threading
import time

from mnemosyne.sources.daemon import Daemon
from mnemosyne.sources.protocol import Observation, Sink


class _RecordingSink:
    def __init__(self):
        self.observations: list[Observation] = []
        self._lock = threading.Lock()

    def observe(self, obs):
        with self._lock:
            self.observations.append(obs)


def _is_sink(obj):
    return isinstance(obj, Sink)


class _FakeSource:
    def __init__(self, name="fake"):
        self.name = name
        self.started = False
        self.stopped = False
        self.start_calls = 0

    def start(self, sink):
        self.start_calls += 1
        self.started = True

    def stop(self):
        self.stopped = True

    def health(self):
        return {"ok": True}

    def poll(self):
        return None


class _CrashOnceSource:
    def __init__(self, name="crash-once"):
        self.name = name
        self.start_calls = 0

    def start(self, sink):
        self.start_calls += 1
        if self.start_calls == 1:
            raise RuntimeError("simulated startup failure")

    def stop(self):
        pass

    def health(self):
        return {}

    def poll(self):
        return None


class _AlwaysCrashSource:
    def __init__(self, name="always-crash"):
        self.name = name
        self.start_calls = 0

    def start(self, sink):
        self.start_calls += 1
        raise RuntimeError("permanently broken")

    def stop(self):
        pass

    def health(self):
        return {}

    def poll(self):
        return None


def test_recording_sink_satisfies_protocol():
    assert _is_sink(_RecordingSink())


def test_register_and_start():
    daemon = Daemon(sink=_RecordingSink())
    src = _FakeSource()
    daemon.register(src)
    daemon.start_all()
    assert daemon.wait_until_healthy(src.name, timeout=2.0)
    assert src.started is True
    assert daemon.health()[src.name]["state"] == "running"
    daemon.stop_all()
    assert src.stopped is True


def test_supervised_restart_on_crash():
    src = _CrashOnceSource()
    daemon = Daemon(sink=_RecordingSink(), backoff_initial=0.01, backoff_max=0.05)
    daemon.register(src)
    daemon.start_all()
    assert daemon.wait_until_healthy(src.name, timeout=2.0)
    assert src.start_calls >= 2
    assert daemon.health()[src.name]["failure_count"] == 0  # reset after success
    daemon.stop_all()


def test_disable_after_n_failures():
    src = _AlwaysCrashSource()
    daemon = Daemon(
        sink=_RecordingSink(),
        backoff_initial=0.001,
        backoff_max=0.01,
        max_failures=3,
    )
    daemon.register(src)
    daemon.start_all()
    daemon.join_all(timeout=2.0)
    state = daemon.health()[src.name]
    assert state["state"] == "disabled"
    assert state["failure_count"] >= 3
    assert "permanently broken" in state["last_error"]
    daemon.stop_all()


def test_register_is_idempotent_on_name():
    daemon = Daemon(sink=_RecordingSink())
    a = _FakeSource(name="dup")
    b = _FakeSource(name="dup")
    daemon.register(a)
    daemon.register(b)
    assert daemon.health()["dup"]["state"] == "registered"
    assert len(daemon._sources) == 1


def test_stop_all_when_never_started():
    daemon = Daemon(sink=_RecordingSink())
    daemon.register(_FakeSource())
    daemon.stop_all()  # must not raise


def test_health_snapshot_includes_failure_metadata():
    src = _AlwaysCrashSource()
    daemon = Daemon(
        sink=_RecordingSink(),
        backoff_initial=0.001,
        backoff_max=0.005,
        max_failures=2,
    )
    daemon.register(src)
    daemon.start_all()
    daemon.join_all(timeout=1.0)
    state = daemon.health()[src.name]
    assert "failure_count" in state and "last_error" in state and "state" in state
    daemon.stop_all()


def test_wait_until_healthy_unknown_source_raises():
    daemon = Daemon(sink=_RecordingSink())
    try:
        daemon.wait_until_healthy("nope", timeout=0.01)
    except KeyError:
        return
    raise AssertionError("expected KeyError for unknown source")


def test_observations_flow_through_to_sink():
    """End-to-end: source pushes observations, sink records them."""
    sink = _RecordingSink()

    class _PushSource:
        name = "push"

        def __init__(self):
            self._stop = threading.Event()
            self._thread: threading.Thread | None = None

        def start(self, s):
            def run():
                i = 0
                while not self._stop.is_set() and i < 3:
                    s.observe(
                        Observation(
                            source=self.name,
                            timestamp="t",
                            fingerprint=f"fp{i}",
                            payload={"i": i},
                        )
                    )
                    i += 1
                    time.sleep(0.01)

            self._thread = threading.Thread(target=run, daemon=True)
            self._thread.start()

        def stop(self):
            self._stop.set()
            if self._thread:
                self._thread.join(timeout=1.0)

        def health(self):
            return {}

        def poll(self):
            return None

    daemon = Daemon(sink=sink)
    daemon.register(_PushSource())
    daemon.start_all()
    daemon.wait_until_healthy("push", timeout=1.0)
    time.sleep(0.1)  # let the worker emit
    daemon.stop_all()
    assert len(sink.observations) >= 1
