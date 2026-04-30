from __future__ import annotations
import json, time, pytest
from mnemosyne import (
    Mnemosyne, layers, paths, session as session_mod,
    scheduler, _beta_agent as ba,
)
from mnemosyne._tasks import dream as dream_task


@pytest.fixture
def m(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    scheduler._REGISTRY.clear()
    return Mnemosyne()


def test_beta_e2e_dream_writes_memory(m, monkeypatch):
    """Full pipeline: 5 sessions → mock LLM dream → β tool writes a memory."""
    from mnemosyne.slug import project_slug
    slug = project_slug()
    for i in range(5):
        s = session_mod.start_session(session_id=f"e2e-s{i}", project_slug=slug)
        s.append_note(f"important fact {i}: ripgrep is faster than grep\n")

    turn_no = {"n": 0}
    def fake_llm(messages, model, tools):
        turn_no["n"] += 1
        if turn_no["n"] == 1:
            return {
                "tool_calls": [{
                    "name": "write_memory",
                    "args": {
                        "path": "topic-dream-note.md",
                        "content": "user prefers ripgrep, distilled by β",
                        "tags": ["preference"],
                        "confidence": 0.8,
                    },
                    "id": "tc1",
                }],
                "input_tokens": 200, "output_tokens": 50, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 50, "output_tokens": 5, "stop": True}
    monkeypatch.setattr(ba, "_invoke_beta_llm", fake_llm)

    dream_task.run_for_slug(slug=slug, min_sessions=5, max_turns=5,
                            cost_cap_usd=0.50, model="claude-sonnet-4-6")

    target = layers.project_memory_dir(slug) / "topic-dream-note.md"
    assert target.exists(), f"expected {target} to exist"

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    for required in ("dream_started", "beta_committed", "dream_completed"):
        assert required in kinds, f"missing event {required!r} in {kinds}"


def test_beta_e2e_dream_skips_when_too_few_sessions(m, monkeypatch):
    """< min_sessions → dream skips, no LLM call."""
    monkeypatch.setattr(ba, "_invoke_beta_llm", lambda *a, **kw: pytest.fail("LLM should not be called"))

    dream_task.run_for_slug(slug="empty-slug", min_sessions=5)

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "dream_skipped_insufficient_sessions" in kinds


def test_beta_e2e_dream_secret_blocked(m, monkeypatch):
    """LLM emits a write with a secret → β tool rejects it; dream still completes."""
    from mnemosyne.slug import project_slug
    slug = project_slug()
    for i in range(5):
        s = session_mod.start_session(session_id=f"sec-{i}", project_slug=slug)
        s.append_note(f"some note {i}\n")

    def fake_llm(messages, model, tools):
        if not any(m.get("role") == "tool" for m in messages):
            return {
                "tool_calls": [{
                    "name": "write_memory",
                    "args": {
                        "path": "topic-leak.md",
                        "content": f"key=ghp_{'a' * 36}",
                        "confidence": 0.9,
                    },
                    "id": "tc1",
                }],
                "input_tokens": 100, "output_tokens": 30, "stop": False,
            }
        return {"tool_calls": [], "input_tokens": 30, "output_tokens": 5, "stop": True}
    monkeypatch.setattr(ba, "_invoke_beta_llm", fake_llm)

    dream_task.run_for_slug(slug=slug, min_sessions=5, max_turns=5,
                            cost_cap_usd=0.50, model="claude-sonnet-4-6")

    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "beta_secret_blocked" in kinds
    assert "dream_completed" in kinds
    target = layers.project_memory_dir(slug) / "topic-leak.md"
    assert not target.exists()
