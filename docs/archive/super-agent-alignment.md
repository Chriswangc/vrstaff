# 归档：Super-agent 运行时对齐与编排评审修复（v1）

> ⚠️ **本文件描述 v1 的 Super-agent 运行时（Watchdog / Trigger 两级过滤 / 投机执行 / 上下文预算），
> 已在切片 3 随旧单步路径删除；编排评审修复条目里的判据已移到 `docs/lessons/`。
> 这里只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`。

## ⭐ Super-agent 架构对齐（2026-11-02：Watchdog / Trigger 两级过滤 / 投机执行·受限版 / 上下文预算）

对照 DeepSeek《Super-agent 设计探索》补齐四个机制，规约 `specs/super-agent-alignment-spec.md`
是唯一真相源（含映射表与"明确不做"清单）。**全部默认关，运行时可切，页面可视化**。

- **运行时开关基建**（批次 1）：`app_settings` KV 表 + `app/settings_store.py`（TTL 缓存）+
  `GET/PUT /api/settings`（仅 admin）。⭐ 键白名单 = `config.SUPER_AGENT_SWITCH_KEYS`——白名单外的
  键写入拒绝（400），否则"可写任意配置"是隐藏注入面。⭐ **逃生舱纪律**：任一开关关闭时对应机制
  行为与未上线**逐字一致**，每机制守卫各有一条"关闭 == 原行为"断言。改开关不必重启（TTL ≤5s 生效）。
- **Watchdog**（批次 2，`app/tasks/watchdog.py`）：纯函数判据层（office.py/escalation.py 同款分层）
  + 巡检轮 sweep（`runner.run_due_tasks` 内、scan_due **之前**）。判据从 `task_events` 推导，零 schema
  变更：EXECUTING 停滞超 `WATCHDOG_STALL_SECONDS` → 杀；沿 parent 链连续失败达
  `WATCHDOG_MAX_FAILURES` → 杀+死信。投机任务超时取消挂同一轮扫描。⭐ **stalled 善后是
  `EXECUTING→FAILED` + 新建重试子任务**（parent_task_id 保谱系 + mark_due 让下轮 scan_due 收走）
  —— `EXECUTING→PENDING` **不在转移表里**，不许发明非法迁移；子任务走 `repo.create_task +
  mark_due` 而不是 `queue.enqueue`（enqueue 内部自己 create_task，再调一次会造出孤儿任务）。
  ⭐ 进程内 `_INFLIGHT_TASKS` 里的任务跳过 —— 正在跑 ≠ 卡死。
- **Trigger 两级过滤**（批次 3，`tasks/trigger_filter.py` + `tasks/trigger_inbox.py`）：
  webhook（开关开启时）HMAC 验签 → 程序预筛（纯函数）→ 落收件箱 → **立即 202**
  （`JSONResponse(status_code=202)`；返回 dict 只会得到 200）→ 巡检心跳轮 LLM 二筛。
  ⭐ 验签三态 verified/invalid/**unverified**：缺 secret 的 source 如实声明 unverified 不拒绝
  ——不假装验过（白名单必须诚实）。⭐ 预筛拒绝的不消耗 LLM；LLM 不可用保持 `PENDING_LLM`
  下轮重试，**不静默丢弃**；解析失败按不采纳且原文可回溯。secret 走 env `TRIGGER_SECRET_{SOURCE大写}`。
- **投机执行·受限版**（批次 4，`app/agents/speculative.py`）：纯函数判据（意图 ∈
  {troubleshoot, claim} + 特征词 + 会话去重），挂钩在 **chat.py 图执行完成后**（意图已由图内真实
  分类产出，零额外 LLM）——不挂图前是因为 intent 那时还不存在。fire-and-forget 建只读任务
  （失败只记日志不影响对话）。⭐ **READ 白名单钉在 ActionBus 唯一收口点**
  （`bus.invoke` 状态闸后新增投机闸：task.source=speculative 且 risk≠READ → DENIED；READ 动作
  零开销不查库）——prompt 约束只是愿望，收口点挡住才逃不掉。守卫用"同款动作换 source 就从
  DENIED 变 EXECUTED"做对照，证明拦的确实是投机闸。
- **Inline & Spill**（批次 5，`retrieval/context_index.py::build_context_text`）：字符预算
  `CONTEXT_CHAR_BUDGET`（默认 6000），Inline 按检索序整条放，超出降为 `[n] (标签) 标题` 单行。
  ⭐ **编号稳定性**：截断不得改变任何条目的 `[n]` 编号（citation.py 读侧按行首 [n] 校验）；
  ⭐ 至少一条 Inline（第一条超预算也放——空上下文比超预算更糟，模型会自由发挥）。
- **可视化**（批次 6）：`GET /api/observability/autonomy` 三源汇总，⭐ **恒 200 + 各源独立
  degraded**（部分失败的数据端点，健康语义分界线）；观测页「自主运行」页签
  （`AutonomyPanel.tsx`）+ 管理页「自主运行开关」区（`AutonomySwitches.tsx`）。
  空态走 fetchPhase 共享判定，两个组件已登记 `FETCH_STATE_CONSUMERS`。
- ⭐ **lint 抓到过一个测试抓不到的真 bug**：trigger_inbox 的 LLM 二筛引用了不存在的
  `_SYSTEM_PROMPT`（真名 `_SCREEN_SYSTEM_PROMPT`）——单测全绿因为测试 mock 掉了那个函数；
  F821 在 import 期就炸。新模块先过 ruff 再跑测试。

守卫：`tests/tasks/test_settings_store.py`(10) / `test_watchdog.py`(15) / `test_trigger_filter.py`(15) /
`test_autonomy_endpoint.py`(4) + `tests/agents/test_speculative.py`(15) +
`tests/retrieval/test_context_budget.py`(8) + `frontend/tests/autonomyPanel.test.tsx`(4)。

## ⭐ 编排评审修复实施 + 全面体检修复（2026-11-04，批次 8-AG）

实施 `specs/orchestration-review-fix-spec.md` S1-S5（10-30 落盘、一直未实施的 P0/P1）
+ 全面体检三路侦察（45+ 条候选）的高/中优修复。交付报告与全量改动清单：
`deliverables/engineering-assurance/orchestration-review-implementation-2026-11-04-8ag.md`。
落地摘要：router 图缓存拆双（S1/P0）、审批建单+挂起同事务 + EXECUTING 停滞动作行
巡检（S2）、高风险回传 citations 侧车 + resume_node 白名单（S3）、魔法数字收敛 +
docstring 批处理（S4/S5）、`.dockerignore`、SSE token 弃 query 改 header、
Neo4j 凭据 env 化、dispatch_query 卸线程、feedback 鉴权、mypy non-strict 起步
（基线 143 错误记账不清）。
