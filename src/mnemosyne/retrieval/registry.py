"""Strategy registry — decorator-based lookup for retrieval strategies.

Allows community / experimental strategies to be added without modifying
the core router.  See spec §7.3.
"""

from __future__ import annotations

from collections.abc import Callable

_REGISTRY: dict[str, type] = {}


def register_strategy(name: str) -> Callable[[type], type]:
    """Decorator: register a strategy class under *name*."""

    def deco(cls: type) -> type:
        _REGISTRY[name] = cls
        return cls

    return deco


def get_strategy(name: str) -> type | None:
    return _REGISTRY.get(name)


def list_strategies() -> list[str]:
    return sorted(_REGISTRY.keys())
