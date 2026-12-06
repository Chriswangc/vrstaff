# 切片 1 测试分诊 · 桶 E

> 作业书：`specs/anthropic-alignment-refactor-spec.md`（决策 5/6/9/10/11/38/39/42/48/66/67/68/69/70/71/77/78/79/80/81/82/83）+ `docs/adr/0005..0007`
> 分诊口径：规约决策 70「**守卫随功能同生共死**：删掉的功能连同它的守卫和变异锚点一起删」
> 本桶清单：40 个文件（`tests/` 根 19 · `tests/evaluation/` 3 · `tests/observability/` 5 · `tests/retrieval/` 2 · `tests/tasks/` 3 · `tests/docs/` 1 · 夹具 3）

**结论速览**：删 3 · 改写 22 · 保留不动 15。桶 E 保留文件 **507 passed / 5 xfailed**（0 failed），ruff 全绿，
1 个变异探针（`backend/scripts/dev/probe_slice1_triage_e_red.py`）共 **17 处变异全部实测打红**。

---

## 逐文件结论

| 文件 | 处置 | 理由（不变量去留） |
|---|---|---|
| `tests/test_answer_contract_single_source_guard.py` | **R1 删** | 守的是「旧 4 业务 agent 共享一份答案契约 + 员工 prompt 自拼契约」：`app/agents/answer_prompt.py`（`CITATION_RULE` / `GROUNDING_RULE` / `NO_EVIDENCE_RULE` / `build_answer_prompt` / `context_block` / `context_section`）与 `app/agents/employee_prompt.py` 随旧编排删除。四条不变量（契约逐字不变 / 员工 prompt 带同一份契约 / 契约指向的段落存在 / 兜底话术只有一份 / 5 条路径走同一检索装配）**全部指向已删除的模块** ⇒ 随功能同生共死。⚠️ 其中「同一段工具规则只有一份出处」这条**仍然成立**，但新家是 `app/kernel/prompt.py::TOOL_GUIDE`，且已由桶 C 的 `tests/agents/test_employee_prompt_single_source_guard.py` 守着 ⇒ 不重复守。 |
| `tests/test_decision_client.py` | **R2 改写** | 守的是 **System One 传输层的契约**（半截答案判失败 / 401·403·400·422 不重试 / 429·5xx 重试 / 熔断 / 限流 / fixture 回放 / 存档不含凭证 / 单例可重置）—— 判定层整体搬进教学包后，这段**实现一字未改地继续存在**（`app/learn/l5_typed_judgment/_impl/decision_client.py`）⇒ 只换 import 落点，断言一条不动。`TestConfigContract` 从「产品 `app/config.py` 的判定开关」改指**教学副本** `app/learn/l5_typed_judgment/_impl/config.py`（判定层不在生产路径 ⇒ 产品配置里不该有这些旋钮），并补一条「判定开关**不读环境变量**」（副本不复制产品侧的构造期硬闸 ⇒ 更不能留环境变量后门）。 |
| `tests/test_disclaimer_eval_consistency.py` | **R2 改写** | 「声明文案 ↔ 评估门禁必须同步」仍然成立，真相源从 `app/domain`（Python 画像）换成**领域包**（`pack.safety.notices` / `pack.safety.transfer` / `pack.safety.confidential`）。⭐ T2「声明不得自我触发转人工」从**源码形态检查**升级成**行为断言**：跑一次 `app/kernel/safety.py::apply_compliance`，断言（a）带声明的正常答案**不**判成转人工（转人工关键词只匹配 **question**）、（b）**不**判成「未解决」（未解决关键词只看**加条款之前的上游正文**）、（c）反向自检：答案自己写「联系运维」时**仍**判成未解决（防"根本没人判"）。 |
| `tests/test_fake_llm_conditional_scripts.py` | **R2 改写** | 守的是「假 LLM 的**条件剧本**能按提问分流，且**不改变默认行为**」—— 旧分流靠旧编排的意图节点（`IntentResult` / `ask_troubleshoot`），切片 1 后分流改由**内核的 `ask_user` 工具**承担 ⇒ 判据改指内核的 5 个工具与 `KERNEL_ASK/TRANSFER/GRAPH/DOC_TOKEN` 四个口令：① 普通提问只命中默认的 `knowledge_search`（条件剧本一个都不进候选）；② 带口令的提问**真的被选中**（构造「第二步」形状：`knowledge_search` 已被调过）；③ 口令是 ASCII / ≥8 字符 / 无空格 / 互不相同；④ **无条件默认剧本必须排在所有条件剧本之前**（顺序纪律）。**随功能删除**：旧诊断链路的「文本剧本」（带 `[WAITING_FOR_USER_INPUT]` 的自由文本）—— 新 HITL 是工具调用（tool_call），假 LLM 不再回自由文本。 |
| `tests/test_fake_llm_scripts.py` | **R2 改写** | 守的是「剧本里的工具名必须是**模型可见的真名**」—— 仍然成立，但「可见清单」的构成变了：旧清单 = 4 业务 agent 的 `@tool` + profile 派单工具 + 意图/实体结构化输出工具；新清单 = **内核 5 个内置工具**（从 `app/kernel/tools.py` 抽）+ **MCP 命名空间全名**（`mcp_{server}_{tool}`）+ MCP 裸名。改写后：内核剧本工具名必须等于内核 bind 的真名；**MCP 家族不许写裸名**（写裸名模型永远看不到 ⇒ 静默回落）；MCP 剧本名必须逐字等于装配后的可见全名；带参剧本必须给齐 `submit_reimbursement` 的必填参数（**旧写法按裸名比较 ⇒ 永远不匹配 ⇒ 这条守卫其实一直在空转**，本次修好）。**随功能删除**：「剧本的 `IntentResult` 参数必须与 pydantic 模型逐字段对齐」—— 意图结构化输出这个功能随旧编排没了（内核没有结构化输出节点）。 |
| `tests/test_judgment_bench.py` | **R2 改写** | A/B 基准 harness 的不变量（用例集合法 / 指标口径 / 基线不可伪造 / 三值结论 / 配对 bootstrap / 稳定性统计）全部仍然成立 —— `app/evaluation/judgment_bench.py` 已改指教学包副本 ⇒ 只把 `j_intent` 的 import 落点换到 `app/learn/l5_typed_judgment/_impl/intent.py`，断言一条不动。 |
| `tests/test_judgment_intent_integration.py` | **R1 删** | 整个文件守的是「判定层**在生产路径上怎么接入**」：旧意图节点的 `intent_source` / `intent_confidence` 字段契约、判定分支必须先于 `get_llm()` 返回、段落门控必须排在权限过滤**之后**与重排**之后**、`gate_passages` 在 running loop 里不许 `asyncio.run` 崩掉、`safety.py` 的 4 条规则 + 判定护栏只许写 `safety_checks`、supervisor 的 `bind_tools` 派单不受判定建议影响、`evaluate_l4` 的字段兼容。判定层整体搬进教学包 ⇒ **生产路径上零接入点** ⇒ 这些判据全部无处可守（不是"改指别处"）。 |
| `tests/test_judgment_not_live_guard.py` | **R2 改写** | 守的是「判定层**未上线**这件事必须看得出来、且开不了」—— 仍然成立，落点换成教学包：① `THRESHOLDS_BACKFILLED` 仍是 `False`；② 教学副本的 6 个判定开关**默认全关**、**不读环境变量**、配置是 **frozen**（运行期改不了）；③ ⭐**生产路径零接入点**：扫 `app/`（除 `app/learn/**` 与 `app/evaluation/**`）不得 import 任何判定层模块、不得留 `JUDGMENT_*` 配置字段、不得读 `settings.JUDGMENT_*` —— 这是原守卫「每个接入点必须自报家门」的**升级形态**（正确形态就是零接入点：读代码的人不可能误以为判定层在工作）；④ 横幅文案「判定层未上线」只有一处出处；⑤ `DecisionClient.ask()` 不看总开关（否则「先采数据再回填」死锁）。 |
| `tests/test_judgment_thresholds.py` | **R2 改写** | 「阈值集中层 + 路由不许抄一份数字 + 键名与比较方向一致」全部仍然成立 ⇒ import 落点换到教学包 `_impl/thresholds.py` + `_impl/guardrail.py` / `_impl/rag_gate.py`（断言一条不动）。末条守卫（"safety 的未解决阈值不许硬编码"）的新家是 **`app/kernel/graph.py`**：`app/agents/safety.py` 已删，但「连续 N 轮未解决 → 转人工」这条不变量在核心里还活着 ⇒ 改写成 **AST 级**判据（必须存在 `int(settings.UNRESOLVED_TRANSFER_THRESHOLD)` 这样的赋值，且不得出现裸 `3` 的比较）。⭐ 判据用 AST 而不是字符串搜是**必须的**：`kernel/graph.py` 的注释里也写着那个常量名 ⇒ 字符串搜会把"换成字面量 3"的变异放过（本次首轮探针实测踩到，见下）。 |
| `tests/test_no_real_llm_calls_in_tests_guard.py` | **R2 改写** | 守卫本体（"测试不得真连 LLM"）**仍然成立**，判据三步（LLM 模块索引 / 执行追踪 / 闸门证据）一条不动。改动只在**自检夹具**：旧夹具 import 已删除的 `app.agents.knowledge.KnowledgeAgent` / `app.agents.safety.SafetyComplianceAgent` ⇒ 换成现存类（`app/utils/llm.py::MeteredChatModel` 是 LLM 类、`app/kernel/safety.py::ComplianceResult` 是纯规则类）。另外**清理了 5 条指向已删测试文件的豁免**（`test_highrisk_retrieval_return.py` / `test_output_key_producer_attribution.py` / `test_agent_output_keys.py` / `test_diagnostic_memory_integration.py` / `test_resume_node_whitelist.py`）—— 留着等于给"将来同名的新文件"白送一张免罪牌。 |
| `tests/test_optimization_status_board_guard.py` | **R1 删** | 守的是 `deliverables/engineering-assurance/ai-system-optimization-2026-10-04.md` 那张**旧编排的优化状态看板**与代码对账。P4（四份答案 prompt 副本 → `app/agents/answer_prompt.py`）、P5（员工 prompt 契约 → `app/agents/employee_prompt.py` + `app/domain/employees.py`）、P6（supervisor 派单 prompt 注入防护 → `app/graph/supervisor.py`）、P7（工具循环降级可观测 → `app/agents/employees.py` 的 `_run_tool_loop`）、P8（每轮 4 次串行 LLM → `app/graph/supervisor.py::route_after_intent`）**全部指向已删除的模块**。P1/P2/P9（query 归一化 / source_names / RRF 去重键）仍成立，但它们各自已有专属守卫（`tests/test_query_normalize_gating.py` / `tests/test_source_names_citation.py` / `tests/retrieval/test_rrf_dedup_key_guard.py`）；P3（外部源权限豁免）由本桶的 `tests/test_recall_scope_policy.py` 守着。⇒ 交付物本身随旧架构退役（见「需要产品侧配合的点」）。 |
| `tests/test_permissions_semantics.py` | **R2 改写** | ⭐ **`[]` ≠ `None` 是承重墙，仍然成立** —— 落点整套换了：旧落点 = 4 业务 agent 各自转发 + `app/agents/retrieval_args.py`；新落点 = `app/kernel/knowledge.py::search_documents`（三态语义）+ `app/kernel/tools.py::ToolContext`（构造期闭包注入）+ `app/kernel/state.py::create_kernel_state`（state 恒为 list）+ `app/kernel/graph.py::_tool_context`（注入）。重钉的判据：① `[]` ⇒ 用户文档集合**不被检索**、结果为空；② `None` ⇒ 用户文档照常检索且无 where；③ 白名单 ⇒ where 下推 `$in`；④ 业务层**二次**校验（where 只是优化，越权条目必须被丢掉）；⑤ `document_read` 读深**不许**绕过检索范围；⑥ 范围**不在** `args_schema` 里（模型看不见也填不了）；⑦ 工具转发的必须是**闭包快照**原值；⑧ state 恒为 list；⑨ 空权限**不得**被改写成 None；⑩ 生产路径（`app/kernel` + `app/api`）里把范围交给检索的模块**必须恰好是** `app.kernel.tools`（防"第二个越权通道"）。 |
| `tests/test_profile_endpoint.py` | **R2 改写** | 契约 1（需认证）与 2（形状）仍然成立，但形状变了（决策 79 增加了 `pack` / `transfer` 两块），且「建议词条数 == 有 subagent 承接的意图数」这条**随意图闭集退役** ⇒ 新契约 3 = 建议词条数 == **包声明的 `welcome.suggested_questions` 条数**（前端不维护自己的列表长度，少给一条界面只会"推荐少了一条"而不报错）。新增：`pack` 块与 `transfer` 块必须**逐字**等于包里的声明（热线/工时/受理组不许前端猜）、推荐问题必须互不相同、`key` 必须等于 `label`、欢迎语必须逐字来自包。 |
| `tests/test_promise_honesty.py` | **R2 改写** | T1（员工统计窗口随统计一起下发）**保留不动**（当前全绿）。T2「界面不许许诺做不到的事」仍然成立，但口径升级：旧实现是「后端下发一份**真话**（`sla_text`）」；新实现是「**包没声明就不下发**」⇒ 改写成 `app/api/chat.py::_transfer_payload` 必须带**包声明的**热线与工时、且**必须不带** `sla_text`（包没有响应时限字段 ⇒ 下发就是许诺没人承诺过的话）；旧 `next_steps` 换成包的 `handoff_text`，「不许承诺界面上不存在的入口（新建工单 / 拓展页）」与「文案必须带热线」两条随之改指包。 |
| `tests/test_recall_scope_policy.py` | **R2 改写** | 不变量 1（每个调用点都必须传检索范围）与不变量 2（每条召回路径都必须读 scope 或**显式登记豁免**）**仍然成立**（`app/retrieval/graph_rag.py` 仍在，策略表与 keyword-only 签名都还在）。「工具层 scope 不可被模型看到或覆盖」这一组随旧工具（`app/agents/diagnostic_tools.py` / `app/agents/tools/registry.py`）退役 ⇒ 改指内核：范围不出现在 `args_schema`、模型硬塞 `permitted_doc_ids` **无效**（闭包值胜出）、绑定什么就送什么、零权限绑空集合（不是 None）、**全部**内置工具都不许出现该参数、生产路径（`_tool_context`）永不产出 None 范围。 |
| `tests/test_chat_retrieval_filter.py` | **R2 改写** | T1/T2（`hybrid_retrieve` 的 where 下推 + BM25 二次兜底过滤）与 T4（`compute_permitted_doc_ids` 的密级口径）**全部保留不动**（`app/retrieval/graph_rag.py` 仍在，当前全绿）。T3（「graph state 注入 user context 后被检索接收」）随旧编排退役 ⇒ 改指内核的等价链条：`create_kernel_state` 携带 user context → `_tool_context` 构造闭包上下文 → 工具拿到的**就是同一份**范围（不被改写、不被放大）。 |
| `tests/test_conversation_delete_semantics.py` | **R2 改写** | 五条契约全部仍然成立（收尾落库不复活会话 / 落库判据说真话 / 删除连带清 checkpoint / 非 owner 非 admin ⇒ 404 / `user:read:any` 不许删改别人的会话 / 属主本人不需要权限）。唯一改动：`app/graph/router.py` 已删 ⇒ checkpointer 的新家是 `app/kernel/router.py::get_checkpointer`（`app/api/conversation.py:870` 已改指内核），monkeypatch 目标随之改指。⭐ checkpoint 库路径现在**按包隔离**（`app/packs/storage.py::checkpoint_db_path`）⇒ 原用例里对 `settings.CHECKPOINT_DB_PATH` 的 monkeypatch 已是死代码，删掉（判据本来就在" saver 真的建在临时路径上"）。 |
| `tests/test_tool_registry.py` | **R2 改写** | 旧 `app/agents/tools/registry.py`（诊断 8 件套 + `search_knowledge_tool` + MCP 合并去重）随旧编排删除 ⇒ **registry 部分随功能退役**；工具注册中心的**新家**是 `app/kernel/tools.py::build_builtin_tools` ⇒ 改写成内核版：内置工具名齐全（`knowledge_search` / `document_read` / `ask_user` / `transfer_to_human`）、`graph_query` 只在包声明图谱时绑、无人值守不绑 `ask_user`、内核工具名**不许**与 `mcp_` 命名空间撞车。旧 `search_knowledge_tool` 的三条行为契约（格式化 / 空结果标记 / 异常降级）落到内核的 `knowledge_search`（`app/kernel/knowledge.py::format_entries`），并**新增一条**「检索路径全挂 ≠ 知识库未命中」（故障不许被说成"没有资料"）。**MCP 适配部分一条不动**（`app/retrieval/mcp_client.py` 仍在，ActionBus 闸门契约仍然成立，切片 2/3 恢复员工工具循环时直接复用）。 |
| `tests/test_tool_result_injection_guard.py` | **R3 保留** | 已指向 `app/kernel/tool_guard.py`，当前全绿。 |
| `tests/docs/test_docs_match_code.py` | **R2 改写** | 「文档里写的数字必须与**代码里的事实**一致」仍然成立 —— 事实来源整套换：节点数 = **内核图**（`app/kernel/router.py`，3 个节点）；召回路数 = `RECALL_PATHS`（3 路，WeKnora 与扩展源路已下线）；名册 = **领域包**（`app/packs/employees.py`）。**随功能退役**：① 「意图数」对账（内核没有意图分类节点 ⇒ 没有闭集这个事实源）；② 「多跳套件」两条（规约决策 83 退役该套件）；③ AGENTS.md 里三处「岗位数 / 岗位清单 / 员工节点名」锚点（随 `app/domain/` 与旧员工分支删除，名册完整性由 `tests/domain/test_employee_roster.py` 守）。⭐ 文档侧数字**尚未刷新** ⇒ 两条对账用 `xfail(strict=True)` 显式挂起（理由写在用例上），文档刷新后它们会 XPASS ⇒ strict=True 会变红提醒摘标记。 |
| `tests/test_docs_interview_numbers_guard.py` | **R2 改写** | 「面试手册里的数字不许吹大 / 不许过期」仍然成立。节点数的事实来源从旧编排图换成**内核图**（`app/kernel/router.py`）⇒ 文档里「图(20 节点)」与「20 节点图 流水线」与代码事实（3）不符 ⇒ 该条用 `xfail(strict=True)` 显式挂起（文档待刷新）。黄金集条数 / 后端测试条数 / 前端测试条数三条**保留不动**（当前全绿）。 |
| `tests/evaluation/test_disclaimer_pack_consistency.py` | **R3 保留** | 已是包驱动的 L1 判据，当前全绿。 |
| `tests/evaluation/test_kernel_eval_path.py` | **R3 保留** | 当前全绿。 |
| `tests/evaluation/test_no_legacy_dependency.py` | **R3 保留** | 当前全绿。 |
| `tests/observability/test_citation_metrics_guard.py` | **R3 保留** | 当前全绿。 |
| `tests/observability/test_degradation_pairing_guard.py` | **R3 保留** | 当前全绿。 |
| `tests/observability/test_llm_cost_contract.py` | **R3 保留** | 当前全绿。 |
| `tests/observability/test_tool_span_metering.py` | **R2 改写** | 埋点六条不变量**全部仍然成立**（一次动作一条 span / 不落业务正文 / 风险档落库 / 耗时是执行器耗时 / 预算判定可复核 / 单一写入点）。改动三处：① 「前缀必须与预算内核对得上」—— 预算内核（`app/agents/diagnostic_budget.py`）已删 ⇒ 改成「前缀与**判定函数**对得上」并用**行为**验（造一条带前缀的线程 ⇒ 必须被 `in_budget_worker()` 认出来）；② 「两条 ReAct 路径都经 ActionBus」—— 两条路径已删 ⇒ 收敛成「MCP 工具经 ActionBus」（现在有副作用的工具只有 MCP 一类）；③ **随功能退役**：研究员路径的「预算工作线程里落 span」端到端用例（预算线程的**生产侧**已删 ⇒ 无处可守；其纯函数部分仍由 `TestBudgetVerdict` 守着）。 |
| `tests/observability/test_trace_run_attribution.py` | **R3 保留** | 当前全绿。 |
| `tests/observability/test_traces_recent_run_list.py` | **R3 保留** | 当前全绿。 |
| `tests/retrieval/test_context_budget.py` | **R2 改写** | C1（截断不改号）/ C3（确定性截断）/ C4（至少一条 Inline）/ C5（Spill 形态）/ C6（逃生舱）**全部保留不动**。C2「citation 自洽」—— 旧读侧 `app/agents/citation.py` 已删 ⇒ 读侧换成**当前架构唯一的引用解析口** `app/kernel/knowledge.py::extract_citations`，判据不变（写侧渲染出的 `[n]` 必须被读侧原样解析回来；答案引用被折叠条目的编号时不得误报"引用不存在"）。 |
| `tests/retrieval/test_context_index_numbering_guard.py` | **R2 改写** | 「引用编号契约只有一份真相源」仍然成立：① `numbered_entries` 的跳号纪律（编号按原始位置、空 content 占号但不渲染）保留；② `graph_rag._build_context_text` 必须**委托**给 `context_index`（不是抄一份）保留；③ 写侧 ↔ 读侧的**闭合回路**改指内核：`app/kernel/knowledge.py::format_entries`（写）↔ `extract_citations`（读），并补「引用了不存在的编号必须**如实记下**（`known=False`）而不是静默丢掉」。 |
| `tests/tasks/test_action_family_guard.py` | **R3 保留** | 当前全绿。 |
| `tests/tasks/test_degraded_task_visibility.py` | **R2 改写** | N-D1~N-D5 全部仍然成立（降级明细落 `result_json` / 列表行能读到 / 无降级不许落键 / 审批往返后不丢 / repo 的 merge 语义）⇒ **只改替身形状**：旧图返回 `{"agent_outputs": {"final": ...}}`，内核返回 `{"messages": [AIMessage(...)]}`（`app/tasks/runner.py:318-322` 取 `final["messages"][-1].content`）⇒ 4 处替身换成内核形状。 |
| `tests/tasks/test_runner.py` | **R2 改写** | N1~N5 全部仍然成立（状态链推进 / 审批往返收敛 / 图崩 ⇒ FAILED / 终态幂等 / finalize 收敛）⇒ **只改替身形状**（同上，3 处）。 |
| `tests/test_observability.py` | **R3 保留** | 当前全绿。 |
| `tests/test_trace_dispatch_visibility_guard.py` | **R3 保留** | 当前全绿。 |
| `tests/_hermetic.py` | **R3 保留** | 理由已由主会话改对，当前全绿。 |
| `tests/_llm_http_guard.py` | **R3 保留** | 当前全绿。 |
| `tests/conftest_mine_real.py` | **R3 保留** | 当前全绿。 |

---

## 移植守卫的变异锚点

变异方式统一为「**临时改坏产品行为 → 跑守卫 → 统计红因 → 立刻还原**」，
脚本：`backend/scripts/dev/probe_slice1_triage_e_red.py`（**新增**，17 处变异；支持 `--isolated`
隔离副本模式 ⇒ 工作树一个字节都不动；支持 `--only 0,1,2` 单条复测）。

| 守卫 | 变异点（产品文件） | 期望红因 | 实测 |
|---|---|---|---|
| `tests/test_permissions_semantics.py` | `app/kernel/knowledge.py`：`set(permitted_doc_ids) if permitted_doc_ids is not None else None` → `... if permitted_doc_ids else None` | 零权限用户的 `[]` 被改写成 `None`（= 不过滤）⇒ 用户文档集合被检索、结果非空 | ✅ **1 failed, 10 passed** · `test_empty_permitted_list_searches_no_user_documents_at_all` |
| 同上 | `app/kernel/knowledge.py`：`_permitted` 的 `return owner in permitted_set` → `return True` | 业务层二次校验被摘掉 ⇒ 越权条目不再被丢掉 | ✅ **1 failed, 10 passed** · `test_unauthorised_chunk_is_dropped_even_if_the_store_returns_it` |
| 同上 | `app/kernel/tools.py`：`_knowledge_search` 的 `permitted_doc_ids=ctx.permitted_doc_ids` → `None` | 工具闭包丢掉范围 ⇒ 转发给检索层的是 `None` | ✅ **1 failed, 10 passed** · `test_tool_forwards_the_context_scope_unchanged` |
| 同上 | `app/kernel/graph.py`：`_tool_context` 的 `tuple(state.get("permitted_doc_ids") or [])` → `(state.get(...) or None)` | 空权限被改写成 None（fail-open） | ✅ **1 failed, 10 passed** · `test_tool_context_never_coerces_empty_scope_to_none` |
| 同上 | `app/kernel/state.py`：`list(permitted_doc_ids) if ... is not None else []` → `else None` | state 里的范围变成 None | ✅ **1 failed, 10 passed** · `test_kernel_state_always_holds_a_list` |
| `tests/test_disclaimer_eval_consistency.py` | `app/kernel/safety.py`：`any(kw in question for kw in transfer.keywords)` → `any(kw in text ...)` | 声明里的「联系运维」自我触发转人工 | ✅ **1 failed, 6 passed** · `test_disclaimer_does_not_self_trigger_transfer` |
| 同上 | `app/kernel/safety.py`：`any(kw in body for kw in transfer.unresolved_keywords)` → `any(kw in text ...)` | 每条正常答案都被记成「未解决」 | ✅ **1 failed, 6 passed** · `test_disclaimer_does_not_make_every_answer_unresolved` |
| `tests/test_judgment_thresholds.py` | `app/kernel/graph.py`：`threshold = int(settings.UNRESOLVED_TRANSFER_THRESHOLD)` → `threshold = 3` | 阈值不走 config ⇒ AST 判据抓不到赋值来源 | ✅ **1 failed, 9 passed** · `test_unresolved_threshold_reads_config_not_hardcoded` |
| `tests/test_promise_honesty.py` | `app/api/chat.py`：`_transfer_payload` 加回 `"sla_text": "4 小时内响应"` | 包没声明时限却下发了 ⇒ 界面许诺没人承诺过的话 | ✅ **1 failed, 11 passed** · `test_t2_transfer_payload_does_not_invent_an_sla` |
| `tests/test_profile_endpoint.py` | `app/api/profile.py`：`"hotline": transfer.hotline` → `"hotline": "9999"` | 资料端点的热线与包声明漂移 ⇒ 两份真相源 | ✅ **1 failed, 8 passed** · `test_transfer_block_matches_the_pack` |
| `tests/test_judgment_not_live_guard.py` | `app/learn/l5_typed_judgment/_impl/config.py`：`JUDGMENT_ENABLED: bool = False` → `True` | 占位阈值可以直接跑起来（且环境变量后门被打开） | ✅ **8 failed, 125 passed** · `test_environment_cannot_open_the_switch[JUDGMENT_JUDGE_ENABLED]` / `[JUDGMENT_TOOL_DISPATCH_ENABLED]` / `test_impl_config_documents_the_hard_gate` |
| 同上 | `app/learn/l5_typed_judgment/_impl/thresholds.py`：`THRESHOLDS_BACKFILLED: bool = False` → `True` | 「未上线」的口径整个失真 | ✅ **1 failed, 132 passed** · `test_placeholder_flag_is_false` |
| `tests/test_decision_client.py` | `app/learn/l5_typed_judgment/_impl/decision_client.py`：答案覆盖校验 `if missing:` → `if False:` | 半截答案被当成功 ⇒ 判定结果不可信 | ✅ **1 failed, 29 passed** · `test_answers_coverage_enforced` |
| `tests/test_tool_registry.py` | `app/kernel/knowledge.py`：`format_entries` 去掉 `[n]` 编号 | 工具输出不带编号 ⇒ 模型引用不到来源 | ✅ **1 failed, 14 passed** · `test_knowledge_search_formats_entries_with_citation_numbers` |
| `tests/retrieval/test_context_index_numbering_guard.py` | `app/kernel/knowledge.py`：`extract_citations` 的 `"known": entry is not None` → `"known": True` | 未知编号被标成已知 ⇒ 溯源面板说谎 | ✅ **2 failed, 10 passed** · `test_unknown_citation_number_is_reported_not_dropped` / `test_citation_extraction_tolerates_missing_retrieval` |
| `tests/test_conversation_delete_semantics.py` | `app/api/conversation.py`：`await saver.adelete_thread(conversation_id)` → `pass` | 删除会话不清 checkpoint ⇒ 挂起态残留 + 正文仍在库里 | ✅ **2 failed, 9 passed** · `test_delete_conversation_clears_checkpoint` / `test_user_manage_permission_may_delete_and_rename_a_foreign_conversation` |
| `tests/observability/test_tool_span_metering.py` | `app/kernel/tools.py`：加一处 `from app.observability.tool_span import ...` | 埋点写到第二处 ⇒ 两份实现迟早漂 | ✅ **1 failed, 23 passed** · `test_only_the_action_bus_writes_tool_spans` |

**探针脚本**（新增）：

- `backend/scripts/dev/probe_slice1_triage_e_red.py`（17 变异 · 支持 `--isolated` / `--only`）

⚠️ 首轮探针暴露了两个**判据太弱**的问题，都已修正（这就是"守卫必须能红"的意义）：

1. 「未解决阈值不许硬编码」原先用**字符串搜** `settings.UNRESOLVED_TRANSFER_THRESHOLD` ⇒
   `kernel/graph.py` 的**注释里**也写着这个常量名 ⇒ 把比较换成字面量 3 的变异**照样绿**
   ⇒ 改成 **AST 级**判据（必须存在 `int(settings.UNRESOLVED_TRANSFER_THRESHOLD)` 这样的赋值）。
2. 「资料端点的热线不许写死」原先变异写成 `"6000"` ⇒ 恰好等于包里声明的值 ⇒ 测试照绿
   ⇒ 变异值改成 `"9999"`。

---

## 随守卫一起删除的变异锚点

| 原守卫 / 变异锚点 | 为什么随功能一起没了 |
|---|---|
| `tests/test_answer_contract_single_source_guard.py`（答案契约单一真相源 · 4 业务 agent 共享 `answer_prompt`） | `app/agents/answer_prompt.py` + `app/agents/employee_prompt.py` 随旧编排删除。「同一段工具规则只有一份出处」由桶 C 的 `tests/agents/test_employee_prompt_single_source_guard.py` 改指 `app/kernel/prompt.py::TOOL_GUIDE` 继续守。 |
| `tests/test_judgment_intent_integration.py`（判定层在生产路径上的 4 个接入点） | 判定层整体搬进教学包 ⇒ 生产路径零接入点。「判定层不在生产路径」改由 `tests/test_judgment_not_live_guard.py` 的「生产路径零接入点」组继续守。 |
| `tests/test_optimization_status_board_guard.py`（旧编排优化看板 P1~P9 对账） | 看板与其代码锚点（旧 4 agent / supervisor / 员工分支）同属旧架构。P1/P2/P9 已有专属守卫，P3 由 `tests/test_recall_scope_policy.py` 守。 |
| `tests/test_fake_llm_scripts.py::test_intent_script_matches_pydantic_schema`（`IntentResult` 参数与 pydantic 逐字段对齐） | 意图结构化输出这个功能随旧编排没了（内核没有结构化输出节点）。 |
| `tests/test_fake_llm_conditional_scripts.py::TestDiagnosticScript`（诊断文本剧本命中 `[WAITING_FOR_USER_INPUT]`） | 诊断链路随旧编排删除；新的 HITL 是内核的 `ask_user` **工具**（tool_call，不是自由文本）。 |
| `tests/test_tool_registry.py`（registry 合并 / builtin 优先 / `search_knowledge_tool` 三条） | `app/agents/tools/registry.py` 随旧编排删除 ⇒ 工具注册中心改由 `app/kernel/tools.py::build_builtin_tools` 承担（已改写）。 |
| `tests/observability/test_tool_span_metering.py::test_researcher_path_budgeted_tool_writes_a_tool_span` | 预算工作线程的**生产侧**（`app/agents/diagnostic_budget.py`）随旧编排删除 ⇒ 端到端无处可守；其纯函数部分仍由 `TestBudgetVerdict` 守。 |
| `tests/docs/test_docs_match_code.py::test_intent_count` / `test_multihop_set_file_parses` / `test_roster_headcount_in_directory_tree` / `test_registry_headcount` / `test_dispatch_branch_lists_every_employee` / `test_every_employee_node_named_in_docs_exists` | 意图闭集退役（规约决策 83 的多跳套件一并退役）；AGENTS.md 的岗位数 / 岗位清单 / 员工节点名锚点随 `app/domain/` 与旧员工分支删除（名册完整性由 `tests/domain/test_employee_roster.py` 守）。 |

---

## 需要产品侧配合的点（我没有权限改的）

1. ⭐ **文档数字刷新**（阻塞 3 条 `xfail(strict=True)` 的守卫转绿）：
   - `design/architecture.md:33/154`「20 个节点图」/「20 个节点图 通过 LangGraph 编排」
   - `design/architecture.md:173/267`「五路混合检索：向量+BM25+WeKnora+图谱+扩展源」
   - `docs/learning/glossary.md:82`「**20 节点图 流水线**」/ `:83`「**五路混合检索**」
   - `docs/interview/README.md:149`「图(20 节点)」
   - `AGENTS.md:234`「6 意图分类」（内核**没有**意图分类 ⇒ 这句必须删或改写）
   - `AGENTS.md:237`「数字员工分支 … 七员工 … 从 `domain/employees.py` 注册表派生」（旧员工分支已退役）
   - `AGENTS.md:1140/1144/1148` 与 `LEARN.md:24/30`「20 节点图」—— ⚠️ 这两处讲的是 **L0 工业基线**
     （重构前的旧系统，保留作教学对照）⇒ **属于历史事实，不该改成 3**；本桶的守卫已把它们**排除**在对账范围外，
     但主会话若决定把基线也改成"内核 3 节点"，需同步确认 `LEARN.md` 的 L0 课程描述。
   - 刷新后请**摘掉** 3 处 `xfail(strict=True)` 标记（`tests/docs/test_docs_match_code.py` 2 处 +
     `tests/test_docs_interview_numbers_guard.py` 1 处）—— strict=True 会让 XPASS 变红提醒你。

2. ⭐ **假 LLM 残留旧编排剧本**（`backend/scripts/dev/fake_llm_server.py`，不在本桶可改范围）：
   `IntentResult` / `ask_knowledge` / `ask_troubleshoot` 三条剧本的工具名**已无模型来源** ⇒ 永远命中不了，
   而留着它们会让人以为"旧编排还有剧本兜底"。清掉后请摘掉
   `tests/test_fake_llm_scripts.py` 里两处 `xfail(strict=False)`（`test_every_script_tool_name_exists` /
   `test_legacy_orchestration_scripts_are_absent`）。
   ⚠️ MCP 家族的剧本（`mcp_finance_server_*`）**不要删** —— 切片 2/3 恢复员工工具循环时要用。

3. **优化看板的归宿**：`deliverables/engineering-assurance/ai-system-optimization-2026-10-04.md`
   这张旧编排的看板随架构退役。请主会话决定：归档（连带删掉本桶已删的对账守卫的说明），
   还是按新架构重写一张（P1~P9 的条目含义已经变了）。

4. **跨桶连带**：本桶改写后，`tests/test_no_real_llm_calls_in_tests_guard.py` 的
   「LLM 模块索引」变了（`app/agents/**` 已删 ⇒ 索引里不再有旧 agent 类）。
   若其它桶的测试文件里还有"执行旧 agent 类"的写法（例如 `from app.agents...`），
   本守卫现在**抓不到**它们（它们连 import 都失败了）⇒ 那些文件应随旧编排删除或改写。

5. **切片 2/3 才能补的不变量**（本桶主动**不**守，等功能回来再补）：
   - 岗位间转交（`transfer_to_employee` 工具 / 身份档）—— 名册与转交目标的成环校验由包加载器守（桶 C 已改指）。
   - 任务 harness 与员工工具循环里的 MCP 动作链 —— 本桶保留了 `app/retrieval/mcp_client.py` 的
     ActionBus 闸门契约（无上下文拒绝 / 未声明风险等审批 / 失败记 FAILED），切片 3 直接复用。
   - `app/tasks/handoff.py`（转交跳数上限 / 防环）—— 随旧编排删除。

---

## 自检记录

| 项 | 结果 |
|---|---|
| 桶 E 测试 | `pytest <桶E 37 个现存文件> -q --no-header -p no:cacheprovider` ⇒ **507 passed, 5 xfailed, 0 failed**（约 114s） |
| 5 个 xfail 的去向 | 2 处 = 假 LLM 旧剧本（`strict=False`，等主会话清 `fake_llm_server.py`）；3 处 = 文档数字待刷新（`strict=True`，等主会话刷文档后摘标记） |
| ruff | `ruff check <桶E 37 个现存文件 + 1 个探针脚本>` ⇒ **All checks passed** |
| 变异自证 | `probe_slice1_triage_e_red.py --isolated` ⇒ **17 处变异全部实测打红**（见上表「实测」列，含打红的用例名）。⏱️ 跑了两轮：**第 1 轮** 17 处里 15 处打红、2 处**未打红**（判据太弱，已修，见下）⇒ 修完后**第 2 轮** 17 处全红（退出码 0）；其中第 1~3 处的输出缓冲被后台任务截断，另用 `--only 0,1,2` 单独复测确认 **3/3 打红**。 |
| 工作树污染 | 探针以 `--isolated` 运行（副本里变异）⇒ **工作树一个字节都没动**（`git status` 里桶 E 的产品文件无新增改动） |
