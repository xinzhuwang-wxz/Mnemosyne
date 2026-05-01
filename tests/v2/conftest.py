"""Autouse cleanup for v2 tests: clear module-level registries to prevent
state bleed between tests. Module-level state pre-empted:
  - mnemosyne.scheduler._REGISTRY
  - mnemosyne.mcp_server._SESSION_REGISTRY (if loaded)
  - mnemosyne.cli._HOOK_SESSIONS (if loaded)
"""

from __future__ import annotations
import pytest


@pytest.fixture(autouse=True)
def _clear_module_registries():
    """Clear all known module-level registries before AND after each test."""
    def _clear():
        try:
            from mnemosyne import scheduler
            scheduler._REGISTRY.clear()
        except Exception:
            pass
        try:
            from mnemosyne import mcp_server
            if hasattr(mcp_server, "_SESSION_REGISTRY"):
                mcp_server._SESSION_REGISTRY.clear()
        except Exception:
            pass
        try:
            from mnemosyne import cli
            if hasattr(cli, "_HOOK_SESSIONS"):
                cli._HOOK_SESSIONS.clear()
        except Exception:
            pass

    _clear()
    yield
    _clear()
