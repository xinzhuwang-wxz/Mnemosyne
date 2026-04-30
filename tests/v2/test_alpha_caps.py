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


def test_post_call_cost_cap_rejects(monkeypatch, tmp_path):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import paths

    def expensive_call(prompt: str, model: str):
        # 1M input tokens at $1/MTok = $1, way above 0.05 cap
        return {"tool_calls": [{"name": "write_memory", "input": {}}],
                "input_tokens": 1_000_000, "output_tokens": 0}

    monkeypatch.setattr(alpha, "_invoke_llm", expensive_call)

    result = alpha.call_alpha_with_caps(
        prompt="x" * 100, model="claude-haiku-4-5",
        max_input_tokens=10_000, max_output_tokens=500,
        cost_cap_usd=0.05,
    )
    assert result["tool_calls"] == []  # rejected
    assert result.get("rejected_for_cost") is True

    import json as _json
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [_json.loads(l)["kind"] for l in lines]
    assert "alpha_cost_capped" in kinds


def test_post_call_cost_cap_accepts_under_limit(monkeypatch, tmp_path):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))

    def cheap_call(prompt: str, model: str):
        return {"tool_calls": [{"name": "write_memory", "input": {"path": "topic-x.md", "content": "x"}}],
                "input_tokens": 100, "output_tokens": 50}

    monkeypatch.setattr(alpha, "_invoke_llm", cheap_call)

    result = alpha.call_alpha_with_caps(
        prompt="x" * 100, model="claude-haiku-4-5",
        max_input_tokens=10_000, max_output_tokens=500,
        cost_cap_usd=0.05,
    )
    assert len(result["tool_calls"]) == 1
    assert not result.get("rejected_for_cost")
