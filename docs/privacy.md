# Privacy

Mnemosyne is local-first by design. This document is the explicit
contract: what stays on your machine, what could leave, and how to
change either.

## TL;DR

- **All memory data lives under `~/.mnemosyne/`** (or `MNEMOSYNE_ROOT`).
  Markdown, SQLite index, tier cache, relation graph — everything.
- **No telemetry, no analytics, no auto-uploads.** The package never
  phones home.
- **LLM calls are explicit and configurable.** They happen in three
  modules — extractor, compact, judge — and only when a model is
  configured AND the relevant feature triggers.
- **Screen capture is opt-in to the screenshot bytes.** The Mac source
  ships with `include_screenshot = false`. Structured text capture
  (window titles, AX text) is what flows by default.
- **`m.export()` excludes screenshots and source-private raw archives.**

## Data locality

Every piece of memory state is local:

| What | Where | In git? |
| --- | --- | --- |
| Markdown entries | `~/.mnemosyne/memory/*.md` | yes (canonical) |
| Master index | `~/.mnemosyne/memory/.index.md` | yes |
| Relations sidecar | `~/.mnemosyne/.relations.json` | yes |
| SQLite + FTS5 | `~/.mnemosyne/index.db` | **no** (gitignored, derived) |
| Tier cache | `~/.mnemosyne/memory/.tiers/*.l0.md` / `*.l1.md` | **no** (gitignored, derived) |
| Source raw archives | `~/.mnemosyne/sources/<name>/raw/` | **no** (gitignored, source-private) |

The git layer commits only the canonical layer (markdown + relations +
index). Re-running `m.reindex(from_markdown=True)` rebuilds everything
else.

## Network egress

The package itself makes **no network calls** for memory storage,
search, or retrieval. The only places code can reach the network are:

1. **`mnemosyne.extractor`** — calls the configured LLM via litellm to
   extract memories from chat transcripts. Triggered by
   `mnemosyne extract` / MCP `extract_memories` only.
2. **`mnemosyne.compact`** — calls the LLM to merge superseded entries.
   Triggered by `mnemosyne compact` or auto-compact when index hits its
   line cap.
3. **`mnemosyne.retrieval.judge`** — calls the LLM as the `flat`-signal
   escalation in the agentic auto router. Triggered only when:
   - the auto router fires *and*
   - the top-3 results are too close in score *and*
   - a default model is configured with a real key.

If no model is configured, all three modules silently fall back to
deterministic alternatives. No "set up an API key to use Mnemosyne"
nag-prompts.

To verify zero LLM calls in your config, run:

```bash
unset OPENAI_API_KEY DEEPSEEK_API_KEY ANTHROPIC_API_KEY
.venv/bin/mnemosyne bootstrap --budget 500
```

If anything reaches out, you'd see a network/auth error in the log.
v0.3 explicitly suppresses litellm's noisy import-time banners under
this configuration.

## Screen capture defaults

The `mnemosyne-source-mac` package wraps OpenChronicle's Swift screen
capture binary. By default:

```toml
[sources.mac]
include_screenshot = false   # OFF — only structured text is captured
```

What flows by default (`include_screenshot = false`):

- Frontmost app name and process ID
- Window title
- Accessibility (AX) tree text — focused element, visible text
- Active URL when the frontmost app is a browser
- Timestamp + monotonic capture ID

What flows only when you set `include_screenshot = true`:

- Full screen pixel data, base64-encoded, in `Observation.raw`
- Stored under `~/.mnemosyne/sources/mac/raw/` per the source's
  `raw_archive_days` retention.
- Mnemosyne core does **not** consume the screenshot bytes — they're
  source-private. They exist only so future Source plugins (OCR, VLM)
  can opt in.

Screenshot off is enforced via four touchpoints to prevent the
"user thinks it's on" failure mode:

1. **Watcher startup banner** printed by `MacSource.start()`:
   ```
   [mnemosyne-source-mac] screenshot capture is OFF (default).
   Set [sources.mac] include_screenshot = true to enable.
   ```
2. **`mnemosyne sources health` JSON** includes
   `"include_screenshot": false`.
3. **`config.toml`** comment block above the setting.
4. **This document** + the README "Privacy defaults" section.

If any of these is missing, file an issue — drift on this is a bug.

## Permissions on macOS

The Mac source requires:

- **Screen Recording** permission (System Settings → Privacy & Security
  → Screen Recording).
- **Accessibility** permission (same panel, Accessibility section)
  for AX-tree extraction.

The package prompts on first run and exits with a clear hint if
permission is denied. Without these permissions, the source disables
itself rather than capturing reduced-fidelity data.

## What `m.export()` includes

```python
m.export("./backup")
```

Produces a directory containing:

- `memory/*.md` — canonical entries
- `memory/.index.md` — master index
- `.relations.json` — relation graph
- `.git/` — full commit history

**Explicitly excluded** from exports:

- `index.db` (derived; rebuild with `mnemosyne reindex`)
- `memory/.tiers/` (derived; regenerated lazily)
- `sources/*/raw/` (source-private; can include screenshots if you
  enabled them — exports must not leak this)

A backup tarball + `mnemosyne reindex --from-markdown` on a different
machine = full restore with no data loss in the canonical layer.

## What `m.fsck()` checks

`mnemosyne fsck` validates the canonical-layer invariants but does
**not** touch source raw archives. It's safe to run on any store
without privacy implications:

- markdown ↔ FTS5 entry-count parity
- `.index.md` ↔ files correspondence
- `.relations.json` ↔ SQLite parity
- `.tiers/` orphan check
- git cleanliness (no uncommitted derived files)

## Configuration knobs that affect privacy

| Knob | What it controls |
| --- | --- |
| `[sources] dedup_window_seconds` | How long a fingerprint persists in memory; lower = more dupes captured. |
| `[sources] raw_archive_days` | Source-side ring buffer retention; lower = less long-tail data on disk. |
| `[sources.mac] include_screenshot` | **Privacy-critical.** Enable screenshot bytes capture. Default `false`. |
| `[git] auto_init` | If `false`, no commits — your memory becomes mutable history without an audit trail. |
| `[git] auto_commit_mode` | `off` / `batched` / `per-op`. Affects how often state is committed. |
| `[models.*]` | Configures which LLM to call (and when). Leave unset for fully offline use. |

## FAQ

**Does Mnemosyne send anything to a server?**

No telemetry. The only outbound traffic is LLM calls to whichever model
provider you configured under `[models.default]` — and only when
extractor / compact / judge actively run.

**Can I use Mnemosyne fully offline?**

Yes. Don't configure any `[models.*]`. All three LLM-using modules fall
back to deterministic logic (extractor returns no extractions, compact
does deterministic merge, judge is skipped in the auto router).

**Does the Mac source upload my screenshots?**

No. With `include_screenshot = true`, screenshots are stored locally in
`~/.mnemosyne/sources/mac/raw/` and **not** ingested into the canonical
memory store. They exist for future Source plugins to consume locally.

**What about my LLM provider seeing my memories?**

When extractor / compact / judge run, the relevant memory content is
sent to your configured LLM. If that's a hosted provider (OpenAI,
Anthropic, DeepSeek), they see what you send. To avoid this:

- Don't configure a model — the modules degrade cleanly.
- Or configure a local model (Ollama, llama.cpp via litellm) so calls
  stay on-device.

**How do I delete my memory store?**

```bash
rm -rf ~/.mnemosyne/
```

Mnemosyne keeps no state outside that directory. (If you've enabled
screenshots, double-check `~/.mnemosyne/sources/mac/raw/` is gone too.)

## See also

- [sources.md](./sources.md) — Source protocol + Mac source overview.
- [storage.md](./storage.md) — what's on disk and where.
- README "Privacy defaults" section.
