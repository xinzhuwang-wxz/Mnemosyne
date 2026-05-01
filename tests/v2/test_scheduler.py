from __future__ import annotations
import time, pytest
from mnemosyne import scheduler, layers


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    layers.ensure_layer_dirs()
    scheduler._REGISTRY.clear()
    yield


def test_register_task():
    t = scheduler.ScheduledTask(
        name="x", min_interval_seconds=10,
        gate_fns=[], runner=lambda: None,
    )
    scheduler.register_task(t)
    assert "x" in scheduler._REGISTRY


def test_tick_fires_first_run():
    fired = {"n": 0}
    scheduler.register_task(scheduler.ScheduledTask(
        name="t1", min_interval_seconds=60,
        gate_fns=[], runner=lambda: fired.__setitem__("n", fired["n"] + 1),
    ))
    scheduler.tick()
    assert fired["n"] == 1


def test_tick_skips_if_too_soon():
    fired = {"n": 0}
    scheduler.register_task(scheduler.ScheduledTask(
        name="t2", min_interval_seconds=3600,
        gate_fns=[], runner=lambda: fired.__setitem__("n", fired["n"] + 1),
    ))
    scheduler.tick()
    scheduler.tick()
    assert fired["n"] == 1


def test_tick_fires_after_interval(monkeypatch):
    fired = {"n": 0}
    scheduler.register_task(scheduler.ScheduledTask(
        name="t3", min_interval_seconds=1,
        gate_fns=[], runner=lambda: fired.__setitem__("n", fired["n"] + 1),
    ))
    scheduler.tick()
    time.sleep(1.1)
    scheduler.tick()
    assert fired["n"] == 2


def test_tick_respects_gate_fns():
    fired = {"n": 0}
    scheduler.register_task(scheduler.ScheduledTask(
        name="t4", min_interval_seconds=1,
        gate_fns=[lambda: False],
        runner=lambda: fired.__setitem__("n", fired["n"] + 1),
    ))
    scheduler.tick()
    assert fired["n"] == 0


def test_tick_runner_failure_does_not_propagate():
    def boom():
        raise RuntimeError("task failed")
    scheduler.register_task(scheduler.ScheduledTask(
        name="t5", min_interval_seconds=1,
        gate_fns=[], runner=boom,
    ))
    scheduler.tick()
    fired = {"n": 0}
    scheduler._REGISTRY["t5"].runner = lambda: fired.__setitem__("n", fired["n"] + 1)
    time.sleep(1.1)
    scheduler.tick()
    assert fired["n"] == 1


def test_tick_emits_events():
    import json
    from mnemosyne import paths
    scheduler.register_task(scheduler.ScheduledTask(
        name="t6", min_interval_seconds=1,
        gate_fns=[], runner=lambda: None,
    ))
    scheduler.tick()
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "scheduler_task_fired" in kinds
