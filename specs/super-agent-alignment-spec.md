# SDD 规约：Super-agent 架构对齐（Watchdog / Trigger / 投机执行 / 上下文预算）

状态：**已实现**（2026-11-02 规约落定并实施完成）。本文是「Super-agent 架构对齐」批次的唯一规约；
`AGENTS.md` 后续补记章节是其摘要视图，冲突时以本文为准。

背景：DeepSeek Harness《Super-agent 设计探索》（2026-10-31）提出 Router+Worker 双层、
事件驱动 Trigger、投机执行、异步 ReAct、Watchdog、Inline&Spill 六件套。本项目
（主管 supervisor + 数字员工 + ActionBus + 任务域）与其映射度很高，但探查确认
四处**真实空位**。本批次择其可行者补齐，其余**明确不做**。

---

## 1. 映射表与「明确不做」

| 文章机制 | 本项目对应 | 本批次处置 |
|---|---|---|
| Router（常驻全局协调节点） | supervisor（per-request）+ 巡检循环（唯一常驻物） | **复用巡检当 Router 心跳**（不新增进程） |
| Worker（隔离会话并发执行） | 数字员工（任务域 + 图隔离 thread_id） | 已有，不动 |
| 事件驱动 Trigger + 两级过滤 | webhook（无验签、无过滤） | **补齐**（批次 3） |
| 投机执行 | 无 | **受限版补齐**（批次 4） |
| 异步 ReAct Loop | 单趟 runner + 队列 | **不做**（现有语义已覆盖，改造收益不抵风险） |
| Watchdog | 无（队列无重试上限/卡死检测/死信处理） | **补齐**（批次 2） |
| Inline & Spill | 条数预算（top_k）有、长度预算无 | **补齐**（批次 5） |
| 计算与状态及环境分离 | 后端(状态 SQLite) / MCP server(工具) 天然分离 | 已有，不动 |
| 多渠道接入（IM/邮件/GitHub） | 仅通用 webhook | **不做**（本地 demo 无真实事件源，做出来是假功能） |
| Worker 直接订阅 Thread | 任务级 webhook + dedup_key | **不做**（现有 dedup 已够用） |

**Non-goals（汇总）**：常驻 Router 独立进程；LLM 投机判定（与「回环判据纯函数
不调 LLM」的既有决策相悖）；消息中间件；多租户。

## 2. 总开关契约（所有机制的逃生舱）

四个运行时开关，键名在 `app/config.py` 集中声明（单一真相源）：

| 键 | 机制 | 默认 |
|---|---|---|
| `super_agent.watchdog` | 任务看门狗 | off |
| `super_agent.trigger` | Trigger 两级过滤 | off |
| `super_agent.speculative` | 投机执行 | off |
| `super_agent.context_budget` | 上下文长度预算 | off |

- 存储新表 `app_settings(key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)`；
  repo 层自带 `ensure_schema()`（「读任务的函数必须自己保证表存在」先例）。
- API：`GET /api/settings` / `PUT /api/settings/{key}`（均 admin，键与值白名单校验）。
- 读取侧 TTL 内存缓存（默认 5s）：改开关不必重启进程，最多延迟一个缓存窗口。
- ⭐ **逃生舱纪律**：任一开关关闭时，对应机制的行为与未上线**逐字一致**。
  每个机制的守卫必须含一条「关掉开关 == 原行为」断言。

## 3. Watchdog 任务看门狗（批次 2）

- **判据层** `app/tasks/watchdog.py`：纯函数（office.py / escalation.py 同款分层，
  不碰 DB / 不调 LLM）。输入 = task 行 + `task_events` 序列 + 阈值参数 +
  now；输出 = `WatchdogVerdict(stalled: bool, poison: bool, action, reason)`。
  - 判据 ①：`status=EXECUTING` 且最新事件距今超 `WATCHDOG_STALL_SECONDS`（默认 900）。
  - 判据 ②：`status=FAILED` 且连续 FAILED 次数 ≥ `WATCHDOG_MAX_FAILURES`（默认 3）→ poison。
  - 判据全部从 `task_events` 推导，**零 schema 变更**。
- **执行层**（`runner.py::run_due_tasks` 巡检轮内、scan_due 之前）：
  - stalled 未超重试上限 → 任务 CAS `EXECUTING→FAILED`（**转移表合法迁移**——
    `EXECUTING→PENDING` 不在表里，不许发明）+ **新建子任务**重试
    （`parent_task_id` 保留谱系，`source=watchdog_retry` 入队；与过期审批
    清扫"重做由新建子任务承担"同款先例）；
  - 重试超上限（沿 parent 链连续 FAILED 计数 ≥ `WATCHDOG_MAX_FAILURES`）→
    **死信**：FAILED + reason 写明重试超限，不再建子任务；
  - 终态任务永不迁出（state_machine I1 不变量不被 watchdog 破坏）；
    本进程 `_INFLIGHT_TASKS` 里的任务跳过（正在跑 ≠ 卡死）。
- 开关关闭 → sweep 直接 return，行为与未上线一致。

## 4. Trigger 两级过滤（批次 3）

- 新表 `trigger_inbox(id INTEGER PK, source, event_id, payload_json, prefilter_result,
  llm_result, status, task_id, created_at)`。status ∈ `PENDING_LLM / ACCEPTED /
  SKIPPED / FAILED_CREATE`。dedup 沿用 `hook:{source}:{event_id}`。
- **第一级（同步，纯函数）** `app/tasks/trigger_filter.py::prefilter_trigger`：
  规则 = 员工存在 / 标题与目标非空 / 黑名单词命中 / 重复 event_id。webhook 端点
  （`api/tasks.py::trigger_hook`，**实现为准**）验签后同步预筛，结果落箱，**立即 202 返回**
  （body 带 `prefilter: passed|rejected`），不阻塞调用方。
- **验签**：HMAC-SHA256，`X-Signature` 头；secret 按 source 存**环境变量**
  `TRIGGER_SECRET_{SOURCE}`（读 `os.environ`，**实现为准**）。
  ⭐ **缺 secret 的 source 如实降级**：跳过验签并在响应体声明
  `signature: unverified`——不假装验过（白名单必须诚实的同款纪律）。
- **第二级（异步，LLM）**：巡检心跳轮取 `PENDING_LLM` 收件 → 结构化二筛
  （`{accept: bool, reason: str}`）→ ACCEPTED 建任务（写回 task_id）或 SKIPPED。
  LLM 不可用 → 保持 `PENDING_LLM` 下轮重试，**不静默丢弃**；预筛拒绝的**不消耗 LLM**。
- 开关关闭 → webhook 行为与现状逐字一致（无验签、无预筛、直接建任务），收件箱不启用。

## 5. 投机执行·受限版（批次 4）

- **判据** `app/agents/speculative.py::should_speculate`：纯函数。输入 =
  意图（复用 route_after_intent 产出，零额外 LLM）+ 用户消息 + 该会话进行中投机集合。
  判据 = 意图 ∈ {troubleshoot, claim} ∧ 消息含可独立跟进的问题特征（问句/故障词）
  ∧ 会话无进行中投机。
- **安全边界**（复用现成闸门，不新造）：投机任务只绑 READ 档工具白名单
  （检索/诊断类）；`ActionBus` READ 自动执行即运行边界；任务**永不**产生
  EXTERNAL/DESTRUCTIVE（变异守卫钉住）。
- **打扰纪律**：结果只落任务域，用户再次问起时经现有 fusion 引用交付，
  **永不主动外发**。投机任务 title 前缀 `[投机]`，超时（默认 24h）自动 CANCELLED
  （并入 watchdog 扫描）。
- 挂钩点：`api/chat.py::create_initial_state` 附近，图执行前 fire-and-forget
  （`asyncio.create_task`，失败只记日志——降级不崩但吭声）。
- 开关关闭 → 挂钩点零行为。

## 6. Inline & Spill 上下文预算（批次 5）

- `app/retrieval/context_index.py::build_context_text` 加 `CONTEXT_CHAR_BUDGET`
  （config，默认 6000，开关关闭时无预算 = 现状）：
  - **Inline**：预算内条目全文（按检索排序优先，确定性截断，非 LLM 挑选）；
  - **Spill**：超出条目降为一行 `[n] 标题`，末尾标注「其余条目已折叠，可要求展开」。
- ⭐ **编号稳定性**：截断**不得改变**任何条目的 `[n]` 编号（citation.py 行首
  `[n]` 校验依赖编号一致）；守卫断言截断后 citation 校验仍自洽。

## 7. 可视化契约（批次 6）

- 后端 `GET /api/observability/autonomy`（task:read）：watchdog 事件流（近 20）、
  trigger 漏斗（received → prefilter_passed → llm_accepted → task_created /
  skipped 计数）、投机任务列表。**数据端点降级 200 + body 说真话**（各源独立
  degraded 标记；二元就绪语义才用 503——健康语义分界线）。
- 前端：观测页 dashboard 页签新增「自主运行」面板（漏斗横向条形 = G2 转置坐标
  纪律；watchdog 事件用 SemanticTag 标级别）；管理页新增「自主运行开关」区
  （接 settings API，含「关闭即回滚」说明）。
- **演示档纪律**：面板真实 API 优先，无数据显示空态，**不放假数据**。

## 8. 验收判据（守卫清单）

| 守卫 | 钉住的性质 |
|---|---|
| `tests/tasks/test_settings_store.py` | KV 表自建 schema + TTL 缓存 + 白名单 |
| `tests/tasks/test_watchdog.py` | 判据纯函数逐条 + 终态不迁出 + 开关关闭零行为 |
| `tests/tasks/test_trigger_filter.py` | 预筛逐规则 + 验签/如实降级 + 202 不阻塞 + 预筛拒绝不耗 LLM |
| `tests/agents/test_speculative.py` | 判据纯函数 + READ 白名单不可逃逸（变异）+ 会话去重 + 关闭零行为 |
| `tests/retrieval/test_context_budget.py` | 预算截断 + 编号不变 + citation 自洽 |
| `backend/tests/tasks/test_autonomy_endpoint.py` | 200 + body 说真话 + degraded 标记 |
| `frontend/tests/autonomyPanel.test.tsx` | 面板渲染 + 空态非假数据 |

每条守卫按项目纪律**证明能红**（变异产品行为 → 守卫变红）。

## 9. 已知限制

- 单进程 SQLite：TTL 缓存在多 worker 部署下会短暂不一致（单机 demo 可接受）。
- LLM 二筛质量依赖模型；结构化输出解析失败按「不采纳」处理并记录原文（可回溯）。
- 投机任务与用户意图判据同为纯函数，宁可漏判不可误判（漏判 = 少个后台任务，
  误判 = 浪费算力且污染任务列表）。

## 10. 规约 ↔ 实现对账（2026-11-20）

> 本节记「规约写的」与「代码做的」不一致的地方。**原则：以实现为准** ——
> 规约描述的是设计意图，实现才是运行行为的真相源；按规约找不到地方的规约，
> 排障时比没有规约更糟。

| # | 规约原写 | 实现实际 | 实现位置 | 处置 |
|---|---|---|---|---|
| 1 | secret 存 `extensions.config["env"]["TRIGGER_SECRET_{SOURCE}"]` | 读**环境变量** `os.environ["TRIGGER_SECRET_{SOURCE}"]` | `backend/app/tasks/trigger_filter.py:55`（`trigger_secret()`；其 docstring 52-53 行自己就写着「生产可改为从 extensions.config["env"] 读取」） | **已改正**（§4，理由见下） |
| 2 | webhook 端点 `api/tasks.py::hook_endpoint` | 端点函数名 `trigger_hook`，路由 `POST /tasks/hooks/{source}` | `backend/app/api/tasks.py:409`（函数）、`:408`（路由装饰器） | **已改正**（§4，理由见下） |

**为什么以实现为准**：① 实现是唯一被运行、也被守卫覆盖的东西
（`backend/tests/tasks/test_trigger_filter.py` 钉住验签三态与预筛逐条规则）；
② 改实现会改运行行为，而本批次明确不改后端行为，**改规约是零运行时风险的唯一选项**；
③ 规约里写一个不存在的存储位置或端点名，排查者「按图索骥」必然扑空 ——
这正是本次对账要消灭的风险本身。

**尚未改动的第三处漂移（待裁定）**：§8 守卫清单写的
`backend/tests/api/test_autonomy_endpoint.py` 在仓库里**不存在**，实际文件是
`backend/tests/tasks/test_autonomy_endpoint.py`。本批次只改派单点名的两处，
这一处**未改**（改法：§8 表格该行路径改为 `backend/tests/tasks/test_autonomy_endpoint.py`），
需技术总监确认后处理。

**对账明细**：逐条状态表（机制 → 映射 → 状态 → file:line）见
`docs/interview/07_super_agent_alignment_status.md`。
