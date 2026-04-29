"""Eval harness fixtures."""

import json
import os
from pathlib import Path

import pytest

FIXTURE_DIR = Path(__file__).parent / "fixtures"
QUERIES_PATH = Path(__file__).parent / "queries" / "queries.jsonl"


@pytest.fixture(scope="session")
def eval_store(tmp_path_factory):
    """Provision a Mnemosyne store seeded with the eval corpus."""
    store_dir = tmp_path_factory.mktemp("eval_store")
    os.environ["MNEMOSYNE_ROOT"] = str(store_dir)
    from mnemosyne import Mnemosyne
    from mnemosyne.paths import memory_dir

    m = Mnemosyne()
    md = memory_dir()
    md.mkdir(parents=True, exist_ok=True)

    seed_text = (FIXTURE_DIR / "seed_memories.md").read_text()

    current_file: str | None = None
    current_lines: list[str] = []

    def _flush():
        nonlocal current_file, current_lines
        if current_file and current_lines:
            (md / current_file).write_text("\n".join(current_lines))
        current_file = None
        current_lines = []

    for line in seed_text.splitlines():
        if line.startswith("=== FILE:") and line.endswith("==="):
            _flush()
            current_file = line[len("=== FILE:") : -3].strip()
        elif current_file is not None:
            current_lines.append(line)
    _flush()

    # Rebuild FTS index from the freshly-written markdown
    m.rebuild_index()

    rel_path = FIXTURE_DIR / "seed_relations.json"
    if rel_path.exists():
        from mnemosyne import relations as _rel

        for rel in json.loads(rel_path.read_text()):
            try:
                _rel.add_relation(
                    rel["source_id"],
                    rel["target_id"],
                    rel_type=rel.get("rel_type", "related_to"),
                    reason=rel.get("reason", ""),
                )
            except Exception:
                pass

    return m


@pytest.fixture(scope="session")
def eval_queries():
    queries = []
    for line in QUERIES_PATH.read_text().splitlines():
        if line.strip():
            queries.append(json.loads(line))
    return queries
