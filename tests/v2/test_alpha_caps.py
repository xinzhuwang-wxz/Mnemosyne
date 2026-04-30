from __future__ import annotations
import pytest
from mnemosyne import alpha


def test_call_alpha_truncates_input_to_cap(monkeypatch):
    """Pre-call: prompt longer than max_input_tokens is truncated before LLM call."""
    captured: dict = {}

    def fake_call(prompt: str, model: str):
        captured["prompt_tokens"] = len(prompt.split())
        captured["prompt_text"] = prompt
        return {"tool_calls": [], "input_tokens": 100, "output_tokens": 0}

    monkeypatch.setattr(alpha, "_invoke_llm", fake_call)

    big_prompt = ("hello " * 50_000)
    result = alpha.call_alpha(prompt=big_prompt, model="claude-haiku-4-5",
                              max_input_tokens=1000, max_output_tokens=500)
    assert "prompt_text" in captured
    assert len(captured["prompt_text"]) < len(big_prompt)


def test_call_alpha_returns_usage_dict(monkeypatch):
    def fake_call(prompt: str, model: str):
        return {"tool_calls": [], "input_tokens": 50, "output_tokens": 25}

    monkeypatch.setattr(alpha, "_invoke_llm", fake_call)
    result = alpha.call_alpha(prompt="hi", model="claude-haiku-4-5",
                              max_input_tokens=1000, max_output_tokens=500)
    assert result["input_tokens"] == 50
    assert result["output_tokens"] == 25
    assert "tool_calls" in result
