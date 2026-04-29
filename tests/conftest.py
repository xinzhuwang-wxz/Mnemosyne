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
