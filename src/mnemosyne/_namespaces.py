"""Facade namespaces — group new methods by domain.

Flat methods on :class:`Mnemosyne` (write/read/search/supersede) remain
canonical for high-frequency CRUD; namespaces below organize the new
v1.0 capabilities so the facade stays discoverable instead of bloating.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from . import Mnemosyne  # noqa: F401


class ContextNS:
    def __init__(self, m):
        self._m = m

    def bootstrap(self, budget_tokens: int = 2000, **kwargs):
        from . import context as _ctx

        return _ctx.bootstrap(budget_tokens=budget_tokens, **kwargs)

    def expand(self, entry_id: str, tier: str = "L1"):
        from . import context as _ctx

        return _ctx.expand(entry_id, tier=tier)


class HistoryNS:
    def __init__(self, m):
        self._m = m

    def why(self, query: str, *, top_k: int = 3):
        from . import provenance as _prov

        return _prov.why(query, top_k=top_k)

    def as_of(self, date_iso: str, *, allow_degraded: bool = False):
        from . import provenance as _prov

        return _prov.as_of(date_iso, allow_degraded=allow_degraded)

    def provenance(self, entry_id: str, *, max_depth: int = 5):
        from . import provenance as _prov

        return _prov.provenance(entry_id, max_depth=max_depth)


class RelationsNS:
    def __init__(self, m):
        self._m = m

    def add(
        self,
        source_id: str,
        target_id: str,
        *,
        rel_type: str = "related_to",
        reason: str = "",
        resource_uri: str = "",
    ):
        from . import relations as _rel

        return _rel.add_relation(
            source_id, target_id, rel_type=rel_type, reason=reason, resource_uri=resource_uri
        )

    def get(self, memory_id: str, *, direction: str = "both"):
        from . import relations as _rel

        return _rel.get_relations(memory_id, direction=direction)

    def expand(self, memory_id: str, *, depth: int = 2, rel_type: str | None = None):
        from . import relations as _rel

        return _rel.expand(memory_id, depth=depth, rel_type=rel_type)

    def delete(self, source_id: str, target_id: str, *, rel_type: str | None = None):
        from . import relations as _rel

        return _rel.delete_relation(source_id, target_id, rel_type=rel_type)


class SourcesNS:
    """Facade for the source ecosystem — register / start / stop / inspect."""

    def __init__(self, m):
        self._m = m
        self._daemon = None

    def _ensure(self):
        if self._daemon is None:
            from .sources.daemon import Daemon
            from .sources.sink import MnemosyneSink

            self._daemon = Daemon(sink=MnemosyneSink(self._m))
        return self._daemon

    def register(self, source) -> None:
        self._ensure().register(source)

    def start(self) -> None:
        self._ensure().start_all()

    def stop(self) -> None:
        if self._daemon is not None:
            self._daemon.stop_all()

    def health(self) -> dict:
        if self._daemon is None:
            return {}
        return self._daemon.health()

    def list(self) -> list[str]:
        if self._daemon is None:
            return []
        return list(self._daemon._sources.keys())


class GitNS:
    def __init__(self, m):
        self._m = m
        self._root = None

    def _r(self):
        if self._root is None:
            from . import paths

            self._root = paths.root()
        return self._root

    def init(self) -> None:
        """Initialize a git repo at the store root if not already."""
        from .store import git as _g

        _g.init(self._r())

    def commit(self, message: str, *, paths: list[str] | None = None):
        from .store import git as _g

        return _g.commit(self._r(), message, paths=paths)

    def diff(self):
        from .store import git as _g

        return _g.diff(self._r())

    def log(self, *, path: str | None = None, limit: int = 20):
        from .store import git as _g

        return _g.log(self._r(), path=path, limit=limit)

    def is_available(self) -> bool:
        from .store import git as _g

        return _g.is_available(self._r())
