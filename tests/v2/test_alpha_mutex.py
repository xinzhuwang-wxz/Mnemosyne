from __future__ import annotations
import time, pytest
from mnemosyne import session as session_mod, layers
from mnemosyne.alpha import has_explicit_writes_since


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    layers.ensure_layer_dirs()
    yield


def test_no_explicit_writes_returns_false():
    s = session_mod.start_session(session_id="m1")
    assert not has_explicit_writes_since(s, since_ts=0)


def test_explicit_write_after_ts_returns_true():
    s = session_mod.start_session(session_id="m2")
    cutoff = time.time()
    time.sleep(0.01)
    s.record_explicit_write(target_path="x.md", uuid="u1")
    assert has_explicit_writes_since(s, since_ts=cutoff)


def test_explicit_write_before_ts_returns_false():
    s = session_mod.start_session(session_id="m3")
    s.record_explicit_write(target_path="x.md", uuid="u1")
    cutoff = time.time() + 1
    assert not has_explicit_writes_since(s, since_ts=cutoff)
