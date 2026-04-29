"""Predicate protocol and built-in predicates for post-retrieval filtering.

Predicates are callables that accept a result dict and return True to keep
the result, False to discard it.  They compose naturally as a list passed to
``Mnemosyne.search(predicates=[...])``.

See spec §7.3 extension point #3.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class Predicate(Protocol):
    """Protocol for post-retrieval filter predicates.

    Any callable accepting a result dict and returning bool satisfies this
    protocol — no subclassing required.
    """

    def __call__(self, result: dict) -> bool:
        ...


class SourceIs:
    """Keep only results whose ``source`` field matches *value*.

    Parameters
    ----------
    value:
        The exact source string to match (e.g. ``"manual"``, ``"screen"``).
    """

    def __init__(self, value: str) -> None:
        self._value = value

    def __call__(self, result: dict) -> bool:
        return result.get("source") == self._value

    def __repr__(self) -> str:
        return f"SourceIs({self._value!r})"


class PathContains:
    """Keep only results whose ``path`` contains *substring*.

    Parameters
    ----------
    substring:
        Case-sensitive substring to search for in the path.
    """

    def __init__(self, substring: str) -> None:
        self._substring = substring

    def __call__(self, result: dict) -> bool:
        return self._substring in result.get("path", "")

    def __repr__(self) -> str:
        return f"PathContains({self._substring!r})"


class After:
    """Keep only results whose timestamp is after *iso_date*.

    Parameters
    ----------
    iso_date:
        ISO-8601 date or datetime string (compared lexicographically).
    """

    def __init__(self, iso_date: str) -> None:
        self._iso_date = iso_date

    def __call__(self, result: dict) -> bool:
        ts = result.get("timestamp") or result.get("ts")
        if ts is None:
            return False
        return str(ts) > self._iso_date

    def __repr__(self) -> str:
        return f"After({self._iso_date!r})"


class MinConfidence:
    """Keep only results whose ``confidence`` is at least *threshold*.

    Parameters
    ----------
    threshold:
        Minimum confidence value (inclusive), between 0.0 and 1.0.
    """

    def __init__(self, threshold: float) -> None:
        self._threshold = threshold

    def __call__(self, result: dict) -> bool:
        return result.get("confidence", 1.0) >= self._threshold

    def __repr__(self) -> str:
        return f"MinConfidence({self._threshold!r})"
