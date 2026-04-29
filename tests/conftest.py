"""Shared pytest fixtures."""

import os

import pytest


@pytest.fixture(scope="session", autouse=True)
def _isolated_default_root(tmp_path_factory):
    """Default Mnemosyne store root for tests that don't override via monkeypatch.

    Tests that need their own isolated store should use:
        monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    """
    root = tmp_path_factory.mktemp("mnemosyne_default_root")
    os.environ["MNEMOSYNE_ROOT"] = str(root)
    yield root


@pytest.fixture
def tmp_mnemo(tmp_path, monkeypatch):
    """Fresh ``Mnemosyne`` instance rooted in an isolated tmp directory.

    Use this when a test needs its own clean store (e.g. sources / sink /
    daemon E2E) rather than the session-shared one.
    """
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    return Mnemosyne()
