"""MCP server exposing Mnemosyne as stdio/HTTP tools for any AI agent.

Inspired by OpenChronicle's MCP server with better read/write support.

Tools exposed
-------------
- ``list_memories`` — list all memory files with descriptions
- ``read_memory`` — read a memory file (with tail_n, since, until filters)
- ``search`` — search memories (bm25 | hybrid | recent)
- ``recent_activity`` — chronological feed
- ``get_context`` — combined snapshot (index + recent entries)
- ``write_memory`` — write a new memory entry
- ``supersede_memory`` — update an existing memory entry (supersedes the old one)

Transport
---------
- stdio (default, for Claude Desktop / Cursor / etc.)
- streamable-http (on 127.0.0.1:8743 by default, configurable via config.toml)

Usage
-----
.. code-block:: bash

    # stdio mode (for MCP clients like Claude Desktop)
    mnemosyne-mcp

    # HTTP mode
    mnemosyne-mcp --transport streamable-http

    # Or run programmatically:
    python -m mnemosyne.mcp_server
"""

from __future__ import annotations

import sys
from typing import Any

from . import paths
from ._db import StoreConfig
from ._db import configure as db_configure
from .config import Config
from .config import load as load_config

# ---------------------------------------------------------------------------
# Graceful import of FastMCP
# ---------------------------------------------------------------------------

_MCP_AVAILABLE = False
_FastMCP: Any = None
_mcp_import_error: str = ""

try:
    from mcp.server.fastmcp import FastMCP as _FastMCP

    _MCP_AVAILABLE = True
except ImportError as exc:
    _mcp_import_error = str(exc)
    # Try legacy import path
    try:
        from mcp import FastMCP as _FastMCP  # type: ignore[no-redef]

        _MCP_AVAILABLE = True
    except ImportError:
        pass


# ---------------------------------------------------------------------------
# MCP server factory
# ---------------------------------------------------------------------------


def _create_mcp(name: str = "Mnemosyne") -> Any:
    """Create a FastMCP instance or a stub if MCP is unavailable."""
    if _MCP_AVAILABLE and _FastMCP is not None:
        return _FastMCP(name)

    # Return a dummy that explains the problem
    class _StubMCP:
        def __init__(self, name: str):
            self.name = name
            self._tools: dict[str, Any] = {}

        def tool(self):
            def decorator(fn):
                self._tools[fn.__name__] = fn
                return fn

            return decorator

        def run(self, transport: str = "stdio", host: str = "", port: int = 0):
            print(
                f"MCP package not available ({_mcp_import_error}).\nInstall with: pip install mnemosyne[mcp]",
                file=sys.stderr,
            )
            sys.exit(1)

    return _StubMCP(name)


def _get_mnemosyne(config: Config | None = None):
    """Get a configured Mnemosyne instance."""
    from mnemosyne import Mnemosyne

    cfg = config if config is not None else load_config()

    store_root = str(paths.root())
    if cfg.store.memory_dir:
        store_root = cfg.store.memory_dir
    return Mnemosyne(store_root=store_root)


# Module-level registry for in-process session contexts (one process per MCP
# server). Keyed by session_id. Hosts that crash mid-session leave entries;
# scheduler.tick()'s prune_session task cleans up stale on-disk session dirs.
_SESSION_REGISTRY: dict[str, "object"] = {}

# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def _build_list_memories(mcp, config: Config):
    @mcp.tool()
    def list_memories() -> list[dict[str, Any]]:
        """List all memory files with their descriptions, entry counts, and statuses.

        Returns a list of memory file summaries visible to the agent.
        Use this to discover what memories exist before reading or searching.
        """
        m = _get_mnemosyne(config)
        files = m.list_files()
        from .index import read_index

        idx = read_index()
        idx_map: dict[str, dict] = {}
        for entry in idx.entries:
            idx_map[entry.path] = {
                "title": entry.title,
                "l1_summary": entry.l1_summary,
            }

        result: list[dict[str, Any]] = []
        for f in files:
            item: dict[str, Any] = {
                "path": f["path"],
                "description": f["description"],
                "entry_count": f["entry_count"],
                "status": f["status"],
                "updated": f["updated"],
            }
            if f["path"] in idx_map:
                item["title"] = idx_map[f["path"]]["title"]
                item["l1_summary"] = idx_map[f["path"]]["l1_summary"]
            result.append(item)

        result.append(
            {
                "path": ".index.md",
                "description": "Master catalogue of all memory files",
                "entry_count": len(idx.entries),
                "status": "active",
                "needs_compact": idx.needs_compact,
            }
        )

        return result

    return list_memories


def _build_read_memory(mcp, config: Config):
    @mcp.tool()
    def read_memory(
        path: str,
        tail_n: int = 0,
        since: str = "",
        until: str = "",
        tier: str = "L2",
    ) -> dict[str, Any]:
        """Read a memory file. Returns all entries by default.

        Parameters
        ----------
        path:
            Relative path to the memory file (e.g. ``"user-preferences.md"``).
        tail_n:
            If > 0, return only the last N entries.
            If 0 (default), return all entries.
        since:
            ISO datetime string (e.g. ``"2026-04-01T00:00"``).
            Only return entries at or after this timestamp.
        until:
            ISO datetime string. Only return entries at or before this timestamp.
        tier:
            'L2' (default, full body) | 'L1' (~200 token overview) | 'L0' (~20 token abstract).
        """
        m = _get_mnemosyne(config)
        result = m.read(path, tail_n=0)  # Get all entries first

        if "error" in result:
            return result

        entries = result.get("entries", [])

        # Apply time filters
        if since:
            entries = [e for e in entries if e["timestamp"] >= since]
        if until:
            entries = [e for e in entries if e["timestamp"] <= until]
        if tail_n > 0:
            entries = entries[-tail_n:]

        # Tier transformation
        if tier.upper() != "L2":
            from mnemosyne import tiers

            for e in entries:
                if tier.upper() == "L0":
                    e["body"] = tiers.get_l0(e["id"], e.get("body", ""))
                elif tier.upper() == "L1":
                    e["body"] = tiers.get_l1(e["id"], e.get("body", ""))
                e["tier"] = tier.upper()

        result["entries"] = entries
        result["filtered_count"] = len(entries)
        return result

    return read_memory


def _build_search(mcp, config: Config):
    @mcp.tool()
    def search(
        query: str,
        top_k: int = 5,
        strategy: str = "auto",
        source_filter: str = "",
        max_tokens: int = 0,
        expand_relations: int = 0,
    ) -> list[dict[str, Any]]:
        """Search memories.

        Parameters
        ----------
        query:
            Search query string. Supports multi-word queries.
        top_k:
            Maximum number of results to return (default: 5).
        strategy:
            Search strategy: 'auto' (default; agentic router), 'bm25', 'hybrid', 'recent'.
        source_filter:
            Only return entries with this #source: tag (e.g., 'screen', 'chat').
        max_tokens:
            Token budget; results are tier-fitted (L0/L1) within this limit.
        expand_relations:
            Walk N hops on the relation graph; neighbors appended after primary hits.
        """
        m = _get_mnemosyne(config)
        kwargs: dict[str, Any] = {"top_k": top_k, "strategy": strategy}
        if source_filter:
            from mnemosyne.retrieval.predicates import SourceIs

            kwargs["predicates"] = [SourceIs(source_filter)]
        if max_tokens > 0:
            kwargs["max_tokens"] = max_tokens
        if expand_relations > 0:
            kwargs["expand_relations"] = expand_relations
        return m.search(query, **kwargs)

    return search


def _build_recent_activity(mcp, config: Config):
    @mcp.tool()
    def recent_activity(
        limit: int = 20,
        prefix_filter: str = "",
    ) -> list[dict[str, Any]]:
        """Get the most recent memory entries in chronological order.

        Parameters
        ----------
        limit:
            Maximum number of entries to return (default: 20).
        prefix_filter:
            Only show files with this prefix (e.g. ``"user"``, ``"project"``).
            Leave empty for all prefixes.
        """
        m = _get_mnemosyne(config)
        conn = m._fts.connect()
        try:
            pf = [prefix_filter] if prefix_filter else None
            hits = m._fts.recent(conn, limit=limit, prefix_filter=pf)
            return [
                {
                    "id": h.id,
                    "path": h.path,
                    "timestamp": h.timestamp,
                    "content": h.content[:300],
                    "source": h.source,
                }
                for h in hits
            ]
        finally:
            conn.close()

    return recent_activity


def _build_get_context(mcp, config: Config):
    @mcp.tool()
    def get_context(budget_tokens: int = 2000) -> dict[str, Any]:
        """Get a bootstrap prompt for the agent's system message.

        Returns a token-budgeted prompt assembling the memory index,
        recent activity, and high-attention entries.  Use this as the
        agent's first system-message context on session start.
        """
        from . import context as _ctx
        from .index import read_index

        prompt = _ctx.bootstrap(budget_tokens=budget_tokens if budget_tokens > 0 else 2000)
        idx = read_index()
        return {
            "prompt": prompt,
            "budget_tokens": budget_tokens,
            "index": {
                "total_files": len(idx.entries),
                "needs_compact": idx.needs_compact,
            },
        }

    return get_context


def _build_write_memory(mcp, config: Config):
    @mcp.tool()
    def write_memory(
        path: str,
        content: str,
        tags: str = "",
        description: str = "",
        source: str = "manual",
        confidence: float = 1.0,
    ) -> dict[str, Any]:
        """Write a new memory entry to a file. Creates the file if it doesn't exist.

        Parameters
        ----------
        path:
            Relative path to the memory file.
            Must start with a valid prefix: user-, project-, tool-, topic-,
            person-, org-, or event-.
            Example: ``"user-preferences.md"``
        content:
            The memory entry body (1–3 sentences recommended).
        tags:
            Comma-separated tags (e.g. ``"prefs,dark-mode"``).
        description:
            File description. Required when creating a new file.
            Ignored if the file already exists.
        source:
            Source of the memory: ``"manual"``, ``"chat"``, or ``"screen"``.
        confidence:
            Confidence score 0.0–1.0 (default: 1.0).
        """
        m = _get_mnemosyne(config)
        tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
        try:
            entry_id = m.write(
                path,
                content,
                tags=tag_list,
                source=source,
                confidence=confidence,
                description=description or None,
            )
            return {
                "status": "ok",
                "path": path,
                "entry_id": entry_id,
                "message": f"Entry {entry_id} written to {path}",
            }
        except ValueError as e:
            return {"status": "error", "path": path, "message": str(e)}

    return write_memory


def _build_why(mcp, config: Config):
    @mcp.tool()
    def why(
        query: str,
        top_k: int = 3,
    ) -> list[dict[str, Any]]:
        """Return evidence chain for a query — provenance-aware retrieval.

        For each top match, returns matched entry, supersede chain, and the
        original-source entry.  Use this to debug *why* an agent has a
        particular fact, or to trace hallucinations back to their source.
        """
        from . import provenance as _prov

        links = _prov.why(query, top_k=top_k)
        return [
            {
                "matched_entry_id": link.matched_entry.id,
                "matched_path": link.matched_entry.path,
                "matched_body": link.matched_entry.body[:300],
                "evidence_chain": [
                    {"id": e.id, "timestamp": e.timestamp, "body": e.body[:200]} for e in link.evidence_chain
                ],
                "original_source_id": link.original_source_entry.id,
                "confidence": link.confidence,
            }
            for link in links
        ]

    return why


def _build_supersede_memory(mcp, config: Config):
    @mcp.tool()
    def supersede_memory(
        path: str,
        old_id: str,
        new_content: str,
        reason: str = "",
        tags: str = "",
    ) -> dict[str, Any]:
        """Update an existing memory entry by superseding it with new content.

        The old entry is marked as superseded (strikethrough + metadata tag)
        and a new entry is appended with the updated content.

        Parameters
        ----------
        path:
            Relative path to the memory file.
        old_id:
            The ID of the entry to supersede (e.g. ``"20260429T1730-abc123"``).
        new_content:
            The new, updated content for this memory.
        reason:
            Why the entry is being updated (e.g. ``"User changed preference"``).
        tags:
            Comma-separated tags for the new entry.
            If empty, inherits tags from the old entry.
        """
        m = _get_mnemosyne(config)
        conn = m._fts.connect()
        tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else None
        try:
            from .store import entries as entries_mod

            new_id = entries_mod.supersede_entry(
                conn,
                name=path,
                old_entry_id=old_id,
                new_content=new_content,
                reason=reason,
                tags=tag_list,
            )
            return {
                "status": "ok",
                "path": path,
                "old_id": old_id,
                "new_id": new_id,
                "message": f"Entry {old_id} superseded by {new_id} in {path}",
            }
        except (FileNotFoundError, ValueError) as e:
            return {"status": "error", "path": path, "message": str(e)}
        finally:
            conn.close()

    return supersede_memory


def _build_start_session(mcp, config: Config):
    @mcp.tool()
    def start_session(session_id: str, agent_id: str = "", host: str = "") -> dict:
        """Start a v2 session and return the bootstrap context.

        Hosts call this at conversation start. Returns a dict with:
          - session_id: echo
          - bootstrap: the bootstrap prompt text
          - status: "ok"
        """
        m = _get_mnemosyne(config)
        ctx = m.session(
            session_id=session_id,
            agent_id=agent_id or None,
            host=host or None,
        ).__enter__()
        _SESSION_REGISTRY[session_id] = ctx
        bootstrap = ctx.bootstrap()
        return {"session_id": session_id, "bootstrap": bootstrap, "status": "ok"}

    return start_session


def _build_end_session(mcp, config: Config):
    @mcp.tool()
    def end_session(session_id: str) -> dict:
        """End a v2 session — drains α + finalizes. Returns summary dict."""
        ctx = _SESSION_REGISTRY.pop(session_id, None)
        if ctx is None:
            return {"session_id": session_id, "status": "unknown_session"}
        try:
            ctx.__exit__(None, None, None)
        except Exception as exc:  # noqa: BLE001
            return {"session_id": session_id, "status": "error", "error": str(exc)}
        return {"session_id": session_id, "status": "ok"}

    return end_session


def _build_append_session_note(mcp, config: Config):
    @mcp.tool()
    def append_session_note(session_id: str, content: str) -> dict:
        """Append content to session/<sid>/notes.md.

        Hosts use this when they aren't auto-forwarding turn transcripts.
        """
        ctx = _SESSION_REGISTRY.get(session_id)
        if ctx is None:
            return {"session_id": session_id, "status": "unknown_session"}
        try:
            ctx.observe_turn(content=content)
        except Exception as exc:  # noqa: BLE001
            return {"session_id": session_id, "status": "error", "error": str(exc)}
        return {"session_id": session_id, "status": "ok"}

    return append_session_note


def _build_consolidate_now(mcp, config: Config):
    @mcp.tool()
    def consolidate_now(session_id: str = "", project_slug: str = "") -> dict:
        """Manual α (per session) or β (per slug) trigger — debug / power-user.

        - session_id: trigger α distill_sync for that session
        - project_slug: trigger β dream for that project
        Exactly one must be provided.
        """
        if session_id and project_slug:
            return {"status": "error", "error": "provide exactly one of session_id, project_slug"}
        if session_id:
            ctx = _SESSION_REGISTRY.get(session_id)
            if ctx is None:
                return {"status": "error", "error": "unknown_session"}
            try:
                from . import alpha as _alpha
                _alpha.distill_sync(
                    session=ctx._sess,
                    slug=ctx._sess.project_slug,
                    alpha_config=ctx._outer.config.alpha,
                )
            except Exception as exc:  # noqa: BLE001
                return {"status": "error", "error": str(exc)}
            return {"status": "ok", "mode": "alpha", "session_id": session_id}
        if project_slug:
            try:
                from ._tasks import dream as _dream
                _dream.run_for_slug(slug=project_slug)
            except Exception as exc:  # noqa: BLE001
                return {"status": "error", "error": str(exc)}
            return {"status": "ok", "mode": "beta", "project_slug": project_slug}
        return {"status": "error", "error": "must supply session_id or project_slug"}

    return consolidate_now


def _build_remember(mcp, config: Config):
    @mcp.tool()
    def remember(content: str, layer: str = "auto",
                 tags: list[str] | None = None,
                 confidence: float = 1.0) -> dict:
        """Fast-path memory write through 3 gates.

        layer: "auto" (heuristic) | "user" | "project".
        """
        m = _get_mnemosyne(config)
        eid = m.remember(content=content, layer=layer,
                         tags=tags or [], confidence=confidence)
        if eid is None:
            return {"status": "blocked", "entry_id": None}
        return {"status": "ok", "entry_id": eid}

    return remember


# ---------------------------------------------------------------------------
# Server assembly
# ---------------------------------------------------------------------------


def create_server(config: Config | None = None) -> Any:
    """Create and configure the MCP server with all tools registered.

    Parameters
    ----------
    config:
        Optional Mnemosyne configuration. Loaded from disk if not provided.

    Returns
    -------
    FastMCP
        Configured MCP server instance ready to ``.run()``.
    """
    if config is None:
        config = load_config()

    # Ensure store is configured
    db_config = StoreConfig(store_root=paths.root())
    db_configure(db_config)
    paths.ensure_dirs()

    mcp = _create_mcp("Mnemosyne")

    # Register all tools (works for both real FastMCP and the _StubMCP fallback)
    _build_list_memories(mcp, config)
    _build_read_memory(mcp, config)
    _build_search(mcp, config)
    _build_recent_activity(mcp, config)
    _build_get_context(mcp, config)
    _build_write_memory(mcp, config)
    _build_supersede_memory(mcp, config)
    _build_why(mcp, config)
    _build_start_session(mcp, config)   # NEW
    _build_end_session(mcp, config)     # NEW
    _build_append_session_note(mcp, config)
    _build_remember(mcp, config)
    _build_consolidate_now(mcp, config)

    return mcp


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def run_stdio(config: Config | None = None) -> None:
    """Run the MCP server in stdio mode (for Claude Desktop / Cursor)."""
    server = create_server(config)
    server.run(transport="stdio")


def run_http(config: Config | None = None) -> None:
    """Run the MCP server in HTTP mode."""
    if config is None:
        config = load_config()
    server = create_server(config)
    server.run(
        transport="streamable-http",
        host=config.mcp.host,
        port=config.mcp.port,
    )


def main() -> None:
    """CLI entry point for the MCP server.

    Usage:
        mnemosyne-mcp [--transport stdio|streamable-http]
    """
    import argparse

    parser = argparse.ArgumentParser(
        description="Mnemosyne MCP Server — expose memory tools to AI agents",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="Transport protocol (default: stdio)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host for HTTP transport (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8743,
        help="Port for HTTP transport (default: 8743)",
    )
    args = parser.parse_args()

    try:
        config = load_config()
    except Exception:
        config = Config()

    if args.transport == "stdio":
        run_stdio(config)
    else:
        server = create_server(config)
        server.run(
            transport="streamable-http",
            host=args.host or config.mcp.host,
            port=args.port or config.mcp.port,
        )


if __name__ == "__main__":
    main()
