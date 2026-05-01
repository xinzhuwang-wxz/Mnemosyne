from __future__ import annotations
import json, time, pytest
from mnemosyne import Mnemosyne, alpha, paths


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return Mnemosyne()


def test_alpha_e2e_full_round_trip(m, monkeypatch):
    """Session → observe_turn (with content that should be distilled) → α fires
    → tool call applied → entry written → search hit."""
    fake_calls = {"n": 0}

    def fake_invoke(prompt: str, model: str):
        fake_calls["n"] += 1
        return {
            "tool_calls": [{
                "name": "write_memory",
                "input": {
                    "path": "topic-prefs.md",
                    "content": "user prefers ripgrep over grep",
                    "tags": ["preference"],
                    "confidence": 0.9,
                },
            }],
            "input_tokens": 200,
            "output_tokens": 50,
        }

    monkeypatch.setattr(alpha, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 50)

    with m.session(session_id="e2e-1") as s:
        s.observe_turn(content="user: I always use ripgrep over grep, it's faster\n")
        s.observe_turn(content="agent: Good choice, ripgrep handles large repos better\n")

    assert fake_calls["n"] >= 1

    hits = m.search("ripgrep", top_k=5)
    assert any("topic-prefs" in (h.get("path") or "") for h in hits), \
        f"expected topic-prefs hit; got {hits}"

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    for required in ("alpha_started", "alpha_completed", "alpha_committed"):
        assert required in kinds, f"missing event {required!r} in {kinds}"


def test_alpha_e2e_secret_blocked(m, monkeypatch):
    """LLM returns a tool call with a secret → applier blocks it."""
    def fake_invoke(prompt: str, model: str):
        return {
            "tool_calls": [{
                "name": "write_memory",
                "input": {
                    "path": "topic-cfg.md",
                    "content": f"the api key is ghp_{'a' * 36}",
                    "confidence": 0.9,
                },
            }],
            "input_tokens": 100, "output_tokens": 30,
        }
    monkeypatch.setattr(alpha, "_invoke_llm", fake_invoke)
    monkeypatch.setattr(m.config.hooks, "session_threshold_bytes", 50)

    with m.session(session_id="e2e-secret") as s:
        s.observe_turn(content="x" * 100)

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "alpha_secret_blocked" in kinds
