# tests/v2/test_secrets.py
from __future__ import annotations
import pytest
from mnemosyne import secrets


# ── True positives ─────────────────────────────────────────────────────
@pytest.mark.parametrize("rule_id, sample", [
    ("aws-access-token",        "AKIAIOSFODNN7EXAMPLE"),
    ("aws-access-token",        "ASIAQ4WHKVL3EXAMPLE2"),
    ("gcp-api-key",             "AIza" + "B" * 35),
    ("github-pat",              "ghp_" + "a" * 36),
    ("github-fine-grained-pat", "github_pat_" + "x" * 82),
    ("github-app-token",        "ghs_" + "Z" * 36),
    ("gitlab-pat",              "glpat-AbcdEfgh12345678ZxYw"),
    ("huggingface-access-token","hf_" + "a" * 34),
    ("digitalocean-pat",        "dop_v1_" + "a" * 64),
    ("digitalocean-access-token","doo_v1_" + "1" * 64),
    ("openai-api-key",          "sk-" + "a" * 20 + "T3BlbkFJ" + "b" * 20),
    ("private-key-pem",         "-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----"),
    ("private-key-pem",         "-----BEGIN OPENSSH PRIVATE KEY-----"),
    ("jwt-token",               "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.4Adcj3UFYzPUVaVF43FmMab6RlaQD8A9V8wFzzht-KQ"),
    ("dotenv-line",             "STRIPE_SECRET_KEY=sk_live_abc1234567890DEF"),
])
def test_detects_secret(rule_id, sample):
    matches = secrets.scan(sample)
    assert any(m.rule_id == rule_id for m in matches), f"{rule_id} not detected in {sample!r}"


def test_anthropic_api_key_runtime_prefix():
    # Build a fake key the same way scanner does (so the literal isn't in test source verbatim)
    pfx = "-".join(["sk", "ant", "api"])
    sample = f"{pfx}03-" + "z" * 93 + "AA"
    matches = secrets.scan(sample)
    assert any(m.rule_id == "anthropic-api-key" for m in matches)


def test_anthropic_admin_key():
    sample = "sk-ant-admin01-" + "y" * 93 + "AA"
    matches = secrets.scan(sample)
    assert any(m.rule_id == "anthropic-admin-api-key" for m in matches)


# ── True negatives ─────────────────────────────────────────────────────
@pytest.mark.parametrize("clean", [
    "this is a sentence with no secrets",
    "ghp_short",  # too short
    "AIza" + "x" * 5,  # too short
    "AIza" + "B" * 36,  # one char too long — no delimiter follows, {35} exact won't match
    "DEBUG=true",  # not secret-shaped
    "PUBLIC_API_URL=https://example.com",  # not secret keyword
])
def test_does_not_match_clean(clean):
    matches = secrets.scan(clean)
    assert matches == [], f"unexpected match in {clean!r}: {matches}"


# ── Multi-match within one blob ───────────────────────────────────────
def test_finds_multiple_distinct():
    blob = f"key1: {'ghp_' + 'a' * 36}\nkey2: {'AIza' + 'b' * 35}\n"
    matches = secrets.scan(blob)
    rules = {m.rule_id for m in matches}
    assert "github-pat" in rules
    assert "gcp-api-key" in rules
