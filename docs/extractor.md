# Extractor

The extractor turns conversation transcripts into memory entries. It's
the bridge between "I had a chat with my agent" and "the agent
remembers what we decided." Two design principles shape it:

1. **Derivability** — don't save what's reconstructable from the
   source. Save *intent, preferences, constraints, decisions* —
   anything you'd want a fresh agent to know without re-reading the
   transcript.
2. **Tool-loop, not prompt-template** — the LLM calls structured tools
   (`write_memory`, `skip`, `done`) to emit memories. The caller
   receives a list of `ExtractResult` objects and decides what to
   persist.

This doc covers what the extractor does, how the tool loop works, the
prompt + model knobs, and how to tune it.

## Quick start

```python
from mnemosyne import Mnemosyne
from mnemosyne.extractor import extract

m = Mnemosyne()

messages = [
    {"role": "user", "content": "I want to migrate from MySQL to Postgres."},
    {"role": "assistant", "content": "Got it — JSONB or partitioning the driver?"},
    {"role": "user", "content": "JSONB. Strict schema everywhere else."},
]

results = extract(messages, mnemosyne=m)
for r in results:
    print(f"{r.action} {r.path}: {r.content!r} (conf={r.confidence:.2f})")
```

If no model is configured, the extractor returns `[]` with a `WARNING`
log — never raises.

CLI:

```bash
mnemosyne extract --messages-file chat.json
```

## ExtractResult

Each item the extractor decides to act on:

| Field | Type | Meaning |
| --- | --- | --- |
| `category` | string | One of `user` / `project` / `tool` / `person` / `topic` / `org` / `event`. |
| `path` | string | Target file name, e.g. `user-preferences.md`. |
| `content` | string | 1–3 self-contained sentences. |
| `tags` | list[string] | Tags without `#` prefix. |
| `action` | string | `create` / `append` / `skip`. |
| `confidence` | float | 0.0–1.0. |
| `reason` | string | Why the extractor made this decision. |
| `existing_path` | string | Set when `action == "append"`. |

The caller persists the results via `m.write(...)` or `m.supersede(...)`
as appropriate. The extractor itself is read-only — it doesn't touch
the store.

## How the tool loop works

`MemoryExtractor.extract(messages, existing_memories=...)` runs an LLM
loop with three tools:

1. **`write_memory`** — emit a memory for one of the 7 categories.
2. **`skip`** — explicitly note that nothing extractable was found in
   this turn (helps the LLM commit to a decision).
3. **`done`** — terminate the loop.

The system prompt frames the task: "Extract durable, self-contained
memories from this conversation. Apply the derivability principle. If
similar entries already exist, append; otherwise create. End with
`done`."

`max_tool_iterations` (default 8) caps the loop. The LLM is expected
to converge in 2–5 iterations on typical transcripts.

`existing_memories` is the optional input that gives the LLM dedup
context. When present, the extractor passes the L1 summaries of
relevant existing entries so the LLM can choose `append` over
`create` and pick the right target file.

## Derivability principle

Captured in the system prompt and reinforced by the `skip` tool:

- ✅ "User prefers tabs in TypeScript" — preference, not derivable.
- ✅ "Switching from MySQL to Postgres for JSONB indexing" — decision
  with rationale.
- ✅ "Standup is at 10am Tuesdays" — recurring constraint.
- ❌ "The function returns a list" — derivable from the code.
- ❌ "I asked Claude to refactor the auth module" — derivable from
  git log.
- ❌ "We discussed the bug for 20 minutes" — meta about the conversation.

If the extractor is emitting low-value entries, tighten the prompt —
the model is the lever, not the threshold.

## Configuration

```toml
[extraction]
enabled = true                 # set false to skip extractor entirely
model = ""                     # inherit from [models.default] if empty
max_tool_iterations = 8
dedup_window_hours = 24        # after this, treat similar memories as new
```

Per-stage model override:

```toml
[models.default]
model = "deepseek/deepseek-chat"

[models.extractor]
model = "anthropic/claude-3-5-sonnet-20241022"
api_key_env = "ANTHROPIC_API_KEY"
```

`max_tool_iterations` is a safety cap; if you see the loop hitting
it on real transcripts, your prompt is too vague (the LLM keeps
re-emitting). Tighten it.

`dedup_window_hours` controls how aggressively the extractor treats
near-duplicate memories. Lower = more entries created (better recall,
worse signal-to-noise). Higher = fewer (better signal, risk missing
nuance).

## Failure modes

| Failure | Behavior |
| --- | --- |
| No model configured | Returns `[]` with WARNING log; no exception. |
| Model unreachable | Same as above; deterministic fallback. |
| Tool call schema mismatch | Logged at WARNING; that one tool call is dropped, loop continues. |
| Iteration cap hit | Returns the partial list; logs INFO. |
| Empty transcript | Returns `[]` immediately; no LLM call. |

The extractor is in the `DegradedError` tier of the error hierarchy:
when LLM-side issues hit, it returns less data, not no data, and never
crashes the caller.

## Cost knobs

If you're running extraction over long transcripts and watching token
costs:

1. **Reduce `max_tool_iterations`.** Usually 2–4 is enough.
2. **Trim `messages` upstream.** The extractor doesn't summarize the
   input — long conversations are sent as-is.
3. **Use a cheaper model** for extraction than for the agent itself.
   The extractor's task is structured tool-calling, not reasoning;
   smaller models do fine.
4. **Skip events.** If your conversation contains lots of routine
   tool output, filter those messages before passing in.

## CLI

```bash
mnemosyne extract --messages-file chat.json
mnemosyne extract --messages-file chat.json --dry-run    # print, don't write
mnemosyne extract --messages-file chat.json --json       # JSON output
```

The CLI reads a JSON file with the OpenAI / Anthropic-style messages
shape:

```json
[
  {"role": "user", "content": "..."},
  {"role": "assistant", "content": "..."}
]
```

## Compact + extractor

`mnemosyne compact` is the extractor's nightly counterpart:
periodically, it walks files marked `needs_compact=true`, asks the LLM
to merge superseded chains and archive low-relevance entries, and
writes the result back as supersedes (preserving history). See the
implementation in `src/mnemosyne/compact.py`.

The two together implement the **content layer** of the
agent-native-memory pitch: extractor pulls signal in, compact keeps
the index honest as the store grows.

## See also

- [storage.md](./storage.md) — what extracted entries look like on disk.
- [retrieval.md](./retrieval.md) — how they surface in `m.search`.
- `src/mnemosyne/extractor.py` — implementation.
- `src/mnemosyne/compact.py` — periodic merge sibling.
- `examples/chat_extraction.py` — runnable transcript walkthrough.
