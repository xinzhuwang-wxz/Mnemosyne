<div align="center">

# Mnemosyne

**Agent-native cognitive infrastructure**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-green.svg)](https://python.org)
[![Status: v1.0.0rc1](https://img.shields.io/badge/Status-v1.0.0rc1-orange.svg)](#)

[English](README.md) · [中文](README_zh.md) · [한국어](README_ko.md)

</div>

---

## Mnemosyne 是什么

让 agent 真正"记住"过去几个月里你们说过的话、做过的决定、积累过的偏好——这件事至今没有标准答案。

随着 agent 被期望承担越来越长期、越来越深度的任务（连续几天的项目、跨会话的助理、与你工作模式深度耦合的搭档），"记忆 = 不可调试黑盒"就成了天花板。

Mnemosyne 的思路是：把"agent 的记忆"当成一种**基础设施**来设计——像 git、像 SQLite、像编译器一样的底座。它不是某个产品里的"记忆功能"，而是任何 agent 都能接入、能掌控、能在出错时被精确诊断的底层。

这就是所谓 **agent-native cognitive infrastructure**——记忆不再是黑盒里某种神秘的状态，而是 agent 和你共享的、可读可改可审计的认知底座。

---

## 为什么是 Mnemosyne

要让记忆配得上"基础设施"这个词，得先说清楚基础设施和功能的差别。功能可以隐藏实现细节、可以绑定平台、可以"反正能用就行"。基础设施不行——它必须经得起被检视、被替换、被审计、被搬迁。下面三个设计选择决定了 Mnemosyne 的"基础设施"质感。

### 🧬 记忆即源码

多数 memory 系统把记忆藏在数据库里——你看不到、改不了、回退不了。Mnemosyne 反过来：**记忆就是源码**。

每条记忆是一个 Markdown 文件，遵循 7 个统一前缀（`user-` / `project-` / `tool-` / `topic-` / `person-` / `org-` / `event-`）；每次写入、更新、合并都是一次 git commit，commit message 用规范前缀。你和 agent 共享同一份源——你能直接打开 `.md` 编辑，agent 下一次读就看到了；agent 写入的内容你能用 `git diff` 审查；分支、回退、合并这些工程实践全都开箱可用。

记忆从此不是黑盒，而是一份你完全掌控的代码仓库。**这是基础设施第一条标准：可读、可改、可审计。**

### 🔬 Supersede 而非 overwrite

多数 memory 系统更新即覆盖：你今天告诉 agent "我喜欢宋雨琦"，它立刻忘了昨天说过 "我喜欢 XXX"。Mnemosyne 不这么做——它把新旧记忆**链接起来**。

旧版本不会消失，它以删除线形式留在原文件中，并通过指针指向继任者。任何时刻你都能问："这条记忆是怎么演化到今天的？"——系统沿着替换链一路回放到最初的写入，每一跳都有时间、来源、置信度。

这个看似简单的设计带来一个关键能力：**当 agent 答错了，你能区分"模型在胡说"和"记忆里就这么记的"。** 后者可以精确定位到哪次写入、什么时候、来自哪里。**这是基础设施第二条标准：历史保留，可调试。**

### 🌗 源是 Markdown，派生层可重建

把仓库 clone 到新机器，跑一次重建命令——SQLite 索引、向量缓存、tier 缓存秒级重生。理由很简单：**这些都不在 git 里**。

很多记忆系统把数据库当权威，导出文件只是副产物；Mnemosyne 反过来：Markdown 是权威，所有派生层都是一次性的、可丢弃的、可重建的。一致性检查命令会强制验证这个不变式——派生层和源不一致时，问题永远在派生层。

好处是显著的：搬家、备份、协作、审计——你只需要带走那些 `.md` 文件就够了。没有数据库导出导入的烦恼，没有跨机器格式不兼容的风险，更没有因为索引损坏而丢失记忆的可能。**这是基础设施第三条标准：可重建、可迁移、不绑定平台。**

---

## 核心技术与创新

三个 "显化" 决定了 Mnemosyne 是基础设施。下面三个能力则决定了它是个**好用的**基础设施——不是只会存东西的档案柜，而是 agent 真正能用起来的认知底座。

### 自适应检索 — 多信号融合 + 决策可审计

**底层技术栈**：BM25（SQLite FTS5，`unicode61 + remove_diacritics` tokenizer）+ 向量相似度（TF-IDF / sentence-transformers / OpenAI embeddings，三选一可插拔）+ 访问热度（sigmoid × recency 衰减）+ 关系图扩展（沿 `derived_from` / `references` / `supersedes` 做带衰减 BFS）+ 可选 LLM 裁判（litellm，model-agnostic）。

Mnemosyne 不让用户去选检索策略——而是**让 agent 自己选，跑一次，再自己诊断结果**，必要时 retry。具体地：

- **阶段 1：策略选择**（O(1) 启发式）—— 含时间词的查询走 `recent`；短关键词查询走 `bm25`；其他走 `hybrid`（BM25 / 向量 / 热度的加权融合）。
- **阶段 2：执行 + 诊断** —— 跑一次后计算四个结构化信号：`zero`（无结果）、`few`（结果稀疏）、`flat`（前几名得分挤在一起）、`healthy`（其他）。
- **阶段 3：按信号升级**：
  - `zero` —— 多半是过滤太严，丢掉 predicate 重跑 hybrid；仍为空则 `recent` 兜底
  - `few` —— 信号稀疏，沿关系图 BFS 多走一跳，带衰减
  - `flat` —— 前几名得分挤在一起分不清，调 LLM 裁判重排前 K；模型未配置时保持原顺序
  - `healthy` —— 直接返回

权重与阈值（hybrid 加权、`auto_ratio_threshold`、`relation_decay` 等）走 `[retrieval]` config，默认值在 30 query × 127 entry 的内部 benchmark 上 A/B sweep 过。

**每一次决策都写进 `RetrievalResult.metadata`**——`initial_strategy` / `escalated` / `escalation_path` / `final_strategy` / `confidence` / `total_latency_ms` 全部留痕。检索从此不是黑盒，而是可重现、可审计的过程。

**怎么不让"想第二次"拖慢 agent**——这是 agentic 检索最现实的顾虑：诊断+升级听起来好，但每次查询都来一遍 LLM 调用，agent 就转死了。Mnemosyne 的策略：

- **快路径全本地**：BM25（SQLite FTS5）是单次原生 query，亚毫秒；TF-IDF 向量在 numpy 内存里算；热度评分是 SQL 上的标量计算。三者无网络依赖。
- **诊断本身是 O(1)**：拿到结果只做长度检查 + 前两名得分比较，不引入额外 retrieval。
- **升级是按需触发，不是必经路径**：`healthy` 直接返回；`zero` / `few` 的升级也是本地操作（重跑 SQLite + 关系图 BFS），不调网络。
- **LLM 裁判只在 `flat` 信号 AND 模型已配置时才触发**——没接 LLM 时 flat 路径自动短路保持原顺序，零延迟开销；接了 LLM 时也只对前 K（默认 5）做重排，token 量极小。
- **元数据缓存**：tier token 数 / 关系图邻接 / FTS5 schema 全部惰性缓存，热路径不重复初始化；`fts.connect()` 也加了 per-path Python 锁避免多 source 并发时 SQLite setup race。
- **可观测**：`total_latency_ms` 写在 metadata 里，哪条路径在拖慢一眼看出。

**评测基线**（30 query × 127 seed entries 内部 benchmark）：

| 策略 | recall@5 | MRR | mean_ms |
|---|---|---|---|
| BM25 | 0.60 | 0.32 | 0.5 |
| Hybrid | 0.60 | 0.32 | 0.5 |
| Recent | 0.27 | 0.00 | 0.6 |
| **Auto (ratio=0.83)** | **0.60** | **0.32** | **2.0** |

Auto 平均 2 ms 的开销已经包含了诊断 + 偶尔的关系图扩展。**与最优固定策略 recall / MRR 持平**——这是预期。auto 的价值在**真实查询分布的边缘 case**（零结果 / 过滤太严 / 得分接近）上能稳定接住，而固定策略会在这些 case 上失败。

**扩展点**：自定义策略走 `@register_strategy("name")` 装饰器；Predicate 协议（runtime_checkable）接受任意 `(result: dict) -> bool` 过滤器组合，内置 `SourceIs` / `PathContains` / `After` / `MinConfidence`。

### 任何信号都能成为记忆 — 一个协议接通所有源

记忆不应该只来自人手写。屏幕在看什么、终端跑什么、agent 自己做了什么——这些都是值得长期记住的信号。但每接一个新信号源都得从头写一遍：捕获、去重、模板化、写入——重复造轮子。

Mnemosyne 提出一个最小协议：信号源只负责生成 "Observation"（一次结构化观察）。剩下的事——跨源去重、按源渲染内容、解析目标文件、写入主管道、建立索引、维护关系图——由统一的 Sink + Daemon 完成。

结果是：**写一个新信号源只需要 30 行代码**。屏幕捕获、聊天提取、邮件爬虫、metric 流——全都流入同一条管道，享受同样的去重、检索、历史追溯。

> 屏幕捕获那一块，我们站在了 OpenChronicle 的肩膀上——它在 macOS 上的无障碍树捕获非常成熟，我们的兄弟包 `mnemosyne-source-mac` 直接 vendor 了它的 Swift 二进制。**差别在于**：OpenChronicle 把屏幕信号关在自己独立的索引和工具里；Mnemosyne 把屏幕视为众多信号源中的一个，所有信号通过同一管道，享受同一套检索和取证能力。

**隐私默认**：屏幕截图字节是关闭的——默认只有结构化无障碍文本流入。这个默认在 4 个地方明示，避免"用户以为关了，其实开着"的失败模式。

### 取证级历史 — agent 答错时，找到为什么

多数 memory 系统在 agent 答错时，你只能怪 LLM 幻觉。Mnemosyne 给你三个调试视角：

**追溯一条记忆的来源链。** 给一个查询，系统找到当前最相关的记忆，然后沿着替换链回放到最初的写入——每一跳都有时间、来源、置信度。你能立刻看出："这是 agent 上周从屏幕捕获里提取的，之后没人改过" 还是 "这条已经被三次更新覆盖，最初的版本是相反的"。

**回到任意时刻的状态。** 通过 git 历史，系统能精确重建任何过去时刻的整个记忆库——不是"我记得当时大概是这样"，而是逐字节准确的快照。

**沿派生关系回放出生过程。** 一条记忆可以是另一条的派生、引用或继任者。给一个 entry id，系统沿这些关系做遍历，回放它的整个"血统"。

**这三个视角的共同价值**：当 agent 给出过时或错误的答案时，你不再是猜"它从哪儿听来的"，而是直接定位到具体的写入操作、来源、时间点。Memory 库不再是答错时只能拍 LLM 的黑盒——它像代码仓库一样可调试、可审计。

---

## 快速开始

### 方式一：手动配置

```bash
git clone https://github.com/xinzhuwang-wxz/Mnemosyne.git
cd Mnemosyne

# 零配置（TF-IDF + BM25，无需 API key）
pip install -e .

# 推荐（向量检索 + LLM 提取 + MCP）
pip install -e ".[all]"

# 自动创建 ~/.mnemosyne/ + git 仓库 + SQLite
mnemosyne status

# 写入第一条记忆
mnemosyne write --path "user-preferences.md" \
                --content "用户偏好简洁的回复风格" \
                --description "沟通偏好"

# 检索
mnemosyne search "简洁"
```

### 方式二：Claude Code 一键执行

把下面这段直接贴给 [Claude Code](https://claude.ai/claude-code)：

```
Clone https://github.com/xinzhuwang-wxz/Mnemosyne, install it, and register
mnemosyne-mcp as an MCP server in my Claude Desktop config. Then walk me through
using it to remember decisions we make in this conversation.
```

Claude Code 会自动 clone、安装、配置 MCP，然后演示如何在对话里调用记忆工具。

### 方式三：如果你是 Agent

Clone 仓库到工作目录、`pip install -e .`，把 `mnemosyne-mcp` 注册为你的 MCP server，或直接用 Python SDK 接入。接好之后，记忆就成了你认知循环的一部分——开会话时调一次 bootstrap 拿到上下文，遇到值得记住的决定就写下来，给出可疑答案前先 why 一下追溯来源——这些都不需要用户开口。

**仓库地址：** `https://github.com/xinzhuwang-wxz/Mnemosyne`

---

## v2.0 — Agent 原生自动记忆

对于 Claude Code 用户，最简单的接入方式：

```bash
pip install mnemosyne
mnemosyne setup-claude-code
```

就这样。Mnemosyne 现在已接入 Claude Code 的会话生命周期：
- 对话开始：自动注入 bootstrap 上下文
- 每次对话轮次：追加笔记，α 蒸馏在达到阈值时自动触发
- 会话结束：最终 α 蒸馏 + 排空

对于 Python SDK 用户：

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()  # 自动迁移 v1 存储；注册调度器

with m.session(agent_id="my-agent") as s:
    boot = s.bootstrap()  # 注入到你的 system prompt
    for turn in agent.loop():
        s.observe_turn(content=turn.text)
    # 退出时自动排空 α；β dream 每 24 小时由调度器触发
```

三个存储层：
- `user/` — 跨项目的偏好设置（`m.remember(..., layer="user")`）
- `projects/<slug>/` — 每个项目的事实记录（从会话笔记自动蒸馏）
- `sessions/<sid>/` — 仅追加的对话日志（7 天后清理）

三个写入门控：权限白名单 · gitleaks 密钥扫描器 ·
置信度阈值。每次写入都会向 `~/.mnemosyne/.events.jsonl` 发送一个事件。

运行 `mnemosyne doctor` 可获取诊断报告。完整设计详见
`docs/superpowers/specs/2026-04-30-mnemosyne-v2-design.md`。

---

## 架构概览

```
~/.mnemosyne/
  config.toml                ← 配置（模型、策略、信号源）
  index.db                   ← SQLite + FTS5（派生层；不在 git）
  .git/                      ← 自动初始化
  .relations.json            ← 关系图（在 git 里）
  memory/
    .index.md                ← 200 行上限的目录索引（agent 必读）
    user-*.md                ← 7 前缀平面命名空间
    project-*.md / tool-*.md / topic-*.md / person-*.md / org-*.md
    event-YYYY-MM-DD.md      ← 日常汇总（混合源）
    .tiers/                  ← 摘要缓存（派生层；不在 git）
  sources/<name>/raw/        ← 信号源私有原始档案（不在 git）
```

几条核心不变式：

- 进 git 的都是 Markdown 文本，没有二进制和数据库
- 任何 SQLite / 缓存 / 索引都能从 Markdown 秒级重建
- 文件写入是原子的（`os.replace`），不会出现写到一半的状态
- 信号源的私有原始数据（包括可能的屏幕截图字节）不进 git

完整性可以通过一条命令验证：`mnemosyne fsck` 跑 5 项一致性检查，任何漂移会立刻报警并给出修复建议。

---

## CLI

```
write read list status                       (CRUD)
search [--strategy auto|bm25|hybrid|recent]
       [--source-filter X] [--max-tokens N] [--expand-relations N]
fsck export reindex                          (存储不变式)
diff commit log                              (git 包装)
bootstrap expand                             (token 预算上下文)
why as-of relate                             (取证 + 关系)
extract compact warm-tiers                   (intelligence: 提取 / 压缩 / 缓存预热)
sources list|health|start|stop               (信号源)
screen --watch                               (macOS 屏幕捕获；兄弟包)
migrate from-openchronicle PATH              (移植 OC 存储)
migrate from-hermes PATH                     (移植 Hermes 存储)
eval                                         (检索基准)
```

完整参考：`mnemosyne <cmd> --help`。

---

## MCP — 接入任何会调工具的 Agent

```bash
mnemosyne-mcp                                # stdio（默认，给 Claude Desktop / Cursor）
mnemosyne-mcp --transport streamable-http    # HTTP（给远程 agent）
```

8 个工具：`list_memories`、`read_memory`、`search`、`recent_activity`、`get_context`、`write_memory`、`supersede_memory`、`why`。

---

## 底层栈

- **存储**：Markdown 文件 + SQLite + **FTS5 BM25** 全文索引（带 `source` / `confidence` / `superseded` 列扩展）
- **检索**：FTS5 BM25 + TF-IDF 向量（默认本地，无 API key）/ sentence-transformers / OpenAI embeddings（可插拔）+ 热度评分（sigmoid × recency）+ 可选 LLM 裁判（自适应路由的"前几名分不开"升级路径）
- **LLM 接入**：litellm（model-agnostic —— Anthropic / OpenAI / DeepSeek / Ollama / 任何 litellm 兼容 provider）
- **版本管理**：原生 git，commit prefix 强制规范化（`memory: add` / `supersede` / `compact` / `source` / `batch`）
- **协议**：MCP（Model Context Protocol，Anthropic）

---

## License

MIT. 见 [LICENSE](LICENSE)。
