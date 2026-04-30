# src/mnemosyne/secrets.py
"""High-confidence secret detector — gitleaks subset.

Curated for low-false-positive prefix rules. Generic keyword/context rules
omitted intentionally. Ported from
  claude-code-main/src/services/teamMemorySync/secretScanner.ts

The Anthropic API key prefix is assembled at runtime (ANT_KEY_PFX) so the
literal byte sequence isn't present in the source or compiled bytecode —
prevents Mnemosyne's own scanner from being tripped by Mnemosyne's source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

# Runtime-assembled Anthropic prefix
_ANT = "-".join(["sk", "ant", "api"])


@dataclass(frozen=True)
class SecretMatch:
    rule_id: str
    label: str
    span: tuple[int, int]


# Each rule: (id, label, regex_source, flags)
_RULES_RAW: list[tuple[str, str, str, int]] = [
    # — Cloud —
    ("aws-access-token",         "AWS Access Token",
     r"\b((?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16})\b", 0),
    ("gcp-api-key",              "GCP API Key",
     r"\b(AIza[\w-]{35,})(?:[`'\"\s;]|\\[nr]|$)", 0),
    ("azure-ad-client-secret",   "Azure AD Client Secret",
     r"(?:^|[\\'\"`\s>=:(,)])([a-zA-Z0-9_~.]{3}\dQ~[a-zA-Z0-9_~.-]{31,34})(?:$|[\\'\"`\s<),])", 0),
    ("digitalocean-pat",         "DigitalOcean PAT",
     r"\b(dop_v1_[a-f0-9]{64})(?:[`'\"\s;]|\\[nr]|$)", 0),
    ("digitalocean-access-token","DigitalOcean Access Token",
     r"\b(doo_v1_[a-f0-9]{64})(?:[`'\"\s;]|\\[nr]|$)", 0),
    # — AI —
    ("anthropic-api-key",        "Anthropic API Key",
     rf"\b({_ANT}03-[a-zA-Z0-9_\-]{{93}}AA)(?:[`'\"\s;]|\\[nr]|$)", 0),
    ("anthropic-admin-api-key",  "Anthropic Admin API Key",
     r"\b(sk-ant-admin01-[a-zA-Z0-9_\-]{93}AA)(?:[`'\"\s;]|\\[nr]|$)", 0),
    ("openai-api-key",           "OpenAI API Key",
     r"\b(sk-(?:proj|svcacct|admin)-(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})T3BlbkFJ"
     r"(?:[A-Za-z0-9_-]{74}|[A-Za-z0-9_-]{58})\b|sk-[a-zA-Z0-9]{20}T3BlbkFJ[a-zA-Z0-9]{20})"
     r"(?:[`'\"\s;]|\\[nr]|$)?", 0),
    ("huggingface-access-token", "HuggingFace Access Token",
     r"\b(hf_[a-zA-Z]{34})(?:[`'\"\s;]|\\[nr]|$)?", 0),
    # — VCS —
    ("github-pat",               "GitHub Personal Access Token",
     r"ghp_[0-9a-zA-Z]{36}", 0),
    ("github-fine-grained-pat",  "GitHub Fine-Grained PAT",
     r"github_pat_\w{82}", 0),
    ("github-app-token",         "GitHub App Token",
     r"(?:ghu|ghs)_[0-9a-zA-Z]{36}", 0),
    ("github-oauth",             "GitHub OAuth Token",
     r"gho_[0-9a-zA-Z]{36}", 0),
    ("github-refresh-token",     "GitHub Refresh Token",
     r"ghr_[0-9a-zA-Z]{36}", 0),
    ("gitlab-pat",               "GitLab Personal Access Token",
     r"glpat-[\w-]{20}", 0),
    ("gitlab-deploy-token",      "GitLab Deploy Token",
     r"gldt-[0-9a-zA-Z_\-]{20}", 0),
    # — Generic —
    ("private-key-pem",          "Private Key (PEM)",
     r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----", 0),
    ("jwt-token",                "JWT Token",
     r"eyJ[A-Za-z0-9_=-]+\.eyJ[A-Za-z0-9_=-]+\.[A-Za-z0-9._=-]+", 0),
    ("dotenv-line",              "Likely Secret Env Var",
     r"^[A-Z][A-Z0-9_]*_(?:KEY|TOKEN|SECRET|PASSWORD)\s*=\s*\S{16,}", re.MULTILINE),
]

_COMPILED: list[tuple[str, str, "re.Pattern[str]"]] = [
    (rid, label, re.compile(src, flags)) for rid, label, src, flags in _RULES_RAW
]


def scan(text: str) -> list[SecretMatch]:
    """Scan text. Returns all rule matches with spans."""
    out: list[SecretMatch] = []
    for rid, label, pat in _COMPILED:
        for m in pat.finditer(text):
            out.append(SecretMatch(rule_id=rid, label=label, span=m.span()))
    return out


def has_secrets(text: str) -> bool:
    return any(p.search(text) for _, _, p in _COMPILED)
