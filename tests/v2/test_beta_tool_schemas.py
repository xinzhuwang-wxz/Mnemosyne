from __future__ import annotations
import pytest
from mnemosyne import _beta_tool_schemas as schemas


def test_six_tools_present():
    out = schemas.dream_tools_openai_format()
    names = [t["function"]["name"] for t in out]
    assert set(names) == {
        "list_memories", "read_memory", "search_memory",
        "write_memory", "supersede", "prune_index",
    }


def test_tools_are_openai_function_format():
    for t in schemas.dream_tools_openai_format():
        assert t["type"] == "function"
        fn = t["function"]
        assert "name" in fn and "description" in fn and "parameters" in fn
        assert fn["parameters"]["type"] == "object"
        assert "properties" in fn["parameters"]


def test_write_memory_required_fields():
    tools = {t["function"]["name"]: t for t in schemas.dream_tools_openai_format()}
    write = tools["write_memory"]["function"]
    assert "path" in write["parameters"]["required"]
    assert "content" in write["parameters"]["required"]


def test_prune_index_line_indices_array():
    tools = {t["function"]["name"]: t for t in schemas.dream_tools_openai_format()}
    prune = tools["prune_index"]["function"]
    li = prune["parameters"]["properties"]["line_indices"]
    assert li["type"] == "array"
    assert li["items"]["type"] == "integer"
