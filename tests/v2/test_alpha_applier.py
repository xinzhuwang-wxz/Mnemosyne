from __future__ import annotations
import json, pytest
from mnemosyne import alpha, paths


@pytest.fixture(autouse=True)
def _root(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    yield


def test_applier_writes_valid_call():
    tool_calls = [{
        "name": "write_memory",
        "input": {
            "path": "topic-test.md",
            "content": "this is a fact",
            "tags": ["t"],
            "confidence": 0.9,
        }
    }]
    applied, skipped = alpha.apply_results(
        tool_calls=tool_calls, slug="abc", min_confidence=0.7,
    )
    assert applied == 1
    assert skipped == 0


def test_applier_skips_low_confidence():
    tool_calls = [{
        "name": "write_memory",
        "input": {"path": "topic-x.md", "content": "x", "confidence": 0.5}
    }]
    applied, skipped = alpha.apply_results(
        tool_calls=tool_calls, slug="abc", min_confidence=0.7,
    )
    assert applied == 0 and skipped == 1


def test_applier_blocks_secret():
    tool_calls = [{
        "name": "write_memory",
        "input": {
            "path": "topic-x.md",
            "content": f"key=ghp_{'a' * 36}",
            "confidence": 0.9,
        }
    }]
    applied, skipped = alpha.apply_results(
        tool_calls=tool_calls, slug="abc", min_confidence=0.7,
    )
    assert applied == 0 and skipped == 1
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "alpha_secret_blocked" in kinds


def test_applier_skips_invalid_layer():
    """alpha caller can only write project — user-layer tool call rejected."""
    tool_calls = [{
        "name": "write_memory",
        "input": {
            "path": "user-x.md",
            "content": "x",
            "confidence": 0.9,
            "layer": "user",  # forbidden for alpha
        }
    }]
    applied, skipped = alpha.apply_results(
        tool_calls=tool_calls, slug="abc", min_confidence=0.7,
    )
    assert applied == 0 and skipped == 1


def test_applier_emits_committed_event():
    tool_calls = [{
        "name": "write_memory",
        "input": {"path": "topic-good.md", "content": "good fact", "confidence": 0.9}
    }]
    alpha.apply_results(tool_calls=tool_calls, slug="abc", min_confidence=0.7)
    lines = paths.events_path().read_text().strip().splitlines()
    kinds = [json.loads(l)["kind"] for l in lines]
    assert "alpha_committed" in kinds
