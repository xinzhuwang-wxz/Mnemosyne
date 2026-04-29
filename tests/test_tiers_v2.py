"""Tests for the per-entry persistent tier system."""


def test_l0_generated_on_demand(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    from mnemosyne.paths import memory_dir
    m = Mnemosyne()
    eid = m.write("user-test.md", "User prefers dark mode in IDE.", description="prefs")
    l0 = tiers.get_l0(eid, "User prefers dark mode in IDE.")
    assert l0
    assert (memory_dir() / ".tiers" / f"{eid}.l0.md").exists()


def test_l0_cached_after_first_call(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    m = Mnemosyne()
    eid = m.write("user-test.md", "x", description="x")
    first = tiers.get_l0(eid, "x")
    second = tiers.get_l0(eid, "different content")
    assert first == second  # cached, ignored second call's content


def test_l1_richer_than_l0(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    long_text = "Para 1 with details. " * 5 + "\n\n" + "Para 2 with more. " * 5
    m = Mnemosyne()
    eid = m.write("topic-test.md", long_text, description="t")
    l0 = tiers.get_l0(eid, long_text)
    l1 = tiers.get_l1(eid, long_text)
    assert len(l1) > len(l0)


def test_invalidate_removes_files(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    from mnemosyne.paths import memory_dir
    m = Mnemosyne()
    eid = m.write("user-test.md", "hello world", description="t")
    tiers.get_l0(eid, "hello world")
    assert (memory_dir() / ".tiers" / f"{eid}.l0.md").exists()
    tiers.invalidate(eid)
    assert not (memory_dir() / ".tiers" / f"{eid}.l0.md").exists()


def test_supersede_invalidates_tier_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import tiers
    from mnemosyne.store import entries, fts
    from mnemosyne.paths import memory_dir
    m = Mnemosyne()
    old_id = m.write("topic-x.md", "old content", description="x")
    tiers.get_l0(old_id, "old content")
    assert (memory_dir() / ".tiers" / f"{old_id}.l0.md").exists()
    conn = fts.connect()
    new_id = entries.supersede_entry(
        conn, name="topic-x.md", old_entry_id=old_id,
        new_content="new content", reason="t",
    )
    conn.close()
    assert not (memory_dir() / ".tiers" / f"{old_id}.l0.md").exists()


def test_cli_warm_tiers(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    m = Mnemosyne()
    m.write("user-x.md", "hi", description="x")
    import subprocess, os
    env = os.environ.copy()
    env["MNEMOSYNE_ROOT"] = str(tmp_path)
    result = subprocess.run([".venv/bin/mnemosyne", "warm-tiers"], capture_output=True, text=True, env=env,
                            cwd="/Users/bamboo/Githubs/mnemosyne")
    assert result.returncode == 0
    assert "generated" in result.stdout
