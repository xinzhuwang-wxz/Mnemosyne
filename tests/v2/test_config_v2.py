from __future__ import annotations
import pytest
from pathlib import Path
from mnemosyne.config import load, Config


def test_v1_config_still_loads(tmp_path):
    cfg_path = tmp_path / "config.toml"
    cfg_path.write_text("""
[store]
soft_limit_tokens = 12345

[retrieval]
default_top_k = 7
""")
    c = load(cfg_path)
    assert c.store.soft_limit_tokens == 12345
    assert c.retrieval.default_top_k == 7
    assert c.layers.project_path == "auto"
    assert c.bootstrap.total_tokens == 2000
    assert c.alpha.min_confidence == 0.7
    assert c.beta.min_confidence == 0.6
    assert c.secrets.enabled is True


def test_v2_layers_config(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("""
[layers]
project_path = "repo"
project_slug_strategy = "explicit"
""")
    c = load(cfg)
    assert c.layers.project_path == "repo"
    assert c.layers.project_slug_strategy == "explicit"


def test_v2_alpha_caps(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("""
[alpha]
min_confidence = 0.9
max_input_tokens = 8000
cost_cap_usd = 0.02
""")
    c = load(cfg)
    assert c.alpha.min_confidence == 0.9
    assert c.alpha.max_input_tokens == 8000
    assert c.alpha.cost_cap_usd == 0.02


def test_v2_secrets_default_enabled(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("")
    c = load(cfg)
    assert c.secrets.enabled is True


def test_v2_hooks_thresholds(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text("""
[hooks]
session_threshold_bytes = 8192
session_threshold_turns = 5
""")
    c = load(cfg)
    assert c.hooks.session_threshold_bytes == 8192
    assert c.hooks.session_threshold_turns == 5
    assert c.hooks.session_threshold_minutes == 30  # default
