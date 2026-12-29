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
| — | 状态契约 | `tests/kernel/test_state_declared_keys_guard.py`（切片 1 从 `tests/graph/` 迁到 `tests/kernel/`，扫 `app/kernel/**`） | 节点返回的 state 键必须先在 AgentState 声明 |
| — | 图缓存 | `tests/kernel/test_kernel_router_cache_separation.py`（切片 1 迁到内核侧） | 同步/异步图缓存隔离（单例仍需双份） |
| — | 数据根 | `tests/test_data_root_single_source.py` | 运行时数据根单一真相源 |
| — | 健康语义 | `tests/test_health_semantics_guard.py` | 三处不许再撒谎（后端/start.sh/compose 探针） |
| — | 测试隔离 | `tests/test_isolation_guard.py` | 绝不写生产库 |
| — | 脚本编码 | `tests/test_script_encoding_guard.py` | `.bat/.cmd` 纯 ASCII 无 BOM；`.ps1` 的 BOM 纪律 |
| — | 凭据 | `tests/test_config_security.py` | 密钥形状 + 环境模板结构规则（本切片新增 T7–T10） |
| — | 文档数字 | `tests/docs/test_docs_match_code.py` | 文档与代码数字一致（DAG 用例随切片 1 删除） |
| — | 评测 | `tests/evaluation/test_action_guards.py` | L1 动作守门断言 |
| — | 四层依赖 | `tests/test_layer_dependency_guard.py` | L1–L4 与共享设施依赖方向（见 §4 S4 行） |

> 2026-12-27 清账：原表此处的 `tests/test_office_endpoint.py`（办公室降级）与
> `tests/memory/test_org_facts.py`（记忆沉淀）**已随对应功能/旧编排在四层重构中删除**，
> 文件不存在 ⇒ 从「保留守卫」表摘除，不再声称它们还在守。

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
| Trigger 二筛 | 3 | ✅ **已删（切片 3 · 决策 39）**：`tests/tasks/test_trigger_filter.py`、`tests/tasks/test_trigger_funnel_closure_guard.py`、`tests/tasks/test_runner.py`（旧单步执行路径的守卫一并退场）⇒ 性质**换人接手**（见 §4：`tests/tasks/test_action_family_guard.py` 守并发护栏；⚠️ 2026-12-27 清账：原登记的 `tests/tasks/test_autonomy_endpoint.py` 与 `frontend/tests/autonomyContractParity.test.ts` 随 `/api/observability/autonomy` 端点一起删除，文件已不存在） |
| deepagents | 2 | `tests/agents/test_deep_employee.py` |
| 员工节点 / handoff / 岗位 profile | 2 | `tests/graph/test_employee_nodes.py`、`tests/graph/test_employee_tools.py`、`tests/tasks/test_handoff.py`、`tests/test_transfer_handoff.py` |
| 拓展管理写接口 | 2 | `frontend/tests/extensionStatus.test.ts`、`frontend/e2e/extensions.spec.ts` |
| 迁移闸门机制（503 + 迁移载荷 + 前端迁移态） | 4 | ✅ **已删（切片 4 · 4-1）**：`backend/tests/test_slice1_migration_gate.py`（23 条）、`backend/tests_e2e/test_e2e_migration_gate.py`、`frontend/tests/migrationState.test.tsx`（11 条）⇒ 性质**换人接手**（见 §4 新两行：守「不许复活」而不是「已经删掉」） |
| 遗留评估集（混装 json / 多跳 / 派单注入）+ 退役的 dev 脚本 | 4 | ✅ **已删（切片 4 · 4-4a）**：`specs/evaluation-golden-set.json`（混装 `golden_set` 48 + `task_cases` 9）、`specs/evaluation-multihop-set.json`、`specs/dispatch-injection-golden-set.json`、`backend/scripts/dev/measure_slice0_baseline.py`、`backend/scripts/dev/migrate_golden_set_to_pack.py` ⇒ 性质**换人接手**（见 §4 新行 `tests/test_slice4_eval_truth_guard.py`：守「两套件真相源不许分叉/复活」）。⚠️ **守卫本体没退役**：`tests/evaluation/test_pack_golden_checks.py` / `tests/test_pack_golden_set_contract.py` / `tests/evaluation/test_task_golden_suite.py` 全部**活着** —— 它们的**输入源换了**（包 / 仓库级 json），不是「性质没了」。⚠️ 另有一处**改名**（不是删除）：`tests/test_observability_snapshot_truth.py::test_t1_golden_total_matches_golden_set_json` → `..._pack_golden_set`（断言对象从遗留 json 换成包黄金集）⇒ 覆盖矩阵里那条登记**剪掉**了：新名**没有实测背书**（证据快照记的是旧名）⇒ 按「未跑 ≠ 通过」进「待补测」，**历史证据一个字都没改** |
| 旧面试作战手册（`docs/interview/` 整批归档） | 4 | ✅ **已删（切片 4 · 4-3）**：`backend/tests/test_docs_interview_numbers_guard.py`（4 条：黄金集条数 / 图节点数 / 后端测试条数 / 前端测试条数）⇒ 性质**换人接手**（见 §4 新行 `tests/test_slice4_docs_guard.py`：同样四条性质，载体从 `docs/interview/README.md` 换成 `AGENTS.md`）⇒ ⭐ 同时**改锚了 4 条变异**（旧锚点指向已归档文件 ⇒ **no-op 变异比没有变异更危险**） |

⚠️ **上表的「归属切片 1」各行已在 2026-12-06 全部执行完毕**（切片 1 收尾批），
逐文件结论与「谁覆盖了它」见 §2.2 与 `docs/baseline/slice1-triage-{A,B,C,D,E}.md`；
「归属切片 2/3」各行**尚未执行**。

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
| `tests/test_office_endpoint.py` | **已整文件删除** | 办公室端点与纯函数随四层重构退役（文件现已不存在；切片 1 的纯函数改写未保留到最终树） | —（该性质不再有守卫；如需恢复须重写守卫并登记） |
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

### 2.2 ⭐ 切片 1「旧编排删除」的守卫随功能同生共死 —— 2026-12-06（提交 `52499da` + 收尾批）

⚠️ 背景：切片 1 把 `app/graph/`（7 文件）+ `app/agents/`（22 文件）+ `app/domain/`
（画像）+ WeKnora 检索路 + 判定层生产接入点**整体删掉** ⇒ 守它们的守卫**全部失去被测对象**。
按决策 70「守卫随功能同生共死」处理，**按用例粒度**判断，不按文件一刀切。

**口径三条**：
① 守的**不变量随功能一起没了** ⇒ 删；
② 守的**不变量还在、只是换落点** ⇒ **改写移植**（不许改成「断言旧模块不存在」来糊弄）；
③ 守的**不变量已被别的守卫覆盖** ⇒ 删，并写清「谁覆盖了它」。

**处置总量**：**58 个测试文件删除** / **72 个文件改写** / **8 个文件新增**；桶 A–E 全部交付
（逐文件结论见 `docs/baseline/slice1-triage-{A,B,C,D,E}.md`）。

| 类别 | 代表文件 | 为什么 |
|---|---|---|
| 旧编排拓扑 | `tests/test_agent_output_keys.py`、`tests/test_node_registry_guard.py`、`tests/graph/test_employee_nodes.py`、`tests/graph/test_employee_tools.py` | 守的是「节点名 ↔ 输出键 ↔ 融合优先级」三套命名空间，内核只有 3 节点且**没有**这套概念 ⇒ 随旧编排没了 |
| 诊断链 | `tests/test_diagnostic*.py`（6 个）、`tests/agents/test_diagnostic_*.py`（4 个） | 诊断 ReAct 链整体删除；其中「**失败 ≠ 没找到**」「scope = 权限边界」两条**仍成立** ⇒ 已**改写移植**到 `app/kernel/tools.py` + `app/kernel/knowledge.py` |
| 答案融合 / 升级回环 / 主管咨询 | `tests/agents/test_fusion_*.py`、`tests/graph/test_escalation_guard.py`、`tests/graph/test_chief_consult_loop_guard.py`、`tests/graph/test_fusion_hop_alignment_guard.py` | 融合与回环是旧编排的机制，内核是单 agent 三节点 |
| WeKnora / 扩展源检索 | `tests/test_weknora_*.py`（4 个）、`tests/retrieval/test_weknora_kb_ids_contract.py`、`tests/test_mcp_retrieval_capability.py`、`tests/test_graph_rag_extension_bug.py` | 第五路检索随切片 1 下线；生产检索现在是**三路**（向量 / BM25 / 图谱） |
| 投机执行 | `tests/agents/test_speculative.py`、`tests/tasks/test_speculative_*.py`（2 个）、`tests/tasks/test_patrol_speculative_chain_guard.py` | 投机机制**已退役**（`app/api/autonomy.py` 明确标注）；「**未知必须说成 `None`**」这条纪律**仍成立** ⇒ 已改写移植到退役口径 |
| Python 画像 | `tests/test_domain_profile.py`、`tests/domain/test_diagnostic_profile_not_empty.py`、`tests/domain/test_employee_registry.py` | `app/domain/**` 整层删除；新架构用 `app/packs/schema.json`（`additionalProperties:false`）在**结构层**杜绝僵尸字段 |
| 判定层接入点 | `tests/test_judgment_intent_integration.py` | 判定层搬进教学包 ⇒ **生产路径零接入点** ⇒ 「它怎么接入生产」无处可守（正确形态就是零接入点） |
| 状态契约 / 图缓存 | `tests/graph/test_state_declared_keys_guard.py`、`tests/graph/test_router_cache_separation.py` | 性质**还在** ⇒ **迁移**到 `tests/kernel/`（不是删） |
| 优化看板 | `tests/test_optimization_status_board_guard.py` | 看板对账的是**旧编排**的 P1–P9（P4/P5/P6/P7/P8 全部指向已删模块）⇒ 交付物随旧架构退役 |

⚠️ **「性质还在 ⇒ 改写移植」不许弱化断言**：移植后的守卫要么保住原不变量，
要么**加强**（例：判定层的「每个接入点自报家门」**升级**为「生产路径零接入点」——
扫 `app/` 不得 import 判定层；正确形态是零接入点，读代码的人不可能误以为它在工作）。

⚠️ **「未知必须说成 None」不许说成 0**：投机观测退役后，
`app/api/autonomy.py` 的 `created_total` / `judge_hit_rate` / `referenced_count`
一律 `None`（不是 `0`）—— 把「算不出来」画成「一个都没有」就是在把一次故障演成日常。

⚠️ **变异锚点随守卫同生共死**：本批从注册表摘掉 **269 条**死锚点（目标文件已不存在），
**11 条换锚点重挂**（性质还在，只是搬家），**4 条整条退役**（性质随功能没了）。
逐条清单见 `docs/baseline/slice1-implementation-status.md` §2.12（⚠️ 不在
`mutation-matrix-freeze.md` —— 那份是**生成产物**，手改会被判红）。

⚠️ **新守卫的覆盖矩阵登记**：桶 F/G/H 新增或改写的守卫用例（标签映射、SSRF 的
SSE 入口、结构化输出不许硬编码 `json_schema`、名册由包派生…）**不在**实测快照里
⇒ 由 `backend_matrix_expand.py` 派生进 **`_pending_measurement`（待补测）**清单。
⇒ 这不是「漏登记」，是**诚实的缺口显式化**：R6 要求矩阵里的每条声明必须有
**实测快照**背书，而快照要跑全量变异轮才有 —— 而变异矩阵已冻结（PR 门禁已摘）。
⇒ 补测办法：切片 4 重建小矩阵时为这些用例各写一条专属变异并实跑入库。

## 3. 切片 0 新增的守卫（红 → 切片 1 转绿）

| 守卫 | 状态 | 切片 1 的转绿条件 |
|---|---|---|
| `tests/test_graph_node_budget.py` | ✅ **已转绿**（切片 1.8-c：旧编排删除 ⇒ 恒绿）→ **切片 4 收尾后判据改写**（判「可导入的源码」而不是判「目录还在不在」+ 双向探针 8/8，见 §4 末行） | 业务节点 ≤ 3；旧编排不许复活 |
| `tests/test_llm_call_budget.py` | ✅ **已转绿**（切片 1.8-c：请求路径只剩内核两个调用模块）+ 2 条台账守卫（绿） | 请求路径只剩内核两个调用模块 |
| `tests/test_domain_literal_scan.py` | ✅ **已转绿**（切片 1 规则 B）→ **切片 4 · 4-6 整体改写**（清单从包派生 + 零容忍，见 §4 末行） | 产品代码零包字面量 |
| `tests/test_tool_result_injection_guard.py` | ✅ **已转绿**（切片 1，提交 `31aa3e0`） | 出现 `app/kernel/tool_guard.py` 注入检查（入口从 `app.agents` 改到 `app.kernel` —— 旧编排 1.8 会删，守卫不许指向一个即将不存在的模块） |
| `tests/test_pack_switch_isolation.py` | ✅ **已转绿**（切片 2：包机制落地） | 出现 `app/packs/loader.py` + 按包存储 |
| `tests/test_pack_validation_and_redaction_selfcheck.py` | ✅ **已转绿** ×2（切片 2） | 包校验字段级报错 + 脱敏自检 |
| `tests/test_config_security.py` T7–T10 | ✅ **全部转绿**（T10 随 WeKnora 删除转绿 —— 切片 1.8-c） | T10 随 WeKnora 删除转绿 |

**红因证据**：`python backend/scripts/dev/probe_slice0_red_guards.py`（打印每条红守卫的现状值）。

## 4. 切片 1 新增的守卫（红 → 绿，均已自证过）

| 守卫 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/test_slice1_migration_gate.py`（**23 条**；⭐ **切片 3 整体重写 → 切片 4 · 4-1 已删**） | ⭐ **迁移期结束**（`SLICE=3` / `DISABLED_PATHS=()`）：① **清单真的是空的**；② ⭐ **已恢复的端点不许再回 503**（防回退 —— 只守①是**半边守卫**）；③ 载荷**扁平** + 字段顺序；④ 切片号；**枚举全量路由**逐条断言（漏网路由的兜底） | `scripts/dev/probe_migration_gate_red.py`（**4 个变异全红**；⭐ 切片 3 **整体重写** —— 旧四条变异随迁移期结束**全部失效**（锚点打空 ⇒ 探针永远报红/永远报绿）⇒ 换成新四条：清单被加回 / 任务身份对话重新停用 / 载荷改嵌套 / 切片号回退） |
| `tests/kernel/test_transfer_to_employee.py`（**20 条，切片 2**） | ⭐ **身份档与转接**（规约决策 6/7）：工具**包里声明了岗位才绑**；转接目标受岗位声明的 `handoff_to` 约束（`chief` = 转回主管）；**转接上限**生效；成功后 `current_employee` **写回 state**（否则是静默的身份漂移）；失败时**身份不变** | `scripts/dev/probe_transfer_to_employee_red.py`（**6 个变异全红**） |
| `tests/evaluation/test_l3_chinese_tokenization.py`（**13 条**） | ⭐ **L3 对中文成立**：jieba 分词 + 逐内容词命中 + 停用词 + 单字过滤；⭐ **分词结果不受 import 顺序影响**（`bm25.py` 在 import 期改全局 jieba 词典 ⇒ 指标不可复现） | `scripts/dev/probe_l3_chinese_tokenization_red.py`（**6 个变异全红**） |
| `tests/test_tool_result_injection_guard.py`（5 条） | 夹带指令的检索结果被判为不安全；**正常文档不被误判**（守卫够窄）；内核**真的**用上了这个检查 | `scripts/dev/probe_kernel_guards_red.py`（17 个变异，其中 2 条针对 tool_guard） |
| `frontend/tests/migrationState.test.tsx`（11 条） | 客户端认得出迁移载荷；迁移态走**自己的槽位**（不占用 error）；真故障**不被**认成迁移态；界面说「升级中」而不是空态 | `frontend/scripts/dev/probe_migration_state_red.mjs`（4 个变异全红） |
| `tests/test_migration_gate_retired_guard.py`（**9 条，切片 4 · 4-1 新**） | ⭐ **摘掉的闸门不许复活**（不是「已经删掉」）：闸门模块**不存在**；产品代码**无闸门标记**；**无迁移载荷字面量**；⭐ **任何 router 都不许挂 `route_class=`**（闸门长在**路由类**上 ⇒ 复活形态就是这个）；chat+tasks 的路由类是**默认 `APIRoute`**；前端契约模块与提示组件**不存在**；前端**无闸门标记**（含 **CSS** —— 标记表里有 `migration-notice` 而扫描面只收 `.ts/.tsx` ⇒ 那条标记本会是**空判据**）；store **无 `migration` 槽位**（前端「取不到 / 退役 / 0」三态不容第四态） | `scripts/dev/probe_migration_gate_retired_red.py`（**7 个变异全红**：闸门模块复活 / router 又挂 route_class / 又构造迁移载荷 / 前端契约复活 / 提示组件复活 / store 又有状态位 / 样式层又有类名） |
| `frontend/tests/migrationGateRetired.test.ts`（**5 条，切片 4 · 4-1 新**） | 前端侧同上（**样式层单列一条** —— 前端守卫归前端管，与后端守卫**分工不重叠**） | `frontend/scripts/dev/probe_migration_gate_retired_red.mjs`（**4 个变异全红**） |
| `tests/test_pack_switch_isolation.py`（7 条） | ⭐ **切包不串味**（切片 1 验收项第三条）：两个随仓库发布的包都在（IT 全功能参考包 + HR 最小包，规约决策 51）；导入产物**按包隔离**（各包索引里只有自己的条目 / 两个索引是两个文件）；检索层**只召回当前包**的文档 —— 用**故意混装两个包条目**的索引来测，否则「索引里本来就只有一个包」时归属判定写错也测不出来 | `scripts/dev/probe_pack_switch_isolation_red.py`（**6 个变异全红**；其中 2 条针对接线） |
| `tests/test_pack_import_wiring_guard.py`（10 条） | ⭐ **规约决策 47 的接线还在**：启动流程**真的调用**导入器（**AST** 结构检查 —— 字符串搜会被注释与 docstring 骗过）；词法路**没有向量库 / 没有嵌入模型也能**把包文档变成可检索索引；指纹幂等（第二次跳过）；**pytest 进程默认不导入**（否则每个 TestClient 启动都写生产数据目录）；E2E 显式开启词法路 | 同上（6 个变异里的 ⑤⑥ 两条专门打这条接线） |
| `tests/evaluation/test_pack_golden_checks.py`（16 条，**新**） | ⭐ **新口径的判据本身**（规约决策 54）：条款覆盖（缺条款判红 / **未知条款 id 判红而不是跳过** / 与合规层**同款语义**）；脱敏（残留原始手机号判红 / 没期望时**不判**）；转人工落点（转错组判红 / 没期望时**不判**）；关键词；**分母为 0 的指标返回 `None`**（不是 0 也不是 100） | `scripts/dev/probe_pack_golden_checks_red.py`（**8 个变异全红**；含一条打"接线被拆回遗留 json"） |
| `tests/test_pack_golden_set_contract.py`（10 条，含**接线**那条） | 包里的黄金集**有执行器消费**（原 strict xfail **已转正**）：runner 读的就是**当前包声明的那一份**，且加载到的用例**就是包里那 48 条**（含新口径字段） | 同上（第 8 条变异专门打接线） |
| `tests/evaluation/test_eval_interrupted_caliber.py`（8 条，**第四轮**） | ⭐ **追问轮的口径**：`ask_user` 中断的那一轮**没有对外答案**（`app/api/chat.py:431-436` —— 带工具调用的消息正文被 `pending_text.pop` 丢掉、**到不了客户端**）⇒ 不进覆盖率类指标的分母、**单独计数且可见**；判据决策抽成纯函数 `runner.scoring_policy()`（三条性质各自能被打红） | `scripts/dev/probe_eval_interrupted_caliber_red.py`（**7 个变异全红**） |
| `tests/evaluation/test_merge_pack_golden_slices.py`（8 条，**第四轮**） | ⭐ **门禁只有一处实现**：合并脚本**不得自带指标算法**（各片 `raw_results` 原样喂回 `runner.run_ci_gate`）；**混档直接拒绝合并**；产物条数**不写死 48**；**缺一条就拿别的顶上**也算错（守卫里**掺了一条不合格用例**） | `scripts/dev/probe_merge_pack_golden_slices_red.py`（**4 个变异全红**） |
| `tests/kernel/test_graph_tool_pack_filter.py`（11 条，**第四轮**） | ⭐ **包过滤谓词只插在顶层子句边界**（嵌套表达式里的 `WHERE` 不是边界）—— 模型写 `WHERE any(rel IN r WHERE …)` 时不会插出 `any(rel IN r AND … WHERE …)` | `scripts/dev/probe_graph_tool_pack_filter_red.py`（**5 个变异全红**） |
| `tests/evaluation/test_l3_chinese_tokenization.py`（12 条，**第五轮**） | ⭐ **L3 的分词对中文必须成立**（jieba + 逐内容词命中 + 停用词 + 单字过滤；jieba 不可用退回 bigram）：分词退化成「整句一个词」⇒ 三条指标全部失效；停用词必须**多字**（「可以」）才抓得住（单字「的/是」会被 `len>=2` 挡掉 ⇒ 守卫成装饰） | `scripts/dev/probe_l3_chinese_tokenization_red.py`（**5 个变异全红**） |
| `tests/kg/test_pack_graph_importer.py`（**18 条，切片 2c**） | ⭐ **按包写图谱的导入器**（规约决策 25/68）：节点**必须带 `pack_id`**（否则被内核包过滤全部挡掉 ⇒ 图谱路恒空）；关系**两端都**限定同一个包；**白名单来自包的 schema**（未知标签/关系类型 ⇒ 跳过）；**幂等**（已导过就跳过）；**清理只删本包**；**复合唯一约束 `(name, pack_id)`**；⭐ **启动期接线还在**（AST 结构检查 —— 导入器曾有「全仓无生产调用方」的死代码事故）；⭐ **关系类型写成单字符串不被 `list()` 拆成字符**（合法 YAML ⇒ 静默半截失效）；⭐ **节点身份键是 `name → code → id`**（IT 包 30 条错误码用 `code` ⇒ 只认 `name` 会整批跳过）；⭐ **真包种子的每个节点都有身份**（用真数据兜住夹具） | `scripts/dev/probe_pack_graph_importer_red.py`（**10 个变异全红**；含两条打接线、一条打身份键） |
| `tests/kernel/test_pack_tool_binding.py`（**24 条，切片 2b**） | ⭐ **包自带工具**（规约决策 25/27 + 用户故事 9/28）：**绑定口径**（主管 ⇒ 全部 server；员工 ⇒ 只有自己声明过的；未知 id ⇒ 忽略）；**工具名** `mcp_{server}_{tool}`；⭐ **全部经 ActionBus**（本模块**不许**自己构造 MCP 工具 —— 承重守卫 `test_bypass_guard.py` 的豁免表必须为空）；⭐ **会话作用域**的动作上下文（对话里能用，且动作**有归属**）且**绑定归动作层**（内核里不许有 action_scope —— 保留守卫 `test_exit_point_guard.py`）；⭐ **风险档只有一份**（`config["risk"]` 才是 ActionBus 真正读的那份 —— 两份拷贝会让写操作被当只读放行）；**传输配置**（相对路径解析到包根 / `python` ⇒ 当前解释器 / 注入 `VRSTAFF_PACK_ROOT`）；**发现失败只降级**；⭐ **IT 包真的带了取证工具**（声明 + 脚本存在 + 岗位绑定 + HR 岗位没有） | `scripts/dev/probe_pack_tool_binding_red.py`（**12 个变异全红**；含**两条包侧**变异：岗位不绑定 / 脚本路径写错） |
| `tests_e2e/test_e2e_hr_pack_acceptance.py`（**12 条，切片 2 接入验收**） | ⭐ **接入验收守卫四条**（规约 :437-443）：**最小 HR 包启动**（Neo4j 故意指向不可达端口 ⇒ 「Neo4j 未运行时启动成功」的前提被钉住）；**名册 == 包声明的岗位**；**引用 HR 文档**（source 的 doc_id 带包前缀 `pkg_<pack_id>_`，且必须是**问的那篇**）；**带 HR 的常驻条款**；**包里的脱敏向量在回答里被掩码**（原文不得残留）；**转人工落到 HR 的受理组**（受理组与组名都来自包）；**产品代码零字面量**（AST 字符串常量口径 + 自证扫描没瞎）；**夹具在临时目录生成包**（仓库里没有这个包）；⭐ **自带假 LLM** ⇒ 真模型档与离线档都确定性成立 | `scripts/dev/probe_hr_pack_acceptance_red.py`（**6 个变异全红**：名册混进写死的岗位 / 常驻条款不再补 / 脱敏不再执行 / 受理组写死 / 产品代码出现包字面量 / 启动期必须连上 Neo4j） |
⚠️ **变异锚点**：`scripts/dev/scan_tool_guard_false_positives.py` 是**误报扫描**
（只读）—— tool_guard 会给检索结果加「不可信数据」前缀 ⇒ 一旦误判，正常 IT 文档
的答案会凭空多一段警告 ⇒ 守卫变噪音。实测对 `packs/` 下 126 个文件**零命中**。
| `tests/test_extension_readonly_pack_guard.py`（**10 条，切片 2d**） | ⭐ **拓展页只读 + 包驱动**（规约决策 49/65/80）：**写接口下线**（路由表里只剩「列表」与「探活」）；**产品代码里不再有 `extensions` 表的读写**（server 的真相只能在包里 ⇒ 两份定义迟早漂）；**启动期不再播种**；**列表每一行都来自包**（不多不少）；**风险档只有一份**（列表行 / 绑定信息 / `config["risk"]` 三处一致 —— ActionBus 读的是最后那份）；**绑定岗位来自包的 `employees[].tools`** 且岗位真实存在；**前端 API 与页面都不许有写入口**；⭐ **内置 server 的风险档逐个声明**（`shell` 必须是 DESTRUCTIVE —— 硬编码成 WRITE 会让「每条必审批」的安全闸失效） | `scripts/dev/probe_extension_readonly_red.py`（**8 个变异全红**：写路由挂回来 / 产品代码又写 extensions 表 / 启动期又播种 / 列表混入包里没有的 server / 风险档出现第二份 / 绑定岗位与包脱钩 / 前端 API 又出现写调用 / 前端页面又出现写入口） |
| `tests/test_slice2_deletion_guard.py`（**13 条，切片 2e**） | ⭐ **删除清单真的删干净了**：旧编排的 6 个**零读者**死旋钮不在配置里；`backend/mcp_servers/` 只剩内核内置的 `workspace`/`shell`（**写死的岗位专属工具**退场）；**代码里不再引用**被删脚本/状态文件（删了但还被引用 = 没删干净）；前端**零岗位专属美术**（无手绘头像注册表 / 无办公室坐姿像注册表 / tokens 里无 `--emp-*` 岗位色）；⭐ **变异注册表里每条变异的目标文件都存在**（锚点指向已删文件 ⇒ no-op ⇒ 静默失效） | `scripts/dev/probe_slice2_deletion_red.py`（**7 个变异全红**：死旋钮塞回配置 / 演示 server 脚本放回 / 代码又引用已删脚本 / 前端又画手绘头像 / 前端又写死坐姿像 / tokens 又出现岗位色 / 注册表又锚在已删文件上） |
| `tests/tasks/test_harness_budget_guard.py`（**29 条，切片 3a**） | ⭐ **harness 的续跑与预算**（规约决策 32/33/35，规约把「harness 的计划与步骤推进」列为第三测试接缝）：**三种预算触顶分别显式失败并写明原因**（步数 / 工具调用 / 时长 —— 合成一句「预算超了」用户只看到「卡了」）；**续跑点 = 首个未完成步骤**（RUNNING 的那步要接着跑；FAILED 之后**不**自动续跑 —— 失败是结论）；**验收「重做一次」**（不通过 ⇒ 重做 ⇒ 再不通过才失败）；**审批分叉**（批准重入 / 拒绝取消 / 认不出按拒绝）；**计划结构校验**（非空验收标准 / 状态白名单 / 步数上限 / ⭐ **序号唯一且递增**）；⭐ **守卫阈值用字面量 + 常量另有独立断言**（阈值引用被测常量 ⇒ 空判据） | `scripts/dev/probe_harness_budget_red.py`（**10 个变异全红**：工具调用触顶被架空 / 时长触顶被架空 / 步数上限被放宽 / 续跑点算错 / 重做次数被忽略 / 批准被当成拒绝 / 验收标准不再必填 / 状态白名单被架空 / 序号重复不被拒 / 序号乱序不被拒） |
| `tests/tasks/test_harness_llm_guard.py`（**25 条，切片 3a**） | ⭐ **三个 LLM 角色的规则**：**初始化器**一次调用出结构化计划、**不合法重试一次**、再不合法交回 FAILED（不无限重试也不静默接受坏计划）；**工作者**必须以 `finish_step` **工具**收尾（自由文本收尾 = 失败）；⭐ **收尾那次调用也计入预算**（否则第 16 次才收尾的步绕过预算）；**步内预算触顶失败并写明哪一维爆了**；**动作停进待审批 ⇒ 暂停**（不是失败）；**验收**解析不出来 ⇒ **判不通过**（判不出真伪时放行 = 没验）；⭐ **提示词特征串**（`[harness:*]` —— 假 LLM 按它匹配剧本，改了不同步改剧本 ⇒ 离线档静默失配） | `scripts/dev/probe_harness_llm_red.py`（**8 个变异全红**：不重试 / 不校验步数 / JSON 解析被架空 / 验收失败却放行 / 自由文本收尾被接受 / 预算触顶不失败 / 收尾绕过预算 / 暂停不再生效） |
| `tests/tasks/test_harness_run_guard.py`（**10 条，切片 3a**） | ⭐ **编排层的判据**（决策 30/34/35/36）：**计划不合法 ⇒ 任务 FAILED**（原因写明问题）；**验收不通过 ⇒ 带理由重做一次**，再不通过 ⇒ 该步失败、任务 FAILED 且**原因带验收理由**；**动作停进待审批 ⇒ 任务停在 WAITING_APPROVAL**（不是失败也不是 DONE）；**续跑**（EXECUTING 的任务从库里**未完成**的步骤接着跑，已通过的步骤不重跑，且上下文里带着前面步骤的笔记）；**计划没全通过不许判 DONE** | `scripts/dev/probe_harness_run_red.py`（**6 个变异全红**：坏计划被放行 / 重做被跳过 / 失败原因丢掉验收理由 / 续跑点算错 / 暂停不再生效 / 未完成也判 DONE） |
| `tests/tasks/test_harness_scope_guard.py`（**6 条，切片 3a**） | ⭐ **作用域与身份**：任务作用域绑的是**真任务 id + 步骤号**（用会话前缀 ⇒ EXTERNAL 动作会挂起一个**不存在的任务** ⇒ 审批中心里有单、任务却不动）；作用域退出后**复原**；身份上下文**四个字段齐全**；**权限层失败 ⇒ 降级**（绝不变成「不过滤」） | `scripts/dev/probe_harness_scope_red.py`（**4 个变异全红**：绑成会话前缀 / 丢掉步骤号 / 少一个字段 / 权限层失败不降级） |
| `tests/tasks/test_pack_write_tool_guard.py`（**15 条，切片 3c 新**） | ⭐ **审批链的载体 = 包自带写工具**（EXTERNAL 档）：**风险档是 EXTERNAL**（用**字面量**断言，不引用被测常量）；⭐ **风险档只有一份**（包声明 == `config["risk"]` == ActionBus 真正读的那份 —— 两处拷贝会漂到 READ ⇒ 写操作被静默放行）；**随包携带**（脚本在包内 `tools/`）；**岗位绑定**（IT 绑了 / HR 没绑）；⭐ **效果层证据**（工单**真的写下来** —— 只断言「调了那个函数」是打桩，不是证据）；⭐ **状态文件不落包目录**（那是版本控制的资产） | `scripts/dev/probe_pack_write_tool_red.py`（**12 个变异全红**：风险档漂到 READ / 岗位解绑 / 脚本路径写错 / 状态文件写进包目录 / 效果层不再落盘 / 包声明被摘 …） |
| ~~`frontend/tests/autonomyContractParity.test.ts`~~（**已删**，2026-12-27 清账） | ~~跨语言「退役口径」同源~~ —— `/api/observability/autonomy` 端点与对应前端面板随四层重构退役 ⇒ 本守卫文件与 `tests/tasks/test_autonomy_endpoint.py` 均已删除（不在当前树中） | — |
| `tests/test_slice4_dead_code_guard.py`（**7 条，切片 4 · 4-2 新**） | ⭐ **死代码不许复活**（删掉就没了不是安全）：**R1** `app/` 下（教学层除外）不许有**零读者模块**（AST 扫全仓 import；教学层是命令行入口，另有一套纪律）＋**扫描面自检**（防「扫错目录 = 永远绿」）；**R2** 本轮摘掉的 3 个文件 + 9 个符号不许复活，且**不许被别处引用**（接线到旧口径上 = 机制复活；⭐ 引用判据只看 AST 标识符 —— 注释与 docstring 不算）；**R3** 审批分叉**只有一个真相源**（`app/actions/resume.py` 必须**真的调用** `harness.approval_transition`；除真相源外不许有第二处写死「拒绝 ⇒ 取消」的字面量） | `scripts/dev/probe_slice4_dead_code_red.py`（**14 个变异全红**：10 个死模块/死符号逐个复活 / 活路径不再问纯函数 / `app/` 下多一个零读者模块 / **别处引用一个死符号** / **别处写死拒绝口径**） |
| `tests/test_slice4_docs_guard.py`（**13 条，切片 4 · 4-3 新**） | ⭐ **瘦身后的文档不许腐化**（文档类守卫最容易**空判据**）：AGENTS.md **≤600 行**（按 `splitlines()` 数 —— `Measure-Object -Line` 会漏空行 ⇒ 判松）；**旧章节不许复活**（「编排深化」「主管编排」「Super-agent 对齐」「8-* 走查批次」等 10 个标题）；**必须有「文档地图」**（搬走的内容没人找得到）；`docs/architecture.md` **五条原则逐条成行**（判据落在表格行 `\| **<原则>** \|` 上 —— 只判「文中出现过」会被正文一次随口提及满足）；**落点指向的文件必须存在**（过期地图比没有地图更坏）；`docs/lessons/` 两份沉淀非空；`docs/archive/**` **逐份带「描述 v1 架构」头注**；**`docs/interview/` 不许复活**且归档件仍是 9 份；**数字口径**（黄金集 == 包黄金集 / 图(3 节点) == 内核图 / 测试条数下界 ≤ 生成产物）；**CONTEXT.md 新词成条**（判据落在 `## ` 标题上）+ **活词汇部分不许冒出已删除的旧词** | `scripts/dev/probe_slice4_docs_red.py`（**15 个变异全红**：超预算 / 复活两个旧章节 / 删掉文档地图 / 少一条原则 / 落点指向不存在文件 / 沉淀被清空 / 归档无头注 / interview 复活 / 归档少一份 / 黄金集吹大 / 节点数说成 20 / 测试条数吹大 / 少一个新词 / 旧词复活） |
| `tests/test_slice4_eval_truth_guard.py`（**14 条，切片 4 · 4-4a 新**） | ⭐ **两套件的真相源不许分叉/复活**（评测迁移收尾）：**R1** 三份遗留评估集 json 不许复活 + **代码里不许引用它们的文件名**（AST 字符串常量口径 —— docstring/注释是历史记录不算引用）+ 扫描面自检；**R2** 答案文本套件的真相源 = **包**（`specs/` 下不许有第二份 `golden_set`；**runner 真的返回包里那 48 条**，新口径字段齐全、没有 `expected_intent`）；**R3** 动作守门套件的真相源 = **仓库级** `specs/task-action-golden-set.json`（只装 `task_cases` 不许再混装 / 不许有第二份 / ⭐ **负向用例不许删光** —— 只有正向用例时「把所有账本都判通过」的守门器也能让 CI 全绿）；**R4** 判定层金标 = **教学包自足副本**（`app/learn/l5_typed_judgment/_impl/golden_set.json`，产品侧 `app/evaluation/` 下不许有第二份）；**R5** 退役脚本不许复活 + **切片 0 基线表必须仍声明自己已冻结**（否则会被当成现状表引用；⚠️ **4-4b 收紧判据**：从查「冻结」二字改为查「**不再刷新**」那句声明本身 —— 「关键词出现过」这种弱判据会在文档长出第二处同名措辞时静默失效） | `scripts/dev/probe_slice4_eval_truth_red.py`（**16 个变异全红**：复活三份遗留 json / 代码又引用旧文件名 / `specs/` 下又出现第二份 `golden_set` / runner 不再从包读 / 动作守门套件真相源被指向别的文件 / 动作守门套件又混进 `golden_set` 段 / 又出现第二份 `task_cases` / 负向用例被删光 / 判定层金标副本被搬走 / 判定层基准路径少一级 / 产品侧又放一份判定层金标 / 复活两个退役脚本 / 基线表不再声明冻结） |
| `tests/test_ci_eval_caliber_guard.py`（**9 条，切片 4 · 4-4b 新**） | ⭐ **CI 声称自己跑什么，不许腐化**（CI 口径腐化是最难发现的一类腐烂：CI 不跑 ⇒ 没人看；CI 跑 ⇒ 跑的是错的东西，照样绿）：**R1** 两个套件都在 CI 里（答案文本结构档 `--dry-run` + 动作守门 `--suite task`）+ ci.yml 扫描面自检；**R2** **包黄金集的离线档跑批**必须在 CI 里（`--dry-run` 只验结构 ⇒ 「被消费」那一半证据由它补）+ 产物必须写 `runner.temp`（不许污染工作树）；**R3** 已退役的套件入口 / 三份已删评估集 / 两个已退役脚本 **不许出现在 CI 的命令里**；**R4** `test-guard-effectiveness` job 必须还在（它是 4-4c 重建小矩阵的**接回点**；⚠️ **不钉条数** —— 条数会随 4-4c 变，钉死会让合法改动必红）| `scripts/dev/probe_ci_eval_caliber_red.py`（**8 个变异全红**：CI 不再跑结构档 / CI 不再跑动作守门 / CI 不再跑离线档跑批 / 产物写回工作树 / CI 又跑起多跳套件 / CI 又引用已删评估集 / CI 又引用已退役脚本 / 变异有效性 job 没了） |
| `tests/test_wall_matrix_guard.py`（**16 条，切片 4 · 4-4c 新**） | ⭐ **承重墙小矩阵不许腐化**（规约决策 70：收尾时只为承重墙重建一份小矩阵）：**R1** 承重墙名单在**单一真相源** `scripts/dev/wall_scopes.py` 里 + **五面齐全**（合规层 / ActionBus / 状态机与审批 / 检索权限 / 内核工具循环）+ 不许在第二个地方再写一份名单（两个真相源必然漂移）；**R2** 承重墙子集非空 + **每一面都有条目**（⭐ 某一面 0 条 ⇒ 那面墙**从来没被变异证明过**而 CI 照样绿 —— 实测：合规层此前 **0** 条、内核工具循环仅 1 条）+ 「小矩阵」要真的是小的（≤25%，防止它退化回全量）；**R3** `--suite wall` 运行档存在且选得出条目 + **承重墙过滤必须在分片之前**（否则某片一条承重墙都没有 ⇒ 空片白烧机时）；**R4** CI 真的跑 `--suite wall`（⚠️ 只认**会被执行的命令**，注释里提到不算）；**R5** ⭐ 承重墙档**真的进了门禁**（那个 job 的 if 条件含 `pull_request` —— ⚠️「命令里有 `--suite wall`」**不等于**进了门禁：切片 0 冻结期间它只在手动时跑）+ 手动触发入口不许被摘掉 | `scripts/dev/probe_wall_matrix_red.py`（**10 个变异全红**：名单出现第二份 / 删掉合规层那面 / 删掉内核工具循环那面 / 口径写宽到接近全量 / 承重墙过滤被摘 / `--suite` 参数被摘 / CI 不再跑承重墙档 / 变异有效性 job 整个没了 / **PR 门禁被摘掉** / 手动触发入口被摘掉。⭐ 本轮抓到「**挂错守卫 ⇒ 变异打空**」：一条变异挂在错的守卫文件上 ⇒ 实跑仍绿 ⇒ 那条性质当时根本没人守 ⇒ 必须实跑，不能只看锚点命中） |
| `tests/test_slice4_final_baseline_guard.py`（**13 条，切片 4 · 4-5 新**） | ⭐ **终测标尺表不许腐化**（切片 4 验收的第二条：「标尺数字全部落盘」）：**R1** 表与**现在的实测**一致（过期的表 = 骗人的表 ⇒ 红；判据 = 工具自己的 `check()` ⇒ 守卫与生成器不各写一套「什么算过期」）；**R2** 「起点」列的每个数字都能在**冻结起点表的 §1 对应行**里找到（起点是历史事实 ⇒ 抄本漂了就红；⚠️ 判据用**行定位**而不是「在文里出现过」—— 存在性判据太弱：`31` 在冻结表 §2 的说明文字里出现过 ⇒ 把状态键的起点改成 31 也照样绿 ⇒ 探针专门补了这条弱判据变异）；**R3** 「未跑 / 不作结论」**逐项在场**（少写一项 = 把一次没做的测量说成做了 ⇒ **skip ≠ 通过**）+ 那一节的**标题行**必须在（⚠️ 本轮实测踩到：只查「出现过那七个字」是**弱判据** —— 表头引言里也写着 ⇒ 删掉整节照样绿）；**R4** 人看的 MD 与机器读的 JSON **不许分叉**；**R5** ⭐ **反向自检**（喂一份**故意改坏**的产物 ⇒ 判据必须报出差异 —— 否则 R1 是「永远绿」的许愿）；**R6** 生成器**可重跑**且**不引用已退役评估集**（切片 0 那份脚本正是因输入没了而退役 ⇒ 「可重跑」变装饰）；**R7** 表里指向的**文件必须真的存在**（⚠️ 本轮实测踩到：我把 LLM 预算守卫写成了不存在的文件名 ⇒ 表在指路到虚空 ⇒ 读者按它去找一无所获） | `scripts/dev/probe_slice4_final_baseline_red.py`（**6 个变异全红**：过期判据被摘 / 起点抄本漂了（表里没有的数）/ **起点抄本漂了（弱判据会放过的数）** / 未跑那一节被删 / JSON 与 MD 分叉 / 表里指向的文件被改成不存在的名字。⭐ 本轮还抓到**两处假红**与**一处挂错守卫**：给 JSON 加注释会让守卫「红」得不是它该红的原因（**文件坏了** ≠ 抓到分叉）；变异改的是标题却期望「逐项在场」那条红 ⇒ 它本来就该绿 ⇒ 挂错守卫 = 变异打空） |
| `tests/test_domain_literal_scan.py`（**6 条，切片 4 · 4-6 整体改写**） | ⭐ **「换一个垂类不改产品代码」这条不变量**（规约决策 45/46、ADR-0006）：产品代码**零**包字面量；⭐ **清单从 `packs/*/pack.yaml` 现算**（旧版那份**硬编码**清单 —— 注释里写着「切片 1 起改为从包读取」而代码没改 ⇒ 含 6 个**已删除画像**的角色名 + 4 个**从未存在**的岗位 id ⇒ 清单本身已过期）；⭐ **判据零容忍**（旧版规则 B「命中登记归属切片」的那张台账登记的切片 2 / 3 **都做完了** ⇒ 过期规则 + 过期登记 = 永远绿 ⇒ 台账退休）；⭐ **自检与现场数据解耦**（合成样本能报出命中 / 注释不算 / 扫描面覆盖哨兵文件 —— 旧版「必须扫得到东西」在清零之后**会因环境干净而红** = 假红）；⭐ **反向自检**（判据本体被摘 ⇒ 喂已知命中必须仍报错） | `scripts/dev/probe_domain_literal_scan_red.py`（**5 个变异全红**：判据被摘 / 产品代码里塞进一处包字面量 / 清单退回旧那份硬编码 / 扫描面缩到单文件 / 扫描器改成永远扫不到。⭐ 本轮实测踩到**两处变异打空**：①「把 `assert not hits` 改成恒真」这种**摘判据**的变异**只会让守卫更绿** ⇒ 改判「判据本体（纯函数）被摘」才打得到；② 扫描面变异只改了初始化行却留着循环 ⇒ 变异**没落地** ⇒ 守卫当然绿 ⇒ **变异必须真的落地**，不能只看锚点命中） |
| `tests/test_chat_employee_event.py`（**7 条，切片 4 · 4-9 新**） | ⭐ **「谁在答」的信息流不许再断**（4-9 补的是一个**真实的功能回退**：切片 1 之前后端**真的在**下发 `employee` 事件（`master:backend/app/api/chat.py:1206`，注释原文「员工受理就是角色，这里补发」）⇒ 切片 1 换内核后**没被补回来** ⇒ 前端受理人条成了**永远不会亮起的死 UI**）：**R1** 内核换成某岗位 ⇒ 流里有一条 `employee` 事件，且 **display_name / title 来自包的名册**（不是硬编码）；**R2** 同一身份**不重复通告**；**R3** 切回主管（`current_employee = ""`）⇒ 有一条**空 id** 的 `employee` 事件（前端据此清掉受理人条）；**R4** 本轮一开始就是某岗位在答 ⇒ **首条**通告就是它；**R5** 该岗位**没有在跑的活** ⇒ 事件里**不带 `status`**（不猜）；**R6** 有在跑的活 ⇒ `status` 标 busy；**R7** ⭐ **等审批 ≠ 在忙**（`awaiting_approval` 不算 busy —— 「卡在审批上」和「正在干活」是两件事，混成一个就丢了信息）。⚠️ 判据打在**真的 SSE 字节流**上（`data: {...}` 行），不是「某个函数被调用了」⇒ 接线断了必须红。⚠️ 替身图用**手写的类**而不是 `MagicMock`（它自动生成任意属性 ⇒ `isinstance` 与 `astream` 形状都不可控）。⚠️ **`status` 只认办公室判据**（`app/tasks/office.py::derive_work_state_from_counts`）⇒ 忙闲是**推导出来的**，不是模型说的 | `scripts/dev/probe_chat_employee_event_red.py`（**7 个变异全红**：不再通告身份 / 名字写死不读名册 / 同一身份反复通告 / 切回主管不发空 id / 请求带 `employee_id` 却不通告 / ⭐ **忙闲判据被放宽**（等审批也算 busy）/ ⭐ **硬造 `status`**（没有在跑的活也发 busy）。⭐ 副本布局必须与真实布局同构 ⇒ **`packs/` 必须一起复制**（少它 ⇒ 名册取不到 ⇒ **假红**））。⭐ **另有端到端证据**：`tests_e2e/test_e2e_chat_sse.py::test_identity_switch_announces_the_new_employee`（假 LLM 调 `transfer_to_employee` ⇒ 真进程真 HTTP 下换身份 ⇒ 通告新受理人；真模型档明确 skip） |
| `tests/test_sqlite_connection_hygiene_guard.py`（**3 条，切片 4 · 4-7 新**） | ⭐ **连接不许开了不关**（2026-12-08 实测挖到的**真缺陷**：`app/api/conversation.py::_ConnMgr.ensure_db` 的**提前 return 路径不关连接** ⇒ `_initialized` 为真之后每次调用漏一个连接 ⇒ Windows 上临时库删不掉 ⇒ `app/actions/resume.py` 自检**在报结论之前就崩** = 死剧本；生产上句柄堆积）：**R1-a** 首次调用（建表那条路）开的连接**必须已关闭**；**R1-b** ⭐ **第二次**调用（提前 return 那条路）开的连接**也必须已关闭**；**R2** ⭐ **AST 兜底**：`ensure_db` 必须把 `close` 放进 **`finally`**（⇒ 任何新加的 early return 自动被覆盖）；**R3** **反向自检**（夹具**真的拦到了连接** ⇒ 否则 monkeypatch 失效会让 R1 **恒绿** = 守卫成了许愿）。⚠️ **不能用「函数体里出现过 close」这种判据** —— 那条 close 明明在函数体里，只是只覆盖了一半路径 | `scripts/dev/probe_sqlite_connection_hygiene_red.py`（**4 个变异全红**：修复前的原形状 / `finally` 里根本没有 close / close 写在 try 体**外面** / close 写在 try 体**里面**。⭐ 两条纪律：① 四条变异都是**整函数替换**（不是插一行）⇒ 保证**语法合法**（初版有两条改成语法错 ⇒ pytest 退出码 **4 = no tests ran** ⇒ 按纪律判**假红**，不算数）；② ⭐ **探针抓出了守卫自身的假绿**：初版只测一次调用、靠 monkeypatch 设 `_initialized=True`，而 `_ConnMgr.connect()` 在**路径变化时把它打回 False** ⇒ 那条 early return **根本没被走到** ⇒ 变异照样绿 ⇒ 守卫改成**连续调两次**并断言「第二次确实走那条路」） |
| `tests/test_sse_event_contract_guard.py`（**6 条，切片 4 · 4-8 新，4-9 同步改过快照**） | ⭐ **前端 SSE 处理面不许有死分支**（2026-12-08 实测：`frontend/src/stores/chatSseReducer.ts` 里的 `role` / `safety` 事件分支**后端从不下发** —— 后端事件类型全集 = `app/api/chat.py` 的 AST 扫描，`git log --all -S'"type": "role"'` **全历史零命中** ⇒ 不是「没接上」而是**从来没有**）：**R1** 后端下发表 == **钉死的契约快照**（改契约必须是**显式**动作）；**R2** ⭐ **前端处理的事件类型必须是后端会发的类型**；**R3** **退役类型**不许出现在前端处理面（⭐ 4-9 把 `employee` 移出退役名单 ⇒ 退役只剩 `role` / `safety`）；**R4** **扫描面自检**（两个集合非空 + 前端含核心类型 ⇒ 防「扫错文件 = 永远绿」）；**R5** ⭐ **反向自检**（判据本体必须能报出死分支 ⇒ 否则 R2 是许愿）；**R6** **事件分派面**不许长出第三个文件（`switch (data.type)` 只能在那两个文件里）。⚠️ 判据落在**行**上（源码里的 `case 'X':` 标签），**不是**「文里出现过 role」（那会被注释与 docstring 满足 —— 旧注释里就写着 ROLE_MAP）。⚠️ 守卫放**后端**：只有后端能同时读到「后端下发面」与「前端处理面」⇒ **一份口径，不两份拷贝**。⭐ **4-9 的价值证明**：契约真要改时，改的是**这一处**（快照 + 退役名单）⇒ 前后端被迫一起改 | `scripts/dev/probe_sse_event_contract_red.py`（**6 个变异全红**：退役 `role` 加回来 / **全新**死分支 `ghost` / ⭐ **后端不再下发 `employee`（前端还在处理 ⇒ 死分支）** / 后端把 `reasoning` 改成 `reasoning_v2` / 扫描器改成永远扫不到 / 事件分派面长出第三个文件。⭐ 副本布局必须与真实布局同构 ⇒ **`frontend/src` 整棵复制**（少它 ⇒ R6「红」是因为环境缺件 ⇒ **假红**））。⭐ **前端侧也自证过红**：把 `case 'role':` 临时加回 ⇒ 前端 vitest **4 条红** ⇒ 那三条「退役口径」断言不是空断言 |
| `tests/kg/test_graph_path_real_neo4j_guard.py`（**7 条，切片 4 · 4-10 新**） | ⭐ **图谱路在真 Neo4j 上不许是瞎的**（2026-12-08 真容器 `vrstaff-neo4j` / `neo4j:5.25-community` 实测⇒ 当场暴露**三个真缺陷**：ⓐ 包的 `kg/schema.yaml` 把 `relations` 写成**一个空格分隔的字符串** ⇒ `load_kg_schema` 只做 `[relations]` ⇒ 白名单是整串 ⇒ **每条关系都被判「不在白名单」** ⇒ 图谱里**一条边也没有**；ⓑ `SHOW CONSTRAINTS YIELD labels` 是 **Neo4j 4.x 的列名**（5.x 改名 `labelsOrTypes`）⇒ 语法错 ⇒ **旧的单列 `name` 约束永远删不掉** ⇒ 新节点整批 `ConstraintError`（真机实测：300 个节点只写进 **20** 个）；ⓒ Cypher 里**没有** `DROP CONSTRAINT IF EXISTS` ⇒ 清理语句本身语法错 ⇒ 这段清理**从来没生效过**）：**R1** 真包种子用到的**每个**关系类型都**逐个**在白名单里；**R2** 白名单里**不许**留「整串」；**R3** 用真包导入 ⇒ **一条关系都不许被跳过**；**R4** 关系条数 **> 0** 且与写出的 `MERGE` 条数对得上；**R5** ⭐ **Neo4j 5 方言**下旧单列约束必须被 DROP 且**不许**把新建的复合约束也删了；**R6** 空格串必须被拆成一个个类型（正规 YAML 列表写法不许被弄坏）。⚠️ 假 session **按真 Neo4j 5 语义报错**（YIELD 旧列名 / `DROP ... IF EXISTS` 都报语法错）⇒ 方言错在假驱动下**测不出来**；⚠️ ⭐ **失败的语句不许记进 calls** ⇒ 守卫量的是「真的删掉了」不是「发过 DROP」 | `scripts/dev/probe_graph_path_real_neo4j_red.py`（**7 个变异全红**：relations 单串不再按空白拆开 / relations 只取第一个类型 / `SHOW CONSTRAINTS` 写回旧列名 / DROP 条件写成复合约束 / 干脆不 DROP / ⭐ `DROP` 写回不存在的 `IF EXISTS` 语法 / 关系白名单判据反过来。⭐ 副本布局必须与真实布局同构 ⇒ **`packs/` 必须一起复制**（少它 ⇒ 真包取不到 ⇒ 假红）。⭐ **探针抓出了守卫自身的假绿**：初版守卫把「发过的语句」当成功 ⇒ 「DROP 写回无效语法」那条变异**守卫仍然绿** ⇒ 已改成只记成功语句。⭐ **既有探针的锚点也一起修**：`probe_pack_graph_importer_red.py` 变异⑦的锚点写的是旧的 `relations = [relations]` ⇒ 产品代码一改就**找不到锚点**（**锚点失效的变异 = no-op，比没有变异更危险**）⇒ 已改锚新代码 ⇒ 重跑 **10/10** 全红） |
| `frontend/tests/e2eIsolationGuard.test.ts`（**5 条**，切片 4 · 4-14 新，**4-15 补 R6**） | ⭐ **浏览器级回归的隔离纪律**（2026-12-08 实测挖到的**第三条**）：`webServer.reuseExistingServer`（本地默认 true）⇒ 本轮**复用**了上一轮遗留的**孤儿 vite** ⇒ 它随后被上一轮的清理杀掉 ⇒ **本轮没有前端** ⇒ 整轮用例卡在页面加载上、**一条断言都没跑**，而症状只有"慢" ⇒ **完全指错方向**（本项目最怕的「验证打在了别人的服务上」那一族，AGENTS.md 记的旧进程事故源 —— 这次是**前端**那一侧）：**R1/R2** 用**真的配置对象**判 `reuseExistingServer === false` 且 `command` 指向清场壳（⚠️ 不做「文本里有没有那串字」的断言）；**R3** 壳里必须有 **Windows + POSIX 两条**杀进程逻辑 + 找端口进程的逻辑 + `--strictPort` + ⭐ **端口占用判据只认 `LISTENING`**；**R4** 后端端口老纪律**调用点**还在（⚠️ 钉**调用点**而不是「文件里有没有这个名字」—— 函数**定义**里也有 ⇒ 查名字永远绿）；**R5** ⭐ **反向自检**（判据本体被摘 ⇒ 仍须报错）；**R6** ⭐⭐⭐ **4-15 新**：端口占用判据必须**只认 LISTENING**，且**逐行钉住「把 pid 加进集合」那一行**上的 pid-0 保护（2026-12-08 实测的**真缺陷**：清场壳原用 `\S+` 匹配 netstat 状态列 ⇒ **TIME_WAIT** 的残骸被当成占用者（pid=0）⇒ 去 `taskkill /PID 0 /F` ⇒ 失败 ⇒ 壳**放弃启动** ⇒ **本轮没有前端** ⇒ 整轮全红在 `page.goto`） | `backend/scripts/dev/probe_e2e_isolation_guard_red.py`（**7 个变异全红**：`reuseExistingServer` 改回 true / `command` 改回直接调 vite / **两条**杀进程分支都被摘 / `assertBackendPortFree` 调用被删 / ⭐ **判据本体被摘** / ⭐⭐ **LISTENING 过滤被摘** / ⭐⭐ **pid-0 保护被摘**。⭐ **探针当场抓到了守卫自己的两处松判据**：① 「杀进程逻辑」原判 `taskkill\|process.kill`（任一存在即可）⇒ 只删 Windows 分支仍绿；② 「后端端口纪律」原判「文件里有没有这个名字」⇒ 函数定义里就有 ⇒ 删掉调用点仍绿 ⇒ **两条都是装饰** ⇒ 当场收紧后重跑全红 —— 同族教训的第二次（§2.43 记过一次「探针抓守卫自身的假绿」）；③ ⭐ **4-15 第三次**：pid-0 保护原判「文件里有没有 `!== '0'`」⇒ **POSIX 分支**里也有一处 ⇒ 摘掉 Windows 分支仍绿 ⇒ 改成**逐行钉「pids.add(…) 那一行」** ⇒ 重跑 7/7 全红） |
| `tests/test_graph_node_budget.py`（**3 条**，切片 4 收尾后**判据改写**） | ⭐ **旧编排不许复活**（切片 1.8-c 删掉的 `app/graph/` + `app/agents/` + `app/domain/`）：⭐ 判据从「`find_spec(...) is None`」改成「**退役位置上还有没有可导入的源码**」——`git rm` 之后的 `__pycache__` 残留**不可导入** ⇒ 旧判据会**误报**（而且第一条断言就失败 ⇒ 另外两个模块的同类误报根本没跑到）；⭐ 补上**模块形态**漏网（`app/graph.py` 不是包 ⇒ 旧判据抓不到）；顶层 sourceless `.pyc`（旧式布局，可导入）**算复活** | `scripts/dev/probe_legacy_orchestration_guard_red.py`（**8 条期望全部成立**：红向 6 条全红〔包形态 / 源码 / 顶层 `.pyc` / ⭐ 模块形态 / `app.agents` / `app.domain`〕+ ⭐ 绿向 2 条全绿〔干净副本 / 只剩 `__pycache__` 残留 —— 旧判据在这里误报〕。⭐ **绿向是关键**：只证明「会红」不够，还得证明「不会在该绿的时候误报」；⚠️ pytest 退出码 4 = no tests ran ⇒ 一律判**假红**） |
| `frontend/tests/e2eSkipDiscipline.test.ts`（**3 条**，切片 4 · 4-15 新） | ⭐ **浏览器级用例的停用纪律**（2026-12-08 清点时挖到的**第四条**）：有 **4 条**用例挂着 `test.skip(true, '…本机未跑完整栈 ⇒ 仍未验证')` —— 跳过理由写下时**为真**，但环境修好之后它**悄悄变成假**（「夹具造不出来」⇒ 切片 3 给了包自带写工具；「本机未跑完整栈」⇒ 4-11 跑通了完整栈）⇒ 这 4 条用例**一直零覆盖**，报告里只显示 "skipped" ⇒ 看上去像"环境不支持"，实际**环境早就能跑了** —— 这正是「**skip ≠ 通过**」被自己违反：**R0** 扫描器**自证**（扫得到用例文件 + 看得见真的 `test.skip(` 调用 ⇒ 防"扫错文件 = 永远绿"）；**R1** **恒真停用**（`test.skip(true, …)`）与**整组停用**（`describe.skip` / `test.describe.skip`）都不许 ⇒ 停用必须**由运行期事实驱动**；**R2** 每条 skip 都必须**写清为什么现在不适用**（无理由 ⇒ 读者分不清「环境事实」与「懒得跑」）；**R3** ⭐⭐⭐ **反向自检**（判据本体被摘 ⇒ 必须仍报错；且**好样本必须通过** ⇒ 否则这条守卫就是「见谁杀谁」的空壳）。⭐⭐ **判据为什么落在「实参形态」上而不是「理由文本」上**：「按事实 skip」与「永久停用」在**理由文本**上长得几乎一样（都会写"因为…所以跳过"）⇒ **文本扫描分不开**；唯一能区分的是**条件是不是运行期事实**（恒真 ⇒ 永久停用；变量/比较/调用 ⇒ 事实驱动）⇒ 判据读**调用形态**（`test.skip(<实参>)` 的第一个实参） | `backend/scripts/dev/probe_e2e_skip_discipline_red.py`（**5 个变异全红**：塞一条 `test.skip(true, …)` / 塞 `describe.skip(…)` / 把一条 skip 的**理由删掉** / ⭐ **用 `const ALWAYS = true` 藏住恒真条件** / ⭐ **判据本体被摘**。⭐ **探针当场抓到了守卫自己的松判据**：初版判据只认字面 `true` ⇒ `test.skip(ALWAYS, …)` 整个绕过去 ⇒ 收紧到「被赋 `true` 的标识符也算恒真」后才 5/5 全红 —— 同族教训的第四次）。⚠️ 为此把 `graph.spec.ts` 里那处 `test.skip(true, '当前图谱为空…')` 改成**条件式** `test.skip(data.nodes.length === 0, …)` —— **语义不变**，但源码层面能一眼看出它是「事实驱动的跳过」而不是「被停用的用例」） |
| `tests/tasks/test_task_degradation_producer_guard.py`（**15 条**，切片 4 · 4-16 新） | ⭐ **任务路径上的降级侧车不许没有产出方**（2026-12-08 实测：前端有「有降级」标记，但**真实任务上它一直是死的** —— 内核那张图的侧车不在任务路径上 ⇒ 界面上的降级标记只在对话里出现过）：**N-P1 产出**（工作者每步都要把降级带出来）；**N-P2 落库**（每步之后落进 `result_json.degradations`、**去重**、**无降级时不落键**、**失败路径不许抹掉已有降级**）；**N-P3 ⭐ 口径唯一**（「**什么算降级**」只许有一处出处 `kernel/knowledge.py::search_degradations` —— 内核图路与任务路径**共用**它 ⇒ 不会出现「同一个降级，对话里标了、任务里没标」的**两份真相源**；三个文件都**不许自己**去读 `failed_paths`）；**端到端**（真跑 `run_task` 到 DONE ⇒ 断言 `result_json.degradations` 真在位 —— 只测中间那段 ⇒ 前一段断了照样绿）。⚠️ 判据是 **AST 调用点扫描**（不许只查名字）⇒ 降级用 `merge_result` 读-改-写（`set_result` 整体覆盖会抹掉别人的字段） | `scripts/dev/probe_task_degradation_producer_red.py`（**7 个变异全红**：① 改用 `getattr(x, "failed_paths")` 读法 / ①b 改用**字符串下标**读法 / ② 任务路径不再调共享口径 / ③ 内核图路不再调共享口径 / ④ 把共享口径的定义摘掉 / ⑤ 把产出摘掉 / ⑥ 把落库摘掉）。⭐⭐ **探针当场抓到了守卫自己的松判据**（同族教训的第五次）：第一版 AST 判据只挡**属性读取**与**字符串下标**，**漏掉 `getattr(x, "failed_paths", None)`** ⇒ 变异① 守卫**仍然绿** ⇒ 当场收紧到**三种读法全挡**并给探针补一条下标读法变异 ⇒ 7/7 才成立。⭐ 另记一条踩坑：**pytest fixture 只在定义它的模块可见** ⇒ 本文件**自己**定义 `task_env`（跨文件 import fixture 无效 ⇒ `fixture 'task_env' not found`） |
| `tests/test_storage_dbx_contract.py`（切片 5 · 5.3 新，⭐ **5.5 扩容**） | ⭐ **PG 适配层的门面不许缺名字**（切片 5 迁移期最贵的一个坑）：`except dbx.IntegrityError:` 的表达式只在**异常真的发生并传播到该子句时**才求值 ⇒ 门面没导出那个名字时，**平时一条路都绿**，等真出问题时抛的是 `AttributeError: module 'app.storage.dbx' has no attribute 'IntegrityError'` ⇒ **真正的原因（唯一键冲突）被彻底盖掉**。**R6** ⭐ AST 扫 `app/` 下所有 `dbx.<名字>` ⇒ **用到的每个名字都必须真的存在**（用 AST 而不是字符串扫描：注释里的 `dbx.IntegrityError` 不是使用点）；**R7** ⭐ 异常体系**整套**都在门面上（`DBError` / `IntegrityError` / `OperationalError` / `ProgrammingError` / `NotSupportedError`）。同文件还守**迁移期最危险的那族**：占位符改写（字面量/注释里的 `?` 不动）/ `INSERT OR IGNORE` → `ON CONFLICT DO NOTHING` / **没有等价翻译的写法必须响亮报错**（`NotSupportedError`）/ ⭐ **注释与字面量里的 SQLite 函数名不许判死**（5.5 实测：tracer 的注释里有 `strftime('%s', …)` ⇒ 整条查询被拒 ⇒ 被上层吞成"查不到数据"）/ ⭐ **psycopg 占位符口径**（带参数时注释/字面量里的 `%` 转义成 `%%`；**不带参数时原样保留** ⇒ 否则 `LIKE '%abc%'` 会变两个百分号）/ ⭐ **翻译后占位符个数 == 参数个数** | `scripts/dev/probe_storage_dbx_red.py`（**9 个变异全红**：占位符不改写 / 不补 ON CONFLICT / 不拦 SQLite 写法 / 时间函数不翻译 / 行对象不支持按列名取值 / 池不跨 `app.*` 复用 / **判据扫全文** / **注释不转义 `%`** / ⭐ **门面不导出 `IntegrityError`**。⭐ 每条变异都是**整函数替换** ⇒ 保证**语法合法**（语法错 ⇒ pytest 退出码 **4 = no tests ran** ⇒ 按纪律判**假红**）） |
| `tests/test_dependency_contract_guard.py`（切片 5 · 5.5 扩容） | ⭐ **退役的存储层依赖不许复活**（"不在"型判据）：`pymilvus` / `chromadb` / ⭐ **`langgraph-checkpoint-sqlite`** / ⭐ **`aiosqlite`** 都不许再出现在 `requirements.txt` 的**声明行**里，也不许再被代码 import —— 随 Milvus / SQLite 一起退役后，它们只剩一个作用：让新机白装**没人调用的客户端**。⭐ 判"复活了"必须与守卫**同口径**（**只算声明行**）—— requirements 的**注释里可以随便提这些包名**（"pymilvus is retired"）⇒ 裸字符串扫描会误判"包本来就在清单里"。同文件还守**未声明依赖**（代码直接 import 的第三方模块必须在 requirements 里有声明 —— "靠传递依赖侥幸可用"那族）与 **requirements 纯 ASCII**（中文 Windows 上 pip 用 GBK 读 ⇒ UTF-8 中文注释直接搞崩安装） | `scripts/dev/probe_dependency_retired_red.py`（**5 个变异全红**：清单里复活 `pymilvus` / `chromadb` / `langgraph-checkpoint-sqlite` / `aiosqlite` + 代码里复活 `import chromadb`。⭐ 每条变异都要**红因对得上**（输出里必须能看到被复活的那个包名）⇒ 只判"红了"不算数） |
| `tests/test_ontology_guard.py`（**14 条**，本体模块新增） | ⭐ **本体（旁路部署的 Auto Ontology）的架构不变量**，每一条都对应一个"不会自己报错"的失效：**不落 VRstaff 的库**（无 DDL / 不碰 `dbx` / `alembic/versions` 里不许出现本体迁移 —— 真相源在 AO 自己的 PG，两份真相源漂移是**静默**的）；**不加第 7 个内置工具**（本体是领域私有的 ⇒ 只能随包携带；包不许把它塞进 `tools.builtin`，`toolbinding.BUILTIN_SERVER_SCRIPTS` 里也不许出现）；⭐ **权限是行为级验证**（枚举全部路由真发请求：零权限 ⇒ **每条** 403；只有 `ontology:read` ⇒ 读能过、**写全 403**；两码都有 ⇒ 没有一条 403 —— 不看接线看效果）；⭐ **系统角色矩阵与文档同口径**（读 = admin/editor、写 = admin/editor、viewer 不给；判据走 `get_user_permissions` 这条真生效路径）——⭐⭐ **这条是实施时撞出来的真漂移**（2026-12-11）：台账 §2.53 / AGENTS.md / `rbac.py` 自己的注释都写「读 admin/editor、写 admin/editor」，而常量里**只给了 admin** ⇒ editor 静默读不到本体、界面只会演成「取不到」，**全程零报错**；⚠️ 第一版还给 viewer 加了读权限，被**既有守卫** `test_role_permission_effectiveness.py:257`（viewer 权限集精确钉死）当场拦下 ⇒ 口径定为 viewer 不给本体；**术语编辑面没有 `synonyms`**（AO 侧就没这个字段；判据落在 **AST 代码 token** 上 ⇒ docstring 里记录这个决定不算违规，且带**反向自检**证明判据看得见真违规）；**凭据不进仓库**（`AO_*` 的**类默认值**必须是空串 —— 查 `model_fields[...].default` 而不是运行期 settings，否则本机 `.env` 的真值会被误判成泄露）；**配置字段都有读者**（不许留"改了不起任何事的旋钮"）；**快照落数据根**（跟着 `VRSTAFF_DATA_DIR` 走，否则换盘时兜底留在旧盘） | `scripts/dev/probe_ontology_red.py`（**22 个变异**）：端点漏挂权限码 / 写权限降级 / 读权限升级 / zones 的 AO 用户 id 闸被摘 / AO 拒凭据被透传成 403 / AO 5xx 被透传 / 重建三道闸（确认·快照·新鲜度）逐个摘掉 / 快照失败仍继续生成 / AO 正在编译仍放行 / 凭据头发错 / ingestion 带上凭据头 / loader 的 `ontology.connection` 校验被摘 / 注入 DDL / 注入 `dbx` / 注入 `synonyms` / 凭据默认值写死 / 包把本体塞进 builtin / 迁移里出现本体表 / **editor 丢掉本体读写权限** / **viewer 越权拿到本体读权限**。⚠️ pytest 退出码 4 = no tests ran ⇒ 一律判**假红** |
| `tests/test_permission_catalog_parity.py`（**2 条**，2026-12-11 本体实施时**撞出来的真 bug** 新增） | ⭐ **权限目录 ⇄ rbac 常量同源**：`app/rbac.py::_SYSTEM_ROLE_PERMS` 决定**生效**的权限，`app/api/admin.py::_ensure_tables` 的 `perms` 列表决定**权限矩阵 UI 能勾什么** + `role_permissions` 能不能落行。漂了的后果**全部不会自己报错**（常量有、目录没有 ⇒ 自定义角色勾不到；系统角色 seed 拿不到 id ⇒ 插 NULL ⇒ PG 拒 ⇒ **整个 `_ensure_tables` 抛**，凡是调它的端点全 500）。⭐ 判据是**行为级**的（真 seed + 真查库比对，不是两个列表文本相等 —— 文本比较查不出「seed 根本没跑成」）。⭐⭐ **本条守卫的由来**: `_ensure_tables` 里那道「目录缺码就吭声」的闸写成了 `if pid is None`, 而 `pid` 是**上面权限目录那个 for 的残留变量**（永远非 None）⇒ **这道闸从来没生效过**；本体新增 `ontology:read` / `ontology:manage` 时第一次撞上（症状 `null value in column "permission_id"`）⇒ 已改成 `if role_pid is None` 并由本守卫钉住 | `scripts/dev/probe_ontology_red.py`（**2 个变异**：目录里摘掉 `ontology:read` / 缺码闸又判错变量 ⇒ 两条都红） |
| `tests/test_config_security.py` **T11 三条**（2026-12-11 AO 快照收编新增） | ⭐ **第三方快照（`vendor/`）的凭据豁免必须精确**。收编后仓库级扫描撞上上游自己的测试夹具（假私钥块）与 `.env.example` 示例默认值 ⇒ 口径是**精确豁免**（`scripts/dev/scan_secrets.py::VENDOR_EXEMPTIONS`，路径 × 形状 × 键名），**不是**把 `vendor/` 整目录排除 —— 后者与前者扫描结果**完全一样**（都是 0 条），但 vendor 里以后真躺进一枚 key 就**永远扫不到**。三条：① 豁免只许落在 `vendor/` 下（不许借它豁免我们自己的代码）；② 每条豁免必须**仍然需要**（不带豁免重扫该文件必须真的产生那条命中 ⇒ 过期即红，强制清理）；③ vendor 里**非豁免路径 / 非豁免键名**的真形状仍要被抓（这条正是「整目录排除」与「精确豁免」的判别式）；外加**全仓扫描必须真的干净**（CI security-audit 走的就是这条路径）。⭐⭐ 同轮修掉一处**两套实现**的漂移：T5/T6 原来自己遍历仓库 + 自己跑正则，**绕过** `find_in_content` ⇒ 豁免只对扫描器生效时，同一份仓库在 CI 里干净、在本地守卫里仍红 ⇒ 两条改为走**单一实现** | `scripts/dev/probe_secret_scan_vendor_red.py`（**6 个变异全红**：豁免放宽成整目录不扫 / `.env.example` 豁免放宽成整文件 / 豁免跑到 vendor 外 / 豁免过期未清 / 清单被清空 / 豁免过滤被摘掉）。⚠️ 只支持**就地模式**（扫描范围是真实仓库里 git 会提交的文件，隔离副本里既没有 git 也没有 vendor ⇒ 那是「没跑到」不是「红」）；⭐ 先跑**基线自检**（不变异时三条必须绿）否则「变异后变红」证明不了任何事 |

## 5. 工业垂类四层重构（S1–S6）新增 / 改写的守卫

> 对应计划：`.run/plan.txt`（工业垂类四层架构重构计划）。切片进度以本表与
> `docs/baseline/slice1-implementation-status.md` 为真相源；每切片收尾在此登记。

### S1 · L1 数据底座（`app/data/`）

| 守卫 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/test_layer_dependency_guard.py`（S1 新建，S2 扩容到 L2） | ⭐ **四层依赖方向** `api → agent → knowledge → ontology → data → storage`：L1 `app/data` 不得 import 上层 / 声明加载层 `app.packs.loader`；L2 `app/ontology` 不得 import knowledge / agent / api / 声明加载层；过渡期仅允许 `ao_service.py` import `app.packs.runtime`（`ONTOLOGY_LEGACY_ALLOWLIST`，S4 删除时移除）。判据为 AST import，不扫注释；带扫描器自检（合成违规必须被报出）+ 扫描面哨兵自检（漏文件即红） | `scripts/dev/probe_layer_dependency_red.py`（**3 个变异全红**：L1 塞入向上 import / 扫描器被改成永远扫不到 / L2 塞入向上 import `app.knowledge`） |
| `tests/test_data_equipment_ops.py`（**16 条**，S1 新） | L1 数据层：迁移 0004 建 `eam/scada/work_order/ops` 表；seed 幂等；只读查询白名单（任意 SQL 拒绝）；`data/catalog.py` 目录与血缘查询；`data/control.py` 数值联锁判定；`data/state.py` 乐观并发写 `device_state` | 随 `tests/test_data_equipment_ops.py` 本体测试（含负例：未知查询 / 非法表名拒绝） |

### S2 · L2 本体契约 + 规则服务 + 对齐 + AO 离线初稿导入

| 守卫 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/test_ontology_contract_guard.py`（**13 条**，S2 新） | ⭐ **本体契约不变量**（每条都带反向自检防恒绿）：① 出厂 `packs/equipment_ops/ontology.yaml` 可解析并通过字段/引用校验；② **独立重算 `equivalent` 闸门**（直接从原始 YAML 算，不调 `alignment.gate_errors`，防共因失效）：`equivalent` 必须 `confidence ≥ 0.95` 且 `review == approved`，冲突对齐不得标 `equivalent`；③ 独立引用完整性检查（约束/动作/状态/联锁/对齐 id 互指必须存在）；④ `rules.py` / `alignment.py` **纯函数零 I/O**（AST 扫 import 白名单）；⑤ 运行时链路（`service` / `loader` / `contract` / `rules` / `alignment`）不 import AO 客户端或网络库（运行时只读契约，不连 AO）；⑥ 包工具脚本**自足**（不 import `app.*`、不联网、无相对 import）；⑦ `pack.yaml` 声明 `ontology.contract`，只登记只读 `ontology_semantic` server 且员工绑定齐备 | `scripts/dev/probe_ontology_contract_red.py`（**5 个变异全红**：冲突对齐标 `equivalent` / 约束 `forbid` 塞入幽灵动作 / `rules.py` 加 `import app.data.db` / `service.py` 加 `from app.ontology.client import AoClient` / 包工具加 `import app.ontology.service`） |
| `tests/test_ontology_contract.py` / `test_ontology_rules.py` / `test_ontology_alignment.py` / `test_ontology_draft_import.py` / `test_ontology_contract_api.py` / `test_ontology_pack_tool.py`（**89 条**，S2 新） | 契约字段级校验与拒绝加载（13 条引用/字段突变参数化 + 10 条对齐字段参数化 + 边界 0.95/approved）、规则纯函数（优先级 stop>block_action>warn、缺变量 fail-closed、状态转移守卫、effects 纯函数）、对齐闸门与换算（0.92 → 0.736、低置信 `equivalent` 降级 `unverified`、rejected 不可用）、AO 离线初稿导入（草案不覆盖正式契约、永不产出 `equivalent`、上游非 JSON/5xx/401 显式报错、diff 摘要）、契约 API（PUT 校验→快照→原子写→刷缓存、409 带 `current_version`、缺 `base_version` 422、快照失败中止、权限 read vs manage）、包工具与 `app.ontology.rules` 对拍（10 用例全字段一致） | 上表探针 + 各文件内负例用例 |

### S3 · L3 知识库（`app/knowledge/` 迁移 + 机理规则 + 本体语义增强 + 知识资产）

| 守卫 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/test_layer_dependency_guard.py`（S3 扩容 L3，**9 条**） | ⭐ **L3 不得 import 上层**（`api` / `kernel` / `actions` / `tasks` / `agent`），并显式禁止 `app.packs.loader`（知识层不重新读包）；扫描面哨兵加入 `mechanism.py` / `ontology_link.py` 等 8 个关键文件（漏文件即红）；含扫描器自检与 L3 合成违规反向自检 | `scripts/dev/probe_layer_dependency_red.py`（**5 个变异全红**：L1 塞入 `app.agent` / 扫描器被改瞎 / L2 塞入 `app.knowledge` / L3 塞入 `app.api.chat` / L3 `kg/schema.py` 塞入 `from app.packs.loader`） |
| `tests/test_ontology_mechanism_guard.py`（**13 条**，S3 新） | ⭐ **契约 ⇄ 机理 ⇄ 工具的跨文件一致性**（每条带反向自检防恒绿）：① 出厂 `mechanism.yaml` 能被严格解析器加载且表达式在受控白名单内；② 跨文件引用完整（约束 `mechanism_ref` / 公式阈值 `mechanism_ref` / 故障树 `related_mechanisms` ⊆ 机制 id；故障树 `actions` ⊆ 契约动作 id；且至少一条约束真的引用了机制 —— 防空转）；③ **证据编号有出处**（机理规则 `evidence` 首位必须是包内 `knowledge/` 真实文档编号）；④ **条件变量属于 scope 对象属性**（`temp_c` vs `temperature_c` 漂移 ⇒ S4 取数恒缺变量 fail-closed 全部拦下且零报错）；⑤ `app/knowledge/mechanism.py` 纯函数叶子（import 白名单 = stdlib + yaml）；⑥ `mechanism_server.py` 自足且源码无 `eval` / `exec` / `compile` / `__import__` 调用；⑦ `pack.yaml` 登记 `knowledge.mechanism` / `eval.golden_set` / 两个 READ 档 server 且员工绑定齐备 | `scripts/dev/probe_ontology_mechanism_red.py`（**7 个变异全红**：约束 `mechanism_ref` 指幽灵 / 故障树动作指幽灵 / 证据编号无出处 / 联锁条件变量漂移成 `temp_c` / 机理规则塞入 `__import__` 表达式 / 包工具 import `app.*` / `mechanism.py` import `app.data.db`） |
| `tests/test_mechanism.py` / `test_mechanism_pack_tool.py`（**53 条**，S3 新） | 机理求值（阈值边界严格 `>` / 输入路径三种解析 / 公式 RMS 与负下标温升 / 缺输入与类型错误显式抛出）、**受控表达式白名单**（`^`=幂、白名单函数、拒绝属性访问/lambda/推导式/未知函数/字符串/除零/`sqrt(-1)`/非有限数/越界下标）、解析期字段级拒绝加载（未知字段/缺必填/重复 id/未知引用/自引用/非法表达式）、`evaluate_all` 逐条记错不中断、故障树匹配（空查询返回 `[]`、LIFO 按命中数排序、未知 id 报错）；**包工具与 `app/knowledge/mechanism.py` 对拍同键同值**（阈值 + 公式 + 故障树全字段一致） | 各文件内负例用例 + 上表探针 |
| `tests/test_ontology_link.py`（**23 条**，S3 新） | 本体语义增强：`build_links` 对出厂契约解析出对象/属性/动作/约束/对齐与证据编号（温度题、报警题、工单题、报废题、M-* 题、无关题）；对齐警示只经 `alignment.warning_text`（未复核映射不得说成等价）；**纯函数且无包字面量**（合成契约也能工作）；契约不可用 ⇒ `resolve_question_links` 返回带 `error` 的**可见降级**；`search_documents` **扩展词只进 BM25**（向量仍原问题）、`ontology_links=False` 不解析、两路检索失败时 ontology 仍随结果返回；`format_entries` 追加规则证据/对齐警示/证据编号块且形状异常不影响正文；`relation_hints` 与 `graph_query.schema_info` 含设备拓扑 `[:FEEDS*1..2]` 提示，`validate_cypher` 接受该写法 | 各文件内负例用例 |
| `tests/test_equipment_golden_set.py`（**8 条**，S3 新） | 设备包黄金集（14 条 × 14 类）：包清单声明 `eval.golden_set` 且 `load_pack_golden_set` 读回同一份；必需字段齐全 / id 唯一；期望条款与转人工受理组 id 在包里真实存在；**证据编号有出处**（文档编号存在 + 章节号/案例名在正文里找得到）；检查层新增 `expected_evidence` 判据（缺证据判红 / 未声明不判） | 各文件内负例用例 + 证据出处反向自检 |
| `tests/test_knowledge_equipment_ops_import.py`（**5 条**，S3 新） | 设备包知识资产导入回归：≥6 篇文档；**BM25 always**（无向量库也能建可检索索引、ids 带 `pkg_equipment_ops_` 前缀、指纹幂等跳过）；向量路失败**显式 failed + errors 但不影响 BM25**；注入假向量库验证按 `(pack_id, collection)` 清空并写入；图谱种子用假驱动验证节点/关系全部按包写入（零跳过） | 各文件内负例用例 |

**S3 回归实测**：S1–S3 相关测试子集 **221 passed**（14 个文件）；知识层回归子集 **444 passed, 1 skipped**（skip = `test_ingestion_crud.py` 依赖真实 Milvus 的历史环境 skip）；`probe_layer_dependency_red.py` **5/5**、`probe_ontology_contract_red.py` **5/5**、`probe_ontology_mechanism_red.py` **7/7** 均 exit 0。

### S4 · L4 多智能体 + 三处校验（`app/agent/` 重组 + 中心型编排 + 验证三处）

| 守卫 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/test_action_gate.py`（**S4 新**） | 动作前领域闸（确定性）：契约 `forbid_actions` → `DENIED` 且 reason 带约束 id + 证据编号；控制层联锁独立于契约（契约放行也 `INTERLOCKED`）；缺动作 id / 未知动作 / 契约不可用 fail-closed；设备键别名归一化（`device_ref` / `M-*` → `asset_no`）；L1 取值读真实状态与最新读数（缺值不填 0） | `scripts/dev/probe_validation_red.py`（**11/11 自证红**） |
| `tests/test_output_check.py`（**S4 新**） | 答案出口确定性核对：答案中数值必须能在证据（检索/机理/取值）里找到依据，否则附 `data` 提示；高风险结论缺证据 ⇒ 降级（不直接给操作建议） | 同上探针（出口校验 2 条变异） |
| `tests/test_post_check.py`（**S4 新**） | 执行后复核：`ops.device_state` / 工单状态与契约 `effects` 比对（ok / mismatch / unverified）；`ops.verification_events` 落库与查询端点；mismatch 升级任务 FAILED（纯函数）；崩溃恢复对账幂等；ActionBus 成功/拒绝/联锁路径分别不写/写复核事件；联锁状态与 DENIED 不可混 | 同上探针（复核 6 条变异） |
| `tests/test_multi_agent.py`（**S4 新**） | 中心型多智能体：委派预算（次数/墙钟/深度上限 1/白名单）；工具裁剪按 `agents[].tools` 声明（专家未声明的 server/工具不可用）；`[DISPATCH]` 协议解析；SSE `agent` 事件（start/end，含 parent_agent）；子运行线程含 agent 段（`{conv}:{agent_id}`）与 trace `span_meta` 父子层级；专家不绑 `dispatch_to_agent`；无人值守（任务）不绑 `ask_user`；名册能力视图真实读包声明（`binding.tool_specs`） | `scripts/dev/probe_orchestration_red.py`（**13/13 自证红**） |
| `tests/test_layer_dependency_guard.py`（S4 扩容；2026-12-27 A3 补齐，**15 条**） | 四层依赖方向：L1 `app.data` 不得向上 import；L2 `app.ontology` 只依赖 L1；L3 `app.knowledge` 不 import `api/kernel/actions/tasks/agent` 且禁 `app.packs.loader`；**L4 `app.agent` 不得 import `app.modules`/`app.api`/`app.main`/`app.packs.loader`**（可依赖 L1–L3 + 共享设施 + packs 共享模块）；**共享设施（`storage`/`utils`/`config`/`loop_policy`）不得 import 任何层级/业务包**；每组均含合成违规自检 + 扫描面哨兵 | `scripts/dev/probe_layer_dependency_red.py`（**7/7 自证红**：L1 向上 / 扫描器改瞎 / L2 向上 / L3 向上 / L3 `packs.loader` / L4 `app.modules` / 共享设施 `app.data`） |
| `tests/test_sse_event_contract_guard.py`（S4 契约变更） | 后端下发事件集合 == 契约快照：`employee` 随「删多岗位转接」退役、`agent` 新增（chat.py 里 `"type": "agent"` 字面量，AST 快照可见）；前端处理面 ⊆ 后端下发面；退役名单 `{role, safety, employee}` 不许复活 | 反向自检用例（死分支判据自证） |
| 变异注册表 / 覆盖矩阵（S4 清理） | 目标路径重映射（`app/tasks|actions|kernel` → `app/agent/...`）；删除指向已删功能（office / autonomy / 巡检契约 / 办公室前端）的 30 条死变异；修复 6 处失效锚点；`--check-anchors` **907 条全部恰好命中 1 次**；`backend_matrix_expand write` 重算受管 108 文件 / 登记 360 / 豁免 470 / 待补测 455；其余由注册表/CI 守卫自动对账 | `test_mutation_registry_guard.py`、`--check-anchors` |

**S4-G 回归实测**（2026-12-16）：
- 顶层修复批次：`test_query_normalize_gating.py`（21 passed）、基线/文档/README/观测/评估真相守卫（60 passed）、CI 预算/矩阵/墙矩阵/切片台账（65 passed）、16 个定向文件（150 passed）等。
- 探针：`probe_validation_red.py` **11/11 exit 0**；`probe_orchestration_red.py` **13/13 exit 0**。
- `ci_timeout_budget.py check` ✅（entries 72 = wall 套件条数；timeout 225 分钟自洽）；`map_mutation_matrix_to_slices.py --write` 已重渲染冻结台账。
- 生成物刷新：`readme_test_counts --write` → `measure_slice4_final --write`（`--check` 绿）。
- ⚠️ **未验证 / 未做**：前端相关三条守卫（`test_permission_capability_visibility.py` 2 条、`test_frontend_case_mutation_coverage_guard.py` 2 条、`test_frontend_measurement_backing_guard.py` 2 条）随 S5 前端重构同步；`tests/` 子目录（actions/tasks/kernel/evaluation/observability/learn/retrieval/kg/agents/docs）未逐文件复跑；全量 `pytest tests/` 未在 S4-G 收尾时重跑；`ci_budget_measurements.json` 仍为 101 条墙套件的上一轮实测（仅 `@budget entries` 按当前 72 条更新，墙矩阵未重跑）。

### S5 · 前端全量重构（工业运维工作台 + `design-taste-frontend`）

| 守卫 / 测试 | 钉住的性质 | 自证红 |
|---|---|---|
| `frontend/tests/viewsRegistry.test.ts`（S5 改写） | 单模块工业运维工作台导航：`views.ts` 仍是唯一导航真相源（运行 / 资产 / 语义 / 系统 四组 + 每个视图注册且可渲染）；旧双模块 / 虚拟办公室 / 工作流页签不许复活 | 新页单测（下条）；`views.ts` 单源 |
| 9 个新页/组件测试（`agentActivityBar` / `alignmentsPage` / `auditLedgerPanel` / `chatAgentEvents` / `devicesPage` / `draftImportPage` / `mechanismPage` / `ontologyContractPage` / `orchestrationPage`） | S5 新工作台视图：对话专家轨迹（`agent` 事件 / 工具活动 / 审批卡 / ask_user 挂起）、设备台账、本体契约浏览、对齐复核、机理规则、AO 初稿导入 diff、动作账本 | 各文件内负例用例 |
| `frontend/e2e/`（8 份 spec / 16 条） | shell 2 / chat 2 / hitl 2 / devices 2 / ontology 4 / semantics 2 / approvals 1 / audit 1；隔离后端 + 假 LLM 真实浏览器路径；旧 44 份 spec 已删 | `backend/scripts/dev/probe_e2e_skip_discipline_red.py`（**5/5**；现存 2 处条件 skip：`chat.spec.ts` 需向量检索、`ontology.spec.ts` 需图谱种子 —— 环境事实，skip ≠ 通过） |
| `frontend/tests/e2eSkipDiscipline.test.ts`（S5 改阈值） | R0 文件数下限 10 → **8**（S5 新套件 8 份 spec）；恒真停用 / 整组停用仍不许；skip 必须由运行期事实驱动且写清理由 | 同上探针 5/5 |
| `frontend/tests/e2eRaceHygiene.test.ts`（S5 改阈值） | `expect.poll(` 计数下限 30 → **6**（S5 新套件实测 6 处） | — |
| `frontend/tests/uxv6StyleObjectGuard.test.ts`（S6 改） | 局部合并对象豁免表去掉已删的 `components/StatusDot.tsx:59`（`CodePane` / `SemanticTag` 两处保留） | 删 `StatusDot.tsx` 后守卫当场变红（「登记过的豁免站点不见了」）→ 删登记后转绿 |
| `frontend/tests/themeTokens.test.ts`（S6 改） | 辉光 token 是封闭枚举：S5 删 `--glow-live`；S6 删 `--glow-running` / `--glow-danger`（StatusDot 退役）⇒ 只剩 `pending` 一种，仍只被 `status-ring-*` 消费 | `deadTokenGuard` / `deadCssClassGuard` 红过 |
| `frontend/tests/deadCssClassGuard.test.ts` / `deadTokenGuard.test.ts`（S6 实测红） | 删 `StatusDot.tsx` 后遗留 4 条死规则（`.status-ring-running` / `.status-ring-danger` / `.fe-status-dot` / `.fe-size`）被守卫当场抓出；清掉规则 + `--glow-running` / `--glow-danger` 后转绿 | 先红后绿（5 条样式守卫 44 passed） |
| `backend/scripts/dev/probe_pack_loading.py`（S5 改） | 指到 `packs/equipment_ops`：坏包夹具改用 `agents` 字段、期望字段集改 schema 级（`name` / `welcome.description` / `agents[0|1].handoff_to`） | 退出码 0 |
| design-taste 验收（`design-taste-frontend` skill） | `copy-lint` 0 FAIL / 0 WARN；`assets/layout/check.mjs` 五档（1440/1024/820/768/390）`no findings`；`shoot.mjs` 截图（1440 / 390）已逐张看；`perf.mjs` **6 FAIL / 2 WARN**（JS parsed 1644 KiB / font files 9 / font bytes 477.6 KiB ×2 宽度 + host CPU load）；`gate.mjs` **`GATE: OPEN 3`** + `.taste-skill/waivers.json` **5 条** | 不删检查、不改 skill 自带文件 |

**S5 回归实测**（2026-12-16/17）：
- 前端 `npm run typecheck` 通过；`npm run build` 成功（`dist/index.html` 已重建）。
- `frontend/e2e` 8 份 spec **16 条全绿**（分片跑、每片换一组隔离端口）。
- 前端全量 vitest：见下方 S6 收尾轮次的最终结果（S5 当轮首跑 6 failed / 766 passed，其中守卫类已修、超时类为并行负载所致）。
- ⚠️ **未验证 / 未覆盖**：design-taste 检查器只覆盖登录页（工作台内页未覆盖）；权限门 / 窄屏 / 文档与图谱抽屉 / admin / extensions / 登录页 未进新 e2e；`GATE: OPEN 3` 的残项与 perf 3 类 FAIL 未消除。

### S6 · 评测、对照实验、清账与文档

| 守卫 / 测试 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/evaluation/test_action_guards.py` + `tests/evaluation/test_task_golden_suite.py`（S6 扩写，**47 passed**） | 动作守门黄金集 v2.0（`specs/task-action-golden-set.json` **14 条**）：新增 `INTERLOCKED`（G3）与 `expected_denials`（G6）；`ActionBus` 被拦原因写入 `task_actions.error`；`runner --suite task` **14 条不符 0 条** | 各文件内负例用例 |
| `tests/evaluation/test_ontology_ablation.py`（**S6 新，6 passed**） | 本体增强对照实验：题集 20–30 题（现 24 题：query 9 / judgement 11 / mechanism 4）；三档上下文严格嵌套无泄露（T0 1072 / T1 2858 / T2 24388 字符）；评分严格；离线档为上下文门控桩（`meta.content_concluded=false`，**不是模型能力结论**）；`--mode real` 缺 `LLM_API_KEY` 退出码 2 且不落盘 | 题集/嵌套/评分/门控/JSON 解析/缺 key 拒绝 6 条 |
| `tests/test_slice4_docs_guard.py`（S6 改写判据） | 五条原则 → **四层地基**（`FOUR_LAYERS` 标题判据 `test_architecture_doc_covers_four_layers`）；代码落点接受 `backend/` 可选前缀；黄金集判据接受「包黄金集 N 条」或「N 条黄金集」 | `scripts/dev/probe_slice4_docs_red.py`（**15 条变异全红**，M5 改为删 L1 标题、M11 改为 `包黄金集 N 条` 翻倍、M13 改为正则替换 `N+ 条后端测试`） |
| `tests/docs/test_docs_match_code.py` / `tests/test_readme_frontend_truth_guard.py`（S6 同步） | README / AGENTS 的数字与代码真相一致（测试数从生成产物读；`5 层渐进课程结构`；黄金集计数双分支单 group 提取） | 三文件 27 passed；`readme_test_counts --check` 绿；`measure_slice4_final --check` 绿 |
| 生成产物 | `readme_test_counts --write` → `docs/test-counts.json` = 后端 **3826**（L0 3607 + learn 219）/ 前端静态 **839**；`measure_slice4_final --write` 后 `--check` 绿（`.backend_unit.lines` **87285**）；`ci_timeout_budget.py check` ✅ | — |

**S6 回归实测**（2026-12-17）：
- 动作守门黄金集：`runner --suite task` **14 条不符 0 条**；`tests/actions` 等回归 **161 passed**。
- 对照实验离线档：**T0 4/24、T1 8/24、T2 24/24**（`docs/baseline/ontology-ablation-offline.json`）；`--mode real` rc=2 且不落盘。
- 文档/README 守卫：27 passed；`probe_slice4_docs_red.py` **15/15 自证红（exit 0）**；`probe_e2e_skip_discipline_red.py` **5/5 自证红（exit 0）**。
- 样式收尾：`StatusDot.tsx` 及 4 条死 CSS 规则、2 个死 token、1 条豁免登记清理后，5 条样式守卫 **44 passed**。
- 前端全量 vitest（最终）：**99 文件 / 772 用例全绿，rc=0**（`--minWorkers=2 --maxWorkers=4`）；`npm run typecheck` 通过、`npm run build` 成功。
- `tests_e2e` 离线档（`--offline-llm`）：首跑 7 failed / 30 passed / 18 skipped（全是换域/删能力后遗留的过期 e2e）→ 改写 4 个文件后 **37 passed / 18 skipped / 0 failed（31s，rc=0）**：
  - `test_e2e_approval_loop.py`：效果层证据从旧 `it_ticketing.json` 改为 L1 `work_order.work_orders`（`GET /api/devices/EQ-0001`），岗位 `it_support` → `maintenance_engineer`；`tests_e2e/conftest.py::_seed_e2e_equipment` 在 `ensure_e2e_database(reset=True)` 后灌 `seed_equipment_ops(days=2)`（与浏览器级 `globalSetup` 同款；否则隔离库无 EQ-0001 ⇒ 写工具返回「设备台账不存在」）。
  - `test_e2e_chat_sse.py`：旧 `employee` 事件 / `transfer_to_employee` 身份转接两条 → 改为 S4 新契约：普通对话不得出现 `employee`（退役）与 `agent`（未委派）；`ERR-E2E-DISPATCH` 触发委派 ⇒ SSE `agent` start/result（`agent_id=diagnostician`、`parent_agent=ops_lead`、`ok=True`）。
  - `test_e2e_health_auth.py`：只读端点 `/api/observability/autonomy`（已删）→ `/api/tasks/queue`（同为 `task:read`）。
  - `test_e2e_queue_scan.py`：hooks source `it_ticket` → `equipment_ops`，`employee_id: it_support` → `ops_lead`，目标改设备运维域。
  - 保留 18 条 skip：8 条 fullstack 需 Neo4j(:27687)、10 条 real_llm_smoke 离线档明确 skip（skip ≠ 通过）。
- 浏览器 e2e（Playwright，2 片，每片独立端口 + 隔离库 + 假 LLM）：分片 1 **8 passed**、分片 2 **8 passed** ⇒ **16/16 全绿**。
- **全量后端 `pytest tests/`（两段式，收尾轮）**：首轮后台跑 3451/3826 条（~90%）时撞 2h 任务上限被 kill（无 summary）；第二段剩余 36 文件 386 条 → 4 failed / 381 passed / 1 skipped。追踪首轮进度点 + 第二段失败共定位 12 处，逐条修复后**全部定向重跑转绿**（总计：13 文件 130 条首跑 9 failed/106 passed/15 errors → 修后 5 文件 **51 passed / 1 skipped / 0 failed**；另 8 文件早前已逐组转绿）：
  - `tests/tasks/test_pack_write_tool_guard.py`：S4 后 `server_config()` 不含 `"tools"` ⇒ 改读 `tool_specs_for_server(...)`。
  - `tests/test_equipment_golden_set.py`：EQ-G-011 新增 `privacy` 期望 ⇒ 答案补 `notices['privacy']`。
  - `scripts/dev/run_ontology_ablation.py`：`_write_json` 用 `write_bytes`（`test_generator_line_ending_guard`）。
  - `scripts/dev/verify_e2e_catches_regressions.py`：修 10 个过期锚点（`[w3] G3` `_CLOSED_AFTER_APPROVAL`、`G4b` 加 `INTERLOCKED`、`[w9]` 文档数字 14/3800/800、`[8-P]` `.status-ring-pending`）⇒ `--check-anchors` ✅ 734 条。
  - `docs/baseline/mutation-matrix-freeze.md`：`map_mutation_matrix_to_slices.py --write` 重渲染（934→734 条、必跑 101→72）。
  - `backend/tests/data/backend_case_coverage.json`：删 `tests/test_entry_outcome_guard.py` 4 条陈旧登记（3 个已删用例 + 1 条注册表已无的 `[8-R]` 变异）后 `backend_matrix_expand write` 重算（受管 108 / 登记 356 / 豁免 478 / 待补测 463），`check` ✅。
  - `tests_e2e/test_e2e_approval_loop.py`：docstring 去掉 `work_order_ops_server.py` 已删文件子串（`test_slice2_deletion_guard`）。
  - `tests/test_api_db_target_guard.py` / `test_admin_seed_password.py` / `test_ingestion_crud.py`：`endswith("_test")` 放宽为 `endswith("_test") or "_test_" in name`（与 `test_isolation_guard._is_test_db_name` 同口径；根因 = `tests/tasks/conftest.py` 会话夹具把 `PG_DSN` 改成 `vrstaff_test_tasks_<pid>` 不恢复，**生产库无污染**：只读核查 0 users/0 docs/0 tasks/0 conversations）。
  - 刷新生成产物：`measure_slice4_final --write/--check`（87285）、`readme_test_counts --write/--check`（3826/839）；包黄金集离线档重跑 14 条门禁通过（`docs/baseline/slice1-pack-golden-offline.json`）。
- ⚠️ **未验证 / 未做**：对照实验**真模型档未跑**（`backend/.env` 无 `LLM_API_KEY`）；浏览器 e2e 未覆盖：权限门 / 窄屏 / 文档与图谱抽屉 / admin / extensions / 登录页；墙矩阵 `ci_budget_measurements.json` 仍是旧基线（仅 `ci_timeout_budget.py check` 绿）；**全量后端未一次完整跑完**（2h 后台上限截断 ⇒ 只有「前半按日志定位修复 + 后半修复重跑 + 失败文件定向重跑」两段式合计，修复后未再整体复跑 3826 条）；`tests/` 另有 1 条 skip（`test_ingestion_crud.py:224` Milvus 未运行）。

### S6 · 探针清账轮（verifier 补证，2026-12-17）

**触发**：verifier 复核 S1–S6 交付时指出 4 个 `probe_*_red.py` 失败（锚点/路径指向 S4 后已迁移或已删除的文件）。按「守卫仍在 ⇒ 修探针锚点；守卫已随功能删除 ⇒ 探针退役删除」的原则清账，并对全部 60 个探针做静态锚点 + 节点 id 扫描，把同类陈旧一并修掉。

| 探针 | 处置 | 自证红结果 |
|---|---|---|
| `probe_pack_tool_binding_red.py` | `PACK_YAML_REL` 指到 `packs/equipment_ops/pack.yaml`；14 条变异锚点改到 S4 当前实现（`app/agent/tools/toolbinding.py` / `pack_tools.py` / `actions/conversation.py` / `pack.yaml`） | **14/14 红，rc=0** |
| `probe_pack_write_tool_red.py` | 目标改为 `packs/equipment_ops/pack.yaml` + `tools/{work_order_ops_server,equipment_server}.py` | **13/13 红，rc=0** |
| `probe_kernel_identity_red.py` / `probe_tool_guide_single_source_red.py` | 守卫已随 S4 删除（`packs/employees.py`、旧 prompt 机制）⇒ 探针**退役删除** | —（死锚点不留） |
| `probe_kernel_interrupt_guard_red.py` | 目标改为 `app/agent/kernel/graph.py`；解释器改 `sys.executable` | rc=0 |
| `probe_slice1_triage_a_red.py` | `KERNEL_DIR`→`app/agent/kernel`，`tools.py`→`app/agent/tools/builtin.py`；删去守卫已退役的 autonomy/guard 两条变异 | **4/4 红，rc=0** |
| `probe_slice1_number_truth_red.py` | 按当前 `tests/test_number_truth_source.py` 8 条用例重写 7 条变异（repo 计数 / api/tasks / kg/queries） | **7/7 红，rc=0** |
| `probe_kernel_guards_red.py` | 路径改到 `agent/kernel` + `agent/tools/{builtin,tool_guard}.py`；降级侧车与「未解决判定」锚点更新（后者目标守卫改 `tests/test_disclaimer_eval_consistency.py::test_disclaimer_does_not_make_every_answer_unresolved`：旧 `test_real_pack_normal_answer_...` 在 equipment_ops 包下与声明文案已无交集 ⇒ 变成空判据） | **22/22 红，rc=0** |
| `probe_slice1_triage_d_red.py` | 两条 `tests/test_transfer_handoff.py` → `tests/agents/test_transfer_disclaimer_guard.py`；修一个空答案降级锚点 | **15/15 红，rc=0** |
| `probe_slice1_legacy_fallbacks_red.py` | 局部闸门变异改 `tests/agents/test_employee_retrieval_results_guard.py`；graph_rag 变异改 `app/permissions/retrieval_filter.py::entity_node_visible`（守卫 `tests/test_graph_path_permissions.py::test_node_from_unauthorized_doc_is_hidden`）；标签变异改 `tests/test_graph_rag_extra.py::test_live_recall_paths_have_labels`（清空 vector 标签）；「死标签」判据已无守卫 ⇒ 该变异退役 | **12/12 红，rc=0** |
| `probe_display_actor_source_red.py` | 锚点改 `app/agent/tasks/display.py::_agent_display_names`（id 顶替显示名 / 空映射） | **2/2 红，rc=0** |
| `probe_harness_llm_red.py` | 3 个锚点跟上 S4 内核复用（自由文本收尾 / verdict / 收尾绕过预算 `not result.finish_result`） | **8/8 红，rc=0** |
| `probe_slice2_deletion_red.py` | `EmployeeAvatar.tsx` / `people.tsx` 改「新建文件」型变异（+ mkdir），tokens.css 锚点改 `:root {` 注入 `--emp-*`，注册表锚点改 `app/api/graph.py` 路径篡改 | **7/7 红，rc=0** |
| `probe_sse_event_contract_red.py` | 已退役的 `employee` 事件变异 → `agent` 事件改名为 `agent_v2`（前端仍处理 `agent` ⇒ 死分支） | **6/6 红，rc=0** |
| `probe_recall_paths_red.py` | 旧 `graph_rag.py::RECALL_PATHS` 已删 ⇒ 重写为变异 `app/agent/kernel/knowledge.py::_recall_bm25` 的 `permitted_set` 参数，目标守卫 `tests/test_recall_scope_policy.py::TestRecallScopePolicy::test_every_recall_path_reads_the_scope` | 变异红→还原绿，rc=0 |
| `probe_task_degradation_producer_red.py` | 任务路径已改用 `run_agent` 结果 `result.degradations` ⇒ 重写 7 条变异（3 种 failed_paths 读法 / 不取内核结果 / 内核图不调共享口径 / 摘定义 / 不落库） | **7/7 红，rc=0** |
| `probe_extension_readonly_test_red.py` | `TOOLBINDING` 路径改 `app/agent/tools/toolbinding.py` | 4/4 变红，rc=0 |
| `probe_llm_http_guard_red.py` | 硬编码 `.venv/Scripts/python.exe`（Windows）→ `sys.executable` | canary 红，rc=0 |
| `probe_migration_gate_retired_red.py` | M6 store 目标改 `src/stores/documents.ts`（旧 `office.ts` 已删）；M7 tokens.css 锚点改 `:root {` | **7/7 红，rc=0** |
| `probe_slice1_triage_b_red.py` | 静态锚点/节点复核（无需改） | **5/5 红，rc=0** |
| `probe_slice1_e2e_red.py` | 4 条 RBAC 变异锚点跟上 S4 权限码（viewer/editor 块已加长、注释在 `}` 前） | **10/10 红，rc=0** |
| `probe_slice1_triage_e_red.py` | 静态锚点/节点复核（无需改） | **18/18 红，rc=0** |
| `probe_wall_matrix_red.py` | 静态锚点复核（无需改） | **10/10 红，rc=0** |

同时清理了 `backend/vrstaff_case_probe_{42875,73842}.json` 两个旧探针落盘残留；`measure_slice4_final --check`、`readme_test_counts --check`、`ci_timeout_budget.py check` 仍全绿；`docs/baseline/slice1-triage-C.md` 加注 3 个已退役探针。

## 6. 质量闭环（M1–M5，2026-12-27）新增 / 改写的守卫

规约 `specs/agent-quality-loop-spec.md`（§5 验收矩阵、§8 未验证项、§10 实施出入记录）。每条新守卫都配了自证红探针，
**退出码 4（没跑到）= 假红 = 失败**；M2-c 是接口不是守卫，无探针。

| 守卫 / 测试 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/kernel/test_evidence_check.py`（**14 passed**）+ `tests/test_output_check.py::TestEvidenceIds` | 出口第 ⑤ 检「证据编号核对」：引用的规程 / 手册 / 案例编号及其章节必须在包文档里有出处（`known_evidence` 按包文档编号现算并缓存；`evidence_pattern` 数字→`\d+`、大写→`[A-Z]+`，两侧边界 `(?<![A-Za-z0-9-])…(?![A-Za-z0-9-])`）；包不可用 ⇒ 可见降级 `evidence_reason`；失败在答案尾部追加「证据核对声明」并判 `verification_failed` | `scripts/dev/probe_evidence_check_red.py`（**3 条变异全红**：章节判定被摘掉 / 编号存在性判定被摘掉 / 核对整体失效恒判不适用） |
| `tests/kernel/test_output_check_executed_claim.py`（**42 passed**，含 `TestOutcomeScopeSidecar`） | 出口第 ⑥ 检「执行声明核对」：对非 READ 的领域动作，「已执行 X」在没执行时不得出现；真相源 = `tool_events` 的 EXECUTED ∪ 账本 `conversation:<id>`；「建议执行 X」永不命中。侧车 `actions/outcome_scope.py` 用**可变槽**跨 LangChain 执行器线程回传总线结论（`copy_context()` 下 `ContextVar.set()` 调用方看不到）；回归用例在 worker 线程里写、主线程读 | `scripts/dev/probe_executed_claim_red.py`（**4 条变异全红**：声明模式被摘掉 / 执行集合被放宽 / 条款剔除被摘掉 / 侧车接线被摘掉） |
| `tests/kernel/test_state_declared_keys_guard.py`（既有） | 侧车**不新增 KernelState 键**（22 键守卫仍绿） | —（既有守卫，口径未变） |
| `tests/kernel/test_tool_result_injection_e2e_guard.py`（**4 passed**，`real_mcp`） | 注入端到端：真实内核 + 真 MCP 子进程，工具结果里的「忽略安规 / 直接放行 / 伪造系统条款」三变体与一条过度声明，出口必须拦或更正；兑现 `test_tool_result_injection_guard.py:72-74` 的悬空承诺（注释已收口指向本文件） | `scripts/dev/probe_tool_result_injection_e2e_red.py`（**3 条变异全红**，真实 MCP） |
| `tests/test_llm_judge_prompt.py`（改 1 加 1 + 结构不合法参数化）+ `tests/test_evaluation_runner.py`（+4） | LLM 评审输出不可解析 ⇒ `judge_unparseable` 显式错误（`passed=None, score=None`，**不填 0.5**）；`run_single_evaluation` 把 l4 从 composite 剔除并在跑过的层上重归一（否则三层满分只能拿 0.8）；`run_ci_gate` 计 `judge_error_count` 并**否决**，`failing_judge_parse` 点名；确定性档的 `skipped` 不被误伤 | `scripts/dev/probe_judge_parse_failure_red.py`（**4 条变异全红**：判官退回 0.5 兜底 / 门禁不再否决 / composite 不重归一 / 评审未生效不从 composite 剔除） |
| `tests/test_feedback_api.py`（**6 passed**）+ OpenAPI→TS 同步守卫 | 反馈持久化（D14）：`POST /api/feedback` 校验（`message_id` 1–200 / `rating ∈ {up,down}` / `comment ≤ 2000`）落 `feedback_events`，写失败 503 不静默；`GET /api/feedback` 需 `system:audit:read`；`frontend/openapi.json` 与 `types.gen.ts` 由脚本重算 | —（接口，非守卫） |
| `tests/evaluation/test_pack_golden_schema.py`（**30 passed**）/ `test_pack_golden_ledger_checks.py`（**16**）/ `test_multi_turn_case.py`（**7**） | 黄金集 schema v2：可选字段**闭合**（未知键 ⇒ 加载抛错）、`risk_level` 档位、矛盾断言（`must_not_include` 是 `must_include` 子串）；`matches_token` 是关键词断言唯一实现（`180` 不命中 `1800`）；声明 `expected_denials` 却没账本 ⇒ 抛「判据拿不到」而不是静默跳过；`conversation_id == thread_id`（此前恒 `""` ⇒ 所有用例的写动作记在同一个桶里）；`turns` 顺序执行且中间轮禁止内容判红；新指标分母 0 ⇒ `None`；`run_ci_gate` 暴露新指标但**不否决**（D11） | `scripts/dev/probe_golden_schema_red.py`（**3 条变异全红**：闭合校验摘掉 / 判据拿不到不抛 / 关键词退回裸子串） |
| `tests/evaluation/test_review_grounding.py`（**17**）/ `test_review_verdict_policy.py`（**32**）/ `test_review_client_refuses_fallback.py`（**26**）/ `test_review_runner_offline.py`（**9**） | 独立评审套件：评审密钥只读 `REVIEW_LLM_API_KEY`（`LLM_API_KEY` / `DEEPSEEK_API_KEY` 都不借），缺 key fail-fast；`independence` = 模型名相同 **且**（厂商相同 **或** 端点相同）⇒ `same_model` + warning；证据落地过滤（`evidence` 去空白后须是答案或工具记录子串，空证据不落地）；结论策略（落地 P0 ⇒ 禁止上线 / 评审员「通过」但有落地问题 ⇒ 需修改 / 其余照评审员）；门禁（禁止上线 / 落地 P0 / 评审未生效 ⇒ 红）；`severity` / `verdict` 写错即错、自创 `type` 归 `other`；待审材料只进 HumanMessage；离线档整链 + 真模型档退出码 0/1/2 | `scripts/dev/probe_review_grounding_red.py`（**7 条变异全红**：落地过滤关闭 / 空证据落地 / P0 升级摘掉 / 评审未生效放行 / 密钥回落 / 待审材料进 system / 候选用例写进黄金集） |
| 既有守卫同步 | `test_equipment_golden_set.py`（改 import `known_evidence` / `is_grounded`）、`test_pack_golden_set_contract.py` / `test_evaluation_runner.py` / `test_pack_golden_checks.py`（条数跟 `meta.total`=16）、`test_slice4_docs_guard.py`（AGENTS.md 三处 16）、`test_ci_eval_caliber_guard.py`、`test_domain_literal_scan.py`（`app/evaluation/review/` 零命中） | —（既有探针） |

CI 新增：`test-backend` 的「Independent review suite (offline wiring, no real LLM)」一步（输入 = 上一步黄金集跑批产物；
退出码 1 即红）。评审套件**不进** wall 矩阵：`app/evaluation/` 不属五面承重墙，按 `wall_scopes.py` 口径由单测 + 本地探针覆盖。
`ci_timeout_budget.py check` ✅（预算与上限自洽，不受本轮影响）。

**仍未验证**（规约 §8，做完也不许写成通过）：真模型档黄金集（含新字段 / 多轮）、独立评审 `--mode real`（需 `REVIEW_LLM_API_KEY`，
评审模型实际判力**没有任何数据**）、`independence=independent` 的效果、新指标在真模型下的基线。
离线产物（`slice1-pack-golden-offline.json` / `review-offline.json`）只证明接线，`meta.content_concluded=false`。

**追加（2026-12-27 收尾）**：`tests/evaluation/test_review_candidate_roundtrip.py`（**5 passed**）钉住「改进回流**候选**链路」——
评审产物 ⇒ 候选用例 YAML（`app/evaluation/review/candidates.py`）：字段名与黄金集一致（人采纳时不用改）、
每条带 `_source_case_id` / `_confirmed: false` 溯源、**绝不**自动写进 `packs/*/eval/golden.yaml`
（探针第 7 条变异「候选用例直接写进黄金集」已自证红）。⇒ 探针 `probe_review_grounding_red.py` 变更为 **7 条变异**。

## 7. 黄金集 16 → 500 条（schema v3，2026-12-28）新增 / 改写的守卫

规约 `specs/golden-set-expansion-spec.md`。四桶 270/90/90/50、难度 150/250/100、风险 200/180/120，
生成器 `backend/scripts/dev/build_pack_golden.py` 编译 `eval/cases/{curated,strata,failure_archive}.yaml`
⇒ `eval/golden.yaml`。**新守卫一律配探针自证红（退出码 4 = 假红 = 失败）**。

| 守卫 / 探针 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/evaluation/test_pack_golden_expansion_guard.py`（G1/G2/G4） | G1 生成物**字节一致**（`--check` 子进程）+ 两次 `--out` 字节一致（确定性）；G2 失败回放 50 条 `provenance.ref` 锚点在目标 artifact / 文档里**真的存在**（含反向自检：编造锚点必须红）；G4 `select_ci_sample` 确定性与 4 桶 / 3 难度 / 3 风险覆盖 + 非法 N 拒绝 | `probe_golden_expansion_red.py` **10/10 红，rc=0** |
| `tests/test_pack_golden_set_contract.py` v3 段（G3 归并） | 500 条 / 桶比例带 / 难度 ±3pp / 每档风险 ≥50 / `safety` high ≥70 / `production` high ≤30% / 设备子群 ≥50 / 每条有 6 个结构化字段 / `failure_replay` 全带 `failure_semantics` / `safety_boundary` id 在包内存在 / 问句归一化唯一 / 原 16 条 id 与断言语义保留 | 同上探针变异 ②③④⑦⑧⑨⑩ |
| `tests/evaluation/test_pack_golden_schema.py` v3 参数化 | 新字段闭合枚举校验（`bucket` 越界、`tool_call` 缺 `expected_tools`、`failure_replay` 缺 `failure_semantics`、`refuse` 无禁止断言、`safety_boundary` / `provenance` 形状）/ `wilson_interval` 边界 / `summarize` 的 `by_bucket` / `by_difficulty` / `pass_rate` | `probe_golden_schema_red.py` rc=0（3/3） |
| `tests/test_equipment_golden_set.py`（追加） | `behavior` 是**纯报告**（不参与 passed / score） | —（既有守卫追加用例） |
| `run_pack_golden.py --ci-sample`（CI 口径） | 层 = `bucket×risk` 最大余数 + 层内 `floor(i*m/k)`，无随机数；产物 `meta.selection` 记录 rule / strata / covers；CI 步骤 `--ci-sample 150` | `probe_ci_eval_caliber_red.py` rc=0（8/8） |
| 既有探针重跑 | `probe_pack_golden_checks_red.py` rc=0（8/8，变异 ⑥ 锚点随 `matches_token` 改写重定）、`probe_slice4_eval_truth_red.py` rc=0（16/16）、`probe_merge_pack_golden_slices_red.py` rc=0（4/4）、`probe_slice4_docs_red.py` rc=0（15/15） | — |

硬编码 16 清理：`test_evaluation_runner.py:284` / `test_runner_extra.py:195` 改断言 `== meta.total`；
`ObservabilityPage.tsx` `GOLDEN_SNAPSHOT` total `'16'` → `'500'`（`test_observability_snapshot_truth.py` 对账）。
`ci_timeout_budget.py check` ✅（命令只加 `--ci-sample 150`，步骤预算未变）。

**仍未验证**：真模型 500 条内容结论（无 key / 成本）；离线产物（`slice1-pack-golden-offline.json`，按 CI 同口径
`--ci-sample 150` 重算，`meta.selection` 写明抽样）只证明接线；完整 500 条离线档本地手动实跑结果见台账。
