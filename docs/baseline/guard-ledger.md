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
| 3 | 状态机与审批 | `tests/tasks/test_approval_api.py` | 403 不改审批状态 |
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
| — | 办公室降级 | `tests/test_office_endpoint.py` | 降级 ⇒ `work_state="unknown"`，不得是 `idle` |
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

## 3. 切片 0 新增的守卫（红 → 切片 1 转绿）

| 守卫 | 状态 | 切片 1 的转绿条件 |
|---|---|---|
| `tests/test_graph_node_budget.py` | xfail(strict) | 业务节点 ≤ 3 |
| `tests/test_llm_call_budget.py` | xfail(strict) + 2 条台账守卫（绿） | 请求路径只剩内核两个调用模块 |
| `tests/test_domain_literal_scan.py` | xfail(strict) + 2 条台账守卫（绿） | 切片 1 负责的文件里零包字面量 |
| `tests/test_tool_result_injection_guard.py` | xfail(strict) | 出现 `app/agents/tool_guard.py` 注入检查 |
| `tests/test_pack_switch_isolation.py` | xfail(strict) | 出现 `app/packs/loader.py` + 按包存储 |
| `tests/test_pack_validation_and_redaction_selfcheck.py` | xfail(strict) ×2 | 包校验字段级报错 + 脱敏自检 |
| `tests/test_config_security.py` T7–T10 | T7/T8/T9 绿、T10 xfail(strict) | T10 随 WeKnora 删除转绿 |

**红因证据**：`python backend/scripts/dev/probe_slice0_red_guards.py`（打印每条红守卫的现状值）。
