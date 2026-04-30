from __future__ import annotations
import threading, time, pytest
from mnemosyne import alpha


def test_dispatch_async_calls_distill():
    """Plain dispatch: state.in_progress flips True → False."""
    state = alpha._AlphaState()
    called = {"n": 0}

    def fake_distill(*, session, slug, alpha_config):
        called["n"] += 1
        return alpha.DistillResult(applied=1, cursor_advanced=True)

    cfg = type("Cfg", (), {})()
    ctx = type("Ctx", (), {})()
    ctx.session = object()
    ctx.slug = "abc"
    ctx.alpha_config = cfg

    alpha.dispatch_async(state=state, ctx=ctx, distill_fn=fake_distill)
    alpha.drain(state, timeout=5.0)

    assert called["n"] == 1
    assert state.in_progress is False


def test_dispatch_async_stashes_pending_during_in_progress():
    """When dispatch_async fires twice quickly, second is stashed and runs
    after first finishes."""
    state = alpha._AlphaState()
    call_log = []
    barrier = threading.Event()

    def slow_distill(*, session, slug, alpha_config):
        call_log.append(slug)
        if not barrier.is_set():
            time.sleep(0.2)
        return alpha.DistillResult(applied=0, cursor_advanced=True)

    cfg = type("Cfg", (), {})()
    ctx1 = type("Ctx", (), {})(); ctx1.session = object(); ctx1.slug = "first"; ctx1.alpha_config = cfg
    ctx2 = type("Ctx", (), {})(); ctx2.session = object(); ctx2.slug = "second"; ctx2.alpha_config = cfg
    ctx3 = type("Ctx", (), {})(); ctx3.session = object(); ctx3.slug = "third"; ctx3.alpha_config = cfg

    alpha.dispatch_async(state=state, ctx=ctx1, distill_fn=slow_distill)
    time.sleep(0.05)  # let first start
    alpha.dispatch_async(state=state, ctx=ctx2, distill_fn=slow_distill)
    alpha.dispatch_async(state=state, ctx=ctx3, distill_fn=slow_distill)  # overwrites pending

    barrier.set()
    alpha.drain(state, timeout=5.0)

    # Exactly two distills ran: first and the trailing (third overwrote second)
    assert len(call_log) == 2
    assert call_log[0] == "first"
    assert call_log[1] == "third"


def test_drain_returns_immediately_when_idle():
    state = alpha._AlphaState()
    start = time.time()
    alpha.drain(state, timeout=5.0)
    assert time.time() - start < 0.1


def test_drain_respects_timeout():
    state = alpha._AlphaState()

    def hang(*, session, slug, alpha_config):
        time.sleep(2.0)
        return alpha.DistillResult()

    cfg = type("Cfg", (), {})()
    ctx = type("Ctx", (), {})(); ctx.session = object(); ctx.slug = "x"; ctx.alpha_config = cfg
    alpha.dispatch_async(state=state, ctx=ctx, distill_fn=hang)

    start = time.time()
    alpha.drain(state, timeout=0.5)
    elapsed = time.time() - start
    assert 0.4 < elapsed < 0.8
