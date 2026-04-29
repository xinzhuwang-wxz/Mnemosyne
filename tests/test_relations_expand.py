"""Tests for relations.expand(depth=N) recursive walker."""


def test_expand_depth_1(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    Mnemosyne()
    relations.add_relation("a", "b", rel_type="r")
    out = relations.expand("a", depth=1)
    assert "b" in out


def test_expand_depth_2_traverses(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    Mnemosyne()
    relations.add_relation("a", "b", rel_type="r")
    relations.add_relation("b", "c", rel_type="r")
    relations.add_relation("c", "d", rel_type="r")
    out = relations.expand("a", depth=2)
    assert "b" in out
    assert "c" in out
    assert "d" not in out  # depth-2 stops at c


def test_expand_handles_cycle(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    from mnemosyne import relations
    Mnemosyne()
    relations.add_relation("a", "b", rel_type="r")
    relations.add_relation("b", "a", rel_type="r")  # cycle
    out = relations.expand("a", depth=10)
    # Must terminate; should contain b
    assert "b" in out


def test_cli_relate_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne
    Mnemosyne()
    import subprocess, os
    env = os.environ.copy()
    env["MNEMOSYNE_ROOT"] = str(tmp_path)
    result = subprocess.run(
        [".venv/bin/mnemosyne", "relate", "id_a", "id_b", "--type", "references"],
        capture_output=True, text=True, env=env,
    )
    assert result.returncode == 0
    assert "id_a" in result.stdout
