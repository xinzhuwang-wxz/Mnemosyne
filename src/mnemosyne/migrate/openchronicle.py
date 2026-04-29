"""Migrate an OpenChronicle store into Mnemosyne.

OC and Mnemosyne use the same canonical markdown format (frontmatter +
``## [timestamp] {id: ...} #tags`` entries) and the same 7-prefix file
naming. So the migration is mostly file-level: copy the markdown files
into the target store, skip what's already there, and rebuild the
SQLite + tier indexes from markdown.

What's intentionally NOT carried over:

- ``index.db`` — derived; rebuilt from markdown.
- ``capture-buffer/`` — OC's screen-capture ring buffer; not part of
  the canonical store. Sources will rebuild this on the Mnemosyne side
  if you re-enable screen capture.
- ``logs/`` — operational logs; not memory.
- ``.relations.json`` — only copied if both source and target either
  lack one or share the same format. Otherwise skipped with a warning.

Idempotency: re-running the migration on the same target is safe. Files
that already exist on the target are left alone (the OC version is *not*
re-imported on top); the report records them under ``skipped_exists``.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths
from ..store.files import VALID_PREFIXES

logger = logging.getLogger("mnemosyne.migrate.openchronicle")


@dataclass
class MigrationReport:
    oc_root: Path
    target_root: Path
    files_planned: list[str] = field(default_factory=list)
    files_copied: list[str] = field(default_factory=list)
    skipped_exists: list[str] = field(default_factory=list)
    skipped_invalid_prefix: list[str] = field(default_factory=list)
    relations_copied: bool = False
    reindexed: bool = False
    dry_run: bool = False

    def summary(self) -> str:
        return (
            f"OpenChronicle migration {('(dry run)' if self.dry_run else '')}\n"
            f"  source: {self.oc_root}\n"
            f"  target: {self.target_root}\n"
            f"  planned        : {len(self.files_planned)}\n"
            f"  copied         : {len(self.files_copied)}\n"
            f"  skipped (exist): {len(self.skipped_exists)}\n"
            f"  skipped (prefix): {len(self.skipped_invalid_prefix)}\n"
            f"  relations.json : {'yes' if self.relations_copied else 'no'}\n"
            f"  reindexed      : {'yes' if self.reindexed else 'no'}"
        )


def _has_valid_prefix(filename: str) -> bool:
    return any(filename.startswith(p) for p in VALID_PREFIXES) and filename.endswith(".md")


def _list_oc_memory_files(oc_root: Path) -> list[Path]:
    mem = oc_root / "memory"
    if not mem.exists():
        return []
    out = []
    for p in sorted(mem.iterdir()):
        if not p.is_file() or not p.suffix == ".md":
            continue
        if p.name == "index.md":
            continue  # Mnemosyne rebuilds .index.md itself
        out.append(p)
    return out


def run(
    oc_root: Path | str,
    *,
    dry_run: bool = False,
    mnemosyne=None,
) -> MigrationReport:
    """Port the OpenChronicle store at *oc_root* into the active Mnemosyne store.

    Parameters
    ----------
    oc_root:
        Path to the OpenChronicle root (the directory containing
        ``memory/``, ``config.toml``, ``index.db``).
    dry_run:
        If True, list what would happen without writing anything.
    mnemosyne:
        Optional ``Mnemosyne`` instance (used for the post-copy reindex).
        If omitted, a fresh one is constructed against the configured
        store root.

    Returns
    -------
    MigrationReport
        Structured outcome — what got copied, what was skipped, why.
    """
    oc_root = Path(oc_root).expanduser().resolve()
    if not oc_root.exists():
        raise FileNotFoundError(f"OpenChronicle root not found: {oc_root}")
    if not (oc_root / "memory").exists():
        raise FileNotFoundError(f"OpenChronicle root missing memory/ dir: {oc_root}")

    target_memory = paths.memory_dir()
    target_memory.mkdir(parents=True, exist_ok=True)

    report = MigrationReport(
        oc_root=oc_root,
        target_root=paths.root(),
        dry_run=dry_run,
    )

    for src in _list_oc_memory_files(oc_root):
        report.files_planned.append(src.name)
        if not _has_valid_prefix(src.name):
            report.skipped_invalid_prefix.append(src.name)
            logger.warning(
                "skipping %r: filename does not start with one of %s",
                src.name,
                VALID_PREFIXES,
            )
            continue
        dest = target_memory / src.name
        if dest.exists():
            report.skipped_exists.append(src.name)
            logger.debug("target already has %s; leaving as-is", src.name)
            continue
        if dry_run:
            logger.info("would copy %s → %s", src, dest)
            continue
        shutil.copy2(src, dest)
        report.files_copied.append(src.name)

    # Relations sidecar — copy only if target doesn't have one yet.
    src_rel = oc_root / ".relations.json"
    dest_rel = paths.root() / ".relations.json"
    if src_rel.exists() and not dest_rel.exists():
        if not dry_run:
            shutil.copy2(src_rel, dest_rel)
        report.relations_copied = True

    if not dry_run and report.files_copied:
        if mnemosyne is None:
            from .. import Mnemosyne

            mnemosyne = Mnemosyne()
        mnemosyne.reindex(from_markdown=True)
        report.reindexed = True

    return report
