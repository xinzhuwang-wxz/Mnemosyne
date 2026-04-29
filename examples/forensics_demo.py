"""Forensics demo — m.history.why and m.history.as_of in action.

Sets up an isolated store under a temp directory, writes a small set of
entries with two deliberate supersede chains, commits each step into git,
then walks the chains via ``m.history.why(query)`` and reconstructs a
historical snapshot via ``m.history.as_of(date)``.

Run:

    .venv/bin/python examples/forensics_demo.py

Nothing in your real ~/.mnemosyne/ is touched.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path


def _commit(m, message: str) -> str:
    """Stage everything in the memory dir and commit. Returns the SHA."""
    return m.git.commit(message, paths=["."])


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="mnemosyne-forensics-"))
    os.environ["MNEMOSYNE_ROOT"] = str(tmp)

    # Import after env var is set so paths.root() picks up the temp dir.
    from mnemosyne import Mnemosyne

    m = Mnemosyne()

    print(f"Store root: {tmp}")
    print()

    # ── 1. Seed: two preferences captured on day 1 ──────────────────
    e_tabs = m.write(
        "user-prefs.md",
        "User prefers tabs over spaces.",
        description="Editor and indentation preferences",
        tags=["editor", "indentation"],
    )
    e_dark = m.write(
        "user-prefs.md",
        "User prefers dark mode UI.",
        tags=["ui", "theme"],
    )
    sha_day1 = _commit(m, "memory: add initial preferences")
    print(f"Day 1 commit: {sha_day1[:10]} — wrote tabs + dark-mode entries")

    # Force git timestamps to be in distinct seconds so as_of can pick day 1
    time.sleep(1.1)

    # ── 2. Day 2: indentation preference reverses ───────────────────
    e_spaces = m.supersede(
        "user-prefs.md",
        e_tabs,
        "User now prefers spaces (team convention adopted).",
        reason="team-style adoption",
    )
    sha_day2 = _commit(m, "memory: supersede tabs preference")
    print(f"Day 2 commit: {sha_day2[:10]} — superseded tabs → spaces")

    time.sleep(1.1)

    # ── 3. Day 3: indentation preference reaffirmed in a 1:1 ────────
    m.supersede(
        "user-prefs.md",
        e_spaces,
        "User prefers spaces — reaffirmed in 1:1 (2026-04-30).",
        reason="confirmed via direct conversation",
        confidence=0.95,
    )
    sha_day3 = _commit(m, "memory: supersede with confirmation")
    print(f"Day 3 commit: {sha_day3[:10]} — chain is now 3 deep")
    print()

    # ── 4. why("spaces") — walk the supersede chain ────────────────
    # Query a word in the *latest* body so FTS5 finds the current entry.
    # why() then walks superseded_by pointers backward to surface the
    # historical versions ("tabs", "spaces", "spaces — reaffirmed").
    print("=" * 60)
    print("m.history.why('spaces')")
    print("=" * 60)
    links = m.history.why("spaces")
    if not links:
        print("(no evidence — empty store?)")
    for i, link in enumerate(links, 1):
        print(f"\n[{i}] matched: {link.matched_entry.body}")
        print(f"    confidence: {link.confidence:.0%}")
        print(f"    original: {link.original_source_entry.body}")
        print(f"    chain ({len(link.evidence_chain)} predecessors):")
        for hop in link.evidence_chain:
            print(f"      • [{hop.timestamp[:19]}] {hop.body[:70]}")

    # ── 5. as_of(day-1 commit's tree) — reconstruct historical state ─
    # Use the day-1 SHA directly via paths -> git ls-tree, but for a
    # date-keyed lookup we'd pass an ISO datetime. Below we ask git for
    # the snapshot at the day-1 commit by using a date that's between
    # day 1 and day 2.
    print()
    print("=" * 60)
    print("m.history.as_of(<between day 1 and day 2>)")
    print("=" * 60)

    # Pull the actual commit timestamps so the demo isn't wall-clock
    # sensitive. We ask git for the day-1 commit's time.
    from mnemosyne.store import git as _git
    from mnemosyne import paths as _paths
    iso_day1 = _git._run(_paths.root(), "show", "-s", "--format=%cI", sha_day1).strip()
    iso_day2 = _git._run(_paths.root(), "show", "-s", "--format=%cI", sha_day2).strip()
    # Pick a moment just after day-1 commit but before day-2 commit.
    print(f"day 1 commit time: {iso_day1}")
    print(f"day 2 commit time: {iso_day2}")

    snap = m.history.as_of(iso_day1)
    print(f"\nSnapshot at {snap.date}:")
    print(f"  sha:      {snap.sha[:10] if snap.sha else None}")
    print(f"  degraded: {snap.degraded}")
    print(f"  files:    {len(snap.files)}")
    for path, body in snap.files.items():
        # Show only the bodies that matter — strip frontmatter for display
        marker = body.find("\n## ")
        snippet = body[marker:marker + 200] if marker >= 0 else body[:200]
        print(f"\n  --- {path} ---")
        print(snippet.strip())

    print()
    print("=" * 60)
    print("Notice: at day-1 the body says 'User prefers tabs'.")
    print("After the day-2 supersede, the current store says 'spaces'.")
    print("history.as_of() recovered the day-1 state from git.")
    print("=" * 60)
    print(f"\nTemp store left at: {tmp} (delete when done)")


if __name__ == "__main__":
    main()
