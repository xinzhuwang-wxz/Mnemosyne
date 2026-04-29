"""Tests for the exception hierarchy."""
from mnemosyne.errors import (
    MnemosyneError, RecoverableError, DegradedError, FatalError,
)


def test_hierarchy():
    assert issubclass(RecoverableError, MnemosyneError)
    assert issubclass(DegradedError, MnemosyneError)
    assert issubclass(FatalError, MnemosyneError)


def test_exit_code_attribute():
    assert RecoverableError.exit_code == 1
    assert DegradedError.exit_code == 1
    assert FatalError.exit_code == 2


def test_subclass_attributes():
    err = RecoverableError("file lock", path="x.md")
    assert err.path == "x.md"
    assert "file lock" in str(err)


def test_degraded_error_has_fallback_field():
    err = DegradedError("LLM down", fallback="deterministic")
    assert err.fallback == "deterministic"
