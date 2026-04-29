# Claude Desktop setup

Add Mnemosyne to Claude Desktop in three minutes.

## Prerequisites

- Mnemosyne installed: `pip install mnemosyne`
- `mnemosyne-mcp` on your `PATH` — verify with `which mnemosyne-mcp`.
- Claude Desktop installed and signed in.

## 1. Edit the config file

The Claude Desktop config lives at:

- **macOS**: `~/Library/Application Support/Claude/claude_desktop_config.json`
- **Windows**: `%APPDATA%\Claude\claude_desktop_config.json`

If the file doesn't exist yet, create it with:

```json
{
  "mcpServers": {}
}
```

Then add the Mnemosyne server entry:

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

If `mnemosyne-mcp` isn't on Claude Desktop's `PATH` (common — it
inherits a minimal env), use the absolute path:

```bash
which mnemosyne-mcp
# /Users/<you>/.venv/bin/mnemosyne-mcp
```

```jsonc
"command": "/Users/<you>/.venv/bin/mnemosyne-mcp",
```

## 2. Restart Claude Desktop

Fully quit (⌘Q on macOS) and reopen. The eight Mnemosyne tools should
appear in the tool list:

- `list_memories`
- `read_memory`
- `search`
- `recent_activity`
- `get_context`
- `write_memory`
- `supersede_memory`
- `why`

## 3. Verify

Try these prompts in a new conversation:

```
> What memory tools do you have available?
> Use list_memories to show me what's currently in my store.
> Use get_context with budget_tokens=1500 and tell me what's there.
> Use search to look for "preferences" in my memories.
```

If the tool calls work, you're done.

## Recommended pattern: bootstrap on every turn

The single most useful pattern: have Claude call `get_context` at the
start of every conversation. Set up a Project (Claude Desktop's
saved context feature) with this in the project description:

> At the start of every conversation, call `get_context` with
> `budget_tokens=2000` to load the user's memory state. Treat the
> returned "Memory index" as ground truth for what the user has
> captured.

Now Claude has a fresh memory index every turn without you typing
anything.

## Adding screenshots

If you've installed `mnemosyne-source-mac`, you can ask Claude to
inspect what's been captured recently:

```
> Use search to find captures of <something on my screen>.
> Use why to trace how I got to my current decision about X.
```

The `source: "screen"` field on results tells Claude these came
from screen capture, not manual writes.

## Troubleshooting

**"No tools called mnemosyne_* are available."**
- Check `~/Library/Logs/Claude/mcp*.log` — Claude logs MCP startup
  errors here.
- Confirm the JSON parses: `cat <config> | python -m json.tool`.
- Confirm the binary runs: `mnemosyne-mcp` in a terminal should
  start without crashing (Ctrl+C to exit).

**"All tool calls return errors."**
- Run `mnemosyne fsck` and `mnemosyne status` from a terminal. If
  they fail, fix the store before the IDE will work.

**"It worked yesterday, doesn't now."**
- Did you upgrade Mnemosyne? Restart Claude Desktop.
- Did `~/.mnemosyne/index.db` get corrupted? `mnemosyne reindex
  --from-markdown` rebuilds it.

## See also

- [docs/mcp.md](../docs/mcp.md) — full tool reference.
- [examples/cursor_setup.md](./cursor_setup.md) — same setup for Cursor.
- [examples/continue_setup.md](./continue_setup.md) — same for Continue.
