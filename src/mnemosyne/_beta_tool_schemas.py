"""OpenAI-style tool schemas for the 6 β dream tools.

Single source of truth shared by `_invoke_beta_llm` (when calling litellm)
and any future tool inspector. Names + properties match the handlers in
`_beta_agent.tool_*` exactly.
"""

from __future__ import annotations


_LIST_MEMORIES = {
    "type": "function",
    "function": {
        "name": "list_memories",
        "description": "List memories in a layer. Returns [{filename, description}].",
        "parameters": {
            "type": "object",
            "properties": {
                "layer": {
                    "type": "string",
                    "enum": ["project", "user"],
                    "description": "Which layer to enumerate.",
                },
            },
            "required": ["layer"],
        },
    },
}

_READ_MEMORY = {
    "type": "function",
    "function": {
        "name": "read_memory",
        "description": "Read a memory file's full content. Returns text or error string.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Filename within the layer."},
                "layer": {
                    "type": "string",
                    "enum": ["project", "user"],
                    "description": "Defaults to project.",
                },
            },
            "required": ["path"],
        },
    },
}

_SEARCH_MEMORY = {
    "type": "function",
    "function": {
        "name": "search_memory",
        "description": "Search memories via v1 retrieval. Returns flat list of hits.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
}

_WRITE_MEMORY = {
    "type": "function",
    "function": {
        "name": "write_memory",
        "description": "Write a project-layer memory. Subject to permissions / secrets / confidence gates.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            },
            "required": ["path", "content"],
        },
    },
}

_SUPERSEDE = {
    "type": "function",
    "function": {
        "name": "supersede",
        "description": "Replace an outdated entry with new content.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_id": {"type": "string"},
                "new_content": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["path", "old_id", "new_content"],
        },
    },
}

_PRUNE_INDEX = {
    "type": "function",
    "function": {
        "name": "prune_index",
        "description": "Drop specified line indices from .index.md.",
        "parameters": {
            "type": "object",
            "properties": {
                "line_indices": {
                    "type": "array",
                    "items": {"type": "integer"},
                },
            },
            "required": ["line_indices"],
        },
    },
}


def dream_tools_openai_format() -> list[dict]:
    return [_LIST_MEMORIES, _READ_MEMORY, _SEARCH_MEMORY,
            _WRITE_MEMORY, _SUPERSEDE, _PRUNE_INDEX]
