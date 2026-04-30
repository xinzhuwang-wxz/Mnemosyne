"""Mnemosyne — Local-first, agent-agnostic memory infrastructure for AI agents.

Quick start:
    >>> from mnemosyne import Mnemosyne
    >>> m = Mnemosyne()
    >>> m.write("user-preferences.md", "User prefers dark mode.", tags=["prefs"])
    >>> results = m.search("dark mode")
"""

from ._db import StoreConfig as _StoreConfig
from ._db import configure, get_config
from .config import Config, write_default_if_missing
from .config import load as load_config
from .paths import ensure_dirs, memory_dir, root

__version__ = "1.0.0rc1"


class Mnemosyne:
    """Main entry point for Mnemosyne memory operations.

    Parameters
    ----------
    store_root:
        Root directory. Defaults to ~/.mnemosyne/ or MNEMOSYNE_ROOT env.
    config:
        Optional Config object. If None, loads from config file.
    """

    def __init__(self, store_root: str | None = None, config: Config | None = None):
        import os
        from pathlib import Path

        root = (
            Path(store_root)
            if store_root
            else Path(os.environ.get("MNEMOSYNE_ROOT", Path.home() / ".mnemosyne"))
        )
        self.config = config or load_config()

        self._store_cfg = _StoreConfig(store_root=root)
        configure(self._store_cfg)
        ensure_dirs()

        # Auto-initialize git repo if configured (v1.0 design §5.1)
        if self.config.git.auto_init:
            from .store import git as _git_store

            try:
                _git_store.init(root)
            except Exception as exc:
                import logging

                logging.getLogger("mnemosyne").warning("git auto-init failed: %s", exc)

        # Namespaces (v1.0 design §4.1)
        from ._namespaces import ContextNS, GitNS, HistoryNS, RelationsNS, SourcesNS

        self.context = ContextNS(self)
        self.history = HistoryNS(self)
        self.relations = RelationsNS(self)
        self.git = GitNS(self)
        self.sources = SourcesNS(self)

        # Lazy imports
        from .store import entries, fts

        self._entries = entries
        self._fts = fts

        # Write default config if missing
        write_default_if_missing()

    # ── CRUD ───────────────────────────────────────────────────────────

    def write(
        self,
        path: str,
        content: str,
        *,
        tags: list[str] | None = None,
        source: str = "manual",
        confidence: float = 1.0,
        description: str | None = None,
    ) -> str:
        """Write a memory entry. Creates the file if it doesn't exist."""
        conn = self._fts.connect()
        try:
            from .store.files import memory_path

            mp = memory_path(path)
            if not mp.exists():
                if not description:
                    raise ValueError("description required for new files")
                self._entries.create_file(conn, name=path, description=description, tags=tags or [])
            return self._entries.append_entry(
                conn,
                name=path,
                content=content,
                tags=tags or [],
                source=source,
                confidence=confidence,
                soft_limit_tokens=self.config.store.soft_limit_tokens,
            )
        finally:
            conn.close()

    def read(self, path: str, tail_n: int = 10) -> dict:
        """Read a memory file."""
        from .store.files import memory_path, read_file

        p = memory_path(path)
        if not p.exists():
            return {"error": f"file not found: {path}"}
        parsed = read_file(p)
        entries = parsed.entries[-tail_n:] if tail_n > 0 else parsed.entries
        return {
            "path": path,
            "description": parsed.description,
            "tags": parsed.tags,
            "status": parsed.status,
            "entry_count": parsed.entry_count,
            "entries": [
                {
                    "id": e.id,
                    "timestamp": e.timestamp,
                    "tags": e.tags,
                    "body": e.body,
                    "source": e.source,
                    "confidence": e.confidence,
                }
                for e in entries
            ],
        }

    def supersede(
        self,
        path: str,
        old_entry_id: str,
        new_content: str,
        reason: str = "",
        tags: list[str] | None = None,
        source: str = "manual",
        confidence: float = 1.0,
    ) -> str:
        """Supersede (update) a memory entry."""
        conn = self._fts.connect()
        try:
            return self._entries.supersede_entry(
                conn,
                name=path,
                old_entry_id=old_entry_id,
                new_content=new_content,
                reason=reason,
                tags=tags,
                source=source,
                confidence=confidence,
            )
        finally:
            conn.close()

    # ── Search ─────────────────────────────────────────────────────────

    def search(
        self,
        query,
        top_k: int | None = None,
        strategy: str | None = None,
        context=None,
        predicates: list | None = None,
        expand_relations: int = 0,
        max_tokens: int | None = None,
    ):
        """Search memories.

        Parameters
        ----------
        query:
            Natural-language string or :class:`~mnemosyne.retrieval.models.StructuredQuery`.
        context:
            Optional :class:`~mnemosyne.retrieval.models.SearchContext` (forward-compat).
        predicates:
            Optional list of :class:`~mnemosyne.retrieval.predicates.Predicate` instances.
        expand_relations:
            Number of relation hops to expand results by. 0 (default) disables expansion.
        """
        # StructuredQuery duck-type: extract text
        if hasattr(query, "text"):
            query = query.text or ""

        top_k = top_k or self.config.retrieval.default_top_k
        strategy = strategy or self.config.retrieval.strategy

        # Agentic auto router
        if strategy == "auto":
            from .retrieval import agentic

            result = agentic.search(
                self,
                query,
                top_k=top_k,
                predicates=predicates,
                expand_relations=expand_relations,
                max_tokens=max_tokens,
                context=context,
            )
            return [
                {
                    "id": e.id,
                    "path": e.path,
                    "content": (e.content or "")[:200],
                    "rank": e.rank,
                    "source": getattr(e, "source", "manual"),
                    "confidence": getattr(e, "confidence", 1.0),
                    "tier_used": getattr(e, "tier_used", "L2"),
                    "timestamp": getattr(e, "timestamp", ""),
                }
                for e in result.results
            ]

        # When relation expansion or max_tokens is requested, route through HybridRetriever
        if expand_relations > 0 or max_tokens is not None:
            from . import paths as _paths
            from .retrieval.hybrid import HybridRetriever

            retriever = HybridRetriever(
                _paths.index_db(),
                weights={
                    "bm25": self.config.retrieval.bm25_weight,
                    "vector": self.config.retrieval.vector_weight,
                    "hotness": self.config.retrieval.hotness_weight,
                    "relation_decay": self.config.retrieval.relation_decay,
                },
                hotness_half_life_days=self.config.retrieval.hotness_half_life_days,
            )
            result = retriever.search(
                query,
                strategy="hybrid",
                top_k=top_k,
                expand_relations=expand_relations,
                context=context,
                max_tokens=max_tokens,
            )
            results = [
                {
                    "id": e.id,
                    "path": e.path,
                    "content": e.content[:200],
                    "rank": e.rank,
                    "source": e.source,
                    "confidence": e.confidence,
                    "tier_used": getattr(e, "tier_used", "L2"),
                }
                for e in result.results
            ]
            if predicates:
                for pred in predicates:
                    results = [r for r in results if pred(r)]
            return results

        conn = self._fts.connect()
        try:
            if strategy == "recent":
                hits = self._fts.recent(conn, limit=top_k)
            else:
                hits = self._fts.search(conn, query=query, top_k=top_k)
            # Track accesses for hotness
            for h in hits:
                self._fts.track_access(conn, h.id)
            results = [
                {
                    "id": h.id,
                    "path": h.path,
                    "content": h.content[:200],
                    "rank": h.rank,
                    "source": h.source,
                    "confidence": h.confidence,
                }
                for h in hits
            ]
        finally:
            conn.close()

        # Apply predicates (Task 5)
        if predicates:
            for pred in predicates:
                results = [r for r in results if pred(r)]

        return results

    def hybrid_search(self, query: str, top_k: int | None = None):
        """Full hybrid search (BM25 + vector + hotness)."""
        from .retrieval.hybrid import HybridRetriever

        retriever = HybridRetriever(
            self._store_cfg.resolved_db_path,
            weights={
                "bm25": self.config.retrieval.bm25_weight,
                "vector": self.config.retrieval.vector_weight,
                "hotness": self.config.retrieval.hotness_weight,
            },
            hotness_half_life_days=self.config.retrieval.hotness_half_life_days,
        )
        result = retriever.search(
            query, strategy="hybrid", top_k=top_k or self.config.retrieval.default_top_k
        )
        return [
            {
                "id": e.id,
                "path": e.path,
                "content": e.content[:200],
                "rank": e.rank,
                "bm25": e.scores.bm25,
                "vector": e.scores.vector,
                "hotness": e.scores.hotness,
                "combined": e.scores.combined,
            }
            for e in result.results
        ]

    def search_since(self, last_check_ts: float, *, top_k: int = 10,
                     layers: list[str] | None = None) -> list[dict]:
        """Return entries with mtime > last_check_ts.

        Plan A: walks user/ and the project memory dir on disk. The project
        location follows paths.memory_dir() — which is legacy pre-migration
        and redirects to projects/<slug>/memory/ post-migration.
        """
        from . import layers as _layers, paths as _paths
        from pathlib import Path

        layer_set = set(layers or ["user", "project"])
        roots: list[tuple[str, Path]] = []
        if "user" in layer_set:
            roots.append(("user", _layers.user_dir()))
        if "project" in layer_set:
            roots.append(("project", _paths.memory_dir()))

        candidates: list[tuple[float, dict]] = []
        for layer, root_p in roots:
            if not root_p.is_dir():
                continue
            for md in root_p.glob("*.md"):
                if md.name == ".index.md":
                    continue
                mt = md.stat().st_mtime
                if mt <= last_check_ts:
                    continue
                candidates.append((mt, {
                    "layer": layer,
                    "path": md.name,
                    "absolute": str(md),
                    "mtime": mt,
                }))
        candidates.sort(key=lambda x: x[0], reverse=True)
        return [hit for _, hit in candidates[:top_k]]

    # ── Management ─────────────────────────────────────────────────────

    def rebuild_index(self) -> tuple[int, int]:
        """Rebuild FTS index from Markdown files."""
        conn = self._fts.connect()
        try:
            return self._entries.rebuild_index(conn)
        finally:
            conn.close()

    def list_files(self) -> list[dict]:
        """List all memory files."""
        conn = self._fts.connect()
        try:
            rows = self._fts.list_files(conn)
            return [
                {
                    "path": r.path,
                    "description": r.description,
                    "entry_count": r.entry_count,
                    "status": r.status,
                    "updated": r.updated,
                }
                for r in rows
            ]
        finally:
            conn.close()

    # ── Index ──────────────────────────────────────────────────────────

    def index_status(self) -> dict:
        """Get index status."""
        from .index import read_index

        state = read_index()
        return {
            "entry_count": len(state.entries),
            "needs_compact": state.needs_compact,
            "last_rebuilt": state.last_rebuilt.isoformat() if state.last_rebuilt else None,
        }

    def reindex(self, from_markdown: bool = True) -> tuple[int, int]:
        """Drop SQLite + tier cache and rebuild from markdown."""
        if not from_markdown:
            raise NotImplementedError("only from_markdown=True is supported in v0.2")
        from . import paths as _paths

        # Drop FTS SQLite db (fts.connect() will recreate schema)
        for db_file in _paths.root().glob("*.db*"):
            db_file.unlink()
        # Drop tier cache
        tiers_dir = _paths.memory_dir() / ".tiers"
        if tiers_dir.exists():
            import shutil

            shutil.rmtree(tiers_dir)
        # Rebuild
        return self.rebuild_index()

    def export(self, target_dir):
        """Copy canonical files (markdown + .index.md + .relations.json) to target_dir.

        Explicitly excludes SQLite, .tiers/, source raw archives, .git/.
        """
        import shutil
        from pathlib import Path as _P  # noqa: N814

        from . import paths as _paths

        target = _P(target_dir)
        target.mkdir(parents=True, exist_ok=True)
        memory_target = target / "memory"
        memory_target.mkdir(exist_ok=True)
        memory_src = _paths.memory_dir()
        for item in memory_src.iterdir():
            if item.name in (".tiers",) or item.name.endswith((".db", ".db-shm", ".db-wal")):
                continue
            if item.is_file():
                shutil.copy2(item, memory_target / item.name)
            elif item.is_dir() and item.name != ".tiers":
                shutil.copytree(item, memory_target / item.name, dirs_exist_ok=True)
        # Also copy .relations.json sidecar if it lives in store root
        relations_json = _paths.root() / ".relations.json"
        if relations_json.exists():
            shutil.copy2(relations_json, memory_target / ".relations.json")

    def fsck(self):
        """Run storage invariant checks; return FsckReport."""
        from ._fsck import run_fsck

        return run_fsck()

    def rebuild_memory_index(self):
        """Rebuild .index.md from memory files."""
        from .index import read_index
        from .store.files import list_memory_files, memory_path, read_file
        from .tiers import generate_abstract, generate_overview

        state = read_index()
        state.entries.clear()

        for f in list_memory_files():
            parsed = read_file(f)
            abstract = generate_abstract("\n".join(e.body for e in parsed.entries[-5:]))
            from pathlib import Path

            rel_path = str(f.relative_to(memory_dir()))
            from .index import IndexEntry

            state.entries.append(
                IndexEntry(
                    title=f.stem.replace("-", " ").replace("_", " ").title(),
                    path=rel_path,
                    l1_summary=abstract or parsed.description,
                )
            )

        from .index import write_index

        write_index(state)
        return len(state.entries)
