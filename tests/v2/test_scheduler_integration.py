from __future__ import annotations
import pytest
from mnemosyne import Mnemosyne, scheduler


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    scheduler._REGISTRY.clear()
    return Mnemosyne()


def test_init_registers_default_tasks(m):
    """After Mnemosyne() construction, the default tasks are registered."""
    assert "freshness" in scheduler._REGISTRY
    assert "prune_session" in scheduler._REGISTRY
    assert "compact" in scheduler._REGISTRY
    assert "dream" in scheduler._REGISTRY


def test_register_defaults_idempotent(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    scheduler._REGISTRY.clear()
    scheduler.register_defaults()
    n_first = len(scheduler._REGISTRY)
    scheduler.register_defaults()
    n_second = len(scheduler._REGISTRY)
    assert n_first == n_second


def test_init_does_not_block_on_tick(monkeypatch, tmp_path):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    scheduler._REGISTRY.clear()

    import time as _t
    start = _t.time()
    Mnemosyne()
    elapsed = _t.time() - start
    assert elapsed < 2.0
