"""Log-tail source demo — feed agent log lines into Mnemosyne memory.

Spawns an isolated Mnemosyne store under a tmp dir, registers a
``LogTailSource`` against it, writes a few lines to the log, and shows
that they surface as searchable + provenance-traceable entries.

Run:

    .venv/bin/python examples/log_tail_source_demo.py

Nothing in your real ~/.mnemosyne/ is touched.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="mnemosyne-log-tail-"))
    os.environ["MNEMOSYNE_ROOT"] = str(tmp)

    from mnemosyne import Mnemosyne
    from mnemosyne.sources.demo_log import LogTailSource

    m = Mnemosyne()
    print(f"Store root: {tmp}")

    log_path = tmp / "agent.log"
    log_path.write_text("")

    src = LogTailSource(log_path, name="agent_log", poll_interval=0.05)
    m.sources.register(src)
    m.sources.start()
    assert m.sources._daemon.wait_until_healthy(src.name, timeout=2.0)
    print(f"Source healthy: {m.sources.health()[src.name]['state']}")

    # Simulate an agent emitting structured log lines.
    lines = [
        "decision: switching from MySQL to Postgres for JSONB support",
        "action: scaffolded ./db/migrations/0001_init.sql",
        "blocker: unable to reach feature-flag service; retrying in 60s",
    ]
    print("\nWriting log lines...")
    for line in lines:
        print(f"  → {line}")
        with log_path.open("a") as fh:
            fh.write(line + "\n")
        time.sleep(0.1)

    # Wait for the tail to flush
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if src.health()["lines_emitted"] >= len(lines):
            break
        time.sleep(0.05)

    print(f"\nLines emitted by source: {src.health()['lines_emitted']}")

    # Show the entries that landed.
    print("\nm.search('Postgres'):")
    for r in m.search("Postgres"):
        print(f"  [{r['source']}] {r['path']}: {r['content'][:80]}")

    # And the provenance trail.
    print("\nm.history.why('Postgres'):")
    for link in m.history.why("Postgres"):
        print(
            f"  matched={link.matched_entry.body[:60]!r} "
            f"source={link.matched_entry.source} "
            f"confidence={link.confidence:.2f}"
        )

    m.sources.stop()
    print(f"\nTemp store left at: {tmp} (delete when done)")


if __name__ == "__main__":
    main()
