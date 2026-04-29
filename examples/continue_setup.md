# Continue setup

[Continue](https://continue.dev) is an open-source IDE assistant. Its
MCP support lets Mnemosyne plug in cleanly.

## Prerequisites

- Mnemosyne installed: `pip install mnemosyne`
- `mnemosyne-mcp` on your `PATH`.
- Continue installed (VS Code or JetBrains plugin).

## Setup

Edit `~/.continue/config.json`:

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

Note: Continue's `mcpServers` is an **array**, unlike Claude Desktop's
or Cursor's `mcpServers` object. If you already have other MCP
servers configured, append to the array.

For per-project stores, use the absolute path with an env var:

```json
{
  "mcpServers": [
    {
      "name": "mnemosyne",
      "command": "/Users/<you>/.venv/bin/mnemosyne-mcp",
      "env": {
        "MNEMOSYNE_ROOT": "/Users/<you>/projects/myapp/.mnemosyne"
      }
    }
  ]
}
```

Restart Continue (reload window in VS Code, restart IDE in JetBrains).

## Verify

Open Continue's chat panel and ask:

```
What MCP tools do you have from mnemosyne?
Use list_memories to show me what's in my store.
Use get_context with budget_tokens=1500.
```

## Recommended pattern: system message

Continue lets you customize the system message via the `customCommands`
or `slashCommands` API. Add a `/memory` slash command that runs
`get_context`:

```json
{
  "slashCommands": [
    {
      "name": "memory",
      "description": "Load Mnemosyne memory context",
      "step": "Use the mnemosyne MCP server's get_context tool with budget_tokens=2000 and include the result in your reply."
    }
  ]
}
```

Now `/memory` in chat triggers a memory bootstrap.

## Troubleshooting

Continue's MCP integration is less mature than Claude Desktop's or
Cursor's. Common issues:

- **Server doesn't start**: check the Continue developer console.
  Some Continue versions silently swallow MCP startup errors.
- **Tools list is empty**: confirm the `command` resolves on Continue's
  PATH. Use absolute path if in doubt.
- **Tool calls timeout**: Continue's default MCP timeout may be tight.
  Increase it in the same config block:

```json
{
  "mcpServers": [
    {
      "name": "mnemosyne",
      "command": "mnemosyne-mcp",
      "timeoutSeconds": 30
    }
  ]
}
```

## See also

- [docs/mcp.md](../docs/mcp.md) — full tool reference.
- [examples/claude_desktop_setup.md](./claude_desktop_setup.md)
- [examples/cursor_setup.md](./cursor_setup.md)
- [Continue MCP docs](https://docs.continue.dev/customization/tools).
