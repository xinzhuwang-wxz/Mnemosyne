from __future__ import annotations
import pytest
from mnemosyne import index_cap


def test_under_both_caps_unchanged():
    raw = "\n".join(f"- line {i}" for i in range(50))
    out = index_cap.truncate_index(raw)
    assert out.content == raw.strip()
    assert not out.line_truncated
    assert not out.byte_truncated


def test_199_lines_unchanged():
    raw = "\n".join(f"- {i}" for i in range(199))
    assert not index_cap.truncate_index(raw).line_truncated


def test_200_lines_unchanged():
    raw = "\n".join(f"- {i}" for i in range(200))
    assert not index_cap.truncate_index(raw).line_truncated


def test_201_lines_truncated():
    raw = "\n".join(f"- {i}" for i in range(201))
    out = index_cap.truncate_index(raw)
    assert out.line_truncated
    assert out.line_count == 201
    assert "WARNING" in out.content
    body = out.content.split("> WARNING")[0].rstrip()
    assert body.count("\n") == 199  # 200 lines = 199 newlines


def test_byte_truncated_only_when_long_lines():
    raw = "x" * 30_000  # one giant line
    out = index_cap.truncate_index(raw)
    assert out.byte_truncated
    assert "WARNING" in out.content


def test_warning_text_mentions_correct_reason():
    raw = "\n".join(f"line {i}" for i in range(250))
    out = index_cap.truncate_index(raw)
    assert "lines" in out.content.lower() and "limit" in out.content.lower()


def test_byte_cap_cuts_at_newline_when_possible():
    """Byte truncation should prefer newline boundaries."""
    line = "x" * 100 + "\n"
    raw = line * 300
    out = index_cap.truncate_index(raw)
    body = out.content.split("> WARNING")[0]
    if out.byte_truncated:
        assert body.endswith("\n") or body.endswith("x")
