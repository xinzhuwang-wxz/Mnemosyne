"""TOML config loader with defaults, inspired by OpenChronicle's config system.

Config file: ~/.mnemosyne/config.toml  (override with MNEMOSYNE_CONFIG)
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import paths


@dataclass
class ModelConfig:
    model: str = "deepseek/deepseek-chat"
    base_url: str = ""
    api_key: str = ""
    api_key_env: str = ""
    max_tokens: int | None = None


@dataclass
class StoreConfig:
    memory_dir: str = ""  # defaults to paths.memory_dir()
    db_path: str = ""  # defaults to paths.index_db()
    soft_limit_tokens: int = 20_000
    hard_limit_tokens: int = 50_000


@dataclass
class RetrievalConfig:
    default_top_k: int = 10
    strategy: str = "auto"  # bm25 | vector | hybrid | recent | auto
    bm25_weight: float = 0.4
    vector_weight: float = 0.3
    hotness_weight: float = 0.3
    hotness_half_life_days: float = 7.0
    filter_superseded_default: bool = True
    embedding_backend: str = "tfidf"
    embedding_model: str = "all-MiniLM-L6-v2"
    relation_decay: float = 0.7
    auto_ratio_threshold: float = 0.83
    auto_max_escalations: int = 2
    auto_budget_ms: int = 200


@dataclass
class ExtractionConfig:
    enabled: bool = True
    model: str = ""  # inherit from models.default if empty
    max_tool_iterations: int = 8
    dedup_window_hours: int = 24


@dataclass
class CompactConfig:
    enabled: bool = True
    model: str = ""  # inherit from models.default if empty
    auto_compact: bool = True  # auto-compact when index > 200 lines


@dataclass
class MCPConfig:
    enabled: bool = True
    transport: str = "streamable-http"
    host: str = "127.0.0.1"
    port: int = 8743  # different from OC's 8742


@dataclass
class GitConfig:
    auto_init: bool = True
    """Auto-init a git repo at store_root on first use."""

    auto_commit_mode: str = "off"  # "off" | "batched" | "per-op"
    """Commit policy. v0.2 ships 'off' as default; batched is wired in v0.3."""

    batch_threshold_writes: int = 10
    batch_idle_seconds: int = 300


@dataclass
class SourcesConfig:
    dedup_window_seconds: int = 3600
    """Cross-source fingerprint dedup window. Daemon-lifetime in-memory only."""

    raw_archive_days: int = 7
    """Days a Source's raw_archive/ ring buffer keeps payloads.

    Sources opt into this by writing under their own directory; not enforced
    by core.
    """

    enabled: list[str] = field(default_factory=list)
    """Reserved: source names that should auto-start. Not wired in v0.4."""


@dataclass
class Config:
    models: dict[str, ModelConfig] = field(default_factory=dict)
    store: StoreConfig = field(default_factory=StoreConfig)
    retrieval: RetrievalConfig = field(default_factory=RetrievalConfig)
    extraction: ExtractionConfig = field(default_factory=ExtractionConfig)
    compact: CompactConfig = field(default_factory=CompactConfig)
    mcp: MCPConfig = field(default_factory=MCPConfig)
    git: GitConfig = field(default_factory=GitConfig)
    sources: SourcesConfig = field(default_factory=SourcesConfig)

    def model_for(self, stage: str) -> ModelConfig:
        return self.models.get(stage) or self.models.get("default") or ModelConfig()

    def resolve_api_key(self, cfg: ModelConfig) -> str | None:
        if cfg.api_key:
            return cfg.api_key
        if cfg.api_key_env:
            return os.environ.get(cfg.api_key_env)
        return None


def _build_models(raw: dict) -> dict[str, ModelConfig]:
    default_data = {k: v for k, v in raw.get("default", {}).items() if k in ModelConfig.__dataclass_fields__}
    default = ModelConfig(**default_data)
    models = {"default": default}
    for name, section in raw.items():
        if name == "default":
            continue
        data = {k: v for k, v in section.items() if k in ModelConfig.__dataclass_fields__}
        models[name] = ModelConfig(**{**default.__dict__, **data})
    return models


def _build_dataclass(cls, raw: dict):
    allowed = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
    return cls(**allowed)


def load(path: Path | None = None) -> Config:
    path = path or paths.config_file()
    raw: dict = {}
    if path.exists():
        with open(path, "rb") as f:
            raw = tomllib.load(f)

    return Config(
        models=_build_models(raw.get("models", {}) if isinstance(raw.get("models"), dict) else {}),
        store=_build_dataclass(
            StoreConfig, raw.get("store", {}) if isinstance(raw.get("store"), dict) else {}
        ),
        retrieval=_build_dataclass(
            RetrievalConfig,
            raw.get("retrieval", {}) if isinstance(raw.get("retrieval"), dict) else {},
        ),
        extraction=_build_dataclass(
            ExtractionConfig,
            raw.get("extraction", {}) if isinstance(raw.get("extraction"), dict) else {},
        ),
        compact=_build_dataclass(
            CompactConfig, raw.get("compact", {}) if isinstance(raw.get("compact"), dict) else {}
        ),
        mcp=_build_dataclass(MCPConfig, raw.get("mcp", {}) if isinstance(raw.get("mcp"), dict) else {}),
        git=_build_dataclass(GitConfig, raw.get("git", {}) if isinstance(raw.get("git"), dict) else {}),
        sources=_build_dataclass(
            SourcesConfig,
            raw.get("sources", {}) if isinstance(raw.get("sources"), dict) else {},
        ),
    )


DEFAULT_CONFIG_TEMPLATE = """# Mnemosyne configuration
# All LLM stages go through litellm. Each stage inherits from [models.default].

[models.default]
model = "deepseek/deepseek-chat"
# api_key = ""           # or set DEEPSEEK_API_KEY / OPENAI_API_KEY env var
# api_key_env = "DEEPSEEK_API_KEY"
# base_url = ""

[models.extractor]
# Memory extraction from conversations — accuracy-sensitive

[models.compact]
# Memory compaction — accuracy-sensitive

[store]
# memory_dir = ""        # defaults to ~/.mnemosyne/memory
# db_path = ""           # defaults to ~/.mnemosyne/index.db
soft_limit_tokens = 20000
hard_limit_tokens = 50000

[retrieval]
default_top_k = 10
strategy = "auto"               # auto | bm25 | hybrid | recent | vector
bm25_weight = 0.4               # hybrid 加权: BM25 / vector / hotness 之和应 ≈ 1
vector_weight = 0.3
hotness_weight = 0.3
hotness_half_life_days = 7.0
filter_superseded_default = true

# 嵌入后端: tfidf (本地默认) | sentence-transformers | openai
embedding_backend = "tfidf"
embedding_model = "all-MiniLM-L6-v2"

# 关系图扩展的衰减系数: penalty = decay^N（N 为 hop 数）
relation_decay = 0.7

# Auto router 旋钮
auto_ratio_threshold = 0.83     # flat 信号阈值: |s2|/|s1| ≥ 此值即触发 LLM 裁判
auto_max_escalations = 2        # 保留字段; 当前每信号最多升级 1 次
auto_budget_ms = 200            # 保留字段; 软超时未启用

[extraction]
enabled = true
max_tool_iterations = 8
dedup_window_hours = 24

[compact]
enabled = true
auto_compact = true

[mcp]
enabled = true
transport = "streamable-http"
host = "127.0.0.1"
port = 8743
"""


def write_default_if_missing(path: Path | None = None) -> bool:
    path = path or paths.config_file()
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(DEFAULT_CONFIG_TEMPLATE)
    return True
