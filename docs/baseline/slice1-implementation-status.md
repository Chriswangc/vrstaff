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
| `pytest tests/`（后端全量，4 进程分片） | ⏳ 见 §4 |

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

### 2.1 ⚠️ **尚未在真实服务上跑过**的部分（代码改了 ≠ 验证过）

| 模块 | 状态 | 风险 |
|---|---|---|
| `importer.import_pack_documents` | ❌ 只测了**指纹**（纯函数），**没有**真的写向量库 | 集合写入、metadata 摊平、BM25 回读都未实测 |
| `importer.rebuild_bm25_index` | ❌ 未跑过 | 索引内容与 `get_bm25()` 的读取口径是否一致未实测 |
| `graph_tool.scope_cypher` | ❌ 未跑过 | Cypher 改写（插 `n.pack_id = $pack_id`）的语法正确性未实测 |
| `knowledge` 的**双集合**召回 | ❌ 未跑过 | 包集合 + 用户集合的合并排序未实测 |
| `ask_user` 的 `interrupt()` 恢复轮 | ❌ 未跑过 | 中断 → `Command(resume=...)` 的接线在 1.7 |

⇒ 这几条**都要在 1.7 接线时**用真实 Milvus / Neo4j 补测，不能靠"代码看起来对"。

---

## 3. 尚未完成（切片 1 的剩余部分）

| 项 | 内容 | 阻塞/前置 |
|---|---|---|
| **1.7 切换** | `api/chat.py` 改指内核图；SSE `step` 载荷改 `{stage,name,detail,ms}`；历史压缩接线到请求路径 | 假 LLM 剧本要补 5 个内核工具名（切片 0 已核实**必须补**，否则静默回落纯文本） |
| **1.8 停用与清理** | 员工对话/任务/名册/办公室/审批 → 503 `{error:"migrating", slice:1, restore_in:...}`；前端迁移态；删旧编排、判定层搬进 L5 | DAG 画布删除**已完成**（提交 `00cca63`） |
| **1.9 守卫转绿** | 节点数 ≤3 / LLM 预算 / 领域字面量 / 工具结果注入；黄金集字段迁移；4 处数字守卫同步 | 依赖 1.7 接线 |
| **验收** | 全量 + e2e 离线 + 10 条真实模型冒烟 | 需本地 Milvus / Neo4j / 模型在位 |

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

### 3.1 实施期间发现的、必须在 1.7 处理的问题
| # | 问题 | 为什么现在没修 |
|---|---|---|
| 1 | **两套 BM25 重建器共用同一个索引文件**：`app/kernel/importer.py::rebuild_bm25_index`（读包集合 + 用户集合）与 `app/ingestion/ingest.py::_rebuild_bm25`（读 `faqs` + `documents`）写同一个 `settings.BM25_INDEX_PATH` | 旧检索链路在 1.7 之前仍然活着；1.7 必须让摄取管线改用同一个 builder 并删掉 `faqs` 集合，否则两条路互相覆盖索引 |
| 2 | **摄取管线仍写未分包的 `documents` 集合**，而内核读 `{pack_id}__user_documents` | 1.7 切换时一起改；现在改会让旧链路（仍在服务）检索不到用户文档 |
| 3 | **包图谱种子还没进 Neo4j**：`packs/it_support/kg/seed.json` 有数据，但节点属性 `pack_id` 未写入 ⇒ `graph_query` 的 `n.pack_id = $pack_id` 谓词会过滤掉全部 | 需要一个按包写图谱的导入器（与 1.7 的图谱工具接线一起做） |
| 4 | `e2e_retrieval_evidence` 的去留**仍未定** | 规约决策 77 明确"待定"；需在 1.7 决定"E2E 证据通道"是否保留 |
| 5 | 旧 `app/graph/state.py`（32 键）与新 `app/kernel/state.py`（22 键）**并存** | 旧图在 1.8 被删时一起删；并存期间两套 state 各有守卫（旧的扫 `agents/**`+`graph/**`，新的扫 `kernel/**`） |

---

## 4. 验收结果（待回填）

| 检查 | 结果 |
|---|---|
| `pytest tests/`（后端全量） | ⏳ |
| `make test-safe`（4 进程全量） | ⏳ |
| e2e 离线档 | ⏳（1.8 之后才有意义） |
| `probe_kernel_guards_red.py` | ✅ 8/8 |
| `scan_secrets.py` | ⏳（本轮未新增凭据） |

---

## 5. 人工确认项

| # | 事项 | 状态 |
|---|---|---|
| 1 | 凭据吊销/轮换 | ✅ **不需要** —— 本轮未新增任何凭据；`.env.example` 的 4 枚 `sk-…` 经核实是占位符 |
| 2 | 包图谱种子进 Neo4j（§3.1 第 3 条）需要真实 Neo4j 在位 | ⏳ 待 1.7 |
| 3 | 10 条真实模型冒烟需要本地 Milvus / Neo4j / 模型在位 | ⏳ 待验收 |
