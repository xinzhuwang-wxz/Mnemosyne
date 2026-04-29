"""Tests for sources/demo_log.py — LogTailSource E2E proof.

Validates the full stack: log file → LogTailSource → MnemosyneSink →
Mnemosyne entry → searchable + traceable via ``m.history.why``.
"""

from __future__ import annotations

import time
from pathlib import Path

from mnemosyne.sources.demo_log import LogTailSource


def _wait_for(predicate, *, timeout=5.0, interval=0.05):
    """Poll *predicate* until True or *timeout*. Generous default is
    intentional — multi-threaded SQLite under pytest contention can
    take longer to settle than tight asserts assume."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def test_log_tail_emits_observation_for_new_line(tmp_path, tmp_mnemo):
    log = tmp_path / "agent.log"
    log.write_text("")
    src = LogTailSource(log, poll_interval=0.05)
    tmp_mnemo.sources.register(src)
    tmp_mnemo.sources.start()
    assert tmp_mnemo.sources._daemon.wait_until_healthy(src.name, timeout=5.0)

    with log.open("a") as fh:
        fh.write("agent started: planning task X\n")

    assert _wait_for(lambda: bool(tmp_mnemo.search("planning task X")), timeout=5.0)

    results = tmp_mnemo.search("planning task X")
    assert results, "log line should be searchable after tail picks it up"
    assert results[0]["source"] == src.name

    tmp_mnemo.sources.stop()


def test_log_tail_history_why_traces_to_log_tail_source(tmp_path, tmp_mnemo):
    log = tmp_path / "agent.log"
    log.write_text("")
    src = LogTailSource(log, poll_interval=0.05)
    tmp_mnemo.sources.register(src)
    tmp_mnemo.sources.start()
    tmp_mnemo.sources._daemon.wait_until_healthy(src.name, timeout=5.0)

    with log.open("a") as fh:
        fh.write("decision: switching from MySQL to Postgres\n")

    assert _wait_for(lambda: bool(tmp_mnemo.search("Postgres")), timeout=5.0)

    links = tmp_mnemo.history.why("Postgres")
    assert links
    assert any(link.matched_entry.source == src.name for link in links)

    tmp_mnemo.sources.stop()


def test_log_tail_skips_existing_content_by_default(tmp_path, tmp_mnemo):
    log = tmp_path / "agent.log"
    log.write_text("OLD-LINE-already-there\n")
    src = LogTailSource(log, poll_interval=0.05)
    tmp_mnemo.sources.register(src)
    tmp_mnemo.sources.start()
    tmp_mnemo.sources._daemon.wait_until_healthy(src.name, timeout=5.0)

    time.sleep(0.2)
    assert tmp_mnemo.search("OLD-LINE-already-there") == []

    with log.open("a") as fh:
        fh.write("NEW-LINE-after-start\n")

    assert _wait_for(lambda: bool(tmp_mnemo.search("NEW-LINE-after-start")), timeout=5.0)
    tmp_mnemo.sources.stop()


def test_log_tail_includes_existing_when_seek_disabled(tmp_path, tmp_mnemo):
    log = tmp_path / "agent.log"
    log.write_text("REPLAY-LINE\n")
    src = LogTailSource(log, poll_interval=0.05, seek_to_end=False)
    tmp_mnemo.sources.register(src)
    tmp_mnemo.sources.start()
    tmp_mnemo.sources._daemon.wait_until_healthy(src.name, timeout=5.0)

    assert _wait_for(lambda: bool(tmp_mnemo.search("REPLAY-LINE")), timeout=5.0)
    tmp_mnemo.sources.stop()


def test_log_tail_health_counts_emissions(tmp_path, tmp_mnemo):
    log = tmp_path / "agent.log"
    log.write_text("")
    src = LogTailSource(log, poll_interval=0.05)
    tmp_mnemo.sources.register(src)
    tmp_mnemo.sources.start()
    tmp_mnemo.sources._daemon.wait_until_healthy(src.name, timeout=5.0)

    with log.open("a") as fh:
        fh.write("line1\nline2\nline3\n")

    assert _wait_for(lambda: src._lines_emitted >= 3, timeout=5.0)
    assert src.health()["lines_emitted"] >= 3
    tmp_mnemo.sources.stop()


def test_log_tail_skips_blank_lines(tmp_path, tmp_mnemo):
    log = tmp_path / "agent.log"
    log.write_text("")
    src = LogTailSource(log, poll_interval=0.05)
    tmp_mnemo.sources.register(src)
    tmp_mnemo.sources.start()
    tmp_mnemo.sources._daemon.wait_until_healthy(src.name, timeout=5.0)

    with log.open("a") as fh:
        fh.write("\n   \n\nreal content\n")

    assert _wait_for(lambda: src._lines_emitted >= 1, timeout=5.0)
    assert src._lines_emitted == 1
    tmp_mnemo.sources.stop()


def test_log_tail_missing_file_raises(tmp_path, tmp_mnemo):
    src = LogTailSource(tmp_path / "does-not-exist.log", poll_interval=0.05)
    tmp_mnemo.sources.register(src)
    # Daemon supervises and will record the failure; we just check the
    # health snapshot reaches the disabled or restarting state quickly.
    tmp_mnemo.sources._daemon._max_failures = 2
    tmp_mnemo.sources._daemon._backoff_initial = 0.01
    tmp_mnemo.sources._daemon._backoff_max = 0.01
    tmp_mnemo.sources.start()
    tmp_mnemo.sources._daemon.join_all(timeout=1.0)
    state = tmp_mnemo.sources.health()[src.name]["state"]
    assert state in ("disabled", "restarting")
    tmp_mnemo.sources.stop()


def test_log_tail_dedup_prevents_duplicate_lines(tmp_path, tmp_mnemo):
    """Identical lines within the dedup window land once."""
    log = tmp_path / "agent.log"
    log.write_text("")
    src = LogTailSource(log, poll_interval=0.05)
    tmp_mnemo.sources.register(src)
    tmp_mnemo.sources.start()
    tmp_mnemo.sources._daemon.wait_until_healthy(src.name, timeout=5.0)

    with log.open("a") as fh:
        fh.write("repeated marker line\n")
        fh.write("repeated marker line\n")

    assert _wait_for(lambda: bool(tmp_mnemo.search("repeated marker")), timeout=5.0)
    time.sleep(0.2)
    results = tmp_mnemo.search("repeated marker")
    assert len(results) == 1, "second identical line must dedupe at the sink"
    tmp_mnemo.sources.stop()
