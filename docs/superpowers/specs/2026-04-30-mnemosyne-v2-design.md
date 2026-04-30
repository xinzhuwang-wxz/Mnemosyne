# Mnemosyne v2 — Agent-Native 自主记忆系统

**Status**: Draft（brainstorming 完毕，待 spec 评审）
**Date**: 2026-04-30
**Author**: Chin-Zhu Wang（与 Claude 协作）
**Scope**: 把 v1.0rc1 的"被动 MCP server + 显式调用"演进为"安装即用的、对 agent 与终端用户双重无感"的记忆系统
**Source of constraints**: `docs/suggest/Mnemosyne成熟度报告_20260430.md`
**Reference architecture**: `/Users/bamboo/Githubs/TEST/claude-code-main/src/{memdir, services/{SessionMemory, extractMemories, autoDream, compact, teamMemorySync}, hooks}` —— 本设计大量复用其经验证模式

---

## 0. 北极星指标与决策原则

**Agent-native 北极星**（v2 所有设计取舍的依据）：

1. **一次取回胜过多次试错** — agent 一次 query 拿到对的上下文，不必试三种检索策略
2. **freshness 信号清晰** — agent 知道哪些记忆可能过时，自己决定要不要 verify
3. **写入零打扰** — agent 不必显式 `write_memory`；该记的自然记下；记忆系统永不打断 agent 主对话
4. **不撒谎** — 返回的记忆永远带 provenance + confidence + freshness
5. **可恢复** — 失败可重试或回滚，不会污染存储
6. **容量可预测** — 上下文加载严格 token-budget，单次 LLM 成本带硬上限

**工程最佳实践**（同等优先）：

1. **数据是真理之源** — 所有进程通过磁盘协作，无内存共享、无消息队列
2. **故障隔离** — 任一组件崩溃不影响其他
3. **配置 over 代码** — 阈值、间隔、白名单都可调
4. **简单胜过聪明** — 能不调 LLM 就不调，能不加 daemon 就不加
5. **失败显式** — 拒绝静默吞错；事件日志全量记录
6. **向后兼容** — v1 SDK / MCP / 配置零迁移成本

---

## 1. 已确认的根决策（5 个根分叉）

| # | 问题 | 选择 | 含义 |
|---|---|---|---|
| Q1 | "无感"承载路径 | **D 双轨** | scheduler 函数 + SDK hooks（嵌入既有 v1 sources daemon，**不引入新守护进程**） |
| Q2 | host 覆盖优先级 | **A+C 必做，B 可做，D 不做** | Claude Code 深度集成 + Python SDK；MCP 接口预留；不做 CLI/脚本 |
| Q3 | 记忆分层 | **三层 user / project / session** | session 是 append-only 工作笔记；project/user 是结构化记忆 |
| Q4 | session→project 提升时机 | **D = 阈值蒸馏 + remember 快通道** | 阈值蒸馏避免长 session 大开销；remember 给"显式提醒"零延迟通道 |
| Q5 | 蒸馏算力形态 | **δ 分层** | 热路径 α 单次 LLM；冷路径 β mini agent loop |

---

## 2. 架构总览（§1）

### 2.1 进程拓扑

```
┌──────────────────────────────────────────────────────────────┐
│  Host Agent 进程（Claude Code / 自写 Python agent）           │
│  ┌────────────────────────────┐                              │
│  │ Python SDK (in-process)    │   ← 路径 C                    │
│  │  - Mnemosyne()             │                              │
│  │  - session() ctx manager   │                              │
│  │  - @posthook 装饰器        │                              │
│  │  - remember() 快通道       │                              │
│  │  - α 蒸馏 (litellm)        │                              │
│  └─────────┬──────────────────┘                              │
│            │ 读写共享 store                                   │
└────────────┼──────────────────────────────────────────────────┘
             │
       ┌─────┼──────────────────────────────┐
       │  ┌──▼──────────────────────────┐   │
       │  │   ~/.mnemosyne/             │   │  ← 共享数据层
       │  │     user/                   │   │  （3 个进程都读写）
       │  │     projects/<slug>/        │   │
       │  │     sessions/<sid>/         │   │
       │  │     .locks/                 │   │
       │  └──▲──────────────────────────┘   │
       │     │                              │
┌──────┼─────┼──────────────────────────────┼─────────────────┐
│  ┌───┴─────┴────┐    ┌─────────────────┴──────────────────┐ │
│  │ MCP server   │    │  Sources daemon (v1) + scheduler 嵌入 │ │
│  │ (路径 A/B)   │    │   - dream task (β mini agent)       │ │
│  └──────────────┘    │   - compact / freshness / prune     │ │
│                      └─────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────┘
```

### 2.2 关键不变量

- **数据层是真理之源**：所有进程通过 `~/.mnemosyne/` 协作；无 socket、无消息队列
- **守护进程是可选的**：缺它，dream/freshness 不会跑，但日常读写、对话级 hook 都正常
- **三个进程都遵守同一套写入白名单 + secret scanner**

### 2.3 数据流（一次完整对话）

```
SessionStart → bootstrap context（user + project freshness）
每轮 → append session/<sid>/notes.md（零 LLM）
阈值/SessionEnd → α 蒸馏 → write project/（一次 LLM）
remember(...) → 直写 project（任意时刻，跳过缓冲）

— 异步 —
scheduler.tick()（任意入口触发）:
  if 24h passed AND ≥5 sessions touched:
    β dream agent loop → consolidate / prune index
```

### 2.4 模块清单

**新增**（src/mnemosyne/）：
- `scheduler.py` — lock-file-as-mtime 调度
- `session.py` — `Session` + `SessionContextManager`
- `hooks.py` — `@posthook` / `session()` / `remember()`
- `dream.py` — β mini agent loop
- `freshness.py` — `memory_age()` / `freshness_text()`
- `secrets.py` — gitleaks 子集
- `permissions.py` — 写入路径白名单
- `integrations/claude_code.py` — settings.json hooks 安装

**修改**：
- `extractor.py` — 升为 α 引擎
- `compact.py` — 拆出"调度"语义（被 scheduler 调用）
- `context.py` — freshness 注入；按层 budget 分配
- `mcp_server.py` — 新增 `start_session` / `end_session` / `remember` / `consolidate_now`
- `config.py` — 新增 `[scheduler]` / `[hooks]` / `[secrets]` / `[layers]` / `[alpha]` / `[beta]` 段
- `cli.py` — 新增 `setup-claude-code` / `hook` / `events` / `doctor` 等
- `sources/daemon.py` — 主循环加 `scheduler.tick()`

---

## 3. 三层语义 + Session 生命周期（§2）

### 3.1 路径布局

```
~/.mnemosyne/
  user/                        # 跨项目，永久
    feedback_*.md
    user_role.md
    .index.md
  projects/<slug>/             # slug = abs(cwd) hash（与 claude-code 同构）
    memory/<topic>.md
    .index.md
    .fts.db
    .relations.db
  sessions/<sid>/              # 每 session 一份，append-only
    notes.md
    .cursor.json               # 蒸馏推进点
    .meta.json                 # host / agent_id / project_slug / started_at / ended_at
    .explicit_writes.jsonl     # agent 显式调 m.write 的记录（互斥用）
  .locks/
    daemon.lock
    dream.lock                 # mtime = lastConsolidatedAt
    project_<slug>.lock        # α / β / 显式写 互斥
  .events.jsonl                # 全局事件日志
  config.toml
  .migrated_v1                 # 迁移幂等标记
```

**决策**：默认住 `~/.mnemosyne/`（不污染 repo、不依赖 cwd）；保留 `[layers].project_path = "auto|home|repo"` 让团队 git-share 项目记忆。

### 3.2 写入语义矩阵

| 层 | 谁能写 | 写什么 | 触发 |
|---|---|---|---|
| **user** | `remember(layer="user")` / dream 跨项目提升（v2.1） / MCP `write_memory(layer="user")` | 偏好、角色、跨项目反馈、外部参考 | 用户明示 / dream 发现 ≥3 项目同一模式 |
| **project** | α 蒸馏 / β dream / `remember(layer="project")` / sources Sink / MCP `write_memory` | 项目事实、决策、上下文 | 阈值蒸馏 / dream / 显式 / 外部信号 |
| **session** | 每轮 posthook / sources Sink / MCP `append_session_note` | 对话原始笔记 | 对话进行中（append-only） |

**不变量**：session 永不 supersede / 永不修改；α 只能写 project（不写 user）；secrets scanner 在所有入口前置。

### 3.3 Session 生命周期

```
start_session(session_id, project_slug, agent_id, host)
  ├─ 写 sessions/<sid>/.meta.json
  ├─ bootstrap: user + project + 高热度 + recent，按层 budget 切分
  └─ return bootstrap_context

每轮 (posthook / source observe / MCP append_session_note):
  ├─ append 到 sessions/<sid>/notes.md  ←  零 LLM、零阻塞
  └─ if 阈值命中 → 异步派发 α 蒸馏（不 block）

α 蒸馏 (热路径, 单次 LLM):
  ├─ acquire project_<slug>.lock（timeout 60s）
  ├─ 读 notes.md 自 .cursor.json 之后的窗口
  ├─ 读 project/.index.md manifest
  ├─ litellm + write_memory tool 多次调用
  ├─ 每条产出: secret scanner → permissions check → m.write/m.supersede
  ├─ 推进 .cursor.json（仅成功后）
  └─ release lock

end_session(session_id):
  ├─ 强制最后一次 α 蒸馏（即使未达阈值）
  ├─ .meta.json 标记 ended_at
  └─ notes.md 保留 7 天后由 prune_session 任务清理

remember(content, layer="auto"):
  ├─ layer="auto" 启发: "我习惯/我喜欢/不要..." → user; 否则 project
  ├─ 跳过 α 蒸馏，直走 m.write()
  ├─ 标 provenance.via = "remember"
  └─ secret scanner 仍前置
```

### 3.4 阈值（默认值，可配置）

任一命中即蒸馏：
- `notes.md ≥ 32 KB`
- `自上次蒸馏轮数 ≥ 20`
- `距上次蒸馏 ≥ 30 min`
- `end_session` 强制

**蒸馏失败**（任意原因）→ 不推 cursor，下次重试同一窗口。

### 3.5 多 session 并发

每 session 写自己的 `sessions/<sid>/notes.md`，永不冲突。
α / β / 显式 `m.write` 共享 `project_<slug>.lock`（FileLock 60s 超时）。
β dream worker 持 `dream.lock`（mtime = lastConsolidatedAt）；崩溃时 mtime 回滚。

### 3.6 v1 向后兼容

启动时检测 v1 store → 复制到 `projects/<auto-slug>/memory/` → 备份原路径 → 写 `.migrated_v1` 幂等标记。详见 §9.2。

---

## 4. 对话级 hook 工作流（α 热路径，§3）

### 4.1 SDK API（路径 C 主战场）

```python
from mnemosyne import Mnemosyne

m = Mnemosyne()  # v1 facade，向后兼容

# 形态 1: with-block
with m.session(agent_id="my-agent") as s:
    system_prompt += s.bootstrap()
    for turn in agent.loop():
        await s.observe_turn(messages=turn.messages, tool_calls=turn.tool_calls)
    # 退出 with → end_session + drain α（≤60s 超时）

# 形态 2: 装饰器
@m.posthook(session_id="...", agent_id="my-agent")
async def my_turn(messages):
    return await llm(messages)

# 形态 3: remember 快通道
m.remember("用户用 bun 不用 npm", layer="user")
m.remember("项目用 SQLite FTS5", layer="project")
m.remember("...", layer="auto")  # 启发分层
```

**决策**：`m.session()` 同时是同步 + 异步上下文管理器；不为 SDK 引入新顶层对象（认知负担）。

### 4.2 状态机（每 session 一份，移植 extractMemories.ts）

```python
@dataclass
class _SessionState:
    last_distilled_uuid: str | None = None    # cursor
    in_progress: bool = False
    pending: _TurnContext | None = None        # 覆盖式 stash（仅留最新）
    in_flight: set[asyncio.Task]
    turns_since_distill: int = 0
```

**Trailing-run 合并**：observe_turn 命中阈值时若已 in_progress → 仅覆盖 `pending`；当前 distillation finally 块见 pending 非空 → 起 `is_trailing_run=True` 的尾随蒸馏。**避免长 session 派发 N 个并发蒸馏排队**。

### 4.3 显式写入 ↔ 自动蒸馏互斥

每次 `m.write()` / `m.supersede()` 写 `sessions/<sid>/.explicit_writes.jsonl: {ts, uuid, target_path}`。α 蒸馏起来时检查 cursor 之后是否有 explicit_writes → 若有则**跳过 LLM 调用**，直接推 cursor + 记 `alpha_skipped_by_explicit_write` 事件。

### 4.4 α 蒸馏 prompt 模板（决策：模板固定不开放）

```
You are a memory extractor for project `{project_slug}`. Decide what is worth
persisting from the recent session notes to long-term project memory.

## Today
{today_iso}

## Existing project memories (manifest)
{project/.index.md + frontmatter list}

## Existing user memories (do not duplicate; do not write here)
{user/.index.md manifest only}

## Recent session notes (since last distillation, tail-truncated)
{notes.md window, capped at 8k tokens}

## Output via tool calls only. No prose.

Constraints:
- Call write_memory(layer="project", path, content, tags, confidence) for new.
- Call supersede(old_id, new_content, reason) to replace outdated entries.
- Skip if nothing durable; output zero tool calls.
- Convert relative dates to absolute ({today_iso} reference).
- Do NOT write secrets (API keys, tokens, passwords, OAuth, .env values).
- Confidence ≥ 0.7 only; below threshold → skip.
```

**Hard caps**（违反即 skip + 记 `alpha_cost_capped` 事件）：
- **Pre-call**（截断 / 拒发）：input ≤ 12k tokens；max_output_tokens ≤ 2k；prompt 拼装时若超 input cap → 截掉 notes 窗口尾部并加 WARNING
- **Post-call**（拒绝应用结果）：单次实际成本（input × in_price + output × out_price）> $0.05 → 不应用任何 ExtractResult、不推 cursor、记 log；下次 tick 重试同窗口
- **maxTurns = 1**（α 是 single-shot tool-call batch；多轮属 β）

### 4.5 写入旁路检查链

```
write_memory(layer, path, content, tags, confidence) →
  ├─ permissions.allow_write(layer, path)              # §7 路径白名单
  ├─ secrets.scan(content)                              # §7 gitleaks
  ├─ confidence ≥ config.alpha.min_confidence (0.7)
  ├─ m.write() — 走 v1 store/entries.append_entry()
  └─ 写 provenance: {via:"alpha", session_id, cursor_window}
```

任一闸失败 → 该条 skip，其他条目继续；**不 raise 到 host agent**。

### 4.6 三路径 hook 接入差异

| 路径 | 接入方式 | 状态位置 |
|---|---|---|
| **A. Claude Code** | settings.json hooks → `mnemosyne hook ...` CLI；每次短进程 | 磁盘持久（FileLock 互斥） |
| **C. Python SDK** | `with m.session()` + `s.observe_turn()` | in-memory `_SessionState` |
| **B. 通用 MCP** | `start_session`/`append_session_note`/`end_session` 工具 | 磁盘持久 |

**汇聚点**：三路径最终遵守同一份磁盘契约（`.cursor.json` / `.explicit_writes.jsonl` / `.meta.json`）。

### 4.7 故障与可观测性

- **α 蒸馏失败**（LLM 超时 / 拒答 / secret 命中全部）→ 不推 cursor，下次重试；不向 host raise
- **observe_turn 失败**（磁盘满 / 权限）→ raise 到 SDK 调用方（agent 必须知道）
- **事件日志**：`~/.mnemosyne/.events.jsonl`，行式 JSON，kind 包括 `alpha_started/_completed/_skipped_by_explicit_write/_secret_blocked/_partial_failure/_cost_capped` 等

---

## 5. 守护进程 + 调度器 + dream（β 冷路径，§4）

### 5.1 scheduler 是函数，不是 daemon

**决策**：v2 不引入新守护进程。维护任务通过 `scheduler.tick()` 函数实现，**会话级入口**触发：
- SDK `observe_turn` / `end_session` / `bootstrap`
- MCP 任意工具调用
- Sources daemon 主循环每 N 秒
- CLI `mnemosyne daemon tick`

**显式不 tick 的入口**（避免高频写入路径触发调度器开销）：
- `m.remember()`：快通道写入，纯写不调度（依赖其他入口的 tick 即可）
- `m.write()` / `m.search()` / `m.read()`：v1 兼容 API，行为不变

```python
def tick():
    for task in REGISTERED_TASKS:
        last_run = read_lock_mtime(task.lock_path)
        if datetime.now() - last_run < task.min_interval: continue
        if not all(gate() for gate in task.additional_gates): continue
        prior = try_acquire_lock(task.lock_path, holder_stale_ms=task.holder_stale_ms)
        if prior is None: continue   # 别的进程在跑
        spawn_detached_worker(task, prior_mtime=prior)
```

**为什么这样做**：
- **零运维**：用户不需要 systemctl / launchd / cron
- **平台通用**：Linux / macOS / Windows / WSL / Docker 一视同仁
- **autoDream 同构**：claude-code 已验证模式

### 5.2 任务清单

| 任务名 | 间隔 | 额外 gate | 工作子进程做什么 |
|---|---|---|---|
| `dream` | ≥24h | sessions touched ≥5 自上次 | β mini agent loop |
| `compact` | ≥24h | 任一 project `.index.md > 200 行 / 25KB` | v1 `compact.compact_all()` |
| `freshness` | ≥6h | 无 | 重算所有 entries 的 hotness 衰减 |
| `prune_session` | ≥1d | 无 | 删除 ended ≥7d 的 sessions/<sid>/ |

### 5.3 β Mini Agent Loop

```python
@dataclass
class DreamTools:
    list_memories(layer)            -> list[MemoryHeader]
    read_memory(path)               -> str
    search_memory(query, top_k=10)  -> list[Hit]    # 复用 v1 retrieval
    write_memory(layer, path, content, tags, confidence)
    supersede(old_id, new_content, reason)
    prune_index(layer, lines_to_remove)             # 删 .index.md 指定行号

def run_dream():
    project_slugs = scan_active_projects(touched_since=last_dream_at)
    for slug in project_slugs:
        with file_lock(f"project_{slug}.lock", timeout=120):
            run_mini_agent(
                prompt=build_consolidation_prompt(slug),
                tools=DreamTools(slug),
                max_turns=5,
                cost_cap_usd=0.50,
            )
```

**β 与 α 关键差异**：
- α: single-shot LLM；不读现有记忆全文（只看 manifest）
- β: 多轮 agent；可 read_memory + search_memory 真去重；可 supersede + prune_index

### 5.4 dream prompt（4 阶段，移植 consolidationPrompt.ts）

```
# Dream: Project `{slug}` Consolidation

Phase 1 — Orient
- list_memories("project") to see what's already there
- read_memory(".index.md")
- skim 3-5 most-recently-mtime'd topic files

Phase 2 — Gather recent signal
- For each session in {recent_session_ids}:
  - read_memory("sessions/<sid>/notes.md")  (append-only logs)
  - identify facts not already in project memories
- search_memory for entries that contradict new findings

Phase 3 — Consolidate
- Merge new signal into existing topic files (supersede if outdated)
- Convert relative dates to absolute ({today_iso})
- Delete contradicted facts at the source
- Confidence ≥ 0.6

Phase 4 — Prune & index
- Trim .index.md to ≤ 200 lines AND ≤ 25KB
- Demote verbose index lines (>200 chars)
- Remove pointers to stale/superseded memories

Constraints:
- All writes constrained to layer="project" (no user-layer promotion in v2.0)
- All writes go through secret scanner + permissions check
- maxTurns = 5; if can't finish, summarize and exit cleanly
```

**v2 不开 user 层自动提升**（决策：高风险，留 v2.1）。

### 5.5 跨 project / session 并发模型

α / β / 显式写共享 `project_<slug>.lock`，FileLock 互斥。β dream 跑某 project 时 α 自动等锁；α 等不到就 stash 到 pending，下次 observe_turn 重试。**不丢蒸馏，不同时跑**。

### 5.6 freshness 任务（每 6h）

1. 扫描 user / projects/* 所有 entries
2. 重算 hotness：`hotness = recent_access * 0.6 + writes * 0.3 + age_decay`
3. age_decay: `exp(-days_since_mtime / 90)`（90 天半衰期）
4. 写入 `.fts.db`（不修改 entry 文本本身——读取时由 §8 注入 freshness）

---

## 6. 三种集成路径（§5）

### 6.1 路径 A — Claude Code

**机制**：`~/.claude/settings.json` hooks → `mnemosyne hook ...` CLI（无状态短进程）。

**安装命令**：`mnemosyne setup-claude-code [--dry-run] [--uninstall]`

**幂等写入策略**（注释边界）：
```jsonc
{
  "hooks": {
    "SessionStart": [
      // ↓↓↓ MNEMOSYNE-MANAGED-BEGIN ↓↓↓
      { "type": "command", "command": "mnemosyne hook session-start", "timeout": 5000 },
      // ↑↑↑ MNEMOSYNE-MANAGED-END ↑↑↑
    ],
    "Stop": [
      // MNEMOSYNE-MANAGED-BEGIN
      { "type": "command", "command": "mnemosyne hook turn-end", "timeout": 2000 },
      // MNEMOSYNE-MANAGED-END
    ],
    "SessionEnd": [
      // MNEMOSYNE-MANAGED-BEGIN
      { "type": "command", "command": "mnemosyne hook session-end", "timeout": 60000 },
      // MNEMOSYNE-MANAGED-END
    ]
  }
}
```

**每个 hook 行为**：

| Hook | CLI | 入参 | 行为 | 返回 |
|---|---|---|---|---|
| `SessionStart` | `mnemosyne hook session-start` | `$CLAUDE_SESSION_ID`, `$PWD`, transcript path | 创建 sessions/<sid>/.meta.json；调 `bootstrap()`；scheduler.tick() | `additional-context: <bootstrap>` 注入 system prompt |
| `Stop` | `mnemosyne hook turn-end` | session ID, transcript JSONL | 读 transcript 增量 → append session/notes.md；阈值命中 → 派发 α；scheduler.tick() | 静默 |
| `SessionEnd` | `mnemosyne hook session-end` | session ID | 强制最后一次 α；标记 ended_at；drain（≤60s） | 静默 |

**不安装的 hooks**：UserPromptSubmit / PostToolUse / PreCompact（保守、不打断用户）。用户可手动加 `mnemosyne hook context-for-prompt`。

**冲突共存**：检测到同 hook 列表已有非 Mnemosyne 命令 → 追加到末尾，不覆盖。

### 6.2 路径 C — Python SDK

**Import-time 契约（决策：纯净 import，零副作用）**：

```python
import mnemosyne   # 只导入符号；不读 config、不写盘、不起线程、不开网络
m = Mnemosyne()    # 仍然 lazy
m.session(...)     # 第一次实际触达 store 时才 init
```

**多实例规约**：同进程多个 `Mnemosyne()` 默认共享底层 store handle（用 `~/.mnemosyne/` 路径作 key 缓存）。

**线程安全**：所有写 / 搜走 FileLock；异步形态用 `asyncio.to_thread` 包同步实现。

**最小依赖**：SDK 不强依赖 litellm / sqlite-fts5（按需 import）。

### 6.3 路径 B — MCP server（被动等 host 调）

**v1 工具保留不变**。

**v2 新增工具**：

| 工具 | 签名 | 用途 |
|---|---|---|
| `start_session` | `(session_id, project_slug=None, agent_id=None) -> bootstrap_context: str` | session 启动 |
| `append_session_note` | `(session_id, content: str) -> ok` | 不支持 transcript 转发的 host |
| `end_session` | `(session_id) -> {distilled, duration_ms}` | session 终结 + 最后一次 α |
| `remember` | `(content, layer="auto", tags=[]) -> entry_id` | 快通道 |
| `consolidate_now` | `(session_id=None, project_slug=None) -> result` | 调试 |

**MCP 连接生命周期 ≠ session 生命周期**：MCP server 退出**不**自动 end_session（host 重连不应破坏 cursor 状态）。孤儿 session 由 `prune_session` 清理。

**每次 MCP 工具调用都 `scheduler.tick()`**：保证纯 MCP 场景维护任务也能定期触发。

**工具描述**写明："*Mnemosyne provides automatic memory; you usually do not need to call write_memory explicitly. Use remember(...) for explicit user reminders.*"——agent-native 提示。

### 6.4 路径间状态汇聚

```
SDK (in-mem)        Claude Code hook CLI       MCP tool
   │                       │                       │
   ▼                       ▼                       ▼
┌─────────────────────────────────────────────────────────┐
│  磁盘契约（.cursor.json / .explicit_writes.jsonl /      │
│           .meta.json）                                   │
└─────────────────────────────────────────────────────────┘
```

**任何一条路径写的状态，另两条路径下次启动都能读到、都能继续。这是 v2 不分裂的核心保证**。

---

## 7. 隐私 / Secrets / 写入白名单（§6）

### 7.1 三道闸（次序固定，不绕过）

```
任何写入路径
       │
       ▼
  ① permissions.allow_write(layer, path)   ← 路径白名单
       │
       ▼
  ② secrets.scan(content)                   ← gitleaks 子集
       │
       ▼
  ③ confidence ≥ threshold                  ← α: 0.7, β: 0.6, remember: 1.0
       │
       ▼
  store/entries.append_entry()              ← v1 已有原子写
       │
       ▼
  写 provenance + .events.jsonl
```

**任一闸失败 → 该条 skip，其他条目继续；不 raise 到 host agent**。

### 7.2 闸 ①：permissions.allow_write

```python
def allow_write(layer: Layer, path: str, caller: str) -> Decision:
    """
    layer ∈ {user, project, session}；path 须落在 ~/.mnemosyne/<layer>/...
    符号链接攻击防御：realpath 不能跳出根目录；拒绝含 '..' 的路径
    
    caller 矩阵：
    - alpha → 仅 layer="project"
    - beta  → 仅 layer="project"（user 提升留 v2.1）
    - remember → 任意层
    - sources → user/project（不写 session）
    - mcp_write → 任意层（v1 兼容）
    """
```

**为什么 α 只能写 project**：α 是热路径、单次 LLM、上下文有限，**没有足够信号判断"这是不是跨项目偏好"**。把"自动写 user"留给 β dream（多轮、可 search、可读多 project 现状）。

### 7.3 闸 ②：secrets.scan（默认开）

**规则集**（移植 `secretScanner.ts` 高置信前缀）：

| 类别 | 规则 ID | 模式特征 |
|---|---|---|
| Anthropic | `anthropic-api-key` / `anthropic-admin-api-key` | `sk-ant-` / `sk-ant-admin01-` |
| OpenAI | `openai-api-key` | `sk-(proj/svcacct/admin)-...T3BlbkFJ...` |
| AWS | `aws-access-token` | `AKIA/ASIA/ABIA/ACCA + [A-Z2-7]{16}` |
| GCP | `gcp-api-key` | `AIza` + 35 字符 |
| Azure | `azure-ad-client-secret` | `\dQ~` 中部锚点 |
| GitHub | `gh{p,s,u,o,r}_` / `github_pat_` | 36-82 字符 |
| GitLab | `glpat-` / `gldt-` | 20 字符 |
| HuggingFace | `hf_` | 34 字符 |
| DigitalOcean | `dop_v1_` / `doo_v1_` | 64 hex |
| Generic | `private-key-pem` | `-----BEGIN ... PRIVATE KEY-----` |
| Generic | `jwt-token` | `eyJ...\.eyJ...\....` |
| Generic | `dotenv-line` | `^[A-Z_]+_(KEY|TOKEN|SECRET|PASSWORD)\s*=\s*\S{16,}` |

**Anthropic 前缀规避**：`'-'.join(['sk', 'ant', 'api'])`（防止 Mnemosyne 自身二进制被自己的 scanner 命中）。

**误判应对**：α 的某条 ExtractResult 命中 → 该条 skip；其他正常落盘；记 `alpha_secret_blocked`。命中内容**仍留在 sessions/<sid>/notes.md**（7 天后清理）。

**白名单 / 例外**（决策：**不**提供 secret allowlist 配置）：用户必须改写内容，不允许"忽略 rule X"。

### 7.4 闸 ③：confidence 阈值

```toml
[secrets] enabled = true
[alpha]    min_confidence = 0.7
[beta]     min_confidence = 0.6      # β 上下文更全，可略低
[remember] min_confidence = 1.0      # 用户显式说的，固定满信
```

### 7.5 secrets 事后清理

```
mnemosyne purge --pattern "<regex>" [--layer project]
  ├─ grep 找命中 entries
  ├─ 删除 entries（v1 store delete 已有）
  ├─ 重建 .fts.db
  └─ 写审计日志
```

### 7.6 不引入的能力（YAGNI）

- ❌ 4 级 privacy enum（写入 ACL 已由 layer + caller 矩阵覆盖）
- ❌ team 同步（推迟到 v2.1+）
- ❌ approval queue（agent-native 矛盾：用户不应被弹审批）

---

## 8. Freshness 与增量上下文（§7）

### 8.1 Freshness 注入（移植 memoryAge.ts）

```python
def memory_age_humanized(mtime: float) -> str:
    d = max(0, int((time.time() - mtime) // 86400))
    if d == 0: return "today"
    if d == 1: return "yesterday"
    return f"{d} days ago"

def freshness_note(mtime: float) -> str:
    """Empty for ≤1d; system-reminder wrapped warning for older."""
    d = memory_age_days(mtime)
    if d <= 1: return ""
    return (
        f"<system-reminder>"
        f"This memory is {d} days old. Memories are point-in-time observations, "
        f"not live state — claims about code behavior, file:line citations, "
        f"or numeric facts may be outdated. Verify against current code before "
        f"asserting as fact."
        f"</system-reminder>\n"
    )
```

**注入位置**：

| 位置 | 注入 |
|---|---|
| bootstrap 中每个 entry block 前 | ✅ |
| search 命中结果每条前 | ✅ |
| `m.read(path)` 返回 | ✅ |
| `.index.md` 整体 | 仅一句"some pointers below may be stale" |
| sessions/* | ❌ |

### 8.2 Bootstrap budget

```python
def bootstrap(total_tokens: int = 2000, project_slug: str = ...) -> str:
    sections = [
        ("user_index",    load_user_index(),    0.30),
        ("project_index", load_project_index(), 0.25),
        ("project_recent",sorted_by_mtime(N=20),0.25),
        ("project_hot",   sorted_by_hotness(N=20),0.20),
    ]
    out = []
    for name, content, pct in sections:
        sub_budget = int(total_tokens * pct)
        truncated  = truncate_to_tokens(content, sub_budget)
        out.append(format_with_freshness(name, truncated))
    return "\n\n".join(out)
```

**默认值**：total=2000 tokens；分配比例固定（不可配——多旋钮 = 多 bug 面）。

### 8.3 增量上下文（v2 不做 delta bootstrap）

**v2 态度**：
- bootstrap 一次性返回完整上下文，agent 在 session 起点 inject
- 每轮"新记忆"通过 `search(query)` 或 `search_since(timestamp)` 获取
- 不做 delta bootstrap（增加状态、复杂度、收益边际）

**`search_since` 新工具**：
```python
m.search_since(last_check_ts: float, layers=["user","project"], top_k=10) -> list[Hit]
```

### 8.4 `.index.md` 双上限（移植 truncateEntrypointContent）

```python
MAX_INDEX_LINES = 200
MAX_INDEX_BYTES = 25_000

def truncate_index(raw: str) -> tuple[str, dict]:
    """先按行截到 200，再按字节截到 25KB（防长行漏网），追加 WARNING。"""
```

**写入策略**：entry 写入永远成功；`.index.md` 更新通过"待办标记"`<layer>/.index_dirty` 实现；scheduler.tick() 合并。撞 cap → 由 dream Phase 4 仲裁哪条退出（基于 hotness）。

### 8.5 上下文渲染格式

```markdown
# Mnemosyne Memory Bootstrap (project: my-app)

## User-level (cross-project)
<system-reminder>This memory is 12 days old. ...</system-reminder>
### user/feedback_testing.md
<frontmatter>
<content>

## Project: my-app — Index
<index.md content, truncated if >200 lines or >25KB>
> WARNING: ... (only if truncated)

## Project: my-app — Recent (mtime-sorted)
<system-reminder>This memory is 47 days old. ...</system-reminder>
### projects/my-app/memory/auth-decisions.md
<content>

## Project: my-app — Hot (hotness-sorted)
### projects/my-app/memory/onboarding.md
<content>
```

---

## 9. 配置 + 向后兼容（§8）

### 9.1 完整配置 schema

**位置**：`~/.mnemosyne/config.toml`（自动创建，首次启动写默认值）

```toml
[layers]
project_path = "auto"            # 🆕 "auto" | "home" | "repo"
project_slug_strategy = "cwd-hash" # 🆕

[bootstrap]
total_tokens = 2000
selector_mode = "static_split"   # 🆕 "static_split" | "sonnet_select"（v2.1）

[hooks]
session_threshold_bytes = 32768  # 🆕 32 KB
session_threshold_turns = 20     # 🆕
session_threshold_minutes = 30   # 🆕
remember_layer_default = "auto"  # 🆕

[scheduler]
dream_min_hours = 24             # 🆕
dream_min_sessions = 5           # 🆕
compact_min_hours = 24           # 🆕
freshness_min_hours = 6          # 🆕
prune_session_min_hours = 24     # 🆕
session_retention_days = 7       # 🆕
orphan_session_days = 30         # 🆕

[alpha]
model = "claude-haiku-4-5"       # 🆕
min_confidence = 0.7             # 🆕
max_input_tokens = 12000         # 🆕
max_output_tokens = 2000         # 🆕
cost_cap_usd = 0.05              # 🆕

[beta]
model = "claude-sonnet-4-6"      # 🆕
min_confidence = 0.6             # 🆕
max_turns = 5                    # 🆕
cost_cap_usd_per_project = 0.50  # 🆕

[secrets]
enabled = true                   # 🆕 默认开
custom_rules_path = ""           # 🆕

[retrieval]                      # v1 已有
strategy = "auto"
hybrid_weights = { bm25 = 0.5, vector = 0.3, hotness = 0.2 }

[hotness]                        # v1 已有
half_life_days = 90
recent_access_weight = 0.6
write_weight = 0.3
age_weight = 0.1

[compact]                        # v1 已有，含义升级
auto_compact = true              # → "允许 scheduler 自动触发"
llm_model = ""                   # 空 → 用 [beta].model

[sources]                        # v1 已有
enabled = []
fingerprint_window_seconds = 3600
```

**Env override**：`MNEMOSYNE_<SECTION>_<KEY>`（全大写下划线）。
**Schema 校验**：fail-fast；未知字段 = warning（兼容旧 v1 字段）；类型错 = raise。

### 9.2 v1 → v2 自动迁移

```python
def run_v1_to_v2():
    if exists(~/.mnemosyne/.migrated_v1): return         # 幂等
    
    v1_store = detect_v1_store()
    if v1_store is None:
        write(~/.mnemosyne/.migrated_v1, "no_v1")
        return
    
    with file_lock(~/.mnemosyne/.locks/migration.lock):
        auto_slug = compute_slug(cwd=os.getcwd())
        target = ~/.mnemosyne/projects/<auto_slug>/memory/
        copy_tree(v1_store, target)            # 复制（不移动）
        rebuild_fts(target)
        rename(v1_store, ~/.mnemosyne/.v1_backup_<timestamp>/)
        write(~/.mnemosyne/.migrated_v1, json.dumps({...}))
```

**关键决策**：
- 复制而非移动（失败可回滚）
- 备份保留（用户验证 v2 跑顺后手动清）
- slug 用 cwd-hash（与 claude-code 同构）；多 cwd 用户首次启动哪个就归到那个 slug

### 9.3 v1 MCP 客户端契约保留

| v1 工具 | v2 行为 |
|---|---|
| `write_memory` | 保留；默认 layer = project；新增可选参数 `layer` |
| `get_context` | 保留；内部走新 `bootstrap()`，格式向后兼容 |
| `search` | 保留；results 多了 freshness 字段 |
| `supersede` / `compact` / `why` | 保留 |

### 9.4 v1 SDK API 保留

```python
# v1 用法 — v2 中字面不变
m = Mnemosyne(store_path=...)
m.write(path, content, tags=...)
m.search(query, top_k=10)
m.compact_all()
m.supersede(old_id, new_content)

# v2 新增 — 不与 v1 冲突
with m.session(agent_id="..."):
    ...
m.remember(...)
m.search_since(ts)
```

**Deprecation**：v2.0 不删任何 v1 API；v3.0 才考虑。仅在 docstring 加 "preferred: ... in v2"，不在运行时打 DeprecationWarning。

### 9.5 配置变更传播

scheduler.tick() 时重新 load；不引入 watchdog/inotify 文件监听。用户改完想立刻生效 → `mnemosyne config reload` CLI。

---

## 10. 错误处理 + 测试策略（§9）

### 10.1 错误分类矩阵

| 故障类别 | 例子 | 行为 |
|---|---|---|
| **Hard fail（raise）** | 磁盘满 / 路径权限拒 / config 校验失败 / store 损坏 | raise — agent 必须知道 |
| **Soft fail（log + 跳过）** | LLM 超时 / α 单条 secret 命中 / β dream 单 project 失败 | events.jsonl；不 raise；下次 tick 重试 |
| **Silent skip（仅事件）** | confidence 低于阈值 / 路径白名单拒 / explicit_writes 互斥跳过 | 写 events；不 log 也不 raise（高频常态） |
| **致命崩溃（worker crash）** | β agent OOM / fork 失败 | scheduler 见 lock 陈旧 → mtime 回滚 → 下次重试 |

**关键不变量**：**记忆系统永远不应该让 agent 主对话 break**——除非数据层本身已不可信（hard fail）。

### 10.2 故障域与重试

| 故障域 | 重试策略 |
|---|---|
| α 单次 LLM call | 不内部重试；下次 tick 由 cursor 未推进自然重跑 |
| β dream 单 project | 失败 → 该 project 的 dream lock mtime 回滚到 prior |
| β dream 跨 project | 失败仅影响当前 project；其他不受影响 |
| secret 误判 | 无重试；用户改写或 `mnemosyne purge` |
| 迁移失败 | v1 数据原地保留；下次启动重试 |
| sources daemon | v1 已有指数退避（最多 5 次后禁用单 source） |

**禁止反模式**：α 内部重试 / 重试不退避 / 重试不记 events。

### 10.3 可观测性

**事件日志** `~/.mnemosyne/.events.jsonl`：
```jsonl
{"ts":"...","kind":"session_started","sid":"abc","slug":"my-app","host":"claude-code"}
{"ts":"...","kind":"alpha_started","sid":"abc","window_bytes":34211,"window_turns":22}
{"ts":"...","kind":"alpha_completed","sid":"abc","entries_written":3,"cost_usd":0.012,"duration_ms":2840}
{"ts":"...","kind":"alpha_secret_blocked","sid":"abc","rule_id":"github-pat","entry_skipped":true}
{"ts":"...","kind":"alpha_skipped_by_explicit_write","sid":"abc"}
{"ts":"...","kind":"dream_fired","slug":"my-app","sessions_reviewed":7,"duration_ms":18430,"cost_usd":0.32}
{"ts":"...","kind":"dream_failed","slug":"my-app","reason":"max_turns_exceeded"}
{"ts":"...","kind":"compact_completed","files_compacted":4}
{"ts":"...","kind":"freshness_recomputed","entries":312}
{"ts":"...","kind":"migration_completed","entries":89,"backup":".v1_backup_..."}
{"ts":"...","kind":"worker_crashed","task":"dream","pid":1234}
{"ts":"...","kind":"secret_purged","count":2}
```

**轮转**：单文件超 10MB → rename `.events.<ts>.jsonl`；保留最近 5 个。

**CLI 调试入口**：
```
mnemosyne events tail [-n 50] [--kind alpha_*]
mnemosyne events stats [--since 24h]
mnemosyne session show <sid>
mnemosyne project show <slug>
mnemosyne why <entry_id>
mnemosyne config show
mnemosyne doctor                # 健康检查
mnemosyne lock release <task>   # 强制释放陈旧锁
```

**`mnemosyne doctor` 输出示例**：
```
✓ Config valid (~/.mnemosyne/config.toml)
✓ Store accessible (~/.mnemosyne/, 312 entries across 3 projects)
✗ Stale lock: .locks/dream.lock held by PID 4521 (not running, 6h old)
  → Suggested fix: mnemosyne lock release dream
✓ Last dream: 18h ago (within 24h interval)
✓ Last α: 12 min ago, 3 entries, cost $0.011
⚠ Secrets blocked in last 24h: 2 (github-pat × 1, openai-api-key × 1)
✓ v1 migration: completed 2026-04-15
```

### 10.4 测试金字塔

```
                  ┌──────────────┐
                  │   E2E (5%)    │  ← 真实 LLM、真实 Claude Code
                  └──────────────┘
              ┌──────────────────────┐
              │  Integration (25%)    │  ← 真磁盘、模拟 LLM
              └──────────────────────┘
       ┌─────────────────────────────────────┐
       │            Unit (70%)                │  ← 纯函数、内存 store
       └─────────────────────────────────────┘
```

**Unit (70%)**：`freshness.py` / `secrets.py` / `permissions.py` 完全纯函数（100% 覆盖）；`scheduler.py` 用 `MockClock` + `tmp_path`；`_SessionState` 状态转换枚举测试；truncate_index 边界 property test。

**Integration (25%)**：真 sqlite-fts5 + 真 store；α 蒸馏（mock litellm）；v1→v2 迁移 fixture；三路径状态汇聚一致性；FileLock 多进程并发互斥。

**E2E (5%)**：真 Claude Code + Mnemosyne 跑固定 conversation；真 LLM α 蒸馏断言关键词出现。

### 10.5 关键回归测试场景

1. **trailing-run 合并**：observe_turn(1)→ α 启动 → observe_turn(2,3) 命中阈值 → 验证只跑一次额外尾随蒸馏，cursor 推到第 3 轮
2. **互斥跳过**：agent 在 turn 2 调 m.write() → α 蒸馏跳过 turn 1-3 → cursor 推到 3，无重复 entry
3. **β/α 锁互斥**：β dream 持 project_<slug>.lock → α 在另一进程 stash 到 pending；β 释放后 α 拿到锁继续
4. **lock 陈旧夺取**：worker 被 SIGKILL 留下 lock → mtime > HOLDER_STALE_MS → 下次 tick 强制夺取 + 回滚 mtime
5. **secret 命中**：α 产出含 `sk-ant-api03-...` → 拒写 + 留在 session/notes.md → events 有 alpha_secret_blocked
6. **迁移幂等**：连跑 3 次 migrate → 只迁一次，第 2/3 次 noop
7. **配置 env override**：`MNEMOSYNE_ALPHA_MODEL=...` 启动 → mnemosyne config show 反映之
8. **truncate index 边界**：写 199 行 → 不截断；写 201 行 → 截断 + WARNING；单行 30KB → 字节截断
9. **session 7 天保留**：end_session → 6 天后 prune_session 不动；8 天后清除
10. **bootstrap budget**：total=2000 → user 600 / project_index 500 / recent 500 / hot 400 ±10% 误差

---

## 11. v2 范围边界

### 11.1 v2.0 必含（ship blockers）

- ✅ 三层 user/project/session
- ✅ Session 生命周期 + 阈值蒸馏 + remember 快通道
- ✅ α 单次 LLM 蒸馏
- ✅ β dream mini agent loop（仅 project 层）
- ✅ scheduler.tick() lock-file-as-mtime
- ✅ Claude Code settings.json 集成（A 路径）
- ✅ Python SDK with-block + decorator + remember（C 路径）
- ✅ 三道闸（permissions / secrets / confidence）
- ✅ Freshness 注入（>1 天）
- ✅ `.index.md` 200 行 / 25KB 双上限
- ✅ v1 自动迁移（复制 + 备份）
- ✅ events.jsonl + CLI doctor / events / session show / why

### 11.2 v2.0 明确不做（YAGNI）

- ❌ team 同步层 + git push/pull
- ❌ 4 级 privacy enum
- ❌ approval queue（低 confidence 审批）
- ❌ delta bootstrap（增量上下文加载）
- ❌ user 层自动提升（dream 跨项目模式 → user）
- ❌ 个性化检索学习器（报告 P3-1）
- ❌ MCP SSE / 主动推送（报告 P3-2）
- ❌ 4 级 privacy 自动分类
- ❌ Watchdog/inotify 文件监听
- ❌ Secret allowlist（不允许"忽略 rule X"）
- ❌ secret 自动重写 / mask
- ❌ 配置热加载（仅 `config reload` CLI）

### 11.3 留给 v2.1+

- user 层自动提升
- team 同步（含 secretScanner 强制 + git 同步）
- 个性化检索学习
- MCP 主动推送
- `selector_mode = "sonnet_select"`（findRelevantMemories 模式作为 bootstrap 选取器）

---

## 12. 北极星指标 / Acceptance criteria（v2.0 ship 标准）

| 指标 | 目标 | 验证方式 |
|---|---|---|
| **Agent 零调用即有记忆** | 装 Mnemosyne + setup-claude-code 后，未显式调任何 MCP 工具，对话 10 轮后 project 层至少有 1 条相关 entry | E2E 自动化测试 |
| **写入零打扰** | observe_turn p99 延迟 ≤ 50ms（α 蒸馏全异步） | Integration 性能测试 |
| **不撒谎** | 任意 entry，`m.why(id)` 100% 能链回 source（session 笔记行 / explicit_writes 记录） | Integration 测试 |
| **可恢复** | α 蒸馏崩溃 / kill 后下次 tick 重试同窗口；不丢、不重复 | 注入故障测试 |
| **容量可预测** | 单次 α 成本上限 $0.05；单次 β dream/project 成本上限 $0.50；超即拒 | 单元 + Integration |
| **secret 默认拦截** | 12 类 gitleaks 规则在所有写入入口前置；命中即 skip | 单元测试覆盖每条规则 |
| **零运维** | `pip install mnemosyne && mnemosyne setup-claude-code` 后，无需任何其他用户操作即可正常运行 7 天 | 手动 E2E（冒烟） |
| **v1 兼容** | v1 SDK / MCP 客户端用例全部通过（v1 测试套件直接跑） | 既有测试套件 + CI |

---

## 附录 A. 参考来源（claude-code-main 借鉴清单）

| Mnemosyne v2 模块 | 参考来源 |
|---|---|
| `freshness.py` | `src/memdir/memoryAge.ts` |
| `secrets.py` | `src/services/teamMemorySync/secretScanner.ts` + `teamMemSecretGuard.ts` |
| `scheduler.py` | `src/services/autoDream/{autoDream.ts, consolidationLock.ts}` |
| `dream.py` 工作流 | `src/services/autoDream/consolidationPrompt.ts` |
| α 状态机 | `src/services/extractMemories/extractMemories.ts` |
| Session 触发模式 | `src/services/SessionMemory/sessionMemory.ts`（双门槛） |
| canUseTool 等价 | `src/services/extractMemories/extractMemories.ts: createAutoMemCanUseTool` |
| `truncate_index` | `src/memdir/memdir.ts: truncateEntrypointContent` |
| post-compact cleanup | `src/services/compact/postCompactCleanup.ts` |
| `findRelevantMemories`（v2.1） | `src/memdir/findRelevantMemories.ts` |

## 附录 B. 术语

- **session**: 一次连续对话的逻辑边界，由 host 决定 ID
- **layer**: 记忆存储层 (`user` / `project` / `session`)
- **slug**: project 标识（默认 `cwd-hash`）
- **α (alpha)**: 热路径单次 LLM 蒸馏（session → project）
- **β (beta)**: 冷路径多轮 agent dream（巩固 / 修矛盾 / 修剪）
- **cursor**: `.cursor.json`，蒸馏推进点 UUID
- **trailing-run**: α 在跑期间到达的最新 context 触发的尾随蒸馏
- **remember 快通道**: 跳过 α 直写记忆的入口
- **三道闸**: permissions → secrets → confidence
- **lock-file-as-mtime**: 锁文件 mtime 即任务上次完成时间

## 附录 C. v1 → v2 改动概览（开发用）

**新增模块**：scheduler / session / hooks / dream / freshness / secrets / permissions / integrations/claude_code / maintenance（合入 sources/daemon）

**修改模块**：extractor（→α 引擎）/ compact（拆调度）/ context（freshness + 分层 budget）/ mcp_server（5 个新工具）/ config（6 个新段）/ cli（6 个新命令）/ sources/daemon（加 scheduler.tick）

**v1 兼容性**：v1 SDK / MCP / 配置字段全部保留；首次启动自动迁移 store 到 `projects/<slug>/`；备份保留。

---

**End of design document.**
