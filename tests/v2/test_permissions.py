from __future__ import annotations
import os, pytest
from pathlib import Path
from mnemosyne import permissions, layers


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    layers.ensure_layer_dirs(slug="abc")
    yield


def test_alpha_can_only_write_project():
    d = permissions.allow_write("project", "topic-foo.md", "alpha", slug="abc")
    assert d.allowed
    d = permissions.allow_write("user", "topic-foo.md", "alpha", slug="abc")
    assert not d.allowed
    assert "alpha" in d.reason


def test_beta_can_only_write_project_in_v2_0():
    assert permissions.allow_write("project", "topic.md", "beta", slug="abc").allowed
    assert not permissions.allow_write("user", "topic.md", "beta", slug="abc").allowed


def test_remember_writes_any_layer():
    for layer in ("user", "project", "session"):
        if layer == "session":
            d = permissions.allow_write(layer, "sid-1/notes.md", "remember", slug="abc")
        else:
            d = permissions.allow_write(layer, "x.md", "remember", slug="abc")
        assert d.allowed, f"layer={layer} caller=remember should be allowed"


def test_sources_cannot_write_session():
    assert not permissions.allow_write("session", "sid-1/notes.md", "sources", slug="abc").allowed


def test_mcp_write_any_layer_v1_compat():
    for layer in ("user", "project", "session"):
        path = "sid-1/notes.md" if layer == "session" else "x.md"
        assert permissions.allow_write(layer, path, "mcp_write", slug="abc").allowed


def test_unknown_caller_denied():
    assert not permissions.allow_write("project", "x.md", "rogue_caller", slug="abc").allowed


def test_path_traversal_rejected(tmp_path):
    d = permissions.allow_write("project", "../../etc/passwd", "alpha", slug="abc")
    assert not d.allowed
    assert "outside" in d.reason


def test_unknown_layer_rejected():
    d = permissions.allow_write("admin", "x.md", "alpha", slug="abc")  # type: ignore[arg-type]
    assert not d.allowed
