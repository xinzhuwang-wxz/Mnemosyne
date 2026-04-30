from __future__ import annotations
import os, time, pytest
from pathlib import Path
from mnemosyne import locks


def test_acquire_creates_lock(tmp_path):
    lock_path = tmp_path / "task.lock"
    prior = locks.try_acquire(lock_path)
    assert prior == 0  # no prior
    assert lock_path.exists()
    assert lock_path.read_text().strip() == str(os.getpid())


def test_acquire_returns_prior_mtime(tmp_path):
    lock_path = tmp_path / "task.lock"
    earlier = time.time() - 7200  # 2h ago, > HOLDER_STALE_MS (1h)
    lock_path.write_text("999999")  # almost-certainly-dead PID
    os.utime(lock_path, (earlier, earlier))
    prior = locks.try_acquire(lock_path)
    assert prior is not None
    assert abs(prior - earlier * 1000) < 100  # within 100ms (mtime precision)


def test_acquire_blocked_by_live_holder(tmp_path):
    lock_path = tmp_path / "task.lock"
    locks.try_acquire(lock_path)  # we now hold it
    second = locks.try_acquire(lock_path)
    assert second is None


def test_acquire_reclaims_stale_dead_pid(tmp_path):
    lock_path = tmp_path / "task.lock"
    lock_path.write_text("999999")  # almost-certainly-dead PID
    earlier = time.time() - 7200  # 2h ago, > 1h HOLDER_STALE_MS
    os.utime(lock_path, (earlier, earlier))
    prior = locks.try_acquire(lock_path)
    assert prior is not None
    assert lock_path.read_text().strip() == str(os.getpid())


def test_rollback_restores_prior_mtime(tmp_path):
    lock_path = tmp_path / "task.lock"
    earlier = time.time() - 600
    lock_path.write_text("12345")
    os.utime(lock_path, (earlier, earlier))

    prior = locks.try_acquire(lock_path)
    locks.rollback(lock_path, prior)

    after = lock_path.stat().st_mtime
    assert abs(after - earlier) < 1


def test_rollback_zero_unlinks(tmp_path):
    lock_path = tmp_path / "task.lock"
    locks.try_acquire(lock_path)  # prior=0
    locks.rollback(lock_path, 0)
    assert not lock_path.exists()


def test_read_lock_mtime_missing(tmp_path):
    lock_path = tmp_path / "task.lock"
    assert locks.read_lock_mtime(lock_path) == 0


def test_filelock_context_acquire_release(tmp_path):
    lock_path = tmp_path / "p.lock"
    with locks.FileLock(lock_path, timeout=2.0):
        assert locks.try_acquire(lock_path) is None


def test_filelock_releases_on_exit_allowing_reentry(tmp_path):
    """Same process must be able to re-acquire after exiting the FileLock
    context — required by spec §3.5 (project lock shared by α/β/explicit-write
    across multiple turns in one session)."""
    lock_path = tmp_path / "p.lock"
    with locks.FileLock(lock_path, timeout=2.0):
        pass  # acquire + release immediately
    # Re-acquire from the same process should succeed
    with locks.FileLock(lock_path, timeout=2.0):
        pass
    # And try_acquire on the empty-body file should also succeed
    prior = locks.try_acquire(lock_path)
    assert prior is not None
