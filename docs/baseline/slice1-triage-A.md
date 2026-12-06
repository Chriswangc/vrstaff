# 切片 1 测试分诊 · 桶 A

> 作业书：`slice1_triage_brief.md` ｜ 桶清单：`slice1_triage_A.txt`（15 个文件）
> 分支：`refactor/slice1-kernel` ｜ 日期：2026-12-06
> 口径：**按用例粒度**判断（沿用仓库先例 `68507e0`「守卫随功能下线」）——
> 判据是「这条不变量在新架构里还有没有承重墙」，不是「文件在不在」。

---

## 逐文件结论

| 文件 | 处置 | 理由（不变量去留） |
|---|---|---|
| `tests/agents/test_diagnostic_budget_guard.py` | **R1 删** | 守的是诊断 ReAct 链的三道预算闸（轮数 N / 单轮 T / 总预算）+ 预算耗尽时的终态文案 + 预算壳继承计量壳。诊断链随切片 1 删除 ⇒ **被测对象整体没了**。内核的对应物是 `AGENT_MAX_TOOL_STEPS` 工具步数预算，其「触顶 → 不再绑工具 + 提示立即作答」已由 `tests/kernel/test_kernel_tool_loop.py` 覆盖。附带的「前端等待窗口 180s」断言依赖前端 e2e 常量，与本仓守卫无承重墙关系。 |
| `tests/agents/test_diagnostic_memory_write_failure.py` | **R1 删** | 守的是 `app/agents/diagnostic_memory.store_diagnosis_to_memory` 的「id 只在真的写入成功时非空」+ 四字段返回结构 + 失败不抛。诊断记忆随诊断链删除 ⇒ 被测函数没了。新架构的 `app/memory/org_facts.py` 是**任务域事实记忆**（只从 DONE 任务沉淀），语义与写入契约都不同，不是同一个不变量 ⇒ 不移植。 |
| `tests/agents/test_diagnostic_tool_error_distinguishable.py` | **R2 改写** | 「**失败 ≠ 没找到**」这条仍然成立，而且是内核里更承重的一条（假否定 ⇒ 模型说「资料里没有」⇒ 用户照着排查走进死胡同）。落点从 `app/agents/diagnostic_tools.py` 迁到 `app/kernel/tools.py` + `app/kernel/knowledge.py`。详见「移植守卫的变异锚点」第 1 组。 |
| `tests/agents/test_diagnostic_tool_scope_binding.py` | **R2 改写** | 守的是**检索范围 = 权限边界**这条承重墙，仍然成立。落点迁到 `app/kernel/knowledge.py`（判定）+ `app/kernel/state.py`（范围来源）。原文件里「能被 LangGraph `ToolNode` 接受」那条随旧编排删除（内核自己写 `tools` 节点，不再用 `ToolNode`）⇒ 该条随功能删除，不是被弱化。详见第 2 组。 |
| `tests/agents/test_speculative.py` | **R1 删** | 投机执行机制**已退役**（`app/api/autonomy.py` 明确写「机制已退役（随旧编排删除）」，`app/actions/bus.py` 里的投机 READ 闸整段也被删）。判据纯函数、建任务生命周期、ActionBus READ 闸、chat.py 挂钩位置 —— 全部指向已不存在的机制。 |
| `tests/domain/test_diagnostic_profile_not_empty.py` | **R1 删** | 守的是 Python 领域画像 `DiagnosticSpec` 的字段集合精确相等 + 无默认值 + 加载期校验。`app/domain/**` 整目录随切片 1 删除 ⇒ 被测类型没了。新架构用 `app/packs/schema.json`（`additionalProperties:false`）在**结构层**杜绝僵尸字段，是另一套机制 ⇒ 不移植。 |
| `tests/tasks/test_patrol_speculative_chain_guard.py` | **R1 删** | C1/C2 依赖已删的 `app.agents.speculative`；C3（「巡检没跑 ⇒ 快照明确报『巡检没在跑』」）**已由 `tests/tasks/test_superagent_patrol_observability_guard.py::test_patrol_snapshot_reports_blocker_when_switch_on_but_not_running` 覆盖**；C4（「四个 super_agent 开关默认全关」）**已由 `tests/tasks/test_settings_store.py::test_read_on_fresh_db_returns_defaults` 逐字覆盖**（四个键全 False）；「`TASK_SCHEDULER_ENABLED` 默认 False」**已由 `tests/observability/test_trace_retention_guard.py` 覆盖**。⇒ 无孤儿不变量。 |
| `tests/tasks/test_speculative_delivery_observability_guard.py` | **R2 改写** | S2/S3/S5 守的是**已退役机制**的判据计数与建任务 ⇒ 随机制删除。但 S1/S4 守的那条**纪律**仍在且更重要：「**未知 / 不存在**必须说成 `None`，不得说成 `0` 或 `False`」。在新前提下它从「一次都没判过」变成「机制压根不存在」。落点：`app/api/autonomy.py::_speculative_tasks` 的退役口径。详见第 3 组。 |
| `tests/tasks/test_speculative_read_policy_guard.py` | **R1 删** | 守的是投机只读预跑的**可用性事实表**（it_support 名下 READ 档 server 数 = 0）+ 投机 READ 闸联动。投机机制已退役 ⇒ 事实表与闸门都没了。文件里唯一跨机制存活的一条「缺 risk 声明的 server 按最严档算（不得静默当 READ）」**已由 `tests/actions/test_risk_gate.py` 覆盖**（缺省 DESTRUCTIVE）。 |
| `tests/test_diagnostic.py` | **R1 删** | `DiagnosticAgent` 的类级单测（run 入口、轮数上限、WAITING 标记、conclude/give_up、记忆入库）。诊断 Agent 随切片 1 删除。 |
| `tests/test_diagnostic_agent.py` | **R1 删** | 同上（ReAct seam 版 `DiagnosticAgent` 单测）。 |
| `tests/test_diagnostic_memory_integration.py` | **R1 删** | 诊断记忆入库↔检索端到端。诊断记忆随诊断链删除。其中「scope 必须从 state 一路传到诊断 agent，`[]` 不得变 None」一条**已由本桶的 R2 文件（`test_diagnostic_tool_scope_binding.py`）在新落点覆盖** ⇒ 无孤儿。 |
| `tests/test_diagnostic_prompt.py` | **R1 删** | 诊断系统提示词的结构断言（8 个工具说明、L1-L4 模板、5 条黄金样本、代码仓库清单）。`app/agents/diagnostic_prompt.py` 随切片 1 删除；新架构的提示词由 `app/kernel/prompt.py` + 包声明驱动，无仓库清单/样本集概念。 |
| `tests/test_diagnostic_tools.py` | **R1 删** | 8 个诊断 `@tool` 的定义级单测。其中「`repo_path` 不得由 LLM 指定（任意文件读）」的威胁模型**不适用于新架构**（内核工具只有 `knowledge_search` / `document_read` / `graph_query` / `ask_user` / `transfer_to_human`，没有代码仓库文件读）。 |
| `tests/test_entity_linker_degradation.py` | **R1 删** | 实体链接器随切片 1 删除（`app/retrieval/entity_linker.py`）。其中「静默降级必须可观测」这条通用纪律在新架构由 `app/kernel/knowledge.py` 的 `failed_paths` + `[降级]` 标记承载 ⇒ **已在 R2 第 1 组里重新钉住**。 |

**小计：R1 删 12 个 ／ R2 改写 3 个 ／ R3 保留不动 0 个。**

---

## 移植守卫的变异锚点

探针脚本：`backend/scripts/dev/probe_slice1_triage_a_red.py`
（每个锚点 = 临时改坏产品行为 → 跑该守卫 → 必须变红 → **立刻还原**）

### 第 1 组：工具失败必须与「没找到」可区分
守卫：`tests/agents/test_diagnostic_tool_error_distinguishable.py`

| 守卫 | 变异点 | 期望红因 | 实测 |
|---|---|---|---|
| `TestKnowledgeSearchFailureIsDistinguishable::test_failure_returns_error_text_and_does_not_raise` 等 | `app/kernel/tools.py:109`：检索失败返回 `[KB_EMPTY] 知识库未命中相关内容`（原文 `[检索错误] ...`） | 失败被伪装成「没命中」⇒ 断言「失败输出必须以 `[检索错误]` 开头」不成立 | ✅ **实测红**（见下方实测摘要 ①） |
| `TestDegradedPathIsVisible::test_failed_path_is_reported_in_the_result_text` | `app/kernel/knowledge.py:465`：`if result.failed_paths:` → `if False and result.failed_paths:` | 召回路挂掉不再提示 `[降级]` ⇒ 断言「降级必须出现在结果文本里」不成立 | ✅ **实测红**（实测摘要 ②） |
| `TestDegradedPathIsVisible::test_all_paths_failed_must_not_look_like_a_clean_miss` | —— | —— | ⛔ **xfail(strict=True)**：这是**已登记的产品缺口**（不是守卫失效）。`format_entries` 在无条目时提前返回 `[KB_EMPTY]`，吞掉 `failed_paths` ⇒ 检索全挂被说成「知识库没命中」。产品修好后本用例会 XPASS(strict) ⇒ 红 ⇒ 提醒摘掉标记。 |

### 第 2 组：检索范围是权限边界
守卫：`tests/agents/test_diagnostic_tool_scope_binding.py`

| 守卫 | 变异点 | 期望红因 | 实测 |
|---|---|---|---|
| `TestPermittedDecision::test_zero_permission_rejects_user_documents` 等 | `app/kernel/knowledge.py:146`：`if permitted_set is None:` → `if permitted_set is None or not permitted_set:` | 零权限（`[]`）被当成「不过滤」⇒ 权限旁路 | ✅ **实测红**（实测摘要 ③） |
| `TestScopeComesFromStateUnchanged::test_missing_scope_fails_closed_to_empty_list` | `app/kernel/state.py:128`：范围缺失落成 `None`（原文 `[]`） | fail-open ⇒ 零权限用户拿到全量语料 | ✅ **实测红**（实测摘要 ④） |

### 第 3 组：退役口径说真话
守卫：`tests/tasks/test_speculative_delivery_observability_guard.py`

| 守卫 | 变异点 | 期望红因 | 实测 |
|---|---|---|---|
| `TestCountersAreUnknownNotZero::test_all_counters_are_none` 等 | `app/api/autonomy.py:95`：`created_total/judge_hit/judge_miss` 由 `None` 改成 `0` | 退役后的计数被说成 0 ⇒ 谎报「跑过、一条没建出来」 | ✅ **实测红**（实测摘要 ⑤） |
| `TestReadPolicyIsUnknownNotFalse::test_usable_is_none_not_false` | `app/api/autonomy.py:158`：`_READ_POLICY_RETIRED["usable"]` 由 `None` 改成 `False` | 谎报「机制在跑但跑不出东西」 | ✅ **实测红**（实测摘要 ⑥） |

### 实测红因摘要

探针实测输出（`python backend/scripts/dev/probe_slice1_triage_a_red.py`，退出码 0 = 6 条全部变红过）：

```
✅ 6 条桶 A 迁移守卫全部成功变红过一次（变异已还原）

[RED ] 检索失败被伪装成「知识库未命中」（假否定）
       → tests/agents/test_diagnostic_tool_error_distinguishable.py
       FAILED …::TestKnowledgeSearchFailureIsDistinguishable::test_failure_message_carries_type_and_reason
       FAILED …::TestKnowledgeSearchFailureIsDistinguishable::test_failure_is_not_reported_as_empty_hit
       FAILED …::TestToolErrorConventionIsConsistent::test_all_tools_use_bracketed_error_prefix
       4 failed, 6 passed, 1 xfailed

[RED ] 召回路挂掉时不再提示「[降级]」（部分失败被吞成干净命中）
       → tests/agents/test_diagnostic_tool_error_distinguishable.py
       FAILED …::TestDegradedPathIsVisible::test_failed_path_is_reported_in_the_result_text
       1 failed, 9 passed, 1 xfailed

[RED ] 零权限（[]）被当成「不过滤」（权限旁路）
       → tests/agents/test_diagnostic_tool_scope_binding.py
       FAILED …::TestPermittedDecision::test_zero_permission_rejects_user_documents
       FAILED …::TestPermittedDecision::test_empty_set_is_not_treated_as_none
       2 failed, 8 passed

[RED ] 范围缺失时落成 None 而不是 []（fail-open）
       → tests/agents/test_diagnostic_tool_scope_binding.py
       FAILED …::TestScopeComesFromStateUnchanged::test_missing_scope_fails_closed_to_empty_list
       FAILED …::TestScopeComesFromStateUnchanged::test_scope_is_always_a_list_never_none
       2 failed, 8 passed

[RED ] 退役后的计数被说成 0（谎报「跑过、一条没建出来」）
       → tests/tasks/test_speculative_delivery_observability_guard.py
       FAILED …::TestCountersAreUnknownNotZero::test_all_counters_are_none
       FAILED …::TestCountersAreUnknownNotZero::test_no_counter_is_reported_as_zero
       2 failed, 11 passed

[RED ] 退役后的 read_policy.usable 被说成 False（谎报「在跑但跑不出东西」）
       → tests/tasks/test_speculative_delivery_observability_guard.py
       FAILED …::TestReadPolicyIsUnknownNotFalse::test_usable_is_none_not_false
       FAILED …::TestEndpointMatchesInternalSegment::test_endpoint_also_says_retired
       2 failed, 11 passed
```

⚠️ 变异只在**探针运行的那几秒内**存在，跑完立刻按字节还原 ⇒
`git diff -- backend/app/kernel/tools.py backend/app/kernel/knowledge.py backend/app/kernel/state.py backend/app/api/autonomy.py`
**为空**（已核验）。

### 桶 A 自身验收

```
$ python -m pytest tests/agents/test_diagnostic_tool_error_distinguishable.py \
                   tests/agents/test_diagnostic_tool_scope_binding.py \
                   tests/tasks/test_speculative_delivery_observability_guard.py \
                   -q --no-header -p no:cacheprovider
33 passed, 1 xfailed in 10.13s

$ python -m ruff check <上面 3 个文件> backend/scripts/dev/probe_slice1_triage_a_red.py
All checks passed!
```
（那条 `1 xfailed` 是**已登记的产品缺口**（见「需要产品侧配合」第 1 条），不是守卫失效。）


---

## 需要产品侧配合的点（我没有权限改的）

1. **【产品缺口 · 切片 1】检索全挂被说成「知识库没命中」**
   `app/kernel/knowledge.py::format_entries` 在 `not result.entries` 时**提前 return** `[KB_EMPTY] 知识库未命中相关内容`，
   于是 `SearchResult.failed_paths`（vector / bm25 挂了）在**全挂**时被吞掉 ⇒ 系统不可用被说成「资料里没有」
   ⇒ 与旧诊断工具的**假否定**同构（AGENTS.md #14）。
   修法：空条目分支也要把 `failed_paths` 渲染成 `[降级] 检索路径不可用: ...`。
   本桶已用 `xfail(strict=True)` 钉住它（产品修好 ⇒ XPASS(strict) ⇒ 红 ⇒ 摘标记）。

2. **【口径变更 · 待确认】内核的 `ToolContext` 是活引用，不是快照**
   旧诊断工具的 scope 契约是「构造那一刻的**快照**」（`functools.partial` 抓的是引用，是被修掉的缺陷）。
   新内核的闭包持有 `ctx` 本身 ⇒ 调用方事后改写 `ctx.permitted_doc_ids` 会**改变**工具看到的范围。
   当前**没有**调用方这么做（`_tool_context` 每轮新建），风险低，但**契约不再由代码保证**。
   要么把 `ToolContext` 的范围字段改成构造期拷贝（不可变），要么把「快照」这条从承重墙上正式退役 —— 请裁定。

3. **【孤儿配置】`app/config.py` 的 `DIAGNOSTIC_ROUND_TIMEOUT` / `DIAGNOSTIC_TOTAL_TIMEOUT` 已无任何消费者**
   诊断链删除后只剩注释引用。属「看起来是配置、其实没人读」的僵尸配置（与本批 `DiagnosticSpec` 僵尸字段同型）⇒ 建议删掉。

4. **【产品残留】投机开关仍在管理页可开，但机制已退役**
   `super_agent.speculative` 仍在 `app/config.py` / `app/settings_store.py` / `app/api/settings.py` 里，
   用户可以在管理页打开一个**不存在**的机制。建议随切片 2 一并下掉，或在开关说明里写明「已退役」。

5. **【跨桶 · 当前是红的】`tests/tasks/test_autonomy_endpoint.py::test_snapshot_carries_real_data` 断言投机任务出现在响应里**
   `_speculative_tasks()` 现在返回 `tasks: []` ⇒ 该用例必然红。该文件**不在桶 A 清单**（属其它桶），
   请对应桶按「退役口径」改写（端点不再带投机任务列表 ⇒ 断言改成「段首说已退役 + 计数为 None」）。

6. **【覆盖矩阵需要重生成】桶 A 造成的矩阵账目缺口（实测）**
   `backend/tests/data/backend_case_coverage.json` 现状（`python -m pytest tests/test_backend_matrix_scope_guard.py tests/test_backend_case_mutation_coverage_guard.py` 实测 4 条红）：

   | 缺口类型 | 具体条目 |
   |---|---|
   | **孤儿文件登记**（文件已删，矩阵还挂着） | `tests/agents/test_diagnostic_budget_guard.py`、`tests/agents/test_diagnostic_memory_write_failure.py`、`tests/domain/test_diagnostic_profile_not_empty.py` |
   | **用例名过期**（文件在，但 5+1 条旧用例名已随改写消失） | `tests/tasks/test_speculative_delivery_observability_guard.py`（5 条）、`tests/agents/test_diagnostic_tool_error_distinguishable.py`（1 条） |
   | **新用例待证明** | 改写后的 23 条新用例报「既没有专属变异, 也没被实测证明过」—— 探针实测已红，但**证据快照**不在 `deliverables/engineering-assurance/` 里 |

   ⇒ 需要：① 跑 `python -m scripts.dev.backend_matrix_expand write` 重新生成；
   ② 把 `backend/scripts/dev/probe_slice1_triage_a_red.py` 的 6 条变异登记进变异注册表
   （`backend/scripts/dev/ci_timeout_budget.py`）并产出一份 `*-mutation-case-map.snapshot.json`
   ⇒ 我的新用例才算「已被证明」（该 JSON / 注册表不在桶 A 权限内）。

   ⚠️ 这两条矩阵守卫**当前整体是红的**，但**不全是我造成的**（另有桶 B/C 的孤儿登记与过期用例名）⇒ 需主会话统一重生成。


7. **【变异锚点需要撤下】`backend/scripts/dev/verify_e2e_catches_regressions.py` 里指向桶 A 已删产品的锚点**
   仍指向 `app/agents/diagnostic_memory.py` / `app/agents/diagnostic_tools.py` / `app/agents/diagnostic.py` /
   `app/agents/diagnostic_budget.py` / `app/domain/loader.py` / `app/agents/speculative.py`，
   以及 `app/api/autonomy.py` 的 `judge_hit_rate` / `created_total` / `referenced_count` 三处断言锚点
   （旧口径是「未命中也说 0」，新口径是「退役 ⇒ None」）⇒ 需统一撤下或改写（该脚本不在桶 A 权限内）。

8. **【守卫台账】`docs/baseline/guard-ledger.md` 里仍登记着指向桶 A 已删文件的两行**
   （第 63/65 行：「诊断 ReAct + 预算壳 + 记忆」「投机执行」）⇒ 需随本次分诊更新（`docs/**` 除本文件外不在桶 A 权限内）。
