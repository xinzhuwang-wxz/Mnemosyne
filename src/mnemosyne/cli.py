"""Mnemosyne CLI — local-first memory infrastructure for AI agents.

Usage:
    mnemosyne write --path "user-preferences.md" --content "User prefers X"
    mnemosyne read --path "user-preferences.md"
    mnemosyne search "dark mode" --strategy hybrid
    mnemosyne list
    mnemosyne status
    mnemosyne rebuild-index
    mnemosyne extract --messages-file chat.json
    mnemosyne compact
"""

from __future__ import annotations

import functools
import json
import sys
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from mnemosyne.errors import MnemosyneError

app = typer.Typer(
    name="mnemosyne",
    help="Local-first memory infrastructure for AI agents.",
    no_args_is_help=True,
)
console = Console()


def _handle_errors(fn):
    """Wrap a typer command so MnemosyneError subclasses map to exit codes."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (typer.Exit, typer.Abort, SystemExit):
            raise
        except MnemosyneError as exc:
            console.print(f"[red]{type(exc).__name__}:[/red] {exc}")
            raise typer.Exit(exc.exit_code) from exc
        except Exception as exc:
            console.print(f"[red]Internal error:[/red] {exc}")
            raise typer.Exit(2) from exc

    return wrapper


def _get_mnemosyne():
    from mnemosyne import Mnemosyne

    return Mnemosyne()


# ─── hook ───────────────────────────────────────────────────────────────

# Bootstrap text printed by `mnemosyne hook session-start`. Bootstrap text comes
# from _SessionCtx.bootstrap() — we just print it.

hook_app = typer.Typer(
    name="hook",
    help="Claude Code session lifecycle hooks (called by ~/.claude/settings.json).",
    no_args_is_help=True,
)
app.add_typer(hook_app, name="hook")


def _hook_session_id() -> str:
    """Resolve session id from $CLAUDE_SESSION_ID or fall back to a stable per-cwd default."""
    import os
    sid = os.environ.get("CLAUDE_SESSION_ID")
    if sid:
        return sid
    from datetime import datetime, timezone
    from . import slug as _slug
    return f"cli-{_slug.compute_slug(os.getcwd())}-{datetime.now(timezone.utc).strftime('%Y%m%d')}"


_HOOK_SESSIONS: dict[str, "object"] = {}


@hook_app.command("session-start")
@_handle_errors
def hook_session_start():
    """Print the v2 bootstrap context. Hooked from Claude Code's SessionStart event."""
    from . import Mnemosyne
    sid = _hook_session_id()
    m = Mnemosyne()
    ctx = m.session(session_id=sid).__enter__()
    _HOOK_SESSIONS[sid] = ctx
    print(ctx.bootstrap())


@hook_app.command("turn-end")
@_handle_errors
def hook_turn_end():
    """Append the latest turn to session notes. Reads transcript content from stdin."""
    import sys as _sys
    sid = _hook_session_id()
    ctx = _HOOK_SESSIONS.get(sid)
    if ctx is None:
        from . import Mnemosyne
        ctx = Mnemosyne().session(session_id=sid).__enter__()
        _HOOK_SESSIONS[sid] = ctx

    content = _sys.stdin.read() if not _sys.stdin.isatty() else ""
    if content.strip():
        try:
            ctx.observe_turn(content=content)
        except Exception:  # noqa: BLE001
            pass


@hook_app.command("session-end")
@_handle_errors
def hook_session_end():
    """Drain α + finalize. Hooked from Claude Code's SessionEnd event."""
    sid = _hook_session_id()
    ctx = _HOOK_SESSIONS.pop(sid, None)
    if ctx is None:
        from . import Mnemosyne
        ctx = Mnemosyne().session(session_id=sid).__enter__()
    try:
        ctx.__exit__(None, None, None)
    except Exception:  # noqa: BLE001
        pass


# ─── setup-claude-code ──────────────────────────────────────────────────


@app.command(name="setup-claude-code")
@_handle_errors
def setup_claude_code(
    dry_run: bool = typer.Option(False, "--dry-run", help="Show what would change without writing."),
    uninstall: bool = typer.Option(False, "--uninstall", help="Remove Mnemosyne hooks from ~/.claude/settings.json."),
):
    """Install (or uninstall) Mnemosyne hooks in ~/.claude/settings.json."""
    from . import _claude_code_hooks as _cch
    if uninstall:
        result = _cch.uninstall()
        console.print(f"[green]Uninstalled[/green] mnemosyne hooks: {result['removed']}")
        return
    summary = _cch.install(dry_run=dry_run)
    if dry_run:
        console.print(f"[yellow]Dry run[/yellow] — would add hooks for: {summary['would_add']}")
        if summary["would_skip"]:
            console.print(f"  (already present, refresh-only): {summary['would_skip']}")
        return
    if summary["would_add"]:
        console.print(f"[green]Installed[/green] mnemosyne hooks for: {summary['would_add']}")
    if summary["would_skip"]:
        console.print(f"  (already present, refreshed): {summary['would_skip']}")
    console.print(f"  Settings file: {_cch.settings_path()}")


# ─── doctor ─────────────────────────────────────────────────────────────


@app.command(name="doctor")
@_handle_errors
def doctor(json_output: bool = typer.Option(False, "--json", "-j")):
    """Diagnostic dump for v2.0 — version, migration, locks, events, tasks, hooks."""
    from . import __version__, paths as _paths, layers as _layers
    from . import scheduler as _scheduler, _claude_code_hooks as _cch
    import json as _json

    import os as _os
    _prev_inline = _os.environ.get("MNEMOSYNE_SCHEDULER_INLINE")
    _os.environ["MNEMOSYNE_SCHEDULER_INLINE"] = "0"
    try:
        from . import Mnemosyne
        Mnemosyne()  # tick disabled
    finally:
        if _prev_inline is None:
            _os.environ.pop("MNEMOSYNE_SCHEDULER_INLINE", None)
        else:
            _os.environ["MNEMOSYNE_SCHEDULER_INLINE"] = _prev_inline
    _scheduler.register_defaults()  # idempotent; explicit registration after tick suppression

    marker = _paths.migration_marker()
    if marker.exists():
        try:
            mig = _json.loads(marker.read_text())
        except (OSError, _json.JSONDecodeError):
            mig = {"status": "unreadable"}
    else:
        mig = {"status": "not_migrated"}

    lock_files = []
    if _layers.locks_dir().is_dir():
        lock_files = sorted(p.name for p in _layers.locks_dir().glob("*.lock"))

    events_path = _paths.events_path()
    last_events = []
    if events_path.exists():
        try:
            lines = events_path.read_text().strip().splitlines()
            last_events = [_json.loads(l) for l in lines[-10:] if l.strip()]
        except (OSError, _json.JSONDecodeError):
            pass

    registered = sorted(_scheduler._REGISTRY.keys())

    cc_status: dict = {}
    settings_path = _cch.settings_path()
    if settings_path.exists():
        try:
            settings = _json.loads(settings_path.read_text())
            for event in ("SessionStart", "Stop", "SessionEnd"):
                managed = [h for h in settings.get("hooks", {}).get(event, [])
                          if isinstance(h, dict) and h.get("_managed_by") == "mnemosyne"]
                cc_status[event] = len(managed)
        except (OSError, _json.JSONDecodeError):
            cc_status = {"error": "settings.json unreadable"}
    else:
        cc_status = {"installed": False}

    report = {
        "version": __version__,
        "config_file": str(_paths.config_file()),
        "migration": mig,
        "locks_present": lock_files,
        "last_events": last_events,
        "registered_tasks": registered,
        "claude_code_hooks": cc_status,
    }

    if json_output:
        print(_json.dumps(report, indent=2, default=str))
        return

    console.print(f"[bold]Mnemosyne[/bold]  version {__version__}  (config: {report['config_file']})")
    console.print()
    console.print(f"[cyan]Migration:[/cyan] {mig.get('status', 'unknown')}")
    if mig.get("slug"):
        console.print(f"  slug: {mig['slug']}")
    console.print()
    console.print(f"[cyan]Locks present:[/cyan] {lock_files or '(none)'}")
    console.print()
    console.print(f"[cyan]Registered scheduled tasks:[/cyan] {registered}")
    console.print()
    console.print("[cyan]Claude Code hooks:[/cyan]")
    for k, v in cc_status.items():
        console.print(f"  {k}: {v}")
    console.print()
    console.print("[cyan]Last 10 events:[/cyan]")
    for ev in last_events:
        console.print(f"  {ev.get('ts', '?')}  {ev.get('kind', '?')}")


# ─── write ──────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def write(
    path: str = typer.Option(..., "--path", "-p"),
    content: str = typer.Option(..., "--content", "-c"),
    tags: str = typer.Option("", "--tags", "-t", help="Comma-separated tags"),
    description: str | None = typer.Option(None, "--description", "-d"),
    source: str = typer.Option("manual", "--source", "-s"),
    confidence: float = typer.Option(1.0, "--confidence", min=0.0, max=1.0),
):
    """Write a new memory entry."""
    m = _get_mnemosyne()
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
    try:
        entry_id = m.write(
            path,
            content,
            tags=tag_list,
            source=source,
            confidence=confidence,
            description=description,
        )
        console.print(f"[green]✓[/green] Written: {path} (id: {entry_id})")
    except ValueError as e:
        console.print(f"[red]Error:[/red] {e}")
        raise typer.Exit(1) from e


# ─── read ───────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def read(
    path: str = typer.Option(..., "--path", "-p"),
    tail_n: int = typer.Option(10, "--tail", "-n"),
    json_output: bool = typer.Option(False, "--json", "-j"),
):
    """Read a memory file."""
    m = _get_mnemosyne()
    result = m.read(path, tail_n=tail_n)
    if "error" in result:
        console.print(f"[red]{result['error']}[/red]")
        raise typer.Exit(1)

    if json_output:
        console.print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    console.print(Panel(f"[bold]{path}[/bold] — {result['description']}"))
    console.print(
        f"Tags: {', '.join(result['tags'])} | Entries: {result['entry_count']} | Status: {result['status']}"
    )
    console.print()
    for e in result["entries"]:
        sid = e.get("superseded_by", "")
        strike = " [dim](superseded)[/dim]" if sid else ""
        console.print(f"[dim][{e['timestamp']}][/dim] [bold]#{e['id'][:13]}[/bold]{strike}")
        if e["tags"]:
            console.print(f"  [cyan]{' '.join('#' + t for t in e['tags'])}[/cyan]")
        body = e["body"]
        if body.startswith("~~"):
            body = f"[dim]{body}[/dim]"
        console.print(f"  {body}")
        if e.get("source") and e["source"] != "manual":
            console.print(f"  [dim]source: {e['source']} | confidence: {e['confidence']:.2f}[/dim]")
        console.print()


# ─── search ─────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def search(
    query: str = typer.Argument(..., help="Search query"),
    top_k: int = typer.Option(10, "--top", "-k"),
    strategy: str = typer.Option("auto", "--strategy", "-s", help="auto | bm25 | hybrid | recent"),
    json_output: bool = typer.Option(False, "--json", "-j"),
    source_filter: str = typer.Option("", "--source-filter"),
    max_tokens: int = typer.Option(0, "--max-tokens"),
    expand_relations: int = typer.Option(0, "--expand-relations"),
):
    """Search memories."""
    m = _get_mnemosyne()

    kwargs = {"top_k": top_k, "strategy": strategy}
    if source_filter:
        from mnemosyne.retrieval.predicates import SourceIs

        kwargs["predicates"] = [SourceIs(source_filter)]
    if max_tokens > 0:
        kwargs["max_tokens"] = max_tokens
    if expand_relations > 0:
        kwargs["expand_relations"] = expand_relations

    results = m.hybrid_search(query, top_k=top_k) if strategy == "hybrid" else m.search(query, **kwargs)

    if json_output:
        console.print(json.dumps(results, ensure_ascii=False, indent=2))
        return

    if not results:
        console.print("[dim]No results found.[/dim]")
        return

    table = Table(title=f"Search: '{query}' (strategy={strategy})")
    table.add_column("Rank", style="dim")
    table.add_column("ID")
    table.add_column("Path")
    table.add_column("Content")
    if max_tokens > 0:
        table.add_column("Tier")

    # Normalize ranks for display (FTS5 BM25 is negative-better, so invert)
    ranks = [r.get("rank", r.get("combined", 0)) or 0 for r in results]
    if ranks:
        min_r, max_r = min(ranks), max(ranks)
        span = max_r - min_r if max_r != min_r else 1.0
    else:
        min_r, max_r, span = 0, 1, 1.0

    for i, r in enumerate(results):
        raw = r.get("rank", r.get("combined", 0)) or 0
        # Normalize 0-1, invert because FTS5 BM25 rank is lower (more negative) = better
        score = 1.0 - (raw - min_r) / span if span > 0 else 1.0
        star = "★" if i == 0 else " "
        rank_str = f"{star} {score:.2f}"
        if max_tokens > 0:
            table.add_row(
                rank_str,
                r["id"][:13],
                r["path"],
                (r.get("content", "") or "")[:120],
                r.get("tier_used", "L2"),
            )
        else:
            table.add_row(rank_str, r["id"][:13], r["path"], (r.get("content", "") or "")[:120])
    console.print(table)


# ─── list ───────────────────────────────────────────────────────────────


@app.command(name="list")
@_handle_errors
def list_files(json_output: bool = typer.Option(False, "--json", "-j")):
    """List all memory files."""
    m = _get_mnemosyne()
    files = m.list_files()

    if json_output:
        console.print(json.dumps(files, ensure_ascii=False, indent=2))
        return

    if not files:
        console.print("[dim]No memory files found.[/dim]")
        return

    table = Table(title="Memory Files")
    table.add_column("Path", style="bold")
    table.add_column("Entries")
    table.add_column("Status")
    table.add_column("Updated")
    table.add_column("Description")
    for f in files:
        table.add_row(f["path"], str(f["entry_count"]), f["status"], f["updated"], f["description"][:60])
    console.print(table)


# ─── rebuild-index ──────────────────────────────────────────────────────


@app.command(name="rebuild-index")
@_handle_errors
def rebuild_index():
    """Rebuild FTS5 index from Markdown files."""
    m = _get_mnemosyne()
    fc, ec = m.rebuild_index()
    console.print(f"[green]✓[/green] Rebuilt: {fc} files, {ec} entries.")


# ─── status ─────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def status():
    """Show Mnemosyne store status."""
    from mnemosyne.config import load as load_config
    from mnemosyne.paths import index_db, memory_dir, root

    cfg = load_config()
    info = Table(title="Mnemosyne Status")
    info.add_column("Key", style="bold")
    info.add_column("Value")

    info.add_row("Version", __import__("mnemosyne").__version__)
    info.add_row("Store Root", str(root()))
    info.add_row(
        "Config",
        str(root().parent / "config.toml" if (root().parent / "config.toml").exists() else "defaults"),
    )
    info.add_row("Retrieval Strategy", cfg.retrieval.strategy)
    info.add_row("MCP Server", f"enabled={cfg.mcp.enabled}, port={cfg.mcp.port}")

    if memory_dir().exists():
        md_files = list(memory_dir().glob("*.md"))
        info.add_row("Memory Files", str(len(md_files)))
    else:
        info.add_row("Memory Files", "0")

    if index_db().exists():
        size_kb = index_db().stat().st_size / 1024
        info.add_row("Index DB Size", f"{size_kb:.1f} KB")

    console.print(info)


# ─── index ──────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def index(json_output: bool = typer.Option(False, "--json", "-j")):
    """Show memory index status."""
    m = _get_mnemosyne()
    status = m.index_status()
    if json_output:
        console.print(json.dumps(status, ensure_ascii=False, indent=2))
    else:
        console.print(f"Index entries: {status['entry_count']}")
        console.print(f"Needs compact: {status['needs_compact']}")
        console.print(f"Last rebuilt: {status['last_rebuilt'] or 'never'}")


# ─── rebuild-memory-index ───────────────────────────────────────────────


@app.command(name="rebuild-memory-index")
@_handle_errors
def rebuild_memory_index():
    """Rebuild .index.md from memory files."""
    m = _get_mnemosyne()
    count = m.rebuild_memory_index()
    console.print(f"[green]✓[/green] Memory index rebuilt: {count} entries.")


# ─── compact ────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def compact():
    """Compact memory files (merge old entries)."""
    from mnemosyne.compact import compact_all

    results = compact_all()
    if not results:
        console.print("[dim]Nothing to compact.[/dim]")
        return
    entries_before = sum(s.entries_before for s in results)
    entries_after = sum(s.entries_after for s in results)
    tokens_saved = sum(s.tokens_saved for s in results)
    console.print(
        f"[green]✓[/green] Compacted {len(results)} file(s): "
        f"{entries_before} → {entries_after} entries "
        f"({tokens_saved} tokens saved)"
    )


# ─── extract ────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def extract(
    messages_file: str = typer.Option(
        ..., "--messages-file", "-f", help="JSON file with OpenAI-format messages"
    ),
    json_output: bool = typer.Option(False, "--json", "-j"),
):
    """Extract memories from conversation messages (LLM-powered)."""
    from mnemosyne.extractor import MemoryExtractor

    messages = json.loads(Path(messages_file).read_text())
    extractor = MemoryExtractor()
    results = extractor.extract(messages)

    if json_output:
        console.print(
            json.dumps(
                [
                    {
                        "category": r.category,
                        "path": r.path,
                        "content": r.content,
                        "tags": r.tags,
                        "action": r.action,
                        "confidence": r.confidence,
                        "reason": r.reason,
                    }
                    for r in results
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if not results:
        console.print("[dim]No durable memories found.[/dim]")
        return

    for r in results:
        if r.action == "skip":
            continue
        icon = "🆕" if r.action == "create" else "📝"
        console.print(f"{icon} [{r.action}] [bold]{r.path}[/bold] ({r.confidence:.0%})")
        console.print(f"   {r.content}")
        if r.tags:
            console.print(f"   [cyan]{' '.join('#' + t for t in r.tags)}[/cyan]")
        console.print()


# ─── diff ───────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def diff():
    """Show structured diff of memory store working tree vs HEAD."""
    from mnemosyne.paths import root
    from mnemosyne.store import git as git_store

    if not git_store.is_available(root()):
        console.print("[yellow]No git repo at store root.[/yellow]")
        raise typer.Exit(0)
    try:
        d = git_store.diff(root())
    except Exception:
        # Fresh repo with no commits yet — nothing to diff
        console.print("[dim]No changes.[/dim]")
        return
    if not (d.added or d.modified or d.deleted):
        console.print("[dim]No changes.[/dim]")
        return
    if d.added:
        console.print("[green]Added:[/green]")
        for p in d.added:
            console.print(f"  + {p}")
    if d.modified:
        console.print("[yellow]Modified:[/yellow]")
        for p in d.modified:
            console.print(f"  ~ {p}")
    if d.deleted:
        console.print("[red]Deleted:[/red]")
        for p in d.deleted:
            console.print(f"  - {p}")


# ─── commit ─────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def commit(
    message: str = typer.Option(..., "-m", "--message"),
    paths: str = typer.Option("", "--paths", "-p", help="Comma-separated paths to stage"),
):
    """Commit memory changes (must use 'memory: ' prefix)."""
    from mnemosyne.paths import root
    from mnemosyne.store import git as git_store

    paths_list = [p.strip() for p in paths.split(",") if p.strip()] if paths else None
    sha = git_store.commit(root(), message, paths=paths_list)
    console.print(f"[green]✓[/green] {sha[:8]}: {message}")


# ─── log ────────────────────────────────────────────────────────────────


@app.command(name="log")
@_handle_errors
def git_log(
    path: str = typer.Option(None, "--path", "-p"),
    limit: int = typer.Option(20, "--limit", "-n"),
):
    """Show parsed memory commit log."""
    from mnemosyne.paths import root
    from mnemosyne.store import git as git_store

    entries = git_store.log(root(), path=path, limit=limit)
    if not entries:
        console.print("[dim]No commits.[/dim]")
        return
    for e in entries:
        console.print(
            f"[dim]{e.timestamp}[/dim] [bold]{e.sha[:8]}[/bold] [cyan]{e.kind:10}[/cyan] {e.message}"
        )


# ─── fsck ───────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def fsck():
    """Run storage invariant checks."""
    m = _get_mnemosyne()
    report = m.fsck()
    for check in report.checks:
        icon = "[green]✓[/green]" if check.passed else "[red]✗[/red]"
        console.print(f"{icon} {check.name}")
        if check.detail:
            console.print(f"  [dim]{check.detail}[/dim]")
    if not report.ok:
        raise typer.Exit(1)


# ─── export ─────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def export(target_dir: str = typer.Argument(...)):
    """Export markdown + relations.json to target_dir (excludes SQLite, .tiers/)."""
    m = _get_mnemosyne()
    m.export(target_dir)
    console.print(f"[green]✓[/green] exported to {target_dir}")


# ─── warm-tiers ─────────────────────────────────────────────────────────


@app.command(name="warm-tiers")
@_handle_errors
def warm_tiers():
    """Pre-generate L0/L1 tier files for every entry."""
    from mnemosyne import tiers

    l0, l1 = tiers.warm_all()
    console.print(f"[green]✓[/green] generated {l0} L0 + {l1} L1 tier files")


# ─── reindex ────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def reindex(from_markdown: bool = typer.Option(True, "--from-markdown")):
    """Drop SQLite + tier cache, rebuild from markdown."""
    m = _get_mnemosyne()
    fc, ec = m.reindex(from_markdown=from_markdown)
    console.print(f"[green]✓[/green] reindexed: {fc} files, {ec} entries")


# ─── bootstrap ──────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def bootstrap(
    budget: int = typer.Option(2000, "--budget"),
    json_output: bool = typer.Option(False, "--json", "-j"),
):
    """Print a token-budgeted bootstrap prompt for agent system messages."""
    _get_mnemosyne()  # ensure store is configured
    from mnemosyne import context as _ctx

    prompt = _ctx.bootstrap(budget_tokens=budget)
    if json_output:
        console.print_json(data={"prompt": prompt, "budget_tokens": budget})
    else:
        console.print(prompt)


# ─── expand ─────────────────────────────────────────────────────────────


@app.command()
@_handle_errors
def expand(
    entry_id: str = typer.Argument(...),
    tier: str = typer.Option("L1", "--tier"),
):
    """Expand an entry to the given tier (L0/L1/L2)."""
    _get_mnemosyne()  # ensure store is configured
    from mnemosyne import context as _ctx

    text = _ctx.expand(entry_id, tier=tier)
    console.print(text)


@app.command()
@_handle_errors
def relate(
    source_id: str = typer.Argument(...),
    target_id: str = typer.Argument(...),
    rel_type: str = typer.Option("related_to", "--type", "-t"),
    reason: str = typer.Option("", "--reason", "-r"),
):
    """Add a typed relation between two memory entries."""
    _get_mnemosyne()  # ensure store configured
    from mnemosyne import relations

    rel = relations.add_relation(source_id, target_id, rel_type=rel_type, reason=reason)
    console.print(f"[green]✓[/green] {rel.source_id} -[{rel.rel_type}]-> {rel.target_id}")


@app.command()
@_handle_errors
def why(query: str = typer.Argument(...)):
    """Show evidence chain for a memory query (provenance debugging)."""
    _get_mnemosyne()  # ensure store configured
    from mnemosyne import provenance as _prov

    links = _prov.why(query, top_k=3)
    if not links:
        console.print("[dim]No evidence found.[/dim]")
        return
    for link in links:
        console.print(
            f"[bold]→[/bold] [cyan]{link.matched_entry.path}[/cyan] "
            f"#{link.matched_entry.id[:13]} "
            f"[dim]({link.confidence:.0%})[/dim]"
        )
        console.print(f"  {link.matched_entry.body[:200]}")
        if link.evidence_chain:
            console.print(f"  [dim]chain ({len(link.evidence_chain)}):[/dim]")
            for hop in link.evidence_chain:
                console.print(f"    • [{hop.timestamp}] #{hop.id[:13]}: {hop.body[:80]}")


@app.command(name="as-of")
@_handle_errors
def as_of_cmd(
    date: str = typer.Argument(..., help="ISO date or datetime"),
    allow_degraded: bool = typer.Option(False, "--allow-degraded"),
):
    """Show memory state as of a given date (git-based)."""
    _get_mnemosyne()
    from mnemosyne import provenance as _prov

    snap = _prov.as_of(date, allow_degraded=allow_degraded)
    mode = "degraded (timestamp filter)" if snap.degraded else f"git@{snap.sha[:8]}"
    console.print(f"[bold]Snapshot @ {date}[/bold] [dim]({mode})[/dim]")
    for path in sorted(snap.files.keys()):
        console.print(f"  • {path}")


@app.command(name="eval")
@_handle_errors
def eval_cmd(
    strategies: str = typer.Option("bm25,hybrid,recent", "--strategies"),
    top_k: int = typer.Option(5, "--top-k"),
):
    """Run retrieval eval harness on the seed corpus."""
    import subprocess

    args = [
        sys.executable,
        "-m",
        "tests.retrieval_eval.bench",
        "--strategies",
        strategies,
        "--top-k",
        str(top_k),
    ]
    subprocess.run(args, check=True)


# ─── migrate ───────────────────────────────────────────────────────────

migrate_app = typer.Typer(
    name="migrate",
    help="Port a sibling memory store into Mnemosyne (OpenChronicle, ...).",
    no_args_is_help=True,
)
app.add_typer(migrate_app, name="migrate")


@migrate_app.command("from-openchronicle")
@_handle_errors
def migrate_from_oc(
    path: str = typer.Argument(..., help="OpenChronicle root (e.g. ~/.openchronicle)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan only; don't write."),
):
    """Port an OpenChronicle store into the active Mnemosyne store."""
    from mnemosyne.migrate.openchronicle import run as _run

    m = _get_mnemosyne()
    report = _run(Path(path).expanduser(), dry_run=dry_run, mnemosyne=m)
    console.print(report.summary())
    if report.skipped_invalid_prefix:
        console.print(
            f"\n[yellow]{len(report.skipped_invalid_prefix)} file(s) skipped for invalid prefix:[/yellow]"
        )
        for name in report.skipped_invalid_prefix:
            console.print(f"  • {name}")


@migrate_app.command("from-hermes")
@_handle_errors
def migrate_from_hermes(
    path: str = typer.Argument(..., help="Hermes root (e.g. ~/.hermes)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Plan only; don't write."),
):
    """Port a Hermes Agent memory store into Mnemosyne.

    Reads ``memories/USER.md`` and ``memories/MEMORY.md`` (facts split on
    ``§``). Each fact is routed via inline ``[oc: <path>]`` hints when
    present, falling back to the heuristic 7-prefix remap.
    """
    from mnemosyne.migrate.hermes import run as _run

    m = _get_mnemosyne()
    report = _run(Path(path).expanduser(), dry_run=dry_run, mnemosyne=m)
    console.print(report.summary())


# ─── sources ───────────────────────────────────────────────────────────

sources_app = typer.Typer(
    name="sources",
    help="Inspect and control signal sources (screen capture, log tail, etc.).",
    no_args_is_help=True,
)
app.add_typer(sources_app, name="sources")


@sources_app.command("list")
@_handle_errors
def sources_list():
    """List registered sources."""
    m = _get_mnemosyne()
    names = m.sources.list()
    if not names:
        console.print("[dim]No sources registered.[/dim]")
        console.print(
            "\nRegister a source via the Python API:\n  m.sources.register(MySource())\n  m.sources.start()"
        )
        return
    for name in names:
        console.print(f"  • {name}")


@sources_app.command("health")
@_handle_errors
def sources_health(
    json_output: bool = typer.Option(False, "--json", "-j"),
):
    """Show health snapshot for every registered source."""
    m = _get_mnemosyne()
    health = m.sources.health()
    if json_output:
        console.print(json.dumps(health, ensure_ascii=False, indent=2, default=str))
        return
    if not health:
        console.print("[dim]No sources registered.[/dim]")
        return
    table = Table(title="Sources health")
    table.add_column("Name")
    table.add_column("State")
    table.add_column("Failures")
    table.add_column("Last error")
    for name, state in health.items():
        table.add_row(
            name,
            str(state.get("state", "?")),
            str(state.get("failure_count", 0)),
            str(state.get("last_error") or "—")[:60],
        )
    console.print(table)


@sources_app.command("start")
@_handle_errors
def sources_start():
    """Start all registered sources (no-op if none registered)."""
    m = _get_mnemosyne()
    m.sources.start()
    console.print("[green]✓[/green] sources started")


@sources_app.command("stop")
@_handle_errors
def sources_stop():
    """Stop all registered sources cleanly."""
    m = _get_mnemosyne()
    m.sources.stop()
    console.print("[green]✓[/green] sources stopped")


# ─── screen --watch (delegates to mnemosyne-source-mac) ────────────────


@app.command()
@_handle_errors
def screen(
    watch: bool = typer.Option(False, "--watch", help="Run the screen capture daemon."),
):
    """Screen capture entry point. Delegates to mnemosyne-source-mac.

    Without --watch, prints status. With --watch, registers MacSource on
    the daemon and runs until interrupted.
    """
    try:
        import mnemosyne_source_mac  # type: ignore
    except ImportError:
        console.print(
            Panel(
                "[yellow]mnemosyne-source-mac is not installed.[/yellow]\n\n"
                "  pip install mnemosyne-source-mac\n\n"
                "This package provides the Swift-backed screen capture daemon.\n"
                "See [bold]docs/sources.md[/bold] for the source protocol overview.",
                title="screen capture unavailable",
            )
        )
        raise typer.Exit(1) from None

    if not watch:
        console.print("Use [bold]mnemosyne screen --watch[/bold] to start the daemon.")
        return

    import signal

    m = _get_mnemosyne()
    src = mnemosyne_source_mac.MacSource()  # type: ignore[attr-defined]
    m.sources.register(src)
    m.sources.start()
    console.print("[green]screen capture running. Ctrl-C to stop.[/green]")

    stop = False

    def _on_sigint(signum, frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _on_sigint)
    signal.signal(signal.SIGTERM, _on_sigint)
    while not stop:
        signal.pause()
    m.sources.stop()
    console.print("[green]screen capture stopped.[/green]")


def main():
    app()


if __name__ == "__main__":
    main()
