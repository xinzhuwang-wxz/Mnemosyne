# MCP Reference

Mnemosyne ships an MCP server so any MCP-aware client (Claude Desktop,
Cursor, Continue, custom agent frameworks) can use the memory store
without going through the Python SDK.

```bash
# stdio (default — what Claude Desktop / Cursor expect)
mnemosyne-mcp

# streamable-http (for remote agents)
mnemosyne-mcp --transport streamable-http
```

The server exposes 8 tools. All operate on the active store
(`MNEMOSYNE_ROOT` or default `~/.mnemosyne/`). All errors are returned
as structured JSON; the server never crashes a client connection.

## Tools

### `list_memories`

List all memory files with descriptions and entry counts. No arguments.

```json
[
  {"path": "user-preferences.md",
   "description": "User editor preferences",
   "tags": ["editor", "indentation"],
   "entry_count": 3,
   "status": "active",
   "updated": "2026-04-30"},
  ...
]
```

### `read_memory`

Read entries from a memory file.

| Param | Type | Default | Notes |
| --- | --- | --- | --- |
| `path` | string | required | e.g. `"user-preferences.md"`. |
| `tail_n` | int | 0 (all) | Last N entries; 0 = no limit. |
| `since` | string | "" | ISO datetime; only entries ≥ this. |
| `until` | string | "" | ISO datetime; only entries ≤ this. |
| `tier` | string | `"L2"` | `"L0"` ~20 tok / `"L1"` ~200 tok / `"L2"` full body. |

`tier` (added in v0.3) lets the calling agent fit responses into a
budget. The `entries[*].tier` field reflects what was served.

### `search`

Search memories.

| Param | Type | Default | Notes |
| --- | --- | --- | --- |
| `query` | string | required | Natural language. |
| `top_k` | int | 5 | |
| `strategy` | string | `"auto"` | `auto` / `bm25` / `hybrid` / `recent`. |
| `source_filter` | string | "" | Only entries with this `source` tag. |
| `max_tokens` | int | 0 | Tier-fit results within this budget. |
| `expand_relations` | int | 0 | Walk N relation hops. |

Default strategy is `auto` (v0.3 agentic router). Returns:

```json
[
  {"id": "20260430-1200-...",
   "path": "user-preferences.md",
   "content": "User prefers tabs in TS, spaces in Python",
   "rank": 1,
   "source": "manual",
   "confidence": 1.0,
   "tier_used": "L2"},
  ...
]
```

See [retrieval.md](./retrieval.md) for the auto router decision tree
and predicate details.

### `recent_activity`

Most recent N entries across the whole store, chronologically.

| Param | Type | Default |
| --- | --- | --- |
| `limit` | int | 10 |

### `get_context`

Returns the agent bootstrap prompt — token-budgeted master index +
recent activity + high-attention L1s.

| Param | Type | Default |
| --- | --- | --- |
| `budget_tokens` | int | 2000 |

```json
{
  "prompt": "## Memory index\n...",
  "tokens_used": 1834
}
```

This is the single MCP call agents should make on each turn to keep
their memory context fresh. See `examples/bootstrap_pattern.py`.

### `write_memory`

Write a new entry. Validates the 7-prefix invariant; returns the
generated entry id.

| Param | Type | Default | Notes |
| --- | --- | --- | --- |
| `path` | string | required | Must satisfy 7-prefix. |
| `content` | string | required | Body. |
| `tags` | list[string] | [] | |
| `description` | string | "" | Required for new files. |
| `source` | string | `"manual"` | |
| `confidence` | float | 1.0 | |

### `supersede_memory`

Replace an existing entry; the new one points back via `superseded_by`.
Old body is wrapped in strikethrough — never deleted.

| Param | Type | Default | Notes |
| --- | --- | --- | --- |
| `path` | string | required | |
| `old_entry_id` | string | required | |
| `new_content` | string | required | |
| `reason` | string | "" | Free-text rationale. |
| `tags` | list[string] | [] | |

### `why`

Provenance-aware retrieval. Returns evidence chains for the top hits:
matched (current) entry, predecessors via supersede, original source.

| Param | Type | Default |
| --- | --- | --- |
| `query` | string | required |
| `top_k` | int | 3 |

```json
[
  {"matched": {"id": "...", "body": "..."},
   "evidence_chain": [{"id": "...", "body": "..."}, ...],
   "original_source": {"id": "...", "body": "..."},
   "confidence": 0.95}
]
```

See [history.md](./history.md).

## Client setup

### Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json`:

```jsonc
{
  "mcpServers": {
    "mnemosyne": {
      "command": "mnemosyne-mcp",
      "args": [],
      "env": {
        "MNEMOSYNE_ROOT": "/Users/<you>/.mnemosyne"
      }
    }
  }
}
```

Restart Claude Desktop. The 8 tools should appear under "mnemosyne"
in the tool list.

Verify:
```
> list my memories
> get_context budget=1500
> search "<something you've written>"
```

### Cursor

Two scopes. **Global** (`~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "mnemosyne": {"command": "mnemosyne-mcp"}
  }
}
```

**Per-project** (`.cursor/mcp.json` in your project root):

```json
{
  "mcpServers": {
    "mnemosyne": {
      "command": "mnemosyne-mcp",
      "env": {"MNEMOSYNE_ROOT": "${workspaceFolder}/.mnemosyne"}
    }
  }
}
```

Per-project config lets each project keep its own store under
`.mnemosyne/` if you want isolation; or omit the env var to share the
global one.

### Continue

`~/.continue/config.json`:

```json
{
  "mcpServers": [
    {
      "name": "mnemosyne",
      "command": "mnemosyne-mcp"
    }
  ]
}
```

### Custom MCP client

The server speaks standard MCP over stdio or streamable-http. Any
client implementing the protocol works — see the
[MCP spec](https://modelcontextprotocol.io). Notable fields:

- Server name: `mnemosyne`
- Server version: matches the installed `mnemosyne` package version.
- All tools return JSON-serializable values; errors are returned as
  structured payloads, not exceptions.

## Streamable-http mode

For remote agents:

```bash
mnemosyne-mcp --transport streamable-http --host 127.0.0.1 --port 8743
```

Same 8 tools, served over HTTP+SSE. Use this when the agent is in a
container / remote process and can't share stdio with the server.

Knobs in `[mcp]`:

```toml
[mcp]
enabled = true
transport = "streamable-http"   # or "stdio"
host = "127.0.0.1"
port = 8743
```

Default port `8743` is intentionally one above OpenChronicle's `8742`
so you can run both on the same machine.

## Troubleshooting

**Claude Desktop / Cursor doesn't see the tools.**
- Confirm `mnemosyne-mcp` is on the PATH the IDE inherits. Use
  absolute path in the JSON if not (`"command": "/full/path/to/mnemosyne-mcp"`).
- Check the IDE's MCP log for parse errors in the JSON.
- Try `mnemosyne-mcp` from a terminal — if it crashes on start, the
  IDE will too.

**Tools error on every call.**
- Run `mnemosyne fsck` and `mnemosyne status` from a terminal first.
  If the store is corrupt or unconfigured, MCP will surface the same
  error per call.

**Search returns nothing.**
- The agent might be calling `search` against an empty store.
  `mnemosyne list` from a terminal shows what's actually there.

**`get_context` is empty.**
- Same — the bootstrap prompt is empty when no memory exists. Write
  at least one entry, then retry.

## See also

- [retrieval.md](./retrieval.md) — `search` semantics and the auto
  router.
- [history.md](./history.md) — `why` evidence chains.
- [storage.md](./storage.md) — what the tools read and write.
- `src/mnemosyne/mcp_server.py` — implementation (8 tool builders).
