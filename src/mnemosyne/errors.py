"""Mnemosyne exception hierarchy.

Three behavioral subclasses inherit from :class:`MnemosyneError`:

* :class:`RecoverableError` — operation failed, state intact (e.g. file lock contention)
* :class:`DegradedError`    — operation succeeded with reduced functionality
  (e.g. LLM unavailable, deterministic fallback used)
* :class:`FatalError`       — data integrity suspect, halt (e.g. SQLite corruption)

CLI maps these to exit codes 1/1/2 respectively (0 = success).
"""

from __future__ import annotations


class MnemosyneError(Exception):
    """Base for all Mnemosyne exceptions."""

    exit_code: int = 1

    def __init__(self, message: str = "", **context):
        super().__init__(message)
        for key, value in context.items():
            setattr(self, key, value)


class RecoverableError(MnemosyneError):
    """Operation failed but state is intact. Retrying may succeed."""

    exit_code = 1


class DegradedError(MnemosyneError):
    """Operation succeeded with reduced functionality.

    Common cases: LLM unavailable, embedding backend missing, git not
    installed.  The caller should typically log + continue.
    """

    exit_code = 1


class FatalError(MnemosyneError):
    """Data integrity is suspect.  Stop and surface to the user."""

    exit_code = 2


# Specific subclasses used across the codebase.


class GitNotAvailable(DegradedError):
    """git binary missing or repo not initialized."""


class LLMUnavailable(DegradedError):
    """LLM provider unreachable or unconfigured."""


class CorruptStore(FatalError):
    """SQLite or markdown integrity check failed."""


class IndexCapExceeded(RecoverableError):
    """``.index.md`` exceeded 200 lines / 25 KB."""
