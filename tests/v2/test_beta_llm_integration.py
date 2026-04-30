# tests/v2/test_beta_llm_integration.py
from __future__ import annotations
import json
import pytest
from mnemosyne import _beta_agent as ba


class _FakeMessage:
    def __init__(self, tool_calls=None):
        self.tool_calls = tool_calls or []


class _FakeChoice:
    def __init__(self, *, tool_calls=None, finish_reason="tool_calls"):
        self.message = _FakeMessage(tool_calls)
        self.finish_reason = finish_reason


class _FakeUsage:
    def __init__(self, prompt_tokens=100, completion_tokens=50):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens


class _FakeResponse:
    def __init__(self, *, tool_calls=None, finish_reason="tool_calls",
                 prompt_tokens=100, completion_tokens=50):
        self.choices = [_FakeChoice(tool_calls=tool_calls, finish_reason=finish_reason)]
        self.usage = _FakeUsage(prompt_tokens=prompt_tokens,
                                completion_tokens=completion_tokens)


class _FakeFunction:
    def __init__(self, name, args_json):
        self.name = name
        self.arguments = args_json  # JSON string per OpenAI shape


class _FakeToolCall:
    def __init__(self, *, id, name, args):
        self.id = id
        self.type = "function"
        self.function = _FakeFunction(name, json.dumps(args))


def test_invoke_beta_llm_no_tool_calls(monkeypatch):
    """Stop reason 'stop' → returns stop=True with empty tool_calls."""
    fake_resp = _FakeResponse(tool_calls=[], finish_reason="stop",
                              prompt_tokens=100, completion_tokens=20)

    def fake_completion(**kwargs):
        return fake_resp

    monkeypatch.setattr("litellm.completion", fake_completion)
    monkeypatch.setattr(
        "mnemosyne._beta_agent._resolve_beta_model",
        lambda: ({"model": "claude-sonnet-4-6"}, None),
    )

    out = ba._invoke_beta_llm(
        messages=[{"role": "user", "content": "hi"}],
        model="claude-sonnet-4-6", tools=[],
    )
    assert out["tool_calls"] == []
    assert out["input_tokens"] == 100
    assert out["output_tokens"] == 20
    assert out["stop"] is True


def test_invoke_beta_llm_with_tool_calls(monkeypatch):
    tc = _FakeToolCall(
        id="call_1", name="write_memory",
        args={"path": "topic-x.md", "content": "hi", "confidence": 0.7},
    )
    fake_resp = _FakeResponse(tool_calls=[tc], finish_reason="tool_calls",
                              prompt_tokens=200, completion_tokens=80)

    monkeypatch.setattr("litellm.completion", lambda **kw: fake_resp)
    monkeypatch.setattr(
        "mnemosyne._beta_agent._resolve_beta_model",
        lambda: ({"model": "claude-sonnet-4-6"}, None),
    )

    out = ba._invoke_beta_llm(
        messages=[{"role": "user", "content": "hi"}],
        model="claude-sonnet-4-6", tools=[],
    )
    assert len(out["tool_calls"]) == 1
    call = out["tool_calls"][0]
    assert call["name"] == "write_memory"
    assert call["id"] == "call_1"
    assert call["args"]["path"] == "topic-x.md"
    assert call["args"]["confidence"] == 0.7
    assert out["stop"] is False  # finish_reason="tool_calls"


def test_invoke_beta_llm_litellm_exception_returns_stop(monkeypatch):
    """Any litellm error → safe halt (stop=True, empty tool_calls)."""
    def boom(**kw):
        raise RuntimeError("network")

    monkeypatch.setattr("litellm.completion", boom)
    monkeypatch.setattr(
        "mnemosyne._beta_agent._resolve_beta_model",
        lambda: ({"model": "claude-sonnet-4-6"}, None),
    )

    out = ba._invoke_beta_llm(
        messages=[], model="claude-sonnet-4-6", tools=[],
    )
    assert out["stop"] is True
    assert out["tool_calls"] == []
    assert out["input_tokens"] == 0


def test_invoke_beta_llm_no_model_returns_stop(monkeypatch):
    """If config can't resolve a β model, halt cleanly without calling litellm."""
    monkeypatch.setattr(
        "mnemosyne._beta_agent._resolve_beta_model",
        lambda: (None, None),
    )
    called = {"n": 0}
    monkeypatch.setattr("litellm.completion", lambda **kw: called.__setitem__("n", 1) or _FakeResponse())

    out = ba._invoke_beta_llm(messages=[], model="x", tools=[])
    assert out["stop"] is True
    assert called["n"] == 0
