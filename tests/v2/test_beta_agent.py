from __future__ import annotations
import pytest
from mnemosyne import _beta_agent as ba, cost


def test_single_turn_no_tools(monkeypatch):
    """LLM returns no tool calls → loop exits after 1 turn."""
    def fake_llm(messages, model, tools):
        return {"tool_calls": [], "input_tokens": 100, "output_tokens": 20, "stop": True}
    monkeypatch.setattr(ba, "_invoke_beta_llm", fake_llm)

    result = ba.run_beta_agent(
        prompt="hi",
        model="claude-sonnet-4-6",
        max_turns=5,
        cost_cap_usd=0.50,
        tool_handlers={"noop": lambda **kw: "ok"},
    )
    assert result.turns == 1
    assert result.total_tool_calls == 0
    assert not result.cost_capped


def test_multi_turn_dispatches_tools(monkeypatch):
    """LLM returns tool calls; agent dispatches them and feeds results back."""
    turn_count = {"n": 0}
    def fake_llm(messages, model, tools):
        turn_count["n"] += 1
        if turn_count["n"] == 1:
            return {
                "tool_calls": [{"name": "noop", "args": {"x": 1}, "id": "tc1"}],
                "input_tokens": 50, "output_tokens": 10, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 50, "output_tokens": 5, "stop": True}

    monkeypatch.setattr(ba, "_invoke_beta_llm", fake_llm)

    handler_calls = []
    def noop_handler(**kw):
        handler_calls.append(kw)
        return "did the thing"

    result = ba.run_beta_agent(
        prompt="hi",
        model="claude-sonnet-4-6",
        max_turns=5,
        cost_cap_usd=0.50,
        tool_handlers={"noop": noop_handler},
    )
    assert result.turns == 2
    assert result.total_tool_calls == 1
    assert handler_calls == [{"x": 1}]


def test_max_turns_caps(monkeypatch):
    """Even if LLM never says stop=True, agent halts at max_turns."""
    def loop_llm(messages, model, tools):
        return {
            "tool_calls": [{"name": "noop", "args": {}, "id": "x"}],
            "input_tokens": 100, "output_tokens": 10, "stop": False,
        }
    monkeypatch.setattr(ba, "_invoke_beta_llm", loop_llm)

    result = ba.run_beta_agent(
        prompt="hi",
        model="claude-sonnet-4-6",
        max_turns=3,
        cost_cap_usd=10.0,
        tool_handlers={"noop": lambda **kw: "x"},
    )
    assert result.turns == 3
    assert result.max_turns_reached


def test_cost_cap_halts(monkeypatch):
    """Cumulative cost > cap → agent stops mid-loop."""
    def expensive_llm(messages, model, tools):
        return {
            "tool_calls": [{"name": "noop", "args": {}, "id": "x"}],
            "input_tokens": 1_000_000, "output_tokens": 0, "stop": False,
        }
    monkeypatch.setattr(ba, "_invoke_beta_llm", expensive_llm)

    result = ba.run_beta_agent(
        prompt="hi",
        model="claude-haiku-4-5",
        max_turns=10,
        cost_cap_usd=0.05,
        tool_handlers={"noop": lambda **kw: "x"},
    )
    assert result.turns == 1
    assert result.cost_capped


def test_unknown_tool_returns_error_to_llm(monkeypatch):
    """LLM calls a tool not in handlers → agent reports error in tool_result."""
    seen_messages = []
    def llm(messages, model, tools):
        seen_messages.append(list(messages))
        if len(seen_messages) == 1:
            return {
                "tool_calls": [{"name": "ghost", "args": {}, "id": "g"}],
                "input_tokens": 10, "output_tokens": 5, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 10, "output_tokens": 5, "stop": True}
    monkeypatch.setattr(ba, "_invoke_beta_llm", llm)

    result = ba.run_beta_agent(
        prompt="hi", model="claude-sonnet-4-6",
        max_turns=5, cost_cap_usd=10.0,
        tool_handlers={},
    )
    assert any(
        "unknown_tool" in str(m).lower() or "unknown tool" in str(m).lower()
        for m in seen_messages[1]
    )
