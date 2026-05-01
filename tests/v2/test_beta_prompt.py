from __future__ import annotations
import pytest
from mnemosyne import _beta_prompt as bp


def test_build_dream_prompt_4_phases():
    out = bp.build_dream_prompt(
        project_slug="my-app",
        today_iso="2026-04-30",
        session_ids=["s1", "s2", "s3"],
    )
    assert "my-app" in out
    assert "2026-04-30" in out
    assert "Orient" in out or "orient" in out.lower()
    assert "Gather" in out or "gather" in out.lower()
    assert "Consolidate" in out or "consolidate" in out.lower()
    assert "Prune" in out or "prune" in out.lower()
    assert "list_memories" in out
    assert "read_memory" in out
    assert "search_memory" in out
    assert "write_memory" in out
    assert "supersede" in out
    assert "prune_index" in out
    assert "s1" in out and "s3" in out


def test_build_dream_prompt_no_sessions():
    out = bp.build_dream_prompt(
        project_slug="empty",
        today_iso="2026-04-30",
        session_ids=[],
    )
    assert "empty" in out


def test_build_dream_prompt_constraints_listed():
    out = bp.build_dream_prompt(
        project_slug="x",
        today_iso="2026-04-30",
        session_ids=[],
    )
    assert 'layer="project"' in out or "project layer" in out
    assert "secret" in out.lower() or "API key" in out
