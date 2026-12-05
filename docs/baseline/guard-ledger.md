# 守卫台账（切片 0 立标尺）

> 用途：重构会成批删功能、删守卫。**没有台账 ⇒ 删着删着就没人知道哪条不变量没人守了**。
> 本表是"哪些守卫留、哪些随功能删"的唯一清单。
>
> 配套：`slice0-baseline.md`（结构基线）、`mutation-matrix-freeze.md`（变异矩阵冻结）。

---

## 1. 承重墙守卫 —— 保留，改造后必须继续绿

四条安全承重墙（规约决策 1）：**每条对外答案必过合规层 / ActionBus 是副作用唯一出口 /
任务状态机与审批恢复 / 检索权限过滤**。

| # | 承重墙 | 守卫文件（已核对存在） | 钉住的性质 |
|---|---|---|---|
| 1 | 合规层 | `tests/agents/test_safety_rules_per_answer.py` | 4 条合规规则**逐条答案**生效 |
| 1 | 合规层 | `tests/agents/test_transfer_disclaimer_guard.py` | 转人工短路路径也必带声明 |
| 1 | 合规层 | `tests/agents/test_safety_empty_answer_degradation.py` | 上游空答案时安全层**不整层跳过** |
| 2 | ActionBus | `tests/actions/test_risk_gate.py` | 风险闸 + 缺省 DESTRUCTIVE + 自审批拦截 |
| 2 | ActionBus | `tests/actions/test_idempotency.py` | 幂等 + 双闸 + 审计三件 |
| 2 | ActionBus | `tests/actions/test_bypass_guard.py` | AST：副作用必经 `ActionBus.invoke` |
| 2 | ActionBus | `tests/actions/test_exit_point_guard.py` | 出口点扫描（唯一出口） |
| 2 | ActionBus | `tests/actions/test_resume.py` | 批准后动作真的执行 + `approved_by` 回写 |
| 2 | ActionBus | `tests/actions/test_executing_recovery.py` | 建单与挂起同事务 + 停滞动作行收敛 |
| 2 | ActionBus | `tests/actions/test_action_sink.py` | 动作事件 sink（harness 的 step 事件要复用） |
| 3 | 状态机与审批 | `tests/tasks/test_state_machine.py` | 9 状态 + 穷尽转移表 + 终态不可迁出 |
| 3 | 状态机与审批 | `tests/tasks/test_repo.py` | 表 schema + CAS 比较并置换 + 事件 append-only |
| 3 | 状态机与审批 | `tests/tasks/test_approval.py` | 自审批拦截 + 审批后闭环 |
| 3 | 状态机与审批 | `tests/tasks/test_approval_seam_e2e.py` | bus→SSE→批准→重放→收敛的层间接缝 |
| 3 | 状态机与审批 | `tests/tasks/test_action_family_guard.py` | 审批"不可改判"由 DB CAS 仲裁 |
| 3 | 状态机与审批 | `tests/tasks/test_queue.py` / `test_queue_race_guard.py` | 三触发面去重 + 并发窗口收敛 |
| 3 | 状态机与审批 | `tests/tasks/test_watchdog.py` | 看门狗判据纯函数（默认开策略见切片 3） |
| 4 | 检索权限 | `tests/test_permissions_semantics.py` | 权限三态语义 + 每个调用点都传 scope |
| 4 | 检索权限 | `tests/test_recall_scope_policy.py` | 每条召回路径要么受控要么已声明豁免 |
| 4 | 检索权限 | `tests/test_state_get_default_trap.py` | `state.get(k, default)` 在值为 None 时失效 |
| — | 状态契约 | `tests/graph/test_state_declared_keys_guard.py` | 节点返回的 state 键必须先在 AgentState 声明 |
| — | 图缓存 | `tests/graph/test_router_cache_separation.py` | 同步/异步图缓存隔离（单例仍需双份） |
| — | 数据根 | `tests/test_data_root_single_source.py` | 运行时数据根单一真相源 |
| — | 健康语义 | `tests/test_health_semantics_guard.py` | 三处不许再撒谎（后端/start.sh/compose 探针） |
| — | 办公室降级 | `tests/test_office_endpoint.py`（切片 1 已改写为**纯函数层**，文件保留） | 降级 ⇒ `work_state="unknown"`，不得是 `idle` |
| — | 测试隔离 | `tests/test_isolation_guard.py` | 绝不写生产库 |
| — | 脚本编码 | `tests/test_script_encoding_guard.py` | `.bat/.cmd` 纯 ASCII 无 BOM；`.ps1` 的 BOM 纪律 |
| — | 凭据 | `tests/test_config_security.py` | 密钥形状 + 环境模板结构规则（本切片新增 T7–T10） |
| — | 文档数字 | `tests/docs/test_docs_match_code.py` | 文档与代码数字一致（DAG 用例随切片 1 删除） |
| — | 评测 | `tests/evaluation/test_action_guards.py` | L1 动作守门断言 |
| — | 记忆 | `tests/memory/test_org_facts.py` | 只从 DONE 沉淀 + 可回溯撤销 + 拒个人画像 |

## 2. 随功能删除的守卫（按**用例**粒度，不是按文件）

⚠️ 有些文件**一文件含两类**：例如 `tests/test_dispatch_context_guard.py` 同时含
"派单上下文"与"supervisor 提示逐字"两类断言 —— 按文件删会误伤，按用例删才准。

| 被删功能 | 归属切片 | 守卫文件 |
|---|---|---|
| 意图识别 / 实体抽取 | 1 | `tests/test_intent_entity_merge.py`、`tests/evaluation/test_intent_boundary_alignment.py` |
| supervisor 逐字提示 / 派单上下文 | 1 | `tests/test_dispatch_context_guard.py`（按用例） |
| 派单注入（旧判据：意图没被带偏） | 1 | `tests/test_dispatch_injection_guard.py`、`tests/evaluation/test_dispatch_injection_suite.py` |
| 升级回环 / 主管咨询回环 | 1 | `tests/graph/test_escalation_guard.py`、`tests/graph/test_chief_consult_loop_guard.py` |
| 答案融合与合并 | 1 | `tests/agents/test_fusion_supplementary_merge.py`、`tests/graph/test_fusion_hop_alignment_guard.py`、`tests/agents/test_hop_primary_priority_guard.py` |
| 已用节点计数 | 1 | `tests/graph/test_used_agents_counts_producers.py` |
| 三套命名空间（节点名/输出键） | 1 | `tests/test_agent_output_keys.py`、`tests/test_node_registry_guard.py` |
| 诊断 ReAct + 预算壳 + 记忆 | 1 | `tests/agents/test_diagnostic_*.py`、`tests/test_diagnostic_*.py` |
| WeKnora / MCP 检索源身份 | 1 | `tests/test_weknora_*.py`、`tests/test_mcp_retrieval_capability.py` |
| 投机执行 | 1 | `tests/agents/test_speculative.py`、`tests/tasks/test_speculative_*.py` |
| 判定层 | 1 | `tests/test_judgment_*.py`、`tests/test_decision_client.py`、`tests/test_judgment_thresholds.py` |
| DAG 画布 | 1 | ✅ **已删（切片 1，提交 `00cca63`）**：`frontend/tests/dagCanvas*.test.*`、`frontend/tests/dagTopologySync.test.ts`、`frontend/e2e/dagCanvas.spec.ts`、`backend/tests/graph/test_dag_canvas_matches_live_graph.py`、`backend/tests/test_frontend_dag_topology_parity_guard.py` |
| 多跳编排套件 | 1 | `tests/evaluation/test_multihop_suite.py` |
| Trigger 二筛 | 3 | `tests/tasks/test_trigger_filter.py`、`tests/tasks/test_trigger_funnel_closure_guard.py` |
| deepagents | 2 | `tests/agents/test_deep_employee.py` |
| 员工节点 / handoff / 岗位 profile | 2 | `tests/graph/test_employee_nodes.py`、`tests/graph/test_employee_tools.py`、`tests/tasks/test_handoff.py`、`tests/test_transfer_handoff.py` |
| 拓展管理写接口 | 2 | `frontend/tests/extensionStatus.test.ts`、`frontend/e2e/extensions.spec.ts` |

### 2.1 切片 1（停用闸门 `06999e0` 之后）的测试分诊 —— 2026-12-06

⚠️ 背景：决策 71 起，`/api/tasks` · `/api/approvals` · `/api/employees` · `/api/office`
**显式 503 + 迁移标记** ⇒ 17 个既有测试文件里 105 条断言变红。
按「**守卫随功能同生共死**」+「按**用例**粒度删，不是按文件删」处理。

⭐ **判定口径（三条，逐条执行）**：
① **HTTP 打在已停用端点上的用例** ⇒ 随端点下线；
② **纯函数 / 数据层 / 源码扫描守卫** ⇒ 活着，**保留**（哪怕同一个文件里）；
③ **语义还在、只是探针端点没了** ⇒ **换探针**，不删（如权限效果层改打仍然活着的受保护端点）。

| 被删/被改的守卫文件 | 处置 | 为什么 | 替代它的新守卫 |
|---|---|---|---|
| `tests/tasks/test_approval_api.py` | **整文件删除** | 全部用例打 `/api/tasks` + `/api/approvals` + `/api/employees` 的 HTTP 行为 | 自审批/不可改判 → `tests/tasks/test_approval.py` + `tests/tasks/test_action_family_guard.py`（纯数据层）；`/api/taskmeta/health` 的"不被遮蔽" → `tests/test_slice1_migration_gate.py::test_taskmeta_health_is_not_disabled` |
| `tests/tasks/test_task_api_routes.py` | **整文件删除** | 全部是任务/审批路由的 HTTP 行为（队列路由遮蔽、run/scan/decide） | 队列层语义 → `tests/tasks/test_queue.py`；CAS → `tests/tasks/test_action_family_guard.py` |
| `tests/test_office_endpoint.py` | **改写为纯函数层**（文件保留） | 办公室端点已停用；但「降级 ⇒ unknown 不是 idle」是**承重墙**语义 | 改打 `app/tasks/office.py` 纯函数 + `app/api/tasks.py::_office_employee_payload`（不再走 HTTP） |
| `tests/test_number_truth_source.py` | **改写**（8 条失败用例） | 名册/办公室端点已停用；「两处忙闲判定必须一致」「总数是真总数」仍活 | 直接调端点函数（`list_employees` / `list_office` / `office_employee_detail`）+ 数据层计数函数（`repo.count_tasks` / `employee_status_counts`） |
| `tests/test_promise_honesty.py` | **改写 `TestEmployeeStatsCarryWindow`** | 名册/办公室端点已停用；「统计必须带窗口天数」仍活 | 直接调 `repo.employee_task_stats` / `api.tasks._office_stats` / `_empty_employee_stats`；**同文件其它类（转人工唯一生产点等源码扫描守卫）原样保留** |
| `tests/test_employees_roster_fields.py` | **按用例** | `TestRosterResponse` / `TestDerivedBusy` / 全新库 HTTP 用例打 `/api/employees` | 注册表层逐键读取 + `repo.employee_task_stats` 自建表 → 保留在同文件 |
| `tests/test_role_permission_effectiveness.py` | **按用例 + 换探针** | 7 条用例拿 `/api/tasks` 当"权限是否生效"的探针 | 探针换成仍然活着的 `/api/admin/users`（user:manage）与 `/api/admin/roles`（role:manage）；11 条 admin/矩阵用例原样保留 |
| `tests/test_permission_capability_visibility.py` | **按用例 + 换探针** | T3 拿 `/api/tasks` 当探针 | T3 探针换成 `POST /api/admin/users`；T1/T2/T4/T5（含 `PERMISSION_GATE_FILES` 双向对账）原样保留 |
| `tests/tasks/test_queue.py` | **按用例** | `TestWebhookEndpoint` 打 `/api/tasks/hooks/onboarding` | 队列层去重/认领/巡检（`TestEnqueueDeduplication` 等）原样保留 |
| `tests/tasks/test_display_names.py` | **按用例** | N5 打 `/api/approvals` 与 `/api/tasks/{id}/actions|events` | N1/N2/N3 纯函数层（两套口径 / 不进映射 / actor 三形态）原样保留；N4/N6/N7 原样保留 |
| `tests/tasks/test_action_family_guard.py` | **按用例** | `TestUnknownTaskIs404` 打 `/api/tasks/{id}` | CAS 定案 / 终态名单 / 待批集合 / 并发护栏原样保留 |
| `tests/tasks/test_degraded_task_visibility.py` | **按用例** | 端点级用例打 `GET /api/tasks` | 改打 `repo.list_tasks` 的数据层行（用户读的就是这一行的 `result_json`） |
| `tests/tasks/test_trigger_filter.py` | **按用例** | 端点级管线用例打 `/api/tasks/hooks/{source}` | 验签三态 / 预筛逐条规则 / 二筛（`screen_pending_with_llm`）原样保留 |
| `tests/test_dispatch_injection_guard.py` | **按用例** | G8 打 `POST /api/tasks` | 长度收敛仍由 G3 的纯函数用例（`sanitize_dispatch_input` + `MAX_DISPATCH_INPUT_CHARS`）守着；G1–G7 原样保留 |
| `tests/test_count_semantics.py` | **按用例** | 端点级 total 下发用例打 `/api/tasks` + `/api/approvals` | repo 层计数用例（真总数 vs 页长）+ trace 窗口 + 大盘文档数口径原样保留 |
| `tests/render_points.py` | **保留** | 它是**共享测试辅助模块**（族性质 / 扫描实现），不是被停用功能的守卫 | — |

⚠️ **变异锚点同生共死**（AGENTS.md「删掉的功能连同它的守卫和变异锚点一起删」）：
本批从 `backend/scripts/dev/verify_e2e_catches_regressions.py` 撤下 **8 条**锚点
（合计 1223 → 1215，切片 3 归属 88 → 80），并把 1 条改指：

| 撤下的锚点 | 为什么 | 剩下的守卫 |
|---|---|---|
| `[8-L] /api/tasks 的 total 退回这一页的条数` / `[8-L] /api/tasks 的 active_total 恒为 0` / `[8-L] /api/approvals 的 total 退回这一页的条数` | 守卫用例（端点级 total 下发）随端点下线 | `tests/test_count_semantics.py::TestTaskListTotal` 的 repo 层用例 |
| `[8-N] API 层不补显示名` | 守卫用例（N5 端点级）随端点下线 | `tests/tasks/test_display_names.py` 的 N1/N2/N3 |
| `[8-X] 不存在的任务不再返 404` | 守卫用例（`TestUnknownTaskIs404`）随端点下线 | — |
| `office 概览的 employee_id 排序被摘` / `office 详情的 404 被摘` / `office 的 degraded 判定摘除` | 锚点打在**端点层**（`app/api/tasks.py` 的 list_office / 详情），端点已停用 | 降级语义由 `office 的 unknown 态被吞（端点层）` 继续守着（它打在 `_office_employee_payload`，纯函数化守卫仍能打红） |
| `[8-F] 自审批不再被拦`（**改指**而非撤下） | 守它的 `test_approval_api.py` 已删，但自审批是**承重墙**语义 | 改指 `tests/tasks/test_approval.py`（A1/A2/A7 自审批拦截） |

⇒ 落盘台账 `docs/baseline/mutation-matrix-freeze.md` 已用
`python backend/scripts/dev/map_mutation_matrix_to_slices.py --write` 重新生成。

## 3. 切片 0 新增的守卫（红 → 切片 1 转绿）

| 守卫 | 状态 | 切片 1 的转绿条件 |
|---|---|---|
| `tests/test_graph_node_budget.py` | xfail(strict) | 业务节点 ≤ 3 |
| `tests/test_llm_call_budget.py` | xfail(strict) + 2 条台账守卫（绿） | 请求路径只剩内核两个调用模块 |
| `tests/test_domain_literal_scan.py` | xfail(strict) + 2 条台账守卫（绿） | 切片 1 负责的文件里零包字面量 |
| `tests/test_tool_result_injection_guard.py` | ✅ **已转绿**（切片 1，提交 `31aa3e0`） | 出现 `app/kernel/tool_guard.py` 注入检查（入口从 `app.agents` 改到 `app.kernel` —— 旧编排 1.8 会删，守卫不许指向一个即将不存在的模块） |
| `tests/test_pack_switch_isolation.py` | xfail(strict) | 出现 `app/packs/loader.py` + 按包存储 |
| `tests/test_pack_validation_and_redaction_selfcheck.py` | xfail(strict) ×2 | 包校验字段级报错 + 脱敏自检 |
| `tests/test_config_security.py` T7–T10 | T7/T8/T9 绿、T10 xfail(strict) | T10 随 WeKnora 删除转绿 |

**红因证据**：`python backend/scripts/dev/probe_slice0_red_guards.py`（打印每条红守卫的现状值）。

## 4. 切片 1 新增的守卫（红 → 绿，均已自证过）

| 守卫 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/test_slice1_migration_gate.py`（22 条） | 停用的五组功能 + 两类带身份对话**一律 503**；载荷是**扁平**三字段；**枚举全量路由**逐条断言 503（漏网路由的兜底）；`/api/taskmeta/health` 探针**不受影响** | `scripts/dev/probe_migration_gate_red.py`（4 个变异全红，且每个都断言「红得够多」） |
| `tests/test_tool_result_injection_guard.py`（5 条） | 夹带指令的检索结果被判为不安全；**正常文档不被误判**（守卫够窄）；内核**真的**用上了这个检查 | `scripts/dev/probe_kernel_guards_red.py`（17 个变异，其中 2 条针对 tool_guard） |
| `frontend/tests/migrationState.test.tsx`（11 条） | 客户端认得出迁移载荷；迁移态走**自己的槽位**（不占用 error）；真故障**不被**认成迁移态；界面说「升级中」而不是空态 | `frontend/scripts/dev/probe_migration_state_red.mjs`（4 个变异全红） |

⚠️ **变异锚点**：`scripts/dev/scan_tool_guard_false_positives.py` 是**误报扫描**
（只读）—— tool_guard 会给检索结果加「不可信数据」前缀 ⇒ 一旦误判，正常 IT 文档
的答案会凭空多一段警告 ⇒ 守卫变噪音。实测对 `packs/` 下 126 个文件**零命中**。
