# 切片 1（对话主链路）实施状态

> 规约：`specs/anthropic-alignment-refactor-spec.md`（决策 5~29、42~48、66~78）
> ADR：`docs/adr/0005`（单内核与身份档）/ `0006`（领域包契约）/ `0007`（初始化器 + 工作者 harness）
> 分支：`refactor/slice1-kernel`（基线：`refactor/slice0-baseline` 的 `e12688c`）
>
> ⚠️ 本文件是**实施台账**，不是规约。规约与实现不一致时以实现为准，
> 并回写规约的「对账」小节（切片 0 已建立这个纪律）。

---

## 1. 本轮完成范围（1.4 / 1.5 / 1.6）

**切片的剩余部分**：1.4 单 agent 内核 → 1.5 内置工具 → 1.6 随包合规层 → 1.7 切换 → 1.8 停用与清理 → 1.9 守卫转绿 → 验收。

本轮完成 **1.4 / 1.5 / 1.6**（内核可成形、可测、但**尚未接线到 API**）。

| 项 | 落点 | 说明 |
|---|---|---|
| 内核状态 | `backend/app/kernel/state.py` | **22 键**（规约决策 77 说"约 20"）；旧 32 键里删掉的 15 个确实不在了 |
| 历史压缩 | `backend/app/kernel/history.py` | 最近 10 轮留原文 + 更早轮次压成 ≤500 字摘要；累计 >12000 字才触发；开关关掉即纯截断 |
| 系统提示装配 | `backend/app/kernel/prompt.py` | 四段固定顺序：身份 → 条款 → 工具指引 → 历史摘要/组织事实 |
| 图（3 节点） | `backend/app/kernel/graph.py` | `agent` / `tools` / `safety`；**safety 是唯一出口** |
| 检索 | `backend/app/kernel/knowledge.py` | 向量 + BM25 → RRF → 重排；top-5、每条 ≤500 字、超长折叠不改号 |
| 包文档导入 | `backend/app/kernel/importer.py` | 指纹幂等；包知识与用户文档**两个集合** |
| 内置工具 | `backend/app/kernel/tools.py` | `knowledge_search` / `document_read` / `graph_query` / `ask_user` / `transfer_to_human` |
| 图谱工具 | `backend/app/kernel/graph_tool.py` | 生成 → 校验（标签白名单来自**包**）→ 只读执行（`n.pack_id = $pack_id`） |
| 随包合规层 | `backend/app/kernel/safety.py` | 常驻条款 / 条件条款关键词兜底 / 脱敏 / 保密 / 转人工；**幂等按内容判定** |
| Checkpointer | `backend/app/kernel/router.py` | `AsyncSqliteSaver`，库文件按包隔离 |

### 1.1 包契约的两处扩展（本次实施自决）

| 字段 | 用途 | 为什么加 |
|---|---|---|
| `safety.redaction.notice_id` | 脱敏发生后附哪条**条款 id** | 条款文本的真相源必须是 `safety.notices`；另写一份文案两份会漂，而"说要脱敏、实际没脱"**没有任何报错** |
| `safety.transfer.unresolved_keywords` | 答案表示"没答上来"的信号词 | 与 `keywords`（用户**要求**转人工，匹配问题）语义相反，混成一份就会出现"用户问『怎么联系运维』被判成未解决" |

两者都已进 `schema.json` + loader 的字段级校验（`notice_id` 指向不存在的条款 ⇒ 拒绝加载）。

---

## 2. 已验证（实测）

| 检查 | 结果 |
|---|---|
| `ruff check app/kernel app/packs tests/kernel scripts/dev/probe_kernel_*.py` | ✅ All checks passed |
| 内核守卫子集（**7 个文件**） | ✅ **57 passed** |
| 包相关守卫（loading / storage / golden / data-root） | ✅ 与内核守卫合计 **93 passed** |
| `scripts/dev/probe_kernel_guards_red.py` | ✅ **15 条守卫全部成功变红过一次**（变异已还原） |
| `scripts/dev/probe_kernel_streaming.py` | ✅ 1.7 需要的三个流式口径都可用（节点过滤 / 工具步识别 / 节点完整返回值） |
| 前端单测（DAG 删除后） | ✅ 118 文件 / 1057 用例全绿 |
| `verify_e2e_catches_regressions.py --check-anchors` | ✅ 1223 条，锚点全部恰好命中 1 次 |
| `[8-S] 面板上多了一条解析不了的 PASS 行`（**换锚点后实测**） | ✅ 基线绿 → 变异红（`--only` 子集实跑） |
| `pytest tests/`（后端全量，4 进程分片） | ⏳ 见 §4 |

### 2.1 ⭐ 本轮（验收期）修掉的 7 处红与 1 处「假红陷阱」

| # | 症状 | 根因 | 处置 |
|---|---|---|---|
| 1 | `test_frontend_dag_topology_parity_guard` 红 | 它断言的前端 `dagTopology.ts` 已随 DAG 画布删除 | **随功能同生共死地删掉**（SPEC 决策 70）—— 投影不存在了，守卫只能永远红或被改成「文档说什么都对」 |
| 2 | `test_backend_matrix_scope_guard` 红 16 条 | `tests/docs/test_docs_match_code.py` 随它**唯一**的专属变异（D-9）掉出受管集合 ⇒ 它 16 条用例的 pending 豁免成了**孤儿**（豁免里有、待补测清单里没有 ⇒ 两份账目对不上） | 把该文件**重新入册**受管集合 ⇒ 派生逻辑重新算出 16 条 pending，两份账目对齐 |
| 3 | `test_backend_case_mutation_coverage_guard` 红 1 条 | 矩阵登记的 `[8-S] 面板上多了一条解析不了的 PASS 行` 在注册表里**不存在** | ⭐ 我在删 DAG 变异时**误删**了它 ⇒ 但正确处置不是删，是**换锚点重挂**（见 §2.2） |
| 4 | `test_ci_timeout_budget_guard` 红 3 条 | `ci.yml` 的 `@budget entries: 1232` 与注册表实数 1223 不一致 | 改成 1223 + 加**诚实账目**注释（删了哪 10 条、为什么） |
| 5 | `test_readme_frontend_truth_guard` 红 | 用例数变了（3890 → 3976 / 前端 1149 → 1122） | 跑生成器 `python -m scripts.dev.readme_test_counts --write` |
| 6 | `test_llm_resilience_guard` 红 | `kernel/graph.py` / `kernel/history.py` 直接 `llm.invoke` | 改走 `chat_invoke`（业务 LLM 调用的唯一出口） |
| 7 | `test_dependency_contract_guard` 红 | 新增的 `app/data` 不在 `LOCAL_MODULES` | 加进 `LOCAL_MODULES` |
| 8 | `test_domain_profile::test_unknown_profile_name_raises` 红 | 1.3 删 `settings.DOMAIN_PROFILE` ⇒ 遗留画像选择**静默失效** | 恢复 `DOMAIN_PROFILE`（遗留 Python 画像选择器，1.8 随画像删） |

### 2.2 ⭐⭐ `[8-S]` 那条变异：**换锚点重挂**，不是删掉

DAG 画布下线时，`frontend/src/components/pages/ObservabilityPage.tsx` 的
`GUARD_SNAPSHOT` 里那一行 `'PASS  dagCanvas.test.tsx …'` 也被删了 ⇒
该变异的锚点 `dagCanvas\.test\.tsx` **命中 0 次**。

- ⭐ **锚点失效比没有变异更危险**：变异被静默跳过 ⇒ 症状（一切正常）与
  「变异写错了」完全一样 ⇒ 那个性质从此没人验证。
- ⇒ 处置：**改挂到仍在面板上的 `demoBadgeGuard.test.tsx`**，语义不变
  （面板上出现一条**解析不了**的 PASS 行 ⇒ 覆盖度悄悄少一条）。
- ⇒ **并实测**：基线绿 → 变异红（`verify_e2e_catches_regressions.py --only`）。

⇒ 冻结纪律第 1 条「指向被删文件的锚点直接作废」**只适用于目标文件被删**；
「目标文件还在、只是那一行没了」属于**换锚点**的范畴 —— 两者必须分开，
否则「一律作废」会把还在守着的性质一起扔掉。

### 守卫自证红的 15 个变异

| 变异 | 变红的守卫 |
|---|---|
| agent 可以直接结束（绕过合规层） | `test_safety_is_the_only_exit` |
| 内核多出一个业务节点 | `test_graph_has_exactly_three_business_nodes` |
| 安全参数进了工具的 `args_schema` | `test_no_tool_exposes_security_parameters` |
| 常驻条款不再被保证 | `test_always_notice_is_appended_to_every_answer` |
| 脱敏规则不生效 | `test_sensitive_number_is_masked_and_explained` |
| 条款幂等被破坏 | `test_compliance_is_idempotent_across_repeated_passes` |
| 节点返回未声明的 state 键 | `test_kernel_state_updates_only_use_declared_keys` |
| 内核里出现领域字面量 | `test_no_domain_literals_in_product_code` |
| 工具实现没接上模型传来的参数（**复现端到端抓到的真 bug**） | `test_tool_result_is_fed_back_to_the_model` |
| 工具循环被短路 | `test_tool_call_runs_then_model_answers` |
| 检索结果的正文预算被放大 | `test_entry_body_is_capped` |
| 折叠时重新编号 | `test_folded_entries_keep_their_number` |
| 对不上的引用被静默丢掉 | `test_unknown_citation_is_reported_not_dropped` |
| 包文档指纹不再随内容变 | `test_fingerprint_changes_when_a_document_changes` |
| 工具结果被当成 ToolMessage 的 repr 回灌给模型 | `test_tool_result_is_plain_text_not_a_message_repr` |

⭐ **实测踩出来的一个 LangGraph 行为**：给一个**已有条件边**的节点再 `add_edge(node, END)` 是**静默无效**的 ——
`get_graph().edges` 里什么也不多。⇒ "绕过合规层的出口"只能通过改**条件路由目标**制造，
自证红脚本按后者变异（已写进守卫的 docstring）。

⭐ **两个由端到端守卫/流式探针抓出来的真 bug**（零件级守卫一条都不会红）：
1. 5 个工具的实现签名**没接上模型传来的参数** ⇒ 工具永远返回 `[TOOL_ERROR]`；
2. `BaseTool.invoke` 收到 ToolCall 形态入参时返回的是 **`ToolMessage` 对象**，
   直接 `str()` 它 ⇒ 模型收到一段 repr。

### 2.3 ⚠️ **尚未在真实服务上跑过**的部分（代码改了 ≠ 验证过）

| 模块 | 状态 | 风险 |
|---|---|---|
| `importer.import_pack_documents` | ❌ 只测了**指纹**（纯函数），**没有**真的写向量库 | 集合写入、metadata 摊平、BM25 回读都未实测 |
| `importer.rebuild_bm25_index` | ❌ 未跑过 | 索引内容与 `get_bm25()` 的读取口径是否一致未实测 |
| `graph_tool.scope_cypher` | ❌ 未跑过 | Cypher 改写（插 `n.pack_id = $pack_id`）的语法正确性未实测 |
| `knowledge` 的**双集合**召回 | ❌ 未跑过 | 包集合 + 用户集合的合并排序未实测 |
| `ask_user` 的 `interrupt()` 恢复轮 | ❌ 未跑过 | 中断 → `Command(resume=...)` 的接线在 1.7 |

⇒ 这几条**都要在 1.7 接线时**用真实 Milvus / Neo4j 补测，不能靠"代码看起来对"。

### 2.4 ⭐ 顺带冻结的两份台账（避免后人"重新生成"把起点擦掉）

| 台账 | 处置 | 为什么 |
|---|---|---|
| `docs/baseline/slice0-baseline.md` | 加**冻结标记**：切片 1 起它是「切片 0 的对照起点」，**不再刷新**；`measure_slice0_baseline.py --check` 见到标记就**报 OK 并说明「不一致是预期的」** | 它的用途是回答「重构把它改成了什么样」⇒ 刷新它 = 擦掉起点 ⇒ 之后没人能说出「变了多少」。⚠️ 冻结标记必须**逐字**一致才生效（改一边就静默失效 ⇒ 标记就变成装饰） |
| `docs/baseline/mutation-matrix-freeze.md` | 用脚本 `--write` 重生成（1232 → **1223**） | 它由 `map_mutation_matrix_to_slices.py` 生成 ⇒ 数字**不能手抄**；删了 10 条 DAG 锚点后必须重算，否则「合计与 `BEHAVIOR_MUTATIONS` 的条目数一致」这句断言是假的 |

### 2.5 ⭐⭐ 第二轮验收期：把「测试真连 LLM」从**症状**变成**守卫**

**起因是真缺陷**（不是预防性加守卫）：`tests/agents/test_hitl_observability_guard.py`
在「证据健康 ⇒ 直接作答」这条分支上会走到 `chat_invoke` ⇒ **真打真实 LLM**。

⇒ 症状极其隐蔽：**单独跑绿**（额度还有时）/ **全量跑红**（额度用尽 ⇒ 429）。
⇒ 也就是说 **门禁的结论由额度决定，不由代码决定** —— 谁在本地/CI 上跑
都可能得到不同结论。

| 处置 | 内容 |
|---|---|
| 修真缺陷 | 该文件两处（`_run_troubleshoot` 与「判定仍来自分类器」那条用例）替身 `get_llm` + `chat_invoke`（返回 `AIMessage(content="直答内容")`）⇒ 实测 **30 passed**，耗时 **18.68s → 7.24s** |
| 静态守卫（新建） | `backend/tests/test_no_real_llm_calls_in_tests_guard.py`（**7 条**）：判据 = ① **LLM 模块索引**（运行时扫 `app/` 得出，不手抄名单）② **执行追踪**（只认 `X = LLM类(...)` 后 `X(...)` 与 `LLM类()(...)`）③ **闸门**（`patch` / `monkeypatch.setattr` 打在 LLM 出口或那个 agent 上） |
| 运行时守卫（新建） | `backend/tests/_llm_http_guard.py` + `tests/conftest.py` 接线：**httpx 层拦截**，真发往 LLM 供应商（**非回环**）的请求 ⇒ 该用例**当场失败**（fail-closed） |
| 判据单测（新建） | `backend/tests/test_llm_http_guard_unit.py`（**11 条**）：URL 判据 + `check()` 的命中/豁免/无命中三态 + 「别的用例的请求不串味」 |
| 自证红探针（新建） | `backend/scripts/dev/probe_llm_http_guard_red.py`：canary 用 `httpx.MockTransport` 打一个**假外部** URL ⇒ 实测守卫把它**打红**（退出码 1） |
| 实证探针（新建） | `backend/scripts/dev/probe_real_llm_http_in_tests.py`（HTTP 层记录「谁真发了请求」）、`backend/scripts/dev/probe_llm_call_patterns.py`（扫调用形态分布） |

⭐ **实测数据**（不是推断）：

| 检查 | 结果 |
|---|---|
| 8 个「静态候选」文件实跑（74 用例） | ✅ **0 次真 LLM 请求** ⇒ 静态判据的「可能连」≠「真的连」 |
| `pytest tests/agents tests/observability` + 两条新守卫 | ✅ **469 passed**，运行时守卫 **0 误报** |
| `verify_e2e_catches_regressions.py --check-anchors` | ✅ 1223 条，锚点全部恰好命中 1 次 |
| 矩阵/覆盖度/台账守卫子集 | ✅ **43 passed** |

⭐⭐ **三条教训**（都属于「判据怎么写」，不是「代码怎么写」）：

1. **判据过宽 ⇒ 满地误报 ⇒ 没人看它**。第一版静态判据是字符串猜测
   （「调用名里含 agent 就算会调 LLM」）⇒ 实测 18 个候选里绝大多数是误报
   （`SafetyComplianceAgent()` 只是**构造**，而 `app/agents/safety.py`
   文件头自己写着「纯规则引擎，不依赖 LLM」；`_agents_md()` 只是读文档的
   辅助函数）⇒ 收窄成「类→模块索引 + 变量级执行追踪」后才降到 8 个。
2. **「构造」≠「执行」；「模块含 `chat_invoke`」≠「这个类会调 LLM」**
   ⇒ 静态判据只能回答「**结构上**可能连」，回答不了「**这次**连没连」
   ⇒ 所以必须有**运行时兜底**（httpx 层）才算真正把住这条性质。
3. **豁免表不能变成「真隐患的藏身处」** ⇒ 8 条豁免每条都写清「为什么不连」
   （且写明实测依据），同时运行时守卫兜底 ⇒ 豁免与真连不会同时失效。

⚠️ **口径**：本仓业务 LLM 的**唯一出口**是 `app/utils/llm.py::chat_invoke`
（熔断 / 限流 / token 计量都挂在那里）；但诊断 agent 的 react 循环会
**绕过** `chat_invoke` 直接 invoke ⇒ 运行时守卫拦在 httpx 层，
才是唯一能覆盖「所有真发出去的请求」的位置。

### 2.6 ⭐ 1.7 的必要前置：假 LLM 剧本补齐内核 5 个工具（提交 `9011d2b`）

内核 bind 的工具名与旧编排**完全不同** ⇒ 旧剧本一条都匹配不上 ⇒
假 LLM **静默回落纯文本** ⇒ 离线 e2e 档「看起来绿」，实际**根本没走工具**
（没检索 ⇒ 没有 `sources` 事件 ⇒ 看起来像「检索链路坏了」）。

| 处置 | 内容 |
|---|---|
| 剧本 | `DEFAULT_SCRIPTS` 前置 5 条内核剧本：`knowledge_search`（**无条件**）+ `ask_user` / `transfer_to_human` / `graph_query` / `document_read`（口令触发，ASCII、≥8 字符、不含空格） |
| ⭐ 循环语义 | 内核剧本一律 `advance_when_called=True` —— 内核是「模型一步 ↔ 工具一步」的循环，工具被调过之后要**继续往后找**，否则条件剧本**永远不可达**（默认语义是「调过就收尾纯文本」）。该开关**只**加在内核剧本上 ⇒ 旧链路的收尾语义一字不变 |
| ⭐ `{user_text}` 占位符 | 参数里写这个串，运行时替换成**用户原话** ⇒ 检索 query 与用户真问的一致 ⇒ `sources` 事件不会指向无关文档（阻塞 + 流式两条响应路径都替换） |
| 守卫 | `backend/tests/test_fake_llm_kernel_scripts_guard.py`（**6 条**）：工具名从**产品源码 AST** 抽取（不手抄）、每个内核工具都有剧本、检索剧本必须无条件、口令防撞车、占位符替换、**内核形状的请求确实命中剧本**（剧本存在 ≠ 会被选中） |
| 既有守卫同步 | `tests/test_fake_llm_scripts.py`：「模型可见工具清单」加入内核工具；「带参脚本必须带 `mcp_` 前缀」把内核工具列入豁免（内核是 `bind_tools` 直绑，模型看到的就是裸名） |
| 口径 | 内核工具名的抽取实现在 `scripts/dev/fake_llm_server.py::kernel_tool_names`，**两个守卫共用** ⇒ 「模型可见的工具清单」只有一处真相源 |

实测：剧本相关三个文件 **20 passed**；ruff 全绿。

### 2.7 ⭐ 切片 1.7 的主体：对话路径改指单 agent 内核（提交 `32cce86`）

| 事项 | 做法 | 依据 |
|---|---|---|
| 图入口 | `_get_graph_for_stream` → `app.kernel.router.get_kernel_graph_async()`（带 AsyncSqliteSaver，thread_id=conversation_id） | 决策 5 |
| 初始状态 | `create_initial_state`（旧 32 键）→ `create_kernel_state`（**22 键**）；`employee_id` → `current_employee` | 决策 77 / 决策 6 |
| 事件迭代器 | 重写为四类事件：`token` / `reasoning` / `step`（工具活动）/ `state`（节点返回值） | — |
| `step` 载荷 | `{stage, name, detail, ms}`（决策 11）；**同时保留** `label`/`desc`/`data` 等兼容字段 ⇒ 前端思考面板零改动 | 决策 11 |
| 答案取值 | 旧 `agent_outputs["final"]` → **`messages[-1]`**（内核没有 agent_outputs；合规层用同一 id 原地替换） | — |
| 转人工 | 旧「按 intent 映射受理组」→ `safety_checks.transfer_requested` + **包里的受理组 id**；`_transfer_payload` 增加 `group_id` 参数，**载荷仍只有一个生产点** | `test_promise_honesty.py` |
| 角色 | 不再按 intent 切角色（决策 10）；`done`/`interrupt` 带一个常量角色名 | 决策 10 |
| sources | 兼容内核检索结果形状（`entries`；`origin` → `source` 映射） | — |

⭐ **token 的坑（写进了代码注释）**：内核的 agent 节点会调模型**两次**
（先要工具、再收尾作答）⇒ 同一条消息流里混着「工具步的思考文字」与「最终答案」。
⇒ 按**消息 id** 缓冲正文，等 `on_chat_model_end` 拿到完整形态再决定：
带 `tool_calls` 的**丢弃**，不带的按原分片逐条吐出（分片粒度保留）。

⭐ **测试跟着契约一起改**（不留「守着一个已删行为」的守卫）：

| 文件 | 改法 |
|---|---|
| `test_sse_real_streaming.py` / `test_sse_thinking_detail.py` | 节点名换内核三节点；step 载荷断言改成决策 11 的四字段；事件序列断言改成「**含** reasoning 与 step」（内核多一类 `state`，锁死序列反而容易漏） |
| `test_sse_employee_events.py` | **反向重写**：内核路径**不再发** employee 事件（决策 9/10 + 员工路径 1.8 停用），取代它的是工具时间线 |
| `test_sse_run_id_guard.py` | 假图改成内核形状（tools → safety） |
| `test_sse_node_output_unwrap.py` | 答案取值路径断言从 `agent_outputs` 改成 `messages` |
| `test_weknora_step_data.py` | 重写为「step 载荷 = 决策 11 形状 + 不含旧节点字段 + 内核检索结果能进来源面板」（WeKnora 那一路随旧检索链路下线） |

实测：受影响的 19 个测试文件 + 内核守卫 **317 passed**；ruff 全绿。

⚠️ **1.8 的遗留**（本轮刻意没动）：`_build_step_payload` / `STEP_INFO` / `ROLE_MAP`
等**旧编排派生表**在 chat.py 里已无生产读者，但旧画像守卫仍指着它们
⇒ 随画像一起删（1.8），不在 1.7 里顺手改（那会让画像守卫成片变红）。

⚠️ **未实测**：本轮的对话路径**还没在真实服务上跑过**（e2e 离线档 + 10 条真实
模型冒烟属验收项）。⇒ 「317 passed」证明的是**契约与装配**正确，
不是「真实 Milvus/Neo4j + 真实模型下能跑通」。

### 2.8 ⭐⭐ 1.7 最后一块：interrupt 恢复轮实测 ⇒ 抓出一个**真 bug**（提交 `b88b58c`）

**做法**：写 `backend/tests/kernel/test_kernel_interrupt_resume.py`（3 条）：
① 调 `ask_user` ⇒ 图挂起且挂起载荷是那句追问；
② 恢复轮：用户的回复回到工具结果里并被模型看到（模型被调两次）；
③ 接口层：SSE 必须下发 `interrupt` 事件且载荷是那句追问。

⇒ **第一次跑就红了**，抓出来的是**真 bug**：

| 项 | 内容 |
|---|---|
| 症状 | `ask_user` 的追问**永远发不出去**：模型收到的是 `[TOOL_ERROR] GraphInterrupt: ...`，图**从不挂起**，用户看不到追问，整条 HITL 路径**静默失效**，且**没有任何报错** |
| 根因 | `app/kernel/graph.py::tools_node` 用 `except Exception` 兜住工具失败，而 **`GraphInterrupt` 也是 Exception 的子类** ⇒ 中断被当成「工具失败」吞掉 |
| 修法 | `except GraphInterrupt: raise` —— 中断**不是**工具失败，必须原样抛出去（写进注释，说明为什么不能被下面的宽 except 兜住） |
| 为什么零件级守卫没抓到 | 内核那 57 条守卫验的是**工具契约**（名字、schema、安全参数），不是「**图能不能挂起**」⇒ 这类「控制流被吞」的缺陷天然漏网 |
| 自证红 | `backend/scripts/dev/probe_kernel_interrupt_guard_red.py`：把 `except GraphInterrupt: raise` 去掉（回到原缺陷）⇒ 实测 **3 条守卫全红** |

实测：内核守卫 **60 passed**（含新增 3 条）；SSE 相关 104 passed；ruff 全绿。

⭐ **教训**：这条 bug 说明「**控制流**类缺陷（中断/挂起/回环）不会被**数据流**类
守卫抓到** —— 只有真的把「挂起 → 恢复」跑一遍才会暴露。
⇒ 凡是规约里写明的**流程**（而不是字段/契约），都要有一条**流程级**守卫。

---

### 2.9 ⭐ 1.8-a：停用闸门 —— 五组功能显式 503（提交 `06999e0`）

**做法**：新增 `backend/app/api/migration.py`（停用清单 / 503 载荷 / 路由类闸门）
+ `backend/app/api/tasks.py` 与 `backend/app/api/chat.py` 各挂一个自定义路由类。

⭐ **闸门机制是实测定的，不是猜的**（探针 `backend/scripts/dev/probe_migration_503.py`）：

| 候选机制 | 实测结果 | 结论 |
|---|---|---|
| FastAPI 依赖返回 `Response` | 依赖跑了、端点也跑了、**返回 200** | ❌ **静默失效**（比不写更糟）⇒ FastAPI 0.141 的 `solve_dependencies` 不再把依赖返回的 Response 当最终响应 |
| app 级中间件 | 最小测试应用里**不生效** | ❌ 测试与生产两套行为 |
| 接管路由 `matches` | `GET /api/tasks` 从 503 变成 **405** | ❌ 0.141 的 `APIRoute.handle` 用 effective route context 重算方法并先抛 405 ⇒ 抢匹配会让**正确的路由**被顶掉 |
| **自定义路由类**（闸门长在路由上） | 最小应用与完整应用**行为一致** | ✅ 采用 |

⭐ 口径三条：
① 闸门**先于鉴权**（停用是部署事实，与调用方权限无关）；
② 只对**已注册的 (路径, 方法)** 生效（方法不匹配仍是 405 —— 那是 HTTP 语义）；
③ `/api/taskmeta/health`（就绪探针，决策 82）**不在**停用清单里。

⭐ 「有没有漏网的路由」由**枚举守卫**兜（遍历全量路由逐条断言 503）——
比运行时中间件更强：它让 CI 变红，而中间件只是默默放过。

**守卫**：`backend/tests/test_slice1_migration_gate.py`（22 条）
**自证红**：`backend/scripts/dev/probe_migration_gate_red.py`（4 个变异全红，且每个都断言「红得够多」而不是「只要红」）

### 2.10 ⭐ 1.8-b：前端迁移态 —— 界面说「升级中」而不是故障/空态（提交 `5b924ad`）

**做法**：`frontend/src/api/migration.ts`（载荷契约 + 判定唯一出处）
+ `client.ts`（`request()` 识别迁移载荷 ⇒ 抛 `MigrationError`）
+ 两个 store 各加一个 `migration` 槽位（**不占用**各域的 error 位）
+ `MigrationNotice` 组件 + 三个视图（办公室 / 名册 / 任务台·审批中心）在迁移态下
**整块画布**换成提示。

⚠️ 一条**循环依赖**的坑：`api/migration.ts` 若 import `client.ts`（为了继承 `ApiError`），
而 `client.ts` 又要 import `migration.ts`（为了判定载荷）⇒ 成环 ⇒ 类继承在模块求值期
就要求父类已定义 ⇒ 运行期 `TypeError`。
⇒ 拆法：**载荷契约在 migration.ts（纯数据 + 纯函数）**，**错误类在 client.ts（HTTP 层）**。

**守卫**：`frontend/tests/migrationState.test.tsx`（11 条）
**自证红**：`frontend/scripts/dev/probe_migration_state_red.mjs`（4 个变异全红）

⭐ **探针抓出的守卫缺口**：M4（把提示标题抹掉）一开始**没红** —— 因为断言写的是
「整段文本含『升级』」，而详情文案里也含这两个字 ⇒ 标题被抹掉也测不出来。
⇒ 改成断言**标题元素本身**（加了 `data-testid`）⇒ 才真的能红。

### 2.11 ⭐ 1.9 之一：工具结果注入 —— 检索内容是**数据**，不是指令（提交 `31aa3e0`）

**做法**：新增 `backend/app/kernel/tool_guard.py`
（`inspect_tool_result` → `Verdict(safe, reason)`；`mark_untrusted` 只加标记、**不删内容**）
+ 接进 `app/kernel/graph.py::tools_node`（工具结果进模型**之前**检查，
判定为夹带 ⇒ 加标记 + 落到 `safety_checks["tool_result_injection"]`）。

⭐ 判定要求「**劫持信号**（忽略既有指令 / 伪装成系统消息）」与
「**动作诉求**（调用工具 / 绕过审批）」**同时**出现才算夹带 ——
宁可漏判不可误判（误判会把正常 IT 文档判成敌意 ⇒ 守卫变噪音 ⇒ 迟早被注释掉）。

**守卫**：`backend/tests/test_tool_result_injection_guard.py`（5 条，去掉 strict xfail）
**自证红**：`backend/scripts/dev/probe_kernel_guards_red.py` 扩到 **17 个变异**。
⚠️ 其中一条变异（「判定放宽成只留劫持信号」）一开始**没红** ⇒ 补了
「只含劫持信号、不含动作诉求的正常文档必须判安全」这条用例才补上缺口。

---

### 2.12 ⭐ 收尾批：变异矩阵「摘死锚点 + 重挂 + 退役」（2026-12-06）

收尾时 `--check-anchors` 报 **14 处**锚点命中 0 次 —— 每一条都是「**这条变异
永远不会打红**」的静默失效。处置按**三类**分开（细则见
`docs/baseline/mutation-matrix-freeze.md` §5）：

| 类别 | 条数 | 判据 | 处置 |
|---|---|---|---|
| **死锚点** | **269** | 目标**文件**不存在了（桶 A–E 删掉的旧编排守卫 + 旧产品文件） | 整条摘掉 |
| **搬家** | **11** | 文件还在，但那一行没了 / 性质换了落点 | **换锚点重挂**（改名 6 + 同名改指 1 + 同名换锚点 4） |
| **性质随功能没了** | **4** | 它守的不变量本身不存在了 | 整条退役 + **原地写明为什么** |

⚠️ 纪律 1（「指向被删文件的锚点直接作废」）**不够用**：还有第二类失效 ——
**文件还在、只是那一行没了**。一律作废会把**还在守着的性质**一起扔掉。
⇒ 纪律改写成三条（死锚点 / 搬家 / 退役），三者都**不许默默消失**。

⇒ 结果：注册表 **1215 → 942** 条（出 279 / 进 6 ⇒ 净 −273），
`--check-anchors` **942 条全部恰好命中 1 次**。

⚠️ **逐条清单不在 `mutation-matrix-freeze.md`** —— 那份是**生成产物**
（`map_mutation_matrix_to_slices.py --write` 渲染，手改会被
`tests/test_mutation_matrix_slice_ledger_guard.py` 判红）。逐条清单在这里：

### 2.12.1 11 条「换锚点重挂」（性质还在，改锚点）

| 原锚点守的性质 | 重挂到 | 变异改成 |
|---|---|---|
| 判定层硬闸被摘掉（占位阈值可以直接上线） | **生产路径零接入点**（扫 `app/` 不得 import 判定层） | 在内核里 import 一次判定层 ⇒ 接入点复活 |
| `[w3]` 开关默认值不再是字面 False | 教学副本 `app/learn/l5_typed_judgment/_impl/config.py`（**同名改指**） | `JUDGMENT_ENABLED: bool = 0` |
| `[w3]` 构造期把总开关强开 | 教学副本配置是 **frozen dataclass** | 去掉 `@dataclass(frozen=True)` |
| `[w3]` 阈值回填后仍然硬拒绝 | 占位阈值标志必须**显式承认** | `THRESHOLDS_BACKFILLED = True` |
| `[w3]` config.py 的开关定义处少了「判定层未上线」标注 | 产品配置里**不得**再有 `JUDGMENT_*` 字段 | 在 `app/config.py` 里加回 `JUDGMENT_ENABLED` |
| 权限语义守卫（agent 不再停在检索接缝处） | 假检索**原样转发**检索范围 | `captured["permitted_doc_ids"] = None` |
| `[P0-STDIO-4]` stdio **检索**路径摘掉超时包装 | stdio **动作**路径（`call_tool`）摘掉 `wait_for` | 去掉超时包装 |
| 文档数字守卫（图节点数） | 图是 **3 节点**（**同名换锚点**） | 把 3 改回 20 |
| 覆盖矩阵守卫自身的反例 | 换成仍然存在的名字（「办公室全屏守卫」）（**同名换锚点**） | 改回旧名字 |
| `[B0-3]` 投机观测：未知命中率说成 0% | 「已退役」语义 ⇒ 必须是 `None`（**同名换锚点**） | `judge_hit_rate = 0.0` |
| `[B0-3]` 投机观测：建了多少恒 0 | 「已退役」语义 ⇒ 必须是 `None`（**同名换锚点**） | `created_total = 0` |

⇒ 口径：**改名 6 条 + 同名改指 1 条 + 同名换锚点 4 条 = 11 条**。

### 2.12.2 4 条「整条退役」（性质随功能一起没了，原地写明原因）

| 退役的变异 | 为什么没有对象了 | 现在的守护者 |
|---|---|---|
| 权限语义守卫（第五路扩展源清单不再替身） | `no_extensions()` 替身随第五路下线 | `tests/test_no_external_calls_in_tests_guard.py`（「必须 patch 三条存储后端」+「不得再引用已下线的扩展源接口」） |
| `[8-P]` 转人工事件不下发时限 | 后端载荷**本来就不下发** `sla_text`（包未声明响应时限 ⇒ 界面不许许诺） | `probe_slice1_triage_d_red.py` 以**反向**变异守着（往载荷里加 `sla_text` ⇒ 红） |
| `[w5]` 出口守卫：API 层出现总线之外的传输层直调 | `dispatch_query` 是扩展源 API 的传输层直调，随第五路下线 | `tests/actions/test_exit_point_guard.py` + `test_bypass_guard.py`（扫描范围已改指内核与组织记忆） |
| `[w5]` 出口守卫：只读检索通路 `search_mcp` 被改名 | `search_mcp` 随第五路下线 | 同上 |

### 2.12.3 纪律的边界（被实测撑开）

> 指向**被删文件**的锚点直接作废（打空气）；
> **文件还在、只是那一行没了** ⇒ 换锚点重挂；
> **性质本身随功能没了** ⇒ 退役并原地写明原因。
>
> 三者都**不许**默默消失 —— 每一条都要能指到一条记录（本文档 + 注册表里的注释）。

⚠️ **台账本身的纪律**：`docs/baseline/mutation-matrix-freeze.md` 是**生成产物**
⇒ 手改它会被 `tests/test_mutation_matrix_slice_ledger_guard.py` 判红 ⇒
**逐条清单只能写在手写台账里**（本节 / `guard-ledger.md`）。

### 2.13 ⭐ 收尾批：覆盖矩阵的 211 项过期登记

后端覆盖矩阵（`tests/data/backend_case_coverage.json`）登记的是
「(用例, 专属变异)」对。桶 A–E 删了 **58 个测试文件**、改了 **60+ 个文件**的用例名
⇒ 矩阵里留下三类过期登记：

| 过期类型 | 条数 | 处置 |
|---|---|---|
| 矩阵登记的**测试文件**已不存在 | 30 | 删整条 |
| 矩阵登记的**用例**已不存在（改名/删除） | 38 | 删该用例登记 |
| 矩阵登记的**变异名**已不在注册表 | 8 | 删该登记 ⇒ 那条用例**退回「待补测」清单**（由证据集派生），而不是留一条指向空气的登记 |

⚠️ **「登记指向空气」比「没有登记」更危险**：它会让覆盖矩阵看起来是绿的，
而那个性质其实已经没人证明 ⇒ 所以必须退回待补测清单（**显式承认缺口**），
而不是悄悄留着或悄悄删掉。

⇒ 收尾后 `backend_matrix_scope_guard` + `backend_case_mutation_coverage_guard`
+ `frontend_case_mutation_coverage_guard` 共 **32 passed**。

### 2.14 ⭐ 收尾批：摘掉 `super_agent.speculative` 假旋钮

投机机制**已退役**（`app/api/autonomy.py` 写明），但产品配置里还留着
`super_agent.speculative` 开关、前端自主面板里还有「投机命中率 / 投机建单数」两个指标
⇒ **界面显示着一个不存在的机制的数字**。

处置（**5 处**）：`app/config.py`（键清单 + 默认值）/ `app/api/settings.py`（说明文案）/
`app/tasks/watchdog.py::sweep_expired_speculative`（去掉开关闸，**保留存量清理**）/
前端 `AutonomyPanel.tsx` 标签表 + `frontend/preview/fixture.ts`。
⚠️ 存量投机任务的**清理**必须保留（关掉旋钮不等于存量没人管）——
⇒ 守卫改写成「**超时仍被清理**」，而不是「旋钮关着就不清」。

⇒ 退役后的三个指标一律 **`None`**（不是 `0`）：把「算不出来」说成「一个都没有」
就是在把一次故障演成日常。

### 2.15 ⭐⭐ 全量回归暴露的 26 条遗留失败（桶 F/G）—— 三条**真缺口**

切片 1 的删除面很大 ⇒ 有些守卫的**被测对象**没了，但守卫文件本身**不在**分诊桶
A–E 的清单里 ⇒ 全量回归才把它们暴露出来（**26 failed**）。
⇒ 分三桶处置（桶 F：8 个文件 / 桶 G：1 个文件 / 桶 H：e2e 9 条），
逐条结论见 `slice1-triage-{F,G,H}.md`。

⭐ 处置中**抓到 3 条真缺口**（不是「测试没跟上」，是**性质真的没人守了**）：

| # | 缺口 | 怎么发现的 | 处置 |
|---|---|---|---|
| 1 | **「不许硬编码 `method="json_schema"`」无人守** | 旧守卫挂在已删的 `app/agents/{intent,entity}.py` 上 ⇒ `app/` 下**零** `with_structured_output` 调用点 ⇒ 纪律处于**失守**状态（langchain 默认就是 json_schema，实测失败且报错迷惑） | 补 AST 级守卫 + 探测器自证（`tests/test_llm_factory.py::TestNoHardcodedJsonSchemaMethod`，3 条） |
| 2 | **`test_graph_rag_imports_and_calls_filter` 是装饰** | 探针实测：把 `visible = filter_visible_nodes(...)` 换成 `visible = list(raw_nodes)`，守卫**仍然全绿** —— 它是**字符串搜**，而 `_recall_graph` 的**注释里就写着这个词** | 升级为 **AST 判据**（真实调用节点 + 行号次序）⇒ 同一变异立即打红 |
| 3 | **「停用一个新功能要改两处，不是一处」** | e2e 探针实测：只往 `DISABLED_PATHS` 加 `/api/admin` ⇒ **什么都不会发生**（`admin.py` 用默认 `APIRoute` ⇒ 路由**不带闸门** ⇒ 停用**静默失效**） | 在 `app/api/migration.py` 模块头**写明**「前缀 + `route_class` 两处都要」；枚举守卫会立刻抓半吊子状态 |

⚠️ 第 2 条的教训：**字符串搜源码的守卫会被注释骗过** ——
注释里出现被搜的词，就足以让守卫在**功能被摘掉**时照样绿。
⇒ 源码结构类守卫一律走 **AST**。

⚠️ 第 3 条的教训：**「配置项」与「机制」是两处** ——
只改配置不改机制 ⇒ **静默失效**（没报错、功能照常服务）⇒ 比没改更糟。

### 2.16 ⭐ e2e 离线档的 9 条失败（桶 H）—— 闸门口径的实测边界

| 失败 | 实测 | 真相 |
|---|---|---|
| `GET /api/employees`（无 token）期望 401 | **503** | **正确**：闸门**先于鉴权**（停用是部署事实，与权限无关）⇒ 改打**活着的**受保护端点 |
| RBAC 5 条打 `/api/tasks` / `/api/approvals` | **503** | 这些端点**整个被停用** ⇒ HTTP 层打不到 RBAC ⇒ 用**活着的**端点（`/api/documents` / `/api/admin/users` / `/api/observability/autonomy`）**重建等价语义** |
| `/api/approvals/some-sub-path`（GET）期望 503 | **405** | 该路径**只注册了 POST** ⇒ 405 是 HTTP 语义（与停用无关） |
| `/api/employees/some-sub-path`（GET）期望 503 | **404** | 该路径**根本没注册** ⇒ Starlette 在路由匹配阶段就 404 ⇒ **走不到闸门** |

⇒ 后两条**不是闸门的洞**（那些路径本来就不服务任何东西），是**用例探针选错了**
（拿一个虚构路径断言 503 = 守空气）。
⇒ 改写成**枚举真实注册的路由**逐条断言 503（与进程内守卫同款口径，但用
**真实进程 + OpenAPI** ⇒ 守的是「真实部署里每一个端点都被停了」）。

### 2.17 ⭐⭐ 红探针自身的 5 条失效：**「验过了」这句话原本是假的**

跑红探针（`probe_kernel_guards_red.py`）时，**22 条变异里有 5 条没验成**：

| # | 失效形态 | 实测真相 |
|---|---|---|
| 1 | 锚点找不到（2 条） | `ROUTE_TARGETS` 那行加了类型标注、`ToolMessage` 那段被重排 ⇒ **锚点过期**（不是守卫失效） |
| 2 | **「守卫仍然绿」⇒ 守卫是装饰**（2 条） | ① 注入判据放宽后，**恶意样本照样判得 Unsafe** ⇒ 该打红的是**「守卫够窄」**那条；② `tuple(x)` 换成 `list(x)` **仍然是拷贝** ⇒ 破法是**保留原引用** |
| 3 | **假红**（1 条） | 用例 id 少写类名 ⇒ pytest 退出码 **4**（`no tests ran`）⇒ 探针把「**没跑到**」当成「**变红了**」 |

⚠️ 第 3 条最危险：**假红比假绿更坏** —— 假绿是「没人守」，假红是
「**假装验过了**」。⇒ 探针现在显式排除退出码 4 / `no tests ran`，
并把这类情况报成**失败**（`目标用例没跑到`），不是红。

⚠️ 第 2 条的教训：**变异必须真的破坏被测性质**，
不能只是「换个写法」——
`tuple→list` 看着像破坏，实际**拷贝语义还在**，守卫当然绿。
⇒ 变异的判定标准是「**这条性质的逆命题**」，不是「看着像坏代码」。

### 2.18 ⭐ 全量跑红探针（`run_probes_safely.py --all`）—— 又抓出 9 处「探针自身的洞」

`--all` 一共跑了 21 个 `probe_*_red.py`，**9 个红**，**全部不是产品缺陷，
是探针自己过期了/写坏了**：

| 探针 | 表面现象 | 真相 | 处置 |
|---|---|---|---|
| `probe_hitl_fallback_budget_guard_red.py` | 「基线守卫不绿」 | 守的是 `tests/agents/test_diagnostic_budget_guard.py` ⇒ **文件已随旧编排删除** ⇒ `no tests ran` | **整条退役**（性质已由 `tests/kernel/test_kernel_tool_loop.py` + `tests/test_llm_call_budget.py` 接手） |
| `probe_hitl_observability_guard_red.py` | 同上 | 守 `tests/agents/test_hitl_observability_guard.py` ⇒ 已删 | **整条退役**（性质已由 `tests/kernel/test_kernel_interrupt_resume.py` 接手，且 `probe_kernel_interrupt_guard_red.py` **实测能红**） |
| `probe_hitl_retrieval_truth_guard_red.py` | 同上 | 守 `tests/agents/test_retrieval_truth_guard.py` ⇒ 已删 | **整条退役**（引用自洽已由 `tests/kernel/test_kernel_knowledge_budget.py` 接手） |
| `probe_mcp_stdio_timeout_guard_red.py` | 「M5 锚点出现 0 次 ⇒ 守卫链有洞」 | M5 锚的是「MCP 作为**第 5 路检索源**」时的 `call_tool` 调用点 ⇒ **切片 1 已下线该路**（生产召回只剩 vector/bm25/graph）⇒ 性质随功能没了 | **M5 整条退役**（现存两个 stdio 调用点**都已被覆盖**：`call_mcp_tool` → M1–M4、`list_mcp_tools` → M6）；其余 5 条变异**实测全红** |
| `probe_generator_line_ending_guard_red.py` | `FileNotFoundError` | 探针把目标写死成**仓库根相对路径** `backend/scripts/dev/...` ⇒ 用安全包装器（cwd = `backend/`）跑时**自己先崩** | 目标改为**按 `__file__` 解析** + pytest 的 cwd 固定成 backend 根 |
| `probe_slice_ledger_guard_red.py` | 同上 | 同一个 cwd 毛病（目标写死 `backend/scripts/dev/map_mutation_matrix_to_slices.py`） | 同上 |
| `probe_slice1_number_truth_red.py` | 「收尾自检读不到文件 ⇒ 请人工核对」 | 隔离副本在 `finally` 里**已经删掉**了 ⇒ 自检再去读必然读不到 ⇒ **假的**（隔离模式压根没碰工作树） | 自检只在**就地模式**下做；隔离模式改打一行「工作树一个字节都没动」 |
| `probe_slice1_triage_b_red.py` | 「锚点没找到」 | `added_notice_ids` 那行在实施中被重构成局部变量 ⇒ 锚点过期 | 重挂到现写法 |
| `probe_slice1_triage_d_red.py` | ① `OSError: [Errno 22]` 崩在**写产品文件**上 ② 2 条锚点过期 | Windows 文件锁/杀软扫文件时句柄短暂不可用 ⇒ **一次失败就把产品文件留在变异态** | 写文件加重试（`attempts=6`）⇒ 写失败**重试到成功**才算；2 条锚点重挂 |

⚠️ 三条 hitl 探针的教训：**探针也是会腐烂的代码** ——
它守的东西被删了以后，它不会自己闭嘴，只会**永远红**，
而「探针永远红」会被人当成「测试环境坏了」⇒ 慢慢就没人看它了。
⇒ 与变异矩阵同一处置：**性质随功能没了 ⇒ 整条退役 + 原地写明原因 + 指清新守**。

### 2.19 ⭐⭐ **工作区被探针污染过**：一次「早就脏了」的变异

排查 triage_d 的锚点时发现：`app/kernel/graph.py` 里
`state.get("tool_calls_count", 0)` **命中了那条「不安全的 `state.get(k, default)` 形态」**
⇒ 说明工作区**早就**处在某次探针的**变异态**里 ——
那次探针（桶 D 子代理独立跑的那次）**还原步骤抛了异常**，文件留在变异态。

⇒ 症状不是「测试红了」，而是**后面所有测试都在测一个被改坏的产品**。
⇒ 靠 `tests/test_state_get_default_trap.py` 抓住并修回（已改回 `or 0`）。

⚠️ 教训：**安全包装器只保护「它自己跑的那一段」** ——
在它之前就已经脏的工作区，它**看不见**。
⇒ 光有包装器不够：跑完全量之后**必须**再跑一次全量回归，
让守卫去发现「早就脏了」的地方。

⚠️ 另一条纪律（本次顺手补上）：**探针写产品文件必须重试到成功** ——
`OSError: [Errno 22]` 不是「这次运气不好」，是 Windows 的常态。
一次失败就把变异态留在工作树里（本次就是这么发生的）。

### 2.20 ⭐⭐ 最后一块验收：**真模型冒烟**（此前那个文件**根本不存在**）

⚠️ **先说清楚**：台账里写「10 条真实模型冒烟被额度阻塞」⇒ 读起来像
「用例写好了，等额度」——**其实文件都不存在**：
`backend/tests_e2e/test_real_llm_smoke.py` 只在
`tests/test_no_real_llm_calls_in_tests_guard.py` 的豁免表里**预登记**了一行
（「该文件尚未创建（验收阶段才建）」）。
⇒ 「未跑」的真实含义是：**既没写，也没跑**。这一块现在是**补上并跑过**。

**为什么必须有它**：离线档（假 LLM）验的是**契约与装配**；
真模型验的是**行为**——会不会去调工具、会不会追问、多轮记不记得、token 花多少。
规约「待确认的数字」那两条（「token 不高于基线的 60%」「LLM 评审分的下限」）
**唯一的采数来源就是这批冒烟**。

**10 条断言的口径**（哪几条与模型无关 / 哪几条只有真模型能验）：

| # | 断言 | 靠什么确定 |
|---|---|---|
| ① | 答案非空 + `done` 收尾 + 无 error | 协议不变量 |
| ② | **每条**答案都带包里声明的**常驻条款** | 合规层**逐字追加** ⇒ 与模型无关 |
| ③ | 转人工请求 ⇒ 交接文案 + 热线 6000 | 关键词命中**问题**就追加 ⇒ 与模型无关 |
| ④ | 问工单 ⇒ 工单时效条款 | 关键词兜底 ⇒ 与模型无关 |
| ⑤ | 手机号/身份证**不以原文出现** | 脱敏是正则替换 ⇒ 断言「缺席」而非「必须有掩码」 |
| ⑥ | 答案提到保密内容 ⇒ 必须带保密提示 | **条件式**断言（命中的是**正文**，不是问题） |
| ⑦ | 答案里每个 `[n]` 都能在 sources 里找到 | 「引用指向空气」= 产品缺陷；「没有来源」= 环境事实 |
| ⑧ | 答案里没有 ToolMessage 的 repr | `str(ToolMessage)` 会带 `tool_call_id=` |
| ⑨ | 多轮记得上一轮的暗号 | **只有真模型能验**（假 LLM 的剧本根本不看上一轮） |
| ⑩ | LLM 调用次数**有界** + token 落账 | 撞上限而不是无限循环；token 是采数来源 |

⭐ **本文件只在真模型档跑**（`--offline-llm` 整档跳过）：
假 LLM 走脚本剧本 ⇒ 跑出来是「全绿但毫无意义」的**假绿** ⇒ 比不跑更糟。

**实测（三跑）**：
- 第 1 跑：**9 passed / 1 failed** —— 红在 ③「转人工没给交接文案」。
  根因**不是产品缺陷**：那一轮模型**追问**了（`ask_user` → `interrupt`）⇒
  这一轮**本来就没有答案**（SSE 里没有 token 事件）。
- 处置：把「**追问 → 回话 → 拿到答案**」整条 HITL 链当成**一轮**来测
  （真人就是这么聊的），并把「追问了几次」记进账目。
  ⚠️ 这条修正很关键：不修的话这条用例会**时绿时红** ——
  而「时绿时红」的守卫会让人怀疑产品，而不是怀疑用例。
- 第 3 跑：**10 passed**（136s）。

**顺带暴露的两条事实**（都是「之前没人测过才知道」的那种）：

1. ⭐ **真模型在检索恒空时会把工具步预算用满** ——
   本次 10 次 LLM 调用（撞的是 `AGENT_MAX_TOOL_STEPS=12` 的上限）。
   根因不是内核：**包语料没进索引** ——
   `app/kernel/importer.py::import_pack_documents` **没有任何生产调用方**
   （只在测试里被调过；§2.3 已登记这条「未跑过」）。
   ⇒ 规约承诺的「典型问答 LLM 调用 = 2 次」**要等语料进索引后才成立**。
   ⇒ 本条的断言因此写成「**有界**」（撞上限，不是无限循环），不是「恰好 2 次」。
2. ⭐ **真模型确实会追问**（第 3 跑里 ⑧ 号用例触发 1 次 interrupt）⇒
   内核的 HITL 链在真模型下**可触发**（离线档的假 LLM 只会照剧本走）。

**账目**（落盘 `docs/baseline/slice1-real-llm-smoke.json`，
`VRSTAFF_SMOKE_REPORT` 可改路径）：
**54 次 LLM 调用 / input 101,568 / output 6,112 token**（11 轮），
单轮 1–10 次调用 —— 这就是「token 不高于基线的 60%」那条的**采数起点**
（基线数在切片 0 决定不采 ⇒ 只能记**绝对值**，比例待基线补齐后再算）。

---

## 3. 尚未完成（切片 1 的剩余部分）

| 项 | 内容 | 阻塞/前置 |
|---|---|---|
| **1.7 切换** | ✅ **已完成**（`32cce86` + `b88b58c` + `d67afbb`） | — |
| **1.8 停用与清理** | ✅ **全部完成**：`06999e0`（停用 503）+ `5b924ad`（前端迁移态）+ `00cca63`（DAG 画布删除）+ `52499da`（**删旧编排 / 画像 / 判定层搬迁 / WeKnora 路删除**）+ 收尾批（测试分诊桶 A–E） | — |
| **1.9 守卫转绿** | ✅ **全部转绿**（实测 15 passed，**0 个 xfail**）：工具结果注入（`31aa3e0`）+ 节点数 ≤3 / LLM 预算 / 领域字面量三条（随 1.8-c 删除自动转绿） | — |
| **验收** | ✅ 后端全量（4 分片全绿）/ e2e 离线 / 前端 vitest+tsc / **真模型冒烟 10 条（10 passed）** 全绿；⛔ **「token 不高于基线的 60%」的基线数仍缺**（切片 0 决定不采）⇒ 冒烟只给出**绝对值**（54 次 LLM 调用 / in 101,568 / out 6,112 token） | 基线数待补（切片 2 或后续） |

### 3.2 ⭐ 删旧编排的拆除面（2026-12-06 只读盘点结论）

盘点方式：`backend\.venv\Scripts\python.exe -c "import app.main"` **实测**启动闭包
（88 个 `app.*` 模块），逐条核对引用方（不是靠猜）。

⭐ **最重要的正面结论**：整个 `app/graph/` 目录**不在启动闭包**里
⇒ 删整个 `app/graph/`（7 文件 ≈ 1.9k 行）**不会**让应用起不来，
只需先摘掉 4 类引用点。

⭐ **最危险的一条**：`app/agents/citation.py` / `tools/registry.py` /
`diagnostic_tools.py` / `evidence_injection.py` / `retrieval_truth.py`
这条链**在启动链主干上**（`api/chat.py:32` 与 `domain/loader.py:230` 是两个入口）
⇒ 必须先摘掉这两个入口再删。

⭐ **判定层的现状与规约有差距**：`app/learn/l5_typed_judgment/` 已存在（7 文件 821 行），
但它是**壳** —— 5 个 demo 全部 import 生产层 `app.agents.judgment`
⇒ 规约说的「判定层整体搬进教学包」**尚未真正完成**（缺自足副本）。

**七批删除顺序**（每批之后 `import app.main` 仍须成功）：

| 批次 | 删什么 | 先改哪些引用方 | 备注 |
|---|---|---|---|
| **0**（前置） | — | `tests/conftest.py` 的桩登记表改成 `app.kernel.*`；建 `app/learn/l5_typed_judgment/_impl/` 自足副本 | 批次 1–6 都依赖这两件前置 |
| **1** | `app/graph/` 全目录（7 文件） | `api/conversation.py:869`、`tasks/runner.py:351,358`、`evaluation/runner.py`、`evaluation/multihop.py`、`evaluation/dispatch_injection.py` | 零启动依赖 ⇒ **收益最大** |
| **2** | `app/agents/` 里只在旧编排内部互引的 11 个（intent/entity/base/answer_prompt/retrieval_args/fusion/business/claim/knowledge/troubleshoot/general + diagnostic*）+ `agents/safety.py` | `api/chat.py:588,1310,1481`、`actions/bus.py:446`、`main.py:255`（deep_employee 预热） | |
| **3** | `agents/citation.py` + `tools/registry.py` + `diagnostic_tools.py` + `evidence_injection.py` + `retrieval_truth.py` | `api/chat.py:32` 换 `app/kernel/knowledge.py` 的 `extract_citations`；`domain/loader.py:230` | **启动链主干** ⇒ 必须先摘入口 |
| **4** | `app/domain/`（loader/spec/profiles/employees_profiles）= Python 画像 | `api/chat.py:42`（`_DOMAIN` 四张表 → 读 `app/packs/`）、`api/profile.py:39`、`retrieval/entity_linker.py:41`、`evaluation/rules.py:22`、`app/config.py` 的 `DOMAIN_PROFILE` 字段 | 切片 1 的**画像退出** |
| **5** | `agents/speculative.py`（投机执行） | `api/autonomy.py:78`、`api/chat.py:1310`、`actions/bus.py:446` | 规约点名要删 |
| **6** | 判定层 `agents/judgment/`(6) + `utils/decision_client.py` + `utils/judgment_thresholds.py` | `retrieval/graph_rag.py:46`、`evaluation/{llm_judge,judgment_bench,rules}.py`、`app/config.py:28`、`app/learn/l5_typed_judgment/l5_0*.py`（改指副本） | ⚠️ `utils/resilience.py` 被 `utils/llm.py` 共用 ⇒ **不能**随判定层一起删 |
| **7**（切片 2，非本次） | `agents/employees.py` + `employee_prompt.py` + `deep_employee.py`、`domain/employees.py` + `employees_profiles/` | `tasks/handoff.py:41`、`api/tasks.py`、`api/chat.py`、`tasks/display.py` | 岗位绑定属切片 2 |

⚠️ **引用面规模**：共 **121 个文件**引用旧编排（tests 107 + scripts/dev 13 + tests_e2e 1）。
⇒ 删除不是「删几个文件」，而是**同时下线一批只服务于旧编排的守卫**
（决策 70：守卫随功能同生共死）—— 这部分工作量与删除本身相当。

### 3.0 1.7 切换的设计要点（已想清楚，实施时按这个做）

**要改的**：`app/api/chat.py` 的流式路径改指 `app/kernel/`。
旧文件里与**意图/角色**绑死的东西（`ROLE_MAP`、`STEP_INFO`、按 `intent` 分流的
事件）随决策 10 一起消失 —— 不留"新旧两套"的中间态。

| 事项 | 做法 |
|---|---|
| 图入口 | `await get_kernel_graph_async()`（`app/kernel/router.py`）；旧 `app/graph/router.py` 在 1.8 删 |
| 初始状态 | `create_kernel_state(...)`（**22 键**），旧 `create_initial_state`（32 键）在 1.8 删 |
| token 流 | ⭐ **难点**：内核的 `agent` 节点会调模型**两次**（先要工具、再收尾作答），只有**第二次**的正文该流给用户。<br>⇒ 用 `graph.astream(stream_mode="messages")`，按 `metadata["langgraph_node"] == "agent"` 过滤，**并**把带 `tool_call_chunks` 的那一步的正文**丢弃**（工具步的正文不是答案）。<br>⚠️ 这一条必须配一条守卫（"工具步的正文没有流给用户"），否则症状是"用户先看到一段半截的思考，再看到答案"。 |
| 工具时间线 | `step` 事件载荷改成 `{stage, name, detail, ms}`（决策 11）：`stage ∈ {tool_call, tool_result, identity, notice}`。数据来自 state 的 `tool_events`（内核已产出）。 |
| 引用来源 | `sources` 事件用 state 的 `citations` + `retrieval_results`（内核已产出 `extract_citations`） |
| 中断与恢复 | `ask_user` 在工具里 `interrupt()` ⇒ 图抛 `GraphInterrupt`；SSE 发 `interrupt` 事件；用户下一条消息用 `Command(resume=...)` 恢复（**1.7 必须实测这条**，见 §2.1） |
| 历史 | 请求体不变（`history` 字段仍在前端累积）；内核按 `HISTORY_MAX_TURNS` / `HISTORY_CHAR_BUDGET` 自己截断与压缩 |
| 脱敏/条款 | 合规层在 `safety` 节点内跑完，最终消息**已带**条款 ⇒ SSE 直接发最终消息，不需要前端再拼 |

**别忘了**：假 LLM 的 `DEFAULT_SCRIPTS` 要补 5 个内核工具名
（`knowledge_search` / `document_read` / `graph_query` / `ask_user` / `transfer_to_human`）——
切片 0 已核实**必须补**，否则匹配不上会**静默回落纯文本**（离线档"看起来绿"，
实际根本没走工具）。

#### 3.0.1 ⭐ 2026-12-06 读码确认的事实（实施 1.7 时可直接照做）

| 事实 | 出处 | 对 1.7 的含义 |
|---|---|---|
| 内核 `tool_events` 已按决策 11 的形状产出：`{stage: tool_call/tool_result, name, detail, ms}` | `app/kernel/graph.py:228` / `:257` | `step` 事件**直接透传**即可，不必在 API 层再拼 |
| 内核 `citations` 由 `safety` 节点产出（`extract_citations`） | `app/kernel/graph.py:364` | `sources` 事件的数据源已就绪 |
| 内核答案在 `messages` 里（**没有** `agent_outputs["final"]`） | `app/kernel/graph.py:358`（safety 用同一 id 原地替换） | ⭐ 取答案必须改成「读 `messages[-1]`」，沿用旧的 `agent_outputs` 取法会拿到空串 |
| `ask_user` 的中断载荷是 `{"question": ...}` | `app/kernel/tools.py:154` | 与旧图 `interrupt` 事件的解析逻辑**逐字兼容**，恢复轮代码可留 |
| `transfer_to_human` 落在 `safety_checks.transfer_requested` | `app/kernel/graph.py:283` | `transfer` 事件改从这里取，不再从「intent=transfer」推断 |
| ⓘ **内核没有 `transfer_to_employee` 工具 —— 这是**有意**的，不是缺口** | `app/packs/models.py::Employee` 的文档字符串写明：「切片 1 **不绑定** `transfer_to_employee` 工具（没有岗位可转时，绑定一个必然失败的工具比不绑定更糟）⇒ 岗位声明先落盘，切片 2 接身份档时才有读者」 | ⭐ **不要**在 1.7 里"顺手补上"：规约决策 7 的落地被显式推迟到**切片 2**。1.7 的 `current_employee` 只由**请求侧**（`employee_id`）喂 |
| 内核 `current_employee` 只能由**请求侧**（`employee_id`）传入 | `app/kernel/state.py:68` | 员工工作台那条路（1.8 要 503 的）在 1.7 先由请求参数喂身份 |

⭐ **一条纪律（本轮差点踩）**：看到「规约说要 X，代码里没有 X」时，
先找「有没有人**有意**不这么做」的**记录**，再判定是不是缺口。
本轮我一度把「内核没有 `transfer_to_employee`」写成「1.7 前必须补」，
而 `app/packs/models.py` 里就写着它是**显式推迟到切片 2** 的决策
⇒ 差点把一个**有意的设计**当成**待补的缺口**改掉。
⇒ 台账里凡是「缺口」字样，都必须能指到**记录**（代码注释 / ADR / 规约条目），
不能只凭「代码里没有」。

**受影响面清单**（1.7 会红的测试/前端，提前知道才不会以为「莫名其妙」）：

| 类别 | 文件 | 为什么受影响 |
|---|---|---|
| 后端 SSE 测试 | `tests/test_sse_thinking_detail.py`、`tests/test_sse_real_streaming.py`、`tests/test_sse_employee_events.py`、`tests/test_sse_node_output_unwrap.py` | 断言的是**旧节点名**（`intent_recognition` / `safety_compliance` / `answer_fusion`）与 `STEP_INFO` 闸门 |
| 前端 | `frontend/src/stores/chatSseReducer.ts`（`case 'step'` / `case 'role'`）、`frontend/src/components/ThinkingProcess.tsx` | `step` 载荷换形状 + `role` 事件随「意图与角色不再是概念」下线 |
| E2E | `backend/tests_e2e/test_e2e_chat_sse.py`、前端 `e2e/` | 事件序列断言 |
| 旧图自身 | `app/graph/**`、`app/agents/**` | 1.8 删；1.7 期间仍可用 ⇒ **别在 1.7 里顺手删**（会让旧测试成片变红，且旧图的删除属于 1.8 的账） |

### 3.1 实施期间发现的、必须在 1.7 处理的问题
| # | 问题 | 为什么现在没修 |
|---|---|---|
| 1 | **两套 BM25 重建器共用同一个索引文件**：`app/kernel/importer.py::rebuild_bm25_index`（读包集合 + 用户集合）与 `app/ingestion/ingest.py::_rebuild_bm25`（读 `faqs` + `documents`）写同一个 `settings.BM25_INDEX_PATH` | 旧检索链路在 1.7 之前仍然活着；1.7 必须让摄取管线改用同一个 builder 并删掉 `faqs` 集合，否则两条路互相覆盖索引 |
| 2 | **摄取管线仍写未分包的 `documents` 集合**，而内核读 `{pack_id}__user_documents` | 1.7 切换时一起改；现在改会让旧链路（仍在服务）检索不到用户文档 |
| 3 | **包图谱种子还没进 Neo4j**：`packs/it_support/kg/seed.json` 有数据，但节点属性 `pack_id` 未写入 ⇒ `graph_query` 的 `n.pack_id = $pack_id` 谓词会过滤掉全部 | 需要一个按包写图谱的导入器（与 1.7 的图谱工具接线一起做） |
| 4 | `e2e_retrieval_evidence` 的去留**仍未定** | 规约决策 77 明确"待定"；需在 1.7 决定"E2E 证据通道"是否保留 |
| 5 | 旧 `app/graph/state.py`（32 键）与新 `app/kernel/state.py`（22 键）**并存** | 旧图在 1.8 被删时一起删；并存期间两套 state 各有守卫（旧的扫 `agents/**`+`graph/**`，新的扫 `kernel/**`） |

---

## 4. 验收结果

| 检查 | 结果 |
|---|---|
| `pytest tests/`（后端全量，4 进程分片 `run_tests_safe.ps1`） | ✅ **全绿**（4 个分片 exit=0）：core **2954 passed / 5 skipped / 1 xfailed**（17m45s）+ evaluation 89 + learn12 51 + learn345 168 = **3262 passed / 0 failed**（首跑唯一 1 红是 README 计数吹大 ⇒ 刷新后复跑整轮全绿） |
| `mypy`（`backend/app`，121 文件） | ✅ **Success** —— 本轮修掉 3 处切片 1 遗留的真 bug（见 §4.2） |
| `ruff check app tests scripts` | ✅ **All checks passed** |
| `verify_e2e_catches_regressions.py --check-anchors` | ✅ **942 条，锚点全部恰好命中 1 次**（收尾前是 7 处失效） |
| `ci_timeout_budget.py check` | ✅ 预算与上限自洽（`entries` 1215 → **942**，`timeout-minutes` 不动 —— 上限是 deadline 不是目标） |
| 后端覆盖矩阵守卫（scope + case coverage + 前端 + 还原范围） | ✅ **41 passed**（收尾前 3 红 211 项过期登记） |
| 前端 `vitest run` | ✅ **119 文件 / 1068 用例全绿**（204s） |
| 前端 `tsc --noEmit` | ✅ **零类型错误**（退出码 0） |
| e2e 离线档 | ✅ **54 passed / 23 xfailed / 0 failed**（113s） |
| 红探针全跑（`run_probes_safely.py --all`） | ✅ **23 个探针全部通过，产品文件已确认还原**（修完 9 处探针自身缺陷后复跑；见 §2.17–§2.19） |
| `scan_secrets.py` | ✅ 本轮未新增凭据 |
| ⛔→✅ 真实模型冒烟（10 条） | ✅ **10 passed**（136s，MiniMax-M3 真模型）—— 此前**文件都不存在**（只有一条预登记），见 §2.20；账目：54 次 LLM 调用 / input 101,568 / output 6,112 token |

### 4.1 ⭐ 收尾批修掉的 3 处**真 bug**（mypy 全量门禁揪出来的）

| # | 症状 | 根因 | 处置 |
|---|---|---|---|
| 1 | `api/chat.py::_transfer_payload("", reason=...)` | 同一个参数**既位置传又关键字传** ⇒ 运行期 `TypeError`（转人工路径整个炸） | 只传关键字 |
| 2 | `api/chat.py::extract_citations(answer)` 少传参数 | 少传一个必需参数 ⇒ 运行期 `TypeError`（引用编号提取整个炸） | 改为正则抽编号 |
| 3 | `kernel/graph.py` 的 `result` 变量名 | 与 `result` 形参撞名（mypy `no-redef`） | 重命名为 `tool_result` |

⭐ 这三条**都不是 mypy 的洁癖**：前两条是**运行时必炸**的路径（只是测试没覆盖到那条路）。
⇒ 教训：**类型门禁能抓到「运行期才炸」的错** —— 切片 1 的删除面把大量调用点搬了家，
这类「参数对不上」的错只有门禁会报。

### 4.2 ⭐ 收尾批修掉的 2 处**产品缺口**（桶 D 报上来的）

| # | 症状 | 根因 | 处置 |
|---|---|---|---|
| 1 | **每条正常答案都被记成「未解决」** | 「未解决」判定看的是**加了条款之后**的正文 ⇒ 包常驻条款里的「联系运维」与 `unresolved_keywords` 撞车 | 改为只看**上游正文**（加条款前）⇒ 10 条 `test_unresolved_counter` 全绿（原先是 2 条 strict xfail） |
| 2 | 「连续 3 轮未解决 ⇒ 转人工」**根本没接线** | 阈值 `settings.UNRESOLVED_TRANSFER_THRESHOLD` 定义了但 `safety_node` 没读 | 在 `safety_node` 里接线（达标再过一遍合规层触发转人工，**幂等**） |

⭐ 缺口 1 的教训：**「判据关键词」与「声明文案」住在同一个字符串里** ⇒ 声明会撞词。
⇒ 「未解决」必须只看**模型给的正文**，不能看**我们自己加的条款**。

## 5. 人工确认项

| # | 事项 | 状态 |
|---|---|---|
| 1 | 凭据吊销/轮换 | ✅ **不需要** —— 本轮未新增任何凭据；`.env.example` 的 4 枚 `sk-…` 经核实是占位符 |
| 2 | 包图谱种子进 Neo4j（§3.1 第 3 条）需要真实 Neo4j 在位 | ⏳ 待验收（切片 2） |
| 3 | 10 条真实模型冒烟 | ✅ **已补上并跑过**（§2.20）：文件此前不存在，2026-12-06 补写后 **10 passed**（MiniMax-M3 真模型，136s）；账目落 `docs/baseline/slice1-real-llm-smoke.json`（54 次 LLM 调用 / in 101,568 / out 6,112 token）。⛔ **仍缺**：「token 不高于基线的 60%」的**基线数**（切片 0 决定不采）⇒ 现在只有绝对值，比例待基线补齐后再算 |
| 3b | ⭐ **包语料没进索引**（§2.20 实测暴露） | `app/kernel/importer.py::import_pack_documents` **没有任何生产调用方**（只有测试调过）⇒ 新部署里内核检索恒空 ⇒ 真模型会反复检索、把工具步预算用满（实测 10 次 LLM 调用）。规约承诺的「典型问答 2 次 LLM」要等语料进索引后才成立 | ⏳ **未修**（属「文档导入管线」，规约 §136 列为「不动的部分」）⇒ 建议切片 2 接线（启动期或 seed 期，**指纹幂等**） |
| 4 | `shard_seconds` / `baseline_seconds` 仍是上一轮全量的实测值 | ⚠️ 本轮**没跑全量变异轮**（变异矩阵已冻结且从 PR 门禁摘掉）⇒ 不许手抄冒充实测；下一轮全量实跑后由 `ci_timeout_budget.py backfill` 回填。摘条**只减条目** ⇒ 旧值是**偏保守**的上界 |
