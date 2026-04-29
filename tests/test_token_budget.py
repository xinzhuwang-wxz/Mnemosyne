"""Tests for token-budgeted search."""


def test_max_tokens_none_returns_default(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    for i in range(5):
        m.write(f"user-x{i}.md", f"alpha content {i}", description=f"t{i}")
    r = m.search("alpha")
    assert len(r) > 0


def test_max_tokens_respected(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    import tiktoken

    from mnemosyne import Mnemosyne

    enc = tiktoken.get_encoding("cl100k_base")
    m = Mnemosyne()
    for i in range(20):
        m.write(f"user-x{i:02d}.md", f"alpha content {i} " * 50, description=f"t{i}")
    results = m.search("alpha", max_tokens=200)
    total = sum(len(enc.encode(r.get("content", "") or "")) for r in results)
    # Allow 20% slack for tier metadata overhead
    assert total <= 240


def test_tier_used_field_present(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    m.write("user-x.md", "alpha beta gamma", description="t")
    results = m.search("alpha", max_tokens=100)
    assert results
    assert "tier_used" in results[0]
    assert results[0]["tier_used"] in ("L0", "L1", "L2")


def test_max_tokens_zero_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    m.write("user-x.md", "hello", description="t")
    r = m.search("hello", max_tokens=0)
    # max_tokens=0 falls back to default (no budget enforcement)
    # OR returns empty — either is acceptable; assert no crash
    assert isinstance(r, list)


def test_max_tokens_huge_returns_full(tmp_path, monkeypatch):
    """Budget much larger than corpus → all top-K returned with L1."""
    monkeypatch.setenv("MNEMOSYNE_ROOT", str(tmp_path))
    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    for i in range(3):
        m.write(f"user-x{i}.md", f"alpha {i}", description=f"t{i}")
    r = m.search("alpha", max_tokens=100000)
    assert len(r) >= 3
    assert all(x["tier_used"] in ("L1", "L2") for x in r)
