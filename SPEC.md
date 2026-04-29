# Mnemosyne 规格说明书

> **版本**: 0.1.0 | **状态**: Alpha | **许可证**: MIT
>
> 本地优先、Agent 无关的 AI 记忆基础设施。
> 融合五大记忆系统的最佳设计，构建一个独立项目。

---

## 1. 起源与动机

### 1.1 问题陈述

当前 AI Agent 面临碎片化的记忆格局：

- **Hermes Agent** 有 `memory` 工具（键值存储，无搜索，仅 Hermes 可用）。
- **OpenChronicle** 能捕获 macOS 屏幕上下文，但 MCP 接口只读，写入需要两步操作。
- **Claude Code** 有最好的索引设计（MEMORY.md），但嵌入在 Anthropic 的封闭生态中，且用 TypeScript 编写。
- **OpenViking** 有最好的分层内容架构（L0/L1/L2），但依赖字节跳动的 VikingDB 云服务。
- **Mem0** 有良好的混合检索，但是托管平台，非本地优先。

**这些系统中没有任何一个把所有最佳理念整合到一个开放、本地优先、Agent 无关的项目中。**

### 1.2 设计目标

1. **本地优先** — 一切在磁盘上，零云依赖
2. **Agent 无关** — 任何 Agent 均可通过文件系统、CLI 或 MCP 读写
3. **人类可读** — Markdown + SQLite，任何文本编辑器皆可查看
4. **混合检索** — BM25 + 向量 + 热度 + LLM 裁判，可组合
5. **分层内容** — L0（摘要）/ L1（概览）/ L2（全文），优化 token 消耗
6. **自我进化** — 内置提取管道 + 压缩 + 生命周期管理
7. **可发布** — `pip install mnemosyne`，不依赖任何特定 Agent 框架

---

## 2. 研究来源

### 2.1 Claude Code（`/Users/bamboo/Githubs/TEST/claude-code-main/`）

**语言**: TypeScript → 核心模式转译为 Python

| 源文件 | 借鉴内容 | Mnemosyne 对应模块 |
|---|---|---|
| `src/memdir/memdir.ts` | MEMORY.md 概念 → `.index.md` — 始终加载的主索引 | `index.py` |
| `src/memdir/paths.ts` | `~/.claude/projects/` 下的记忆目录布局 | `paths.py` |
| `src/memdir/memoryTypes.ts` | 封闭分类法: user/feedback/project/reference | `store/files.py`（7 种前缀） |
| `src/memdir/memoryAge.ts` | 时效追踪 — 超过 1 天则警告 Agent | `hotness.py` → `get_staleness_warning()` |
| `src/memdir/memoryScan.ts` | `scanMemoryFiles()` — 读取所有 `.md` 文件的 frontmatter | `store/files.py` → `list_memory_files()` |
| `src/memdir/findRelevantMemories.ts` | LLM 裁判模式：发送清单给 Sonnet，选出 top 5 | `retrieval/judge.py` → `select_relevant()` |
| `src/memdir/teamMemPaths.ts` | 团队记忆作为子目录 + API 同步 | 未来：多用户支持 |
| `src/services/extractMemories/extractMemories.ts` | 每轮对话后后台子 Agent 提取记忆 | `extractor.py` → `MemoryExtractor` |
| `src/tasks/DreamTask/DreamTask.ts` | 夜间整合（定位 → 收集 → 合并 → 修剪/索引） | `compact.py` → `compact_file()` |
| 可推导性原则（在 prompt 中） | 能从代码/git 推导的不存储 | `extractor.py` 的 prompt |
| 200 行 / 25KB 索引上限 | `.index.md` 硬限制 | `index.py` → `MAX_LINES=200`, `MAX_BYTES=25KB` |

### 2.2 OpenViking（`/Users/bamboo/Githubs/BambooTrader/library/OpenViking/`）

**语言**: Python → 可直接复用的模式

| 源文件 | 借鉴内容 | Mnemosyne 对应模块 |
|---|---|---|
| `openviking/storage/viking_fs.py` | L0/L1/L2 分层内容: `.abstract.md` / `.overview.md` / 完整 `.md` | `tiers.py` |
| `openviking/session/memory_extractor.py` | 6+2 分类提取（用户: profile/preferences/entities/events + Agent: cases/patterns/tools/skills） | `extractor.py` 分类路由 |
| `openviking/session/memory_deduplicator.py` | 两阶段去重: 向量预筛选 → LLM 语义判断 | `extractor.py` 去重窗口 |
| `openviking/session/compressor.py` | 会话压缩器编排 提取 → 去重 → 合并/创建 | `extractor.py` 管道 |
| `openviking/retrieve/hierarchical_retriever.py` | 目录递归语义搜索 + 收敛检测 | `retrieval/hybrid.py` |
| `openviking/retrieve/memory_lifecycle.py` | `hotness_score()` = sigmoid(频率) × exp(-λ × 时间) | `hotness.py` → `compute_hotness()` |
| `openviking/server/routers/relations.py` | 通过 `.relations.json` 实现双向关系 | `relations.py` |
| `openviking/service/relation_service.py` | 关系 CRUD + 资源链接 | `relations.py` → `find_by_resource()` |
| `openviking/storage/viking_vector_index_backend.py` | 向量数据库适配器模式（本地/HTTP/云端） | `retrieval/vector.py` → `SimpleVectorIndex` |

### 2.3 OpenChronicle（`/Users/bamboo/.hermes/OpenChronicle/`）

**语言**: Python → 可直接复用并改进的代码

| 源文件 | 借鉴内容 | Mnemosyne 对应模块 |
|---|---|---|
| `src/openchronicle/store/files.py` | Markdown frontmatter I/O、`ParsedEntry`/`ParsedFile` 数据类、`os.replace` 原子写入、文件锁 | `store/files.py`（改进: +source, +confidence） |
| `src/openchronicle/store/fts.py` | SQLite FTS5 模式、`search()`、`recent()`、`_safe_fts_query()` | `store/fts.py`（改进: +access_log 表） |
| `src/openchronicle/store/entries.py` | `create_file()`、`append_entry()`、`supersede_entry()`、`rebuild_index()` | `store/entries.py`（改进: +source/confidence 参数） |
| `src/openchronicle/config.py` | TOML 配置加载器、`ModelConfig`、基于数据类的配置段 | `config.py`（扩展: 6 个配置段） |
| `src/openchronicle/paths.py` | `root()`、`memory_dir()`、`index_db()`、`ensure_dirs()` | `paths.py` |
| `src/openchronicle/writer/compact.py` | 标记 → 压缩 → 事实保留正则校验 | `compact.py`（改进: +LLM 合并, +5% 名词短语保护） |
| `src/openchronicle/mcp/server.py` | FastMCP 服务器、工具注册、MCP 指令 | `mcp_server.py`（改进: 7 个工具 vs OC 的 4 个, +写入支持） |
| `src/openchronicle/writer/classifier.py` | 分类器 LLM 管道 | `extractor.py`（泛化） |
| supersede 语义 | 旧条目划删除线，新条目追加 — 永不删除 | `store/entries.py` → `supersede_entry()` |

### 2.4 Mem0（docs.mem0.ai — 仅架构研究）

| 概念 | 借鉴内容 | Mnemosyne 对应模块 |
|---|---|---|
| 记忆分层（用户/会话/全局） | 多范围记忆组织 | `paths.py` + 7 种前缀 |
| 图记忆 + 混合检索 | 向量 + 图联合搜索 | `retrieval/hybrid.py` |
| 记忆衰减/过期 | 基于时间的相关性评分 | `hotness.py` |

### 2.5 Hermes Agent（`/Users/bamboo/.hermes/`）

| 概念 | 借鉴内容 | Mnemosyne 对应模块 |
|---|---|---|
| `memory` 工具 API（add/replace/remove） | 简洁的 `write()` / `supersede()` API | `__init__.py` → `Mnemosyne` 类 |
| `session_search`（对转录文本的 FTS5） | SQLite FTS5 快速文本搜索 | `store/fts.py` |
| SOUL.md / persona 注入 | 上下文注入模式 | CLI `--inject` 标志概念 |
| openchronicle-bridge 技能 | Agent 与记忆存储之间的集成模式 | `__init__.py` → `Mnemosyne` SDK |

---

## 2.6 取长补短：融合逻辑

### 五大系统优劣全景

```
                     Claude Code    OpenViking    OpenChronicle   Mem0         Hermes Native
                     ───────────    ──────────    ─────────────   ────         ─────────────
存储格式              Markdown文件   Markdown文件  Markdown+SQLite Vector+Graph  Key-Value
索引方式              LLM-as-Judge   Vector+目录   FTS5 BM25       Vector+Graph  无
内容分层              ❌ 无          L0/L1/L2 三层 ❌ 无           ❌ 无         ❌ 无
关系图谱              ❌ 无          .relations.json ❌ 无         ✅ GraphRAG   ❌ 无
版本管理              ❌ 覆盖更新    提取+合并     supersede       智能去重      直接覆盖
Agent 访问            文件系统       VikingFS URI  MCP 只读        REST API      内存工具
屏幕感知              ❌ 无          ❌ 无          ✅ AX Tree      ❌ 无         ❌ 无
写入方式              LLM 自主写入   LLM 管道提取  Classifier LLM  LLM 自动      手动
跨 Agent 共享         ❌ 无          ✅ 文件系统    ✅ MCP 协议     ✅ API         ❌ 无
时效性追踪            ✅ freshness   ✅ hotness     ❌ 无          ✅ 衰减        ❌ 无
可独立性              嵌入 CC       独立项目       独立项目        平台服务      嵌入 Hermes
提取管道              ✅ extractMem  ✅ MemoryExt   ✅ Classifier   ✅ Auto        ❌ 无
压缩/整合             ✅ DreamTask   ❌ 无          ✅ compact.py   ❌ 无         ❌ 无
```

### 融合策略：取长补短

每个设计决策都遵循「从最强的系统取该维度的长处，弥补其他系统的短板」原则：

| 维度 | 取长（来源） | 补短（针对） | Mnemosyne 实现 |
|------|-------------|-------------|---------------|
| **索引系统** | Claude Code 的 MEMORY.md（200行cap，始终加载，简洁高效） | OC/Hermes 无索引，Mem0 过度依赖向量 | `.index.md` — 200行上限，L1 摘要内联 |
| **内容分层** | OpenViking 的 L0/L1/L2（token 效率极致） | 其他四系统均无分层，全量加载浪费 token | `tiers.py` — `.abstract.md` / `.overview.md` |
| **存储格式** | OC 的 Markdown+SQLite（人类可读+机器可搜索，完美平衡） | CC 纯文件无搜索，Mem0 纯向量不可读 | `store/files.py` + `store/fts.py` |
| **版本管理** | OC 的 supersede（保留历史，永不删除） | CC/Hermes 直接覆盖丢失真相演变 | `store/entries.py` — `supersede_entry()` |
| **检索** | 取三者之长融合：OC 的 BM25（快）+ OV 的向量（语义）+ CC 的 LLM 裁判（精准） | 每系统只有单一检索方式 | `retrieval/` — BM25 + TF-IDF + Judge + Hybrid |
| **热度评分** | OpenViking 的 sigmoid×exp(-λt)（数学优雅，效果验证过） | 仅 OV 有此能力 | `hotness.py` — `compute_hotness()` |
| **关系图谱** | OpenViking 的 .relations.json + Mem0 的 GraphRAG 概念 | CC/OC/Hermes 均无关系追踪 | `relations.py` — SQLite + JSON 双存储 |
| **提取管道** | CC 的 extractMemories + OV 的 MemoryExtractor（LLM tool-calling 模式） | OC 的 Classifier 太耦合屏幕捕获 | `extractor.py` — 泛化的 MemoryExtractor |
| **压缩** | CC 的 DreamTask + OC 的 compact.py（LLM 合并 + 事实保留校验） | 仅 CC/OC 有，但各自不完整 | `compact.py` — 四阶段 + 5% 名词保护 |
| **Agent 无关** | OV 的文件系统范式 + OC 的 MCP 协议 + Hermes 的 SDK 模式 | CC/Hermes 绑定特定框架 | 文件系统 + CLI + MCP + Python SDK 四通道 |
| **屏幕感知** | OC 的 AX Tree 捕获（唯一有此能力的系统） | 其他四系统均盲于屏幕 | 适配器就绪（可选），继承 OC 的 `mac-ax-watcher` |
| **本地优先** | OC + Hermes 的本地架构 | OV 依赖 VikingDB 云，Mem0 是平台 | 全部本地：Markdown + SQLite，零云依赖 |

### 诞生的新系统

经过上述「取长补短」的融合，Mnemosyne 成为一个**全新的记忆基础设施**，其七大设计目标直接从融合过程中诞生：

1. **本地优先** — 继承 OC 和 Hermes 的本地架构，避免 OV 的云依赖和 Mem0 的平台锁定
2. **Agent 无关** — 学习 OV 的文件系统范式 + OC 的 MCP 协议 + Hermes 的 SDK 模式，任何 Agent 都能用
3. **人类可读** — 采用 OC 的 Markdown + SQLite 方案（CC 也是 Markdown），人可以直接查看和编辑
4. **混合检索** — 融合 OC 的 BM25（快）+ OV 的向量（语义）+ CC 的 LLM 裁判（精准），单一检索方式无法覆盖所有场景
5. **分层内容** — 引入 OV 的 L0/L1/L2 方案，解决其他系统「全量加载浪费 token」的通病
6. **自我进化** — 结合 CC 的提取管道 + OC 的压缩 + OV 的去重 + OV 的热度管理，形成完整的生命周期
7. **可发布** — 目标像 OC/OV 一样作为独立项目存在，`pip install mnemosyne` 即可使用

---

## 3. 架构

### 3.1 分层图

```
┌──────────────────────────────────────────────────────────────┐
│                     第 4 层: 接口                             │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌─────────────┐  │
│  │ CLI      │  │ Python   │  │ MCP      │  │ 文件系统     │  │
│  │ (typer)  │  │ SDK      │  │ 服务器   │  │ (直接 I/O)  │  │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘  └──────┬──────┘  │
│       └──────────────┼─────────────┼───────────────┘         │
│                      ▼             ▼                          │
├──────────────────────────────────────────────────────────────┤
│                     第 3 层: 检索                             │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌─────────────┐  │
│  │ BM25     │  │ 向量     │  │ LLM      │  │ 混合         │  │
│  │ (FTS5)   │  │ (TF-IDF) │  │ 裁判     │  │ 重排序器     │  │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘  └──────┬──────┘  │
│       └──────────────┼─────────────┼───────────────┘         │
│                      ▼             ▼                          │
├──────────────────────────────────────────────────────────────┤
│                     第 2 层: 智能                             │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌─────────────┐  │
│  │ 提取器   │  │ 压缩器   │  │ 热度     │  │ 关系         │  │
│  │ (LLM)    │  │ (LLM)    │  │ 评分     │  │ 图谱         │  │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘  └──────┬──────┘  │
│       └──────────────┼─────────────┼───────────────┘         │
│                      ▼             ▼                          │
├──────────────────────────────────────────────────────────────┤
│                     第 1 层: 存储                             │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌─────────────┐  │
│  │ Markdown │  │ SQLite   │  │ .index   │  │ L0/L1/L2     │  │
│  │ 文件     │  │ FTS5     │  │ .md      │  │ 分层         │  │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘  └──────┬──────┘  │
│       └──────────────┼─────────────┼───────────────┘         │
│                      ▼             ▼                          │
├──────────────────────────────────────────────────────────────┤
│                     第 0 层: 基础                             │
│  ┌──────────┐  ┌──────────┐  ┌─────────────────────────────┐ │
│  │ paths.py │  │ config   │  │ _db.py (连接池)             │ │
│  │          │  │ .toml    │  │                             │ │
│  └──────────┘  └──────────┘  └─────────────────────────────┘ │
└──────────────────────────────────────────────────────────────┘
```

### 3.2 数据流

```
对话消息
        │
        ▼
┌──────────────────┐
│   extractor.py    │  ← LLM 驱动 (litellm, tool-calling)
│ MemoryExtractor   │
└────────┬─────────┘
         │ ExtractResult[]
         ▼
┌──────────────────┐
│  __init__.py      │  ← Mnemosyne.write()
│  Mnemosyne 类     │
└────────┬─────────┘
         │
    ┌────┴────┐
    ▼         ▼
┌───────┐ ┌───────┐
│store/ │ │store/ │  ← Markdown + SQLite FTS5
│files  │ │fts    │
└───┬───┘ └───┬───┘
    │         │
    ▼         ▼
┌──────────────────┐
│  ~/.mnemosyne/    │
│  memory/*.md      │  ← 人类可读 Markdown
│  index.db         │  ← SQLite FTS5 + access_log
│  .index.md        │  ← 主索引 (200 行上限)
│  .relations.json  │  ← 双向关系图谱
└──────────────────┘
         │
         ▼
┌──────────────────┐
│   retrieval/      │  ← BM25 + 向量 + 裁判 + 热度
│   hybrid.py       │
└──────────────────┘
```

---

## 4. 文件格式规范

### 4.1 记忆文件（`~/.mnemosyne/memory/{前缀}-{名称}.md`）

```markdown
---
description: 该文件用途的一句话描述
tags: [标签1, 标签2]
status: active            # active | dormant | archived
created: 2026-04-29
updated: 2026-04-29
entry_count: 3
needs_compact: false
---

## [2026-04-29T17:30] {id: 20260429-1730-a1b2c3} #标签1 #标签2 #source:chat #confidence:0.95
自包含的事实，1-3 句话。无需上下文即可阅读。

## [2026-04-29T18:00] {id: 20260429-1800-d4e5f6} #标签3 #superseded-by:20260429-1900-g7h8i9
~~已被取代的旧信息。~~

## [2026-04-29T19:00] {id: 20260429-1900-g7h8i9} #标签3
替换上述旧条目的更新信息。
<!-- supersedes: 20260429-1800-d4e5f6; reason: 用户改变了偏好 -->
```

**条目标题格式**: `## [{ISO-时间戳}] {id: YYYYMMDD-HHMM-xxxxxx} #标签1 #标签2 [#source:类型] [#confidence:0.XX]`

**ID 格式**: `YYYYMMDD-HHMM` + 6 位十六进制字符，来自 `blake2s(os.urandom(8), digest_size=3)`。同一分钟内碰撞概率 < 0.1%。

**Supersede 语义**: 旧条目正文包裹在 `~~...~~` 中，旧标题标记 `#superseded-by:{新id}`，新条目追加在末尾。不删除任何内容 — 时间线保持完整。

### 4.2 索引文件（`~/.mnemosyne/memory/.index.md`）

```markdown
<!-- rebuilt: 2026-04-29T17:00:00+00:00 -->

- [用户资料](user-profile.md) — 用户身份、技术背景、所在地
- [用户偏好](user-preferences.md) — 沟通风格、工具选择、工作习惯
- [Hermes Agent](tool-hermes-agent.md) — AI Agent 框架配置与集成
```

**格式**: 每行 = `- [人类可读标题](相对/路径) — 一句话 L1 摘要`

**硬限制**: 200 行，25 KB。超出则触发 `needs_compact`。

### 4.3 分层文件（每个目录下）

- **L0** — `.abstract.md`: 一句话（~20 tokens）。用于索引行和快速扫描。
- **L1** — `.overview.md`: 3-5 段（~200 tokens）。适合 Agent 上下文窗口。
- **L2** — 完整 `.md` 文件: 全部内容。唯一的真实数据源。

### 4.4 关系文件（`~/.mnemosyne/memory/.relations.json`）

```json
{
  "mem_20260429_abc123": [
    {
      "source_id": "mem_20260429_abc123",
      "target_id": "mem_20260429_def456",
      "rel_type": "derived_from",
      "reason": "从关于 Hermes Agent 配置的对话中提取",
      "resource_uri": "tool-hermes-agent.md",
      "created_at": "2026-04-29T17:30:00+00:00"
    }
  ]
}
```

---

## 5. 检索架构

### 5.1 策略

| 策略 | 描述 | 速度 | 质量 | 依赖 |
|----------|-------------|-------|---------|-------------|
| `bm25` | FTS5 关键词搜索 | <5ms | 精确匹配好 | 无 |
| `vector` | TF-IDF 余弦相似度 | <20ms | 语义匹配好 | `numpy` |
| `recent` | 时间顺序反馈 | <3ms | "最新动态"好 | 无 |
| `hybrid` | BM25 + 向量 + 热度 | <50ms | 综合最佳 | `numpy` |
| `judge` | LLM 相关性选择 | 500ms-2s | 模糊查询最佳 | `litellm` |

### 5.2 混合评分

```
综合评分 = bm25评分 × 0.4 + 向量评分 × 0.3 + 热度评分 × 0.3
```

其中:
- `bm25评分`: 来自 FTS5 的归一化 BM25 排名
- `向量评分`: 来自 TF-IDF（或 OpenAI 嵌入）的余弦相似度
- `热度评分`: `sigmoid(log1p(访问次数)) × exp(-ln(2) × 距今天数 / 半衰期天数)`

### 5.3 LLM 裁判 Prompt 模式

完全遵循 Claude Code 的模式:

1. 构建清单: `[前缀] 文件名: 描述`
2. 发送给 LLM 并附查询: "选出最相关的 top 5 个文件"
3. 解析响应: 提取文件名，验证是否在已知路径中
4. 回退: 如果 LLM 不可用，使用文件名关键词匹配

---

## 6. 提取管道

### 6.1 记忆分类

| 分类 | 前缀 | 示例文件 | LLM Prompt 触发条件 |
|----------|--------|-------------|-------------------|
| 用户资料 | `user-` | `user-profile.md` | 身份、背景、技能栈 |
| 用户偏好 | `user-` | `user-preferences.md` | 习惯、工具选择、沟通风格 |
| 项目 | `project-` | `project-mnemosyne.md` | 项目细节、技术栈、决策 |
| 工具 | `tool-` | `tool-cursor.md` | 软件配置、特性、API |
| 人物 | `person-` | `person-alice.md` | 用户与之互动的人 |
| 主题 | `topic-` | `topic-rust-async.md` | 知识领域、学习领域 |
| 组织 | `org-` | `org-deepseek.md` | 公司、团队、机构 |
| 事件 | `event-` | `event-2026-04-29.md` | **仅 S2 reducer 写入 — 提取器绝不写这里** |

### 6.2 可推导性原则（来自 Claude Code）

提取器 prompt 明确教导 LLM 跳过:
- 代码模式、文件路径、git 历史（可从仓库推导）
- 调试方法、堆栈跟踪（临时性的）
- CLAUDE.md / AGENTS.md 重复内容
- 短暂任务细节、一次性事件

只保存无法仅从项目状态重建的内容。

### 6.3 置信度评分

| 等级 | 范围 | 含义 |
|------|---------|---------|
| 高 | 0.9–1.0 | 用户明确陈述或反复观察 |
| 中 | 0.7–0.89 | 单次会话的强信号 |
| 低 | 0.5–0.69 | 弱信号，需要确认 |
| 跳过 | <0.5 | 不值得记录 |

---

## 7. 生命周期管理

### 7.1 热度评分

```python
def compute_hotness(访问次数: int, 最后访问: str, 半衰期天数: float = 7.0) -> float:
    频率 = 1.0 / (1.0 + math.exp(-math.log1p(访问次数)))  # sigmoid
    距今天数 = (现在 - 最后访问).days
    新近度 = math.exp(-math.log(2) * 距今天数 / 半衰期天数)
    return 频率 * 新近度
```

### 7.2 压缩

触发条件:
- `.index.md` 超过 200 行或 25 KB
- 记忆文件超过 `soft_limit_tokens`（20,000）
- 手动: `mnemosyne compact`

策略（Claude Code DreamTask 模式）:
1. **定位**: 读取文件，识别被取代/划删除线的条目
2. **收集**: 追踪替换链
3. **整合**: 使用 LLM 将事实合并到后续条目
4. **修剪/索引**: 验证 ≤5% 名词短语损失，重写文件，重建 FTS

### 7.3 状态生命周期

```
active ──(超过 30 天未使用)──► dormant ──(手动)──► archived
  │                                                      │
  └────────────────(手动)────────────────────────────────┘
```

---

## 8. 接口规范

### 8.1 CLI

```bash
# 核心 CRUD
mnemosyne write   --path "user-preferences.md" --content "用户偏好 X" --tags "偏好,工作"
mnemosyne read    --path "user-preferences.md" [--tail 10] [--json]
mnemosyne search  "查询" [--strategy bm25|hybrid|recent] [--top 10] [--json]

# 管理
mnemosyne list              [--json]
mnemosyne status
mnemosyne index             [--json]
mnemosyne rebuild-index
mnemosyne rebuild-memory-index

# 智能
mnemosyne extract --messages-file 对话.json [--json]
mnemosyne compact

# MCP（独立入口点）
mnemosyne-mcp --transport stdio|streamable-http
```

### 8.2 Python SDK

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()

# 写入
条目id = m.write("user-preferences.md", "用户偏好深色模式。",
                tags=["偏好"], source="chat", confidence=0.95)

# 读取
结果 = m.read("user-preferences.md", tail_n=5)

# 搜索
命中 = m.search("深色模式", strategy="hybrid")

# 取代（更新）
m.supersede("user-preferences.md", 旧条目id,
            "用户现在偏好浅色模式。", reason="用户改变了偏好")

# 管理
m.rebuild_index()
文件列表 = m.list_files()
```

### 8.3 MCP 工具

| 工具 | 类型 | 描述 |
|------|------|-------------|
| `list_memories` | 读取 | 列出所有记忆文件及描述 |
| `read_memory` | 读取 | 读取记忆文件，支持时间/标签/尾部过滤 |
| `search` | 读取 | BM25 或混合搜索 |
| `recent_activity` | 读取 | 时间顺序反馈 |
| `get_context` | 读取 | 组合索引 + 最近快照 |
| `write_memory` | 写入 | 创建或追加条目 |
| `supersede_memory` | 写入 | 更新现有条目 |

---

## 9. 配置

```toml
# ~/.mnemosyne/config.toml

[models.default]
model = "deepseek/deepseek-chat"
# api_key = "sk-..."

[models.extractor]
# 继承自 default。为提取指定模型时可覆盖。

[models.compact]
# 继承自 default。为压缩指定模型时可覆盖。

[store]
soft_limit_tokens = 20000
hard_limit_tokens = 50000

[retrieval]
default_top_k = 10
strategy = "hybrid"
bm25_weight = 0.4
vector_weight = 0.3
hotness_weight = 0.3
hotness_half_life_days = 7.0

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
```

---

## 10. 安装与依赖

### 10.1 核心（始终必需）

```bash
pip install mnemosyne
```

依赖: `typer`, `rich`, `python-frontmatter`, `httpx`, `pydantic`

### 10.2 可选扩展

```bash
pip install mnemosyne[mcp]        # MCP 服务器 (mcp>=1.0)
pip install mnemosyne[vector]     # 向量搜索 (numpy, openai)
pip install mnemosyne[extractor]  # LLM 提取 (litellm)
pip install mnemosyne[compact]    # LLM 压缩 (litellm)
pip install mnemosyne[all]        # 全部安装
```

---

## 11. 对比矩阵

| 特性 | Claude Code | OpenViking | OpenChronicle | Mem0 | Hermes | **Mnemosyne** |
|---------|-------------|------------|--------------|------|--------|---------------|
| 存储格式 | Markdown 文件 | Markdown + VikingDB | Markdown + SQLite | 向量 + 图 | 键值对 | **Markdown + SQLite** |
| 索引系统 | MEMORY.md | 目录树 | 无 | 图索引 | 无 | **.index.md（200 行上限）** |
| 内容分层 | 无 | L0/L1/L2 | 无 | 无 | 无 | **L0/L1/L2** |
| 检索 | LLM 裁判 | 向量 + 目录递归 | BM25 FTS5 | 向量 + GraphRAG | 无 | **BM25 + 向量 + 裁判 + 热度** |
| 版本管理 | 覆盖 | 提取 + 合并 | Supersede | 智能去重 | 覆盖 | **Supersede（删除线）** |
| 热度评分 | 无 | sigmoid × exp(-λt) | 无 | 衰减 | 无 | **sigmoid × exp(-λt)** |
| 关系图谱 | 无 | .relations.json | 无 | GraphRAG | 无 | **.relations.json + SQLite** |
| 提取管道 | extractMemories.ts | MemoryExtractor + Deduplicator | 分类器 LLM | 自动提取 | 无 | **MemoryExtractor（工具调用）** |
| 压缩 | DreamTask 夜间 | 无 | compact.py | 无 | 无 | **LLM 合并 + 5% 事实保护** |
| 屏幕感知 | 无 | 无 | AX Tree 捕获 | 无 | 无 | **适配器就绪（可选）** |
| MCP 服务器 | 无（内部） | 通过 AGFS | 只读（4 个工具） | REST API | 内部 | **读写（7 个工具）** |
| Agent 无关 | 否（仅 CC） | 是（文件系统） | 是（MCP） | 是（API） | 否（仅 Hermes） | **是（FS + CLI + MCP + SDK）** |
| 本地优先 | 是 | 部分（云数据库） | 是 | 否（平台） | 是 | **是** |
| Python 原生 | 否（TypeScript） | 是 | 是 | 仅 SDK | 是 | **是** |
| 可发布 | 否 | 是 | 是 | 仅平台 | 否 | **是（`pip install`）** |

---

## 12. 路线图

### v0.2 — 生产加固
- [ ] 完整测试套件（100+ 测试覆盖所有模块）
- [ ] 配置验证 + 错误信息
- [ ] CLI 自动补全（bash/zsh/fish）
- [ ] 性能基准测试（BM25 vs 向量 vs 混合）

### v0.3 — 增强检索
- [ ] 持久化向量索引（通过 `hnswlib` 或 `faiss` 实现 HNSW）
- [ ] 混合结果的交叉编码器重排序
- [ ] 查询扩展 + 拼写纠正

### v0.4 — 多 Agent 与多用户
- [ ] 工作区隔离（`memory/{workspace}/`）
- [ ] 团队记忆同步（Claude Code `teamMem` 模式）
- [ ] 访问控制 + 审计日志

### v0.5 — 屏幕感知
- [ ] macOS AX 捕获适配器（复用 OC 的 `mac-ax-watcher`）
- [ ] 截图转文本管道
- [ ] 应用特定的上下文解析器

### v1.0 — 稳定发布
- [ ] PyPI 发布
- [ ] 全面的文档站点
- [ ] 从 OpenChronicle / Mem0 迁移的工具
- [ ] 自定义提取器 / 检索器的插件系统

---

## 13. 参与贡献

所有参考项目的源代码位于：

- Claude Code: `/Users/bamboo/Githubs/TEST/claude-code-main/`（TypeScript，Anthropic 内部）
- OpenViking: `/Users/bamboo/Githubs/BambooTrader/library/OpenViking/`（Python，字节跳动/火山引擎）
- OpenChronicle: `/Users/bamboo/.hermes/OpenChronicle/`（Python，MIT 许可证）
- Hermes Agent: `/Users/bamboo/.hermes/`（Python，Nous Research）

在增强 Mnemosyne 时，请参考第 2 节中的源路径查找原始实现。
