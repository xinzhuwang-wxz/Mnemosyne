"""Chat extraction demo — turn a conversation transcript into memories.

Walks through:

1. A short fake conversation (OpenAI-format messages).
2. Calling ``mnemosyne.extractor.extract(...)`` against it.
3. Persisting the results via ``m.write(...)``.
4. Confirming the extracted entries are searchable.

Falls back gracefully when no LLM is configured: prints what *would* have
been extracted and skips the persist step. So this script runs even on
a fully zero-config install.

Run:

    .venv/bin/python examples/chat_extraction.py
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Synthetic transcript covering two extraction-worthy facts and one
# non-extractable side-comment (a routine acknowledgement).
TRANSCRIPT = [
    {
        "role": "user",
        "content": (
            "Quick decision: I want to migrate from MySQL to Postgres. "
            "JSONB indexing is what tipped it for me."
        ),
    },
    {
        "role": "assistant",
        "content": "Got it — I'll plan the migration around the JSONB use case.",
    },
    {
        "role": "user",
        "content": (
            "Also: I prefer concise responses going forward. "
            "Skip the preamble, get to the point."
        ),
    },
    {"role": "assistant", "content": "Acknowledged."},
]


def _pretty_results(results) -> None:
    if not results:
        print("  (extractor returned [] — likely no LLM configured)")
        print("  Configure [models.default] in ~/.mnemosyne/config.toml")
        print("  with a real model + api key to see real extractions.")
        return
    for r in results:
        print(
            f"  [{r.action:6}] {r.path:30} (conf={r.confidence:.2f}) "
            f"{r.content[:80]}"
        )
        if r.tags:
            print(f"          tags: {r.tags}")
        if r.reason:
            print(f"          reason: {r.reason[:80]}")


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="mnemosyne-chat-"))
    os.environ["MNEMOSYNE_ROOT"] = str(tmp)

    from mnemosyne import Mnemosyne
    from mnemosyne.extractor import extract

    m = Mnemosyne()
    print(f"Store root: {tmp}\n")

    print("─" * 60)
    print("Transcript")
    print("─" * 60)
    for msg in TRANSCRIPT:
        print(f"  {msg['role']:9}: {msg['content']}")

    print("\n" + "─" * 60)
    print("Running extractor")
    print("─" * 60)
    results = extract(TRANSCRIPT)
    _pretty_results(results)

    if not results:
        print(f"\nDone. Temp store left at: {tmp}")
        return

    # ── Persist what the extractor produced ───────────────────────────
    print("\n" + "─" * 60)
    print("Persisting results")
    print("─" * 60)
    persisted = 0
    for r in results:
        if r.action == "skip":
            continue
        try:
            m.write(
                r.path,
                r.content,
                tags=r.tags or None,
                source="chat_extraction",
                confidence=r.confidence,
                description=f"Extracted from chat ({r.category})",
            )
            persisted += 1
        except Exception as exc:
            print(f"  ! could not persist {r.path}: {exc}")
    print(f"  → {persisted} entries persisted")

    print("\n" + "─" * 60)
    print("m.search('Postgres') after extraction")
    print("─" * 60)
    for r in m.search("Postgres"):
        print(f"  [{r['source']}] {r['path']}: {r['content'][:80]}")

    print(f"\nDone. Temp store left at: {tmp}")


if __name__ == "__main__":
    main()
