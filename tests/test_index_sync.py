"""Tests for the index auto-sync hooks."""


def test_create_file_appends_to_index(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    m.write("user-newfile.md", "first entry", description="A new file")
    # .index.md lives at store root, not memory_dir
    from mnemosyne.paths import root as _root

    index_md = _root() / ".index.md"
    assert index_md.exists()
    content = index_md.read_text()
    assert "user-newfile.md" in content


def test_lru_pruning_when_cap_exceeded(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    # Lower the cap for testing via direct module attr
    from mnemosyne import index as idx_mod

    monkeypatch.setattr(idx_mod, "MAX_LINES", 5)
    for i in range(10):
        m.write(f"user-file-{i:02d}.md", f"content {i}", description=f"file {i}")
    from mnemosyne.paths import root as _root

    index_md = _root() / ".index.md"
    assert index_md.exists()
    line_count = sum(1 for line in index_md.read_text().splitlines() if line.startswith("- ["))
    assert line_count <= 5
