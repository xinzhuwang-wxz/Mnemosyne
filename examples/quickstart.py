"""Mnemosyne quickstart — zero to a working search result in 60 seconds.

Sets up an isolated tmp store, writes three entries, runs through the
flat-method API and the namespace API, and prints what each produced.

Run:

    .venv/bin/python examples/quickstart.py

Nothing in your real ~/.mnemosyne/ is touched.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="mnemosyne-quickstart-"))
    os.environ["MNEMOSYNE_ROOT"] = str(tmp)

    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    print(f"Store root: {tmp}\n")

    # ── 1. Write three entries ────────────────────────────────────────
    print("─" * 60)
    print("1. Writing three entries")
    print("─" * 60)

    e_prefs = m.write(
        "user-preferences.md",
        "User prefers tabs in TypeScript, spaces in Python.",
        description="User editor preferences",
        tags=["editor", "indentation"],
    )
    print(f"  → {e_prefs}  user-preferences.md")

    e_proj = m.write(
        "project-database.md",
        "Switching to Postgres for JSONB indexing — decision made 2026-04-30.",
        description="Database architecture decisions",
        tags=["adr", "infra"],
    )
    print(f"  → {e_proj}  project-database.md")

    m.write(
        "tool-cursor.md",
        "Cursor's MCP support uses .cursor/mcp.json per project.",
        description="Notes about Cursor",
        tags=["ide", "mcp"],
    )

    # ── 2. Search ─────────────────────────────────────────────────────
    print("\n" + "─" * 60)
    print("2. Search — default strategy is the agentic auto router")
    print("─" * 60)
    for r in m.search("Postgres"):
        print(f"  [{r['source']}] {r['path']}: {r['content'][:60]}...")

    # ── 3. Token-budgeted bootstrap (the agent's system message) ──────
    print("\n" + "─" * 60)
    print("3. m.context.bootstrap(budget_tokens=500) — agent system message")
    print("─" * 60)
    prompt = m.context.bootstrap(budget_tokens=500)
    print(prompt[:600])
    print(f"\n[total length: {len(prompt)} chars]")

    # ── 4. Provenance — m.history.why ─────────────────────────────────
    print("\n" + "─" * 60)
    print("4. m.history.why('Postgres') — evidence chain")
    print("─" * 60)
    for link in m.history.why("Postgres"):
        print(f"  matched: {link.matched_entry.body[:80]}")
        print(f"  source : {link.matched_entry.source}")
        print(f"  conf   : {link.confidence:.2f}")

    # ── 5. Supersede preserves history ────────────────────────────────
    print("\n" + "─" * 60)
    print("5. Supersede — old body strikethrough, new takes over")
    print("─" * 60)
    e_new = m.supersede(
        "user-preferences.md",
        e_prefs,
        "User prefers spaces everywhere — tabs decision reversed.",
        reason="team convention adopted",
    )
    print(f"  → new entry: {e_new}")
    tree = m.history.provenance(e_new)
    print(f"  provenance: {len(tree.supersedes_chain)} predecessors")
    for hop in tree.supersedes_chain:
        print(f"    • [{hop.timestamp[:10]}] {hop.body[:60]}")

    # ── 6. Storage invariants ─────────────────────────────────────────
    print("\n" + "─" * 60)
    print("6. m.fsck() — five canonical-vs-derived invariants")
    print("─" * 60)
    report = m.fsck()
    if hasattr(report, "ok"):
        print(f"  ok = {report.ok}")
    else:
        print(f"  {report}")

    print(f"\nDone. Temp store left at: {tmp}")
    print("Delete with: rm -rf", tmp)


if __name__ == "__main__":
    main()
