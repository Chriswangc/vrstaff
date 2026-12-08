# 07 · Super-agent 对齐现状（DeepSeek 六件套 ↔ 本项目）

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> **结论先行**：规约 `specs/super-agent-alignment-spec.md` 的映射表共 10 行 —— **7 行已实现、
> 3 行有意不做、0 行未做**；另有 4 条 Non-goal 全部**有意不做**。
> 但"已实现"≠"在跑"：四个 `super_agent.*` 开关**默认全关**
> （`backend/app/config.py:341-346`），默认运行形态是「代码在、机制关」。
> 下面每一条状态都带 `file:line`，核不到的一律写「未验证 + 需要什么才能核」。

---

## 0. 口径与免责

- ⚠️ **六件套定义以 `specs/super-agent-alignment-spec.md:15-29` 的项目内映射表为准，
  官方原文未取得。**
  本批复核（2026-11-20，抓取 `https://api-docs.deepseek.com/` 及其 `/guides/`、`/quick_start/`、
  `/harness/` 路径）返回的导航目录为：Quick Start / API Guides / API Reference / News / Change Log /
  Models & Pricing / Token & Token Usage / Rate Limit & Isolation / Error Codes /
  Agent Integrations（DeepSeek Harness、Claude Code、Codex、OpenCode、OpenClaw、Hermes、Reasonix、
  WorkBuddy/CodeBuddy、Qoder）—— **没有《Super-agent 设计探索》条目**；
  `https://harness.deepseek.com/` 返回 **404**。
  ⇒ **官方原文与二手描述未能核对**。下表的机制名、映射关系、处置结论全部来自**项目内规约**，
  不是官方原文的转述。凡与官方原文可能不一致处，**以本项目规约为准**。
  ⚠️ 本次复核的边界：该文档站是前端路由的 SPA，四个路径返回同一页内容，
  **无法枚举子页面清单**；本环境的网页搜索工具返回 "Web search cancelled"，
  未能用搜索交叉验证 ⇒ 结论是"目录与首页未见该条目"，不是"该文不存在"。
- **状态只有三种**，不允许第四种：
  | 状态 | 判定标准 |
  |---|---|
  | **已实现** | 代码里找得到实现，且有守卫文件钉住其行为 |
  | **有意不做** | 规约里写明**理由**（安全边界 / 纪律 / 收益不抵风险），代码里**没有**也不打算有 |
  | **未做** | 没有实现，也**没有登记理由** —— 本表 0 条 |
- **行号基准**：本表所有 `file:line` 以 `release/vrstaff-v2-2026-11-19` @ `f7bf1bb`
  为基点。B2 / B3 批次改过 `backend/app/tasks/trigger_filter.py` 与
  `backend/app/api/tasks.py`，**PRD 里记的行号已漂移**，漂移后的真实行号见 §4。
- 本表是**静态对账**（读代码 + 读守卫文件），**不含运行时实测**；
  本批未跑 pytest（机器上正在跑全量，仓库纪律禁止并发两个 pytest）⇒ §5 列出未核实项。

---

## 1. 映射表逐条状态（10 行，对齐规约 §1）

| # | 文章机制 | 本项目对应 | 状态 | 实现位置（file:line） | 备注 |
|---|---|---|---|---|---|
| 1 | Router（常驻全局协调节点） | supervisor（per-request）+ 巡检循环（唯一常驻物） | **已实现** | `backend/app/graph/supervisor.py:392`（`SupervisorAgent`）<br>`backend/app/main.py:394`（`_task_scheduler_loop`）<br>`backend/app/main.py:408`（`await run_due_tasks()`）<br>`backend/app/tasks/patrol.py:53`（`mark_loop_alive`） | 处置口径 = **复用巡检当 Router 心跳，不新增进程**；`backend/app/main.py` 里只有这一个常驻协程，没有第二个 Router 进程 |
| 2 | Worker（隔离会话并发执行） | 数字员工（任务域 + 图隔离 thread_id） | **已实现** | `backend/app/tasks/runner.py:300`（`thread_id: task_id`）<br>`backend/app/agents/deep_employee.py:269`（`thread_id: action_ctx.task_id`）<br>`backend/app/tasks/queue.py:151`（`dedup_key` 入队参数） | 任务谱系与对话谱系在 checkpoint 上隔离；"已有，不动" |
| 3 | 事件驱动 Trigger + 两级过滤 | webhook（验签 + 同步预筛 + 异步 LLM 二筛） | **已实现** | `backend/app/api/tasks.py:408`（路由 `POST /tasks/hooks/{source}`）<br>`backend/app/api/tasks.py:409`（`trigger_hook`）<br>`backend/app/tasks/trigger_filter.py:49`（`trigger_secret`）<br>`backend/app/tasks/trigger_filter.py:58`（`verify_signature`）<br>`backend/app/tasks/trigger_filter.py:84`（`prefilter_trigger`）<br>`backend/app/api/tasks.py:487`（`status_code=202`）<br>`backend/app/tasks/trigger_inbox.py:149`（`claim_pending_llm`）<br>`backend/app/tasks/trigger_inbox.py:295`（`_judge_with_llm`）<br>`backend/app/tasks/trigger_inbox.py:325`（`screen_pending_with_llm`）<br>`backend/app/tasks/runner.py:446`（心跳轮调二筛） | 开关 `super_agent.trigger`，**默认 off**；缺 secret 的 source 如实降级为 `unverified`，不假装验过 |
| 4 | 投机执行 | 受限版（纯函数判据 + READ 白名单） | **已实现** | `backend/app/agents/speculative.py:144`（`should_speculate`，纯函数零 LLM）<br>`backend/app/agents/speculative.py:165`（`speculative_read_only_guard`）<br>`backend/app/agents/speculative.py:362`（`maybe_create_speculative_task`）<br>`backend/app/agents/speculative.py:410`（`maybe_create_speculative_task_async`）<br>`backend/app/api/chat.py:1251`（挂钩点，fire-and-forget）<br>`backend/app/actions/bus.py:373`（ActionBus 唯一收口点上的 READ 闸） | 开关 `super_agent.speculative`，**默认 off**；闸门在总线收口处，不靠 prompt 约束 |
| 5 | 异步 ReAct Loop | 单趟 runner + 队列 | **有意不做** | `backend/app/tasks/runner.py:303`（`await _run_graph(state, config)` —— 单趟执行）<br>`backend/app/tasks/runner.py:266`（计划只有一步：`PLANNING → PLANNED`） | **理由（规约原文）**：现有语义已覆盖，改造收益不抵风险。无 ReAct 循环代码 —— 这是**有意**的，不是漏做 |
| 6 | Watchdog | 任务看门狗（停滞检测 + 重试子任务 + 死信） | **已实现** | `backend/app/tasks/watchdog.py:73`（`evaluate_watchdog`，纯函数判据）<br>`backend/app/tasks/watchdog.py:164`（`sweep_stalled_tasks`）<br>`backend/app/tasks/watchdog.py:234`（`_spawn_retry_child`）<br>`backend/app/tasks/watchdog.py:262`（`sweep_expired_speculative`）<br>`backend/app/tasks/runner.py:444`（巡检轮内调用） | 开关 `super_agent.watchdog`，**默认 off**；终态任务不迁出，失败上限写死为「不发明新状态」 |
| 7 | Inline & Spill | 上下文长度预算（Inline 全文 / Spill 单行） | **已实现** | `backend/app/retrieval/context_index.py:88`（`build_context_text`）<br>`backend/app/retrieval/context_index.py:113`（读 `super_agent.context_budget` 开关）<br>`backend/app/retrieval/context_index.py:138`（Spill 折叠行） | 开关 `super_agent.context_budget`，**默认 off**；截断不得改 `[n]` 编号（citation 读侧依赖编号一致） |
| 8 | 计算与状态及环境分离 | 后端（状态 SQLite）/ MCP server（工具） | **已实现** | `backend/app/tasks/repo.py:57`（`tasks` 表在 SQLite）<br>`backend/app/retrieval/mcp_client.py:29`（`search_mcp`）<br>`backend/app/retrieval/mcp_client.py:48`（stdio 模式拉起 MCP server 子进程） | 工具在**独立进程**，状态在本进程 SQLite；"已有，不动" |
| 9 | 多渠道接入（IM/邮件/GitHub） | 仅通用 webhook | **有意不做** | 唯一的接入面就是 `backend/app/api/tasks.py:408` 的 `POST /tasks/hooks/{source}`；`backend/app/api/` 与 `backend/app/tasks/` 下**搜不到**任何 slack / wechat / dingtalk / feishu / smtp / github / gitlab / jenkins 字样（核验命令见 §6） | **理由（规约原文）**：本地 demo 无真实事件源，做出来是假功能 |
| 10 | Worker 直接订阅 Thread | 任务级 webhook + dedup_key | **有意不做** | `backend/app/api/tasks.py:505`（`dedup_key = f"hook:{source}:{body.event_id}"`）<br>`backend/app/tasks/queue.py:165`（`if dedup_key:` 走唯一索引去重）<br>`backend/app/tasks/trigger_inbox.py:373`（收件箱侧同款 dedup_key） | **理由（规约原文）**：现有 dedup 已够用 |

**计数**：已实现 7（第 1/2/3/4/6/7/8 行）· 有意不做 3（第 5/9/10 行）· 未做 0。

---

## 2. Non-goals 逐条（规约 §1 汇总，4 条）

| Non-goal | 状态 | 理由 | 证据（file:line） |
|---|---|---|---|
| 常驻 Router 独立进程 | **有意不做** | 复用巡检循环当 Router 心跳，不新增进程 | `backend/app/main.py:394` —— 全仓只有 `_task_scheduler_loop` 一个常驻协程 |
| LLM 投机判定 | **有意不做** | 与「回环判据纯函数、不调 LLM」的既有决策相悖 | `backend/app/agents/speculative.py:144` —— `should_speculate` 是纯函数，判据里没有 LLM 调用 |
| 消息中间件 | **有意不做** | 进程内 `add_messages` reducer 已承担消息合并，不引外部 MQ | `backend/app/graph/state.py:77`（`messages: Annotated[Sequence[BaseMessage], add_messages]`） |
| 多租户 | **有意不做** | 单机 demo 无租户模型 | `backend/app/tasks/repo.py:57` 起 5 张任务域表均无 `tenant` 列；全 `backend/app` 搜 `tenant` 命中 0（核验命令见 §6） |

---

## 3. 开关现状：代码在 ≠ 机制在跑

| 键 | 机制 | 默认 | 单一真相源 |
|---|---|---|---|
| `super_agent.watchdog` | 任务看门狗 | **off** | `backend/app/config.py:334`（白名单）/ `:341`（默认值） |
| `super_agent.trigger` | Trigger 两级过滤 | **off** | 同上 |
| `super_agent.speculative` | 投机执行 | **off** | 同上 |
| `super_agent.context_budget` | 上下文长度预算 | **off** | 同上 |

- 读取侧：TTL 内存缓存（默认 5s），改开关不必重启进程 ——
  `backend/app/settings_store.py:94`（`is_switch_enabled`）。
- 写入侧：`backend/app/api/settings.py:57`（`PUT /api/settings/{key}`，admin + 键白名单）。
- 逃生舱纪律：任一开关关闭时，对应机制行为与未上线**逐字一致**。

---

## 4. 规约 ↔ 实现偏差（以实现为准）

| # | 规约原写 | 实现实际 | 漂移后的真实行号 | 处置 |
|---|---|---|---|---|
| 1 | secret 存 `extensions.config["env"]["TRIGGER_SECRET_{SOURCE}"]` | 读**环境变量** `os.environ` | `backend/app/tasks/trigger_filter.py:55`（`return os.environ.get(f"TRIGGER_SECRET_{source.upper()}")`；同文件 `:52-53` 的注释本身就写着「生产可改为从 extensions.config["env"] 读取」） | **已改正**（规约 §4 改成"环境变量 / 读 `os.environ`"，理由记在规约 §10） |
| 2 | 端点名 `api/tasks.py::hook_endpoint` | 端点函数名 `trigger_hook` | `backend/app/api/tasks.py:409`（`async def trigger_hook(`），路由装饰器在 `:408` | **已改正**（规约 §4 改成 `trigger_hook`，理由记在规约 §10） |

- **PRD 里记的行号（`:377` / `:49-55`）已漂移**：B2 / B3 批次改过这两个文件，
  上表是漂移后的真实行号。
- **第三处漂移（已由技术总监裁定并改正）**：规约 §8 守卫清单写的
  `backend/tests/api/test_autonomy_endpoint.py` **不存在**（整个 `backend/tests/api/` 目录都没有），
  实际文件是 `backend/tests/tasks/test_autonomy_endpoint.py`（该守卫文件确实存在，`:5` 行注明对应规约 §7）。
  ⇒ 规约 §8 该行已改为 `backend/tests/tasks/test_autonomy_endpoint.py`（提交 `9229012`），
  理由与前两处同源：**以实现为准**，规约里写不存在的路径比不写更糟。

---

## 5. 未核实清单（写清需要什么才能核实）

| 条目 | 现在能说什么 | 需要什么才能核实 |
|---|---|---|
| 守卫「能红」的复核 | **已由技术总监复核（本批之后）**：发布分支上后端全量四段 **3601 passed / 5 skipped / 0 failed**，含这 6 个守卫文件；另有 3 条相关锚点已实跑变异（`--only` 子集）确认**变异后守卫变红** | 想自己再验：`cd backend && pytest tests/tasks/test_watchdog.py tests/tasks/test_trigger_filter.py tests/agents/test_speculative.py tests/retrieval/test_context_budget.py tests/tasks/test_settings_store.py tests/tasks/test_autonomy_endpoint.py -q`（约 1 分钟） |
| 开关打开后的端到端行为 | 代码路径完整（§1 第 3/4/6/7 行），**未实测** | 起后端 + `PUT /api/settings/super_agent.trigger=true` + 打一发签名 webhook，看是否返回 202 且收件箱落 `PENDING_LLM`；需要 `DEEPSEEK_API_KEY`（二筛要真模型） |
| Trigger 二筛的判定质量 | 结构化契约在（`{accept, reason}`，`backend/app/tasks/trigger_inbox.py:295`），**质量未评测** | 一份带标准答案的二筛标注集 + 跑 `backend/app/evaluation/` 侧的评测集；目前**没有**这份集 ⇒ 报"未评测" |
| 投机任务的打扰纪律（永不主动外发） | 代码里结果只落任务域（`backend/app/agents/speculative.py:362`），**未实测** | 起后端 + 触发一次投机 + 确认无外发通道被调用；需要真模型 |
| 投机**只读预跑**的实际可用性 | **已实测（负面结论，不是"未验证"）**：投机判据覆盖的两个意图 `troubleshoot` / `claim` **全部**映射到 `it_support`（`backend/app/agents/speculative.py` 的 `_EMPLOYEE_BY_INTENT`），而它名下**没有 READ 档 MCP server** —— 只有 `shell_server`（DESTRUCTIVE）与 `workspace_server`（WRITE）⇒ 只读预跑拿到的每个工具都会被投机 READ 闸 DENY ⇒ **这条机制在当前 profile 声明下跑不出任何东西**（`usable=False`、`allowed_tools=[]`，由 `backend/app/agents/speculative.py:282` 的 `speculative_read_policy()` 给出，后端 `backend/app/api/autonomy.py` 的 `read_policy` 字段直接透出） | 要它能跑，**需要产品裁定**（不是代码缺陷）：① 给 `it_support` 挂一个 READ 档 MCP server；② 把投机意图从这两个意图摘掉；③ 接受现状，让面板照实显示"在跑但跑不出东西"。复现：`cd backend && .venv/Scripts/python.exe -c "from app.agents import speculative as s; print(s.speculative_read_policy())"` |
| 前端「自主运行」面板 | 组件存在（`frontend/src/components/AutonomyPanel.tsx`）+ 守卫存在（`frontend/tests/autonomyPanel.test.tsx`），**本批未跑 vitest** | `cd frontend && npx vitest run tests/autonomyPanel.test.tsx` |
| 官方原文与二手描述 | **未取得**（本批复核：官网目录与首页无该条目；`harness.deepseek.com` 404；网页搜索工具不可用） | 拿到原文 PDF / 官方链接后逐条核对本表的机制名与边界；在此之前本表**以项目内规约为准** |

---

## 6. 怎么复现本表的核对

本表所有 `file:line` 都是**可机器核对**的：下面这段 JSON 是锚点真相源，
配套脚本逐条检查"该行是否真的含预期内容"。

```json
[
  {"m": "Router", "f": "backend/app/graph/supervisor.py", "l": 392, "e": "class SupervisorAgent"},
  {"m": "Router", "f": "backend/app/main.py", "l": 394, "e": "async def _task_scheduler_loop"},
  {"m": "Router", "f": "backend/app/main.py", "l": 408, "e": "await run_due_tasks()"},
  {"m": "Router", "f": "backend/app/tasks/patrol.py", "l": 53, "e": "def mark_loop_alive"},
  {"m": "Worker", "f": "backend/app/tasks/runner.py", "l": 300, "e": "thread_id"},
  {"m": "Worker", "f": "backend/app/agents/deep_employee.py", "l": 269, "e": "thread_id"},
  {"m": "Worker", "f": "backend/app/tasks/queue.py", "l": 151, "e": "dedup_key"},
  {"m": "Trigger", "f": "backend/app/api/tasks.py", "l": 408, "e": "@router.post(\"/tasks/hooks/{source}\""},
  {"m": "Trigger", "f": "backend/app/api/tasks.py", "l": 409, "e": "async def trigger_hook("},
  {"m": "Trigger", "f": "backend/app/tasks/trigger_filter.py", "l": 49, "e": "def trigger_secret"},
  {"m": "Trigger", "f": "backend/app/tasks/trigger_filter.py", "l": 55, "e": "os.environ.get"},
  {"m": "Trigger", "f": "backend/app/tasks/trigger_filter.py", "l": 58, "e": "def verify_signature"},
  {"m": "Trigger", "f": "backend/app/tasks/trigger_filter.py", "l": 84, "e": "def prefilter_trigger"},
  {"m": "Trigger", "f": "backend/app/api/tasks.py", "l": 487, "e": "status_code=202"},
  {"m": "Trigger", "f": "backend/app/tasks/trigger_inbox.py", "l": 149, "e": "def claim_pending_llm"},
  {"m": "Trigger", "f": "backend/app/tasks/trigger_inbox.py", "l": 295, "e": "def _judge_with_llm"},
  {"m": "Trigger", "f": "backend/app/tasks/trigger_inbox.py", "l": 325, "e": "def screen_pending_with_llm"},
  {"m": "Trigger", "f": "backend/app/tasks/runner.py", "l": 446, "e": "trigger_inbox.screen_pending_with_llm()"},
  {"m": "投机", "f": "backend/app/agents/speculative.py", "l": 144, "e": "def should_speculate("},
  {"m": "投机", "f": "backend/app/agents/speculative.py", "l": 165, "e": "def speculative_read_only_guard"},
  {"m": "投机", "f": "backend/app/agents/speculative.py", "l": 362, "e": "def maybe_create_speculative_task("},
  {"m": "投机", "f": "backend/app/agents/speculative.py", "l": 410, "e": "def maybe_create_speculative_task_async("},
  {"m": "投机", "f": "backend/app/api/chat.py", "l": 1251, "e": "maybe_create_speculative_task_async"},
  {"m": "投机", "f": "backend/app/actions/bus.py", "l": 373, "e": "speculative_read_only_guard"},
  {"m": "ReAct(不做)", "f": "backend/app/tasks/runner.py", "l": 303, "e": "await _run_graph(state, config)"},
  {"m": "ReAct(不做)", "f": "backend/app/tasks/runner.py", "l": 266, "e": "PLANNED"},
  {"m": "Watchdog", "f": "backend/app/tasks/watchdog.py", "l": 73, "e": "def evaluate_watchdog("},
  {"m": "Watchdog", "f": "backend/app/tasks/watchdog.py", "l": 164, "e": "def sweep_stalled_tasks("},
  {"m": "Watchdog", "f": "backend/app/tasks/watchdog.py", "l": 234, "e": "def _spawn_retry_child("},
  {"m": "Watchdog", "f": "backend/app/tasks/watchdog.py", "l": 262, "e": "def sweep_expired_speculative("},
  {"m": "Watchdog", "f": "backend/app/tasks/runner.py", "l": 444, "e": "task_watchdog.sweep_stalled_tasks()"},
  {"m": "Inline&Spill", "f": "backend/app/retrieval/context_index.py", "l": 88, "e": "def build_context_text("},
  {"m": "Inline&Spill", "f": "backend/app/retrieval/context_index.py", "l": 113, "e": "super_agent.context_budget"},
  {"m": "Inline&Spill", "f": "backend/app/retrieval/context_index.py", "l": 138, "e": "spill_lines"},
  {"m": "状态/环境分离", "f": "backend/app/tasks/repo.py", "l": 57, "e": "CREATE TABLE IF NOT EXISTS tasks ("},
  {"m": "状态/环境分离", "f": "backend/app/retrieval/mcp_client.py", "l": 29, "e": "async def search_mcp("},
  {"m": "状态/环境分离", "f": "backend/app/retrieval/mcp_client.py", "l": 48, "e": "stdio"},
  {"m": "多渠道(不做)", "f": "backend/app/api/tasks.py", "l": 408, "e": "/tasks/hooks/{source}"},
  {"m": "Worker直订阅(不做)", "f": "backend/app/api/tasks.py", "l": 505, "e": "hook:"},
  {"m": "Worker直订阅(不做)", "f": "backend/app/tasks/queue.py", "l": 165, "e": "if dedup_key:"},
  {"m": "Worker直订阅(不做)", "f": "backend/app/tasks/trigger_inbox.py", "l": 373, "e": "hook:"},
  {"m": "NG:无独立Router", "f": "backend/app/main.py", "l": 394, "e": "_task_scheduler_loop"},
  {"m": "NG:无LLM投机判定", "f": "backend/app/agents/speculative.py", "l": 144, "e": "def should_speculate("},
  {"m": "NG:无消息中间件", "f": "backend/app/graph/state.py", "l": 77, "e": "add_messages"},
  {"m": "NG:无多租户", "f": "backend/app/tasks/repo.py", "l": 57, "e": "CREATE TABLE IF NOT EXISTS tasks ("},
  {"m": "开关", "f": "backend/app/config.py", "l": 334, "e": "SUPER_AGENT_SWITCH_KEYS"},
  {"m": "开关", "f": "backend/app/config.py", "l": 341, "e": "SUPER_AGENT_SWITCH_DEFAULTS"},
  {"m": "开关", "f": "backend/app/settings_store.py", "l": 94, "e": "def is_switch_enabled("},
  {"m": "开关", "f": "backend/app/api/settings.py", "l": 57, "e": "@router.put"},
  {"m": "守卫", "f": "backend/tests/tasks/test_settings_store.py", "l": 5, "e": "super-agent-alignment-spec.md"},
  {"m": "守卫", "f": "backend/tests/tasks/test_watchdog.py", "l": 5, "e": "super-agent-alignment-spec.md"},
  {"m": "守卫", "f": "backend/tests/tasks/test_trigger_filter.py", "l": 5, "e": "super-agent-alignment-spec.md"},
  {"m": "守卫", "f": "backend/tests/agents/test_speculative.py", "l": 5, "e": "super-agent-alignment-spec.md"},
  {"m": "守卫", "f": "backend/tests/retrieval/test_context_budget.py", "l": 5, "e": "super-agent-alignment-spec.md"},
  {"m": "守卫", "f": "backend/tests/tasks/test_autonomy_endpoint.py", "l": 5, "e": "super-agent-alignment-spec.md"},
  {"m": "守卫", "f": "frontend/tests/autonomyPanel.test.tsx", "l": 4, "e": "Super-agent"}
]
```

核对命令（仓库根目录执行，**不跑 pytest**，纯静态）：

```bash
python deliverables/ai-vrstaff-b4-ledger-2026-11-20-anchor-check.py
```

它会逐条打印 `✔/✘` 并在最后给命中数；任一条 `✘` ⇒ 退出码非 0。

「有意不做」两条的**缺席**证据用这两条命令核（命中 0 才算成立）：

```bash
rg -in "slack|wechat|weixin|dingtalk|feishu|lark|smtp|github|gitlab|jenkins" backend/app/api backend/app/tasks
rg -in "tenant" backend/app --glob '!**/learn/**'
```

---

## 7. 与本仓库其它文档的关系

- 规约（设计意图）：`specs/super-agent-alignment-spec.md` —— §1 映射表、§10 对账记录。
- 本文（实现现状）：只回答"代码里到底有没有"。
- 批次报告：`deliverables/ai-vrstaff-b4-ledger-2026-11-20.md` —— 本次对账的改动、验证、影响面、回滚。
