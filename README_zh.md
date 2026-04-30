<div align="center">

# Mnemosyne

**Agent 原生、本地优先的认知基础设施**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-green.svg)](https://python.org)
[![Status: v1.0.0rc1](https://img.shields.io/badge/Status-v1.0.0rc1-orange.svg)](#)

[English](README.md) · [中文](README_zh.md) · [한국어](README_ko.md)

</div>

---

## 是什么

你给一个 agent 一个记忆存储。Mnemosyne 将其存储为 `~/.mnemosyne/` 下的纯 Markdown 文件，由 git 版本控制，SQLite + FTS5 索引纯粹作为派生物存在。每次替换都保留历史；每次检索决策都是可审计的；每一个信号源——聊天、屏幕捕获、日志尾部——都流经一条统一的管道。Token 成本是第一类 API 参数。

**这不是另一个 memory 库，而是 agent 的认知底座。**

---

## 为什么是 Mnemosyne

### 🧬 Memory-as-source-code

Markdown + git。Agent 和人类共享工件。Commits 遵循 `memory:` 前缀规范；完整 git 取证支持。存储是代码意义上的：可读、可版本化、可审计。

### 🔬 Supersede 而非 overwrite

更新一条记忆不会删除旧版本——新条目通过 `superseded_by` 指针链回前任，旧文本以 `~~strikethrough~~` 形式保留在文件中。`m.history.why(query)` 回溯整条链到最初的写入，返回带置信度的 `EvidenceLink`。没有"它从哪儿来的"这种悬念——一切可追溯。

### 🌗 Plain text is canonical

SQLite 是派生的。`m.fsck()` 强制执行 5 个不变式；`m.reindex(from_markdown=True)` 在秒内重建。Markdown 是真相的唯一源头。

### 🪞 Index is contract

`.index.md` 是 agent 每次运行都要读的 TOC，200 行上限。`m.context.bootstrap(budget_tokens=N)` 返回预算适配的 prompt。Index 定义了 agent 必须了解的内容。

### 🧠 Token cost is first-class

`m.search(..., max_tokens=1500)` 返回按层级适配 (L0/L1/L2) 的结果。不是"返回所有匹配"，而是"返回预算内最高质量的结果"。Token 是约束，不是事后想法。

---

## 快速开始

### 方式一：手动配置

```bash
git clone https://github.com/<your-github-username>/mnemosyne.git
cd mnemosyne

# 零配置（TF-IDF + BM25，无需 API key）
pip install mnemosyne

# 推荐（sentence-transformers + LLM 提取 + MCP）
pip install "mnemosyne[all]"

# 自动创建 ~/.mnemosyne/ + git 仓库 + SQLite
mnemosyne status

# 写入记忆
mnemosyne write --path "user-preferences.md" \
                --content "用户偏好标签制式" \
                --description "编辑器偏好设置"

# 搜索（默认：agentic auto router）
mnemosyne search "标签"

# 为 agent 生成预算适配的 bootstrap prompt
mnemosyne bootstrap --budget 2000
```

### 方式二：Claude Code 一键执行

将以下内容直接粘贴到 [Claude Code](https://claude.ai/claude-code)：

```
Clone https://github.com/<your-github-username>/mnemosyne and register it as an MCP server in my Claude Desktop. 
Then show me how to use m.search() and m.context.bootstrap() in an agent loop.
```

Claude Code 将自动克隆仓库、启动 MCP server、并演示如何在 agent 系统 prompt 中集成 Mnemosyne。

### 方式三：如果你是 Agent

将 Mnemosyne 注册为你的技能库中的一项技能。当用户表达以下需求时触发：

- "记住这件事"、"保存这个信息"
- "我刚才决定了 X"、"更新我的偏好"
- "查询历史记录"、"我之前提过什么关于 Y 的"
- "刚刚发生了什么"、"最近的活动"

**仓库地址：** `https://github.com/<your-github-username>/mnemosyne`

---

## 核心技术与创新

### Agentic auto router — 三信号自适应升级

v0.3 起默认搜索策略。决策树按查询形态选择初始策略（temporal → recent, ≤2 tokens → bm25, 其他 → hybrid），然后评估结果信号：

| 信号 | 条件 | 动作 |
|------|------|------|
| **zero** | n = 0 | 丢弃谓词重试 hybrid；仍为空则回退 recent |
| **few** | n < 3 | expand_relations += 1 |
| **flat** | s2/s1 ≥ ratio_threshold (0.83) | LLM judge 重排 top-3（如果模型已配置） |
| **healthy** | 其他 | 原样返回 |

每次决策记录在 `RetrievalResult.metadata`：initial_strategy, escalated, escalation_path, final_strategy, confidence, total_latency_ms。

评测基线（recall@5 / MRR / mean_ms）：
- bm25: 0.60 / 0.32 / 0.5ms
- hybrid: 0.60 / 0.32 / 0.5ms  
- recent: 0.27 / 0.00 / 0.6ms
- auto (ratio=0.83): 0.60 / 0.32 / 2.0ms

**为什么重要：** 固定策略是猜测；自适应路由加上可审计的决策是基础设施。

### Token-budgeted retrieval — L0/L1/L2 三层 + 贪心填充

每个条目有 3 个层级：L2 完整体（通常 2000+ 令牌）、L1 结构化概览（~200 令牌）、L0 摘要（~20 令牌）。缓存在 `.tiers/{entry_id}.l0.md` / `.l1.md`，LLM 或确定性生成。

算法：从顶部贪心填充——排名最高的获得 L1；预算紧张时降级为 L0；都装不下则丢弃。每个结果的 `tier_used` 字段告诉 agent 它得到了什么。

**为什么重要：** Token 预算是真实约束。返回"所有匹配"如果它们装不进 prompt 就没有用。

### Source 协议 — 所有信号统一管道

4 个方法协议：`Observation` dataclass + `Sink` Protocol + `Source` Protocol + `Daemon` 监督者（每源一线程，指数退避，max-failure 禁用）。

内置 `MnemosyneSink` 做跨源去重（滚动 1 小时指纹窗口）→ 按源渲染内容 → 解析目标文件（7 前缀或日常汇总）→ `m.write(...)` 通过与手动写入相同的管道。

内置 `LogTailSource` 尾部任何日志文件——适用于任何平台。`mnemosyne-source-mac` 兄弟包提供 Swift 支持的屏幕捕获；这是**唯一我们显式继承 OpenChronicle 的地方**——我们 vendor OC 的可访问性树捕获，改造其调度器以通过 `Sink.observe()` 发出。**Mnemosyne 的改进**：统一的 Source 协议意味着屏幕捕获是众多信号源之一（日志、聊天、浏览器……）都流经相同的检索/取证/索引管道；OC 的屏幕捕获住在单独的 FTS 表和单独的 MCP 工具中。

**隐私优先**：截图字节默认关闭（仅结构化无障碍文本流动）。4 个接触点可见性：启动横幅、`mnemosyne sources health` JSON、config.toml 注释、docs/privacy.md。

**为什么重要：** 任何值得捕获的信号都应该是可搜索的、替换追踪的、取证可调试的。协议使"任何源成为记忆"成为契约，而非事后想法。

### Provenance forensics — 三个调试视角

**`m.history.why(query)`** — 对每个 FTS5 命中，沿 `superseded_by` 链回溯到最初写入，返回 `EvidenceLink` 记录（matched_entry、evidence_chain、original_source_entry、confidence）。Agent 给了过时答案时，第一步就是 `why`。

**`m.history.as_of(date)`** — `git rev-list --until=<date>` 定位最近提交，`ls-tree` 遍历该 SHA 下的 markdown blobs，返回 `MemorySnapshot` 含 sha + `degraded` 标志（`allow_degraded=True` 时若该日期无提交，退化为时间戳过滤）。把记忆当 git 仓库 — 因为它就是 git 仓库。

**`m.history.provenance(entry_id, max_depth=5)`** — 完整 `ProvenanceTree`：supersede 链 + `derived_from` + `references`，BFS 带循环检测。给一个 entry id，回放它的整个出生过程。

**为什么重要：** 多数 memory 系统答错的时候你只能怪 LLM 幻觉。Mnemosyne 让你区分"模型胡说"和"记忆里就这么写的"——后者你能定位到具体写入操作、具体来源、具体时间点。这是 debug 友好性，也是 audit 友好性。

---

## 架构概览

```
~/.mnemosyne/
  config.toml                    ← 配置（模型、策略、源）
  index.db                       ← SQLite + FTS5（派生；.gitignore'd）
  .git/                          ← 自动初始化；commits 使用 'memory:' 前缀
  .relations.json                ← 双向图伴侣（在 git 中）
  memory/
    .index.md                    ← 200 行上限；agent 的必读 TOC
    user-*.md                    ← 7 前缀平面命名空间
    project-*.md
    tool-*.md
    topic-*.md
    person-*.md
    org-*.md
    event-YYYY-MM-DD.md          ← 日常汇总（混合源）
    .tiers/                      ← L0/L1 缓存（gitignore'd）
      {entry_id}.l0.md           ← ~20 令牌，一句话
      {entry_id}.l1.md           ← ~200 令牌，结构化概览
  sources/                       ← 源私密档案（gitignore'd）
    <name>/raw/
```

6 个强制不变式：7 前缀平面命名空间、markdown 规范、SQLite 派生、.index.md ≤200 行、原子 os.replace 写入、源私密存档 gitignore。

---

## CLI

```
write read list status                       (CRUD)
search [--strategy auto|bm25|hybrid|recent]
       [--source-filter X] [--max-tokens N] [--expand-relations N]
fsck export reindex                          (存储不变式)
diff commit log                              (git 包装)
bootstrap expand                             (令牌预算上下文)
why as-of relate                             (取证 + 关系)
extract compact warm-tiers                   (intelligence: 提取/压缩/缓存预热)
sources list|health|start|stop               (信号源)
screen --watch                               (Mac 屏幕捕获；兄弟包)
migrate from-openchronicle PATH              (移植 OC 存储)
migrate from-hermes PATH                     (移植 Hermes 存储)
eval                                         (检索基准)
```

完整参考：`mnemosyne <cmd> --help`。

---

## MCP — 接入任何工具使用 Agent

```bash
mnemosyne-mcp                                 # stdio（默认）
mnemosyne-mcp --transport streamable-http
```

8 个 MCP 工具：list_memories, read_memory, search, recent_activity, get_context, write_memory, supersede_memory, why。

IDE 设置：
- **Claude Desktop** — examples/claude_desktop_setup.md
- **Cursor** — examples/cursor_setup.md
- **Continue** — examples/continue_setup.md

---

## 底层栈

- **存储**：Markdown 文件 + SQLite + **FTS5 BM25** 全文索引（扩展 source / confidence / superseded 列）
- **检索**：FTS5 BM25 + TF-IDF 向量（本地默认）/ sentence-transformers / OpenAI embeddings（可插拔）+ 热度评分（sigmoid × 新近度）+ 可选 LLM judge（auto router 的 flat 升级路径）
- **LLM 接入**：litellm（模型无关——Anthropic / OpenAI / DeepSeek / Ollama / 任何 litellm 兼容提供商）
- **版本管理**：原生 git，commit 前缀规范化（`memory: add/supersede/compact/source/batch`）
- **协议**：MCP（Model Context Protocol，Anthropic）

---

## 文档

- docs/architecture.md — 模块图、6 个不变式、分层图
- docs/storage.md — Markdown 格式 + supersede + fsck 契约
- docs/retrieval.md — auto router 决策树、谓词、自定义策略
- docs/history.md — 取证、why、as_of
- docs/extractor.md — 提取机制 + 调优
- docs/sources.md — Source 协议 + 自定义源菜谱
- docs/cli.md — 完整 CLI 参考
- docs/mcp.md — MCP 工具 + Claude Desktop / Cursor / Continue 设置
- docs/eval.md — 评测工具使用
- docs/migration.md — OC + Hermes 路径
- docs/privacy.md — 数据位置 + LLM 出口契约
- docs/roadmap.md — 延期积压含触发条件

---

## 示例

- examples/quickstart.py — 60 秒可运行演示
- examples/forensics_demo.py — why 和 as_of 用于幻觉考古
- examples/bootstrap_pattern.py — agent 循环中的 m.context.bootstrap()
- examples/log_tail_source_demo.py — 日志文件源端到端
- examples/custom_source_template.py — 编写自己的源
- examples/chat_extraction.py — 提取器演练
- examples/claude_desktop_setup.md / cursor_setup.md / continue_setup.md — IDE 菜谱

---

## 对标

|  | Mnemosyne | Mem0 | Letta/MemGPT | OpenChronicle | Claude Code memory |
| --- | --- | --- | --- | --- | --- |
| 本地优先 | ✅ | ⚠ (hosted-default) | ✅ | ✅ | ✅ |
| Markdown 规范化 | ✅ | ❌ (vector-canonical) | ❌ (DB-canonical) | ✅ | ✅ |
| git-based 取证 | ✅ | ❌ | ❌ | ⚠ partial | ❌ |
| Supersede 保留历史 | ✅ | ⚠ overwrite-default | ❌ | ✅ | ⚠ |
| Token 预算检索 | ✅ | ❌ | ⚠ (固定分层) | ❌ | ❌ |
| Agentic 自适应检索 | ✅ (auto router) | ❌ | ❌ | ❌ | ❌ |
| 可插拔信号源 | ✅ | ❌ | ❌ | ⚠ (仅 screen) | ❌ |
| MCP 原生 | ✅ | ⚠ via plugin | ⚠ 规划中 | ✅ | n/a |
| 零 API key 离线模式 | ✅ | ❌ | ❌ | ✅ | n/a |

差异在一致性：Mnemosyne 像对待代码一样对待记忆（审计线、纯文本、可派生性），像对待基础设施一样对待检索（类型化扩展、评测工具、可调试决策）。

---

## 路线图

- **v0.2** — 基础架构：tiers、context、provenance、fsck、namespace facade ✅
- **v0.3** — agentic auto router、关系图扩展、token 预算、4 个扩展点 ✅
- **v0.4** — Source 协议、daemon、LogTailSource、OC 迁移、macOS CI ✅
- **v1.0-rc1（当前）** — 完整文档站点、IDE 集成菜谱、Hermes 迁移、对标矩阵、可发布候选 ✅
- **v1.0 GA** — 待 rc1 充分 soak 后打 tag；PyPI trusted publishing 由仓库所有者配置
- **v1.x** — 见 [docs/roadmap.md](docs/roadmap.md)（反思循环、记忆契约测试、hooks、多 agent provenance、9 个尚未覆盖的检索维度等，每项都有显式触发条件）

---

## 许可证

MIT. 见 [LICENSE](LICENSE)。
