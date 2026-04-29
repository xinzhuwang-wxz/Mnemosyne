# Cursor setup

Cursor supports MCP at two scopes: **global** (all projects) and
**per-project**. Mnemosyne works in either.

## Prerequisites

- Mnemosyne installed: `pip install mnemosyne`
- `mnemosyne-mcp` on your `PATH`.
- Cursor 0.42+ (MCP support shipped here).

## Global setup (all projects share one store)

Edit `~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "mnemosyne": {
      "command": "mnemosyne-mcp"
    }
  }
}
```

If `mnemosyne-mcp` isn't on Cursor's PATH, use the absolute path
(`which mnemosyne-mcp`).

Restart Cursor. The 8 tools should appear in the agent's tool list.

## Per-project setup (each project has its own store)

In your project root, create `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "mnemosyne": {
      "command": "mnemosyne-mcp",
      "env": {
        "MNEMOSYNE_ROOT": "${workspaceFolder}/.mnemosyne"
      }
    }
  }
}
```

Now this project's memory lives under `<repo>/.mnemosyne/`.
Add `.mnemosyne/index.db`, `.mnemosyne/memory/.tiers/`, and
`.mnemosyne/sources/*/raw/` to the project's `.gitignore`. Commit
the canonical layer (`memory/`, `.relations.json`, `.index.md`) if
you want teammates to share state.

Mnemosyne's auto git-init creates an inner `.git` inside `.mnemosyne/`
that tracks memory commits separately from the project's git history.
This is intentional: memory commits use the `memory:` prefix and don't
need to mix with code commits.

## Verify

In Cursor's chat, ask:

```
What MCP tools do you have available from mnemosyne?
List my memories.
Search for "<something you've written>".
```

If the tool calls work, you're done.

## Recommended pattern: rules file

Cursor has `.cursor/rules/*.md` rule files that get prepended to every
agent turn. Create `.cursor/rules/mnemosyne.md`:

```markdown
# Memory protocol

You have access to a long-term memory store via the `mnemosyne` MCP
server. At the start of every conversation:

1. Call `get_context` with `budget_tokens=2000` to load the current
   memory state.
2. Treat the returned "Memory index" as ground truth for what the user
   has captured.
3. When the user makes a durable decision or states a preference, call
   `write_memory` to record it.
4. When you need to know "why we did X", call `why` with the relevant
   query — don't guess.
```

This makes the memory always-on without the user typing prompts.

## Troubleshooting

Same as the [Claude Desktop guide](./claude_desktop_setup.md). Cursor
logs MCP startup errors to its developer console (Cmd-Shift-I).

## See also

- [docs/mcp.md](../docs/mcp.md) — full tool reference.
- [examples/claude_desktop_setup.md](./claude_desktop_setup.md)
- [examples/continue_setup.md](./continue_setup.md)
