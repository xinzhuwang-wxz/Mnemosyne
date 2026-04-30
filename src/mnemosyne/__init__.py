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

__version__ = "2.0.0rc1"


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

        # v2 auto-migration (idempotent; cheap stat if already done)
        try:
            from .migrate import v2_layered as _v2_migrate
            _v2_migrate.run_if_needed()
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("mnemosyne").warning("v2 migration deferred: %s", exc)

        # v2 layer directories must exist before remember() / session() runs.
        try:
            from . import layers as _v2_layers, slug as _v2_slug
            _v2_layers.ensure_layer_dirs(slug=_v2_slug.project_slug())
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("mnemosyne").warning("v2 layer init deferred: %s", exc)

        # v2 scheduler: register default tasks + best-effort tick.
        # tick() is cheap when nothing is due (one stat per task); when due,
        # tasks run synchronously in caller's thread. v2.0-beta keeps
        # `_invoke_beta_llm` as a no-op stub so dream's "synchronous in
        # __init__" cost is zero today; v2.0-integrations will wire real
        # litellm AND move the tick to a daemon thread.
        # Set MNEMOSYNE_SCHEDULER_INLINE=0 to skip the tick.
        try:
            import os as _os
            if _os.environ.get("MNEMOSYNE_SCHEDULER_INLINE", "1") != "0":
                from . import scheduler as _v2_scheduler
                _v2_scheduler.register_defaults()
                _v2_scheduler.tick()
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("mnemosyne").warning("v2 scheduler tick deferred: %s", exc)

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

    # ── Remember (v2 fast-path write) ──────────────────────────────────

    def remember(self, content: str, *, layer: str = "auto",
                 tags: list[str] | None = None,
                 confidence: float = 1.0) -> str | None:
        """Fast-path memory write. Skips alpha distillation; passes through gates.

        layer="auto" heuristic: phrases starting with first-person preference
        verbs ("我习惯/我喜欢/我用/不要" etc., or English equivalents) -> user;
        otherwise -> project (current cwd's slug).

        Filename rules (driven by v1 `validate_prefix`):
          layer="project"  -> `topic-remembered.md`  (under projects/<slug>/memory/,
                              indexed via existing FTS pipeline)
          layer="user"     -> `user-remembered.md`   (under user/, NOT FTS-indexed
                              in Plan A; user-layer FTS extension is v2.0-alpha)

        Returns the entry id on success, None if any gate blocked the write.
        """
        from . import events as _events, permissions as _perm, secrets as _secrets, slug as _slug

        actual_layer = layer
        if layer == "auto":
            actual_layer = self._auto_layer_for(content)

        if actual_layer == "user":
            target_name = "user-remembered.md"
            slug_for = None
        elif actual_layer == "project":
            target_name = "topic-remembered.md"
            slug_for = _slug.project_slug()
        else:
            _events.emit("remember_unsupported_layer", layer=actual_layer)
            return None

        # Gate 1: permissions
        d = _perm.allow_write(actual_layer, target_name, "remember", slug=slug_for)
        if not d.allowed:
            _events.emit("remember_permission_blocked", layer=actual_layer, reason=d.reason)
            return None

        # Gate 2: secrets
        if self.config.secrets.enabled:
            matches = _secrets.scan(content)
            if matches:
                _events.emit("remember_secret_blocked",
                            layer=actual_layer, rule_id=matches[0].rule_id)
                return None

        # Gate 3: confidence — remember is always 1.0; trivially passes.
        # (Kept for symmetry with alpha/beta plans.)

        # -- Project layer: route through v1 entries pipeline -> free FTS --
        if actual_layer == "project":
            from .store import entries as _entries, fts as _fts, files as _files

            target_path = _files.memory_path(target_name)  # uses redirected memory_dir()
            conn = _fts.connect()
            try:
                if not target_path.exists():
                    _entries.create_file(
                        conn,
                        name=target_name,
                        description="Remembered notes (mnemosyne.remember fast path)",
                        tags=tags or [],
                    )
                eid = _entries.append_entry(
                    conn,
                    name=target_name,
                    content=content,
                    tags=tags or [],
                    source="remember",
                    confidence=confidence,
                    soft_limit_tokens=self.config.store.soft_limit_tokens,
                )
            finally:
                conn.close()
            _events.emit("remember_committed",
                        layer="project", entry_id=eid, slug=slug_for or "")
            return eid

        # -- User layer: inline write (lives outside paths.memory_dir, so
        #    can't go through entries.append_entry). NOT FTS-indexed in Plan A. --
        from . import layers as _layers
        from .store import files as _files, entries as _entries
        from datetime import datetime, timezone
        import frontmatter as _fm

        target_path = _layers.user_dir() / target_name
        target_path.parent.mkdir(parents=True, exist_ok=True)

        if not target_path.exists():
            fm = _files.default_frontmatter(
                description="Remembered user-level notes (mnemosyne.remember fast path)",
                tags=tags or [],
            )
            _files.write_file(target_path, fm, body="")

        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M")
        eid = _entries.make_id(ts)
        heading = _files.render_heading(
            timestamp=ts, entry_id=eid,
            tags=tags or [], source="remember", confidence=confidence,
        )
        post = _fm.load(target_path)
        body = content.strip()
        new_block = f"\n\n{heading}\n{body}\n" if post.content.strip() else f"{heading}\n{body}\n"
        post.content = (post.content.rstrip() + new_block) if post.content else new_block
        post.metadata["entry_count"] = int(post.metadata.get("entry_count", 0)) + 1
        post.metadata["updated"] = _files.today()
        _files.atomic_write_text(target_path, _fm.dumps(post) + "\n")

        _events.emit("remember_committed",
                    layer="user", entry_id=eid, slug="",
                    fts_indexed=False)  # signal Plan A scope
        return eid

    # ── Session context manager (v2) ───────────────────────────────────

    def session(
        self,
        session_id: str,
        *,
        agent_id: str | None = None,
        host: str | None = None,
        total_tokens: int = 2000,
    ) -> "_SessionCtx":
        """Return a context manager that manages a session lifecycle.

        Usage::

            with m.session(session_id="abc", agent_id="my-agent") as s:
                prompt = s.bootstrap()
                s.observe_turn(content="user said hello\\n")
                s.remember("prefer dark mode", layer="user")
        """
        return _SessionCtx(
            outer=self,
            session_id=session_id,
            agent_id=agent_id,
            host=host,
            total_tokens=total_tokens,
        )

    @staticmethod
    def _auto_layer_for(content: str) -> str:
        """Layer heuristic for layer='auto'. Project-default; user when first-
        person preference markers present."""
        import re
        markers = [
            r"^我(?:喜欢|习惯|用|不用|偏好|讨厌)",
            r"^I (?:prefer|like|always|never)\b",
            r"^(?:Don'?t|Never|Stop)\s",
            r"^不要",
        ]
        for m in markers:
            if re.search(m, content.strip(), re.IGNORECASE | re.MULTILINE):
                return "user"
        return "project"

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


class _SessionCtx:
    """Context manager returned by :meth:`Mnemosyne.session`.

    Not intended for direct construction; use ``m.session(...)``.
    """

    def __init__(
        self,
        outer: "Mnemosyne",
        session_id: str,
        agent_id: str | None,
        host: str | None,
        total_tokens: int,
    ) -> None:
        self._outer = outer
        self._sid = session_id
        self._agent_id = agent_id
        self._host = host
        self._total_tokens = total_tokens
        self._sess = None  # set in __enter__

    def __enter__(self) -> "_SessionCtx":
        import time as _t
        from . import session as session_mod, alpha as _alpha

        self._sess = session_mod.start_session(
            session_id=self._sid,
            agent_id=self._agent_id,
            host=self._host,
        )
        self._alpha_state = _alpha._AlphaState()
        self._alpha_state.last_distill_ts = _t.time()
        return self

    def bootstrap(self, total_tokens: int | None = None) -> str:
        """Render and return the memory bootstrap prompt for the session.

        Parameters
        ----------
        total_tokens:
            Override the total token budget for this bootstrap call.
            Defaults to the value set on :meth:`Mnemosyne.session`.
        """
        from . import renderer, slug as slug_mod

        project_slug = self._sess.project_slug if self._sess else slug_mod.project_slug()
        return renderer.bootstrap(
            total_tokens=total_tokens if total_tokens is not None else self._total_tokens,
            project_slug=project_slug,
        )

    def observe_turn(self, content: str, **_kwargs) -> None:
        """Append to session notes; check threshold; dispatch α if hit.

        v2.0-alpha behavior: append + threshold check + fire-and-forget α
        dispatch. observe_turn returns immediately; α runs in a daemon thread
        tracked by `_alpha_state.in_flight_threads`.
        """
        self._sess.append_note(content)

        import time as _t
        from . import alpha as _alpha

        self._alpha_state.turns_since_distill += 1

        try:
            notes_size = self._sess.notes_path.stat().st_size
        except OSError:
            notes_size = 0

        hooks_cfg = self._outer.config.hooks
        if _alpha.should_distill(
            state=self._alpha_state,
            notes_size=notes_size,
            bytes_threshold=hooks_cfg.session_threshold_bytes,
            turns_threshold=hooks_cfg.session_threshold_turns,
            minutes_threshold=hooks_cfg.session_threshold_minutes,
        ):
            self._alpha_state.turns_since_distill = 0
            self._alpha_state.last_distill_ts = _t.time()

            ctx = type("Ctx", (), {})()
            ctx.session = self._sess
            ctx.slug = self._sess.project_slug
            ctx.alpha_config = self._outer.config.alpha
            _alpha.dispatch_async(
                state=self._alpha_state,
                ctx=ctx,
                distill_fn=_alpha.distill_sync,
            )

    def remember(
        self,
        content: str,
        *,
        layer: str = "auto",
        tags: list[str] | None = None,
        confidence: float = 1.0,
    ) -> str | None:
        """Delegate to the outer Mnemosyne.remember and record the explicit write."""
        eid = self._outer.remember(content, layer=layer, tags=tags, confidence=confidence)
        if eid is not None and self._sess is not None:
            self._sess.record_explicit_write(
                target_path=f"{layer}/remembered.md",
                uuid=eid,
            )
        return eid

    def __exit__(self, exc_type, exc, tb):
        from . import session as session_mod, alpha as _alpha

        # Force a final α dispatch (regardless of thresholds) — captures any tail
        # content not yet distilled. Then drain in-flight before end_session.
        if self._sess is not None:
            ctx = type("Ctx", (), {})()
            ctx.session = self._sess
            ctx.slug = self._sess.project_slug
            ctx.alpha_config = self._outer.config.alpha
            _alpha.dispatch_async(
                state=self._alpha_state,
                ctx=ctx,
                distill_fn=_alpha.distill_sync,  # explicit so monkeypatch works
            )
            _alpha.drain(self._alpha_state, timeout=60.0)
            session_mod.end_session(self._sid)
        return False
