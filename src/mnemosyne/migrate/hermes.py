"""Migrate a Hermes Agent memory store into Mnemosyne.

Hermes stores memory as two markdown files under ``~/.hermes/memories/``:

- ``USER.md`` — a single paragraph of user-profile prose.
- ``MEMORY.md`` — a list of facts separated by the ``§`` line marker.

Some MEMORY.md entries are tagged with an inline ``[oc: <path>]`` hint
that names the OC/Mnemosyne file the fact belonged to. We honor those
when they map to a valid 7-prefix path; otherwise we apply a heuristic
remap (matching the OC migrator's spirit).

Idempotency: re-running the migration adds entries on top — Hermes has
no native id, so we content-fingerprint each entry and skip if a
matching entry already exists in the target file.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths
from ..store.files import VALID_PREFIXES

logger = logging.getLogger("mnemosyne.migrate.hermes")

# ── Patterns ─────────────────────────────────────────────────────────

_HINT_RE = re.compile(r"\[oc:\s*([a-z\-]+\.md)\]", re.IGNORECASE)
_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


@dataclass
class HermesMigrationReport:
    hermes_root: Path
    target_root: Path
    user_md_imported: bool = False
    memory_facts_planned: int = 0
    memory_facts_written: int = 0
    memory_facts_skipped_dup: int = 0
    routed_to: dict[str, int] = field(default_factory=dict)
    dry_run: bool = False

    def summary(self) -> str:
        return (
            f"Hermes migration {('(dry run)' if self.dry_run else '')}\n"
            f"  source: {self.hermes_root}\n"
            f"  target: {self.target_root}\n"
            f"  USER.md imported : {'yes' if self.user_md_imported else 'no'}\n"
            f"  MEMORY.md planned: {self.memory_facts_planned}\n"
            f"  MEMORY.md written: {self.memory_facts_written}\n"
            f"  MEMORY.md skipped: {self.memory_facts_skipped_dup} (dup)\n"
            f"  routing breakdown:\n"
            + "\n".join(f"    {k}: {v}" for k, v in sorted(self.routed_to.items()))
        )


# ── Heuristic 7-prefix remap ─────────────────────────────────────────


def remap_prefix(text: str, *, hint_path: str | None = None) -> str:
    """Pick a 7-prefix target file for a Hermes fact.

    Resolution order:

    1. ``[oc: <path>]`` hint — used as-is if it satisfies 7-prefix.
    2. Date pattern (YYYY-MM-DD) → ``event-YYYY-MM-DD.md``.
    3. Keyword heuristics on the first 100 chars.
    4. Fallback: ``topic-misc.md``.
    """
    if hint_path:
        if any(hint_path.startswith(p) for p in VALID_PREFIXES) and hint_path.endswith(".md"):
            return hint_path

    # Date → event rollup
    m = _DATE_RE.search(text)
    if m:
        return f"event-{m.group(0)}.md"

    head = text[:100].lower()

    # Org-shaped — check first; a "team" / "company" mention dominates.
    if re.search(r"\b(team|company|inc\.|llc|ltd|corp|university|labs?)\b", head):
        return "org-misc.md"

    # Tool-shaped
    tool_kws = ("cli ", "command ", "binary ", "script ", "agent ", "config ")
    if any(k in head for k in tool_kws):
        # Try to extract a tool name via the first capitalized word.
        cap = re.search(r"\b[A-Z][a-zA-Z0-9]+\b", text[:200])
        if cap:
            return f"tool-{_slugify(cap.group(0))}.md"
        return "tool-misc.md"

    # Project-shaped
    proj_kws = ("project ", "repo ", "codebase ", "library ", "framework ")
    if any(k in head for k in proj_kws):
        return "project-misc.md"

    # Person-shaped: a single capitalized proper noun in the first 60 chars
    if re.search(r"^\s*[A-Z][a-zA-Z]{2,}\b", text):
        cap = re.search(r"\b[A-Z][a-zA-Z]+\b", text[:60])
        if cap and cap.group(0).lower() not in {"user", "the", "this", "that", "team"}:
            return f"person-{_slugify(cap.group(0))}.md"

    # Preference-shaped → user
    if "prefer" in head or "user " in head:
        return "user-preferences.md"

    # Default
    return "topic-misc.md"


def _slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", s.lower()).strip("-") or "misc"


# ── Parsing ──────────────────────────────────────────────────────────


def _read_user_md(hermes_root: Path) -> str | None:
    p = hermes_root / "memories" / "USER.md"
    if not p.exists():
        return None
    text = p.read_text(encoding="utf-8").strip()
    return text or None


def _read_memory_facts(hermes_root: Path) -> list[tuple[str, str | None]]:
    """Return a list of (text, hint_path_or_None) per MEMORY.md fact."""
    p = hermes_root / "memories" / "MEMORY.md"
    if not p.exists():
        return []
    text = p.read_text(encoding="utf-8")
    raw_chunks = [c.strip() for c in text.split("§") if c.strip()]
    facts: list[tuple[str, str | None]] = []
    for chunk in raw_chunks:
        m = _HINT_RE.search(chunk)
        hint = m.group(1) if m else None
        if m:
            chunk = _HINT_RE.sub("", chunk).strip()
        facts.append((chunk, hint))
    return facts


def _content_fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# ── Existing-entry check ─────────────────────────────────────────────


def _existing_bodies(mnemosyne, path: str) -> set[str]:
    try:
        result = mnemosyne.read(path, tail_n=0)
    except Exception:
        return set()
    if "error" in result:
        return set()
    return {e.get("body", "").strip() for e in result.get("entries", [])}


# ── Public API ───────────────────────────────────────────────────────


def run(
    hermes_root: Path | str,
    *,
    dry_run: bool = False,
    mnemosyne=None,
) -> HermesMigrationReport:
    """Port a Hermes memory store at *hermes_root* into Mnemosyne.

    Parameters
    ----------
    hermes_root:
        Path to the Hermes root (containing ``memories/USER.md`` and
        ``memories/MEMORY.md``).
    dry_run:
        If True, plan only.
    mnemosyne:
        Optional Mnemosyne instance.
    """
    hermes_root = Path(hermes_root).expanduser().resolve()
    if not hermes_root.exists():
        raise FileNotFoundError(f"Hermes root not found: {hermes_root}")
    if not (hermes_root / "memories").exists():
        raise FileNotFoundError(f"Hermes root missing memories/ dir: {hermes_root}")

    if mnemosyne is None:
        from .. import Mnemosyne

        mnemosyne = Mnemosyne()

    report = HermesMigrationReport(
        hermes_root=hermes_root,
        target_root=paths.root(),
        dry_run=dry_run,
    )

    # ── USER.md → user-profile.md ────────────────────────────────────
    user_text = _read_user_md(hermes_root)
    if user_text:
        existing = _existing_bodies(mnemosyne, "user-profile.md")
        fingerprint = _content_fingerprint(user_text)
        already = any(fingerprint in body or user_text.strip() == body.strip() for body in existing)
        if not already:
            if not dry_run:
                mnemosyne.write(
                    "user-profile.md",
                    user_text,
                    description="User profile (migrated from Hermes USER.md)",
                    source="hermes",
                    confidence=0.9,
                )
            report.user_md_imported = True
            report.routed_to["user-profile.md"] = report.routed_to.get("user-profile.md", 0) + 1

    # ── MEMORY.md → routed entries ───────────────────────────────────
    facts = _read_memory_facts(hermes_root)
    report.memory_facts_planned = len(facts)

    # Cache existing-body sets per target path so we don't re-read every time.
    seen_bodies: dict[str, set[str]] = {}

    for text, hint in facts:
        target = remap_prefix(text, hint_path=hint)
        if target not in seen_bodies:
            seen_bodies[target] = _existing_bodies(mnemosyne, target)

        if any(text.strip() == body.strip() for body in seen_bodies[target]):
            report.memory_facts_skipped_dup += 1
            continue

        if not dry_run:
            try:
                mnemosyne.write(
                    target,
                    text,
                    description=f"Migrated from Hermes MEMORY.md ({_kind_for(target)})",
                    source="hermes",
                    confidence=0.7,
                )
                seen_bodies[target].add(text.strip())
            except Exception as exc:
                logger.warning("could not write %s: %s", target, exc)
                continue

        report.memory_facts_written += 1
        report.routed_to[target] = report.routed_to.get(target, 0) + 1

    return report


def _kind_for(path: str) -> str:
    for p in VALID_PREFIXES:
        if path.startswith(p):
            return p.rstrip("-")
    return "topic"
