# 切片 1（对话主链路）实施状态

> 规约：`specs/anthropic-alignment-refactor-spec.md`（决策 5~29、42~48、66~78）
> ADR：`docs/adr/0005`（单内核与身份档）/ `0006`（领域包契约）/ `0007`（初始化器 + 工作者 harness）
> 分支：`refactor/slice1-kernel`（基线：`refactor/slice0-baseline` 的 `e12688c`）
>
> ⚠️ 本文件是**实施台账**，不是规约。规约与实现不一致时以实现为准，
> 并回写规约的「对账」小节（切片 0 已建立这个纪律）。
>
> ⭐⭐ **一条过期归因的全局更正（2026-12-08 实测，§2.49(5)）**：
> 本台账**历史轮次**里反复出现的「向量路不可用（本地 4.5GB 嵌入模型未下载）」——
> **结论在当时成立**（评测档的检索确实只走了词法路），但**归因是错的**：
> 模型**早就下载好了**（`settings.MODELS_DIR` 的权重读得动）、Milvus **3.0.2 容器是活的**
> ⇒ 预加载后 `failed_paths` 为**空** ⇒ **向量路本身是通的**；
> 真正关掉它的是**评测档脚本自己的三个开关**
> （`VRSTAFF_PACK_IMPORT_STAGES=bm25` / `VRSTAFF_DISABLE_MODEL_WARMUP=1` / `RERANK_ENABLED=false`）。
> ⇒ **当前口径**一律按 §2.49 更正；**历史轮次的记录保留原样**（它们是当时的记录，
> 不回改历史）—— 读到旧行时请以本条为准。

---

## 0. ⭐ 当前状态（切片 5 · 存储层已迁 PostgreSQL，2026-12）

> 本节是**当前真相源**；下面 §1~§2 的历史轮次记录**保留原样**（含 Milvus / SQLite 字样），
> 读到那些行时请以本节为准。切片 5 的完整作业书见 `docs/baseline/slice5-3-migration-notes.md`
> （迁移期文件，切片 5.5 收口后归档）。

| 项 | 当前真相 |
|---|---|
| 存储层 | **一个 PostgreSQL 17 实例**（容器 `vrstaff-postgres`，宿主端口 15432）装下三样东西：**业务表** + **向量表**（`chunks`，`vector(1024)` + HNSW，pgvector 扩展）+ **LangGraph checkpointer**（`AsyncPostgresSaver`） |
| 向量端口 | `backend/app/retrieval/vector_store.py::PgVectorStore`；定位键 = `(pack_id, collection)` **两列**（不是"集合名拼接"） |
| 业务存储层 | `backend/app/storage/dbx.py`（`dbx.connect()` ⇒ 行式 `Row`，`row[0]` 与 `row["col"]` 都支持） |
| schema 真相源 | **Alembic**（`backend/alembic/`）⇒ 业务模块里**没有 DDL**；新库/旧库升级都要先 `python -m alembic upgrade head`（`./start.sh` 自动跑） |
| 会话记忆隔离 | **thread_id 包前缀**（`{pack_id}:{conversation_id}`，`app/kernel/checkpointer.py::scope_thread_id`）⇒ 切包读不到旧包会话 |
| 检索链路 | 向量(pgvector) + BM25(进程内) + 知识图谱(Neo4j)；⚠️ **同步 saver 在 `astream_events`/`ainvoke` 下直接 NotImplementedError** ⇒ 生产入口一律 `await get_kernel_graph_async()` |
| 测试库 | 单元测试连**独立测试库** `vrstaff_test`（`backend/tests/_pg_isolation.py` 从生产 DSN 派生库名 + 自动建库 + 跑迁移）⇒ **测试不写脏生产库** |
| 退役物 | Milvus（容器 / 内嵌 etcd 自愈 / 探针 / `docker/milvus/`）与 SQLite（业务库 + checkpointer / WAL 工具 / `settings.SQLITE_PATH` / `settings.CHECKPOINT_DB_PATH`）**整体退役**（切片 5.5 已**物理删除**） |
| 测试隔离 | 单元测试连独立库 `vrstaff_test`（`backend/tests/_pg_isolation.py`）+ **每用例清业务表**（`backend/tests/_pg_truncation.py`）；E2E 连 `vrstaff_e2e`（`backend/tests_e2e/_isolated_server.py::e2e_pg_dsn`）；浏览器级 e2e 由 `backend/scripts/dev/prepare_e2e_db.py` 备库 ⇒ **测试不写脏生产库**。⭐ **E2E 每轮先删再建**（`ensure_e2e_database(dsn, reset=True)`）—— admin 种子是「已存在就跳过」（**生产**该有的行为，不能为测试改它）⇒ 旧库里的 admin 带着上一轮的随机密码 ⇒ 登录 401 ⇒ 症状像"服务挂了"；⭐ **两个 E2E 后端进程各占一个库**（默认包 A + 临时 HR 包 B ⇒ 共库会互相覆盖种子密码） |
| Windows 事件循环 | psycopg3 的**异步**驱动不支持 ProactorEventLoop ⇒ 异步池建不起来（`pool initialization incomplete after 30.0 sec`）⇒ **每个**会跑内核/评估的入口都要在**建事件循环之前**切 Selector（`app/loop_policy.py::ensure_selector_loop_policy`；⚠️ 该模块**独立于 `app.storage` 包**，否则 import 它会顺带 import `app.config` ⇒ `settings` 提前快照 ⇒ 离线档的假 LLM base url 失效 ⇒ 静默打真端点） |
| 承重墙 CI（变异矩阵） | 承重墙档 **101 条**（`--suite wall`）⇒ CI 分片 **3 片**（34/34/33，本机实跑 **101/101 全红**）；⭐ **每条变异的实测成本从 9.38s 涨到 32.32s**（迁 PG 后每条用例要连真库建表/迁移）⇒ 2 片口径下最慢片 ×保守系数 8 = **366 分钟 > 平台单 job 上限 360** ⇒ **必须加片**（见 §2.52(1)）；`@budget shard_seconds` = **1401.3 / 1675.4 / 1586.6**（3 片实测）⇒ `timeout-minutes` **225** ≤ 360 ✅ |
| 本轮验收（切片 5 收口） | 后端单测 4 片合计 **0 failed**（A 1006 / B 1287 / C 1141+5skip / D 219 passed）；黄金集 **离线档 48 条门禁通过**（composite 0.9253）＋ **真模型档 48 条门禁通过**（evaluated 41 / interrupted 7 / composite 0.7988 / 条款覆盖 100% / 脱敏率 100%）；后端 E2E **65 passed / 10 skipped**（10 = 真模型档，**本轮已用真 key 转正为 10/10 passed**）；浏览器级 e2e **229 passed / 4 skipped**（4 = 环境事实）；前端 vitest **1089 全绿**；⚠️ 完整账目见 §2.52(5)(6) |
| 仍有效的纪律 | 运行时数据根必须是**稳定的本地盘**（会复位的 USB 外接盘会把数据库拖进重启循环）—— 这条与存储层换成什么无关 |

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
| Checkpointer | `backend/app/kernel/router.py` | 切片 1 当时是 `AsyncSqliteSaver`，库文件按包隔离；⭐ **切片 5 起改为 `AsyncPostgresSaver`**（`app/kernel/checkpointer.py`）+ **thread_id 包前缀**（`{pack_id}:{conversation_id}`）⇒ 见 §0 |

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
| 图入口 | `_get_graph_for_stream` → `app.kernel.router.get_kernel_graph_async()`（切片 1 当时带 `AsyncSqliteSaver`，thread_id=conversation_id；⭐ **切片 5 起是 `AsyncPostgresSaver` + thread_id 包前缀**） | 决策 5 |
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

### 2.21 ⭐ 2026-12-06 第二轮：补齐 verifier 打回的三项

**背景**：切片 1 的 verifier 复核指出 4 个缺口，本轮补掉其中 3 个（可验证的）；
第 4 条（真模型冒烟「1 failed」未定位）被**配额**卡住（§5 第 3c/3d 条）。
另外本轮在核「切片 1 验收第一条」时**又发现一项缺口**（见 (4)）。

#### (1) 「切包不串味」守卫转绿 —— 切片 1 的**验收项**

规约验收表写明：切片 1 的验收 = 「IT 包黄金集通过；LLM 调用预算、节点数、
**切包不串味**三条守卫转绿」。

| 旧状态 | 问题 |
|---|---|
| `backend/tests/test_pack_switch_isolation.py` 是 `@pytest.mark.xfail(strict=True)` | 理由写「需要 `app/packs/loader…`」—— **已过期**（loader 早就存在）⇒ 这条守卫是「自相矛盾的装饰」 |
| 它 `load_pack("packs/hr")` | `packs/hr` **不存在**（规约决策 51 要求的最小包没做） |
| 它 `from app.retrieval import knowledge_search` | 该模块**已随旧编排删除** |

**本轮做了什么**：

1. **新建最小 HR 包** `packs/hr/`（规约决策 51：清单 + 文档 + 岗位 + 安规，
   **无图谱、无 MCP**）+ 3 篇文档（入职流程 / 假期考勤 / 薪酬社保）。
   ⭐ 它的关键词与 IT 包**刻意不重叠** —— 「切包不串味」正是靠这一点证明的。
2. **重写守卫**为外部行为断言（7 条），**摘掉 strict xfail**：
   - 两条：两个随仓库发布的包都在，且 HR 确实是**最小形状**、IT 仍是**全功能参考包**；
   - 两条：导入产物**按包隔离**（各包索引里只有自己的条目 / 两个索引是两个文件）；
   - 两条：检索层**不串味**（**故意把两个包的条目混装进同一个索引**，
     切包后断言只召回当前包的）。
3. ⭐ **顺带修掉一处真串味漏洞**：`app/kernel/knowledge.py::_permitted`
   此前只判「是不是 `pkg_` 开头」，**不判「是不是当前包的」**
   ⇒ `permitted_set=None`（显式不过滤）时，**另一个包的包文档会被召回**
   ⇒ 症状：换包后答案里混进上一个垂类的内容，**且没有任何报错**。
   ⇒ 现在凡是 `pkg_` 开头的文档，一律只认**当前**包的（与 `permitted_set` 无关）。

**守卫自证红**（`backend/scripts/dev/probe_pack_switch_isolation_red.py`，隔离副本模式）：
**6 条变异全部成功变红** —— 归属判定放宽 / 归属判定全放行 / id 不带包 id /
两个包共用索引文件 / lifespan 拆掉接线 / 只在注释里提到导入器。
⚠️ 探针把 pytest **退出码 4（no tests ran）** 判成**失败**而不是红（假红比假绿更坏）。

⭐ **探针当场抓到了自己的一条坏变异**：第 6 条最初只改掉**词法路**那处调用，
向量路那处还在 ⇒ AST 判据照样找到调用点 ⇒ 守卫仍然绿 ⇒ 探针报
「变异后守卫仍然绿 ⇒ 这条守卫是装饰」。
⇒ 这正是「**变异必须破坏被测性质的逆命题**」那条纪律的现场：
`tuple(x) → list(x)` 那种变异打不红任何东西。
⇒ 改成**两处调用一起改**后才真的变红。

#### (2) 规约决策 47 接线：启动期幂等导入包内文档

**旧状态**：`app/kernel/importer.py::import_pack_documents` **全仓没有任何生产调用方**
（只有定义处 + 一条单元测试引用）⇒ 导入器是一段**没人调用的死代码**
⇒ **新部署检索恒空** ⇒ 而「检索恒空」在界面上与「知识库里没有相关资料」**长得一样**
（真模型实测：反复换词再检索，打满工具步上限 ⇒ 10 次 LLM 调用）。

| 改动 | 位置 | 要点 |
|---|---|---|
| 新增「包内文档 → 条目」层 | `app/packs/docindex.py`（新） | ⭐ **不依赖向量库**（包文档是磁盘上的文件）⇒ 最小部署（无向量库、无 4.5GB 模型）也有语料；支持 md/txt/**pdf/docx**（走摄取管线同一个 `parse_document`） |
| 导入器改**两阶段** | `app/kernel/importer.py` | `bm25`（词法）/ `vectors`（语义）各自带指纹；⭐ **向量路失败不阻断词法路**（此前只有一个总闸 ⇒ 向量库一挂，BM25 索引也不写） |
| 启动期接线 | `app/main.py::_import_pack_documents` | 词法路**同步**（服务一开始就绪）、向量路**后台线程**（要加载模型）；阶段由 `VRSTAFF_PACK_IMPORT_STAGES` 控制，⭐ **pytest 进程默认全关**（否则每个 TestClient 启动都写**生产数据目录**） |
| BM25 索引改**合并语义** | `app/kernel/importer.py::rebuild_bm25_index` | 只换掉**本包**的条目，保留种子语料与用户文档 —— 否则整体替换会把它们一起抹掉 |
| 摄取流水线同款隐患 | `app/ingestion/ingest.py::_rebuild_bm25` | 用户上传文档后重建索引时**并入包条目** —— 否则「上传一份文档 ⇒ 包知识从关键词检索里消失」（无报错） |
| ⭐ 修掉一处**串味来源** | `app/kernel/importer.py` | 集合名原来用 `active_collection()`（= **当前激活包**）拼 ⇒ 「给 B 包导入」会写进 **A 包**的集合 ⇒ 改成按 `pack.id` 拼 |
| E2E 环境开启词法路 | `backend/tests_e2e/conftest.py` | `VRSTAFF_PACK_IMPORT_STAGES=bm25` ⇒ E2E 里有**真语料**，真模型冒烟不再必然打满上限 |

**新守卫** `backend/tests/test_pack_import_wiring_guard.py`（10 条）：
⭐ 接线用 **AST 结构检查**（字符串搜会被注释骗过）· 词法路**没有向量库也能跑** ·
幂等（第二次跳过）· pytest 进程默认不导入 · E2E 显式开启。

⚠️ **一条已知限制（不是 bug，是既有安全闸的推论）**：
`app/retrieval/bm25.py::BM25Index.save` 只允许写**配置目录**（= 当前包那个目录）
或**系统临时目录** ⇒ 生产环境下**只能给当前激活包建索引**
（与「一次部署一个包，切包要重启」一致）；给别的包建索引只在测试的临时目录里可行。
⇒ 「切包不串味」守卫正是靠这一点在**临时目录**里造出两个包的索引来对比的。

#### (3) 真模型冒烟的口径（假绿 / 假红）

| 问题 | 处置 |
|---|---|
| 文件头表头写「LLM 调用次数 **≤ 3**」，实际断言是 `calls <= limit + 2`（上界 **14**，读 `AGENT_MAX_TOOL_STEPS`）⇒ 表头**既不是断言也不是事实** | 改成「LLM 调用次数**有界**（上界 = 配置的工具步上限 + 2）」，并加一段「『2 次』是有前提的」说明 |
| 配额耗尽时 7 条 **skip** 与 pass 混在 pytest 摘要里 ⇒ 极易被读成「大部分通过」 | ⭐ skip **逐条记账**（`_QUOTA_SKIPS`）⇒ 会话结束**响亮**汇总 + 写进账目 JSON 的 `skipped_by_quota` / `verdict`；**台账只认 `verdict`** |
| ⭐ **配额耗尽不一定产生 `error` 事件 ⇒ 用例直接红成「假红」** | 老判定只看「SSE 里有没有 error 事件」⇒ 请求在拿到任何内容之前就断掉时（无 token、无 sources）**不 skip** ⇒ 断言「没有答案」而红 ⇒ **环境问题被当成协议失败**。⇒ 改成「① error 收尾 **或** ② 这一轮什么都没拿到」才翻日志；配额痕迹清单按实测原文扩成 8 个（MiniMax 原文「已达到 Token Plan 用量上限…(2056)」**不含** `rate_limit`）。⚠️ 只在「这次请求明显没拿到东西」时才翻日志 ⇒ 早先的配额错误不会把后面真正的失败洗成 skip |
| verifier 那一跑出现「2 passed / 7 skipped / **1 failed**」 | ⛔ **那条失败至今未定位**（配额耗尽叠加未知失败）⇒ 本轮**没复跑**（配额）⇒ 记为「**未跑**」，**不许**写成「已跑过」 |
| ⭐ **推断出的「1 failed」成因，并已修** | 老的配额判定**只看 SSE 有没有 `error` 事件** ⇒ 请求在拿到任何内容之前就断掉时（无 token、无 sources）**不触发 skip** ⇒ 用例直接红成「没有答案」= **假红**（环境问题被当成协议失败） | ✅ **已修**：判定改为「① SSE 以 error 收尾 **或** ② 这一轮什么都没拿到」⇒ 才去翻服务端日志；配额痕迹清单也按实测原文扩成 8 个（MiniMax 的原文是「已达到 Token Plan 用量上限…(2056)」，**不含** `rate_limit`）。⚠️ 只在「这次请求明显没拿到东西」时才翻日志 ⇒ **早先**的配额错误不会把后面真正的失败洗成 skip |

#### (4) ⭐ 本轮又发现：切片 1 验收第一条「IT 包黄金集通过」只做到「契约绿」

规约验收表第 1 行写的是「**IT 包黄金集通过**」。本轮去核这一条，实测结果是**一半**：

| 面 | 状态 | 证据 |
|---|---|---|
| 结构 | ✅ | `python -m app.evaluation.runner --dry-run` → 48 条、ID 唯一、负向用例齐全 |
| 契约 | ✅ | `tests/test_pack_golden_set_contract.py` **8 passed**（形状/类别覆盖≥5 类/脱敏样本非空/转人工落点非空/**期望的条款 id 在包里真的存在**） |
| 动作守门套件 | ✅ | `python -m app.evaluation.runner --suite task` → **9/9**（CI 里就在跑这一步） |
| **48 条内容跑** | ⛔ | 要真模型 + Milvus ⇒ 本轮跑不了（配额 429 / 本地模型未下载） |
| **接线** | ⛔ | `runner.GOLDEN_SET_PATH` = `specs/evaluation-golden-set.json`（**旧口径** `expected_intent`/`must_have_disclaimer`）≠ 包声明的 `packs/it_support/eval/golden.yaml`（**新口径** `expected_notices`/`must_not_include`/`expected_transfer_group`/`expected_redaction`）⇒ **包里那份黄金集没有任何执行器消费** |

⚠️ **「接线」那一格是静默失效**：清单里写着 `eval.golden_set: eval/golden.yaml`，
看着「评估集随包走」已经落地，实际**从来没人跑过那份文件**。

⇒ **本轮不动 runner 的输入源**：改它要连带改 L1/L2 口径与 CI 门禁阈值，
而本轮**跑不了** 48 条来证明 ⇒ 交付一条**无法验证**的评估路径比不交付更糟。
⇒ 缺口用一条 **strict xfail** 显式钉住
（`tests/test_pack_golden_set_contract.py::test_evaluation_runner_consumes_the_pack_golden_set`）：
切片 4 接线后它**转绿即失败** ⇒ 逼着人摘标记，而不是让「预期失败」悄悄变成「永远绿」。
⇒ 归属：**切片 4**（验收表第 4 行明写「评测迁移收尾」）。

> ⭐ **2026-12-06 更新（§2.22）**：上面的「本轮不动 runner 的输入源」这条决定
> **已被本轮推翻并执行** —— 原因是找到了**可离线验证**的路径：
> 新口径的三条判据全是**确定性**的 ⇒ "接线通、断言执行了"可以**不需要真模型**证明
> ⇒ 交付它不再等于"交付一条无法验证的评估路径"。
> ⇒ 切片 4 的「评测迁移收尾」里剩下的只有**真模型档的内容跑**与**删除遗留 json**。

---

## 2.22 ⭐ 2026-12-06 第三轮：把「IT 包黄金集」从"只有契约"接成"真被消费"

§2.21(4) 记的缺口是：**包里的那份黄金集没有任何执行器消费**（清单里写着
`eval.golden_set`，看着"评估集随包走"已落地，实际没人跑过那个文件）。
本轮把它接上了。

### (1) 交付了什么

| 件 | 位置 | 作用 |
|---|---|---|
| 检查层 | **新** `backend/app/evaluation/pack_golden.py` | 加载包黄金集（逐条结构校验，缺字段即抛）+ 新口径的**确定性**判据 |
| 接线 | `backend/app/evaluation/runner.py` | 答案文本套件的输入源 → **包声明的** `eval/golden.yaml`；动作守门套件仍读遗留 json（**两个入口，两个常量**） |
| 门禁 | 同上 | 新增三条指标：**条款覆盖率 / 脱敏率 / 转人工落点**（决策 54） |
| 守卫 | `backend/tests/evaluation/test_pack_golden_checks.py`（新，16 条）+ `backend/tests/test_pack_golden_set_contract.py`（10 条） | 检查层行为 + 接线（**原 strict xfail 转正**） |
| 探针 | **新** `backend/scripts/dev/probe_pack_golden_checks_red.py` | **8 条变异全部自证红**（隔离副本模式，工作树一个字节没动） |
| 跑批脚本 | **新** `backend/scripts/dev/run_pack_golden.py`（`--mode offline\|real`，`--offset/--limit` 可分片）+ 合并脚本 `backend/scripts/dev/merge_pack_golden_slices.py` | 离线档在**没有真模型**的环境里证明"48 条真的跑完了、每条的断言真的执行了"；真模型档给出**内容**指标。⭐ 分片合并**按逐条 id 核对**（48 个 id 一个不多一个不少），指标**按逐条行重算**（不是把分片百分比平均 —— 分母不同的百分比平均没有意义） |

### (2) ⭐ 判据的性质决定它能不能否决

| 指标 | 性质 | 门禁 | 为什么 |
|---|---|---|---|
| 脱敏率 | **确定性**（合规层强制执行） | **一票否决** | 不达标就是产品缺陷 |
| 条款覆盖率 | 模型相关（含**条件条款**，模型不写就没有） | 只报不否决 | 否决它 ⇒ 门禁红的原因指向"模型能力"，排查方向会跑偏 |
| 转人工落点 | 模型相关（模型选组） | 只报不否决 | 同上 |

⚠️ **分母为 0 的指标返回 `None`，不是 0 也不是 100** ——
"没有样本"与"样本全错"是两件事；把脱敏率在"没有脱敏用例"时报成 100%
⇒ 那句"脱敏率 100%"就是一句谎话。

### (3) ⚠️ 本轮踩到的 3 个坑（都记在这，不留给下一个人踩）

1. **`settings` 是 import 期快照** ⇒ "先 import app、再设 `os.environ`"**不生效**
   ⇒ 评估把 checkpointer / 会话库写进了**生产数据目录**
   （实测 `C:/vrstaff-data/packs/it_support/checkpoints.db` 被写脏）。
   ⇒ 修法（写进 `run_pack_golden.py` 的结构里）：
   **先设 env → 再 import app**，并在跑之前**断言**派生路径确实落在临时目录里
   （不落在就中止）。⚠️ E2E 之所以没踩这个坑，是因为它起的是**子进程**
   （env 在进程启动前就位）。
2. **确定性档的权重表里没有 `l3`/`l4`，但合成式仍写死 `weights["l3"]`**
   ⇒ 48 条全部 `KeyError: 'l3'`。
   ⇒ 症状（"全部用例执行失败"）与根因（权重表少两项）**完全不像** ——
   这是本轮最贵的一次排障。修法：合成式改用 `weights.get(layer, 0.0)`。
3. **假 LLM 的兜底回复是"回声提问"**（`（假 LLM）已收到: <问题前 80 字>`）
   ⇒ **关键词覆盖必然偏高**（问题里出现的词就命中）⇒ 该指标在离线档
   **不是内容结论** ⇒ 已写进产物的 `caveats`，不许拿它说事。

### (4) 离线接线档的实测结果（`docs/baseline/slice1-pack-golden-offline.json`）

- **48/48 条跑完**（逐条都有 `新口径` 判定），**0 条执行失败**；
- 门禁 `passed: true`，`veto_reasons: []`；
- 常驻条款覆盖率 100% / 敏感信息脱敏率 100% / 条款覆盖率 100% / 脱敏率 100%（2 条样本）；
- 关键词覆盖均值 **85.1%**、composite 均值 0.9253、**0 条追问轮**；
- 转人工落点 **0%**（3 条样本）—— 假 LLM 不会调 `transfer_to_human`
  ⇒ 这条指标在离线档**没有样本意义**；
- 产物的 `verdict: "wiring_verified_offline"` + `content_concluded: false`
  ⇒ **不许**把这一档说成"黄金集通过"。
  （⭐ 本轮**重跑**过这一档：合并脚本改用 `report_case_view` 后，展示行口径统一。）

### (5) 验收第一条现在的状态

| 面 | 状态 | 证据 |
|---|---|---|
| 结构 | ✅ | `--dry-run` 48 条 + ID 唯一 + 新口径样本存在性 |
| 契约 | ✅ | `test_pack_golden_set_contract.py` **10 passed**（含**接线**那条，已转正） |
| 动作守门 | ✅ | `--suite task` **9/9** |
| **接线 + 断言执行** | ✅ | 离线档 **48/48 跑完**（本轮新增） |
| **48 条内容（真模型）** | ⛔ | 仍需真模型（MiniMax 配额 429）+ Milvus ⇒ 见 §5 第 3d 条 |

---

## 2.23 ⭐ 2026-12-07 第四轮：真模型内容档跑完 + 三处口径收口 + 两处真缺陷

§2.22 把「接线」补齐了，但**内容档**还没跑（当时配额 429）。
本轮配额已恢复 ⇒ **48 条真模型档跑完并合并出总账**；同时把**三处**会让人误读账目的口径收掉，
并修掉**两处**实测撞到的真缺陷。

### (1) 口径收口（本轮改的三处，都是「账目会被读错」那一类）

| # | 问题 | 处置 | 为什么必须改 |
|---|---|---|---|
| 1 | ⭐ **追问轮被当成答案打分** | 新增口径：`ask_user` 中断的那一轮**没有对外答案**（用户看到的是追问，中间那段推理生产路径会丢掉）⇒ 不进覆盖率类指标的分母、**单独计数且可见**（`evaluated_count` / `interrupted_count` / `interrupted_cases`） | 否则门禁在为一条**用户根本没看到**的文本扣分 ⇒ 测错了东西。⭐ **依据是代码，不是推测**：`app/api/chat.py:431-436` —— agent 的消息**带工具调用**时，缓冲的正文被 `pending_text.pop(mid, None)` **丢掉**、**不发 token** ⇒ 那段文字**到不了客户端** |
| 2 | ⭐ **合并脚本自己另算一套指标** | 合并脚本不再自带 `_metrics()`；它把各片的**原始逐条结果**原样喂回 `runner.run_ci_gate`（**唯一口径**）⇒ 总账结论与「一次跑完」同源 | 两份口径必然漂：门禁规则改一处，跑批口径与合并口径说法不同，而读产物的人**看不出哪个是真的** |
| 3 | ⭐ **产物的条数写死 48** | `meta.cases` 改成**实际条数** | 分片跑时这一片只有 16 条 ⇒ 写死 48 会让产物里出现一句谎话 |

顺带两处：追问轮**不再跑 L3/L4**（那两层评的是「答案忠实于检索证据」，而追问轮没有答案 ⇒ 为一条没人看到的文本花真模型的钱）；
进度行里 `composite` 为 `None` 时不再 `:.3f` 格式化（那会让**整条用例被当成执行失败**扔进 errors ⇒ 追问轮彻底消失）。

### (2) ⭐ 48 条真模型内容档的最终数字（`docs/baseline/slice1-pack-golden-real.json`）

跑法：分 3 片（`--offset 0/16/32 --limit 16`）并行跑真模型 ⇒ 按**逐条 id** 核对 48 条齐不齐 ⇒ 合并。

| 指标 | 实测 | 说明 |
|---|---|---|
| **门禁** | ✅ **通过**（`veto_reasons: []`） | 一票否决项：合规声明覆盖率 / 敏感信息脱敏率 / 新口径脱敏率 |
| 合规声明覆盖率 | **100%**（44/44） | 上一轮（旧口径）是 93.8% ⇒ 门禁**红**；本轮绿 |
| 敏感信息脱敏率 | **100%**（44/44） | |
| 条款覆盖率（决策 54） | **100%** | 模型相关 ⇒ 只报不否决 |
| 脱敏率 | **100%**（2 条样本） | 确定性 ⇒ 一票否决 |
| 转人工落点 | **100%**（2 条样本） | 模型相关 ⇒ 只报不否决 |
| 关键词覆盖均值 | **93.2%** | 4 条 <100%：G009 0.5 / G017 0.0 / G023 0.5 / G043 0.0 |
| 包黄金集新口径逐条通过 | **40/44** | 失败的 **4 条全部是 `must_include`（关键词缺失）**：G009 / G017 / G023 / G043 —— **不是**条款/脱敏/落点问题 |
| 已评估 / 追问轮 | **44 / 4** | 追问轮 = G011 / G012 / G042 / G046（都是模型**主动追问**，不是内核缺陷；`pending_question` 都有内容）。⭐ 追问轮的展示行里 `pack_passed` 写成 **`None`**（不是 False）⇒ 读的人不会把 4 条追问轮误数成失败条数 |

⚠️ **边界必须一起读**（写进产物的 `caveats`）：
本地嵌入模型（4.5GB）未下载 ⇒ **向量路不可用** ⇒ 检索只走了词法路（BM25）⇒ 与生产不完全同构；
包图谱种子尚未进 Neo4j ⇒ 图谱路查不到东西。
⇒ 所以这批数字是「**词法路 + 真模型**」下的结论，不是生产全链路结论。

⭐ **三片产物的展示行也已按统一口径重算**（`runner.report_case_view`）——
三片是在那个函数落地**之前**跑的 ⇒ 它们的展示行里追问轮的 `pack_passed` 还是 `False`
⇒ 与总账不一致 ⇒ 用**同一个函数**重算（不是手改数据）⇒ 与"重跑一次"同源。

### (3) ⭐⭐ 本轮发现的一处**评估层真缺陷**：L3 对中文**分词错误** ⇒ 它的分数不是信号

| 层 | 平均分 | 通过 |
|---|---|---|
| L1（规则：声明 / 脱敏） | 0.8636 | 38/44 |
| L2（关键词覆盖） | 0.9318 | 40/44 |
| **L3（RAGAS 启发式）** | **0.2177** | **0/44** |
| L4（真模型判定） | 0.8798 | 42/44 |

⇒ **L3 与 L4 严重矛盾**：同一个答案，真模型判「忠实」给 0.88，启发式给 0.22 ⇒
**问题在 L3 那一侧**，不是答案真的不忠实。

根因（读代码 + 实测对上了）：`app/evaluation/ragas_eval.py` 的三个指标都用
**空白分词**（`sentence.split()` / `question.split()`）⇒ **中文句子没有空白**
⇒ 一整句被当成**一个词** ⇒ `faithfulness` 退化成「整句是否是上下文的子串」
（模型写的归纳句几乎不可能是子串 ⇒ 恒 0）；`answer_relevance` 退化成
「问题整串是否出现在答案里」；`context_recall` 退化成「每行前 15 字是否出现在上下文里」。
⇒ **L3 的三个指标在中文语料上基本失效**，它把 `composite` 拉低
（权重 0.2）⇒ **逐条 `passed`（composite ≥ 0.85）只有 2/44**。

⛔ **本轮没有改 L3**（口径变更属「模型/评测语义」决策，不该由我单方面改）：
台账只写事实 —— **门禁（验收第一条的判据）绿**，而**逐条 composite 不构成有效内容信号**
（L3 那一维坏了）⇒ **不许**用「2/44 逐条通过」或「composite 均值 0.758」说事，
也**不许**用它们说「系统答得不好」。⇒ 归属：切片 4（评测迁移收尾）或独立一轮。
> ⭐ **后续指针（2026-12-07 第五轮）**：这一条**已修**（jieba + 逐内容词命中）⇒ 见 **§2.24**。
> 本段是**第四轮当时的事实**，保留作对照；⚠️ 修复后 L3 均值 **0.5204 / 14/42 通过**、
> 逐条 composite ≥0.85 **22/42** ⇒ 但 **L3 与 L4 实测不相关**（§2.24(5)）
> ⇒ composite 仍**不是**「答案质量刻度」，只是**不再失效**。

### (4) 本轮实测撞到并**当场修掉**的两处真缺陷

1. ⭐ **`graph_query` 的包过滤谓词插进了嵌套表达式里面**（真模型档第 2 片日志抓到）
   - 症状：模型写的 `WHERE any(rel IN r WHERE type(rel) IN [...])` ⇒
     谓词被插成 `any(rel IN r AND p.pack_id = $pack_id WHERE …)`
     ⇒ Neo4j 报 `Type mismatch: expected Boolean but was Relationship`。
   - 根因：`scope_cypher` 找「子句边界」时**不看括号深度** ⇒ 把**嵌套**里的
     `WHERE` 当成了顶层子句边界。
   - 处置：新增 `_paren_depths()` + `_find_clause_boundary()`（只看**顶层**边界）
     ⇒ 守卫 `tests/kernel/test_graph_tool_pack_filter.py` 9 → **11 条**，
     探针 `probe_graph_tool_pack_filter_red.py` 4 → **5 条变异，全部自证红**。
2. ⭐ **`G003` 的空答案**（上一轮内容档里 3 条异常之一）
   - 处置：**单条复跑**（真模型，`--offset 2 --limit 1`）⇒ 答案非空、声明齐备、
     门禁通过 ⇒ 判定为**那一次的偶发模型输出**，**不是**稳定缺陷。
   - ⚠️ 台账不写「已查明根因」，只写「本轮复跑不复现」。

### (5) ⭐ 本轮探针与守卫账（纪律：每条新守卫都要能红）

| 守卫 / 探针 | 条数 | 结果 |
|---|---|---|
| `tests/evaluation/test_eval_interrupted_caliber.py`（新，8 条） | 8 | ✅ 8 passed |
| `probe_eval_interrupted_caliber_red.py`（新） | **7 条变异** | ✅ **7/7 自证红** |
| `tests/evaluation/test_merge_pack_golden_slices.py`（新，8 条） | 8 | ✅ 8 passed |
| `probe_merge_pack_golden_slices_red.py`（新） | **4 条变异** | ✅ **4/4 自证红** |
| `tests/kernel/test_graph_tool_pack_filter.py` | 11 | ✅ 11 passed |
| `probe_graph_tool_pack_filter_red.py` | **5 条变异** | ✅ **5/5 自证红** |

⭐ **探针当场抓到的四件事**（都是「以为验过了，其实没验」）：
1. **我自己的编辑把 `TestGateDenominator` 的类头吃掉了** ⇒ 探针报
   「pytest 退出码 4（no tests ran）⇒ 假红」⇒ 守卫文件里那 3 条其实没被跑到。
   （退出码 4 必须判失败、不能判红 —— 这条纪律又救了一次。）
2. **一条坏变异**：重构后「不屏蔽字符串字面量」不再破坏被测性质
   （子句边界改看深度后，字面量里的关键字**天然**不会当边界）⇒ 探针报
   「守卫仍然绿 ⇒ 这条守卫是装饰」⇒ 把守卫改成**字面量里带括号**的形态
   （`{note:') WHERE'}`）—— 那才是屏蔽字面量**真正**的作用（不改写括号深度）。
3. **「追问轮要不要要求合规声明」这条性质原本没人守** ⇒ 探针打不红 ⇒ 说明它
   **根本没被覆盖** ⇒ 把口径决策抽成纯函数 `runner.scoring_policy()`
   ⇒ 补 2 条守卫 ⇒ 现在三条性质各自都能被打红。
4. ⭐ **合并守卫的三条变异打不红 ⇒ 守卫本身太弱**：
   ① 「少一条也照样出总账」—— 脚本删掉检查后**仍然**拒绝出账（因为后面
   `KeyError` 崩了）⇒ 探针据此判定「变异没破坏被测性质」⇒ 改成
   「缺一条就拿别的顶上」⇒ 那才会真的出一份错账；
   ② 「自己另算一套指标」—— 守卫的数据**全绿** ⇒ 手算口径与 `run_ci_gate`
   **碰巧**给出同一结论 ⇒ 守卫抓不住 ⇒ 守卫里**掺一条不合格用例**才抓得住；
   ③ 「`mode` 写死」—— 探针打的是**混档拒绝**那条 ⇒ 改成打「mode 从各片派生」那条。

---

## 2.24 ⭐ 2026-12-07 第五轮：修掉 L3 的中文分词缺陷 ⇒ composite 从「失效」变「可用（但是混合刻度）」

§2.23(3) 记下了一处**评估层真缺陷**：L3（RAGAS 启发式）用**空白分词**评中文
⇒ 整句被当成一个词 ⇒ 三条指标退化成「整串包含」判断 ⇒ L3 均值 0.2177 / **0 条通过**，
而同批答案的 L4（真模型判定）是 0.8798 / 42 条通过 ⇒ **矛盾在 L3 这一侧**
⇒ **修复前**那批 composite **不构成有效内容信号**（本轮已修 ⇒ 见下）。

本轮把这一维修掉，并**重跑 48 条真模型档**取新数字。

### (1) 处置：换分词 + 换判据形态

| 维度 | 旧实现（中文下失效） | 新实现 |
|---|---|---|
| 分词 | `sentence.split()`（空白分词）⇒ 整句一个词 | **jieba** 切中文（`requirements.txt` 已声明 `jieba>=0.42`）+ 正则取英文/数字词 + **停用词表** + 单字过滤；jieba 不可用时退回 **bigram**（不抛） |
| faithfulness | 「整句是否是上下文的**子串**」⇒ 归纳句恒假 | **逐句**看：这句话的**内容词**有多少能在检索上下文里找到（子串命中） |
| answer_relevance | 「问题**整串**是否出现在答案里」 | 问题的**内容词**有多少出现在答案里 |
| context_recall | 「每行**前 15 字**是否在上下文里」 | 答案的**每条要点**（去 markdown 列表符/编号）里有多少内容词能在上下文里找到 |

⚠️ 口径提醒：`context_recall` 用的是「**答案自身**当参考答案」的代理口径
（真 RAGAS 用参考答案的 claim 分解，本模块没有参考答案）⇒ 已在模块 docstring 写明。
⚠️ 三条指标**换掉了定义** ⇒ **修复前后的 L3 数值不可直接比大小**（口径变了，不是「变好/变坏」）。

### (2) ⭐ 48 条真模型档的**修复后**数字（`docs/baseline/slice1-pack-golden-real.json`）

跑法不变：分 3 片（`--offset 0/16/32 --limit 16`）真模型 ⇒ 按**逐条 id** 核对 48 条齐 ⇒ 合并。

| 指标 | 修复前（§2.23） | **修复后（本轮）** | 说明 |
|---|---|---|---|
| **门禁** | ✅ 通过 | ✅ **通过**（`veto_reasons: []`） | 一票否决项：合规声明覆盖率 / 敏感信息脱敏率 / 新口径脱敏率 |
| 合规声明覆盖率 | 100% | **100%** | |
| 敏感信息脱敏率 | 100% | **100%** | |
| 条款覆盖率（决策 54） | 100% | **100%** | 模型相关 ⇒ 只报不否决 |
| 脱敏率 | 100%（2 样本） | **100%**（2 样本） | 确定性 ⇒ 一票否决 |
| 转人工落点 | 100%（2 样本） | **33.3%**（3 样本） | 模型相关 ⇒ **只报不否决**；本轮有 1 条落错组（G041 转到了 `ops_support`，期望 `helpdesk`）、1 条没转（G042） |
| 关键词覆盖均值 | 93.2% | **91.7%** | |
| 包黄金集新口径逐条通过 | 40/44 | **35/42** | 失败的 7 条：**5 条 `must_include` 关键词缺失**（G017/G023/G032/G040/G043）+ **2 条转人工落点**（G041/G042）—— 都不是条款/脱敏问题 |
| 已评估 / 追问轮 | 44 / 4 | **42 / 6** | ⚠️ 追问轮**名单每轮都不同**（上轮 G011/G012/G042/G046，本轮 G002/G005/G018/G030/G046/G047）⇒ 模型主动追问本身不稳定 ⇒ 台账**不把名单当固定集合**记 |

**分层实测（已评估的 42 条）**：

| 层 | 平均分 | 通过 | 对比修复前 |
|---|---|---|---|
| L1（规则：声明 / 脱敏） | 0.8571 | 36/42 | 0.8636 / 38/44（口径不变，波动来自模型输出） |
| L2（关键词覆盖） | 0.9167 | 37/42 | 0.9318 / 40/44（同上） |
| **L3（RAGAS 启发式）** | **0.5204** | **14/42** | **0.2177 / 0/44** ⭐ **这一维从「恒红」变成「有区分度」** |
| L4（真模型判定） | 0.8629 | 39/42 | 0.8798 / 42/44（同上） |
| **composite** | **0.8088** | 逐条 ≥0.85：**22/42** | 0.758（不可用）/ **2/44** |

⇒ ⭐ **L1/L2/L4 基本不动、L3 大幅抬升** ⇒ 变化确实**只落在 L3 一侧**
⇒ L3 从「**恒红 / 指标失效**」变成「**有区分度的量**」。
⚠️ 但**不许**就此说「矛盾消解、composite 就是答案质量刻度」——
**L3 与 L4 逐条实测不相关（甚至略负）**，详见 §2.24(5)：
composite 仍是「**检索支持度 + 答案质量**」的混合刻度 ⇒ **仍不能单独拿它说「答得好不好」**。

⚠️ **边界（与 §2.23 相同，写进产物 `caveats`）**：
向量路不可用（4.5GB 模型未下载）⇒ 只走词法路（BM25）⇒ 与生产不完全同构；
包图谱种子未进 Neo4j ⇒ 图谱路查不到东西。
⇒ 这批数字仍是「**词法路 + 真模型**」下的结论。

⚠️ L3 仍是**启发式**，不是真 RAGAS（`_evaluate_faithfulness_real` 仍是占位）
⇒ 它衡量的是「**答案的内容词有没有落在检索到的片段里**」，
在**只走 BM25** 的条件下，检索召回本身有限 ⇒ L3 均值 0.52 **不代表答案有一半是编造的**。

### (3) ⭐ 本轮守卫与探针账（纪律：每条新守卫都要能红）

| 守卫 / 探针 | 条数 | 结果 |
|---|---|---|
| `tests/evaluation/test_l3_chinese_tokenization.py`（新） | **13** | ✅ **13 passed**（与既有 `tests/test_ragas_real_impl.py` 合跑 **16 passed / 2 skipped**） |
| `probe_l3_chinese_tokenization_red.py`（新） | **5 条变异** | ✅ **5/5 自证红** |

五条变异分别打：① 分词退化成「整句一个词」（旧实现）② **不过滤停用词**
③ faithfulness 退回整句子串判断 ④ answer_relevance 退回整串包含判断
⑤ context_recall 退回前 15 字判断。

⭐ **探针当场抓出两件「以为验过了，其实没验」**（又一次）：
1. **一条守卫抓不住自己要抓的性质**：停用词守卫原本只含「的/是」，
   而它们是**单字** ⇒ 删掉停用词过滤后仍被 `len(word) >= 2` 挡掉
   ⇒ 探针报「守卫仍然绿 ⇒ 这条守卫是装饰」
   ⇒ 改成多字停用词「可以」，并把变异**收窄**成只删停用词判断
   （不再顺手把单字过滤也删掉 ⇒ 变异只破坏一个性质）。
2. **变异①原来只改 `if _JIEBA_OK:`** ⇒ 兜底分支仍在（bigram）
   ⇒ 仍能分出多个词 ⇒ 打不红 ⇒ 改成**两处编辑**：既关掉 jieba，
   又把兜底分支换成「整句一个词」⇒ 真正还原旧行为。

### (4) ⭐ 本轮**没做**什么（边界写在前面，别让人误读）

- ⛔ **向量路仍未装**（4.5GB 本地模型未下载）⇒ 这批数字仍非生产全链路结论。
- ⛔ **包图谱种子仍未进 Neo4j** ⇒ 图谱路仍未纳入本次评估。
- ⛔ **L3 仍是启发式**（不是真 RAGAS）⇒ 真 RAGAS 接入点保留为占位。
- ⛔ **「token ≤ 基线 60%」的基线数仍缺**（切片 0 决定不采）⇒ 只有绝对值。

### (5) ⭐⭐ 本轮**顺手测出**的一件事：L3 与 L4 **不相关** ⇒ composite 是**混合刻度**

「L3 修好了 ⇒ composite 就是答案质量刻度」这句话**是错的**，实测如下
（42 条已评估逐条配对）：

| 关系 | 相关系数 | 说明 |
|---|---|---|
| L3 总分 ~ L4 总分 | **r = −0.374** | **负相关** |
| L3 的 faithfulness ~ L4（剔除 6 条 `faithfulness == 0` 的用例） | **r = −0.101** | 基本**无关** |
| 按 L3 三等分看各档的 L4 均值 | 低档 0.881 / 中档 0.880 / 高档 **0.828** | L3 最高的那批，L4 反而略低 |

那 6 条 `faithfulness == 0` 的用例是 **G010 / G032 / G039 / G041 / G044 / G045** ——
逐条读答案后确认：它们是**拒答**（越权取源码、绕过鉴权、确认完整卡号）、
**转人工**（G041）、**寒暄 / 自我介绍**（G044 / G045）。
⇒ 这些答案**本来就不该**有检索内容 ⇒ **L3 给 0 是口径使然，不是检索失败**。

⇒ ⭐ **L3 实际衡量的是「答案里有多少内容词能落在检索到的片段里」**（= 可 grounding 率），
**不是**「答案答得好不好」⇒ composite 把「检索支持度」与「答案质量」两件事**加权在一起**
⇒ ⚠️ **composite 只能当混合刻度看，仍不许单独拿它说「答得好/不好」**。
（它现在**可用**了 —— 不再是「指标恒红导致整维失效」—— 但它**不是**质量刻度。）

📌 **留给下一轮的口径候选（本轮不做，因为要改的是「哪一类答案该进分母」，
属于评测语义决策）**：若要让 L3 真正衡量「可 grounding 率」，
得先把「**本就不该有检索内容**」的答案（拒答 / 转人工 / 寒暄 / 自我介绍）
**从分母里摘出去** —— 做法与 §2.23(1) 对追问轮的做法同款
（不进分母，但**单独计数可见**）⇒ 否则这类答案会**结构性拉低 L3**。

---

## 2.25 ⭐ 2026-12-07 第六轮：**切片 2 起步** —— 身份档 + 转接工具 + 恢复名册/办公室

⚠️ **范围声明**：本轮开启的是**切片 2（员工与工具）**的第一块。
下一步范围问题是**超时未答**自动选中的「切片 2」⇒ **未获用户显式确认**，随时可改。
本轮做完的是切片 2 里**可独立验收**的一块：身份档（决策 6/7）+ 迁移期闸门的一半恢复。

### (1) ⭐ 内核第 6 个工具：`transfer_to_employee`（身份切换，决策 7）

| 维度 | 口径 |
|---|---|
| 绑定时机 | **包里声明了岗位才绑** —— 没有岗位时绑一个必然失败的工具比不绑更糟（模型会去调，然后拿到 TOOL_ERROR，白白烧一次工具步） |
| 可转接目标 | **主管**（`current_employee` 空）⇒ 包内**全部**岗位；**员工** ⇒ 本岗位 `handoff_to` 声明的 id（`chief` 是保留 id = 转回主管） |
| 目标不在集合里 | 回 `[TOOL_ERROR]` 并**列出可转接集合** ⇒ **不转接** |
| 转接上限 | 复用 `AGENT_MAX_TRANSFERS`（决策 7：每轮最多 2 次）⇒ 与 `transfer_to_human` **共享**同一个计数（都是「转接」） |
| 成功标记 | `[TRANSFER_EMPLOYEE] to=<id> reason=…` ⇒ `tools` 节点据此写回 `current_employee` ⇒ **同一轮循环的下一步**就以新身份继续（提示与工具都按新身份重建） |
| 解析不出目标 | **不改身份**（宁可不切换，也不要把身份切成空串 = 主管） |

⚠️ **为什么目标集合不是「包内任意岗位」**：否则模型能把用户从「人事专员」直接甩给「财务专员」，
包里声明的 `handoff_to` 职责边界形同虚设。

⚠️ **主管不能转给 `chief`**（`chief` 只在**员工**的 `handoff_to` 里出现）⇒ 主管转给「主管」没有意义 ⇒ `[TOOL_ERROR]`。

### (2) ⭐ 提示按身份重建：段末附「可转接的岗位」（决策 6 第 1 段）

主管段列出包内全部岗位；员工段列出**自己 `handoff_to` 里的岗位**（`chief` 渲染成「chief（主管）」）。
工具指引里那条「什么时候转接」**只在包里声明了岗位时才出现** ——
提示里提到一个**不存在**的工具，模型就会去调它。

### (3) ⭐ 迁移期闸门：**恢复一半**（`DISABLED_PATHS` 少两条）

| 功能 | 切片 1 | **切片 2（本轮）** |
|---|---|---|
| 任务执行 `/api/tasks` | 503 | ⛔ **仍 503**（切片 3） |
| 审批 `/api/approvals` | 503 | ⛔ **仍 503**（切片 3） |
| 名册 `/api/employees` | 503 | ✅ **恢复**（数据源已是领域包 `app/packs/employees.py`） |
| 办公室 `/api/office` | 503 | ✅ **恢复**（同上 + `app/tasks/office.py` 的四态推导） |
| 员工身份对话（`employee_id`） | 503 | ✅ **恢复**（身份档 + 转接工具） |
| 任务身份对话（`task_id`） | 503 | ⛔ **仍 503**（切片 3） |

载荷里的 `slice` 由 **1 变成 2**（= 当前切片号）。

⭐ **守卫从「半边」补成「两边」**：旧守卫只守「停用的必须 503」⇒ 拦不住
「**已恢复**的功能被误加回停用清单」这种回退（症状：用户看到「功能升级中」，而功能其实好了）。
⇒ 新增 `TestRestoredPaths`：**名册 / 办公室 / 员工身份对话不许再是 503**，
且在**真相源层面**断言它们不在 `DISABLED_PATHS` 里。

### (4) ⭐ 本轮守卫与探针账

| 守卫 / 探针 | 条数 | 结果 |
|---|---|---|
| `tests/kernel/test_transfer_to_employee.py`（新） | **20** | ✅ 20 passed |
| `scripts/dev/probe_transfer_to_employee_red.py`（新） | **6 条变异** | ✅ **6/6 自证红** |
| `tests/test_slice1_migration_gate.py`（改口径） | 22 → **25** | ✅ 25 passed |
| `scripts/dev/probe_migration_gate_red.py`（改锚点） | 4 条变异 | ✅ **4/4 自证红** |
| `tests/kernel/test_kernel_tools_contract.py`（改口径） | +1 | ✅ 全绿 |
| `tests/evaluation/test_l3_chinese_tokenization.py`（**+1 条顺序依赖守卫**） | 12 → **13** | ✅ 13 passed（与 `test_ragas_real_impl.py` 合跑 **16 passed / 2 skipped**） |
| `scripts/dev/probe_l3_chinese_tokenization_red.py`（**+1 条变异**） | 5 → **6** | ✅ **6/6 自证红** |

⭐ **探针当场抓到的两件事**：
1. **变异锚点不唯一**：「转接上限失效」那条变异改的是 `if ctx.transfer_count >= ctx.max_transfers:` ——
   而**这个片段在文件里出现两次**（`transfer_to_human` 与 `transfer_to_employee` 各一次）
   ⇒ 替换只改了**第一个**（转人工那条）⇒ 被测性质没被破坏 ⇒ **打不红**
   ⇒ 把锚点扩成**整块 if+return**（两处的 return 文案不同 ⇒ 唯一）。
2. **工具契约守卫的旧名字过期**：`test_transfer_to_employee_is_not_bound_in_slice_one`
   在切片 2 起已经**名不副实**（它守的是「包里没有岗位 ⇒ 不绑」）
   ⇒ 改名并补一条「有岗位 ⇒ 必须绑」。

### (5) ⭐ 顺带修掉的两处**口径漂移**

- `scripts/dev/fake_llm_server.py` 的内核剧本少了一个工具 ⇒ 守卫
  `test_every_kernel_tool_has_a_fake_llm_script` 会红（内核工具名是从**产品源码 AST 抽取**的）
  ⇒ 补 `transfer_to_employee` 剧本 + 新口令 `ERR-E2E-XFER-EMP`
  （⚠️ 与转人工的口令**必须不同** ⇒ 否则一条口令同时命中两条剧本）。
- `tests_e2e/test_e2e_health_auth.py` 里那条「停用端点对无 token 返回 503」打的是
  `/api/employees`（切片 2 起已恢复）⇒ 改打**仍停用**的 `/api/tasks`，载荷 `slice` 期望 1 → 2。

### (6) ⛔ 本轮**没做**什么（切片 2 的剩余部分）

- ⛔ **岗位工具绑定**（决策 6 的「员工只拿本岗位绑定的工具」）**未实现** ——
  `Employee.tools` 字段已存在但还没有读者。
  ⭐ 口径待定：字面读法会让**没声明绑定**的员工**一个工具都没有**（连检索都不行 ⇒ 无法作答），
  而决策 24 的工具表又标了「恒有」的工具 ⇒ 两者需调和。
  **本轮采用的调和方向**（待确认）：员工 = **恒有工具**（检索 / 读文档 / 转人工 / 转接）
  ∪ **岗位声明绑定的领域工具**（包内 MCP，决策 27）⇒ 真正的裁剪留给 2b。
  ⭐ **2b 已落地**（§2.27）：调和后的口径 = 「**恒有工具**（内核，领域无关）
  ∪ **岗位声明绑定的领域工具**（包自带）」，且领域工具**全部经 ActionBus**。
- ⛔ **包内 MCP 与 IT 取证工具进包**（决策 25/27）—— 2b。
- ⛔ **按包写图谱的导入器**（§3.1 第 3 条：包图谱种子的 `pack_id` 没写入 ⇒ `graph_query` 查不到）—— 2c。
  ⭐ **已完成**（§2.26）：`app/kg/pack_importer.py` + 启动期 `graph` 阶段 + 16 条守卫 + 9/9 自证红。
- ⛔ **拓展页只读**（决策 59）—— 2d。
- ⛔ 切片 2 的删除清单（派单/handoff 节点、主管咨询工具、旧员工节点、deepagents 员工、
  Python 岗位 profile、拓展管理写接口、写死的员工美术资产）—— 随对应功能一起删。

### (7) ⭐⭐ **独立复核（verifier 子代理）抓出的一处真缺陷**：L3 分词的**顺序依赖**

派了一个**只读**的 verifier 子代理，按本台账与产物**逐条自己重算**（不看我的说法）。
结论：**1~7 条主张全部成立**（分词实现 / 12 条守卫 / 5/5 探针 / 产物与台账逐条吻合 /
追问轮口径 / L3~L4 相关系数 / 三条验收守卫），**第 8 条部分成立**（工作区当时非 clean ——
那是我在途的切片 2 改动，非它造成）。

⚠️ 但它抓出一处**中等严重度**的真缺陷（此前没人发现）：

> **`app/retrieval/bm25.py` 在 import 期调 `jieba.suggest_freq(...)` 改写**全局**词典**
> ⇒ 同一段文本在「导入 bm25 之前/之后」**分词结果不同**
> （实测 `支付网关支持异步回调`：导入前 `支付/网关/支持/异步/回调`，
> 导入后 `支付网关/支持/异步/回调`）
> ⇒ ① **L3 指标不可复现**（同一个答案的分数取决于「之前跑过什么」）；
> ② 守卫**时红时绿**（顺序依赖；它复现出 `pytest tests/test_llm_call_budget.py
> tests/evaluation/…` ⇒ `1 failed`，单跑 evaluation ⇒ 全绿）。

**处置**：分词改用**自己的 `jieba.Tokenizer()` 实例**（词典独立，不受全局改写影响）
⇒ 指标只取决于文本本身。
**新增**守卫 `test_tokenization_is_independent_of_import_order`（先污染全局词典再断言）
+ 探针第 6 条变异（「分词退回全局 jieba 实例」）⇒ **6/6 自证红**。
复现 verifier 那条组合命令：现在 **17 passed**。

⭐ **教训**：「用现成库」不等于「用现成库的**全局状态**」——
一个模块在 import 期改全局词典，会让**别的**模块的指标变成「取决于 import 顺序」。

### (8) ⛔ 本轮**没跑成**的一件事：48 条真模型档**重跑**（配额 429）

改成分词实现（独立 Tokenizer）后，**上一轮那份 48 条真模型产物对应的就是旧实现**
⇒ 本轮**必须重跑**才能拿到与当前代码一致的数字。
**实测：MiniMax Token Plan 用量上限（HTTP 429「已达到 Token Plan 用量上限」）**
⇒ 三片全部 0 条（`无评估结果`）⇒ 且**失败的重跑把 4 份产物覆盖成了 0 条**
⇒ 已用 `git restore --source=HEAD --` **只还原这 4 份生成产物**（不动任何手写文件）。

⇒ ⚠️ **因此**：`docs/baseline/slice1-pack-golden-real.json` 里的 **L3 均值 0.5204 / 14/42**
是**旧分词实现**下的数字 ⇒ **不许**说成「当前代码的数字」。
（其余各层与门禁结论不受分词影响：L1/L2/L4 不走分词，门禁项也不走。）
⇒ ⏳ **待配额恢复后重跑 48 条并刷新本节数字**（台账 §5 第 6 条）。

---

## 2.26 ⭐ 2026-12-07 第七轮：切片 2c —— **按包写图谱的导入器**

⚠️ **范围声明**：本轮是切片 2 的**第三块**（§2.25(6) 清单里的 2c）。
仍属**未获用户显式确认**的自动选中范围（下一步范围问题超时未答）⇒ 随时可改。

### (1) ⭐ 为什么必须有它：图谱路**从来没有东西可查**

内核的 `graph_query` 早就**按包过滤**（`app/kernel/graph_tool.py::scope_cypher`
插 `n.pack_id = $pack_id`），但**没有任何东西把包里的图谱数据写进 Neo4j**：
旧写入器（`app/kg/builder.py`）写的是 `data/mock/*` 的模拟数据、**不带 `pack_id`**
⇒ 被包过滤**全部挡掉** ⇒ 「图谱路查不到东西」。

⚠️ 这个缺陷**不会自己暴露**：没有报错、没有异常、没有 trace ——
它只是"查不到"，而界面上与"知识库里没有相关资料"**长得一样**
（与切片 1 的包文档导入器同款死代码事故，见 `tests/test_pack_import_wiring_guard.py` 的背景段）。

### (2) 新增 `app/kg/pack_importer.py`

| 性质 | 口径 |
|---|---|
| 真相源 | **包**（`packs/<id>/kg/seed.json`）⇒ 换垂类只改包，不改代码 |
| 白名单 | 来自包的 `kg/schema.yaml`（标签 / 关系类型不在白名单 ⇒ **跳过**并记账） |
| 节点 | 每个节点带 `pack_id`；`SET n += $props` 里**剔掉** `name`/`pack_id`（不许覆盖 MERGE 的键） |
| 关系 | **两端都**限定同一个 `pack_id`（否则会连到别的包的同名节点） |
| 幂等 | 默认**已导过就跳过**（`force=True` 才重写）⇒ 反复起服务不重复写 |
| 清理 | `DETACH DELETE` **只删本包**（`MATCH (n {pack_id: $pack_id})`）⇒ 别的包一点不动 |
| 约束 | 建**复合唯一约束 `(n.name, n.pack_id)`** —— 旧的单列 `n.name` 会让**两个包**里同名节点互相冲突；**尽力**丢掉旧单列约束（拿不到约束名就跳过，不硬来） |
| 降级 | 驱动不可注入 / 连不上 ⇒ **只降级不阻断启动**（最小部署本来就不启 Neo4j，规约决策 50/68） |
| 可测 | `driver=` 参数可注入 ⇒ **守卫用假驱动测**，不用真 Neo4j |

### (3) ⭐ 启动期接线（新增 `graph` 阶段）

`app/main.py::_pack_import_stages()` 的默认值由 `("bm25", "vectors")` 改为
`("bm25", "vectors", "graph")`；新增 `_import_pack_graph()` 并在 lifespan 里
**紧跟** `_import_pack_documents()` 调用。
⚠️ **pytest 进程默认仍一个阶段都不跑**（否则每个 TestClient 启动都写生产数据目录）。

### (4) ⭐ 顺带修掉一处**静默失效**（写守卫时才暴露的）

包 schema 里 `relations:` 写成**单个字符串**（`relations: HAS_FEATURE`）是**合法 YAML**，
但解析处 `list(data.get("relations") or [])` 会把它**拆成字符**
⇒ 白名单变成 `{"H","A","S",…}` ⇒ **每一条关系都被判「不在白名单」**
⇒ **节点照写、关系一条也写不进**（半截图谱，且不报错）。

处置：`app/kernel/graph_tool.py::load_kg_schema` 显式归一化
（单串 → 单元素列表；dict → 取键；`node_labels` 非 dict → `{}`）。
⭐ 真实 IT 包用的是**列表写法**，所以这个坑**本不会**触发 ——
但「合法 YAML 却静默半截失效」正是这类层最典型的坑，值得在**解析层**堵死。

### (5) ⭐ 本轮守卫与探针账

| 守卫 / 探针 | 条数 | 结果 |
|---|---|---|
| `tests/kg/test_pack_graph_importer.py`（**新**） | 16 → **18** | ✅ 18 passed |
| `scripts/dev/probe_pack_graph_importer_red.py`（**新**） | 9 → **10 条变异** | ✅ **10/10 自证红** |

九条变异分别打：节点不带 `pack_id` / 关系只限定一端 / 白名单失效 /
幂等失效 / 清理误删别的包 / 约束退化成单列 / 关系类型被拆成字符 /
lifespan 不调用导入器 / 启动函数里不真的调用导入器；
**第十条**打「节点身份键只认 `name`」（⇒ 错误码整批被跳过）。
⚠️ 探针默认走**隔离副本**（工作树一个字节都不动）。

### (5.1) ⭐⭐ 写守卫时才发现的**第二处静默失效**：节点身份键不止 `name`

用**真包种子**（而不是夹具）跑一遍才发现：IT 包里有 **30 条 `ErrorCode` 节点
用的是 `code` 键**（`{"code": "ERR-SYS5001", ...}`），不是 `name`。
旧写入器也是把 `code` 存进 `name`（`MERGE (n:ErrorCode {name: $code})`）
⇒ 全图谱的身份键都是 `name`。

⇒ 若导入器只认 `name`，这 30 条错误码会被「缺 name」**整批跳过**
⇒ 图谱里查不到任何错误码（且**不报错**）。
处置：身份值按 **`name → code → id`** 取，**统一写进 `name`**，来源键保留为属性。
⭐ 因此补了一条**用真数据兜住夹具**的守卫
（`test_it_pack_seed_has_no_node_without_identity`）——
夹具全用 `name` ⇒ 夹具绿、真包空，这类坑夹具抓不到。

⚠️ 另核实：**种子 207 个节点 / 48 条关系，关系两端**全部**能在节点里找到**
（`Product→Feature` 4 条、`Policy→Product` 3 条、`Product→FAQ` 41 条）；
`ErrorCode` 是**孤立节点**（无关系），不是端点缺失。


### (6) ⛔ 本轮**没做**什么

- ⛔ **包图谱种子没进真 Neo4j**（本地无 Neo4j ⇒ 只用**假驱动**验证语句正确性）。
- ⛔ **接入验收守卫四条**（规约 :437-443）未做 ⇒ 需要「第二个进程 + 临时 HR 包」的
  e2e 基础设施（必须先把 `tests_e2e/conftest.py` 的隔离 env 抽成**可复用模块级函数**，
  否则第二个进程会写生产库）。
- ⛔ 切片 2 的其余块：**岗位工具绑定**（2b）、**包内 MCP 与 IT 取证工具进包**（2b）、
  **拓展页只读**（2d）、**切片 2 的删除清单**。

---

## 2.27 ⭐ 2026-12-07 第八轮：切片 2b —— **包自带工具**（取证工具进包 + 岗位绑定）

⚠️ **范围声明**：本轮是切片 2 的**第二块**（§2.25(6) 清单里的 2b）。
仍属**未获用户显式确认**的自动选中范围（下一步范围问题超时未答）⇒ 随时可改。

### (1) ⭐⭐ 实施前撞到一条**承重守卫**：「只读工具直连 MCP」这条路走不通

第一版设计是「READ 档工具直连 MCP、不经 ActionBus」（对话里没有任务上下文，
硬接 ActionBus 会让工具永远调不通）。写守卫时撞到 **`tests/actions/test_bypass_guard.py`**：

- 它用 AST 扫 `app/` 下**所有**「把 MCP 传输调用包成 LLM 可调用工具」的构造点；
- **未登记的一律算失败**，而豁免登记表 `DECLARED_BYPASSES` **必须为空**
  （`test_no_exemptions_remain`）⇒ 「登记一条豁免」这条出路也被堵死。

⇒ 「只读直连」= 一条未登记的绕过 ⇒ **违反决策 27，也违反一条保留的承重守卫**
⇒ 该设计**作废**，改走下面 (2) 的口径。

### (1.1) ⭐⭐ 第二条承重守卫也打回了第一版：**作用域绑错层**

第一版把「会话作用域」写在**内核**（`app/kernel/pack_tools.py` 里 `with action_scope(...)`），
全量回归时 `tests/actions/test_exit_point_guard.py::test_the_kernel_never_binds_action_scope`
**当场打回**：

> 内核模块里有 action_scope 绑定: ['kernel/pack_tools.py'] —— 内核的 5 个工具全是只读的, 绑了没有意义

⇒ 这条守卫的**理由**（内核 5 个内置工具全是只读）**仍然成立** ⇒
  处置不是「改守卫」，而是**改分层**：
  1. 作用域绑定搬到**动作层**（`app/actions/conversation.py`）——
     归属 / 风险闸 / 审计本来就是动作层的事；
  2. 内核**只给领域工具**套作用域（`invoke_domain_tool`），
     **内置的 5 个只读工具照旧走普通路径** ⇒ 守卫的理由被真正满足，
     而不是靠改字面绕过去。

⭐ 两条守卫生效的顺序值得记：**先撞上 bypass 守卫（否掉「只读直连」），
再撞上出口守卫（否掉「内核绑作用域」）** —— 两次都是**保留的承重守卫**，
说明切片 2 的这条新路必须从「既有承重墙」倒推着设计，而不是先写实现再找解释。

### (2) ⭐ 落地的口径（决策 27 的字面口径**没变**，补一条实现口径）

| 问题 | 口径 |
|---|---|
| 领域工具怎么执行 | **全部经 ActionBus**（走 `mcp_tools_to_langchain` —— 那里才有「风险闸 + 幂等 + 审计」整条链）⇒ 本模块**不自己**构造 MCP 工具（承重守卫因此扫不出新绕过点） |
| 对话里没有任务上下文怎么办 | **会话作用域**的动作上下文（`app/actions/conversation.py::conversation_action_scope`）：归属 id = `conversation:<会话 id>` ⇒ 动作在审计表里**有归属**；READ 档不需要审批；**写操作**在对话里会被风险闸拦下（须走任务流程）⇒ 这是期望行为 |
| 作用域绑在哪一层 | **动作层**（`app/actions/`），内核只调它 ⇒ ⭐ 见 (1.1)：第一版把它放在内核，被一条**保留的承重守卫**当场打回 |
| 工具定义什么时候发现 | **启动期**（决策 28「不做工具定义的懒加载」）⇒ 发现会拉起子进程（~1.2s/server），不能每轮做 |
| 为什么放工作线程 | 发现内部 `asyncio.run(...)`，而 lifespan **在事件循环里** ⇒ 直接调会炸 "loop already running"（且那里 `except: return []` ⇒ **工具会静默消失**） |

⚠️ 这条口径已回写规约的**「对账」小节第 9 条**（规约是真相源 ⇒ 偏差必须回写）。

### (3) ⭐ 交付内容

| 项 | 位置 |
|---|---|
| **IT 取证工具（包自带、只读）** | `packs/it_support/tools/it_forensics.py` —— `search_code` / `read_source_file` / `query_error_code`；**路径受限**（代码仓根由环境变量注入，解析后必须仍在根内）；查错误码读**包内**图谱种子 |
| 包声明 | `packs/it_support/pack.yaml`：`tools.mcp_servers[it_forensics]`（`risk: READ`，脚本路径**相对包根**）＋ 岗位 `it_support.tools: [it_forensics]`；`hr_assistant` **不绑**（用户故事 28） |
| 绑定口径（唯一定义处） | `app/packs/toolbinding.py::allowed_server_ids` —— 主管 ⇒ 全部 server；员工 ⇒ **只有自己声明过的**；未知 server id ⇒ 忽略 |
| 传输配置 | 同上：`server_config` —— 相对 args 解析到**包根**；`command: python` ⇒ 换成**当前解释器**；注入 `VRSTAFF_PACK_ROOT`（模型不可填） |
| 发现 / 装配 | `app/kernel/pack_tools.py` —— `discover_pack_tools`（启动期）、`build_pack_tools`（按身份裁剪）、`set_catalog/get_catalog`（进程内目录） |
| 内核接线 | `app/kernel/graph.py`（agent 节点与 tools 节点**同一套**工具；**只有领域工具**走 `invoke_domain_tool`（带会话作用域），内置只读工具照旧）、`app/kernel/prompt.py`（身份段列出可用的领域工具 / 明说"接不了"） |
| 动作层 | `app/actions/conversation.py`（**会话作用域**的归属上下文） |
| 启动期接线 | `app/main.py::_import_pack_tools`（新阶段 `tools`；**失败只降级**） |

### (4) ⭐ 本轮守卫与探针账

| 守卫 / 探针 | 条数 | 结果 |
|---|---|---|
| `tests/kernel/test_pack_tool_binding.py`（**新**） | **24** | ✅ 24 passed |
| `scripts/dev/probe_pack_tool_binding_red.py`（**新**） | **12 条变异** | ✅ **12/12 自证红** |

十二条变异：岗位绑定被放宽 / 主管拿不到全部 / 未知 server id 也被绑 /
相对路径不解析到包根 / 不换当前解释器 / 不注入包根 /
**包声明的风险档被忽略** / 会话作用域不绑定上下文 /
工具名丢命名空间 / 发现失败不记账 / **包侧**：岗位不再绑定 / **包侧**：脚本路径写错。

⚠️ 探针当场抓到的**两件事**：
1. **`packs/` 在仓库根，不在 `backend/` 下** ⇒ 隔离副本里必须按**仓库根**落盘，
   否则包侧变异直接 `FileNotFoundError`（红因指向"路径缺失"，不是被测性质）。
2. **YAML 重复键**：把 `tools: []` 插在 `handoff_to` 之后，而原有的
   `tools: [it_forensics]` 在**后面** ⇒ YAML 取**后者** ⇒ 变异**看不见**
   （守卫仍绿）⇒ 锚点改成直接替换那一行。

### (5) ⭐ 实测（端到端，不是"应该能跑"）

在**临时数据目录**里真跑一遍包自带工具（经 ActionBus）：

```
RESULT: ERR-SYS5001 / 分类: PAY / 级别: error / 原因: 支付回调签名验证失败 …
```

审计表里那一行（`task_actions`）：

| 列 | 值 |
|---|---|
| `task_id` | `conversation:conv-verify-1`（**有归属**） |
| `server_id` / `tool_name` | `it_forensics` / `query_error_code` |
| `risk_level` / `status` | `READ` / `EXECUTED` |

⇒ 「包带工具给岗位 + 全部经 ActionBus + 对话里可用」三件事**同时成立**。

### (6) ⛔ 本轮**没做**什么

- ⛔ **e2e 没覆盖领域工具**：`VRSTAFF_PACK_IMPORT_STAGES` 在 e2e 里显式是 `bm25`
  ⇒ `tools` 阶段**关着** ⇒ e2e 进程不会拉起子进程（稳定优先）。
  ⭐ 代价：这条能力目前**只有单元级 + 手工端到端**证据，没有 e2e 档证据。
- ⛔ **内置 server（决策 26 的 workspace / shell）没启用**：通路已具备
  （`builtin_server_config`），但**两个随仓库发布的包都没声明它**
  ⇒ 把 shell 交给 LLM 是安全上的重大决定，不该顺手默认开启。
- ⛔ 切片 2 的其余块：**拓展页只读**（2d）、**切片 2 的删除清单**、
  **接入验收守卫四条**（规约 :437-443）。

### (6.1) ⭐ 三条**已量化**的已知边界（写在这里，别等到出事才发现）

1. **风险档必须只有一份**（本轮实测踩到）：`ServerBinding.risk` 与
   `config["risk"]` 曾是两份拷贝 ⇒ 把绑定标成 WRITE 而 config 仍是 READ
   ⇒ **实际按 READ 放行并执行了**。
   ⇒ 风险档现在**只从 `config` 取**（那里才是 ActionBus 真正读的那份），
   并有守卫 + 第 12 条变异盯着（`test_risk_level_has_exactly_one_source`）。
2. **会话作用域下的「需审批」动作会留一条 `PENDING_APPROVAL`**：
   `task_id` 是 `conversation:<会话 id>`，**不是真实任务** ⇒
   切片 3 的审批中心要么过滤 `conversation:%`，要么让会话作用域
   **直接拒绝**需审批动作（EXTERNAL / DESTRUCTIVE）。
   ⭐ 今天**不可达**：两个随仓库发布的包只声明了 `READ` 档
   （`WRITE` 档本就是「可逆写 + 自动执行 + 审计」，实测确认它**会**执行）。
3. **启动期发现的最坏耗时 = 30s × server 数**（`tools/list` 的默认读超时，
   `app/retrieval/mcp_client.py::DEFAULT_READ_TIMEOUT`）：包里的 server
   起不来会**拖慢启动**（发现失败只降级、不崩，但用户会等）。
   ⚠️ 尚未做的是给发现单独设一个更短的上限。


## 2.28 ⭐ 2026-12-07 第九轮：切片 2 的**接入验收守卫四条**（规约 :437-443）

### (1) ⭐ 这一轮把「换一个垂类不改产品代码」从**口号**变成**可执行判据**

规约 :437-443 的四条判据（逐字）：

1. 用最小 HR 包启动，在 Neo4j 未运行时启动成功；
2. 通过 HTTP 接口验证：名册列出的正是包里声明的岗位；HR 文档问题的回答引用 HR 文档并带 HR 的条款；
   包里的脱敏向量在回答里被脱敏；转人工落到 HR 的受理组；
3. 产品代码里对领域包声明的字面量零命中；
4. HR 包由测试夹具在临时目录生成，不改任何产品文件。

⇒ 落成 `backend/tests_e2e/test_e2e_hr_pack_acceptance.py`（**12 条**）+
`backend/scripts/dev/probe_hr_pack_acceptance_red.py`（**6 条变异，6/6 自证红**）。

### (2) ⭐ 落地形态：**第二个后端进程** + **临时目录里的 HR 包**

- 夹具在 `tmp_path` 里生成 `hr_acc` 包（5 篇文档 + 条款 + 脱敏规则 + 受理组 + 岗位）⇒ 判据 4；
- 夹具起**第二个** uvicorn（`VRSTAFF_DOMAIN_PACK` 指向临时包，
  `NEO4J_URI` 指向**不可达端口** ⇒ 判据 1 的前提被钉住，不是「碰巧没起 Neo4j」）；
- ⭐ **自带一个假 LLM**（`scripts/dev/fake_llm_server.py`）⇒ 判据 2 里
  「引用 HR 文档」「转人工落到受理组」两条**依赖模型确实调了工具**，
  真模型的工具选择不确定 ⇒ 断言会随机红 ⇒ 那不是守卫，是 flaky。
  ⇒ 这条守卫在**真模型档与离线档下都确定性成立**，且不烧 token。

### (3) ⭐⭐ 三处**实测**踩出来的坑（都是「看起来像产品坏了，其实是夹具/基建错了」）

1. **BM25 只有一篇文档 ⇒ 检索恒空**（首轮 sources 事件为空）。
   IDF 口径（rank_bm25 的 `BM25Okapi`）是 `log(N-df+0.5) - log(df+0.5)`，
   语料 **N=1** 时所有词的 IDF 都是**负数** ⇒ `search()` 把 `score<=0` 全过滤掉。
   ⛔ 症状极具误导性：日志里那句降级说的是 **vector 路**（Milvus 没起），
   而真因是**词法路**被 IDF 判成零分 ⇒ 排查者会被引向「向量库」的方向。
   ⇒ 夹具包改成 **5 篇**、且提问用只出现在目标那篇的词（df=1 ⇒ IDF 为正）。
2. **隔离实现里 `models/` 被提前建出来 ⇒ junction 建不出来 ⇒ 嵌入模型消失**：
   本轮把「算路径/造 env/起进程」抽到共用模块时，顺手 `mkdir` 了 `models/`；
   而 `models/` 本来是**真实模型目录的链接目标**（Windows: junction）⇒
   `target.exists()` 变真 ⇒ 链接被跳过 ⇒ 6 条 fullstack e2e **当场变红**
   （报错是「嵌入模型本地目录不存在」，看着像模型没下载）。
   ⇒ `models_dir` **故意不建目录**，并在代码里写明为什么。
3. **凭据只能取一次**：`tests_e2e/_test_credentials.py` 的兜底是「一次性 UUID」
   ⇒ 调两次拿到两个不同的值 ⇒ 子进程 seed 的密码与客户端登录用的对不上 ⇒ **401**。

### (4) ⭐⭐⭐ 搬动隔离实现的**副作用**：9 条守卫生效（本轮最贵的一段账）

抽出 `tests_e2e/_isolated_server.py`（两个进程共用一份）之后，全量回归**当场红了 9 条**：

| 红了的守卫 | 为什么红 |
|---|---|
| `test_e2e_path_isolation_guard.py`（3 条） | 这些守卫是 **source-scanning `conftest.py`**（扫 env 字典的键、扫「bm25_index.pkl 只出现一次」）⇒ 实现搬走 ⇒ **扫不到任何东西**（守卫变瞎，而且照样绿） |
| `test_health_semantics_guard.py`（就绪等待要接受 503） | 同上（扫 conftest 里的 `status_code in (200, 503)`） |
| `test_model_local_load_guard.py` / `test_model_preload_gate_guard.py` | 同上（扫 `RERANK_ENABLED` / `MODEL_LOAD_ON_REQUEST`） |
| `test_pack_import_wiring_guard.py` | 同上（扫 `VRSTAFF_PACK_IMPORT_STAGES`） |
| `test_mutation_registry_guard.py` / `test_mutation_shard_guard.py` | 变异清单里有 **5 条锚点**钉在 conftest 的那几行上 ⇒ 锚点命中 0 次 ⇒ **锚点失效的变异 = no-op**（「变异后守卫仍绿」会被误读成「守卫无效」，比没有变异更危险） |

⇒ 处理方式（三条纪律，逐条落实）：

1. **锚点跟着搬家**：5 条变异的目标文件改成 `_isolated_server.py`
   （数据根那条的锚点正则也要改成新形状 `str(paths["root"])`）。
2. **守卫改扫「权威位置」**：新增 `backend/tests/_e2e_isolation.py`
   （`ISOLATION_SOURCE` + `env_dict_keys()` + `paths_key_of()`）⇒
   6 条守卫一律从那里取路径，**不在每个守卫里各写一份**（那会是另一种漂移）。
   ⭐ 守卫的**性质没变**：路径仍然只算一次、env 与命名空间仍须同源
   （现在追到 `paths["<key>"]` 那一层再比）。
3. **不许靠「把守卫改绿」收工**：改完后**重跑变异清单**（子集 11 条）
   ⇒ **11/11 仍自证红**（含搬家的 5 条）⇒ 证明守卫只是「跟着搬家」，不是「被改瞎了」。

### (5) 本轮守卫与探针账

| 守卫 / 探针 | 条数 | 结果 |
|---|---|---|
| `tests_e2e/test_e2e_hr_pack_acceptance.py`（**新**） | **12** | ✅ 12 passed |
| `scripts/dev/probe_hr_pack_acceptance_red.py`（**新**） | **6 条变异** | ✅ **6/6 自证红** |
| `scripts/dev/verify_e2e_catches_regressions.py --only E2E`（**既有**） | 11 条 | ✅ **11/11 仍自证红**（锚点搬家后复跑） |

六条变异：名册混进写死的岗位 / 常驻条款不再补 / 脱敏不再执行 /
转人工受理组写死 / 产品代码里出现包声明的字面量 / **启动期必须连上 Neo4j**。

### (6) ⛔ 本轮**没做**什么

- ⛔ **48 条真模型档仍被配额 429 挡住**（MiniMax Token Plan）⇒
  `docs/baseline/slice1-pack-golden-real.json` 里的 L3 数字**不许**说成当前代码的。
- ⛔ **向量路不可用**（本地 4.5GB 嵌入模型未下载）⇒ 验收守卫走的是
  「BM25 词法路 + 假 LLM」口径。
- ⛔ **包图谱种子没进真 Neo4j**（本地无 Neo4j ⇒ 判据 1 靠「不可达端口」钉住）。
- ⛔ 切片 2 剩余：**拓展页只读（2d）**、**切片 2 的删除清单**。

---


## 2.29 ⭐ 2026-12-07 第十轮：切片 2d —— **拓展页只读 + 包驱动**（规约决策 49 / 65 / 80）

### (1) 这一轮把「拓展管理」从**可写的假开关**变成**只读清单**

旧形态：页面上能新建 / 改绑定 / 改风险档 / 启停 MCP server，数据落在 `extensions` 表；
启动期还有一份**种子**（6 个内置 demo server）自动注册。
⇒ 页面能改的那些东西，**改完不影响任何真实通路**（server 的真身在别处）⇒ 那是**假开关**。

新形态（决策 49 / 65 / 80）：

| 维度 | 旧 | 新 |
|---|---|---|
| 列表来源 | `extensions` 表（数据库） | **领域包**（`pack.yaml` 的 `tools.mcp_servers[]` / `tools.builtin[]`） |
| 写接口 | 新建 / 修改 / 删除 / 启停 | **全部下线**（路由表里只剩「列表」与「探活」） |
| 数据库 | server 定义 + 种子 + 探活结论混在一张表 | 只剩**探活结论**表 `extension_probes`（server_id / status / status_detail / probed_at） |
| 绑定岗位 | `extensions.config.employee_id`（页面可改） | 包的 `employees[].tools`（**只读**） |
| 风险档 | 页面可改的一列 | 传输配置里那**一份**（ActionBus 读的就是它） |
| 状态词汇 | active / inactive / unavailable / error / unknown | **四档**：active / unavailable / error / unknown（**没有 inactive**：没有启停开关能产生它） |

每行显示决策 49 明列的四件事：**server / 绑定岗位 / 风险档 / 探活结果**。
「没探过活」一律显示**未检测**（`unknown`）—— 旧形态在启动期把 status 写死成 `active`，
连不上的 server 也显示「运行中」，那是界面在替系统说谎。

### (2) 落地清单（改 / 删 / 新）

**后端产品代码**

| 文件 | 处置 |
|---|---|
| `app/api/extensions.py` | **整体重写**：路由只剩 `GET ""`、`GET /status`、`POST /{server_id}/test`；新增 `pack_server_rows()`（行 = 包声明）；探活结论落新表 `extension_probes`；保留 `redact_extension_config`（无管理权限拿不到 config） |
| `app/packs/toolbinding.py` | 新增 `bound_roles(pack)` / `server_binding(pack, id)`；⭐ `BUILTIN_SERVER_SCRIPTS` 改成**带风险档**的声明（workspace=WRITE / shell=DESTRUCTIVE） |
| `app/api/tasks.py` | `_employee_capabilities()` 改读包（名册的「绑了哪些 server」不再是数据库视图） |
| `app/actions/resume.py` | `_server_executor()` 改用 `server_binding(get_active_pack(), server_id)`（审批重放链与拓展页**同一份**配置） |
| `app/main.py` | 去掉启动期 DB 种子（不再注册任何 server） |
| `backend/demo_e2e_mcp.py` / `backend/demo_e2e_workspace.py` / `backend/scripts/dev/seed_demo_workforce.py` | **删除**（依赖已下线的种子机制） |

**前端**

| 文件 | 处置 |
|---|---|
| `src/api/extensions.ts` | 删 `createExtension` / `updateExtension` / `deleteExtension`；状态词汇表去掉 `inactive`；`ExtensionItem` 换成包驱动的形状（`builtin` / `risk` / `bound_roles`，无 `enabled` / `created_at`） |
| `src/stores/extensions.ts` | 只剩 `load` 与 `test` |
| `src/components/ExtensionManager.tsx` | **只读清单**：名称 / 绑定岗位 / 风险档 / 状态 / 检测；没有新建·编辑·删除入口 |
| `src/components/extensionStatus.ts` | 四档映射（去掉 `inactive` 分支与 `enabled` 判断）+ 风险档的一句话说明 |
| `src/styles/views/admin.css`、`app.css` | 删 5 条**死规则**（`admin-extension-result-count/card/title/body`、`.fe-input-mono`）—— 写表单没了 ⇒ 这些类没人用；UX-v7 类名登记表同步删 4 条 |

**测试**：`tests/test_extensions_api.py`（重写，14 条）、`tests/test_extension_status_truth.py`（重写，5 条）、
**新** `tests/test_extension_readonly_pack_guard.py`（**10 条**）；**删** `tests/test_extensions_dedup.py`、
`tests/actions/test_demo_mcp_servers.py`；`tests/actions/test_workspace_server.py` / `test_shell_server.py`
改走包机制（造一个声明了 `tools.builtin` 的包，用**产品代码**算传输配置）。

### (3) ⭐⭐ 四条**实测**踩出来的坑（症状都指向别处）

1. ⭐⭐⭐ **风险档被硬编码成 WRITE ⇒ shell 的安全闸失效**。
   `builtin_server_config()` 原来对**所有**内置 server 返回 `risk="WRITE"` ⇒
   `shell`（本该是 DESTRUCTIVE = 每条必审批）会被当成可逆写**自动放行**。
   症状：审批单不生成、shell 命令直接跑 —— 而源码里"风险档"那列看着是对的。
   ⇒ 风险档改为**逐个声明**（`BUILTIN_SERVER_SCRIPTS` 里带 `risk`），
     并由 `test_pack_declared_binding_is_destructive_risk` 钉住。
2. ⭐⭐⭐ **接缝目标消失 ⇒ 闸门不是"失效"，是"崩"**。
   旧接缝指向 `app.api.extensions.list_enabled`；函数随写接口一起删掉后，
   `mock.patch()` 抛的是 **AttributeError**，而 `hermetic()` 只接 `ImportError` ⇒
   用例直接报错 ⇒ 症状是"测试挂了"，不是"闸门没装上" ⇒ 极易被误判成产品坏了。
   ⇒ 接缝换到**包侧**真身 `app.packs.toolbinding.server_configs`，
     `no_extensions()` 更名 `no_domain_servers()`（4 个使用者同步）。
3. ⭐⭐ **打桩点搬家**：动作域（resume / tasks）原本从 `extensions` 表取 server 配置；
   改读包后打桩必须搬到 `app.packs.toolbinding.server_binding`，
   否则审批恢复链在测试里会因"server 不存在"把动作记成 FAILED ——
   症状是"审批闭环断裂"，实际是**打桩没搬**。
4. ⭐⭐ **内置 server 的 id 也变了**：旧 id 是 `workspace_server` / `shell_server`，
   新口径里 server id = **包里声明的 id**（`workspace` / `shell`）⇒
   动作行上的 `server_id` 必须跟着改，否则审批重放按 id 反查不到。

### (4) ⭐ 变异清单：3 处锚点跟着搬家（锚点失效的变异 = no-op，比没有变异更危险）

| 变异 | 旧锚点 | 新锚点 |
|---|---|---|
| 假 LLM 守卫（工具名改成不存在的） | `tool_name="mcp_finance_server_submit_reimbursement"` | `tool_name="knowledge_search"`（finance 剧本已整族删除） |
| MCP 子进程闸门（局部闸门被摘掉） | `with no_extensions():` | `with no_domain_servers():`（接缝换到包侧） |
| 扩展源空态措辞被换成「暂无数据」 | `emptyText="还没有配置扩展源。"` | `emptyText="当前领域包没有声明任何 server。"`（页面不再是配置入口） |

⇒ `--check-anchors`：**942 条全部恰好命中 1 次**。

### (5) ⭐ 假 LLM 的 finance 家族剧本**整族删除**（死剧本比没有剧本更坏）

`mcp_finance_server_*` 三个剧本的**工具已不存在**（注册入口 = 数据库种子，随 2d 下线）
⇒ 剧本永远命中不了 ⇒ 留着会让人以为"审批闭环那条链仍有剧本兜底"。
⚠️ 切片 1 的 triage 记录曾特意保留它们（等"员工工具循环回来"）——
**那个"回来"的真身是包里随包携带的 server**，不是数据库种子里那几个。
⇒ 守卫同步重写：可见名按**包**算（`mcp_{server_id}_{tool}`）、必填参数**从产品代码读**
（内核 = pydantic 模型 / MCP = 函数签名）⇒ 不再手抄名单。

### (6) 本轮守卫与探针账

| 守卫 / 探针 | 条数 | 结果 |
|---|---|---|
| `tests/test_extension_readonly_pack_guard.py`（**新**） | **10** | ✅ 10 passed |
| `scripts/dev/probe_extension_readonly_red.py`（**新**） | **8 条变异** | ✅ **8/8 自证红** |
| `tests/test_extensions_api.py`（重写） | 14 | ✅ 14 passed |
| `tests/test_extension_status_truth.py`（重写，含**真起子进程**的探活） | 5 | ✅ 5 passed |
| `tests/actions/test_workspace_server.py` / `test_shell_server.py`（改走包机制） | 17 | ✅ 17 passed |
| `tests/test_fake_llm_scripts.py`（重写） | 7 | ✅ 6 passed + 1 **显式 skip**（当前剧本表里没有 MCP 家族剧本 ⇒ 无作用对象） |
| `scripts/dev/verify_e2e_catches_regressions.py --check-anchors` | 942 | ✅ 全部恰好命中 1 次 |

八条变异：写路由挂回来 / 产品代码里又写 `extensions` 表 / 启动期又播种 /
列表混入包里没有的 server / 风险档出现第二份 / 绑定岗位与包脱钩 /
前端 API 又出现写调用 / 前端页面又出现写入口。

### (7) ⭐⭐ 全量回归当场红了 **11 条** —— 全是「打桩点没了 / 台账过期」这一类

第一轮全量回归（core 段）红了 11 条，**没有一条是产品逻辑错**，但每一条都指向
同一个根因：**机制换了，依赖旧机制的打桩与台账没跟着搬**：

| 红了的守卫 | 红因 | 处置 |
|---|---|---|
| `test_retrieval_content_integrity.py`（4 条） | 隔离补丁打在 `app.api.extensions.list_enabled` —— **函数已删** ⇒ `AttributeError` | 该隔离本就是为**第五路扩展源检索**（切片 1 已下线）准备的 ⇒ 整条摘掉（检索层现在只有向量/BM25/重排三条后端，上面已逐条隔离） |
| `test_sse_employee_events.py`（1 条） | 打桩 `app.api.extensions.get_by_id` —— 已删 | 搬到 `app.packs.toolbinding.server_binding`（包侧真身） |
| `test_domain_literal_scan.py`（1 条） | 字面量归属表还登记着 `app/api/extensions.py`（那 2 处 demo server 名字随种子下线 ⇒ 命中归零） | 条目摘掉（**台账自己腐烂**也是红） |
| `test_frontend_case_mutation_coverage_guard.py`（2 条） | 前端用例**改名** ⇒ 覆盖矩阵里的 key 对不上 | 矩阵 key 与实测背书产物里的用例名同步改名 |
| `test_frontend_measurement_backing_guard.py`（2 条） | 同上 ⇒ 那条变异名下的实测记录指向了**不存在的用例** | 同步改名 + 重跑 `write-pending`（待补测清单回到 **0 条**） |
| `test_readme_frontend_truth_guard.py`（1 条） | README 的后端用例数（3412）比实收（3376）多 ⇒ **吹大了** | 跑 `python -m scripts.dev.readme_test_counts --write` 刷新 |

⭐ **教训（与 §2.28(4) 同款，但这次是「删机制」的方向）**：
删掉一个机制时，**谁在打桩它、谁在台账里记着它**，都要一起找出来 ——
否则症状是「测试崩了 / 台账过期」，而不是「你删了一个 API」。

### (8) 本轮**实测**的账

| 项 | 结果 |
|---|---|
| 后端全量（4 段：`core` / `evaluation` / `learn12` / `learn345`） | ✅ **3370 passed / 6 skipped / 0 failed**（core 段 3017 passed / 6 skipped / 16:48） |
| e2e 离线档（`pytest tests_e2e -m e2e --offline-llm`，真 uvicorn 子进程 + 真 HTTP） | ✅ **72 passed / 10 skipped / 13 xfailed / 0 failed**（5:11）—— 10 条 skip 是真模型冒烟（离线档跑是假绿）；13 条 xfail 是**切片 3 才恢复**的停用端点（任务 / 审批） |
| 前端 vitest（`npm test`） | ✅ **1070 passed / 0 failed**（119 个文件） |
| `ruff check app tests scripts tests_e2e` | ✅ All checks passed |
| `mypy`（127 个源文件） | ✅ Success: no issues found |
| 变异锚点 `--check-anchors` | ✅ **942 条全部恰好命中 1 次** |
| 2d 守卫 | ✅ 10 passed |
| 2d 自证红探针 | ✅ **8/8 自证红** |

⚠️ **本轮没跑的**：浏览器级 e2e（Playwright，需起完整栈）、48 条真模型黄金集（配额 429）、
向量路（本地 4.5GB 嵌入模型未下载）⇒ 上表所有数字都是「**BM25 词法路 + 假 LLM**」口径。

### (9) ⛔ 本轮**没做**什么

- ⛔ **四个 demo server 脚本**（`backend/mcp_servers/{finance,hr,ops,sales}_server.py`）
  随种子下线后**不再被注册** ⇒ 现在是**无归属的脚本**（`workspace` / `shell` 两个是
  决策 26 的**内核内置 server**，可由包声明启用，但**当前随仓库发布的包都没启用**）。
  ⇒ 待办：把需要的 server 迁进各自的包（`packs/<垂类>/tools/`），或按切片 2 删除清单删掉。
  ⛔ **本轮未替用户做这个产品决定**（给 IT 岗位开 shell 是安全姿态问题）。
- ⛔ **e2e 仍不覆盖领域工具**：`VRSTAFF_PACK_IMPORT_STAGES` 仍是 `bm25`
  ⇒ `tools` 阶段关着 ⇒ 包自带 server 在 e2e 里不会被发现（台账 §2.27(6) 的已知缺口）。
- ⛔ **48 条真模型档仍被配额 429 挡住**；⛔ **向量路不可用**（本地 4.5GB 嵌入模型未下载）；
  ⛔ **包图谱种子没进真 Neo4j**。
- ⛔ 切片 2 剩余：**切片 2 的删除清单**（派单/handoff 节点、主管咨询工具、旧员工节点、
  deepagents 员工、Python 岗位 profile、写死的员工美术资产）。

---

## 2.30 ⭐ 2026-12-07 第十一轮：切片 2e —— **删除清单**（规约 `specs/anthropic-alignment-refactor-spec.md:363`）

### (1) 这一轮把「哪些东西**不许**留在产品代码里」变成**可执行的性质**

规约 :363 给切片 2 列了一份删除清单。删除这件事最容易「**看起来删了**」：

- 文件删了，但某个脚本/测试还在引用它 ⇒ 运行时才炸（或者更糟：被静默跳过）；
- 死旋钮从配置里摘了，但另有一份同义常量在别处；
- 前端不画手绘头像了，但 CSS 里还留着 6 组岗位色 ⇒ **前端仍然知道本产品有哪些岗位**；
- 变异注册表里还有一条锚在**已删文件**上 ⇒ 那条变异是 no-op，
  「注册表全绿」与「那条性质没人守」看起来**一模一样**（静默失效）。

⇒ 所以 2e 不只是「删文件」，还配了**一条新守卫**（`tests/test_slice2_deletion_guard.py`）
+ **一个自证红探针**（`scripts/dev/probe_slice2_deletion_red.py`，7/7 自证红）。

### (2) 2e-1：六个**零读者**死旋钮（`app/config.py`）

判据：**`app/` 下除自身外没有任何读者**的常量才算死旋钮（不是「看着像旧编排」）。

| 旋钮 | 原用途 | 为什么零读者 | 现行口径 |
|---|---|---|---|
| `CHIEF_CONSULT_ENABLED` | 主管↔员工咨询回环开关 | 服务 `consult_<employee_id>` 工具，随旧编排删除 | 内核 3 节点无咨询回环 |
| `CHIEF_CONSULT_MAX_ROUNDS` | 回环轮数上限 | 同上 | — |
| `SUPERVISOR_DIRECT_ROUTE_ENABLED` | 主管直答路由 | 服务 `app/graph/` 的 supervisor | 主管就是「主管身份」，无路由层 |
| `SUPERVISOR_DIRECT_MIN_CONFIDENCE` | 直答置信阈值 | 同上 | — |
| `SUPERVISOR_MAX_HOPS` | 派单跳数上限 | 服务派单/升级判据 | 转接走岗位声明的 `handoff_to`，每轮 ≤2 次 |
| `EMPLOYEE_HANDOFF_STRATEGY` | 转交时机策略（LLM 判岗位） | 服务旧编排的转交半边 | 转接口径 = `handoff_to` + 规约决策 6/7 |

⚠️ **没有动的**：`EMPLOYEE_AGENT_*` / `EMPLOYEE_TOOL_LOOP_*` —— 它们**有真实读者**
（`app/observability/tool_span.py` 仍读）⇒ **不是**死旋钮。

### (3) 2e-2：前端**零岗位专属美术**

| 删掉的东西 | 换成什么 |
|---|---|
| `frontend/src/assets/employees/index.tsx`（5 张按 employee_id 写死的手绘头像） | **确定性 identicon**（FNV-1a + 5×5 镜像网格 + 固定底板） |
| `EMPLOYEE_AVATARS` / `hasHandDrawnAvatar`（注册表与它的查询函数） | 无（前端不再持有任何注册表） |
| `frontend/src/assets/office/people.tsx` 里 6 位按 employee_id 写死的坐姿像 + `OFFICE_PEOPLE` / `officePersonArt()` | **一位「通用同事」**（中性冷灰，不借用任何岗位色） |
| `tokens.css` 里 6 组 `--emp-<岗位>-*` + 4 个悬空头像 token（**21 个死 token**） | 无（岗位色也是岗位专属美术） |

- ⭐ **核心不变量没变**：同一个 `employee_id`，任何会话、任何时刻必须长得一样
  （identicon 早期用 `Math.random()` ⇒ 员工在侧栏和名册卡里长成两个人 ⇒ 用户以为是两个员工）。
- ⭐ 死 token 的复算**必须复刻守卫的三条引用通道**（CSS `var(--x)` / TS `tokens.<camel>` /
  TS 字符串字面量 `--x`）**且 TS 侧也要查 `var(--x)`** —— 第一版漏了 TS 侧 `var()`，
  误报 60 个，实际 **21 个**。
- ⚠️ `npm run gen:tokens` 重生成 `src/theme/tokens.gen.ts`（改完 CSS 必跑，否则 tokens 同步守卫红）。

### (4) ⭐ 2e-2 的**账目同步**（三处；漏一处就红）

前端用例改名 ⇒ **三处**必须同步，否则覆盖矩阵守卫直接报「stale / 未登记」：

| 账目 | 改了什么 |
|---|---|
| 变异注册表 `verify_e2e_catches_regressions.py` | 「员工头像守卫」13 条**整体重写**（3 条锚在被删的 `assets/employees/index.tsx` 上 ⇒ 必须重挂/退役） |
| `backend/tests/data/frontend_case_coverage.json` | `tests/employeeAvatar.test.tsx` 的 13 条用例 ↔ 13 条变异，**一对一** |
| `deliverables/engineering-assurance/8E-frontend-mutation-measurements.json` | 追加 13 条**实测**记录（`batch=2E-avatar`），不是手写的 |

⭐ 13 条新变异**逐条实跑**（`--only 员工头像`）：**13/13 变红**，且每条**只**打红它自己那条用例
（变异与用例**一对一**，没有一条「冒充两件事」）。实测：基线 3.3 秒 / 变异 56.6 秒 / 每条 4.35 秒。

⚠️ **一条性质被从「对比」改成「常数」**：旧用例「兜底头像与手绘头像共用同一块底板」在美术资产退场后
**变成恒真**（只有一块底板）⇒ 没有变异能打红它 ⇒ 改成「**底板几何是常数**」
（`x=1.5 / y=1.5 / w=45 / h=45 / rx=11`，与头像尺寸无关）⇒ 性质不变且可被证伪。

### (5) 2e-3：四个**演示 MCP server**退场（+ 连带处置）

| 文件 | 为什么能删 | 连带处置 |
|---|---|---|
| `backend/mcp_servers/{finance,hr,ops,sales}_server.py` | 「写死的岗位专属工具」—— 与被删的美术资产同一种病；`app/` 内零引用（server 归属已在 2d 搬进包） | 变异/探针/演示数据/浏览器级 e2e 全部改口径（见下） |
| `backend/mcp_servers/_common.py` | 只被那四个 server 用 | — |
| `backend/mcp_servers/state/finance.json`（**未追踪**的运行时文件） | 由被删的 finance server 写 | 浏览器级 e2e 的「效果层证据源」随之消失 |
| `backend/scripts/dev/prune_extensions_dirty_rows.py` | 操作 `extensions` 表 —— 该表**已在 2d 下线** | 删 |
| `backend/scripts/dev/probe_employee_tool_loop.py` | 探的正是「extensions 表里的 server 绑定 + finance 岗位」⇒ 没有对象了 | 删 + **退役 1 条变异** |

⭐ **变异退役是账**：那条变异（`[w5] 出口守卫: 探针脚本直调传输层(绕过 ActionBus)`）
锚在被删的探针上 ⇒ 锚点失效的变异是 **no-op** ⇒ 注册表 **942 → 941**，
`ci.yml` 的 `@budget entries` 同步改 941。
⇒ 「scripts/ 里不许出现传输层直调」这条纪律**仍有人守**：
`tests/actions/test_exit_point_guard.py` 自带 canary 验真（造一个真旁路脚本 ⇒ 守卫必须红）。

⚠️ **连带改口径的四处**（不改就是「引用已删文件」）：

1. `probe_tool_span_latency.py`：采样车辆从演示 server 换成**内核内置**的
   `workspace_server`（read=READ / write=WRITE）与 `shell_server`（bash=DESTRUCTIVE），
   三档风险 × 两种传输的口径不变；
2. `seed_demo_tasks.py`：只给**当前名册**（`it_support` / `hr_assistant`）种演示任务；
3. `frontend/e2e/`：**4 份 spec**（`approvals` / `displayNames` / `permissionVisibility` /
   `taskActionScope`）标 `skip` + 写明原因；夹具 `readFinanceReimbursements()` 与
   `createPendingApproval()` **改成抛错**（不是回空集合 —— 回空集合 = 假绿）；
4. `backend/tests_e2e/test_e2e_approval_loop.py`：原样保留（xfail），头部写明
   「`finance` 岗位与 EXTERNAL 工具已删 ⇒ 切片 3 必须用**包自带写工具**重写」。

### (6) 新守卫与探针账

| 产物 | 条数 | 结果 |
|---|---|---|
| `backend/tests/test_slice2_deletion_guard.py` | **13**（6 条性质 + 6 条反向自检 + 1 条健康态） | ✅ 13 passed |
| `backend/scripts/dev/probe_slice2_deletion_red.py` | **7** 条变异 | ✅ **7/7 自证红** |

⚠️ **记账**：这条守卫**没有**进变异注册表 —— 与 2d 的
`tests/test_extension_readonly_pack_guard.py` 同款做法（靠**探针**自证红，
不进后端矩阵的受管范围 R8）。⇒ `--check-anchors` 的「尚未进变异清单」清单里会有它，
**这是已知且有意的**，不是漏登记。

### (7) ⛔ 本轮的**代价**（必须说清，不能只报「删干净了」）

- ⛔ **当前包没有任何 EXTERNAL 档工具**（只有 READ 档的 `it_forensics`）
  ⇒ 「**等审批**」这一态**种不出**演示数据（原来靠 finance server 的 EXTERNAL 动作）
  ⇒ 演示脚本改成**如实说明**，不编数据；
- ⛔ **浏览器级审批回归（4 份 spec）停用** ⇒ 那条「**没批之前到底有没有执行**」的
  浏览器层覆盖**暂时没有**（**skip ≠ 通过**）；
- ⛔ 四个演示 server 的能力（报销 / 工单 / 线索 / 指标）**整体消失**
  ⇒ 要用得按「**包自带 server**」重做（那是切片 3 的活）；
- ⛔ **内置 `workspace` / `shell` 两个 server 仍默认不启用**（本轮**未替用户**做
  「给 LLM 开 shell」这个安全姿态决定）。

### (8) 本轮**实测**的账

| 项 | 结果 |
|---|---|
| 后端 core 段（`tests/` 去掉 learn + evaluation） | ✅ **3030 passed / 6 skipped / 0 failed**（16:55） |
| 后端 evaluation 段 | ✅ 134 passed（1:08） |
| 后端 learn_l1+l2 段 | ✅ 51 passed |
| 后端 learn_l3+l4+l5 段 | ✅ 168 passed |
| **后端四段合计** | ✅ **3383 passed / 6 skipped / 0 failed**（2d 基线 3370 ⇒ **+13** = 本轮新守卫的 13 条） |
| e2e 离线档（假 LLM，真 HTTP） | ✅ **72 passed / 10 skipped / 13 xfailed / 0 failed**（2:35；10 skip = 真模型冒烟，13 xfail = 切片 3 才恢复的停用端点） |
| 前端 vitest 全量 | ✅ **119 文件 / 1070 tests 全绿**（174s） |
| 前端 tsc（`tsconfig.json` + `tsconfig.tests.json`） | ✅ 两档都无输出 |
| `ruff check app tests scripts tests_e2e` | ✅ All checks passed |
| `mypy` | ✅ Success: no issues found（127 个源文件） |
| 变异锚点 `--check-anchors` | ✅ **941 条全部恰好命中 1 次**（942 → 941：本轮退役 1 条） |
| 2e 守卫 `tests/test_slice2_deletion_guard.py` | ✅ **13 passed** |
| 2e 自证红探针 `probe_slice2_deletion_red.py` | ✅ **7/7 自证红** |
| 13 条头像变异实跑（`--only 员工头像`） | ✅ **13/13 变红**（基线 3.3s / 变异 56.6s / 每条 4.35s），且每条**只**打红它自己那条用例 |
| 前端实测背书 `frontend_case_measurement check` | ✅ 待补测清单与事实一致 |
| 工具耗时探针（改指内置 server 后） | ✅ 5 个采样计划全部 `EXECUTED`（stdio ×3 + http ×2） |

⚠️ **第一次跑红的 2 条要记账**：后端 core 段第一次跑出
`tests/test_mutation_matrix_slice_ledger_guard.py` 的 2 条红
（`test_freeze_doc_total_matches_registry` / `test_freeze_doc_equals_freshly_rendered_markdown`）
—— 原因是 `docs/baseline/mutation-matrix-freeze.md` 是**生成产物**，本轮改了注册表（942 → 941
且重写了 13 条标签）⇒ 冻结台账过期 ⇒ **重生成**（`map_mutation_matrix_to_slices.py --write`）后绿。
⇒ **不是**手改文档糊过去的。

⚠️ **本轮没跑的**：浏览器级 e2e（Playwright，需起完整栈；CI 有 `test-browser-e2e` job）、
48 条真模型黄金集（配额 429）、向量路（本地 4.5GB 嵌入模型未下载）、
包图谱种子进真 Neo4j（本地无 Neo4j）⇒ 上表所有数字都是「**BM25 词法路 + 假 LLM**」口径。

### (9) ⛔ 本轮**没做**什么

- ⛔ **48 条真模型档**仍被配额 429 挡住；⛔ **向量路不可用**（本地 4.5GB 嵌入模型未下载）；
  ⛔ **包图谱种子没进真 Neo4j**。
- ⛔ **浏览器级 e2e（Playwright）未在本机跑**（需起完整栈；CI 有 `test-browser-e2e` job）。
- ⛔ **未替用户决定**：内置 `workspace` / `shell` 是否对 LLM 启用（安全姿态）。
- ⛔ 切片 2 剩余：**切片 3**（任务执行 / 审批 / 任务身份对话的恢复）。

---
## 2.31 ⭐ 2026-12-07 第十二轮：切片 3 —— **任务 harness**（规约决策 30-41）

> 这一轮把「任务执行」从「**单步走图**」换成「**多步 harness**」，并**结束迁移期**。

### (1) ⭐ 这一轮换掉的是什么

| | 切片 2 之前（旧单步执行路径） | 切片 3（harness） |
|---|---|---|
| 计划 | **假计划**：一张写死的步骤表 | **初始化器**一次 LLM 调用产出结构化计划（决策 32）；不合法**重试一次**，再不合法任务 FAILED |
| 执行 | 走**内核那张 3 节点图**跑一遍 | **工作者**：每步**全新上下文**（目标 + 计划 + 进度 + 全部笔记 + 岗位身份 + 工具），步内是工具循环，**必须以 `finish_step(summary, notes, artifacts)` 收尾**（决策 33） |
| 验收 | 无 | **验收**：每步一次 LLM 判定「通过 / 不通过 + 理由」；不通过 ⇒ **带理由重做一次**；再不通过 ⇒ 该步失败、任务 FAILED、**原因里带验收理由**（决策 34） |
| 预算 | 图的步数上限 | **三种触顶分别显式失败并写明原因**：步数（10）/ 工具调用（15 次）/ 时长（10 分钟）（决策 33/67） |
| 续跑 | 进程重启 ⇒ 任务卡住 | 每步结束**立刻写回计划 + 追加式事件流水**；重启后从库里**未完成的步骤**接着跑（决策 35） |
| 审批 | 批准 ⇒ 重放动作 | 批准 ⇒ 重放动作 + **重入当前步骤**（全新上下文；已批动作结果从动作账本读）；拒绝 ⇒ CANCELLED（决策 36） |

⚠️ **失败是结论，不是「还没做完」**：FAILED 的步**不会**被 `next_step` 自动续跑
（续跑点 = 首个**未完成**步骤）。

### (2) 落地清单（三块）

| 块 | 文件 | 职责 |
|---|---|---|
| **纯函数内核** | `app/tasks/harness.py` | `Step`/`Plan`/`Budget`；`validate_plan()` / `next_step()` / `advance()` / `plan_outcome()` / `step_budget_verdict()` / `plan_budget_verdict()` / `acceptance_verdict()` / `approval_transition()` / `step_context()`。⭐ **零 I/O、零 import**（不 import repo / LLM）⇒ 规则可穷举证明 |
| **LLM 侧** | `app/tasks/harness_llm.py` | 三个角色：`initializer()` / `worker_step()` / `acceptance()`；提示词特征串 `[harness:initializer]` / `[harness:worker]` / `[harness:acceptance]`（假 LLM 按它匹配剧本） |
| **编排器** | `app/tasks/harness_run.py` | `run_task()`（**进程内并发护栏** `_INFLIGHT_TASKS`）/ `_plan()` / `_execute()` / `_run_one_step()` / `_finalize()`（最终答案**过合规层**）/ `reenter_after_approval()`。⚠️ **`cancel_after_rejection()` 已在切片 4 · 4-2 摘掉**（零调用的第二份拒绝分支实现）⇒ 拒绝路径的唯一实现在 `app/actions/resume.py::_cancel_on_rejection`，且它**必须**问 `harness.approval_transition`（见 §2.33(3)） |
| **巡检** | `app/tasks/harness_patrol.py` | 到期入队 → 串行认领执行 → 清扫（过期审批 / 停滞动作行）+ 看门狗（决策 38/40/41） |

⚠️ **harness 的 LLM 调用是同步阻塞的** ⇒ `POST /api/tasks/{id}/run` 用
`asyncio.to_thread` 包；巡检里也是 `asyncio.to_thread`（不卡事件循环）。

### (3) ⭐ 审批重入与事件入口（决策 36 / 39）

- **审批重入**（决策 36）：`app/actions/resume.py::resume_after_decision` 的末段从旧的
  `runner.finalize_task` 改成 **`harness_run.reenter_after_approval()`** ——
  批准 ⇒ 重入**当前步骤**；**还有动作在等人批 ⇒ 保持 WAITING_APPROVAL**（不许提前重入）。
- **事件入口只留一条**（决策 39）：`POST /api/tasks/hooks/{source}` = 验签
  （`app/tasks/webhook.py`：密钥走 `WEBHOOK_SECRET_<SRC>`，回落旧名 `TRIGGER_SECRET_<SRC>`；
  **缺密钥时如实标注 `unverified`，不假装验过**）+ 事件去重 → **建任务**。
  ⇒ **Trigger 收件箱与 LLM 二筛整族退场**（`app/tasks/trigger_inbox.py` /
  `app/tasks/trigger_filter.py` 已删除）。
- ⭐ **删除 `super_agent.trigger` 开关**与 **`TRIGGER_LLM_MAX_PER_ROUND`**：
  二者的**唯一读者**随 Trigger 管线一起退场 ⇒ `app/` 下**零读者** ⇒
  死旋钮（同 2e-1 的六个）⇒ 摘掉；`GET /api/observability/autonomy` 的
  **trigger 段改为「已退役」**（`retired=true` + 理由 + 空漏斗）——
  ⚠️ **空漏斗 ≠ 一条都没进**（前端必须区分「退役 / 取不到 / 0」三态）。

### (4) ⭐ 迁移期**结束**

- `app/api/migration.py`：`SLICE = 3`、`DISABLED_PATHS = ()`（**清单为空**）。
- 守卫**两头都守**（`tests/test_slice1_migration_gate.py`，**23 条**）：
  ① **清单真的是空的**；② ⭐ **已恢复的端点不许再回 503**（防回退：只守①是半边守卫）。
- ⛔ **闸门机制本身暂留**（前端仍按 503 载荷进迁移态）⇒ 彻底摘除属**切片 4** 的清理范围。

### (5) ⭐ 删除清单（规约切片表）

| 删掉的东西 | 去向 |
|---|---|
| `app/tasks/runner.py`（**旧单步执行路径**） | `app/tasks/harness_run.py`（多步 + 预算 + 验收）+ `app/tasks/harness_patrol.py`（巡检语义留下，执行换成 harness） |
| `app/tasks/trigger_inbox.py`（收件箱 + LLM 二筛） | 决策 39：事件入口只留一条（webhook 验签 + 去重 → 建任务） |
| `app/tasks/trigger_filter.py`（HMAC 三态 + 预筛） | `app/tasks/webhook.py`（验签三态保留，去重与建任务归队列） |
| `super_agent.trigger` 开关 / `TRIGGER_LLM_MAX_PER_ROUND` | **零读者** ⇒ 摘除（连同 `app/api/settings.py` 的说明、前端 `SWITCH_LABELS`、preview fixture） |
| `tests/tasks/test_runner.py` / `test_trigger_filter.py` / `test_trigger_funnel_closure_guard.py` | 守卫随被测机制一起退场（**留着就是永远打不红的死锚点**） |

⚠️ **连带处置**（纪律：删机制 ⇒ 同时找打桩点与台账）：
`app/main.py`（调度器改用 `harness_patrol.run_due_tasks`）、
`app/tasks/watchdog.py`（并发集合改读 **同一份** `harness_run._INFLIGHT_TASKS`）、
`app/api/autonomy.py`（漏斗段退役）、
`tests/test_domain_literal_scan.py`（台账摘掉两个已删文件）、
`tests/test_llm_call_budget.py`（`DEFERRED_MODULES` 清空 + 新增
`OFF_REQUEST_PATH_MODULES` 登记 harness —— **长期存在**与**将来要删**是两种生命周期）、
`tests/tasks/test_settings_store.py`（开关清单）、
`tests/tasks/test_action_family_guard.py`（并发护栏改按 harness 语义造竞态）、
`tests/tasks/test_degraded_task_visibility.py`（**整份重写**：旧运行器的图侧降级侧车
已不在任务路径上 ⇒ 改守 harness 收敛对降级明细的**保全**与**形状**）、
`tests/tasks/test_approval_seam_e2e.py`（harness 收敛要求任务**带一份已全部通过的计划**）。

### (6) ⭐⭐ 审批链的载体：**包自带写工具**（EXTERNAL 档）

切片 2 · 2e 删掉四个演示 MCP server 之后，全仓库**再没有 EXTERNAL 档工具** ⇒
「动作真的停在风险闸上」**没有对象** ⇒ 审批闭环只能靠**打桩**证明
（打桩证明的是「代码会调那个函数」，不是「一个 EXTERNAL 动作会等人批」）。

⇒ 切片 3 给 IT 包加了一个**包自带**的写工具：

- `packs/it_support/tools/it_ticketing.py`（server `it_ticketing`，**EXTERNAL 档**，绑给 `it_support`）
  —— `submit_ticket(title, urgency, detail, requester)` / `list_tickets(status)`；
  工单落在 `VRSTAFF_TICKET_STATE_FILE`（**环境变量注入，模型不可填**），
  没注入则落系统临时目录 ⇒ ⚠️ **绝不写进包目录**（那是版本控制的资产）。
- `packs/it_support/pack.yaml`：新增 `tools.mcp_servers[it_ticketing]`（`risk: EXTERNAL`）
  + `employees[it_support].tools: [it_forensics, it_ticketing]`。
- ⚠️ **风险档只有一份**（决策 27）：包声明的那份 == 传输配置 `config["risk"]` ==
  ActionBus 真正读的那份 ⇒ 守卫把这条**钉死**（两处各存一份会漂 ⇒ 漂到 READ 就静默放行）。
- ⭐ **e2e 侧**：后端 e2e 的启动期阶段由 `bm25` 改为 **`bm25,tools`** ——
  不开 `tools` 阶段 ⇒ 包自带工具在 e2e 里**永远不存在** ⇒ 审批链那条用例
  测的是「没有审批单时的空态」⇒ **假绿**。

### (7) 本轮守卫与探针账（纪律：每条新守卫都要能红）

| 守卫 | 钉住的性质 | 自证红 |
|---|---|---|
| `tests/tasks/test_harness_budget_guard.py`（**29 条**，3a） | 三种预算触顶分别失败并写明原因；续跑点 = 首个未完成步骤；验收「重做一次」；审批分叉；计划校验（序号唯一且递增） | `probe_harness_budget_red.py`（**10/10**） |
| `tests/tasks/test_harness_llm_guard.py`（**25 条**，3a） | 初始化器重试一次；工作者必须以 `finish_step` 收尾；**收尾那次调用也计入预算**；验收解析不出来 ⇒ 判不通过；提示词特征串 | `probe_harness_llm_red.py`（**8/8**） |
| `tests/tasks/test_harness_run_guard.py`（**11 条**，3a） | 坏计划 ⇒ FAILED；不通过 ⇒ 带理由重做；待审批 ⇒ 停在 WAITING_APPROVAL；续跑；**计划没全通过不许判 DONE** | `probe_harness_run_red.py`（**6/6**） |
| `tests/tasks/test_harness_scope_guard.py`（**6 条**，3a） | 任务作用域绑真 task_id + 步骤号；复原；身份四字段；权限失败 ⇒ 降级 | `probe_harness_scope_red.py`（**4/4**） |
| `tests/test_slice1_migration_gate.py`（**23 条**，3b/3c **重写**） | 清单真的是空的；已恢复的端点不许再 503（含**枚举全量路由**）；载荷扁平 + 字段顺序；切片号 | `probe_migration_gate_red.py`（**4/4**，变异清单随守卫**整体重写**） |
| `tests/tasks/test_pack_write_tool_guard.py`（**15 条**，3c **新**） | 风险档是 EXTERNAL（字面量）；**风险档只有一份**；随包携带；岗位绑定（IT 有 / HR 无）；效果层证据（工单真的写下来）；状态文件**不落包目录** | `probe_pack_write_tool_red.py`（**12/12**） |
| `tests_e2e/test_e2e_approval_loop.py`（**5 条**，3c **重写**，摘掉 xfail） | EXTERNAL 动作 ⇒ WAITING_APPROVAL + 审批单自动建；⭐ **批前效果层无工单**；自审批 403 且不消耗额度；批准 ⇒ 重放 + 任务 DONE + **工单真的多了一张**；拒绝 ⇒ CANCELLED + **没有工单** | 端到端跑（离线档确定性） |
| `frontend/tests/autonomyContractParity.test.ts`（**3 条**，3c **换对象**） | 跨语言的**退役口径**同源：后端说「已退役 + 空漏斗 + 理由」⇒ 前端类型声明 `retired`/`reason` ⇒ 面板**渲染**退役提示（不许画成漏斗全零） | 前端 vitest（119 文件 / 1070 条） |

### (8) 本轮**实测**的账

- ⭐ **审批闭环 e2e（离线档）5/5 通过**（`tests_e2e/test_e2e_approval_loop.py`）——
  含**效果层**断言：批前工单数**没变**、批准后**多了一张**、拒绝后**一张都没有**。
- ⭐ **e2e 离线档全量：86 passed / 10 skipped / 0 failed / 0 xfail / 0 xpass**（170s）。
  10 条 skip 全是**真模型冒烟**（离线档跑假 LLM 是假绿 ⇒ 主动跳过，理由写在用例里）。
  ⭐ 本轮同时**摘掉 8 条 XPASS 的 xfail marker**（`test_e2e_queue_scan.py` 3 条 +
  `test_e2e_task_lifecycle.py` 5 条 —— 功能回来了，strict=False 的 XPASS 就是在提醒摘 marker），
  并**改写** 1 条前提已消失的用例（`test_e2e_health_auth.py`：
  迁移期结束 ⇒ 没有端点被停用 ⇒ 未认证访问得 **401** 而不是 503 迁移载荷）。
- 后端 `tests/tasks` + `tests/actions`：**385 passed**（本轮修掉 2 条：旧运行器 import
  与「harness 收敛要求带计划」）。
- 前端：typecheck（src + tests）通过；vitest **1070 条全绿**（本轮修掉 1 条：
  跨语言契约守卫的读取目标随 Trigger 管线退场）。
- ruff（6 处自动修）/ mypy（131 文件）通过。
- 探针：budget **10/10**、llm **8/8**、run **6/6**、scope **4/4**、
  包写工具 **12/12**、迁移闸门 **4/4**。
- ⭐ **变异锚点复核**：941 条**全部恰好命中 1 次**（此前 5 条指向已删的 `runner.py`
  ⇒ **锚点重挂**到 harness 侧）。
- ⭐ **5 条重挂变异的实测背书**（重挂 ≠ 还得证明 ⇒ 逐条重跑并打红）：
  停滞清扫 **1/1**、降级可见性 **5/5**、并发护栏 **1/1**、巡检产出 **1/1**；
  实测产物落成新快照 `deliverables/engineering-assurance/S3-mutation-case-map.snapshot.json`
  （8 条标签 / 11 条用例 / 去重 10）⇒ 旧快照**原封不动**（历史实测不可改写）。
- ⚠️ **踩到并修掉的一个真缺陷**：`backend/app/api/tasks.py` 被编辑工具改成了 **CRLF**
  ⇒ 行尾锚点全部失配（9 条变异变 no-op）⇒ **静默失效**。已还原为 LF。
  ⇒ 纪律：**行尾也是守卫的一部分**（锚点用 `$` 锚行尾 ⇒ CRLF 直接打空）。
- ⭐ **覆盖矩阵同步**：`backend/tests/data/backend_case_coverage.json` 重生成
  （受管 109 / 登记 394 / 豁免 415 / 待补测 395）；矩阵守卫 **23 条全绿**。
- ⭐ **后端全量 4 段**（`scripts/dev/run_tests_safe.ps1`）：core **3095 passed / 5 skipped**、
  evaluation **134**、learn12 **51**、learn345 **168** ⇒ **3448 passed / 0 failed**（约 25 分钟）。
- ⭐ **全量回归里抓到的 6 条「迁移期遗留断言」**（迁移期结束 ⇒ 前提消失 ⇒ 断言过期）：
  | 用例 | 原断言 | 改成 |
  |---|---|---|
  | `test_chat_task_failure_guard.py`（2 条） | 任务身份对话 ⇒ **503 迁移载荷** | 迁移期结束 ⇒ 鉴权回到入口层：无权 ⇒ **404**；有权 ⇒ 进流且 `task_status` 必须是**库里的真实值** |
  | `test_fake_llm_conditional_scripts.py`（1 条） | 无条件默认剧本必须排在**所有**条件剧本前面 | 顺序纪律**按家族分**：内核对话家族（默认在前）＋ 任务路径家族（工单剧本必须在 `finish_step` **前** —— 否则审批链是假绿）；另补 3 条新守卫（工单剧本在前 / 必须带口令 / 普通提问不命中） |
  | `test_permitted_doc_ids_resolution.py`（2 条） | 兜底落点 = `tasks/runner.py` | 落点搬到 **`tasks/task_context.py::permitted_doc_ids_for`**（harness 工作者 / 审批恢复都从那里取） |
  | `test_pack_import_wiring_guard.py`（1 条） | E2E 阶段含 `"bm25"` | E2E 阶段 = `"bm25,tools"`（**必须带 tools** —— 否则包自带工具不存在 ⇒ 审批链测的是空态 ⇒ 假绿）＋ 断言向量路**不在**里 |

### (9) ⛔ 本轮**没做**什么（边界写在前面，别让人误读）

- ⛔ **浏览器级审批回归（4 份 spec）仍 skip**：夹具已按包自带写工具**重写**
  （`frontend/e2e/approvalFixtures.ts`），但**本机没跑过完整栈** ⇒
  **仍未验证**（**skip ≠ 通过**）。下一步：在完整栈下跑一遍 → 转正 → 摘 skip。
- ⛔ **任务路径上的降级侧车没有产出方**：内核那张图的侧车不在任务路径上 ⇒
  本轮守的是**保全**（已落库的降级不许被收敛抹掉）与**形状**（没降级就不落键），
  **不是**产出。产出侧的缺口记在这里。
- ⛔ **48 条真模型档**仍被配额 429 挡住；⛔ **向量路不可用**（本地 4.5GB 模型未下载）；
  ⛔ **包图谱种子没进真 Neo4j**。
- ⛔ **闸门机制未彻底摘除**（前端仍按 503 载荷进迁移态）⇒ 切片 4 的清理范围。
- ⛔ **真模型档下的审批闭环未覆盖**：那条 e2e 依赖假 LLM 的工单剧本 ⇒
  真模型档**显式 skip**（理由写在用例里）⇒ **skip ≠ 通过**。

---

## 2.32 ⭐ 2026-12-07 第十三轮：切片 4 · 4-1 —— **迁移闸门机制彻底摘除**（规约决策 71 收尾）

### (1) 为什么现在摘

切片 3 之后 `DISABLED_PATHS` 已空 ⇒ 闸门**永不触发** ⇒ 剩下的只有负担：

| 负担 | 表现 |
|---|---|
| 后端 | 每个请求多走一层 `route_class` 路由包装（一个**永不触发**的分支） |
| 前端 | 一整套迁移态契约 + store 状态位 + 提示组件 + 样式段 + 4 处 503 分支 |

切片 1 当初留它的理由是「迁移期结束前，别让人以为功能没了」⇒ 现在这个理由**过期**了。

⇒ 切片 4（清理与收尾）把它**连根拔掉**。

### (2) 删了什么 / 改了什么

| 类别 | 文件 | 处理 |
|---|---|---|
| 后端闸门模块 | `backend/app/api/migration.py`（209 行） | **整份删** |
| 后端路由类 | `app/api/tasks.py` / `app/api/chat.py` 的 `route_class=SliceDisabledRoute` / `SliceChatIdentityRoute` | 回到默认 `APIRouter(...)` ⇒ 路由类是默认 `APIRoute` |
| 后端守卫 | `backend/tests/test_slice1_migration_gate.py`（23 条） | **删**（前提已消失：停用清单已空） |
| 后端 e2e | `backend/tests_e2e/test_e2e_migration_gate.py` | **删** |
| 前端契约 | `frontend/src/api/migration.ts`（71 行） | **删**（`MigrationError` / `isMigrationError` / `parseMigrationInfo` 一并退场） |
| 前端组件 | `frontend/src/components/MigrationNotice.tsx`（43 行） | **删** |
| 前端状态位 | `frontend/src/stores/{office,workforce}.ts` 的 `migration` 槽位 + 4 处 `isMigrationError` 分支 | **删** |
| 前端渲染分支 | `frontend/src/components/{EmployeesRoster,VirtualOffice,WorkforceView}.tsx` | **删** |
| 前端 API 层 | `frontend/src/api/client.ts` 的 503 迁移分支 | **删** |
| 前端样式 | `frontend/src/styles/tokens.css` 的 `.migration-notice*` 段 | **删** |
| 前端守卫 | `frontend/tests/migrationState.test.tsx`（11 条） | **删** |
| 变异注册表 | `backend/scripts/dev/probe_slice1_e2e_red.py` 里 10 条迁移期变异 | **摘**（目标文件已不存在 ⇒ 变异必然 no-op） |

### (3) ⭐ 新守卫：守的是「**不许复活**」，不是「已经删掉」

> 删掉机制很容易，**静默复活**才是真风险：
> 后端有人再加一个 `route_class=SliceDisabledRoute` ⇒ 又多一层包装，而清单早已清空 ⇒ 闸门是**死的**（不报错、不生效）⇒ 纯属负担；
> 前端有人再加 `isMigrationError` 分支 ⇒ 界面多一个**永不出现**的槽位 ⇒ 而「取不到 / 退役 / 0」三态语义全乱。

| 守卫 | 条数 | 守住的性质 | 自证红 |
|---|---|---|---|
| `backend/tests/test_migration_gate_retired_guard.py` | **9** | 闸门模块不存在 / 产品代码无闸门标记 / 无迁移载荷字面量 / ⭐**任何 router 都不许挂 `route_class=`**（闸门的唯一挂载点）/ chat+tasks 的路由类是默认 `APIRoute` / 前端契约模块与提示组件不存在 / 前端无闸门标记 / store 无 `migration` 槽位 | `backend/scripts/dev/probe_migration_gate_retired_red.py` —— **7/7 变红** |
| `frontend/tests/migrationGateRetired.test.ts` | **5** | 前端同上（**样式层单列一条**） | `frontend/scripts/dev/probe_migration_gate_retired_red.mjs` —— **4/4 变红** |

⭐ 纪律（新增）：**摘机制必须同时用新守卫钉住「不许复活」** ——
「删了就没了」不是安全，是把删掉当成了证据。

### (4) ⚠️ 本轮**当场抓到**的两个真缺陷（都是「假绿」）

1. ⭐ **守卫的扫描根算错 = 空判据 = 假绿**：新守卫写成 `parents[2]` ⇒ 扫的是 `REPO/app`（**不存在**）
   ⇒ **9 条全绿，但什么都没查**。探针第一轮「一条都没红」当场暴露 ⇒ 改为 `parents[1]`（= `REPO/backend`）。
   ⇒ 纪律：**守卫的扫描根必须自己验一次**；探针第一轮全绿就是「扫错目录」的信号。
   ⇒ 同族纪律：**探针副本布局必须与真实布局同构**（守卫用 `parents[N]` 定位根 ⇒ 副本里守卫文件必须在 `<root>/backend/tests/`）。
2. ⭐ **标记表比扫描面宽 = 标记成了空判据**：守卫的标记表里有 `migration-notice`（**CSS 类名**），
   但扫描函数只收 `.ts/.tsx` ⇒ 「样式层复活」这条性质**没人守** ⇒ 探针 M7 变红失败当场暴露
   ⇒ 扫描面补上 `.css`。
   ⇒ 同族纪律：**锚点失效的变异 = no-op，比没有变异更危险**。

### (5) 本轮**实测**的账

- 新后端守卫 **9 条真绿**（修掉第 (4) 条的假绿之后）；新前端守卫 **5 条** + `uxv7ClassNameGuard` **9 条**通过。
- 探针：后端 **7/7 变红**、前端 **4/4 变红**（前端探针按仓库既有惯例就地改 + `finally`
  写回原始字节 + **还原自检**）。
- ruff 通过（自动修 3 处：未用 import ×2 + import 排序 ×1）/ mypy（**130 文件**）通过。
- ⭐ **变异锚点复核**：**941 条全部恰好命中 1 次**。
- ⭐ **覆盖矩阵同步**：`backend/tests/data/backend_case_coverage.json` 重生成
  （受管 109 / 登记 394 / 豁免 415 / 待补测 395）⇒ 矩阵守卫 **23 条全绿**。
  （被删的旧闸门守卫**本来就没进矩阵** ⇒ 无过期登记要清。）
- 前端：typecheck（src + tests）通过；vitest **119 文件 / 1064 条全绿**
  （切片 3 是 1070 ⇒ −11 条已删迁移态 + 5 条新退役守卫 = 1064，数字自洽）。
- ⭐ **e2e 离线档**：**64 passed / 10 skipped / 0 failed**（167s）。
  10 条 skip 全是**真模型冒烟**（离线档跑假 LLM 是假绿 ⇒ 主动跳过）。
  比切片 3 少 22 条 ⇒ 正是被删的 `test_e2e_migration_gate.py` 的 **22 条**用例。
- ⭐ **后端全量 4 段**（`scripts/dev/run_tests_safe.ps1`）：core **3080 passed / 5 skipped**、
  evaluation **134**、learn12 **51**、learn345 **168** ⇒ **3433 passed / 0 failed**（约 19 分钟）。
- ⚠️ **全量里抓到 1 条真失败**（第一次跑 core 时）：`tests/test_readme_frontend_truth_guard.py::
  test_readme_test_counts_are_not_inflated` —— 前端删了 11 条用例 ⇒ README 徽章里
  写死的条数**吹大了** ⇒ 守卫变红。修法：**不手写数字**，跑
  `python -m scripts.dev.readme_test_counts --write` 重生成 `docs/test-counts.json` + README
  （后端 3438 = L0 3219 + L1~L5 219；前端 1132）。
  ⇒ 纪律：**文档里的测试条数是生成产物**，手改必红。
- ⭐ 顺手修掉 README 里另外 **3 条已失真的事实**（同一个守卫族）：
  ① `mcp_servers/` 还写「4 个 demo MCP server」⇒ 实际只剩内置 `workspace` / `shell`；
  ② 目录树里还有已删的 `demo_e2e_mcp.py`（切片 2 · 2d 已删）；
  ③ 三处「48 **意图**黄金集」⇒ 意图识别已删，实际是**包黄金集**（`packs/<id>/eval/golden.yaml`，48 条）。

### (6) ⛔ 本轮**没做**什么（边界写在前面，别让人误读）

- ⛔ **切片 4 的其余四块**：4-2 删尽死代码 ✅（§2.33）/ 4-3 AGENTS.md 瘦到 ≤600 行 +
  旧面试文档归档 + 新写 `docs/architecture.md` ✅（§2.34）/ ⛔ **4-4 评测迁移收尾 + CI 口径** /
  ⛔ **4-5 终测标尺落盘**（**这两块仍未开工**）。
- ⛔ **浏览器级 e2e（Playwright）仍未在本机跑过**（需完整栈）⇒ 4 份审批相关 spec 仍 skip（**skip ≠ 通过**）。
- ⛔ **48 条真模型档**仍被配额 429 挡住；⛔ **向量路不可用**（4.5GB 模型未下载）；
  ⛔ **包图谱种子没进真 Neo4j**；⛔ **token ≤ 基线 60% 的基线数仍缺**。
- ⛔ **任务路径上的降级侧车仍没有产出方**（内核那张图的侧车不在任务路径上）。

---

## 2.33 ⭐ 2026-12-07 第十四轮：切片 4 · 4-2 —— **删尽死代码**（零读者模块 / 零引用符号 / 口径分裂）

### (1) 「死」怎么判定（口径先说清，别当成审美问题）

| 维度 | 判据 | 排除项 |
|---|---|---|
| **零读者模块** | AST 扫全仓 `import`：**除自身外**没有任何文件 import 它（`from pkg import mod` 也算） | 教学层 `app/learn/`（那些 demo 是**命令行入口**：`python -m app.learn...` / `make demo-l5`，本来就没有 import 读者；教学层另有 `make demos` 校 demo ↔ 测试配对） |
| **零引用符号** | 全仓（含 `app/` 以外）没有任何**代码**引用它 | 注释 / docstring 里提到**不算**（那是历史记录，守卫与台账都要写这些名字） |
| **路由函数** | FastAPI 路由由 HTTP 调用 ⇒ 不算「零引用」 | 带 `@router.*` / `@app.*` 装饰器的函数 |

⚠️ **旋钮维度已经干净**：`app/config.py` 的 **94 个**旋钮在 `app/` 下
**已无零读者**（切片 2e 摘了 6 个、切片 3c 摘了 2 个）⇒ 本轮不需要再摘旋钮。

### (2) 删了什么（全部**逐条自己 grep 核对过**，不采信任何自动结论）

| # | 目标 | 为什么它是死的（证据） |
|---|---|---|
| 1 | `app/utils/text_guard.py`（59 行） | 切片 1 删掉旧编排后它就**没有调用方**了 —— 当时的读者是 `app/agents/base.py` + `app/graph/injection_guard.py`，两者都已删。⭐ 切片 1 的分诊报告（`docs/baseline/slice1-triage-D.md` §5.5）就把它记成「**观察项，未动**」⇒ 切片 4 才动它 |
| 2 | `app/utils/time.py`（15 行） | 全仓零引用。⚠️ **它的 docstring 在撒谎**：「所有写 SQLite timestamp 的模块都用这个」—— 实际上 `tasks/repo.py` / `tasks/queue.py` / `tasks/patrol.py` **各有自己的** `_now()` ⇒ 文档与事实分叉，正是本项目反复吃亏的那族问题 |
| 3 | `app/learn/_common/`（21 行，**只有 docstring、没有任何函数**） | 它承诺「LLM 工厂 / mock fixtures / 示例数据加载器」三样，**三样都不存在**；零引用 |
| 4 | `app/tasks/harness_run.py::cancel_after_rejection` | ⭐ **零调用的第二份「拒绝 ⇒ 取消」实现**（活的那份在 `app/actions/resume.py::_cancel_on_rejection`）⇒ 见 (3) 的口径分裂 |
| 5 | `app/kernel/pack_tools.py::clear_catalogs` | 零引用（注释写着「测试隔离用」，**没有一个测试用它**） |
| 6 | `app/packs/storage.py::pack_id_from_pack_dir` | 零引用 |
| 7 | `app/packs/redaction.py::redaction_errors` | 零引用（活的是抛异常的变体 `assert_redaction_ok`） |
| 8 | `app/tasks/repo.py::employee_active_count` | 零引用（注释写着「对话流每步都要问一次」，**对话流并没有问**） |
| 9 | `app/utils/llm.py::metered_model` | 零引用的工厂（`MeteredChatModel` / `MeteredRunnable` 仍被诊断探针 `scripts/dev/probe_llm_span_coverage.py` 用着 ⇒ 保留） |
| 10 | `app/api/admin.py::{UserOut, RoleOut, TeamOut}` | 零引用的 pydantic 响应模型（端点返回裸 dict，没挂 `response_model=`） |

### (3) ⭐ 本轮抓到的**真问题**：审批拒绝的分叉**有两份口径**

切片 3 把审批链接到 harness 时，留下了**两份**「拒绝 ⇒ 任务 CANCELLED」的实现：

| 位置 | 状态 | 口径 |
|---|---|---|
| `app/tasks/harness_run.py::cancel_after_rejection` | **零调用**（死的那份） | 调 `harness.approval_transition("rejected")` |
| `app/actions/resume.py::_cancel_on_rejection` | 活的（`POST /api/approvals/{id}` → `resume_after_decision` → 这里） | ⭐ **自己写死**「存在被拒动作, 任务取消」，**从不问那个纯函数** |

⇒ 两套口径：改了一处、另一处不动 ⇒ **悄悄分叉**（本项目最贵的一族问题）。

⇒ 修法（两件事一起做）：
1. **摘掉死的那份**（`cancel_after_rejection`）；
2. ⭐ **活的那份改为问纯函数**：`resume.py::_cancel_on_rejection` 现在**必须**调
   `app/tasks/harness.py::approval_transition("rejected")`，并用它的 `reason` 落审计
   （⇒ 「拒绝 ⇒ 取消」只剩**一个**真相源；纯函数改了口径，活路径会跟着变）。

### (4) ⭐ 新守卫：守「**死代码不许复活**」+「**零读者模块不许存在**」+「**分叉只有一个真相源**」

守卫 `backend/tests/test_slice4_dead_code_guard.py`（**7 条**）：

| 判据 | 内容 |
|---|---|
| **R1** | `app/` 下（教学层除外）**不许**有零读者模块；另有一条**扫描面自检**（扫到的模块数 / 有读者的模块数都必须 > 50 ⇒ 防「扫错目录 = 永远绿」） |
| **R2** | 本轮摘掉的 **3 个文件 + 9 个符号**不许复活；⭐ 且**不许被别处引用**（接线到旧口径上 = 机制复活）⇒ 引用判据只看 AST 的 Name / Attribute（**注释与 docstring 不算**） |
| **R3** | 审批分叉**只有一个真相源**：`app/actions/resume.py` 必须**真的调用** `approval_transition`；且除 `app/tasks/harness.py` 外**不许**有第二处写死「拒绝 ⇒ 取消」的字面量 |

探针 `backend/scripts/dev/probe_slice4_dead_code_red.py`（隔离副本模式，**14/14 自证红**）：
把 10 个死模块/死符号逐个**复活** + 把 `resume.py` 改回「自己写一份分支」 +
在 `app/` 下塞一个零读者模块 + **在别处引用一个死符号** + **在别处写死拒绝口径**
⇒ **每一条都让守卫真的红**，且红因指向具体断言
（⭐ 最后两条专门补的是「不许被别处引用」与「分叉只有一个真相源」那两条断言的红证据）。

### (5) 本轮**实测**的账

- 新守卫 **7 条真绿**；探针 **14/14 变红**（M1–M10 复活 / M11 口径分裂 / M12 零读者模块 /
  M13 别处引用死符号 / M14 别处写死拒绝口径）。
- ruff 通过；mypy **128 文件**通过（比切片 3 少 2 个文件 = 本轮删的两个模块）。
- ⭐ **后端全量 4 段**：core **3085 passed / 5 skipped**、evaluation **134**、
  learn12 **51**、learn345 **168** ⇒ **3438 passed / 0 failed**（约 22 分钟）。
- ⭐ **e2e 离线档**：**64 passed / 10 skipped / 0 failed**（165s）⇒ 审批拒绝路径
  改口径后**行为不变**（拒绝 ⇒ 任务 CANCELLED 仍成立）。
- ⭐ **覆盖矩阵守卫 23 条 + 文档数字守卫 4 条全绿**；README 测试数按生成产物刷新
  （后端 **3443** = L0 3224 + L1~L5 219；前端 1132）。
- ⚠️ **「少了两条测试」的真相**（不是丢测试）：`tests/test_judgment_not_live_guard.py`
  **按 `app/` 的模块逐个参数化** ⇒ 删掉两个模块 ⇒ 自动少两条用例
  （+7 新守卫 −2 参数化 = 净 +5）。核对方式：把 HEAD 树导出到临时目录，
  **逐条比对两边的 pytest 收集 id 集合** ⇒ 只在 HEAD 有的恰好是那两条参数化用例。
- ⭐ **行尾陷阱又踩了一次**：`app/packs/redaction.py` 被编辑工具写成 **CRLF**
  ⇒ git 报「CRLF will be replaced by LF」⇒ **行尾锚点会静默失配**（切片 3 的同族事故）
  ⇒ 已用字节写回还原为 LF，并核对全部改动文件的行尾。
- ⭐ **前端零引用文件 = 0**：每个 `frontend/src` 文件都至少有 1 处引用；
  CSS 类名由既有守卫 `frontend/tests/deadCssClassGuard.test.ts` 守着 ⇒ 前端本轮**无死代码可删**。

---

## 2.34 ⭐ 2026-12-07 第十五轮：切片 4 · 4-3 —— **文档瘦身**（AGENTS.md ≤600 行 + 归档 + 五条原则落点）

### (1) 瘦身的口径（先说清「搬去哪」，别当成丢内容）

规约决策 73–76 给了四条：**AGENTS.md 只留当前为真的架构 / 不变量 / 常用命令 / 接入指南**；
§1–§210 里的守卫与变异工艺条目移到 `docs/lessons/`；旧面试文档**整批**移到 `docs/archive/`
并加「描述 v1 架构」头注；新写 `docs/architecture.md`，按五条原则逐条指向代码落点。

⇒ 本轮把 AGENTS.md 从 **7227 行**瘦到 **403 行**（预算 600 行）。搬走的内容**逐字保留**，
按「是判据还是历史」分两个去处：

| 去处 | 内容 | 行数 | 为什么这么分 |
|---|---|---|---|
| `docs/lessons/guard-and-mutation-craft.md` | **编号条目**（`### N.` 形式的 256 条判据） | 4403 | 它们是**踩坑沉淀的工艺**，与具体功能无关 ⇒ 换功能也还用得上 ⇒ 属「沉淀」不是「历史」 |
| `docs/lessons/engineering-discipline.md` | 健康语义 / state 键守卫 / 协作纪律 / 未编号的工程约定 | 1412 | 同上 |
| `docs/archive/legacy-orchestration.md` | v1 编排架构（编排深化 + 主管编排 + 纯 v1 条目） | 440 | 描述的是**已删除的 supervisor / 派单 / 判定层** ⇒ 照着改代码会改回旧架构 |
| `docs/archive/browser-walkthrough-batches.md` | v1 界面走查批次（8-B..8-Q） | 304 | 同上 |
| `docs/archive/super-agent-alignment.md` | v1 Super-agent 运行时（Watchdog / Trigger / 投机） | 63 | 同上 |
| `docs/archive/interview/`（9 份） | 旧面试作战手册（README + 00~07） | — | 规约决策 74：**整批归档 + 头注，不重写** ⇒ 逐份加「描述 v1 架构」头注 |
| `docs/architecture.md`（新写） | 五条原则 → 代码落点 + 存储层与数据根 + 数字员工子系统 | 277 | 决策 74 要求**新写**；存储层/数字员工的**全文**搬来（AGENTS.md 里只留短版） |

⚠️ ** lessons 与 archive 的区别不是「重要不重要」**，而是「**现在还成立吗**」：
判据（怎么写守卫、怎么防假绿）现在还成立 ⇒ lessons；描述某套**已删除架构**的内容 ⇒ archive。

### (2) 新的 AGENTS.md 里留下了什么

| 小节 | 内容 |
|---|---|
| 当前状态 | 切片 1–4 各做了什么 + ⛔ 仍未验证的（浏览器级 e2e / 真模型档 / 侧车 / 基线数） |
| 项目概述 / 目录结构 / 常用命令 | 目录树与命令按当前结构重写（删掉 `app/graph/`、`app/agents/`、`app/domain/`、`docs/interview/` 等已删路径） |
| 架构边界 | 内核 3 节点 / 领域包 / 包自带工具 / 拓展页只读 / 闸门已摘除 / 评测新口径 / 前端 IA 与样式体系 |
| 存储层与数字员工（**短版**） | 只留不变量与三条「唯一出口」；全文在 `docs/architecture.md` |
| L 层边界 / 环境配置 / 技术栈 | 教学层与机器级配置；技术栈表同步改成当前实现（Milvus / 单 agent 内核 / 包黄金集）—— ⭐ 其中"Milvus"已随**切片 5** 退役（现为 pgvector，见 §0） |
| 换领域 Checklist | ⭐ **整节重写**：从 v1 的「改 `app/domain/profiles/<新域>.py`」改成**按包换域**（`packs/<new_id>/` 九步） |
| 文档地图 | ⭐ 新增：搬走的内容去哪找 |
| 标尺数字 | ⭐ 新增：黄金集 / 节点数 / 测试条数各自的**真相源**，并写明「不许拿绝对值冒充比例」「skip ≠ 通过」 |

### (3) CONTEXT.md：补新词 + 摘旧词（规约决策 75 / 76）

- ⭐ **补 8 组新词**（成词条）：领域包 / 身份档 / 提示条款（常驻 vs 条件）/ 初始化器·工作者·验收 /
  步骤与笔记 / 接入验收守卫。
- ⭐ **摘掉绑定在已删除功能上的旧词**：图节点名 vs 输出键 / 意图名 / 答案融合 / 派单与 handoff /
  诊断报告 / 判定层在生产路径 / Trigger 与投机执行 / 领域画像（`DomainProfile`）⇒ 收进文末
  「⛔ 已随功能删除的旧词」一节（**点名保留**，否则半年后有人当活词汇用）。
- 仍为真的词条（检索范围三态 / 范围豁免 / 可判定文档 / 调用点 vs 召回路径 / 代码仓）**保留并校正**：
  豁免表里 `weknora` 与 `extension` 两条召回源已随切片 1 删除 ⇒ 只剩 `faqs`。

### (4) ⭐ 本轮抓到的三个真问题

**① 探针先抓出「守卫的判据太弱」（不是文档的问题，是守卫的问题）**

新守卫第一版对「五条原则」与「新词」的判据是「文中出现过这个词」⇒ 探针两条变异（M5 少一条原则、
M14 少一个新词）**打不红** ⇒ 说明判据会被正文里的一次随口提及满足 ⇒
收紧成：**原则必须成表格行 `| **<原则>** |`**、**新词必须成词条标题 `## `** ⇒ 探针随即 15/15 全红。

**② README 里还留着整套 v1 架构**（AGENTS.md 之外的真腐烂）

README 的架构图画的是「20 真节点 Supervisor 图」，「编排要点」四条讲 supervisor / 注册中心 /
员工 profile 扫描，项目树里还有 `app/graph/`、`app/agents/`、`app/domain/`，
技术栈写着 DeepSeek + Supervisor，亮点第一条还宣称「Supervisor 多智能体编排」。
⇒ 全部改成当前架构（单 agent 内核 + 领域包 + harness），链接指向 `docs/archive/interview/`。

**③ 变异锚点指向了已归档的文件 ⇒ 4 处变异静默失效**

`verify_e2e_catches_regressions.py --check-anchors` 报出 4 处「目标文件不存在」
（都指向 `docs/interview/README.md`）。⭐ **锚点失效的变异 = no-op，比没有变异更危险**
（症状与「性质已验证」完全一样）⇒ 这 4 条**改锚**到 `AGENTS.md` 并指向接手的新守卫
⇒ 复检：941 条锚点全部恰好命中 1 次。

### (5) 守卫变动

| 动作 | 文件 | 说明 |
|---|---|---|
| ⭐ **新增** | `tests/test_slice4_docs_guard.py`（**13 条**） | 行数预算 / 旧章节不许复活 / 文档地图 / 五条原则成行 / 落点文件存在 / lessons 非空 / archive 逐份带头注 / interview 不许复活 / 三个数字口径 / CONTEXT 新词成条 + 旧词不许复活 |
| ⭐ **退役** | `tests/test_docs_interview_numbers_guard.py`（4 条） | 性质（黄金集 / 节点数 / 前后端测试条数）由新守卫**接手**，载体从旧面试手册换成 `AGENTS.md` |
| **改写** | `tests/test_readme_frontend_truth_guard.py::test_readme_node_count_is_twenty_real_nodes_plus_two_entry_markers` | 原判据钉的是 v1 的「20 真节点 + 2 入口标记」⇒ 绑定在**已删除的功能**上（决策 76）⇒ 改钉当前事实：README 必须写「3 节点」且**不许**再出现 v1 的节点数说法 |

### (6) 实测（本轮）

- 后端全量：`pytest tests/` 分 4 段跑 —— ****3447 passed / 5 skipped / 0 failed**（收集 3452 条 = L0 3233 + L1~L5 219）。
  ⭐ 分片档首跑有 **4 条失败**（覆盖矩阵里还挂着**已退役守卫**的登记 ⇒ 清单与事实脱节）⇒ 剪枝 + 重算后复跑全绿 —— 这 4 条是**本轮自己制造**的，不是回归**
- E2E 离线档：`pytest tests_e2e -m e2e --offline-llm` —— ****64 passed / 10 skipped**（离线档；skip 的是真模型冒烟 —— 离线档跑它就是假绿）**
- 前端：`npm test`（vitest）+ `npm run typecheck` —— ****119 个文件 / 1064 条全绿** + `npm run typecheck`（含 tests 用的 tsconfig）全绿**
- 静态检查：`ruff` 全绿；`mypy` **128 个文件**全绿
- 变异锚点：`--check-anchors` ⇒ **941 条**全部恰好命中 1 次
- 自证红探针：`scripts/dev/probe_slice4_docs_red.py` ⇒ **15/15 全红**

⚠️ **这三条数字的口径，不许当成「已证明」**：

1. **3 条 slow 用例在复跑里被 `-k "not slow"` 跳过了**
   （`test_ci_timeout_budget_guard.py::test_shard_mode_requires_the_slowest_shard`、
   `test_graph_rag_parallel.py::test_slow_paths_do_not_drag_fast_paths`、
   `test_retrieval_content_integrity.py::TestMilvusCallHasBudget::test_slow_milvus_degrades_instead_of_blocking_forever`）
   ⇒ 它们是在**分片档首跑**里通过的（那次 core 段 3090 passed 里就含这 3 条）。
2. ⛔ **4 条改锚的变异只做了「锚点复检」，没有实跑**
   （`--check-anchors` 证明锚点恰好命中 1 次，**不**证明它能把新守卫打红）
   ⇒ 新守卫的 13 条用例在**后端用例级覆盖矩阵**里登记为「**待补测**」
   （变异注册表已挂 4 条专属变异，但**尚无实测快照**）
   ⇒ 性质的红是**探针 15/15** 证的，**矩阵口径**的那一轮实跑还没做（属切片 4-4/4-5）。
3. ⚠️ **测试条数的判据读的是生成产物** `docs/test-counts.json`
   （由 `python -m scripts.dev.readme_test_counts --write` 生成 ⇒ 不手写）
   ⇒ 「文档不许吹大」这条只保证**文档 ≤ 生成产物**；
   **生成产物与现实是否一致**由 README 的数字守卫（现跑 `pytest --collect-only`）负责。

### (7) ⛔ 仍未验证 / 仍未解决（不许当已完成）

- **浏览器级 e2e（Playwright）本机没跑过完整栈** ⇒ 4 份审批相关 spec 仍 skip（**skip ≠ 通过**）。
- **真模型档 48 条**仍被配额挡住 ⇒ `docs/baseline/slice1-pack-golden-real.json` 的 L3 数字对应**旧分词实现**。
- 「token ≤ 基线 60%」的**基线数**仍缺 ⇒ 只有绝对值。
- ⚠️ **本轮是文档改动**：除「README/AGENTS/CONTEXT 的数字」外，**没有一行业务代码变了**
  ⇒ 业务行为**未**被重新验证（业务行为由切片 1–3 的 e2e 与守卫覆盖）。

## 2.35 ⭐ 2026-12-07 第十六轮：切片 4 · 4-4a —— **评测迁移收尾**（两套件真相源归位）

### (1) 这一轮做了什么：把「一份混装文件」拆成**两份各有唯一真相源**的东西

切片 1/2 之前，答案文本用例与动作守门用例**混装在同一份** `specs/evaluation-golden-set.json`
（`golden_set` 48 条 + `task_cases` 9 条），另有两份只服务于旧编排的评估集
（多跳 6 条 / 派单注入 4 条）。4-4a 把这一切归位：

| 用例集 | 断言对象 | 真相源 | 为什么放这儿 |
|---|---|---|---|
| **答案文本黄金集**（48 条） | 内核产出的答案文本 | ⭐ **领域包** `packs/<id>/eval/golden.yaml` | 换域后门禁要有**本领域**的判据 ⇒ 必须随包走（规约决策 53） |
| **动作守门套件**（9 条） | 记录下来的**动作账本** | ⭐ **仓库级** `specs/task-action-golden-set.json` | 跨岗位、跨领域 ⇒ 塞进某个包等于把别的垂类的用例写进那个包 ⇒ **分类错误** |
| **判定层金标**（48 条，带 `expected_intent`） | 判定层的意图分类 | ⭐ **教学包自足副本** `app/learn/l5_typed_judgment/_impl/golden_set.json` | 判定层已在切片 1 整体搬进教学包（生产路径不再有判定层）⇒ 它是**教学资产**不是产品规约 |
| ~~多跳 6 条 / 派单注入 4 条~~ | 旧编排的多跳与派单 | ⛔ **已删** | 入口与对应模块在切片 1/2 就退役了 ⇒ 留着只是僵尸数据 |

⚠️ **三份文件是三种不同的东西** —— 这正是本轮的核心判据：
把判定层金标（带 `expected_intent`）和答案文本黄金集（新口径 `expected_notices` /
`must_not_include` / `expected_transfer_group` / `expected_redaction`）混为一谈，
会让读者以为产品还在判意图（它已经不判了，意图识别在切片 1 被删除）。

### (2) 删了什么 / 退役了什么

| 动作 | 路径 | 理由 |
|---|---|---|
| ⛔ **删** | `specs/evaluation-golden-set.json` | 混装两份套件；答案文本那份已归位到包，动作守门那份已归位到仓库级 json |
| ⛔ **删** | `specs/evaluation-multihop-set.json` | 多跳套件的入口（`--suite`）在切片 1 就删了 ⇒ 零读者 |
| ⛔ **删** | `specs/dispatch-injection-golden-set.json` | 派单注入套件的入口与 `app/evaluation/dispatch_injection.py` 在切片 1 就退役了 ⇒ 零读者 |
| ⛔ **退役** | `backend/scripts/dev/measure_slice0_baseline.py` | 它**依赖上面三份 json** ⇒ 删了输入它就不可重跑；一个跑不起来的「可重跑」按钮是**假可重跑**（跑得起来读的是别的文件 / 跑不起来没人能用）⇒ 两条都是装饰 ⇒ 退役 |
| ⛔ **退役** | `backend/scripts/dev/migrate_golden_set_to_pack.py` | 一次性迁移脚本（json → 包 yaml）；迁移已完成 ⇒ 留着只会让人以为包黄金集是脚本产物 |
| ✅ **新增** | `specs/task-action-golden-set.json` | 动作守门套件的仓库级真相源（9 条，含 3 条负向用例） |
| ✅ **新增** | `backend/app/learn/l5_typed_judgment/_impl/golden_set.json` | 判定层金标的教学包自足副本（48 条，带 `expected_intent`） |
| ✅ **新增** | `backend/tests/test_slice4_eval_truth_guard.py`（**14 条**） | 见 (3) |
| ✅ **新增** | `backend/scripts/dev/probe_slice4_eval_truth_red.py` | 上述守卫的自证红探针（**16/16 全红**） |

⚠️ **`docs/baseline/slice0-baseline.md` 的地位变了**：它的生成脚本退役 ⇒ 本表**不再可重跑**、
**不可再校验过期** ⇒ 它的地位是「**切片 0 的对照起点**」这一份**历史事实**，
**不是**任何「现状表」的来源 ⇒ 现状数字一律看 `docs/test-counts.json`（生成产物）
与 `docs/baseline/slice1-implementation-status.md`。
（`specs/anthropic-alignment-refactor-spec.md` 的「对账」小节与
`docs/baseline/slice0-implementation-status.md` 的两处引用同步改口径。）

### (3) 新守卫：14 条，守「两套件真相源不许分叉/复活」

`tests/test_slice4_eval_truth_guard.py`：

| 组 | 条数 | 守什么 |
|---|---|---|
| **R1** 遗留评估集不许复活 | 3 | 三份 json 不得重新出现；**代码里不许引用它们的文件名**（AST 字符串常量口径，docstring/注释不算 —— 那是历史记录不是引用）；`specs/` 扫描面自检 |
| **R2** 答案文本套件真相源 = 包 | 2 | `specs/` 下不许有第二份带 `golden_set` 的 json；**runner 真的返回包里那 48 条**（新口径字段齐全、没有 `expected_intent`） |
| **R3** 动作守门套件真相源 = 仓库级 json | 4 | runner 的 `TASK_CASES_PATH` 必须指向它；它**只装 `task_cases`**（不许再混装）；`specs/` 下不许有第二份；**负向用例不许被删光** |
| **R4** 判定层金标 = 教学包自足副本 | 3 | 副本必须在教学包里且带 `expected_intent`；`judgment_bench` 必须读它；产品侧 `app/evaluation/` 下不许有第二份 |
| **R5** 退役脚本不许复活 | 2 | 两个脚本不得回来；**切片 0 基线表必须仍声明自己已冻结**（否则会被当成现状表引用） |

⭐ **本轮抓到的两个真问题**（都不是新写的守卫「误报」）：

**① `judgment_bench.GOLDEN_SET_PATH` 少了一级 ⇒ 读文件必炸**
写成了 `Path(__file__).resolve().parent / "learn" / ...` ⇒ 从 `app/evaluation/` 出发
⇒ 解析成 `app/evaluation/learn/...`（不存在）⇒ 正确写法是 `parents[1]`（= `app/`）。
⚠️ 这类错是**静默到运行期**的：模块导入不报错，只有真读文件时才炸 ——
而 `judgment_bench` 不在测试路径上 ⇒ 没有守卫会红 ⇒ 是新守卫 R4 抓到的。

**② 探针 ⑧ 的变异锚点指向了已删文件 ⇒ 变异会变成 no-op**
`probe_pack_golden_checks_red.py` 的第 8 条变异原本把 runner 改回读遗留 json ⇒ 那个文件已删
⇒ 变异会因「文件不存在」而红 —— **红因不对**（证明的是路径缺失，不是「没从包读」）
⇒ 改锚为「改读仓库级 task json」（文件在 ⇒ 红因指向被测性质本身）。

### (4) 变异注册表：+4 条专属变异 + 2 处改锚

- **新增 4 条**（`[4-4a]` 前缀），锚点全部落在**产品代码 / 真相源文件**上
  （守卫是检测器，变异必须动**被检测的东西**）：
  动作守门套件的真相源被指向别的文件 / runner 不再从包读黄金集 /
  判定层金标副本的路径少一级 / 动作守门套件又混进 `golden_set` 段。
  ⇒ 变异注册表 **941 → 945 条**，`--check-anchors` **945 条全部恰好命中 1 次**。
- **改锚 2 处**：① `probe_pack_golden_checks_red.py` 的变异⑧（见上）；
  ② `verify_e2e_catches_regressions.py` 里 `[8-S]` 那条变异**注释**里写着的旧路径
  （锚点本身在 `ObservabilityPage.tsx`，未动 ⇒ 只是注释口径）。
- ⚠️ **这 4 条新变异本轮只做了「锚点复检」，没有实跑** ⇒ 新守卫的 14 条用例在
  **后端用例级覆盖矩阵**里登记为「**待补测**」⇒ 性质的红目前由**探针 16/16** 证，
  **矩阵口径**的那一轮实跑属 4-4c。

### (5) 覆盖矩阵剪枝：一处「改名 ⇒ 清单过期」

`tests/test_observability_snapshot_truth.py::test_t1_golden_total_matches_golden_set_json`
在本轮**改名**为 `..._pack_golden_set`（断言对象从遗留 json 换成包黄金集）⇒
覆盖矩阵里那条登记**指向了不存在的用例** ⇒ 剪掉。
⭐ 但**没有**把它按新名登记回去：实测证据快照（`deliverables/engineering-assurance/**`）
里记的是**旧用例名** ⇒ 新名**没有实测背书** ⇒ 按「未跑 ≠ 通过」的纪律，
它进的是「**待补测**」而不是「已受管」⇒ **历史证据一个字都没改**。

### (6) 实测（本轮）

- 后端全量：`pytest tests/` 分 4 段跑（`run_tests_safe.ps1`）—— **3461 passed / 5 skipped / 0 failed**
  （core **3108** / 5 skipped + evaluation **134** + learn12 **51** + learn345 **168**；
  收集数 **3466** = L0 **3247** + L1~L5 **219**）。
  ⭐ 收集数 **3452 → 3466（+14）** = 本轮新增守卫的 **14 条**。
  ⭐ 首跑有 **5 条失败**，全是「变异注册表 941 → 945」引发的**数字漂移**
  （CI 预算块的 `entries` 与矩阵冻结台账的合计）⇒ 那是**本轮自己制造的**，
  不是回归 ⇒ 重算两个生成产物 + 更新预算块后复跑全绿。
- E2E 离线档：`pytest tests_e2e -m e2e --offline-llm` —— **64 passed / 10 skipped / 0 failed**（165.87s）
  （10 条 skip = 真模型冒烟在离线档的**整档跳过** —— 跑了也是假绿）。
- 前端：`npm test`（vitest）—— **119 文件 / 1064 条全绿**（152.46s）+ `npm run typecheck` 全绿。
  ⚠️ **首跑有 1 条失败**（`tests/autonomyPanel.test.tsx`）⇒ 单跑该文件 **18/18 通过** ⇒
  全量并发下的偶发（jsdom 环境争用），**与本轮改动无关**（本轮只改了前端的一个注释与一处真值来源）。
- 动作守门套件：`python -m app.evaluation.runner --suite task` ⇒ **9 条全 OK**
  （3 条 `expect_gate=fail` 仍按原判据红）
  ⇒ 3 条已删岗位（ops/finance/sales）的用例**改语境不改判据**（`employee`/`goal` 文本改成现役岗位
  `it_support`/`hr_assistant`，`ledger` 与风险档/状态/`expect_gate` **一字不动**）⇒ 覆盖不降。
- 变异锚点：`--check-anchors` ⇒ **945 条**全部恰好命中 1 次。
- 自证红探针：`scripts/dev/probe_slice4_eval_truth_red.py` ⇒ **16/16 全红**（隔离副本模式，工作树一个字节没动）；
  改锚后的 `scripts/dev/probe_pack_golden_checks_red.py` ⇒ **8/8 全红**。
- 静态检查：`ruff check app tests scripts tests_e2e` 全绿；`mypy` **128 个文件**全绿。
- CI 预算：`ci_timeout_budget.py check` ⇒ ✅ 预算与上限自洽（`entries` 941 → **945**，超时上限不动）。

⚠️ **本轮不动的**：
1. **真模型档 48 条**仍被配额挡住 ⇒ `docs/baseline/slice1-pack-golden-real.json` 的 L3 数字
   仍对应**旧分词实现** ⇒ 不许说成当前代码的数字。
2. **向量路**不可用（4.5GB 嵌入模型未下载）⇒ 检索仍只走 BM25。
3. **浏览器级 e2e（Playwright）**本机未跑完整栈 ⇒ 4 份审批相关 spec 仍 skip（**skip ≠ 通过**）。

## 2.36 ⭐ 2026-12-07 第十七轮：切片 4 · 4-4b —— **CI 口径收口**

### (1) 为什么 CI 口径要单独立一轮

CI 是**唯一**会替我们盯着门禁的地方 ⇒ **它写什么、跑什么，就是「这个项目以为自己守住了什么」的唯一声明**。

而 4-4a 把评估集归位之后，CI 里那两条评估步骤的**口径**变了（真相源换了、套件只剩两个），
但 CI **一行没改** ⇒ 它还在按旧口径自称「跑黄金集」。更要紧的是：

⭐ **`--dry-run` 只验结构，不证明「被消费」**
`--dry-run` 查的是 48 条用例的**字段齐不齐**、负向用例在不在 ——
它**不证明**「包里那份黄金集真的被执行器消费、断言真的执行了」。
⇒ 「评测集随包走」（规约决策 53）在 CI 里**缺了那一半证据**。

### (2) 这一轮改了什么

| # | 改动 | 为什么 |
|---|---|---|
| ① | **CI 新增一步「包黄金集离线档跑批」**（`python scripts/dev/run_pack_golden.py --mode offline --out "${{ runner.temp }}/…"`） | 48 条**真的跑一遍**（假 LLM ⇒ 确定性、**13 秒**、不花钱、不需要真模型）⇒ 「包里那份被执行器消费」在 CI 里**有证据**，且**确定性判据**（脱敏率，一票否决那一档）真的生效。⚠️ 产物写 `runner.temp` ⇒ **不污染工作树** |
| ② | 两条评估步骤的**注释**改成当前真相源 | 注释是给下一个人的口径声明；旧的注释还在说「多跳/派单注入套件」与旧真相源 |
| ③ | ⭐ **新守卫** `tests/test_ci_eval_caliber_guard.py`（**9 条**） | CI 口径腐化是**最难发现**的一类腐烂：CI 不跑 ⇒ 没人看；CI 跑 ⇒ 跑的是错的东西，照样绿 ⇒ 没有任何东西会红 |
| ④ | ⭐ **新探针** `scripts/dev/probe_ci_eval_caliber_red.py` ⇒ **8/8 全红** | 变异目标是 **ci.yml 自己**；锚点只认**会被执行的命令**（注释里提到某套件名不算「CI 跑了它」） |
| ⑤ | 变异注册表 **+6 条**（945 → **951**），锚点全部落在 ci.yml 的**命令**上 | 与 4-4a 同批登记 |

### (3) 新守卫：9 条，守「CI 声称自己跑什么」

| 组 | 条数 | 守什么 |
|---|---|---|
| **R1** 两个套件都在 CI 里 | 3 | 答案文本套件的结构档（`--dry-run`）+ 动作守门套件（`--suite task`）；ci.yml 存在且不是空壳（扫描面自检） |
| **R2** 包黄金集离线档跑批在 CI 里 | 2 | `--mode offline` 那一步必须在；产物必须写 `runner.temp`（不许污染工作树里的生成产物） |
| **R3** 已退役的东西不许回 CI | 3 | `--suite multihop` 等退役套件入口 / 三份已删评估集 / 两个已退役脚本 ⇒ **不许出现在 CI 的命令里** |
| **R4** 变异有效性 job 还在 | 1 | `test-guard-effectiveness` 必须存在（它是 4-4c 重建小矩阵的**接回点**）。⚠️ **不钉条数** —— 条数会随 4-4c 变，钉死会让合法改动必红 |

⭐ **判据只看「会被执行的命令」**：ci.yml 的注释里提到某个套件名**不算**「CI 跑了它」
⇒ 注释与行为分开判，避免「改个措辞就假红」与「真跑了退役套件却没人管」。

### (4) 本轮的一个**事实**：旧变异矩阵**没有** no-op

按决策 70（切片 4 收尾时按新架构为承重墙**重建一份小矩阵**），先测清旧矩阵的现状：

- 变异注册表 **951 条**里，**锚点目标文件全部存在**（0 条指向已删文件）⇒
  **旧矩阵没有 no-op 变异**（切片 1/2 删代码时，指向被删文件的条目**随守卫一起退役**了 —— 决策 70 的纪律生效）。
- ⇒ 4-4c 的「重建小矩阵」**不是救火**，而是**做减法**：
  只保留守**承重墙**（合规层 / ActionBus / 任务状态机 / 审批恢复 / 检索权限 / 包加载 / 内核）的变异，
  其余（旧编排、旧判定层、旧工具链）随功能同生共死地退役。

### (5) ⭐ 本轮抓到的两处真问题（都是**本轮自己制造**的）

**① 全量首跑红了 1 条：4-4b 的新探针被 4-4a 的守卫抓到**

4-4b 的新探针 `probe_ci_eval_caliber_red.py` 里**硬编码**了旧评估集 / 已退役脚本的文件名
（它要构造「CI 又引用了已删除的遗留评估集」那条变异 ⇒ **必须**写出那些名字），
而 4-4a 的守卫 R1 有一条「**代码里不许引用旧文件名**」⇒ 首跑 core 段 **1 failed**。

⇒ 处置：把新探针加进 4-4a 守卫的**豁免表**（`EXEMPT_CODE_FILES`）——
那条豁免表本来就规定「守卫与探针自己**必须**提到这些名字」，
4-4b 的新探针是同一类文件（它构造的是「CI 引用旧名」的变异）⇒ 属既有口径，不是新开口子。

**② ⭐ 4-4a 遗留的一条「装饰变异」：R5 锚点命中了却打不红**

复跑 4-4a 探针时抓到：**R5「切片 0 基线表不再声明自己已冻结」这条变异打不红**
⇒ 守卫仍然绿 ⇒ 那条变异是**装饰**（锚点失效/性质没被破坏的变异 = no-op，**比没有变异更危险**）。

- 根因：守卫 R5 判据只查「**冻结**」二字是否出现在表里；
  而 4-4a 给那张表新加的抬头里也写着「本表是**冻结**的历史快照」
  ⇒ 变异只替掉正文第 28 行那句「冻结为…不再刷新」，**抬头那句还在** ⇒ 性质没被破坏 ⇒ 守卫绿是对的。
- ⇒ 处置：**收紧守卫判据**（不是改探针）：改查真正承载「不再刷新」这个意思的「**不再刷新**」那句声明本身。
  现有变异恰好就替换掉那句 ⇒ 变异不用改就打红。
- ⭐ **教训**：「关键词出现过」这种**弱判据**会在**文档长出第二处同名措辞**时静默失效
  ⇒ 判据要挑**唯一承载那个意思**的措辞。

### (6) 实测（本轮）

- 后端全量 4 段（复跑确认）：core **3117 passed / 5 skipped / 0 failed**（17:50）+
  evaluation **134** + learn12 **51** + learn345 **168** ⇒ **3470 passed / 0 failed**。
  ⭐ 收集数 **3466 → 3475（+9）** = 本轮新增 CI 口径守卫的 **9 条**。
  ⭐ 首跑有 **1 条失败**（core 段），是**本轮自己制造的**（新探针撞上 4-4a 的旧名守卫）⇒ 修掉后复跑全绿。
- CI 口径守卫：**9 passed**；其探针 **8/8 全红**（隔离副本模式，工作树一个字节没动）。
- 4-4a 守卫：**14 passed**；其探针 **16/16 全红**（收紧 R5 判据后复跑确认）。
- 变异锚点：`--check-anchors` ⇒ **951 条**全部恰好命中 1 次。
- CI 预算：`ci_timeout_budget.py check` ⇒ ✅ 自洽（`entries` 945 → **951**，超时上限不动）。
- 冻结台账：`map_mutation_matrix_to_slices.py --write` ⇒ 重算（**保留 806 → 812**，合计 951）。
- 离线档跑批本机实测：**48 条跑完 / 门禁通过 / 13 秒** ⇒ CI 里接得动。
- 静态检查：`ruff` 全绿；`mypy` **128 个文件**全绿。

⚠️ **本轮不动**：
1. **真模型档 48 条**仍被配额挡住 ⇒ 现有产物的 L3 数字对应**旧分词实现**。
2. **浏览器级 e2e（Playwright）**本机未跑完整栈 ⇒ 4 份审批相关 spec 仍 skip（**skip ≠ 通过**）。
3. **离线档的内容指标不作结论**（产物带 `verdict=wiring_verified_offline`）⇒
   它证明的是「接线通、断言执行了」，**不是**「答得好」。

## 2.37 ⭐ 2026-12-07 第十八轮：切片 4 · 4-4c —— **承重墙小矩阵接回 CI**

### (1) 这一轮之前，事实是什么（**盘点出来的，不是推想的**）

| # | 事实 | 怎么测出来的 |
|---|---|---|
| ① | 旧矩阵 **951 条里 0 条**指向已删文件 | 逐条 `Path(target).exists()`（注册表里的 target 是 **Path 对象**） |
| ② | 决策 70 的「守卫随功能同生共死」**已在切片 1/2 生效完毕** | ① ⇒ 指向被删文件的条目**随守卫一起退役**了，没有「该删未删」的残留 |
| ③ | 冻结台账说「139 条锚点已删」是**误判** | 它按**字符串前缀**判存在性，把 `BACKEND_ROOT/scripts/...` 当路径拼 ⇒ 假阳性。改成按真实 Path 判 ⇒ **0 条** |
| ④ | 承重墙池 **35 个守卫文件全部已有红证据** | 23 个有矩阵条目 + 12 个有**探针**（harness 预算探针实跑 10/10 全红）。⚠️ 我第一版盘点**漏了探针这一路**，据此发出的问卷前提是错的，已作废重问 |
| ⑤ | 真正的空白只有 **5 个**守卫文件 | 矩阵/探针/豁免三者皆无 |
| ⑥ | **合规层 0 条、内核工具循环 1 条** | 按锚点目标路径归域统计 ⇒ 这两面（切片 1 建的**新**承重墙）**从来没被变异证明过** |

⇒ ⭐ **「退役 951 条」这个设想站不住**：那些条目守的是**现存活代码**，
删掉等于丢掉真实有效的变异证据 ⇒ 4-4c 改成**分层**（承重墙必跑 / 其余留档可手动跑），
**一条现有效条目都没删**。

### (2) 这一轮改了什么

| # | 改动 | 为什么 |
|---|---|---|
| ① | ⭐ **新模块 `scripts/dev/wall_scopes.py`** —— 承重墙归域的**单一真相源** | 名单会被**四处**用到（运行档 / 预算 / 台账 / 守卫）⇒ 写四处就是四个真相源 ⇒ 必然漂移 |
| ② | ⭐ **新运行档 `--suite wall`**（只跑承重墙那一档） | 规约决策 70 + 测试决策节：「收尾时**只为承重墙**重建一份小矩阵」 |
| ③ | ⭐ **CI 的 `test-guard-effectiveness` 改跑 `--suite wall`**，分片 **6 → 2** | 承重墙档实测 116 条 / 21.6 分钟 ⇒ 2 片各 ≈ 11 分钟。⚠️ 片数跟着**实际跑的规模**走；`ci_timeout_budget.py check` **交叉核对** `matrix.shard` ↔ `@budget shards` |
| ④ | ⭐ **补 15 条变异**（合规层 8 + 内核工具循环 4 + 巡检契约 3） | ⑥ ⇒ 这两面 + 巡检契约**从来没被证明过**。变异全部打在**产品侧的单点判定分支**上 |
| ⑤ | **预算脚本认「CI 跑的是哪一档」**（`read_ci_suite` 从 ci.yml 读） | 预算必须**跟着 CI 的实际命令走** ⇒ 唯一真相源 = ci.yml 里那条**会被执行**的命令 |
| ⑥ | **冻结台账口径修正**（按真实存在性 + 承重墙分列） | ③ ⇒ 原来的口径会骗人 |
| ⑦ | ⭐ **新守卫 `tests/test_wall_matrix_guard.py`**（**16 条**） | 承重墙名单不许悄悄变窄（某一面 0 条 ⇒ 那面墙失守且没人知道） |
| ⑧ | 5 个空白守卫**逐个看过** | 1 个补了 3 条变异（巡检契约）；4 个写明豁免理由（断言对象在**测试脚手架 / 判定器自身 / 声明式包数据 / 文档↔代码事实**里 ⇒ 无产品侧分支可破坏） |
| ⑨ | ⭐ **PR 门禁接回**（那个 job 的 `if` 条件加上 `pull_request`） | 4-4c 的目标就是「接回 CI」⇒ 实测发现**命令里已经有 `--suite wall`，但条件仍是「只手动跑」** ⇒ 「命令里有它」**不等于**它进了门禁 ⇒ 补上条件 + 新守卫 R5 钉住 |
| ⑩ | **预算守卫的夹具改成跟 CI 的套件档走** | CI 改跑承重墙档后，6 条预算守卫红了：夹具造的是**全量**条数的成本制品，而真 CI 跑**承重墙档** ⇒ 两口径混搭 ⇒ 那个红与夹具对不对无关 |

### (3) 承重墙那五面与它们的条目数

| 承重墙 | 条数 | 覆盖的守卫文件 |
|---|---|---|
| 合规层（每条对外答案必过合规层） | **8** | `tests/kernel/test_kernel_compliance.py`（7）+ `tests/test_disclaimer_eval_consistency.py`（1） |
| ActionBus（副作用唯一出口） | **18** | `tests/actions/*` + `tests/evaluation/test_action_guards.py` |
| 状态机与审批（任务状态机 / 审批恢复） | **48** | `tests/tasks/*` + 巡检契约 |
| 检索权限（检索范围显式传、每条召回路径都读） | **38** | `tests/retrieval/*` + 权限类守卫 |
| 内核工具循环（单 agent 内核 3 节点 + 工具契约） | **5** | `tests/kernel/test_kernel_graph_shape.py` |
| **合计（CI 必跑）** | **117** | 35 个守卫文件，**0 个前端文件** |

⭐ **判据是「锚点目标文件」而不是「被测守卫文件」**：变异的作用是破坏**产品行为**
⇒ 它锚在产品代码上（`app/actions/bus.py` 守的是 ActionBus 那面墙）。

### (4) ⭐ 本轮抓到的三处真问题

**① 「挂错守卫 ⇒ 变异打空」**
新写的「本轮没解决改看加了条款的正文」那条，先挂在 `test_safety_rules_per_answer.py`
⇒ **实跑仍绿** ⇒ 那条性质当时**根本没人守**。真正的守卫是
`test_disclaimer_eval_consistency.py::test_disclaimer_does_not_make_every_answer_unresolved`
⇒ 改挂后打红。
⇒ **教训**：挂错守卫不是「失败」，是**更坏的静默失效** ⇒ 必须实跑，不能只看锚点命中。

**② 锚点命中 0 次的两种成因（本轮各撞一次）**
- **no-op 变异**：把 `body = text` 改成 `body = text` ⇒ 什么性质都没破坏
  ⇒ 锚点**命中了**但性质没变。⇒ 锚点必须打在**判据本体**上，不是它的快照。
- **锚不唯一**：`"degraded": True` 在文件里出现 6 次 ⇒ 锚点命中 6 次
  ⇒ 「改哪一处全凭运气」⇒ 变异可能打在**没被测的那一处**。
  ⇒ 锚点必须**唯一**（锚在块内唯一的一行）。

**③ 我自己改预算脚本时，把既有变异的锚点改失效了**
把 `if entries != declared:` 改成 `if entries != declared and ci_suite is None:`
⇒ 那条既有变异（`[w9] CI 预算守卫：注册表条数与预算块不符时不再报错`）的锚点失配。
⇒ 处置：**保留原锚点行**，把套件判断挪进内层 `if`。
⇒ ⭐ **教训**：改一个**被变异锚定**的文件时，改完必须立刻 `--check-anchors`。

**④ 「命令里有它」≠「它进了门禁」（本轮差点又留一个洞）**
`--suite wall` 早就写进 CI 命令里了，但那个 job 的 `if:` 条件**仍然是「只手动跑」**
⇒ PR 上**根本不会跑**它 ⇒ 「小矩阵接回 CI」只是注释里的一句话。
⇒ 处置：条件补上 `pull_request`（与 `test-e2e-fullstack` 同款），
并加守卫 R5 **直接读那个 if 条件**（判据落在**会被执行的条件**上）。

**⑤ 夹具与真 CI 口径混搭 ⇒ 6 条预算守卫一起红**
CI 改跑承重墙档后，预算的「条数」口径从**全量**变成**那一档**。
而两个预算守卫的夹具仍按**全量**造成本制品（当时 969 条）⇒ 回填写出的条数
与 CI 实际会跑的那一档（117 条）对不上 ⇒ `check()` 自检红 ⇒ **6 条一起红**。
⇒ ⭐ **红因与「夹具对不对」无关** —— 和 7-AH 那次踩坑同款：
**夹具必须自带它所依赖的那份口径**（套件档也读自真 ci.yml，不写死）。
⇒ 处置：两个守卫的期望都改成 `suite=read_ci_suite(变体)` ⇒ 变体与期望**同源**。

**⑥ 「同级脚本模块」被依赖契约守卫当成第三方包**
`import wall_scopes`（裸名）⇒ 那条守卫只认得本仓的**顶层包**名（app / scripts / …），
认不得「同级脚本模块」⇒ 本仓自有的代码被判成**没声明的第三方依赖** ⇒ 必红。
⇒ 处置：改成**包路径**导入（`from scripts.dev import wall_scopes` ⇒ 顶层名 = `scripts`）
⇒ 那条守卫的判据照旧成立，**不必**动它（守则：守卫不许为了「让它绿」而改判据）。

**⑦ 新写的守卫文件必须**入矩阵**（否则它们的用例性质没人证明）**
后端覆盖矩阵的 R8 要求「注册表挂载的**每一个**后端守卫文件都要入册」，
R9 要求「每条用例要么被实测证明、要么登记进待补测清单」。
⇒ 本轮新挂的 5 个守卫文件（合规层 / 内核图形状 / 巡检契约 / 免责声明一致性 /
  承重墙小矩阵）**全都不在受管集合里** ⇒ 一条用例都没进过完整性防线。
⇒ 处置：① 承重墙档整轮 + 本轮 19 条新变异的**实测证据**落成新快照
（`deliverables/engineering-assurance/S4-mutation-case-map.snapshot.json`，
并登记进 `backend_case_evidence.py::SNAPSHOT_PATHS` 这张唯一真相源）；
② `backend_matrix_expand write` 按事实重算清单（受管 116 文件 / 登记 406 /
豁免 470 / 待补测 450）。

### (5) 实测（本轮）

- 承重墙**分两片**（CI 口径，**117 条**）：片 0 **59 条全打红 / 677.5 秒**、
  片 1 **58 条全打红 / 636.1 秒** ⇒ 两片合计 **117/117 全打红 / 0 条仍绿**。
- 本轮新增的 **19 条 `[4-4c]` 变异**（合规层 8 / 内核工具循环 4 / 巡检契约 3 /
  承重墙守卫 4）单独实跑：**19/19 全打红 / 139.4 秒** ⇒ 落成证据快照 S4。
- 预算按这轮实测回填：`entries 117` / `baseline_seconds 214.8` /
  `per_entry_seconds 9.38` / `shards 2` / `shard_seconds 677.5, 636.1` /
  `timeout-minutes 92`（工具算的 need = 91 ⇒ +1）⇒ `ci_timeout_budget.py check` 自洽。
- 锚点复检：**970 条全部恰好命中 1 次**（`--check-anchors`）。
- 新守卫 `tests/test_wall_matrix_guard.py`：**16 条**；
  探针 `scripts/dev/probe_wall_matrix_red.py`：**10 个变异全红**。
- 相关守卫批（11 个守卫文件）：**122 passed**；
  全量复跑：见 §(7)。

### (7) 全量复跑（4 段，2026-12-07）

| 段 | 结果 |
|---|---|
| core | **3133 passed / 5 skipped / 0 failed**（884 秒） |
| evaluation | **134 passed** |
| learn12 | **51 passed** |
| learn345 | **168 passed** |
| **合计** | **3486 passed / 5 skipped / 0 failed** |

（比 4-4b 的 3470 多 16 条 ⇒ 正好是新守卫的 16 条 ⇒ 数目自洽。）
ruff 全绿 / mypy 128 文件全绿。

⚠️ **5 条 skip 是 skip，不是通过**（浏览器级 e2e 需完整栈 ⇒ 本机未跑）。

### (6) ⭐ 口径与未完成的部分

⚠️ **本轮的口径变化**：
1. **`@budget entries` 从「全量注册表条数」变成「CI 实际跑的那一档的条数」**
   —— 因为 CI 现在跑 `--suite wall` ⇒ 预算必须按那一档算，否则上限算错。
2. **冻结台账从「按切片前缀猜」改成「按文件真实存在性」+ 承重墙分列**。
3. **`test-guard-effectiveness` 的触发条件从「只手动跑」改成「手动 + 合并前」**
   —— 即 PR 门禁**真的接回去了**（接回点见 §(4)④）。

⚠️ **本轮没做 / 不作结论**：
1. ⛔ **旧矩阵的其余 853 条**（前端为主）**没有删**，但**不再进 CI 必跑** ——
   它们仍可用 `--only` / 手动全量跑覆盖。⚠️ 这意味着「前端那 411 条变异」
   从此**只在手动轮里有证据** ⇒ 属「未跑 ≠ 通过」，不是「已通过」。
2. ⛔ **真模型档 48 条**仍被配额挡住；**浏览器级 e2e** 本机未跑完整栈。
3. ⛔ CI 上的 `--suite wall` **没在真实 CI 里跑过**（本机两片实测通过）。
4. ⛔ **向量路**（4.5GB 嵌入模型）本机未下载；**包图谱种子**未进真 Neo4j。

## 2.38 ⭐ 2026-12-07 第十九轮：切片 4 · 4-5 —— **终测标尺（终点数字落盘）**

### (1) 为什么必须有这一轮（缺口是什么）

切片 4 的验收写死两条（规约切片表）：「**AGENTS.md 不超过 600 行**；
**标尺数字全部落盘**」。
⇒ 4-3 已达成第一条（AGENTS.md 404 行）；
⇒ 第二条缺的就是**一张终点表**：切片 0 立过**起点表**
（`docs/baseline/slice0-baseline.md`）并把它**冻结**（「起点不许被擦掉」），
⇒ 到收尾时**没有终点** ⇒ 「重构把它改成了什么样」这个问题**答不出来**。

⚠️ 而切片 0 那张表**已经退役了它的测量脚本**（`measure_slice0_baseline.py` 删除）
—— 原因写得很清楚：它依赖的三份遗留评估集被删 ⇒ **脚本没法重跑**
⇒ 「看起来还能刷新」的按钮成了**装饰** ⇒ 表也**没法再校验过期**。

⇒ ⇒ 4-5 的交付物 = **一张可重跑的终点表** + **把它钉住的守卫**。

### (2) 这一轮改了什么

| # | 改动 | 为什么 |
|---|---|---|
| ① | ⭐ **新测量器 `backend/scripts/dev/measure_slice4_final.py`**（`--write` / `--check` / `--json`） | 终点表必须是**生成产物**；且**只依赖还存在的东西**（包黄金集 / 仓库级动作守门集 / 变异注册表 / 内核图 / 教学包副本）—— **不引用任何已退役评估集** |
| ② | ⭐ **终点表 `docs/baseline/slice4-final-baseline.md` + `.json`** | 「起点 → 终点」逐项对照；另有「架构不变量」「未跑 / 不作结论」「已知残留」三节 |
| ③ | ⭐ **新守卫 `tests/test_slice4_final_baseline_guard.py`**（**13 条**） | 表会腐烂：手抄的数必然漂，漂了没人抓 ⇒ 表就在骗人 |
| ④ | ⭐ **新探针 `scripts/dev/probe_slice4_final_baseline_red.py`**（**6 个变异全红**） | 每条新守卫必须证明自己能红 |
| ⑤ | **后端用例数复用 `docs/test-counts.json`**（既有生成产物） | 单一真相源 ⇒ 不重复收集、不两处各数一遍 |

### (3) 终点数字（起点 → 终点，实测）

| 维度 | 切片 0 起点 | 终测 |
|---|---|---|
| 运行期图 | 20 业务节点 / 62 边 | **3 业务节点** / 5 边 |
| 状态键 | 32 | **21** |
| 判定层（产品侧） | 1968 行 | **0 行**（教学包自足副本 2344 行） |
| 变异矩阵 | 1232 条 | **970 条**（承重墙 **117 条** = CI 必跑那一档） |
| 评测集 | 48 + 9 + 6 + 4 | 答案文本 **48**（包）+ 动作守门 **9**（仓库级） |
| 领域字面量 | 53 处 / 19 文件 | **6 处 / 6 文件**（见「已知残留」） |
| 后端单测 | 352 文件 / 85202 行 / 3890 用例 | 334 文件 / 77944 行 / **3504 用例**（⚠️ 这是 **4-5 当时**的数；4-6 之后 = **3508**，见 §2.39(7.1)） |
| 后端 E2E | 9 文件 / 2558 行 / 48 用例 | 12 文件 / 4220 行 / **74 用例** |
| 前端单测 / E2E | 125 / 25230 行 · 50 / 13587 行 | 122 / 24911 行 · 49 / 13223 行 |

⚠️ **后端单测文件与行数下降、用例数也下降** —— 这不是矛盾：
**旧编排（20 节点 / 599 行画像）整体退场** ⇒ 随功能删掉的守卫**比新增的多**
⇒ 文件、行数、用例数一起降（用例 3890 → 3504，**−386**）；
而本轮重构过程中**新增**的守卫（承重墙 16 条 + 终点表 11 条 …）都落在**变小的**集合里。

### (4) 本轮抓到的三处问题（探针逼出来的）

**① 我自己写的守卫有条「弱判据」（同 4-4a 的教训）**
「未跑那一节被删」原本判的是**「文中出现过『未跑 / 不作结论』这七个字」**
⇒ 而表头的引言里也写着「另有『未跑 / 不作结论』一节」⇒ 删掉整节**照样绿**。
⇒ 修法：判据落在**标题行**上（`^## … 未跑 / 不作结论`）。

**② 一条变异「红」得不是它该红的原因（假红）**
给 JSON 里塞一句 `# 变异: …` 注释 ⇒ JSON 直接解析失败 ⇒ 守卫「红」是因为
**文件坏了**，不是它抓到了「MD 与 JSON 分叉」⇒ **假红比假绿更坏**。
⇒ 修法：变异只改数字，保持 JSON 合法。

**③ 挂错守卫 ⇒ 变异打空**
变异改的是**标题**，而期望变红的用例是「逐项在场」那条 ⇒ 项名还在表里
⇒ 它**本来就该绿** ⇒ 变异什么也没证明。
⇒ 修法：期望的用例改成**「整节被删」那条**（这才是这条变异要打的东西）。

**④ 表在指路到虚空（本轮自己踩到，守卫又补了一条）**
终点表 §2 指名了几条守卫（谁在钉哪条不变量）⇒ 我第一版把 LLM 预算守卫写成
`tests/kernel/test_llm_call_budget_guard.py` ⇒ **那个文件不存在**
（真名 `tests/test_llm_call_budget.py`）⇒ 读者按它去找一无所获。
⇒ 处置：**新守卫 R7**：表里提到的每个文件路径都必须**真的存在**。
（同一轮里 R7 还顺手抓出第二处：`slice1-pack-golden-real.json` 写成了裸文件名
⇒ 已改成 `docs/baseline/…` 全路径。）

**⑤ 起点列的判据从「存在性」收紧成「定位到行」**
原本的判据是「起点列里每个数字都能在冻结表**任何地方**找到」⇒ **太弱**：
`31` 在冻结表 §2 的说明文字里出现过 ⇒ 把状态键的起点改成 31 也照样绿。
⇒ 收紧成「**§1 实测基线那张表的对应行**里出现」（小节 + 行标题片段两级定位；
领域字面量的 53 处/19 文件在 §2.1 ⇒ 该锚允许指向多行）。
⇒ 探针补了一条**弱判据会放过**的变异（`32` → `31`）⇒ 现在它打红。

⚠️ 另外两处**环境缺件**造成的假红：隔离副本少了 `backend/tests_e2e/`
⇒ 测量器 SystemExit ⇒ 守卫「红」是因为环境不全 ⇒ 已补进副本。

### (5) 未跑 / 不作结论（本表已把它们**写在表里**，不藏在交付报告里）

1. ⛔ **真模型档 48 条**（配额 429）⇒ `slice1-pack-golden-real.json` 的 L3 数字对应**旧分词实现**。
2. ⛔ **浏览器级 e2e**（Playwright）本机未跑完整栈 ⇒ 4 份审批 spec 仍 **skip** ⇒ **skip ≠ 通过**。
3. ⛔ **向量路**（4.5GB 嵌入模型）未下载 ⇒ 检索侧数字只是**词法路（BM25）**口径。
4. ⛔ **包图谱种子**未进真 Neo4j ⇒ 图谱路数字未取。
5. ⛔ **CI 上的 `--suite wall`** 未在真实 CI 跑过（仅本机两片实测通过）。
6. ⛔ **旧矩阵其余 853 条**不再进 CI 必跑 ⇒ 只在手动轮里有证据。

### (6) 已知残留（实测到、**尚未清零**）

产品代码里仍有 **6 处**包字面量（`app/config.py` 的默认包路径与默认角色名，
外加四个模块 `__main__` 自检块里的夹具数据）⇒
「**换一个垂类不改产品代码**」这条不变量**尚未完全成立**
（守卫的规则 B 允许它们存在，但要求登记归属切片 ⇒ 目前登记在切片 2/3 名下）。
⇒ 留在表里，是**残留**不是**通过**。

> ⭐ **切片 4 · 4-6（§2.39）已把这处残留清零**：产品代码实测 **0 处 / 0 文件** ⇒
> 「换一个垂类不改产品代码」这条不变量**成立**（本节保留为**历史记录**）。

### (7) 实测（本地）

| 项 | 结果 |
|---|---|
| 新守卫 `test_slice4_final_baseline_guard.py` | **13 passed** |
| 探针 `probe_slice4_final_baseline_red.py` | **6/6 自证红** |
| 终点标尺 `--check` | ✅ 与实测一致 |
| 后端全量（4 段） | core **3146** + evaluation **134** + learn12 **51** + learn345 **168** = **3499 passed / 5 skipped / 0 failed** |
| ruff / mypy | 全绿 / 128 文件全绿 |

（收集数 3504 = 3499 passed + 5 skipped ⇒ 数目自洽。）

### (7.1) ⭐ 收紧后的**全量复跑**（13 条守卫那一版）

本轮把守卫从 11 条收紧到 **13 条**（R2 从「存在性」改成「**定位到 §1 对应行**」，
并补 R2b「映射不许漏行」）⇒ **收集数 3503 → 3504** ⇒ 上一版的 3498 那个数
**不再对应当前代码** ⇒ 必须**重跑全量**，否则台账上的数是旧的。

| 项 | 结果 |
|---|---|
| 全量复跑（4 段，`run_tests_safe.ps1`） | core **3146** + evaluation **134** + learn12 **51** + learn345 **168** = **3499 passed / 5 skipped / 0 failed**（19m37s + 1m02s + 0m08s + 0m28s） |
| 复跑后 `readme_test_counts --write` / `measure_slice4_final --write` | 已刷新（终点表与 README 的用例数**跟着守卫走**） |
| 复跑后 `measure_slice4_final --check` | ✅ 与实测一致 |

⚠️ 这条纪律是**本轮踩出来的**：守卫一改 ⇒ 收集数变 ⇒ 台账里的数变旧
⇒ **「上一轮全绿」不等于「这一轮全绿」** ⇒ 未重跑之前不许把旧数当新数写。

### (8) ⭐ 切片 4 的验收结论

| 验收判据（规约切片表） | 状态 |
|---|---|
| AGENTS.md 不超过 600 行 | ✅ **408 行**（4-3 达成，4-5 只加了 4 行指向终点表） |
| 标尺数字全部落盘 | ✅ 终点表 `docs/baseline/slice4-final-baseline.md`（+ `.json`）+ 4-4c 的 CI 预算块 + 本节 |

⇒ **切片 1–4 全部收尾**；剩下的是**已知残留与未跑的测量**（§(5)(6)），
它们**不是**「已完成」的一部分 —— 需要时另起一轮处理。

## 2.39 ⭐ 2026-12-07 第二十轮：切片 4 · 4-6 —— **领域字面量残留清零**

### (1) 为什么要有这一轮（缺口是什么）

4-5 的终点表把「领域字面量 **6 处 / 6 文件**」写进「**已知残留**」⇒
它的含义很明确：「**换一个垂类不改产品代码**」这条不变量**尚未成立**。

⚠️ 而更糟的是**当时那条守卫已经不咬人了**：

| 症状 | 真相 |
|---|---|
| 规则 B 是「命中必须登记归属切片」 | 登记的是**切片 2 / 切片 3** ⇒ **两片都做完了** ⇒ 登记**已过期** |
| 过期登记 + 过期规则 | = **永远绿** ⇒ 那条守卫当时是**装饰** |
| 「包声明的字面量」清单是**硬编码**的 | 注释写着「切片 1 起改为从 `pack.yaml` 读取」，**代码里没改** ⇒ 清单含 6 个**随旧画像删掉**的角色名（知识管家 / 业务专家 / IT 工程师 / 工单专员 / 接线员 / 小助手）+ 4 个**从未在任何包里出现过**的岗位 id（finance / sales / ops / front_desk / researcher） |

⇒ 4-6 = 把这条守卫**从「愿望」变成「事实」**：清单**从包现算** + 判据**零容忍** + 产品代码**清零**。

### (2) 这一轮改了什么

| # | 改动 | 为什么 |
|---|---|---|
| ① | ⭐ **守卫 `tests/test_domain_literal_scan.py` 整体改写**（3 条 → **6 条**） | 清单**从 `packs/*/pack.yaml` 现算**（真相源 = 包本身）；判据改**零容忍**（台账退休）；自检改**与现场数据解耦** |
| ② | ⭐ **产品代码清零 9 处**（见 §(3)） | 「换一个垂类不改产品代码」这条不变量**成立** |
| ③ | ⭐ **新探针 `scripts/dev/probe_domain_literal_scan_red.py`**（**5 个变异全红**） | 每条新守卫必须证明自己能红 |
| ④ | **终点表 + 测量器** 随「残留清零」改写（§4 渲染「无残留」；§2 不变量行改成「产品代码**零命中**」） | 残留清零后，表里若还留着「尚未完全成立」⇒ 两句话互相打架 ⇒ 表在骗人 |
| ⑤ | **终点表守卫加一条**（`test_residue_section_lists_every_hit`） | R4 只核对**数字** ⇒ 「有 3 处残留但表里只列 1 个文件」它照样绿 ⇒ 少列的那两条**没人看得见** |
| ⑥ | **规约回写**（用户故事 45 + 对账表第 14 行） | 那条故事此前只是**愿望**，现在要写清**口径**（什么算耦合、什么不算） |

### (3) 清零明细（实测 9 处 ⇒ 0 处）

| 文件 | 原来 | 改成 | 为什么安全 |
|---|---|---|---|
| `app/config.py` | `Path(...).name or "it_support"` | **取不到目录名 ⇒ 直接抛** | ⭐ 它是**静默兜底** —— 环境变量指了个没有目录名的路径时，进程会**假装**用的是 IT 包 ⇒ 存储命名空间（向量集合 / BM25 路径）会写到**别的包**那个空间里 ⇒ 那种错**不会报错** ⇒ 改成 fail-closed（与决策 66「加载失败 = 进程起不来，不降级」同款） |
| `app/actions/bus.py` | `employee_id="hr_assistant"` | `"emp_selfcheck"` | `__main__` 自检块里的**任意**员工 id |
| `app/memory/org_facts.py` | `employee_id="hr_assistant"` | `"emp_selfcheck"` | 同上 |
| `app/tasks/repo.py` | `employee_id="hr_assistant"` | `"emp_selfcheck"` | 同上 |
| `app/actions/resume.py` | `employee_id="hr"` | `"emp_selfcheck"` | 同上 |
| `app/actions/resume.py` | `args={"to": "finance"}` | `"team_selfcheck"` | 自检里给动作收件人的**任意**字符串 |
| `app/tasks/queue.py`（4 处） | `employee_id="hr"` | `"emp_selfcheck"` | 自检块里的**任意**员工 id（去重 / 认领语义不依赖具体值） |

⚠️ `queue.py` 那 4 处此前**根本不在台账里** —— 因为旧清单里**没有** `hr`
（它不是旧画像的岗位 id，是**HR 包**的包 id）⇒ **旧守卫看不见它们**
⇒ 这正是「清单写死 ⇒ 口径随包漂移」的代价。

### (4) 守卫改写的三处（每一处都有原因）

| # | 改什么 | 为什么 |
|---|---|---|
| ① | 清单**从包现算**（`load_pack` + `available_packs()`），并**独立重算**做对照 | 判据**不许调用被测对象自己的函数** ⇒ 那条对照用**原始 YAML** 另走一条路（否则「loader 少读了一个字段」这类坏法**查不出来** = 共因失效） |
| ② | 判据改**零容忍**（产品代码一处都不许有） | 「命中登记归属切片」在切片 2 / 3 做完后 = 过期规则 + 过期登记 = 永远绿 |
| ③ | 自检换口径：合成样本能报出命中 / 注释不算 / **扫描面覆盖哨兵文件** | ⭐ 旧口径是「**必须扫得到东西**」⇒ 清零之后它会**因为环境干净而红**（假红）⇒ 判据必须与现场数据无关；「扫错目录 = 永远绿」则用**哨兵文件**钉住（不用「模块数 > N」那种会随重构漂的数） |

⭐ 另外补了**反向自检**（判据本体被摘 ⇒ 喂已知命中必须仍报错）——
这是 4-5 终点表守卫 R5 的同款纪律。

### (5) 探针逼出来的两处「变异打空」

1. **「把 `assert not hits` 改成恒真」这种「摘判据」的变异只会让守卫更绿**
   ⇒ 变异打不到它 ⇒ 换成「判据本体（纯函数 `_offenders_text`）被摘」
   ⇒ 这条变异才打得到（守卫里因此多了一条反向自检）。
2. **扫描面的变异只改了初始化行却留着循环** ⇒ 变异**没落地** ⇒ 守卫当然绿
   ⇒ 改成整块替换。⭐ **变异必须真的落地**，不能只看锚点命中
   （同 4-4c 那条「锚点失效的变异 = no-op，比没有变异更危险」）。

### (6) 口径边界（什么**不算**「垂类耦合」）

- `VRSTAFF_DOMAIN_PACK` 的**默认值** `packs/it_support`：**决策 42 / ADR-0006 明文钦定**
  「默认是 IT 运维包」⇒ 它是**部署默认**，换垂类靠**环境变量**、不改产品代码
  ⇒ 不在口径内（终点表 §4 已把这条写明，别让人误以为漏了）。
- 旧画像的**角色名**（`小助手` / `知识管家` / `业务专家` …）：**当前两个包都不声明任何角色名**
  （决策 10 已把「角色」这个概念退役）⇒ 它们**不是**包字面量 ⇒ 不在这条守卫的口径内。
  ⚠️ 前端链路带仍显示 `小助手`（后端**从不**下发 `type: "role"` 事件 ⇒ 前端那个 reducer 分支
  目前是**死的**）—— 那是**另一件事**（角色机制退场的残留），本轮**不动**
  （改它要动 SSE 协议，而浏览器级 e2e 本机跑不了 ⇒ 未跑 ≠ 通过）。

### (7) 实测（本地）

| 项 | 结果 |
|---|---|
| 守卫 `test_domain_literal_scan.py` | **6 passed**（产品代码 **0 处 / 0 文件**） |
| 探针 `probe_domain_literal_scan_red.py` | **5/5 自证红** |
| 终点表守卫（13 → **14 条**） | **14 passed** |
| 终点标尺 `--check` | ✅ 与实测一致（领域字面量一行：**0 处 / 0 文件**） |
| 变异锚点 `--check-anchors` | ✅ **970 条**，锚点全部恰好命中 1 次（改的产品代码文件全在其中） |
| ruff / mypy | 全绿 / **128 文件**全绿（**改完最后几处又复跑过一次**） |
| ⛔ 承重墙 CI 档 | 本轮**未**把这条守卫接进 `--suite wall`（决策 70 的五面是**运行期**承重墙；这条是**架构不变量** ⇒ 由**探针**自证红）—— 这是**口径边界**，不是遗漏 |
| ⭐ **E2E 离线档**（`pytest tests_e2e -m e2e --offline-llm`） | **64 passed / 10 skipped / 0 failed**（2m39s；那 10 条是**真模型冒烟**，离线档按设计 skip ⇒ **skip ≠ 通过**）—— ⭐ 本轮 `app/config.py` 改的是**启动路径**（`PACK_ID` 派生 ⇒ fail-closed）⇒ 隔离后端进程的启动必须验过 |
| ⭐ 五个 `__main__` **自检脚本**实跑 | `app.tasks.queue` / `app.actions.bus` / `app.memory.org_facts` / `app.tasks.repo` = **OK**（exit 0）；`app.actions.resume` = **FAIL**（**既有缺陷**，见 §(9)） |
| 后端全量（4 段） | 见 §(7.1)（**守卫一改 ⇒ 收集数变 ⇒ 必须重跑**） |

### (7.1) 后端全量复跑

⚠️ 4-6 把守卫从 3 条改成 6 条、终点表守卫从 13 条改成 14 条 ⇒ **收集数变了**
⇒ §2.38 那个 **3499**（收紧到 13 条之后的数）**不再对应当前代码** ⇒ 必须重跑全量。

| 项 | 结果 |
|---|---|
| 全量复跑（4 段，`run_tests_safe.ps1`） | core **3150** + evaluation **134** + learn12 **51** + learn345 **168** = **3503 passed / 5 skipped / 0 failed**（20m35s + 1m03s + 0m08s + 0m24s） |
| 收集数 | **3508** = 3503 passed + 5 skipped ⇒ 数目自洽（3504 → 3508 = 守卫 3→6 与终点表守卫 13→14） |
| 复跑后 `readme_test_counts --write` / `measure_slice4_final --write` | 已刷新（终点表与 README 的用例数**跟着守卫走**） |
| 复跑后 `measure_slice4_final --check` + 终点表守卫 | ✅ 与实测一致（**14 passed**） |

⚠️ 这条纪律是**4-5 那一轮立的，本轮又用了一次**：守卫一改 ⇒ 收集数变 ⇒
台账里的数变旧 ⇒ **「上一轮全绿」不等于「这一轮全绿」** ⇒ 未重跑之前不许把旧数当新数写。

### (8) 切片 4 收尾后的状态

- ✅ **切片 1–4 全部完成**，且**已知残留清零**（4-6）。
- ⛔ **未跑 ≠ 通过**的项**不变**（见 §2.38(5)）：真模型档 48 条（配额 429）/
  浏览器级 e2e（Playwright，本机未跑完整栈 ⇒ 4 份 spec 仍 skip）/ 向量路（4.5GB 模型未下载）/
  包图谱种子未进真 Neo4j / CI 上的 `--suite wall` 未在真实 CI 跑过 /
  旧矩阵其余 853 条不再进 CI 必跑。

### (9) ⭐ 本轮**顺手抓到**的已知残留（**实测到**，当时未修）

> ⚠️ **本节记录的是 4-6 当时的现场**。⭐ **已在切片 4 · 4-7（§2.40）修掉并实测复跑通过**
> ⇒ 下面的「未修」是**当时**的状态，**不是现状**。

**`app/actions/resume.py` 的 `__main__` 自检在 Windows 上跑不出结论。**

- **原症状**：脚本在临时目录清理阶段抛 `PermissionError`（sqlite 句柄仍被持有
  ⇒ Windows 删不掉那个 `.db`）⇒ **自检在报出结论之前就崩** ⇒ 跑它的人只看到
  一段 traceback，**不知道自检到底过没过** ⇒ **死剧本**（跑它比不跑更误导）。
- **实测证据**：本轮把改过的两处值**临时改回原值**再跑，**同样**崩 ⇒
  **与 4-6 的改动无关**（是**既有缺陷**）。
- **本轮修掉的一半**：改成 `TemporaryDirectory(..., ignore_cleanup_errors=True)`
  ⇒ 只吞**清理**错误、不吞自检断言 ⇒ **结论能被看见了**。
- ⚠️ **露出来的另一半（当时未修）**：结论是 **FAIL** ——
  「批准恢复后任务应 DONE，实际 … FAILED / verdict:『计划尚未全部通过，不能收敛为 DONE』」。
  根因 = **自检的期望过期**（切片 3 之后 `harness_run._finalize` 有「计划没全通过不许判 DONE」
  这条承重闸，而自检建的任务**没有计划**）⇒ **过期剧本，不是产品缺陷**
  （产品侧由 `tests/tasks/test_harness_run_guard.py` 等守卫覆盖）。
- ⇒ **要修得按现行契约重写夹具**（建一个**步骤已全部通过**的任务）⇒
  **需要时另起一轮**（本轮**不**顺手改断言 —— 改断言去迎合现状 = 把守卫改绿）。
- ⇒ **其余四个 `__main__` 自检本轮实跑通过**：`app.tasks.queue` / `app.actions.bus` /
  `app.memory.org_facts` / `app.tasks.repo`（四个都是 **OK**，exit 0）。
  ⚠️ 它们**平时没人跑**（pytest 跑的是 `tests/`，不是这些模块当脚本）⇒
  ⇒ **「测试全绿」不等于「自检脚本还活着」** —— 本轮是**第一次**把它们真跑一遍。

⭐ **4-7 的结论（2026-12-08）**：本节记的两处「当时未修」**全部清零** ——
① **根因已定位**（不是「不知道哪个连接还开着」）：`app/api/conversation.py::_ConnMgr.ensure_db`
的**提前 return 路径不关连接** ⇒ **真缺陷**，已修（§2.40(2)(3)）；
② **自检期望已按现行契约重写**（夹具给「一步已通过」的计划 ⇒ DONE 是唯一正确终态）⇒
自检**实跑 exit 0**；⇒ 同时**去掉了临时加的 `ignore_cleanup_errors=True`**（恢复真口径）。

## 2.40 ⭐ 2026-12-08 第二十一轮：切片 4 · 4-7 —— **SQLite 连接泄漏修复 + 自检剧本回正**

### (1) 为什么要有这一轮（缺口是什么）

§2.39(9) 记了一条**当时未修**的残留：`app/actions/resume.py` 的 `__main__` 自检
在 Windows 上**跑不出结论**（清理临时库时抛 `PermissionError`）。

⚠️ **表面上**它是「一个自检脚本坏了」；**实际上**它背后藏着**一个真缺陷**：
**连接开了不关**。本轮把根因挖到底 ⇒ 顺手把两件事都修掉。

### (2) ⭐ 根因（实测定位，不是猜）

| 步骤 | 做法 | 结果 |
|---|---|---|
| 1 | 复现 | `resume.py` 自检在 `TemporaryDirectory` 清理阶段抛 `PermissionError`（`.db` 删不掉） |
| 2 | 排除「与 4-6 改动有关」 | 把 4-6 改过的两处值**临时改回原值**再跑 ⇒ **同样崩** ⇒ 是**既有缺陷** |
| 3 | 定位「谁还开着连接」 | `gc.get_referrers` 对 `sqlite3.Connection` 的归属**不可靠** ⇒ 改用**记录 `sqlite3.connect` 的调用栈**（`traceback.extract_stack()`），再数「还能 `execute` 的连接」 | 
| 4 | 收窄到一条路径 | 触发点是 `app/tasks/task_context.py::permitted_doc_ids_for` → `list_documents()` → `_ensure_documents_table()` + `get_db()` ⇒ **每次两次 connect** |
| 5 | ⭐ 定位到真凶 | `app/api/conversation.py::_ConnMgr.ensure_db()`：`conn = self.connect()` 之后，**`if self._initialized: return` 这条路不关连接**；而 `conn.close()` 只写在**正常路径**的末尾 ⇒ **`_initialized` 为真之后（也就是第一次之后的所有调用）每次都漏一个连接** |

⚠️ **`_ConnMgr.connect()` 每次返回的是新连接**（调用方负责 close）⇒ 这个「调用方负责」
的约定在 `ensure_db` 里**只兑现了一半**。

### (3) 修法（结构性，不是打补丁）

`ensure_db` 改成 `try:` / `finally: conn.close()` ⇒ **统一关闭**：

- 提前 return 那条路**自动被 finally 覆盖**；
- 正常路径的 `conn.close()` 从函数体末尾**移进 finally**（不重复关）；
- 未来**任何人**再往这个函数里加一条 early return ⇒ **不会再漏连接**。

⚠️ 同时**恢复了真口径**：`app/actions/resume.py` 里临时加的
`TemporaryDirectory(..., ignore_cleanup_errors=True)` **被去掉** ⇒
**清理失败就该红，不该被吞掉**（根因已修 ⇒ 吞错误的借口不存在了）。

⭐ **实测证据（修前 → 修后）**：修前 `permitted_doc_ids_for` 之后有 **1 个未关闭连接**
⇒ 临时库**删不掉**；修后 **0 个未关闭连接** ⇒ **临时库可以删掉**。

### (4) ⭐ 自检剧本回正（按现行契约，不是把断言改绿）

`app/actions/resume.py::__main__` 的夹具任务**原来没有计划** ⇒ 批准后重入时
`harness.next_step()` 返回 None ⇒ 直接进 VERIFYING ⇒ 但
`harness_run._finalize` 有「**计划没全通过不许判 DONE**」这条承重闸 ⇒ 收敛到 **FAILED**。

⇒ **这不是产品缺陷，是过期剧本**：现行契约下，**有计划且全通过**才是 DONE 的前提。
⇒ 修法 = **给夹具补一个「一步、已通过」的计划**（`repo.set_plan`）⇒
重入时 `next_step` 返回 None ⇒ 进 VERIFYING ⇒ 按契约收敛到 **DONE**。

⚠️ **判据没有被放宽**：期望仍是 `status == "DONE"`；变的是**夹具**（让它满足前提），
不是**判据**（迁就现状）。**改断言去迎合现状 = 把守卫改绿** —— 本轮没干这件事。

### (5) 新守卫 `backend/tests/test_sqlite_connection_hygiene_guard.py`（**3 条用例**）

| 判据 | 落在哪条用例 | 钉住的性质 |
|---|---|---|
| **R1-a** | 用例 1 | `ensure_db()` **首次**调用（建表那条路）开出来的连接**必须已关闭**（`execute` 抛 `ProgrammingError` 即已关） |
| **R1-b** | 用例 2 | ⭐ `ensure_db()` **第二次**调用（`_initialized` 已为真 ⇒ **提前 return 那条路**）开出来的连接**也必须已关闭** |
| **R2** | 用例 3 | **AST 兜底**：`ensure_db` 必须把 `close` 放进 **`finally`**（⇒ 新加的 early return 自动被覆盖） |
| **R3** | 用例 1 / 用例 2 **内**的反向自检 | 夹具**真的拦到了连接**（记录数 ≥ 1）⇒ 否则 monkeypatch 失效会让 R1 **恒绿**（守卫成了许愿） |

⚠️ **为什么不用「函数体里出现过 close」这种判据**：那条 close **明明在函数体里**，
只是只覆盖了一半路径 ⇒ 那种判据**抓不到**这个 bug ⇒ 必须用**行为判据**（两条路径各自验）
+ **结构判据**（finally）双保险。

### (6) ⭐ 探针实测抓到的**假绿**（守卫自己差点是装饰）

初版守卫**只测了一次调用**，靠 monkeypatch 把 `_initialized` 设成 True。
⇒ **实测发现**：`_ConnMgr.connect()` 在**路径变化时会把 `_initialized` 置回 False** ⇒
⇒ 硬设 True 之后调 `ensure_db()`，`connect()` 先把它打回 False ⇒
**`if self._initialized: return` 根本没被走到** ⇒ 测的其实是正常路径 ⇒
探针的变异「提前 return 不关连接」**照样绿** ⇒ **守卫是装饰**。

⇒ **修法**：守卫改成**连续调两次**（第一次建表立起 `_conn_path`/`_initialized`，
第二次才真走提前 return 那条路），并**断言**「第二次确实走的那条路」
（`_initialized is True` **且** `_conn_path == settings.SQLITE_PATH`）。

⭐ 这是本轮**最重要的一条方法论**：**守卫被探针判为绿，不代表它有效** ——
必须问「这条变异**真的打到了被测的那条路**吗」。

### (7) 探针 `backend/scripts/dev/probe_sqlite_connection_hygiene_red.py`（**4/4 全红**）

| 变异 | 形状 | 期望红在 |
|---|---|---|
| `pre_fix_shape` | **修复前的原形状**（只有正常路径关） | R1-b（第二次调用那条路） |
| `no_close_in_finally` | `finally` 里根本没有 close | R1-a / R1-b |
| `close_outside_finally` | close 写在 try 体**外面**（early return 漏掉） | R1-b |
| `close_inside_try` | close 写在 try 体**里面**（不是 finally） | R2（AST 兜底） |

⚠️ **四条变异都是「整函数替换」**（不是插一行）⇒ 保证**语法合法**：
初版有两条把产品代码改成语法错 ⇒ pytest 退出码 **4 = no tests ran** ⇒
按本项目纪律判为**假红**（不是脚本失败）⇒ 改成合法实现后才算数。

### (8) 五个 `__main__` 自检**实跑**（全部 exit 0）

| 自检 | 结果 |
|---|---|
| `app.tasks.queue` | **OK** |
| `app.actions.bus` | **OK** |
| `app.actions.resume` | **OK**（⭐ 本轮由 FAIL → OK） |
| `app.memory.org_facts` | **OK** |
| `app.tasks.repo` | **OK** |

⚠️ **跑法**：必须用 `-m`（`python -m app.tasks.queue`）⇒ 用脚本路径方式跑会
`ModuleNotFoundError: app`。

⚠️ **它们平时没人跑**（pytest 跑的是 `tests/`，不是这些模块当脚本）⇒
⇒ **「测试全绿」不等于「自检脚本还活着」** —— 本轮是**第二次**把它们真跑一遍。

### (9) 前端死角色分支：**实测确认是死代码，但本轮不动**

**实测结论**：后端**从未**下发过 `type: "role"` 的 SSE 事件。

- 后端 SSE 事件类型全集（`app/api/chat.py`）：`action / approval_required / done / error /
  interrupt / reasoning / replace / sources / step / task / thinking_end / thinking_start /
  token / tool_call / transfer` ⇒ **无 `role`、无 `employee`**；
- `git log --all -S'"type": "role"'` **全历史零命中** ⇒ 不是「现在没接上」，是**从来没有**；
- 决策 10 退役「角色」概念时一并退役（后端只在 `done`/`interrupt` 事件里带
  `role: KERNEL_ROLE_NAME` 字段，**不是**一种事件类型）。

⇒ 前端 `stores/chatSseReducer.ts` 的 `case 'role':`（:119）与
`stores/chat.ts`（:279）写死的 `currentRole: { name: '小助手', badge: '助' }`
**都没有生产者** ⇒ **死分支**。

⚠️ **4-7 的决定**：本轮**只把事实钉进台账**，**不动前端代码** ——
`TraceRail` 的 `rail-role` 徽标 + `aria-label`（`${role.name} 的处理链路`）
被 `frontend/tests/traceRail.test.tsx` 与 `backend/tests/data/frontend_case_coverage.json`
钉住 ⇒ 删掉会连带改守卫清单与**变异锚点**；
而 Playwright 本机跑不了完整栈 ⇒ 任何 UI 改动只能是「**未跑 ≠ 通过**」。

⇒ **实际动手是在切片 4 · 4-8（§2.41）**：三条死分支全部删除 + 加一条
**跨语言契约守卫**（前端不许处理后端从不下发的事件类型）⇒ 这一类漂移
从此**有守卫兜住**，不只是「记了个事实」。

### (10) ⛔ 未跑 ≠ 通过（本轮口径不变）

- ⛔ **真模型档 48 条**仍被 MiniMax 配额 429 挡住
  ⇒ `docs/baseline/slice1-pack-golden-real.json` 的 L3 数字仍对应**旧分词实现**；
- ⛔ **浏览器级 e2e**（Playwright）本机跑不了完整栈 ⇒ 4 份审批 spec 仍 **skip**；
- ⛔ **向量路**（4.5GB bge-m3/reranker）未下载；
- ⛔ **包图谱种子**未进真 Neo4j；
- ⛔ CI 上的 `--suite wall` 未在**真实 CI** 跑过；
- ⛔ **旧矩阵其余 853 条**不再进 CI 必跑；
- ⛔ 前端 **Playwright 场景** ⇒ 本轮**未跑** ⇒ 前端改动没有浏览器级背书。
  ⚠️ **本条已被 4-8 部分作废**：`entryOutcome.spec.ts` 里那个带 `type:'role'` 的
  **假** SSE 桩**已在 4-8 删掉**（§2.41），但该 spec **仍未跑**（Playwright 本机
  跑不了完整栈）⇒ 仍是**未验证**。

### (11) ⭐ 本轮**实测**（本机，2026-12-08）

| 项 | 结果 |
|---|---|
| 后端全量（4 段） | core **3159 passed / 5 skipped / 0 failed**（收集 3164）+ evaluation **134** + learn12 **51** + learn345 **168** ⇒ **合计 3512 passed / 5 skipped / 0 failed**（收集 **3517**） |
| 五个 `__main__` 自检 | 全部 **exit 0**（queue / bus / **resume** / org_facts / repo） |
| 新守卫 | `test_sqlite_connection_hygiene_guard.py` **3 条 passed**；`test_sse_event_contract_guard.py` **6 条 passed** |
| 新探针 | `probe_sqlite_connection_hygiene_red.py` **4/4 自证红**；`probe_sse_event_contract_red.py` **6/6 自证红** |
| 变异锚点 | **970 条**全命中（`--check-anchors`） |
| ruff / mypy | 全绿 / **128 文件**全绿 |
| E2E 离线档 | **64 passed / 10 skipped**（`conversation.py` 改过 ⇒ 必须复跑） |
| 前端 vitest | **119 文件 / 1063 条**全绿 |

⚠️ **中间那一轮全量是红的（3 failed）**，原因是**生成产物过期**（README 的前端条数、
终点标尺表的后端文件数/行数）⇒ 刷产物（`readme_test_counts --write` +
`measure_slice4_final --write`）后复跑 ⇒ **全绿**。
⇒ 这正是「**过期的表 = 骗人的表**」那条守卫在起作用：数字一变，产物不刷新就红。

## 2.41 ⭐ 2026-12-08 第二十二轮：切片 4 · 4-8 —— **前端 SSE 死分支清零 + 跨语言契约守卫**

> ⚠️⚠️ **本节已被切片 4 · 4-9（§2.42）部分修正** —— 读本节时请先看这条：
> ① 4-8 判定 `employee` 是「后端从不下发 ⇒ 死分支」**这个事实没错**，
>    但 4-9 查到 **master（切片 1 之前）后端是真的在下发它的**
>    ⇒ 真正的结论是「**切片 1 换内核时被静默删掉了**（一次功能回退）」，
>    而不是「从来没工作过」；
> ⇒ 4-9 把这条事件**恢复**了（后端在内核换身份时重新下发）⇒
>    本节提到的「`case 'employee':` 已删」「`activeEmployee` 恒为 null」
>    「退役名单含 employee」「探针第 2 条变异」**均已作废**，
>    现状见 §2.42 与 `docs/baseline/guard-ledger.md` 的对应行。
> ② `role` / `safety` 两条**仍然退役**（决策 10 退役角色概念）—— 本节对它们的判定不变。

### (1) 为什么要有这一轮（缺口是什么）

§2.40(9) 记下了一条**已实测**的事实：前端 `stores/chatSseReducer.ts` 里有
**后端从不下发**的事件分支。4-7 只把事实钉进台账，没动手
（Playwright 跑不了 ⇒ UI 改动没有实测背书）。

⚠️ 但「只记事实」有个致命缺点：**没有守卫 ⇒ 明天就有人照着那份
永远不会发生的契约再写一套测试、再画一套界面**。⇒ 这一轮补上**守卫**。

### (2) ⭐ 实测证据（三条，可复核）

| # | 证据 | 结果 |
|---|---|---|
| 1 | 后端 SSE 事件类型全集 = `app/api/chat.py` 里 `_sse({... "type": X ...})` 的 **AST 扫描** | **15 种**：`action / approval_required / done / error / interrupt / reasoning / replace / sources / step / task / thinking_end / thinking_start / token / tool_call / transfer` ⇒ **无** `role` / `employee` / `safety` |
| 2 | `git log --all -S'"type": "role"'` | **全历史零命中** ⇒ 不是「现在没接上」，是**从来没有** |
| 3 | 全仓 `event-stream` 构造点 | **只有** `app/api/chat.py::_sse` 一处（`actions/bus.py` 里那处是 docstring 示例） |

⇒ 前端处理的三条分支（`role` / `employee` / `safety`）是**死分支**：
`role` / `employee` 随切片 1 换掉旧编排一并退役（决策 10 退役「角色」概念）；
`safety` **从来就不是**一种事件类型，只是「返回 null」的一行。

### (3) 改动（前端）

| 文件 | 改动 |
|---|---|
| `frontend/src/stores/chatSseReducer.ts` | 删掉 `case 'role':`（含「后端 ROLE_MAP 每个角色都备了色值」那段**过期注释**）、`case 'employee':`、`case 'safety':`；文件头补一段「退役事件类型不许再处理」的说明（⭐ **`case 'employee':` 在 4-9 被**恢复**了** —— 它在切片 1 之前是真的在下发的 ⇒ 见 §2.42） |
| `frontend/src/stores/chat.ts` | `currentRole` 的默认值加注「**没有事件会写它**」；`activeEmployee` 的注释改成「`employee` 事件已退役 ⇒ 恒为 null」 |
| `frontend/tests/chatStoreThinking.test.ts` | 「role 事件的 color 透传」两条 ⇒ 改成**退役口径**（收到 role 事件不许改状态）+ 一条默认值与后端 `KERNEL_ROLE_NAME` 一致的自检 |
| `frontend/tests/chatStoreEmployeeEvents.test.ts` | 「employee 事件」两条 ⇒ 改成退役口径；「role 仍能落」⇒ 改成退役口径；「thinking_start 清空全部瞬时态」原来用 `employee` 事件把状态**弄脏** ⇒ 改用 `action`（后端真的会发） |
| `frontend/tests/transferStore.test.ts` | 「role 事件切到接线员」⇒ 改成「切不动角色（currentRole 保持默认）」 |
| `frontend/e2e/entryOutcome.spec.ts` | 假 SSE 桩里那行 `{ type: 'role', ... }` 删掉（⚠️ **本文件本机跑不了** ⇒ 见 §(6)） |

⚠️ **UI 不变**：`currentRole` 的默认值仍是「小助手」/`activeEmployee` 仍是 `null`
—— 今天它们本来就**永远是这两个值**（没有生产者）⇒ 删掉分支是**行为等价**的。

### (4) ⭐ 新守卫 `backend/tests/test_sse_event_contract_guard.py`（**6 条**）

| 判据 | 钉住的性质 |
|---|---|
| **R1** | 后端会发的事件类型 == **钉死的契约快照**（15 种）⇒ 改契约必须是**显式**动作（后端加事件类型 ⇒ 前端会漏处理 ⇒ 静默失败） |
| **R2** | ⭐ **前端处理的事件类型必须是后端会发的类型** ⇒ 死分支直接判红 |
| **R3** | **退役类型**（`role` / `safety`）不许出现在前端处理面 ⇒ 把「已退役」钉成事实（⭐ **4-9 把 `employee` 移出了退役名单** —— 它在切片 1 之前是**真的在下发**的，4-9 把它补回来 ⇒ 见 §2.42） |
| **R4** | **扫描面自检**：两个集合都非空 + 前端处理面含核心类型（`token` / `done` / `sources`）⇒ 防「扫错文件 = 永远绿」 |
| **R5** | ⭐ **反向自检**：判据本体必须**能报出**死分支（喂合成集合 ⇒ 必须报）⇒ 否则 R2 是许愿 |
| **R6** | **事件类型分派面**不许长出第三个文件（`switch (data.type)` 只允许出现在 `chatSseReducer.ts` / `chat.ts`）⇒ 防「新增一个文件处理事件 ⇒ 扫不到」 |

⚠️ **判据落在行上**（源码里的 `case 'X':` 标签），**不是**「文里出现过 role」——
后者会被注释与 docstring 满足（旧注释里就写着 ROLE_MAP / role 事件）。

⚠️ **守卫放在后端**（不是前端）：只有后端能同时读到
**后端源码**（事件下发面）与**前端源码**（事件处理面）⇒ 一份口径，不两份拷贝。

⚠️ **R1 的扫描口径已知边界**（实测记录，不是 bug）：后端集合 = `chat.py` 里
**所有**带 `"type"` 键的字典字面量 ⇒ 将来若在 `chat.py` 里加一个**非 SSE** 的
`{"type": ...}` 字典，R1 会**误报**（多出一种类型）⇒ 那时要显式改判据，
而不是删掉那个字典。⭐ 这属于「**判据比现实宽**」的方向 ⇒ 只会**假红**，
不会假绿 ⇒ 可以接受，但要写下来。

⚠️ **一个连带结论（**已被 4-9 作废**）**：`EmployeeActivityBar` 读的是
`activeEmployee`，而 `activeEmployee` 在本节写的时候**没有任何事件生产者** ⇒
「受理人」这一块在生产里**不可达**。
⇒ ⭐ **切片 4 · 4-9（§2.42）已经把这条信息流补回来了**（后端在内核换身份时
下发 `employee` 事件）⇒ 这段结论**只对 4-8 当时成立**，现状见 §2.42。
⚠️ 保留这段文字是为了**记录当时的判断**：那段推理本身没错（组件与 14 条用例
都在、但没有生产者 ⇒ 是「死 UI」而不是「死代码」），错的是**把「后端从不下发」
当成了「从来不下发」** ⇒ 4-9 用 `master` 的历史把这条纠正了。

### (5) 探针 `backend/scripts/dev/probe_sse_event_contract_red.py`（**6/6 自证红**）

| 变异 | 期望红在 |
|---|---|
| 前端把退役的 `role` 加回来 | R2（死分支） |
| 前端把退役的 `employee` 加回来 | R3（退役类型） |
| 前端加一条**全新的**死分支 `ghost` | R2（死分支） |
| 后端悄悄把 `reasoning` 改成 `reasoning_v2` | R1（契约快照） |
| 扫描器改成永远扫不到（`case "x":` 匹配双引号） | R4（扫描面自检） |
| 事件分派面长出第三个文件 | R6（分派面） |

⚠️ **副本布局必须与真实布局同构** ⇒ `frontend/src` **整棵复制**
（少它 ⇒ 守卫 R6「红」是因为环境缺件 ⇒ **假红**）。

### (6) ⭐ 前端侧也**自证过红**（不是只看后端守卫）

把 `case 'role':` **临时加回** `chatSseReducer.ts` ⇒ 前端 vitest **4 条红**
（`chatStoreThinking` 2 条 + `chatStoreEmployeeEvents` 1 条 + `transferStore` 1 条）
⇒ 还原后 **32 passed**。⇒ 前端那三条「退役口径」断言**不是空断言**。

⚠️ **`frontend/e2e/entryOutcome.spec.ts` 的改动未跑**（Playwright 本机跑不了完整栈）
⇒ 按「**未跑 ≠ 通过**」记为**未验证**，不作结论。

### (7) ⛔ 未跑 ≠ 通过（本轮口径不变）

- ⛔ **浏览器级 e2e**（Playwright）本机跑不了完整栈 ⇒ 本轮改到的那个 spec **未跑**；
- ⛔ **真模型档 48 条**仍被 MiniMax 配额 429 挡住；
- ⛔ **向量路**（4.5GB bge-m3/reranker）未下载；
- ⛔ **包图谱种子**未进真 Neo4j；
- ⛔ CI 上的 `--suite wall` 未在**真实 CI** 跑过。

### (8) ⭐ 本轮**实测**（本机，2026-12-08）

| 项 | 结果 |
|---|---|
| 后端全量（4 段） | **3512 passed / 5 skipped / 0 failed**（收集 **3517**；core 3159 + evaluation 134 + learn12 51 + learn345 168） |
| 新守卫 | `tests/test_sse_event_contract_guard.py` **6 条 passed** |
| 新探针 | `scripts/dev/probe_sse_event_contract_red.py` **6/6 自证红** |
| ⭐ 前端侧**自证过红** | 把 `case 'role':` 临时加回 `chatSseReducer.ts` ⇒ 前端 vitest **4 条红**（chatStoreThinking 2 + chatStoreEmployeeEvents 1 + transferStore 1）⇒ 还原后全绿 |
| 前端 vitest（全量） | **119 文件 / 1063 条**全绿 |
| 变异锚点 | **970 条**全命中（前端改动后 `--check-anchors` 复跑） |
| ruff / mypy | 全绿 / **128 文件**全绿 |
| E2E 离线档 | **64 passed / 10 skipped**（未受本轮前端改动影响，但复跑过） |

⚠️ **前端 1:1 覆盖矩阵与 970 条变异锚点**：本轮**一个 `it()` 用例名都没改**
（只改了用例的**喂数据方式**）⇒ 矩阵与锚点**不受影响**（实测 `--check-anchors` 仍全命中）。
⚠️ `frontend/e2e/entryOutcome.spec.ts` 的改动**未跑**（Playwright 不可用）⇒ 记为**未验证**。

⚠️ **全量复跑之后又改过一行**（ruff `B905`：`zip()` 缺 `strict=`）⇒ 那次全量跑的是
**改之前**的那一行。⇒ 事后**单独复跑**了该守卫文件（**6 passed**）与**两个探针**
（4/4 + 6/6 仍全红）⇒ 那一行是**行为等价**的（`dict` 的 keys/values 长度必然相等），
且已单独实测。⚠️ 「**未跑 ≠ 通过**」的口径：此处**不是**整轮未验证，而是
**一行等价改动 + 该文件单独复跑绿**。

⚠️ **4-7 与 4-8 合成一个提交**（`cc49247`）：两批改动共享同一批文档更新
（台账两节 / 守卫台账两行 / AGENTS.md / README / 终点标尺产物）⇒ 拆开会留下
「文档先于代码」或「代码先于文档」的半截状态 ⇒ 合在一起更诚实。
⇒ **台账里 §2.40 = 4-7、§2.41 = 4-8 仍分节记**；git log 上是**一次**提交。

## 2.42 ⭐ 2026-12-08 第二十三轮：切片 4 · 4-9 —— **「谁在答」的信息流补回来**（employee 事件恢复）

### (1) 为什么要有这一轮（缺口是一个**真实的功能回退**）

§2.41（4-8）把前端的 `role` / `employee` / `safety` 三条死分支删掉了 —— 那本身是对的
（后端确实从不下发它们）。但删的时候顺手查了历史，发现**更严重的一件事**：

> `git grep 'type.*employee' master -- backend/app/api` ⇒
> **master（切片 1 之前）里后端是发过 `employee` 事件的**
> （`master:backend/app/api/chat.py:1206`，当时的注释原文：
> 「⭐ 同时切角色条: 员工分支**不经过 intent_recognition** … **员工受理就是角色**, 这里补发」）

⇒ **不是「从来没工作过」，而是切片 1 换内核后被静默删掉了** ⇒
用户对着「财务专员」提问，却**看不到是谁在答**（前端受理人条永远不亮）。
⇒ 这是一条**功能回退**，而内核其实知道身份（规约决策 6/7 的 `current_employee`）。

⇒ **用户拍板**：补回信息流（后端在身份切换时下发 `employee` 事件，
前端恢复受理人条），而不是「承认不要了」。

### (2) 改动

| 位置 | 改动 |
|---|---|
| `backend/app/api/chat.py`（新 `_employee_payload`） | 构造 `employee` 事件载荷：**display_name / title / avatar 来自包的名册**（`app/packs/employees.py`，名册由包派生 ⇒ 换垂类不用改这里）；查不到这个 id 时**照实发 id 本身**，不编名字 |
| `backend/app/api/chat.py`（SSE 循环） | 在 `kind == "state"` 分支里认身份切换：判据落在 **`current_employee` 这个键真的出现了**（`tools` 节点只在**发生了切换**时才把它写进返回值，决策 7）⇒ 出现即「刚换过身份」；用 `_announced_employee` 去重 |
| `backend/app/api/chat.py`（流开头） | 本轮**一开始**就是某岗位在答（员工工作台入口带的 `employee_id`）⇒ **立刻**通告（否则第一轮用户就不知道谁在答） |
| `frontend/src/stores/chatSseReducer.ts` | 恢复 `case 'employee':`；⭐ **空 `employee_id` = 回到主管** ⇒ `activeEmployee` 置 null（不留着一个已经不受理的人）；`status` 不猜（后端没下发就不显示状态灯） |
| `frontend/src/stores/chat.ts` | `activeEmployee` 的注释改回「由 `employee` 事件写入」 |
| `frontend/tests/*` | `chatStoreEmployeeEvents` 的 employee 用例改回**真实通路**（喂事件）+ 新增「空 id ⇒ 清受理人」一条；`employeeActivityBar` 的 4 条改回喂事件（**用例名一个没改** ⇒ 覆盖矩阵与锚点不受影响） |
| `backend/tests/test_sse_event_contract_guard.py` | ⭐ **契约显式改回来**：`employee` 进后端下发快照（15 → **16** 种），从退役名单里移出（退役只剩 `role` / `safety`）⇒ **这正是这条守卫该干的事**：契约变更必须显式，且前后端一起改 |

⚠️ **只补 `employee`，不补 `role`**：规约决策 10 已退役「角色」概念
（不再按意图切角色条）⇒ `currentRole` 保持内核那个固定展示名，**不复活 role 事件**
（否则等于把决策 10 推翻）。

### (3) 新守卫 `backend/tests/test_chat_employee_event.py`（**7 条**）

判据打在**真的 SSE 字节流**上（`_stream_response` 产出的 `data: {...}` 行），
不是「某个函数被调用了」⇒ 接线断了（函数在、事件没发）时必须红。

| 判据 | 钉住的性质 |
|---|---|
| **R1** | 内核换成某岗位 ⇒ 流里有一条 `employee` 事件，且 **display_name / title 来自包的名册**（不是硬编码） |
| **R2** | 同一身份**不重复通告**（否则每步都刷一遍） |
| **R3** | 切回主管（`current_employee = ""`）⇒ 有一条**空 id** 的 `employee` 事件 |
| **R4** | 本轮一开始就是某岗位在答 ⇒ **首条**通告就是它 |
| **R5** | 该岗位**没有在跑**的活 ⇒ **不下发 `status`**（前端不画点，也不猜） |
| **R6** | 该岗位**在跑**一个活 ⇒ `status == "busy"` |
| **R7** | ⭐ **等审批 ≠ 在忙**（`WAITING_APPROVAL` ⇒ **不许**给 busy）—— 办公室四态的纪律：把他画成「在忙」就是「把等待演成日常」 |

⚠️ 替身图用**手写的类**而不是 `MagicMock`（它会自动生成任意属性 ⇒
`isinstance` 检查与 `astream` 的调用形状都会不可控 —— 项目里踩过这个坑）。

⭐ **`status` 只认办公室那套判据**（`app/tasks/office.py::derive_work_state_from_counts`）：
只有 `work_state == "running"` 才算 busy；等审批 / 排队 / 空闲 / 算不出来
**一律不下发** ⇒ 前端不画点。⚠️ 「有非终态任务就算忙」是**错的**
（等审批的人其实什么都没在做）⇒ 探针专门有一条变异打这个口径。

### (4) 探针 `backend/scripts/dev/probe_chat_employee_event_red.py`（**7/7 自证红**）

| 变异 | 期望红在 |
|---|---|
| 后端不再通告身份 | R1 |
| 通告了但名字写死（不读包的名册） | R1 |
| 同一身份被反复通告（不去重） | R2 |
| 切回主管时不发空 id | R3 |
| 请求本来就带 `employee_id` 却不通告 | R4 |
| ⭐ 忙闲判据放宽成「有非终态任务就算忙」 | R7 |
| ⭐ 没有在跑的活也硬造一个 `status` | R5 |

⚠️ 副本布局必须与真实布局同构 ⇒ **`packs/` 必须一起复制**
（少了它 ⇒ 名册取不到 ⇒ 守卫「红」是因为**环境缺件** ⇒ **假红**）。

### (4.5) ⭐ 端到端证据（比替身图强一档）

`tests_e2e/test_e2e_chat_sse.py`（**真 HTTP + 真内核图 + 真工具执行**）：

| 用例 | 断言 | 适用范围 |
|---|---|---|
| `test_employee_chat_is_served_with_identity` | 带 `employee_id` 的请求 ⇒ 流里有 `employee` 事件，**受理人名字来自包的名册** | ⭐ **不依赖 LLM** ⇒ 真模型档 / 离线档都成立 |
| `test_identity_switch_announces_the_new_employee` | 口令 `ERR-E2E-XFER-EMP` 让假 LLM 调 `transfer_to_employee` ⇒ **中途换身份** ⇒ 通告新的受理人 | ⭐ **只跑离线档**（真模型不会照剧本调这个工具 ⇒ 明确 skip，**不假装它成立**） |

⚠️ 这两条**补回了本文件开头早就写下的设计意图**（「后端修复后会补发 employee 事件;
这里守住 API 契约: 带 employee_id 的请求必须回到正确受理人」）——
那条断言在换内核时随事件一起被删掉了，4-9 把事件与断言**一起补回来**。

### (5) ⭐ 契约守卫也同步改了（这才是它的价值）

`test_sse_event_contract_guard.py` 的**快照与退役名单**一起改：
`employee` 进快照、退出退役名单 ⇒ 探针里也加了一条对应变异
「⭐ 后端不再下发 employee 事件（前端还在处理 ⇒ 死分支那条必须红）」。

⇒ **契约变更从此是「显式的一处改动」**，而不是「两边悄悄对不上」。

### (6) 实测（本机，2026-12-08）

| 项 | 结果 |
|---|---|
| 后端全量（4 段，**实测**） | core **3166 passed / 5 skipped / 0 failed**（收集 3171）+ evaluation **134** + learn12 **51** + learn345 **168** ⇒ **合计 3519 passed / 5 skipped / 0 failed**（收集 **3524**）。⚠️ 上一轮那 2 条 failed 是**「终点标尺表过期」**（代码行数变了 ⇒ 落盘产物过期 ⇒ 守卫按设计报红）⇒ 刷新产物（`measure_slice4_final --write`）后**把所有读该产物的守卫都重跑了一遍**（3 个文件 / **34 passed**），并**整体重跑全量**（4 段 exit 全 0）⇒ 上面的数字是**实测**，不是推算 |
| 新守卫 | `test_chat_employee_event.py` **7 条 passed**；`test_sse_event_contract_guard.py` **6 条 passed** |
| 新探针 | `probe_chat_employee_event_red.py` **7/7 自证红**；`probe_sse_event_contract_red.py` **6/6 自证红**；`probe_sqlite_connection_hygiene_red.py` **4/4 自证红** |
| 前端 vitest（全量） | **119 文件 / 1065 条全绿** |
| E2E 离线档 | **65 passed / 10 skipped**（比上一轮 **+1** = 4-9 新增的「换身份 ⇒ 通告新受理人」那条；`chat.py` 改过 ⇒ 必须复跑） |
| 变异锚点 | **970 条**全命中 |
| ruff / mypy | 全绿 / **128 文件**全绿 |
| 忙闲点的**真链路**交叉验证 | ⭐ R5–R7 **不是**把 `repo` 换掉：**它们在隔离库里真造了任务行**（`repo.create_task(status=...)`）⇒ 走的是**真的** `repo.employee_status_counts()` → **真的** `derive_work_state_from_counts()` ⇒ 判据打在**真链路**上（另在库外做过一次一次性手工交叉验证，同 5 条判据全对；**该脚本未入库**，只作旁证 —— 可复核的证据是 R5–R7 本身）。⚠️ 连接卫生：`repo` 侧两个函数（`ensure_schema` / `employee_status_counts`）都是 `try/finally: conn.close()` ⇒ 忙闲点**不会**漏连接（与 4-7 修的那处同形）。⚠️ 前端**真的**消费这个字段：`chatSseReducer` 把 `status` 映射成 `busy/idle`，`EmployeeActivityBar` 把它当忙碌点传给头像 ⇒ 不是「后端发了没人用」的死数据 |
| 生成产物 | 已刷新（README backend-**3524** / frontend-1133）+ 终点标尺表 `--check` 绿（E2E 用例数 74 → **75**，后端行数 78698 → **78750**） |

⚠️ **未跑 ≠ 通过**：`frontend/e2e/entryOutcome.spec.ts`（Playwright）仍**未跑**
⇒ 受理人条在**真实浏览器**里长什么样，本轮**没有实测背书**；
但「后端确实下发了这条事件」这一半，已由新守卫的**字节流级**断言覆盖。

## 2.43 ⭐ 2026-12-08 第二十四轮：切片 4 · 4-10 —— **图谱路在真 Neo4j 上是瞎的**（三个真缺陷）

### (1) 为什么要有这一轮（缺口是**真环境才暴露的**）

台账里挂了很久的一条：「⛔ **包图谱种子未进真 Neo4j**（本地无 Neo4j ⇒ 只用假驱动验语句）」。
本轮 Docker 可用（`docker version` → 29.9.3）⇒ 起了真容器
（`vrstaff-neo4j`，`neo4j:5.25-community`，端口 27687）⇒
把包图谱种子**真的**写进去 ⇒ ⭐ **当场暴露三个真缺陷**：

| # | 缺陷 | 后果 |
|---|---|---|
| ⭐ **A** | `packs/it_support/kg/schema.yaml` 的 `relations:` 写的是**一个空格分隔的字符串**（`relations: HAS_FEATURE HAS_FAQ …`），而 `load_kg_schema` 对「单字符串」只做 `relations = [relations]` ⇒ 白名单里是**整串** | **每一条关系**都被判「类型不在白名单」⇒ 图谱里**一条边也没有** ⇒ 多跳图谱路在生产上是**瞎的**（而检索路正常 ⇒ 症状极具误导性） |
| ⭐ **B** | `_ensure_constraints` 里 `SHOW CONSTRAINTS YIELD labels, properties, name` —— `labels` 是 **Neo4j 4.x** 的列名，5.x 改名 **`labelsOrTypes`** | 语句**语法错** ⇒ 被 `except` 吞掉 ⇒ **旧的单列 `name` 唯一约束永远删不掉** ⇒ 新写入的节点撞旧约束 ⇒ 整批 `ConstraintError`（真机实测：300 个节点只写进 **20** 个） |
| ⭐ **C** | Cypher 里**没有** `DROP CONSTRAINT IF EXISTS`（真机 5.25：`Invalid input 'EXISTS': expected 'IF EXISTS' or <EOF>`） | 即使 B 修好，**清理语句本身语法错** ⇒ 旧约束照样留着 ⇒ 这段清理**从来没生效过** |

⚠️ **为什么三条都测不出来**（这才是本轮最值钱的一条）：
① 旧守卫用的是**自己造的临时包**（schema 写成正规的 YAML 列表）⇒ 真包那种写法**从没被读过**；
② 假驱动对**任何**语句都点头 ⇒ 语法错、约束冲突**都不存在**；
③ 真机数据里**早就躺着**旧写入器留下的 8 条单列 `name` 约束
（`SHOW CONSTRAINTS` 实测可见）⇒ 只有真库才撞得上。

⇒ **真环境是唯一能验出「方言」这类缺陷的地方**。

### (2) 改动

| 位置 | 改动 |
|---|---|
| `backend/app/kernel/graph_tool.py::load_kg_schema` | 单字符串**按空白再切一刀**（`relations.split()`）⇒ 一个类型一个元素 ⇒ 空格串 / 单类型串 / 正规 YAML 列表**三种写法**都归一到同一份白名单 |
| `backend/app/kg/pack_importer.py::_ensure_constraints` | ① `SHOW CONSTRAINTS YIELD *`（4.x/5.x 都支持）+ 列名**兼容** `labelsOrTypes` / `labels`；② 先 `list(...)` **物化**再删（同一 session 上边遍历结果边发语句 ⇒ 前一个结果会被作废 ⇒ 迭代中断 ⇒ 后面几条全漏）；③ `DROP CONSTRAINT \`名字\``（去掉**不存在的** `IF EXISTS`） |
| `backend/tests/kg/test_graph_path_real_neo4j_guard.py`（**新**，7 条） | 见 (3) |
| `backend/scripts/dev/probe_graph_path_real_neo4j_red.py`（**新**，7 变异） | 见 (4) |
| `backend/scripts/dev/probe_pack_graph_importer_red.py` | ⭐ **既有探针的锚点失效**：变异⑦的锚点写的是旧的 `relations = [relations]` ⇒ 我的改动让它**找不到锚点** ⇒ 已改成锚住新代码（**锚点失效的变异 = no-op，比没有变异更危险**）⇒ 重跑 **10/10** 全红 |

### (3) 新守卫 `backend/tests/kg/test_graph_path_real_neo4j_guard.py`（**7 条**）

| 判据 | 钉住的性质 |
|---|---|
| **R1** | 真包种子里用到的**每一个**关系类型都**逐个**在白名单里 |
| **R2** | 白名单里**不许**留「整串」（一个元素里不许有空白） |
| **R3** | 用真包导入 ⇒ **一条关系都不许被跳过** |
| **R4** | 用真包导入 ⇒ 关系条数 **> 0**，且与写出的 `MERGE` 条数**对得上**（不许计数口径有假） |
| **R5** | ⭐ **Neo4j 5 方言**下旧的单列 `name` 约束必须被 DROP，且**不许**把新建的复合约束也删了 |
| **R6** | 空格分隔的单字符串必须被拆成一个个类型；正规 YAML 列表写法**不许**被这次修复弄坏 |

⭐ **假 session 按真 Neo4j 5 语义报错**：YIELD 旧列名 `labels` ⇒ 语法错；
`DROP CONSTRAINT IF EXISTS` ⇒ 语法错；**失败的语句不记进 calls**
⇒ 守卫量的是「**真的删掉了**」，不是「**发过 DROP**」。
⚠️ ⭐ **这条是探针抓出来的**：初版守卫把**发过**的语句当成功 ⇒
「DROP 写回无效语法」那条变异**守卫仍然绿**（假绿）⇒ 已改成只记成功语句。

### (4) 探针 `backend/scripts/dev/probe_graph_path_real_neo4j_red.py`（**7/7 自证红**）

| 变异 | 期望红在 |
|---|---|
| relations 单串不再按空白拆开 | R6 |
| relations 只取第一个类型 | R1 |
| `SHOW CONSTRAINTS` 写回旧列名 `labels` | R5 |
| DROP 条件写成复合约束 | R5 |
| 干脆不 DROP 旧约束 | R5 |
| ⭐ `DROP` 写回不存在的 `IF EXISTS` 语法 | R5 |
| 关系白名单判据反过来 | R3 |

### (5) ⭐ 真机实测证据（修后，2026-12-08）

真容器 `vrstaff-neo4j`（neo4j:5.25-community）+ 真的 `import_pack_graph`：

| 项 | 修前 | 修后 |
|---|---|---|
| 真机导入报告 | 节点 **20** / 关系 **0**，`skipped_nodes` 280 条、`skipped_relations` 48 条 | 节点 **207** / 关系 **48**，`skipped_nodes` **[]**、`skipped_relations` **[]** |
| 真库里包节点分布 | 只有 `Policy` 20 条 | `FAQ` 116 / `Product` 30 / `ErrorCode` 30 / `Policy` 20 / `Feature` 4 / `Department` 3 / `Restriction` 2 / `PricePlan` 2 |
| 真库里包的关系 | **0 条** | `HAS_FAQ` 41 / `HAS_FEATURE` 4 / `GOVERNS` 3 = **48 条** |
| 旧单列 `name` 约束 | 8 条还在（`Feature`/`ErrorCode`/`FAQ`/`Department`/`Restriction`/`Policy`/`PricePlan`/`Product`） | **全部删掉**（只剩 `(name, pack_id)` 复合约束） |
| ⭐ **内核自己的** `graph_query`（真图） | 「没有命中任何实体」 | **真的返回节点**（`ErrorCode` / `code=ERR-SYS5001` / `pack_id=it_support` …） |

⚠️ 关系本身**不带** `pack_id`（只有节点带）⇒ 数边要按**两端节点**判
（`MATCH (a)-[r]->(b) WHERE a.pack_id=$pid AND b.pack_id=$pid`）。
⚠️ 真库里还留着**旧写入器**的历史数据（`Document` 200 / `FAQ` 118 / `Product` 35 …，**无 pack_id**）
⇒ 它们被内核的包过滤挡掉，**不影响**本包 ⇒ 本轮**不清理**（不是本轮的职责）。

## 2.44 ⭐ 2026-12-08 第二十五轮：切片 4 · 4-11 —— **浏览器级 e2e 整轮复跑**（本机终于能跑）

### (1) 为什么要有这一轮

台账挂了很久的一条：「⛔ **浏览器级 e2e（Playwright）本机跑不了完整栈** ⇒ 4 份审批相关
spec 仍 **skip** ⇒ **skip ≠ 通过**」。
本轮先把「跑不了」这个说法**实测掉**：Docker 可用 ⇒ Chromium 已装 ⇒
`npx playwright test` **整轮跑起来了**（33 分钟）⇒
⭐ **真相比"跑不了"难看得多**：**15 failed / 13 skipped / 204 passed**。

⇒ **15 条失败逐条定位 ⇒ 全部是「切片 1 之后没同步的陈旧断言」**，
**没有一条是产品缺陷**（三类根因见 (2)）。
⚠️ 这就是「把一个没跑的测量写成『跑不了』」的代价：
台账上那句「跑不了完整栈」**掩盖了 15 条红**，也让「浏览器级回归」这一层
整整两个切片**处于无人负责的状态**。

### (2) 三类根因（逐条有据）

| # | 根因 | 症状 | 证据 |
|---|---|---|---|
| ⭐ **A** | **假 LLM 在喊一个不存在的工具**：`frontend/e2e/fake_llm_bridge.py` 的浏览器级专属剧本调的是**旧编排的工具名**（`search_kb_tool` / `ask_user_tool`）—— 那两个工具**随切片 1 一起退役**，内核根本不绑定它们 | 假 LLM 发出的 tool_call **没人接** ⇒ ⭐ **追问永远不会出现** ⇒ HITL 五条用例全红（症状极像产品缺陷） | 内核工具清单（`app/kernel/tools.py` 的表）里只有 `knowledge_search` / `document_read` / `graph_query` / `ask_user` / `transfer_to_human` / `transfer_to_employee` |
| ⭐ **B** | **断言一个已经不存在的员工**：旧画像（`app/domain/profiles`，切片 1 删掉）里有 `finance` / `sales` / `ops`；现在的名册由**领域包**派生（IT 包 = `it_support` + `hr_assistant`） | `employee-card-finance` / `rail-employee-finance` / `chief-member-sales` 永远找不到 ⇒ identity 4 条 + shell 2 条 + views 1 条 + chat 1 条 + taskflow 1 条 | `packs/*/pack.yaml` 的 `employees[]` 里只有 `it_support` / `hr_assistant`；`grep employee-card-finance` ⇒ 前端渲染的是**名册**（数据驱动） |
| ⭐ **C** | **守一个已经退役的契约**：`hitl.spec.ts` 的「弱证据态 / 健康态反证」两条守的是**旧诊断链**的检索证据态注入点（请求头 `X-E2E-Retrieval-Evidence` + `[KB_UNRELIABLE]` 标记 + `app/agents/retrieval_truth.py`） | 后端**已经搜不到** `KB_UNRELIABLE` / `retrieval_truth` / 那个请求头 ⇒ 继续按老契约断言 = 断言一个**不存在的产品** | `grep -r "KB_UNRELIABLE\|语义检索不可用" backend/app` ⇒ **零命中** |

### (3) 处理（按「守卫随功能同生共死」）

| 根因 | 处理 | 说明 |
|---|---|---|
| A | `fake_llm_bridge.py` 的两条剧本改调**内核的真名**（`knowledge_search` / `ask_user`，入参 `query` / `question`） | 口令与匹配逻辑不动 ⇒ 用例侧**一行不改**就重新能走到 interrupt 这条路 |
| B | 断言改指**现役岗位**（`hr_assistant` / `it_support`）；⭐ 名册那条**不再写死岗位 id** ⇒ 直接问后端 `/api/employees` 要名册再逐个断言卡片 ⇒ **换垂类不用改这条用例** | 「身份漂移」那条改成**双向**：HR 工作台不许混 IT 域文案，IT 工作台也不许混人事域文案 |
| C | **摘掉**那两条用例 + 它们的夹具（`ensureKeywordPathAlive` 钩子）+ 共享契约模块 `frontend/e2e/retrievalEvidence.ts`（含 globalSetup 里那个**后端已经不读**的环境变量透传） | ⭐ **性质不许丢**：这条性质现在由**后端守卫**守着（`backend/tests/agents/test_diagnostic_tool_error_distinguishable.py` 的 F1~F4：`[检索错误]` vs `[KB_EMPTY]` vs `[降级] 检索路径不可用`；`test_no_result_degraded_notice.py`；`tests/kernel/test_kernel_degradation_sidecar.py`）⇒ 旧链的浏览器级守卫随旧链退场，**新性质由新层的守卫负责**（不在浏览器层重复守一遍） |

⚠️ **本轮自己也踩了两个坑（都当场修掉）**：
① 手写手术脚本把 `hitl.spec.ts` 的 `readFakeLlmStats()` **切剩了半截** ⇒
   TS 报「'return' outside of function」⇒ 改成按行定位删块（不是按字符串猜）；
② `identity.spec.ts` 的注释里写了 `packs/*/pack.yaml` ⇒ **`*/` 把块注释提前闭合**
   ⇒ 后面全被当成代码解析 ⇒ 「Missing semicolon」⇒ 改成 `各包 pack.yaml`。
⇒ ⚠️ **`frontend/e2e/**` 不在 `tsconfig` 的编译面里** ⇒ 前端 `npm run build`
（只编译 `src/`）**发现不了**这两类错 ⇒ 本轮补了
`npx tsc --noEmit … e2e/*.ts` 的一次性类型检查（**全绿**）。

### (3.5) ⭐ 第二~四轮又挖出两条（**都不是产品缺陷**，但比第一轮更难查）

第一轮那 15 条修完后，第二轮整轮仍剩 **1 条红**（`taskflow.spec.ts`）。
它比第一轮那批难查得多 —— 因为它**不是**「断言了不存在的契约」，
而是「**契约被当成了只有一条审批**」，而真相在**页面上看不见的地方**：

| # | 根因 | 症状 | 取证 |
|---|---|---|---|
| ⭐ **D** | **harness 的计划有多步，每一步都可能停在审批闸上** ⇒ 批准第 1 条后，**第 2 步会再停一次** ⇒ 于是**同一个任务标题**下先后出现审批单 `#1`、`#2` | 用例只批一条 ⇒ 断言「这条待办消失」永远不成立（`#2` 接上了 `#1` 的位置）⇒ 卡 180s ⇒ **看起来像"批准没生效"** | 后端 E2E 早就写明了这件事：`tests_e2e/test_e2e_approval_loop.py::_decide_all_pending` 是**循环**批所有待批单，注释原文：「harness 的计划有多步，每一步都可能停在审批上 ⇒ 批准第 1 个之后，第 2 步会**再**停一次 ⇒ 只批一次会停在半路」。⭐ 浏览器级用例只是**从来没覆盖过这条路**（它此前一直 skip）⇒ 第一次走就撞上 |
| ⭐ **E** | 计划多步 ⇒ 批准完**每一步各留下一条动作** ⇒ 动作账本里有**多条**「已执行」/「外部副作用」 | `ledger.getByText('已执行')` ⇒ **strict mode violation**（resolved to 2 elements）⇒ 报「动作账本里没有「已执行」」，而其实**有两条** | 页面快照（`error-context.md`）里两个 `<span class="ant-tag fe-semantic">已执行</span>` |

⇒ **处理**（都是**改用例**，不改产品）：
- D：`taskflow.spec.ts` 改成**循环批完所有待批单**（判据落在**审批单号** `#N` 上，不是整行标题 —— 因为下一条的标题与上一条**一模一样**），批完再断言任务收敛「已完成」。
- E：两处 `getByText(...)` 加 `.first()`（**多条动作是正确行为**，不是缺陷）。
- ⭐ 顺带把「工单口令」的**第二真相源**也拆了：`approvalFixtures.ts` 原先**手抄**了一遍
  `HARNESS_TICKET_TOKEN`（注释里自己都写着「必须逐字一致」）⇒ 改成**从假 LLM 侧交出**
  （Python 常量 → 端口文件 → `globalSetup.ts` → `E2E_TICKET_TRIGGER` → 用例），
  与排障口令同款；`globalSetup.ts` 同时加了「假 LLM 没交出工单口令 ⇒ 直接报错」的兜底
  （否则症状又是"审批链坏了"）。

### (4) 实测

浏览器级整轮（`cd frontend && npx playwright test`，隔离后端 + 假 LLM + 真 Chromium）：

| 轮次 | 结果 | 说明 |
|---|---|---|
| ① 修前基线 | **15 failed / 13 skipped / 204 passed**（33 min） | 台账那句「本机跑不了」**是错的**；15 条全是切片 1 之后没同步的陈旧断言（根因 A/B/C） |
| ② 处理 A/B/C 后 | 216 passed / **1 failed** / 13 skipped（20.2 min） | 只剩 `taskflow.spec.ts` 一条（根因 D/E） |
| ③ 补上工单口令接线后 | 215 passed / **1 failed** / 14 skipped（18.1 min） | 接线（`globalSetup.ts` → `E2E_TICKET_TRIGGER`）后仍剩同一条 ⇒ 根因不在接线 |
| ④ 处理 D/E 后 | ⭐ **217 passed / 13 skipped / 0 failed（15.6 min）** | ✅ **整轮绿**（230 条 = 217 + 13） |

- ⭐ `taskflow.spec.ts`（数字员工主闭环）在整轮里 **ok 209（19.5s）**，日志里能看到它**批了两条**：
  `批准审批单 #1 → 下一步又停了 —— 还有审批单 #2 要批 → 批准审批单 #2 → 待批单批完了`
  ⇒ 正是根因 D 的正面证据（**多步审批**）。
- 对照：后端 E2E 的审批闭环 `tests_e2e/test_e2e_approval_loop.py` **5 passed（24.09s）**
  （它早就用循环批所有待批单 ⇒ 浏览器级那条是**第一次**走这条路）。
- ⚠️ **13 条 skip 仍是「不作结论」**（skip ≠ 通过）：
  `approvals.spec.ts` 5 条（**整份文件仍是 `describe.skip`**，理由写在文件头：
  「本机没跑过完整栈 ⇒ 启用一条没验过的浏览器级回归，风险是假绿」—— 本轮把完整栈跑通了，
  **转正**这件事单列为下一步）、`chat.spec.ts` 2 条（需要向量检索，本机模型目录未挂载）、
  `displayNames` 2 条、`entryOutcome` 1 条、`permissionVisibility` 1 条、
  `taskActionScope` 1 条、`uxv6Evidence` 1 条（逐屏截图证据）。
  ⭐ **后续**：`approvals.spec.ts` 那 5 条**已于 §2.47 转正**（本机完整栈下 **5 passed**）
  ⇒ 剩 **8 条** skip；其余 8 条的跳过理由仍然成立（向量检索 / 截图证据）。

## 2.45 ⭐ 2026-12-08 第二十六轮：切片 4 收尾 —— **「后端全量」重新坐实**，并挖出**两个真问题**

### (1) 为什么要有这一轮

4-10 / 4-11 改的是**产品代码**（图谱路三个缺陷 + 浏览器级用例）⇒
「后端全量是绿的」这句话**必须重测**，不能引用上一轮的数字。
core 段 3000+ 条，而单条后台命令上限 3600s ⇒ **必须拆批**。

### (2) 实测（全部实跑，非引用）

| 段 | 范围 | 收集 | 结果 | 耗时 |
|---|---|---|---|---|
| core 第一半 | 9 个目录 + 顶层文件按名排序**前 96** 个 | 1949 | **1949 passed / 0 skipped / 0 failed** | 17:33 |
| core 第二半 | 顶层文件**后 95** 个 | 1083 | 1078 passed / **5 skipped** / 0 failed | 6:27（最终树复跑） |
| ⭐ **补跑** | `tests/kernel`（**两半清单漏掉的**，见 (3)） | 146 | **146 passed** | 17.47s |
| evaluation | `tests/evaluation` | 134 | 134 passed | — |
| learn_l1 + learn_l2 | 教学段 | 51 | 51 passed | — |
| learn_l3 + learn_l4 + learn_l5 | 教学段 | 168 | 168 passed | — |
| **合计** | — | **3531** | **3526 passed / 5 skipped / 0 failed** | — |

⭐ 合计收集 **3531** = `docs/test-counts.json` 的 3531 ⇒ **一条不漏**。
⚠️ **口径**：core 第一半那次整段重跑**期间**，我顺手清了 4-10 守卫文件的未用导入
（见 (5)）⇒ 该文件在本轮是「收集在前、文件后改」⇒ 改完**单独复跑**
`tests/kg` + `tests/test_graph_node_budget.py` ⇒ **28 passed**。
core 第二半则是在**最终树**上重跑的（`-rs`，6:27）⇒ 上表的数字同属一棵树的结论。
⚠️ 5 条 skip **不作结论**（skip ≠ 通过），全在 core 第二半，逐条出处（`-rs` 实测）：

| # | 位置 | 原因 |
|---|---|---|
| 1 | `tests/test_llm_factory.py:207` | 已安装 `langchain-anthropic` ⇒ 构造成功属于**预期** |
| 2 | `tests/test_path_traversal_security.py:81` | 文件系统**不支持 symlink**（Windows） |
| 3 | `tests/test_path_traversal_security.py:133` | 同上 |
| 4 | `tests/test_ragas_real_impl.py:60` | RAGAS 真 LLM 集成**尚未配置**（占位实现，待回移真实现） |
| 5 | `tests/test_ragas_real_impl.py:81` | 同上 |

⇒ **这 5 条是环境/占位导致的「没测」，不是「测过且通过」** ⇒ 一律不作结论。

### (3) ⭐ 真发现 1：拆批的目录清单**漏了 `tests/kernel`（146 条）**

- 症状：两半合计只有 1949 + 1083 = **3032**，而 core 应为 **3178** ⇒ **差额 146**。
- 定位：`pytest --collect-only` **逐段对收集数** ⇒ 差额正好 = `tests/kernel` 的 146 条
  ⇒ 第一半的目录清单（actions / agents / docs / domain / kg / memory /
  observability / retrieval / tasks）**漏了 kernel** ⇒
  **内核守卫（`transfer_to_employee` 等）本轮根本没跑过**。
- 处置：补跑 `tests/kernel` ⇒ **146 passed**（17.47s）。
- ⭐ **教训**：「两段都绿」**不等于**「全量都绿」⇒ 段与段之间必须**对收集数**；
  对不上就是**漏跑**，不是「差不多」。

### (4) ⭐ 真发现 2：退役模块的 `__pycache__` 残留让守卫**误报**「旧编排复活」

- 症状：`tests/test_graph_node_budget.py::test_legacy_orchestration_is_gone` 红：
  「`app.graph` 又出现了 —— 旧编排已经被切片 1.8-c 删除」。
- 真因：`git rm` 删掉 `app/graph/`、`app/agents/`、`app/domain/` 的**源码**后，
  磁盘上只剩**未被 git 跟踪的 `__pycache__/*.pyc`** ⇒ Python 把这些目录当成
  **命名空间包** ⇒ `find_spec('app.graph')` 非 None ⇒ 守卫误报。
  ⚠️ 守卫在**第一条断言**就失败 ⇒ `app.agents` / `app.domain` 的同类误报
  **根本没跑到**（只暴露了第一个）。
- 处置：清掉三处残留目录（进回收站，可恢复）⇒ 该文件定点复跑 **3 passed**；
  ⭐ core 第一半随后**整段重跑** ⇒ **1949 passed / 0 failed**（直接实测，不是拼的）。
- ⚠️ **不是产品回归**：退役模块的源码在 git 里**确实不存在**
  （`git ls-files app/graph` 为空）⇒ **仓库是干净的，脏的是本地工作树**；
  `.gitignore` 已含 `__pycache__/` ⇒ 残留**不可能进仓库**（fresh checkout 无此问题）。
- ⚠️ **待办**（守卫判据仍用 `find_spec(...) is None` ⇒ 留着旧 `__pycache__` 的机器
  会持续误报）⇒ **已于 §2.46 处置**：判据改成「退役位置上**没有可导入的源码**」
  + 配**双向探针**（红向 6 条 / 绿向 2 条）自证。

### (5) ⭐ 自曝一条：上一轮我报的「ruff All checks passed」是**错的**

- `tests/kg/test_graph_path_real_neo4j_guard.py`（4-10 新增）里留着
  **未使用的 `json` / `yaml` 导入** ⇒ `make lint`（= `ruff check app/ tests/`）**红**。
- ⇒ 上一轮那句「ruff All checks passed」是**加这些导入之前**测的（或压根没测这一口径）
  ⇒ **上一轮的报告在这一点上是错的**，本轮更正。
- 处置：删掉两个未用导入 + 导入块排序 ⇒
  ⭐ `ruff check app/ tests/ scripts/ tests_e2e` **All checks passed**；
  mypy **128 个文件，no issues**；该守卫复跑 **7 passed**；探针仍 **7/7 自证红**。

### (6) 产物刷新（本轮）

- `readme_test_counts --write`：后端**收集数 3524 → 3531**
  （新增 `tests/kg/test_graph_path_real_neo4j_guard.py` 7 条）
  ⇒ README 徽章与正文、`docs/test-counts.json` 同步刷新。
- `measure_slice4_final --write` + `--check`：✅「终点标尺表与实测一致」。
  ⭐ **「未跑 / 不作结论」一节现在只剩两条**（向量路、CI 上的 `--suite wall`）：
  真模型档 48 条 / 包图谱种子 / 浏览器级 e2e **三项已实测通过 ⇒ 移出该节**。
- ⚠️ 顺手修掉一处**因本轮改动而失效的旧措辞**：标尺表 §2 的「LLM 调用预算」行
  原本写「（真模型档未重跑，见 §3）」，而 §3 的真模型档行本轮已因实测通过被移走
  ⇒ **指向落空** ⇒ 改生成器（`measure_slice4_final.py`）并重生成，
  新措辞指到台账 §2.24 + 「本机检索仍是词法路口径」。

## 2.46 ⭐ 2026-12-08 第二十七轮：切片 4 收尾之后 —— **「旧编排不许复活」那条守卫的判据改写**（§2.45(4) 挂的待办）

### (1) 为什么单独开一轮

§2.45 把「后端全量重测」做完了，但留了一条**明确的待办**：守卫
`tests/test_graph_node_budget.py::test_legacy_orchestration_is_gone` 用
`importlib.util.find_spec("app.graph") is None` 判「旧编排还在不在」
⇒ **任何留着旧 `__pycache__` 的机器都会持续误报**。
按项目纪律，**改守卫**不许顺手做 ⇒ 单独开一轮：**改判据 + 配探针自证红**。

### (2) 判据怎么改（**性质不变，误报消失，还补了一个漏网**）

| | 旧判据 | 新判据 |
|---|---|---|
| 判什么 | 「退役包**还能不能被 `find_spec` 找到**」 | 「退役位置上**还有没有可导入的源码**」 |
| 覆盖 | 只看**包形态**（`app/graph/`） | ⭐ 包形态（`app/graph/**.py`）+ **模块形态**（`app/graph.py`）+ **顶层 sourceless `.pyc`**（旧式布局，可导入） |
| 不算复活 | — | ⭐ 只剩 `__pycache__/*.pyc`（**无源文件时不可导入**）⇒ 编译缓存残留 |
| 后果 | `git rm` 之后的残留 ⇒ **误报「旧编排复活」**（而且第一条断言就失败 ⇒ 另外两个模块的同类误报**根本没跑到**） | 残留**不误报**；真复活（任何形态）**必红** |

⚠️ **模块形态是这一轮补出来的漏网**：旧判据只看「包」，
而 `app/graph.py`（单文件模块）根本不是包 ⇒ 旧判据**抓不到它**。

### (3) ⭐ 探针：**双向**自证（`scripts/dev/probe_legacy_orchestration_guard_red.py`）

| # | 用例 | 期望 | 结果 |
|---|---|---|---|
| 0 | 干净副本 | **绿** | ✅ |
| 1 | `app/graph/__init__.py` 回来（包形态） | **红** | ✅ |
| 2 | `app/graph/state.py` 回来（源码） | **红** | ✅ |
| 3 | `app/graph/state.pyc` 回来（顶层 sourceless，可导入） | **红** | ✅ |
| 4 | ⭐ `app/graph.py` 回来（**模块形态**，旧判据的漏网） | **红** | ✅ |
| 5 | `app/agents/deep_employee.py` 回来 | **红** | ✅ |
| 6 | `app/domain/profiles/__init__.py` 回来 | **红** | ✅ |
| 7 | ⭐ 只剩 `app/graph/__pycache__/*.pyc`（残留） | **绿**（旧判据在这里误报） | ✅ |

⇒ **8/8 成立**（红向 6 条全红 + 绿向 2 条全绿）。
⭐ **绿向是这条探针的关键**：只证明「会红」不够 ——
还得证明「**不会在该绿的时候误报**」，否则就是把误报原样留着。
⚠️ 探针守纪律：pytest 退出码 **4 = no tests ran** 一律判**假红**（不算数）。

### (4) 本轮实测

- 守卫自身：`tests/test_graph_node_budget.py` **3 passed**。
- 受影响的守卫一起复跑（节点预算 / LLM 预算 / 切片 4 文档守卫 / 死代码守卫 / `tests/docs`）
  ⇒ **34 passed**。
- ruff（`app/ tests/ scripts/ tests_e2e/`）**All checks passed**；
  mypy **128 个文件，no issues**。
- 探针 **8/8 成立**（隔离副本模式 ⇒ 工作树一个字节没动）。

### (5) ⭐ 顺手更正一处**过期措辞**（守卫台账 §3）

`docs/baseline/guard-ledger.md` §3「切片 0 新增的守卫」那张表里，
5 行的状态还写着 `xfail(strict)` ⇒ **与今天的实测不符**。
今天实跑（`-rxX`）：**32 passed、0 xfail、0 xpass** ⇒ 那 5 条**早已转绿**
（切片 1.8-c 删掉旧编排 / WeKnora 之后就转绿了）⇒ 表按实测更正。

## 2.47 ⭐ 2026-12-08 第二十八轮：浏览器级 `approvals.spec.ts` **转正**（13 条 skip → 8 条）

### (1) 为什么要有这一轮

§2.44(4) 留下的 13 条 skip 里，有 **5 条是整份 `describe.skip`**
（`frontend/e2e/approvals.spec.ts`）。它的跳过理由**原文**是：

> 「本机没跑过完整栈 ⇒ 启用一条没验过的浏览器级回归，风险是它在 CI 上红、
> 或更糟 —— **假绿**。下一步是：在完整栈下跑一遍 → 转正 → 摘掉 skip。」

⇒ 切片 4 · 4-11 把**完整栈跑通**了（整轮 217 passed / 13 skipped / 0 failed）
⇒ **那条理由已经失效** ⇒ 该转正（本轮就转正）。

### (2) 转正时抓到并修掉的**两个真问题**（都不是产品缺陷，但都会让这条回归失真）

| # | 根因 | 症状 | 真因 | 处置 |
|---|---|---|---|---|
| ① | **夹具用错 token** | `GET /api/approvals?status_filter=pending → 403 {"detail":"Missing permission: action:approve"}` | 夹具拿**发起人**（editor）的 token 去列待批单，而该接口要 `action:approve` ⇒ **只有审批人**能列 | 建任务 / 跑任务仍用**发起人** token；**读待批列表**改用**审批人** token（admin）—— 这两件事本来就不该是同一个角色 |
| ② | ⭐⭐ **「多步 ⇒ 多条审批」**（与 §2.44(3.5) 的根因 D 同族） | 点「批准」后**同名**待办还在（等 60s 超时） | harness 的计划有**两步**（假 LLM 的计划 = 查清现状 + 给出结论），每一步都命中工单剧本 ⇒ **每个任务产生 2 条 EXTERNAL 动作 ⇒ 2 条审批单**，而它们的**任务标题一模一样** ⇒ 「按标题找那一行并断言它消失」**必然不成立**（批掉 #1，#2 又冒出来） | 判据落到**审批单号 `#N`** 上；**逐条批**到「这个标题下没有待批单」为止（与 `taskflow.spec.ts` 同款判据） |

⭐ **取证链**（两条独立来源）：
- 后端日志：`POST /api/approvals/1 → 200 OK` ⇒ **批准请求确实发出去了**（不是没点上）。
- 失败现场页面快照：列表里那张行的单号是 **`#2`** ⇒ 批掉 #1 之后**#2 才出现**。

### (3) 顺带修掉的**第三个隐患**：收尾清理只清**第一条**

多步 ⇒ 一个任务可能先后留下**多条**待批单，而用例只记住了**第一条**的 id
⇒ 只清它会留下残留 ⇒ 那条残留会**一直**挂在审批中心 ⇒ 把后面所有
「审批中心是空的」类断言全部污染掉（症状是「另一个用例红了」，真因隔了三层）。

⇒ `afterEach` 改成**按任务标题扫**：接口列这个标题下的**全部**待批单，逐条拒掉。

### (4) ⭐ 顺手把效果层断言**收紧**了一档

原来断言「工单数 == baseline + 1」⇒ 那是**假 LLM 剧本恰好两步**的巧合。
现在断言 **`工单数 == baseline + 批掉的审批条数`**
⇒ 钉住的是「**每批准一条 EXTERNAL 动作 ⇒ 工具真的写出一张工单**」，
既抓多写也抓少写（"至少一张"太松，抓不到）。

### (6) ⭐ 整轮复跑时暴露的**第三条**：浏览器级的**隔离纪律有个洞**（整轮静默挂死）

- 现象：转正后的第一轮整轮 = **221 passed / 8 skipped / 1 failed**；失败那条的错误是
  `apiRequestContext._wrapApiCall: Target page, context or browser has been closed`，
  而 trace 显示它发生在**测试的 before hook**（**连测试体都没进**）。
- 定位（三步取证，**每一步都排掉一个假设**）：
  ① 单跑 `approvals.spec.ts` ⇒ **5 passed** ⇒ 不是用例本身的问题；
  ② 跑「前两个文件 + approvals」⇒ **18 passed** ⇒ 不是跨文件污染；
  ③ ⭐ **前端端口 13100 上什么都没有**（`Invoke-WebRequest` 连不上），
     而**后端 18999 正常** ⇒ **本轮没有前端** ⇒ 用例全卡在页面加载上。
- 真因：`webServer.reuseExistingServer`（本地默认 `true`）意味着
  「端口上已经有东西 ⇒ 不起自己的，直接用那个」⇒ 本轮**复用**了上一轮遗留的
  **孤儿 vite**，随后它被上一轮的清理杀掉 ⇒ **本轮的前端中途消失**。
  ⚠️ 这属于本项目最怕的「**验证打在了别人的服务上**」那一族
  （AGENTS.md 记的"旧进程"事故源），只不过这次是**前端**那一侧，
  而且症状是「整轮特别慢」⇒ **完全指错方向**（看起来像"这轮机器慢"）。
- 处置：
  ① 新增**清场壳** `frontend/scripts/dev/e2e-frontend-server.mjs`：起 vite 前先
     **杀掉占用 E2E 前端端口的陈旧进程**（Windows `taskkill` / POSIX `process.kill`；
     找进程用 `netstat` / `lsof`），再起**自己的** vite（保留 `--strictPort`）；
  ② `webServer.reuseExistingServer` 改成 **false**
     （⚠️ **必须配套**：否则端口被占时 Playwright **根本不会执行那条命令**，
     清场也就永远不会被触发）；
  ③ 后端侧的老纪律 `assertBackendPortFree` 保留 ⇒ **两个端口口径一致**。

### (7) ⭐ 新守卫 + 自证红探针

守卫 `frontend/tests/e2eIsolationGuard.test.ts`（**4 条**）：

| # | 钉住的性质 |
|---|---|
| **R1/R2** | 用**真的配置对象**（import `playwright.config`）判 `reuseExistingServer === false` 且 `command` 指向清场壳 —— ⚠️ **不做「文本里有没有那串字」的断言**（文本断言只证明文本没变，证明不了配置真的生效） |
| **R3** | 壳里必须有 **Windows + POSIX 两条**杀进程逻辑、有找端口进程的逻辑、且用 `--strictPort` |
| **R4** | 后端端口的老纪律**调用点**必须还在 —— ⚠️ 钉**调用点**而不是「文件里有没有这个名字」（**函数定义**里也有这个名字 ⇒ 查名字永远绿） |
| **R5** | ⭐ **反向自检**：判据本体被摘 ⇒ 必须仍报错（否则 R1/R2 恒绿 = 装饰） |

探针 `backend/scripts/dev/probe_e2e_isolation_guard_red.py` ⇒ **5/5 自证红**
（`reuseExistingServer` 改回 true / `command` 改回直接调 vite / **两条**杀进程分支都被摘 /
`assertBackendPortFree` 调用被删 / ⭐ **判据本体被摘**）。

⭐⭐ **探针当场抓到了守卫自己的两处松判据**（第一版）：
① 「杀进程逻辑」原判 `taskkill|process.kill`（**任一存在即可**）⇒ 只删 Windows 分支仍然绿；
② 「后端端口纪律」原判「文件里有没有这个名字」⇒ **函数定义**里就有 ⇒ 删掉调用点仍然绿
⇒ **两条都是装饰** ⇒ 当场收紧（两条分支分别钉 + 钉调用点）⇒ 重跑 **5/5 全红**。
⭐ 这正是「探针抓守卫自身的假绿」那族（§2.43 记过一次）—— 同一族教训，第二次遇到。

### (8) 本轮实测

- `approvals.spec.ts` 单跑：**5 passed（1.1 min）**（此前是 5 条 skip）。
- 「前两个文件 + approvals」三件套：**18 passed（2.0 min）**。
- e2e 目录的一次性类型检查（`npx tsc --noEmit … e2e/*.ts`）：**全绿**
  ⇒ ⚠️ `frontend/e2e/**` **不在** `tsconfig` 的编译面 ⇒ `npm run build`（只编译 `src/`）
  **发现不了**这里的错 ⇒ 必须单独跑这条检查。
- 前端 vitest：**120 文件 / 1069 passed / 0 failed**（新增 1 个守卫文件 / 4 条）。
- 浏览器级整轮：见 (9)。

### (9) 整轮

浏览器级整轮（`cd frontend && npx playwright test`，隔离后端 + 假 LLM + 真 Chromium）：

| 轮次 | 结果 | 说明 |
|---|---|---|
| ① 转正后第一次整轮 | **221 passed / 8 skipped / 1 failed**（16.2 min） | 那 1 条失败在**测试的 before hook** ⇒ `Target page, context or browser has been closed` ⇒ ⭐ **本轮的前端中途没了**（见 (6)）—— **不是**产品缺陷、**也不是**用例缺陷 |
| ② 修好隔离纪律后重跑 | ⭐ **222 passed / 8 skipped / 0 failed**（15.8 min） | ✅ **整轮绿**；222 = 217（原 4-11）+ **5**（`approvals.spec.ts` 转正）；skip **13 → 8** |

⇒ ⭐ 转正没有让整轮变红，反而把 **5 条从未真正跑过的浏览器级回归**变成了实测通过；
⇒ 剩下 **8 条 skip** 仍写明「不作结论」（skip ≠ 通过）：
`chat.spec.ts` 2 条（需要向量检索，本机 Milvus 未起）、`displayNames` 2 条、
`entryOutcome` / `permissionVisibility` / `taskActionScope` / `uxv6Evidence` 各 1 条。

## 2.48 ⭐ 2026-12-08 第二十九轮：剩余 4 条「理由已失效」的 skip **转正**（8 条 skip → 4 条）

### (1) 为什么要有这一轮

§2.47 之后剩下的 **8 条** skip 里，有 **4 条**（`displayNames` 2 条 +
`permissionVisibility` 1 条 + `taskActionScope` 1 条）的跳过理由是**同一句话**：

> 「切片 3: 审批夹具已按『包自带写工具』(IT 工单, EXTERNAL 档) 重写,
> 但**本机未跑完整栈** ⇒ 这条浏览器级回归**仍未验证**（skip ≠ 通过）」

⭐ 这句话里有**两个前提**，§2.47 之后**双双失效**：

| 前提 | 为什么已失效 |
|---|---|
| 「审批夹具造不出来」 | 切片 3 给 IT 包加了**包自带写工具**（`it_ticketing`，EXTERNAL 档）⇒ 夹具能造出**真的**停在风险闸上的动作（§2.47 已在完整栈下**实跑**证明） |
| 「本机未跑完整栈」 | 切片 4 · 4-11 把**完整栈**跑通了（整轮 217 passed / 13 skipped / 0 failed）⇒ 4-14 又复跑一遍（222 passed / 8 skipped / 0 failed） |

⇒ **skip ≠ 通过**：这 4 条用例的跳过理由早已从真变假，而它们**一直零覆盖**，
报告里只显示 "skipped" ⇒ 看上去像「环境不支持」，实际上**环境早就能跑了**。

### (2) 转正时抓到的**三个真问题**（都不是产品缺陷，但都会让这条回归失真）

| # | 根因 | 症状 | 真因 | 处置 |
|---|---|---|---|---|
| ① | ⭐⭐ **同一标题下 2 条待批单** ⇒ 按标题找行会**匹配多行** | Playwright strict mode 报错（"resolved to 2 elements"） | 多步 harness ⇒ 每个任务产生 **2 条** EXTERNAL 动作 ⇒ **2 条**审批单，**任务标题一模一样**（与 §2.47(2)② 同根因） | 行定位落到**审批单号 `#N`** 上（`filter({ hasText: title }).filter({ has: getByText('#'+id, {exact:true}) })`）⇒ 与「位置假设」无关 |
| ② | ⭐⭐ **收尾只清第一条** ⇒ 残留待批单污染后面用例 | 「审批中心是空的」类断言在**另一个**文件里变红（真因隔了三层） | 与 §2.47(3) 同根因，但这三个文件**还留着旧写法** | 新增 `approvalFixtures.ts::rejectPendingByTitle(request, title)`（**按标题**扫出全部待批单并逐条拒）⇒ 三个文件统一用它 |
| ③ | ⭐⭐ **两份 `makeEditor`，参数顺序相反** | 类型上都是对象 ⇒ **TS 不报错** ⇒ 运行时才炸（症状极像「夹具造不出来」） | `permissionVisibility.spec.ts` 自己抄了一份 `makeEditor(page, request)`，而 `roles.ts` 那份是 `makeEditor(request, page)` ⇒ 两份都在，迟早有一处写错顺序 | 删掉本地副本，**统一用 `roles.ts` 那一份**（与 `approvals.spec.ts` / `taskActionScope.spec.ts` 同款） |

### (3) ⭐⭐ 顺手把断言**收紧**了一档（抓到「截断显示」这个盲区）

原来只断言「**裸 id 全串**不得出现」。但界面完全可能**截断显示**
（`NotificationDrawer.tsx` 的回落就是 `task_id.slice(0, 12)`）
⇒ 那是**既不是人话、又躲得过全串比对**的写法 ⇒ 断言只查全串**会漏掉**。

⇒ 追加「**前缀也不许出现**」的断言（`fx.taskId.slice(0, 12)`）⇒
截断显示现在也会被抓到。

### (4) ⭐⭐ 新守卫 + 自证红探针：**「停用纪律」**

守卫 `frontend/tests/e2eSkipDiscipline.test.ts`（**3 条**）：

| # | 钉住的性质 |
|---|---|
| **R0** | 扫描器**自证**：扫得到用例文件 + 看得见**真的** `test.skip(` 调用（否则它可能整体失明） |
| **R1** | **恒真停用**（`test.skip(true, …)`）与**整组停用**（`describe.skip` / `test.describe.skip`）都不许 —— 停用必须**由运行期事实驱动** |
| **R2** | 每条 skip 都必须**写清为什么现在不适用**（无理由 ⇒ 读者分不清「环境事实」与「懒得跑」） |
| **R3** | ⭐⭐⭐ **反向自检**：判据本体被摘 ⇒ 必须仍报错；且**好样本必须通过**（否则这条守卫就是「见谁杀谁」的空壳） |

⭐⭐ **判据为什么落在「实参形态」上而不是「理由文本」上**：
「按事实 skip」与「永久停用」在**理由文本**上长得几乎一样（都会写"因为…所以跳过"）
⇒ **文本扫描分不开**。唯一能区分它们的是**条件是不是运行期事实**：
恒真 (`true`) ⇒ 永久停用；变量 / 比较表达式 / 函数调用 ⇒ 事实驱动。
⇒ 判据读**调用形态**（`test.skip(<实参>)` 的第一个实参）。

⭐ 为此把 `graph.spec.ts` 里那处 `test.skip(true, '当前图谱为空…')` 改成
**条件式** `test.skip(data.nodes.length === 0, …)` —— **语义不变**，
但源码层面能一眼看出它是「事实驱动的跳过」而不是「被停用的用例」。

探针 `backend/scripts/dev/probe_e2e_skip_discipline_red.py` ⇒ **5/5 自证红**
（塞一条恒真 skip / 塞 `describe.skip` / 删掉一条 skip 的理由 /
⭐ **用 `const ALWAYS = true` 藏住恒真条件** / ⭐ **判据本体被摘**）。

⚠️ 第 ④ 条是**探针当场抓到自己守卫的松判据**的结果：第一版判据只认字面
`true` ⇒ `const ALWAYS = true` + `test.skip(ALWAYS, …)` 能**整个绕过去**
⇒ 收紧到「实参是**被赋 `true` 的标识符**也算恒真」后才 5/5 成立。

### (5) 本轮实测

- 前端 vitest：**121 文件 / 1073 passed / 0 failed**
  （较 §2.47 多 1 文件 / 4 条 = 新守卫 `e2eSkipDiscipline` 的 3 条 + `e2eIsolationGuard` 新增的 R6）。
- e2e 目录的一次性类型检查（`npx tsc --noEmit … e2e/*.ts`）：**全绿**。
- 探针 `probe_e2e_skip_discipline_red.py`：**5/5 自证红**（复跑确认）。
- 探针 `probe_e2e_isolation_guard_red.py`：**7/7 自证红**（复跑确认）。
- 变异锚点自检（`verify_e2e_catches_regressions.py --check-anchors`）：
  **970 条，锚点全部恰好命中 1 次** ✅。
- ruff（`app tests scripts tests_e2e`）：**All checks passed**；
  mypy：**128 文件 no issues**。
- 产物刷新（`readme_test_counts --write` → `measure_slice4_final --write`）
  + `measure_slice4_final --check`：**✅ 终点标尺表与实测一致**。
- 文档守卫组（`test_slice4_final_baseline_guard` / `test_slice4_docs_guard` /
  `test_readme_frontend_truth_guard` / `docs/test_docs_match_code` /
  `test_mutation_matrix_slice_ledger_guard`）：**47 passed**。
- 浏览器级：这 3 个 spec 与整轮的结果见 (6)。

### (6) 浏览器级

#### (6.1) 这 3 个 spec 单独实跑

`displayNames` + `permissionVisibility` + `taskActionScope` 三个 spec 一起跑：
**9 passed（1.2 min）** ⇒ 转正的 4 条确实跑得通，不是「摘掉 skip 就绿」。

#### (6.2) 整轮三轮的实测结果（⛔ 失败位置逐轮点名）

| 轮次 | 结果 | 失败点 | 失败性质 |
|---|---|---|---|
| 第 1 轮 | 225 passed / 4 skipped / **1 failed**（16.8 min） | `conversationSearch.spec.ts:218`（G-13「搜索的服务端重载不能抹掉本地草稿」） | ⛔ **失败详情当时未落盘**（见下方「取证缺陷」） |
| 第 2 轮 | 225 passed / 4 skipped / **1 failed**（15.0 min） | `conversations.spec.ts:276`（收尾：删掉本文件造出来的会话） | ⭐ **`worker process exited unexpectedly (code=3221226505, signal=null)`** ⇒ `0xC0000409` = Windows 原生崩溃，**不是断言失败** |
| ⭐ **第 3 轮** | ⭐ **226 passed / 4 skipped / 0 failed（16.4 min）** | — | ✅ **整轮全绿** |

⭐⭐ **第 3 轮全绿 ⇒ 口径坐实**：整轮**可以**是 0 failed（226 = 230 − 4 skip）。
⇒ 前两轮各出现的那 1 条失败是**资源/时序类抖动**，**不是**稳定复现的产品缺陷。
⚠️ 但**不能说**「已证明它在任何机器上都不失败」—— 只在本机三轮里观察到
「1 绿 2 红、红的两轮失败点各不相同、单跑与按序跑全绿」这一组事实。

**skip 的 4 条逐条点名（与源码一致）**：

| # | 出处 | 跳过原因（事实） |
|---|---|---|
| 1 | `chat.spec.ts:141` | 检索链路在本环境不可用（读不出 bge-m3 权重 / 隔离环境没挂模型目录）⇒ **环境事实** |
| 2 | `chat.spec.ts:172` | 同上（同一条 `SKIP_REASON`） |
| 3 | `entryOutcome.spec.ts:394` | 导入流水线到不了 `ok`/`partial` ⇒ 本环境**没有一份可预览的文档** ⇒ **环境事实** |
| 4 | `uxv6Evidence.spec.ts:118` | 需显式指定 `EVIDENCE_DIR`（截图不该由常规回归触发）⇒ **环境事实** |

#### (6.3) ⭐ 前两轮那 1 条失败：失败点**逐轮漂移**，且**都不是断言型产品缺陷**

三条独立证据：

1. **失败位置逐轮不同**（第 1 轮在 `conversationSearch:218`，第 2 轮在
   `conversations.spec.ts:276`）⇒ 一个真缺陷不会每轮换个地方炸。
2. **第 2 轮的失败根本不是断言失败**：worker 进程以 `0xC0000409` 原生崩溃
   （Windows 上的 fail-fast / 栈溢出类退出码）⇒ 死在**跑用例的进程**里，
   而死在进程里 = 资源问题，不是产品行为。
   ⚠️ 佐证：跑第 2 轮时本机 16 GB 内存只剩 **3.1 GB 空闲**（整轮期间还要
   扛住 Chromium + 隔离后端 + 假 LLM + vite）。
3. **单独跑与按序跑都全绿**：
   - `conversationSearch.spec.ts` 单独跑：**3 passed（46.4s）**；
   - 同一 spec `--repeat-each=3`：**9 passed（1.5 min）**；
   - 按**真实字母序**跑前序 5 个文件
     （`approvals` → `chat` → `chatDegraded` → `conversations` → `conversationSearch`）：
     **18 passed / 2 skipped / 0 failed（2.1 min）**；
   - ⭐ **前序 5 个文件 + 本轮 4 条新转正的 3 个 spec 一起跑**（8 个文件 / 29 条）：
     **27 passed / 2 skipped / 0 failed（2.9 min）**
     ⇒ **「新转正的 4 条用例污染了会话域」这个假设被排除**。
4. ⭐ **第 3 轮整轮全绿**（226 passed / 4 skipped / 0 failed）⇒ 整轮**可以**是 0 failed。

⇒ 结论：**不作产品缺陷结论**，按「环境/资源类不稳定」记入台账；
⚠️ **未验证**：这 1 条失败在**资源充裕**的机器上是否必然消失（没测），
也不排除是某个**特定**用例的**低概率**时序脆弱点（本轮三轮样本不足以定位）。

⚠️⚠️ **本轮自己的取证缺陷（必须记下来）**：第 1 轮的失败详情**丢了** ——
Playwright 每轮启动会**清空** `test-results/`，而我在第 1 轮结束后**先**起了
复跑 ⇒ 失败现场被自己的复跑冲掉 ⇒ 事后只拿到一条「哪条用例红了」，
拿不到断言原文。⇒ 纪律：**整轮跑完先读 `test-results/<用例目录>/error-context.md`
再起任何下一轮**（第 2、3 轮因为输出落盘，才拿到了第 2 轮的原文）。


## 2.49 ⭐ 2026-12-08 第三十轮：切片 4 · 4-16 —— **任务路径的降级侧车有产出方了** ＋⭐⭐ **实测更正一条过期陈述**

### (1) 为什么要有这一轮

台账里只剩**一条**还需改产品代码的欠账（§2.31(9) / §2.32(5) 记的）：

> ⛔ **任务路径上的降级侧车没有产出方**：内核那张图的侧车不在任务路径上。

这不是「文档没写」，是**产品缺口**：界面上有一个「有降级」标记，
而**真实任务**上它**从不出现**（对话路径有 ⇒ 同一个界面，对话里会亮、任务里不亮）
⇒ 本轮把它补齐（**降级侧车** = 可观测侧车，同族话：「可计算」≠「看得见」）。

### (2) 口径先定：**「什么算降级」只许有一处**

内核图路与任务路径都要判「这次检索有没有降级」⇒ 两处各写一遍 ⇒ 迟早漂
⇒ 界面上会出现「同一个降级，对话里标了、任务里没标」的**两份真相源**。

⇒ 抽出共享纯函数 `app/kernel/knowledge.py::search_degradations(search_result)`
（+ 常量 `DEGRADATION_STAGE_RETRIEVAL = "retrieval"`），
**内核图路**（`kernel/graph.py::tools_node`）与**任务路径**（`tasks/harness_llm.py`）**共用**它。

⚠ 纯函数必须同时吃 **dict** 与 **dataclass** 两种形状
（`ctx.last_search` 挂的是 `SearchResult.to_dict()` ⇒ 用 `getattr` 会**静默**取到空值
⇒ 降级永远记不上、且**没有任何报错** —— 这条老坑在守卫里也留了印）。

### (3) 三个真问题（写码时抓到的）

| # | 症状 | 真因 | 处置 |
|---|---|---|---|
| ① | 中间那次检索挂掉**没有任何报错**，降级「消失」 | `ToolContext.last_search` 只是**最近一次**检索的结果 ⇒ 只在收尾读一次 ⇒ 后一次成功**覆盖**前一次失败 | **每次工具调用后**都读一次并**累积**（`worker_step` 里的 `_collect_degradations()`） |
| ② | 任务停在**待审批**或**直接失败**时，降级只存在内存里 | 原打算等**收敛**时一起落 ⇒ 那种情况下 `_finalize` 根本不跑 | **每步之后**就落库（`harness_run.py::_record_degradations`） |
| ③ | 用 `set_result` 落降级会**抹掉别人的字段** | `set_result` 是**整体覆盖** | 改用 `merge_result` **读-改-写** + **去重** + **无降级时不落键**（别把降级做成「总是显示」） |
| ④ ⭐ | ⛔ **全量复跑当场红 2 条**：`变异清单自检没过` ⇒ 「锚点命中 **2** 次（要求恰好 1）」 | 我新加的失败路径保全代码与 `_finalize` 里那段**逐字重复**（`existing = repo.get_result(task_id).get("degradations")` 两处一模一样）⇒ 既有那条变异「状态收敛时把已落明细丢掉」的锚点**同时命中两行** | ⭐ **不放松锚点**，而是把「读已落降级」抽成**一个 helper**（`_existing_degradations`）⇒ 重复消失、锚点回到**恰好 1 次**；并**实跑**那条变异确认它仍能打红（`--only=状态收敛时把已落明细丢掉` ⇒ ✅ 变异后变红） |

⚠ **失败路径**（`_execute` 的 failed 分支）也必须**显式带上**已有降级 ——
否则「前几步观察到的降级」会在失败时被整体覆盖掉。

### (4) 新守卫 + 自证红探针

守卫 `backend/tests/tasks/test_task_degradation_producer_guard.py`（**15 条**）：

| 组 | 钉住的性质 |
|---|---|
| **N-P1 产出** | 工作者每步都要把降级带出来（`WorkerResult.degradations`） |
| **N-P2 落库** | 每步之后落进 `result_json.degradations`；**去重**；**无降级不落键**；**失败路径保全** |
| **N-P3 ⭐ 口径唯一** | 内核图路与任务路径**都必须**调 `search_degradations`；三个文件都**不许自己**读 `failed_paths`（**AST 调用点**扫描，不是查名字） |
| **端到端** | 真跑 `run_task` 到 DONE ⇒ 断言 `result_json.degradations` 真在位（只测中间那段 ⇒ 前一段断了照样绿） |

探针 `backend/scripts/dev/probe_task_degradation_producer_red.py` ⇒ **7/7 自证红**
（① `getattr(x, "failed_paths")` 读法 / ①b **字符串下标**读法 / ② 任务路径不调共享口径 /
③ 内核图路不调 / ④ 共享口径的定义被摘 / ⑤ 产出被摘 / ⑥ 落库被摘）。

⭐⭐ **探针当场抓到了守卫自己的松判据**（同族教训的第五次）：
第一版 AST 判据只挡**属性读取**与**字符串下标**，**漏掉 `getattr(x, "failed_paths", None)`**
⇒ 变异① 守卫**仍然绿** ⇒ 当场收紧到**三种读法全挡**并给探针补一条下标读法变异
⇒ 7/7 才成立。

⭐ 另记一条踩坑：**pytest fixture 只在定义它的模块可见** ⇒ 跨文件 import fixture 无效
（报 `fixture 'task_env' not found`）⇒ 本守卫文件**自己**定义一份。

### (5) ⭐⭐ 实测更正一条**过期陈述**：「Milvus 未起 / 模型没下载」

AGENTS.md、台账、`run_pack_golden.py` 与产物 JSON 里都写着
「向量路不可用（本地模型未下载）」⇒ **2026-12-08 实测证明这句话是错的**：

| # | 实测 | 结果 |
|---|---|---|
| ① | 容器 `vrstaff-milvus` | **Up（healthy）**；`pymilvus.get_server_version()` = **3.0.2**；集合含 `it_support__documents` 等 |
| ② | 开发后端 `http://127.0.0.1:18000/api/health` | `milvus: connected` / `neo4j: connected` / `models: embedder:ready, reranker:ready` |
| ③ | `settings.MODELS_DIR` = `C:/vrstaff-data/models` | `pytorch_model.bin` **读得动**；`warmup_models()` = `{'embed_ok': True, 'rerank_ok': True}` |
| ④ | 预加载后 `search_documents('报销流程是怎样的', …)` | `failed_paths: []`、3 条命中 ⇒ **向量路真的通** |

⇒ 真正关掉向量路的是**评测档脚本自己的三个开关**
（`VRSTAFF_PACK_IMPORT_STAGES=bm25` / `VRSTAFF_DISABLE_MODEL_WARMUP=1` / `RERANK_ENABLED=false`）
⇒ 「评测数字是**词法路口径**」这个**结论不变**，但它的**理由**必须改
（否则读者会去「下载模型」，而模型早就在那儿了）。

⭐ 顺带更正**另一条**过期陈述：「包图谱种子尚未进 Neo4j ⇒ 图谱路查不到东西」
⇒ 实测共享 Neo4j 里 `it_support` 种子**在**（**207 节点 / 48 关系**）⇒ 图谱路与生产同源。

⇒ 本轮把 AGENTS.md / 台账 / `run_pack_golden.py` / `merge_pack_golden_slices.py`
/ 五份产物 JSON 的相关措辞**按实测改了**（产物**只改 meta 措辞与字段名，测量值一字未动**）。

### (6) ⛔ 本轮**没做**什么

- **没有**实现「向量路同构」的评测档：向量阶段会 `clear_collection` **共享**的
  `{pack_id}__documents` 集合 ⇒ 那是对共享数据的**破坏性重建**
  ⇒ 要跑这一档必须先给评测一个**隔离的向量库**（本轮**不做**，也不承诺）。
- **没有**重跑真模型档（要真 key + 长时间 + 会向共享向量库写数据）⇒
  「评测数字与生产同构」**仍不作结论**。

### (7) 本轮实测

- 后端全量（4 进程分片 `scripts/dev/run_tests_safe.ps1`，本机，2026-12-08）：
  core **3188 passed / 5 skipped / 0 failed（19:35）** + evaluation **134** +
  learn12 **51** + learn345 **168**
  ⇒ 合计 **3541 passed / 5 skipped / 0 failed**（收集 **3546**）。
  ⭐ 收集数 **3531 → 3546（+15）** = 本轮新增：新守卫那 **15** 条。
- ⭐ **首轮是红的**（**4 failed** / 3184 passed）⇒ 两条变异锚点守卫
  （锚点命中 2 次，见 (3)④）+ 两条终点标尺表过期（生成产物）⇒
  **四条全部定位并修掉** ⇒ 复跑全绿（**不作「偶发」解释**）。
- 变异清单锚点自检（`verify_e2e_catches_regressions.py --check-anchors`）：
  **970 条，锚点全部恰好命中 1 次** ✅。
- ⭐ **单条变异实跑**（`--only=状态收敛时把已落明细丢掉`）⇒ ✅ **变异后变红**
  ⇒ 证明「抽 helper 之后锚点仍恰好命中一次」**且**这条性质**仍有人守**。
- 新守卫 `tests/tasks/test_task_degradation_producer_guard.py`：**15 passed**（含端到端）。
- 探针 `probe_task_degradation_producer_red.py`：**7/7 自证红**（helper 化之后**复跑**仍 7/7）。
- `tests/tasks/` + 两条变异清单守卫：**301 passed**。
- 文档守卫组 + 变异清单守卫：**64 passed**。
- ruff（`app tests scripts`）：**All checks passed**；mypy：**128 文件 no issues**。
- 产物刷新（`readme_test_counts --write` → `measure_slice4_final --write`）
  + `measure_slice4_final --check`：✅ **一致**。
- 浏览器级：**本轮未跑**（4-16 只动后端 + 文档 ⇒ 前端**零改动**）
  ⇒ 前端数字沿用 4-15 第 3 轮（**226 passed / 4 skipped / 0 failed**），**不**把旧数字算成本轮的。

## 2.50 ⭐ 2026-12-08 第三十一轮：切片 4 · 4-17 —— **「有降级」标记在真实任务上真的亮了**（浏览器级证据）

### (1) 为什么要有这一轮

§2.49 给「任务路径上的降级侧车」补上了**产出方** ⇒ 数据有了。
但那只是**数据**：「有降级」标记在**浏览器里**会不会亮、亮的是不是**这条任务**的降级，
**没人验过** ⇒ 这一轮补那最后一环的**浏览器级证据**。

### (2) ⭐ 一个**此前没人发现**的事实：任务路径上**从来不会发生检索**

实测发现（2026-12-08）：假 LLM 的默认剧本里 `finish_step` 排在 `knowledge_search` **前面**
⇒ 工作者的请求**一定**先命中 `finish_step` ⇒ **工作者从不检索**
⇒ 任务路径上**永远观察不到检索降级**
⇒ 「有降级」标记在真实任务上**既没有数据、也没有人验过**。

⚠ 这**不是产品缺陷**，是**测试基础设施**的缺口：那条链路根本没被走到过
⇒ 与 4-11 记的「假 LLM 喊的是已退役工具名」同族：**没人走过 ⇒ 没人知道它通不通**。

### (3) 处置：浏览器级专属剧本（后端默认剧本**一字不动**）

| 位置 | 改动 | 为什么放这儿 |
|---|---|---|
| `backend/scripts/dev/fake_llm_server.py` | 新增口令常量 `HARNESS_KB_TOKEN = "ERR-E2E-KB"` | **只出常量**；`DEFAULT_SCRIPTS` 一字不动 ⇒ 后端 E2E 行为不变 |
| `frontend/e2e/fake_llm_bridge.py` | 新增**浏览器级专属**剧本「工作者先检索再收尾」（条件 = 目标带口令；`advance_when_called=True` ⇒ 调过一次后下一轮命中 `finish_step`） | 沿用桥接既有纪律：浏览器级专属剧本**只在这一层**加（后端 E2E 也在用 `DEFAULT_SCRIPTS`） |
| `frontend/e2e/globalSetup.ts` | 口令经**端口文件**交出（`kb_trigger`）⇒ 环境变量 `E2E_KB_TRIGGER` | 两边各写一份 = **第二真相源** ⇒ 改一边就静默失配（症状极像产品缺陷） |

⭐ **没有口令的任务，行为一字不变** ⇒ 其它 e2e 不受影响（这一点由整轮复跑证明）。

### (4) 新用例 `frontend/e2e/taskDegraded.spec.ts`

⚠ **按事实 skip**：降级来自「向量路不可用」⇒ 隔离环境**不挂模型目录**时才会发生
（挂了就走向量路 ⇒ 没有降级 ⇒ 本用例不适用）
⇒ 判据用 `E2E_RETRIEVAL_AVAILABLE` —— 它探的是**隔离目录**里的模型权重
（不是开发目录）⇒ 与后端真正用的那份**一致**。

断言落在**两个独立来源**上：

1. **后端真相** = `GET /api/tasks/{id}` 的 `result_json.degradations`
   （非空 **且** `stage == "retrieval"`）；
2. **界面真相** = 那一行的 `task-degraded-badge` **真的可见**。

（只断言界面 = 断言自己；只断言接口 = 没验到界面。）

### (5) 本轮实测

- 新用例单跑：**1 passed（36.1s）**；隔离后端日志实锤：
  「向量召回失败（documents）… 已降级」×2 ⇒ 降级**真的**发生在工作者那一步
  ⇒ `result_json` 里带降级 ⇒ **界面真的亮了**。
- ⭐⭐ **自证红（这条用例必须能红）**：把 `_record_degradations(task_id, result.degradations)`
  临时摘掉 ⇒ 该用例**红**在**正确的断言**上：
  「任务结果里没有降级明细 ⇒ 任务路径的降级产出方没工作」⇒ 还原后**逐字节**一致
  （`git diff` 为空）⇒ 复跑 **1 passed（35.2s）** ⇒ 这条用例**不是**恒真断言。
- 浏览器级整轮（4-16 后端改动后，**不含**新用例）：
  **226 passed / 4 skipped / 0 failed（14.7 min）**
  ⇒ 后端改任务载荷**没有**打破任何既有 UI 回归。
- ⚠️ 浏览器级整轮（**含**新用例 + 桥接改动）**第 1 轮失败**：前端 **vite 中途死亡**
  ⇒ 首个失败是 `admin.spec.ts`（改名后列表没更新，20s 元素超时），
  随后**全部**用例 `ERR_CONNECTION_REFUSED`（前端没了）⇒ **环境/资源类**：
  本机 15.7GB 里空闲仅 **3.5~5GB**（开发栈 + docker + Chromium + 隔离后端同时在跑）
  ⇒ 与 4-15 §2.48(6) 同族 ⇒ **不作产品缺陷结论**。
- ⭐ 浏览器级整轮（**含**新用例 + 桥接改动）**复跑**：
  **227 passed / 4 skipped / 0 failed（14.4 min，231 条用例）**
  ⇒ 新用例在整轮里也真的跑到了（`taskDegraded.spec.ts` ⇒ 第 209 条）
  ⇒ **「有降级」标记的浏览器级证据 + 既有 UI 回归不被打破，两条都成立**。
  ⇒ 4 条 skip 仍是**环境事实**（`chat` 2 条需向量检索 / `entryOutcome` 1 条需可预览文档 /
  `uxv6Evidence` 1 条需 `EVIDENCE_DIR`）⇒ **skip ≠ 通过**。
  ⇒ ⚠️ 新用例**不清理**它建的那条任务（`/api/tasks` 无删除端点）⇒ 任务台里会留一条
  `E2E 降级探针 …` 的已完成任务；已核对下游用例（`taskflow` / `workforce` / `workspace`）
  都按**自己的夹具**定位，不按总数 ⇒ 不影响（整轮 0 failed 即实测证据）。
- 前端 vitest：**121 文件 / 1073 passed / 0 failed**（含 e2e 源码扫描守卫）
  ⇒ 新用例的 skip 是**事实驱动**的（恒真停用会被 `e2eSkipDiscipline` 抓）。
- e2e 目录一次性类型检查（`tsc --noEmit`）：**全绿**。
- 后端全量（4 分片）**再复跑一次**（4-17 改动之后）：
  core **3188 passed / 5 skipped** + evaluation **134** + learn12 **51** + learn345 **168**
  ⇒ **3541 passed / 5 skipped / 0 failed** ⇒ **与 4-16 的数字一致**（本轮只动 e2e/文档/脚本，产品代码零改动）。
- 后端 E2E（离线档，`-m "not llm"`）：**49 passed / 5 skipped / 21 deselected**
  （deselected = 标了 `llm` 的真模型用例，离线档不跑；5 条 skip = 离线档不跑真模型）。
- 变异锚点自检：**970 条全部恰好命中 1 次**。

### (6) ⛔ 本轮**没做**什么

- 评测档的「向量路同构」复跑仍然**没做**（理由见 §2.49(6)，不变）。
- CI 上的 `--suite wall` 仍未在真实 CI 跑过。

## 2.51 ⭐ 2026-12-09 第三十二轮：**自定义工作流模式**（用户自己编步骤清单 ⇒ 任务按它执行）

### (1) 为什么要有这一轮（缺口是什么）

- 任务计划一直由**初始化器 LLM 现编**（`app/tasks/harness_llm.py::initializer`）
  ⇒ 计划是模型的**即兴产物**，不是用户的资产：同一个目标两次跑可能拿到两份不同的步骤。
- 缺口：**没有「用户定义的执行步骤清单」这回事**。用户没法预先定住「第一步做什么、
  第二步怎样算做完」，也没法让同一个清单复用到多个任务上。
- 本轮补上的是**一条新的计划来源**，不是给旧路径加参数：
  **工作流 = 用户编的线性步骤清单（标题 + 验收标准 + 执行说明）**，
  建任务时选中它 ⇒ 任务**跳过初始化器**（一次 LLM 调用都不发），按清单执行。

### (2) 口径（16 项定案里**会改代码**的那些）

| # | 定案 | 落地口径 |
|---|---|---|
| 1 | 工作流 = **线性**步骤清单 | 只支持有序步骤；不做 DAG / 分支 / 失败跳过 |
| 2 | 存在**运行时数据库**（不是包内文件） | 新表 `workflows`（`pack_id` 隔离），界面可建可改 |
| 3 | 每步 = 标题 + 验收标准 + **执行说明** | `Step` **末尾**追加 `instructions: str = ""`（位置参数 `Step(1,"t","a")` 兼容） |
| 4 | 工作流模式**跳过初始化器** | `harness_run._plan()` 分叉：有 `workflow_id` ⇒ 读快照 ⇒ `set_plan` ⇒ **零 initializer 调用** |
| 5 | **由工作流新建任务并指派员工** | `POST /api/tasks` 增可选 `workflow_id`；工作流可带**可选默认员工**（建任务时可覆盖） |
| 6 | 步数上限**共用 10** | `workflow.py` 直接 `from app.tasks.harness import MAX_STEPS` ⇒ **同一把尺子**，不搞第二套预算语义 |
| 7 | 建任务时**冻结快照** | 任务行新增 `workflow_id` / `workflow_version` / `workflow_snapshot_json` 三列 |
| 8 | 新权限码 `workflow:manage`，**按包隔离** | 读 = `task:read`；写 = `workflow:manage`（**admin + editor**）；editor 仍**无** `action:approve` |
| 9 | 界面落点 = **编排页第三个页签** | ⭐ **不新增 view id** ⇒ 「可达集合 ≡ VIEWS ≡ EXPECTED_VIEWS」那条红线不动 |
| 10 | 失败与审批语义**完全沿用** | 快照不合法 ⇒ `PLANNING → FAILED`（与自动计划同一套写法）；审批链一字未改 |
| 11 | 任务详情**纳入**步骤清单渲染 | 新增「计划步骤」卡（`data-testid="task-plan-steps"`），自动计划与工作流模式**共用** |
| 12 | 工作流可编辑；**被引用只能停用不能硬删** | `DELETE` 时若 `count_tasks_using_workflow > 0` ⇒ **409** |
| 13 | `goal` 仍必填 | 工作流模式**不豁免** goal（它是任务的语义描述） |
| 14 | 验证范围 | 后端守卫 + 自证红探针 + **一条**浏览器级 e2e |

### (3) 落地清单（后端）

| 文件 | 改了什么 |
|---|---|
| `app/tasks/workflow.py`（新） | 纯函数层：`WorkflowDef` / `validate_workflow` / `plan_from_workflow` / `snapshot_of` / `plan_from_snapshot` / `defn_from_row`。⭐ **不 import repo、不 import LLM**（与 `harness.py` 同族纪律：规则必须能脱离数据库与模型穷举证明） |
| `app/tasks/repo.py` | 新表 `workflows`（`pack_id` 隔离）+ `idx_workflows_pack`；`tasks` 增三列（**幂等补列**，照 `due_at` 先例）；工作流 CRUD + `count_tasks_using_workflow`；⭐ `_conn()` 按**库路径**兜底建表（`_SCHEMA_READY` 集合）——因为 `ensure_schema` 靠端点调用、**不是**启动期 |
| `app/tasks/harness.py` | `Step` **末尾**追加 `instructions: str = ""`（`to_dict`/`from_dict` 带上） |
| `app/tasks/harness_llm.py` | 新增 `_current_step_instructions(ctx)` ⇒ 工作者人类消息加「本步执行说明」段（**只给当前步**，没有则写 `(无)`）；⭐ 三个 system prompt 的**首行特征串一字未动**（假 LLM 靠首行匹配剧本） |
| `app/tasks/harness_run.py` | `_plan()` 分叉 + 新增 `_plan_from_workflow()`；⭐ **状态机零改动**（PENDING → PLANNING → PLANNED 的 CAS 与事件**照旧**） |
| `app/api/workflows.py`（新） | `GET/POST /api/workflows`、`PUT/PATCH/DELETE /api/workflows/{id}`（删除保护 409） |
| `app/api/tasks.py` | `CreateTaskRequest.workflow_id`（可选）+ `_freeze_workflow()`（不存在/跨包 ⇒ **404**、已停用 ⇒ **409**、定义不合法 ⇒ **422**） |
| `app/rbac.py` / `app/api/admin.py` | 新权限码 `workflow:manage` ⇒ **admin + editor**（照既有 admin 权限种子加 `perm_workflow_manage`） |
| `app/main.py` | 注册 `workflows` router |

⭐ 两个**结构取舍**（写在这里，免得后人以为是漏做）：

1. **快照放独立列 `workflow_snapshot_json`，不写 `plan_json`** ⇒ 「计划只在 PLANNING 落库」那条
   不变量**不变**（新任务落库瞬间 `plan_json` 仍是空）。
2. **幂等键不纳入工作流维度** ⇒ 同一 goal + 同一员工 + 同一幂等键 ⇒ 仍是**同一个任务**
   （不会因为选了工作流就变成两个任务）。

### (4) 落地清单（前端）

| 文件 | 改了什么 |
|---|---|
| `src/api/workflows.ts`（新） | 工作流 REST 客户端 |
| `src/stores/workflows.ts`（新） | 列表 / 建 / 改 / 停启用 / 删 |
| `src/planSteps.ts`（新） | ⭐ 计划步骤解析（**单独成模块**，理由见 (5)③）；解析结果**可判别**：`{ok:true,steps:[]}` ≠ `{ok:false,reason}`（"读不出来"与"没有步骤"不许同形） |
| `src/components/pages/WorkflowsPanel.tsx`（新） | 工作流管理页（建 / 改 / 停用 / 删 / 步骤编辑） |
| `src/components/pages/OrchestrationPage.tsx` | 加**第三个页签**「工作流」（**不新增 view id**） |
| `src/components/WorkforceView.tsx` | 建任务弹窗加「工作流（可选）」Select（选中后用默认员工预填）+ 任务详情加「计划步骤」卡 |
| `src/components/EmployeeWorkspace.tsx` | 交办任务弹窗加同一选择 |
| `src/stores/workforce.ts` / `src/api/tasks.ts` | `STEP_STATUS_LABELS`；`createTask` 增 `workflow_id?`；`TaskItem` 增 `workflow_id?/workflow_version?` |
| `src/styles/views/workforce.css` | `workforce-wf-*` / `workforce-plan-*`（**只进样式层**、用 token、无中间 BOM） |
| `src/components/fetchState.ts` | 登记新消费点 `components/pages/WorkflowsPanel.tsx` |

⭐ **同步更新了 `AGENTS.md`**（目录树加 `tasks/workflow.py` 与 `api/workflows.py`；
「架构边界」加一节「⭐ 自定义工作流模式」）⇒ 守卫 `tests/test_slice4_docs_guard.py`
与 `tests/docs/test_docs_match_code.py` 复跑 **34 passed**（AGENTS.md 现 **442 行** ≤ 600 行预算）。

### (5) ⭐ 本轮**撞红并当场修掉**的五处真问题

1. **`test_domain_literal_scan` 红**（领域字面量残留）：
   `app/api/workflows.py` 的 `__main__` 自检里写了真实包名 ⇒ 违反
   「**换一个垂类不改产品代码**」这条硬不变量 ⇒ 改成 `demo_pack`。
2. **`test_render_point_consistency` 红**（渲染点登记）：
   新渲染点 `components/pages/WorkflowsPanel.tsx` 没在 `backend/tests/render_points.py`
   的 `employees` 族登记 ⇒ 补登记（`permission` 族的 `GATE_FILES` 同步加）。
3. ⭐⭐ **前端 9 个测试文件 / 32 条用例连环红**（症状是"组件渲染失败"）：
   根因是 `api/tasks.ts` 被既有测试**整块 `vi.mock`** ⇒ 新导出 `parsePlanSteps`
   **不在 mock 的导出面里** ⇒ 渲染直接炸。
   ⇒ 处置：解析函数**挪到独立模块** `src/planSteps.ts`（与 `degradations.ts` 同款做法）——
   **不是**去改那 9 个既有 mock（那会把 32 条用例的保护面改小）。
4. ⭐⭐ **`test_generator_line_ending_guard` 红**（行尾）：
   追加 `styles/views/workforce.css` 时写进了 **CRLF** ⇒ 该文件是**行锚点目标**,
   CRLF 会让 `^...$` 锚点**静默失配**（症状 = 变异被跳过, 与"锚点写错"完全一样）
   ⇒ **归一化成 LF**（不是去改守卫）。
5. ⭐⭐ **`test_slice4_final_baseline_guard` 红 ×2**（基线产物过期）：
   本轮新增了文件（backend_unit 339→340 / frontend_e2e 49→50 / frontend_unit 124→125）
   ⇒ 终点标尺表过期 ⇒ **跑官方脚本刷新**（`python -m scripts.dev.measure_slice4_final --write`）
   ⇒ **不手改产物**（产物是生成物, 手改会被守卫判红）。

### (5.1) ⭐⭐ 浏览器级整轮暴露的**两处真回归**（都是本轮新功能捅出来的）

| # | 症状（浏览器级整轮 224 passed / 4 failed） | 根因 | 处置 |
|---|---|---|---|
| 1 | `taskflow` + `workforce` ×2 红：「**没有选中 IT 服务台**」 | 本轮给「新建任务」弹窗加的**工作流 Select 排在受理员工 Select 前面** ⇒ 既有浏览器级用例按「弹窗里**第一个** Select」选受理员工 ⇒ **选错了人** | ⭐ **改产品，不改既有断言**：把「受理员工」放回**第一个** Select，新表单项一律排在它**后面**（口径写进代码注释） |
| 2 | `taskActionScope` 红：账本行数「期望 1 行，实际数到 **3** 行」 | 任务详情里新增的「计划步骤」卡标题**重复了任务标题** ⇒ 而任务标题是**用户自己写的**（该用例的标题里就含「动作账本」）⇒ 既有断言 `hasText: '动作账本'` **同时命中两张卡** ⇒ 行数 = 账本 1 行 + 计划 2 行 | ⭐ **改产品，不改既有断言**：「计划步骤」卡标题**不再重复任务标题**（口径：详情区里每张卡的标题都不重复任务标题） |

⚠️ 这两处的教训是同一条：**新增界面元素 ⇒ 既有断言的"定位口径"可能被扩大**。
⇒ 处置原则（本轮定）：**先改产品去满足既有断言**；只有当既有断言本身**与意图不符**
（不是被新元素误伤）时才改断言，且改完必须**收紧而不是放宽**。

### (5.2) ⭐⭐ **视觉采证**抓到的一处真缺陷（断言抓不到的那种）

浏览器级断言只能证明「该出现的出现了」，**证明不了「该够得到的够得到」** ⇒
本轮补拍四张界面图（编排页「工作流」页签 / 工作流编辑弹窗 / 新建任务弹窗 / 任务详情「计划步骤」卡），
逐张读图 ⇒ **抓到一处断言抓不到的真缺陷**：

- **症状**：工作流编辑弹窗在 **1440×900** 视口下、**只填 2 步**时，
  footer 的「取消 / 创建」按钮就**被挤出视口底边**（截图里按钮下沿被切掉）。
- **根因**：antd 的 `Modal` 会**锁住 `body` 滚动** ⇒ 弹窗内容一旦比视口高，
  用户**没有任何办法**滚到 footer ⇒ 「创建」按钮**点不到**。
  而工作流**最多 10 步** ⇒ 10 步时必然中招 ⇒ **这不是"不好看"，是功能不可用**。
- **修法**（按纪律：**样式只进样式层**，不在组件里写模块级样式对象）：
  `styles/views/workforce.css` 加 `.workforce-wf-modal .ant-modal-body { max-height: calc(100vh - 260px); overflow-y: auto; }`
  ⇒ **内容区自己滚**，footer 永远留在视口内；`WorkflowsPanel.tsx` 只加一个 `className`。
- **复拍验证**：同一张图重拍 ⇒ footer「取消 / 创建」**完整可见**。

⭐ 教训：**「渲染出来了」不等于「用得了」**。⇒ 这类 UI 能力，
除了浏览器级断言，**还得有人（或有一条用例）真的看一眼图**。

### (6) 新守卫与自证红探针（纪律：每条新守卫都要能红）

- 新守卫 `backend/tests/tasks/test_workflow_guard.py`：**37 条**
  （定义校验 9 条 / 快照 3 条 / **初始化器零调用 + 状态机不变** 3 条 /
  API 权限与按包隔离 16 条 / 执行说明落到工作者 3 条 / 渲染点登记 1 条）。
- 自证红探针 `backend/scripts/dev/probe_workflow_red.py`：**9/9 变异全部变红**
  （**隔离副本模式** ⇒ 工作树一个字节没动）。

### (7) 本轮实测（本机，2026-12-09，全部实跑）

| 检查 | 结果 |
|---|---|
| 后端全量（`make test-safe` 分 4 片）—— ⚠️ **这是「实施轮」的测量**（工作区状态比 (7.1.1) **早**：那时还没修第 3 处回归、也没刷新产物） | ✅ **3580 passed / 5 skipped / 0 failed**：core **3227** / 5 skipped（30:09，**整段重跑**）+ evaluation **134** + learn12 **51** + learn345 **168** |
| ⚠️ 上面这四个数字的**时间口径**（不许含糊） | core 3227 是**在两处产品修复之后**整段重跑的（30:09，**0 failed**）；evaluation / learn12 / learn345 三片跑在**更早**的工作区状态上 ⇒ 但那之后本轮的改动**只碰前端组件与文档**（`WorkforceView` / `WorkflowsPanel` / `workforce.css` / `AGENTS.md` / 台账），**不触及**这三片覆盖的代码路径；**受影响的守卫已逐次复跑**：终测基线 + 行尾 **19 passed**（每次改前端后都跑）、文档一致性 **34 passed**（改完 `AGENTS.md` 后跑）、交付态定向守卫 **120 passed** |
| 后端新守卫 `tests/tasks/test_workflow_guard.py` | ✅ **37 passed**（并入上面那 3227 条） |
| 自证红探针 `probe_workflow_red.py` | ✅ **9/9 变异全部变红**（隔离副本模式，工作树零改动） |
| `ruff check app/ tests/ scripts/dev/probe_workflow_red.py` | ✅ **All checks passed** |
| 前端 `npx vitest run` | ✅ **122 文件 / 1080 用例全绿**（修完两处回归后**复跑**过） |
| 前端 `npx tsc --noEmit` | ✅ **零错** |
| 浏览器级整轮 ①（默认端口 13100/18999） | ⚠️ **中止作废**：跑到第 30 条时 **Vite 前端进程中途消失**（后端活着、节点事件日志无崩溃记录）⇒ 后续全红在 `page.goto` ⇒ **一条断言都没跑到** ⇒ 不作结论（详见 (8)①） |
| 浏览器级整轮 ②（13101/19001，**跑完**） | ⚠️ **224 passed / 4 failed / 4 skipped（16.1 min）** ⇒ 4 条红**全是本轮新功能引入的回归** ⇒ 定位并改产品（见 (5.1)） |
| 浏览器级整轮 ③（13102/19002，**改完那两处回归后**） | ✅ **228 passed / 4 skipped / 0 failed（15.4 min）** |
| 浏览器级整轮 ④（13105/19005） | ⚠️ **中止作废**：我**取消**了同端口上的上一轮 ⇒ 它的清场把**新一轮**的 vite 杀了 ⇒ 从第 20 条起全红在 `page.goto` ⇒ **自己的清场打自己的新一轮**（详见 (8)③） |
| 浏览器级整轮 ⑤（13106/19006，**= 交付态**：含「弹窗高度」修复） | ✅ **228 passed / 4 skipped / 0 failed（14.3 min）** —— **最终交付的代码**上整轮全绿（含新增 `e2e/workflow.spec.ts` 与原先红的 4 条） |
| ⭐⭐ **收尾复跑（2026-12-09 收尾轮）：浏览器级改「分片跑」** | ✅ **232 条全部跑完 = 228 passed / 4 skipped / 0 failed**（4 片，**每片一组 spec + 一对全新隔离端口**）⇒ 条数与 `playwright test --list` 的 **232 tests in 43 files** **逐片对得上** ⇒ 详见 (7.1) |
| `e2e/workflow.spec.ts` 单条 | ✅ **1 passed（31.5s）** —— 真实浏览器里「编工作流 → 用它建任务 → 任务跑到 DONE → 详情亮出计划步骤卡」，核心断言是「**`plan_json` 的步骤标题 = 用户写的那句**」⇒ 证明计划**不是模型现编的**（初始化器确实被跳过） |
| 终测基线产物 | ✅ 跑 `python -m scripts.dev.measure_slice4_final --write` **刷新三次**（每改一次前端 ⇒ 行数变 ⇒ 再刷一次）⇒ **不手改产物** |
| 行尾 | ✅ `styles/views/workforce.css` CRLF → **LF**（它是**行锚点目标** ⇒ CRLF 会让锚点静默失配） |
| **视觉采证**（临时用例 + 逐张读图） | ✅ 拍四张图（工作流页签 / 编辑弹窗 / 新建任务弹窗 / 任务详情「计划步骤」卡）⇒ 中文标签**无截断**、**无重叠**；「计划步骤」卡实测显示 **步骤 / 验收标准 / 执行说明 / 状态(通过) / 结果** 五列（⭐ 收尾轮把最后两列改成 **执行情况 / 小结**，理由见 (7.1.4)；⭐⭐ 收尾轮**重拍**了四张图并**验了 10 步弹窗的 footer 可达** —— 见 (7.1.6)）；「新建任务」弹窗实测 **受理员工在第一个、工作流在第二个** ⇒ 修完弹窗高度后**复拍确认 footer 可达**。⚠️ 图落在 `evidence/workflow-0*.png` —— 按仓库约定 **PNG 不进版本库**（`.gitignore` 的 `evidence/`），采证用的临时用例（`_` 前缀）**拍完已删** |

⚠️ **4 条 skip 是环境事实，不是产品缺陷**（与上一轮同因）：`chat` 2 条（需向量检索）、
`entryOutcome` 1 条（导入流水线到不了 ok/partial ⇒ 没有一份可预览的文档）、
`uxv6Evidence` 1 条（需 `EVIDENCE_DIR`）—— 根因是本机空闲内存 ~4–5GB < `MODELS_RAM_BUDGET_MB=6000`
⇒ 隔离后端**不挂模型目录** ⇒ 检索降级。

### (7.1) ⭐⭐ 收尾轮（2026-12-09）：浏览器级**整轮改「分片跑」** + 后端四片**同一交付态**重跑

⚠️ **这一节记的是「怎么把证据坐实」，不是「又跑了一遍」。**

#### (7.1.1) 后端：四片**全部在同一交付态**上重跑（此前只有 core 是交付态）

| 片 | 命令 | 结果 |
|---|---|---|
| core | `pytest tests/ --ignore=tests/learn_l1..l5 --ignore=tests/evaluation -q -p no:cacheprovider` | ✅ **3227 passed / 5 skipped / 0 failed**（21:43，**整段重跑**） |
| evaluation | `pytest tests/evaluation -q` | ✅ **134 passed**（57s） |
| learn12 | `pytest tests/learn_l1 tests/learn_l2 -q` | ✅ **51 passed**（8s） |
| learn345 | `pytest tests/learn_l3 tests/learn_l4 tests/learn_l5 -q` | ✅ **168 passed**（24s） |
| **合计** | 四片**同一交付态**（33 个改动文件全部在位） | ✅ **3580 passed / 5 skipped / 0 failed**（收集数 **3585** = `docs/test-counts.json` 的 `backend_total`） |

⇒ 与生成产物 `docs/test-counts.json`（**backend_total = 3585**）**完全吻合** ⇒
「3585 条」这个数字**不是手写的、也不是上一轮的陈旧值**。
⇒ 同一轮里还跑了：`ruff check app/ tests/ scripts/dev/probe_workflow_red.py` ⇒ **All checks passed**；
`scripts/dev/probe_workflow_red.py` ⇒ **9/9 变异全部变红**（隔离副本模式，工作树零改动）。

#### (7.1.2) ⭐⭐ 浏览器级：**整轮跑不完 ⇒ 改「分片跑」**（本轮最值钱的工艺沉淀）

**症状（本轮实测撞了两次）**：在**整轮 232 条**上跑时，**Vite 前端进程会在中途静默消失** ⇒
后续用例全红在 `page.goto` 的 `ERR_CONNECTION_REFUSED` ⇒
**一整轮（14+ min）全部作废**，什么都证明不了。

⭐ **本轮把「为什么会死」查清楚了**（不是猜）：

| 排查项 | 结果 |
|---|---|
| vite 自己的 stderr（Playwright 把 webServer 输出接到测试输出上） | **只有启动那几行**，死后**一个字都没有** ⇒ 不是 vite 自己报错退出 |
| Windows 事件日志 `Application`（Id 1000 = 应用崩溃） | **无 node 相关记录** ⇒ 不是原生崩溃 |
| Windows 事件日志 `System`（Id 2004 = 资源耗尽） | **无记录** ⇒ 不是内存/commit 耗尽 |
| 进程树快照 | vite 进程**直接没了**，不是僵死；后端 python **一直活着** |
| 端口看门狗（自写，2 秒一探，双地址族） | 第一版**只探 127.0.0.1 ⇒ 永远探不到**（vite 绑 `localhost` ⇒ Windows 解析成 IPv6 `::1`，见 `playwright.config.ts` 里那条注释）⇒ **判据失明**；改成**双栈都探**后才看得出时间线 |

⇒ **结论**：这是**环境级 flake**（本机同时有另一会话在跑 pytest/dev 服务、内存只有 ~4GB 空闲），
**不是产品缺陷**，也**不是**本轮新功能捅出来的回归。

⭐⭐ **处置（本轮定：以后浏览器级一律分片跑）**：

- **每片 = 一组 spec（11 个）+ 一对全新隔离端口** ⇒ vite 中途死一次**只作废一片**（~4 min），
  其余片的结果**仍然有效** ⇒ 逐片留痕 + 逐片汇总。
- **端口每片都换**（13120/19020 → 13121/19021 → 13122/19022 → 13123/19023）：
  上一片的 Playwright teardown 会去清**自己的**端口 ⇒ 下一片若复用同一端口会被**自己的清场打死**
  （台账 (8)③ 踩过）。
- 分片跑还有个**附带好处**：单片失败可以**单跑那一条**来分诊（见下表第 1 片的红）。

**本轮分片实测（**最终交付态**代码，端口逐片换新）**：

| 片 | spec 数 | 用例数 | 端口 | 结果 |
|---|---|---|---|---|
| 0 | 11 | 52 | 13120/19020 | ✅ **50 passed / 2 skipped / 0 failed**（4.0 min） |
| 1 | 11 | 76 | 13121/19021 | ✅ **75 passed / 1 skipped / 0 failed**（5.7 min） |
| 2 | 11 | 79 | 13122/19022 | ✅ **79 passed / 0 failed**（3.8 min） |
| 3 | 10 | 25 | 13123/19023 | ✅ **24 passed / 1 skipped / 0 failed**（1.9 min） |
| **合计** | **43**（= `frontend/e2e/*.spec.ts` 全集） | **232** | — | ✅ **228 passed / 4 skipped / 0 failed** |

⇒ **232 = `playwright test --list` 的权威条数**（`Total: 232 tests in 43 files`）⇒
**没有漏跑、没有多跑**；4 条 skip 全部是**环境事实**（`chat` 2 条需向量检索、
`entryOutcome` 1 条导入流水线到不了 ok/partial、`uxv6Evidence` 1 条需 `EVIDENCE_DIR`）。

⚠️⭐ **本轮还踩到一个「分片跑本身也会算错」的坑**（值得单独记，因为它让汇总数字**虚高**）：
Playwright 的**命令行文件参数是子串匹配**，不是路径匹配 ⇒
片 3 里传 `views.spec.ts` ⇒ **顺带把 `fetchStateViews.spec.ts` 也跑了**（10 条）
⇒ 四片汇总 = 52+76+79+**35** = **242**（比真实的 232 **多 10**）。
⇒ 是靠**逐片 `--list` 交叉核对**（「我给这一片几个文件」vs「Playwright 说这一片几个文件」）
才发现的 —— 片 3 明明只给了 10 个文件，Playwright 却报「11 files」。
⇒ **处置**：分片参数**必须写成 `e2e/<名字>`（带路径）**，不能只给文件名；
**并且每片的 `--list` 条数必须与「全量 `--list`」对得上** ⇒ 否则汇总数字不可信。
⚠️ 这条正好是本项目的老教训「**汇总必须与静态清点逐片对照**」在浏览器级的翻版 ——
**跑出来的数字必须能被另一条独立口径（`--list`）复核**。

#### (7.1.3) ⭐ 本轮新增的三条纪律（都是从上面的坑里长出来的）

1. ⭐⭐ **「分片跑 + 每片换端口」是浏览器级的默认姿势**（不是临场变通）：
   一轮 14 min 的**整跑**在资源紧张的机器上**没有稳定性** ⇒ 单次作废的代价（14 min）远大于
   分片的代价（一次 4 min + 一次单跑分诊）。
2. ⭐ **端口探针必须探两个地址族**：`127.0.0.1` **与** `::1`。
   只探 v4 ⇒ 在 Windows 上（vite 绑 `localhost` ⇒ `::1`）**永远探不到** ⇒
   看门狗**失明却看起来在跑** ⇒ 比没有看门狗更坏（它会让你以为「端口一直活着」）。
3. ⭐⭐ **分片的文件参数要带路径（`e2e/x.spec.ts`），且逐片条数要用 `--list` 复核**：
   Playwright 的文件参数是**子串匹配** ⇒ 只给文件名会**顺带跑掉别的 spec**
   ⇒ 汇总条数**虚高** ⇒ 结论看起来更漂亮、实际是假的。
   ⇒ **每片的 `--list` 条数之和必须等于全量 `--list` 的条数**，否则这轮汇总不算数。

#### (7.1.4) ⭐⭐ 第 3 片抓到并**当场修掉**的**第三处真回归**（同族：新增界面元素 ⇒ 既有定位口径被扩大）

| # | 症状 | 根因 | 处置 |
|---|---|---|---|
| 3 | `workforce.spec.ts` › 「任务台渲染出表头与新建入口」红：`getByRole('columnheader', {name:'状态'})` **strict mode violation**（resolved to **2** elements：任务列表的「状态」+ 「计划步骤」卡的「状态」） | 本轮新增的「计划步骤」卡里有一列也叫**「状态」** ⇒ 与任务台列表那一列**同屏重名** ⇒ ① 用户分不清是任务的状态还是步骤的状态；② 既有浏览器级用例按「表头叫状态」定位 ⇒ **命中两张表** | ⭐ **改产品，不改既有断言**：把「计划步骤」卡的列名改成 **「执行情况」**（步骤的执行情况）+ 把它的「结果」列改成 **「小结」**（步骤的小结；下面「动作账本」表也有一列叫「结果」） |

⚠️⚠️ 这里有个**容易想错的技术点**（差点让我改错）：Playwright 的
`getByRole(..., { name })` **默认是子串匹配**（不是全等）⇒
**「步骤状态」照样会被 `name:'状态'` 命中** ⇒ 改列名时**不能**只加前缀，
必须选一个**不含「状态」二字**的词（这才有「执行情况」）。
⇒ 同一条纪律的完整表述：**详情区里每张卡的标题、以及每张表的列名，都不许与同屏别处重名**
（这是本轮「卡标题重复任务标题」「列名重复状态列」两条撞红**合并**出来的口径）。

#### (7.1.5) ⭐ 修完第 3 处回归后的**复跑留痕**（不许只说「修好了」）

| 复跑 | 范围 | 端口 | 结果 |
|---|---|---|---|
| 前端 `npx tsc --noEmit` | — | — | ✅ **零错** |
| 前端 `npx vitest run` | 122 文件 | — | ✅ **1080 passed / 0 failed**（146.9s） |
| 浏览器级定向复跑 | `workforce` + `workflow` + `taskActionScope` + `taskflow` + `taskDegraded` | 13125/19025 | ✅ **9 passed / 0 failed**（1.3 min）⇒ **原先红的 `workforce` 那条即绿** |
| 浏览器级**四片重跑**（最终交付态） | 43 个 spec 全集 | 逐片换端口 | ✅ **228 passed / 4 skipped / 0 failed**（见 (7.1.2)） |
| 生成产物刷新 | `readme_test_counts --write` + `measure_slice4_final --write` | — | ✅ 刷新后 `backend_total=3585` / `frontend_static=1159`；基线表 `后端单测 340 文件 / 80168 行 / 3585 用例`、`前端单测 125 文件 / 25495 行（静态 1159 条）`、`前端 E2E 50 文件 / 13223 行` |
| 文档/基线守卫复跑 | 基线 + README + 文档一致性 + 行尾 + 领域字面量 + 渲染点 + 工作流守卫 | — | ✅ **127 passed / 0 failed**；扫前端源码的守卫另 **106 passed / 0 failed** |

#### (7.1.6) ⭐ **视觉采证重拍**（⭐ 因为改了列名 ⇒ 旧图作废，必须重拍；顺手把 10 步弹窗验了）

⚠️ **本轮改了「计划步骤」卡的列名**（「状态」→「执行情况」、「结果」→「小结」）⇒
上一轮拍的图**作废**（图上还是旧列名）⇒ **必须重拍**，否则证据与交付物对不上。

**本轮重拍的四张图（`evidence/wf-0*.png`，按 `.gitignore` 的 `evidence/` 不进版本库）+ 逐张读图结论**：

| 图 | 读图结论 |
|---|---|
| `wf-01-panel.png` | 编排页「工作流」页签：说明行「自己编步骤清单 · 建任务时选中它就直接按步骤跑（不再由模型现场编计划）」+「新建工作流」按钮 + 表格列（名称 / 步骤 / 默认员工 / 版本 / 状态 / 操作）+ **空态文案明确**（「还没有工作流 —— 建一个步骤清单，建任务时就能直接用。」）⇒ 中文**无截断、无重叠** |
| `wf-02-editor-10steps.png` | ⭐ **10 步（上限）时的编辑弹窗**：footer 的 **「取消 / 创建」完整可见且在视口内**（断言额外查了按钮的**布局盒**下沿 ≤ 视口高度 ⇒ 「可见但够不着」也不可能）；「加一步」按钮在 10 步时**已禁用**（灰）⇒ 上限真的生效；内容区**自己滚**（滚到第 9/10 步），没有把 footer 顶出视口 |
| `wf-03-create-task.png` | 「新建任务」弹窗：**受理员工在第一个**（已选中「HR 助理 — 人事行政专员」）、工作流在第二个 ⇒ 既有浏览器级用例按「弹窗里第一个 Select」选人**选得对**；弹窗底部「取消 / 确定」可见 |
| `wf-04-plan-card.png` | 任务详情「计划步骤」卡：表头实测 **`# / 步骤 / 验收标准 / 执行说明 / 执行情况 / 小结`** ⇒ **不再有「状态」** ⇒ 与上方任务列表的「状态」列**不再重名**（就是 (7.1.4) 那条修复的实物证据）；每行显示「通过」+ 小结 |

⚠️ **采证方法（沿用上一轮，且本轮又验证了一次）**：写一个 `_` 前缀的**临时** Playwright 用例
（`frontend/e2e/_capture.spec.ts`，被 `.gitignore` 的 `frontend/e2e/_*.spec.ts` 忽略）
⇒ 跑完**立刻删**（`rm` 走可恢复删除 ⇒ 进回收站，不留在工作区）
⇒ **删完再核对**：`frontend/e2e` 的文件/行数仍是 **50 / 13223**（与基线产物**逐字一致**）
⇒ 且 `glob frontend/e2e/_*` **无匹配** ⇒ 不会混进下一轮整轮。
⭐ 顺带把 10 步的可达性**变成了一条断言**（不是只靠肉眼看图）：
「创建」按钮 `toBeVisible` + `boundingBox()` 的下沿 ≤ 视口高度 + 上沿 ≥ 0。

### (8) ⭐ 本轮的环境插曲（**写下来免得下一个人再踩**）

1. **浏览器级第一轮整轮作废**：跑到第 30 条时 **Vite 前端进程中途消失**
   （后端一直活着、节点事件日志里**没有** node 崩溃记录）⇒ 后续用例全部红在
   `page.goto` 的 `ERR_CONNECTION_REFUSED` ⇒ 症状像"整轮环境坏了"，其实**一条断言都没跑到**。
   ⇒ 处置：**换隔离端口复跑**（`E2E_FRONTEND_PORT=13102` / `E2E_BACKEND_PORT=19002`）——
   本机同时有**另一会话**在跑 e2e 与 dev 服务（端口 18000 / 3100 在别人手里），
   默认端口 13100/18999 **会互相清场** ⇒ 复跑后**整轮 228 passed / 0 failed**。
   ⚠️ 这与 AGENTS.md 记的 4-15 那条「壳放弃启动 ⇒ 整轮没有前端」**同族但不同因**：
   那次是**清场逻辑**把 TIME_WAIT 当占用者，这次是**前端进程自己没了**。
2. **后端全量在本机异常慢**：单进程全量曾 >40 分钟无输出 ⇒ 必须走
   `make test-safe` 的 **4 片**（照 `run_tests_safe.ps1` 的目录切分），
   且**别与浏览器级整轮同时跑**（16 核机器上两边一起跑，本轮实测慢到 30 分钟/片）。
3. ⭐⭐ **「取消一轮后立刻在**同一端口**上起新一轮」会把自己的下一轮打死**（本轮又踩了一次）：
   取消 ⇒ Playwright 的 teardown 去清端口 ⇒ 而新一轮的 vite 已经在**同一端口**上起来了
   ⇒ 清场把**新**的 vite 杀了 ⇒ 从第 20 条起全红在 `page.goto` 的 `ERR_CONNECTION_REFUSED`
   ⇒ **整轮作废**（看着像"环境不稳"，真因是**自己的清场打自己的新一轮**）。
   ⇒ 处置：**取消后先等清场落定（等 30~45s、确认端口无监听），再换一组全新端口起新一轮**。
   ⇒ 与 (8)① 那次（另一会话占用默认端口）是**两个不同的因**，都记在这里免得下一个人混为一谈。

### (9) ⛔ 本轮**没做**什么（边界写在前面，别让人误读）

- **不做** DAG / 分支 / 失败跳过 / 步骤级人工确认点（定案即排除）。
- **不做**「对话里派工作流」；**不做** webhook 带工作流；**不做**包内置工作流模板。
- **不做**步骤级工具白名单、参数占位符。
- 工作流的**审批语义完全沿用**既有链路（没有新的审批形态）。
- 计划的 canonical 文件（`artifacts/plan.md`）在运行时会话目录里，**本轮不可写**
  （属运行时自有状态）⇒ **实施记录写在本台账 §2.51**。
- ⛔ **向量路同构的评测复跑**仍未做（与 §2.49(6) 同因，不变）。

#### (9.1) ⭐⭐ 收尾轮**自查出来的两处「没做/没验」**（写出来，别让人误以为已经做完）

1. ⛔ **员工工作台（`EmployeeWorkspace.tsx`）的任务详情里**没有「计划步骤」卡** ——
   **这不是我擅自缩窄，而是照 canonical plan 的原文**：
   plan §3.5 前端清单里写的是「**`WorkforceView.tsx` 新建任务 Modal**：加「工作流（可选）」Select …；
   **`EmployeeWorkspace.tsx` 的「交办任务」Modal 同样加**（保持两个入口口径一致）」
   ⇒ 计划**只点名了 EmployeeWorkspace 的「交办任务」弹窗**（那个**确实做了**），
   而「任务详情新增『计划步骤』Card」那条**没点名第二个界面** ⇒ 按计划原文做一处。
   ⚠️ 但这**确实是一个待定的产品点**：员工侧的任务详情（`TaskBoard`）只画「动作账本 + 状态流转」，
   **不画步骤清单** ⇒ 员工**执行**时其实**拿得到**执行说明（走工作者提示词那条路，见 (9.3)），
   只是**界面没画**给他看。
   ⇒ **要不要给员工侧也画一份「计划步骤」卡，是下一个该问用户的决策**，不是本轮该偷偷扩的。
2. ⛔ **真模型链路没跑过**：本轮全部浏览器级证据都是**假 LLM**（图上小结写着「(离线档) 本步已完成」）
   ⇒ 「执行说明真的进了工作者提示词」由**后端守卫**（`test_workflow_guard.py` 的
   `TestWorkerPrompt::test_current_step_instructions_reach_the_worker`）**证明**，
   **不是**由一次真模型跑证明 ⇒ **别把它说成「真模型也验过了」**。

#### (9.2) ⭐ 收尾轮**证据口径**的三个诚实声明（避免把话说满）

| 项 | 声明 |
|---|---|
| 后端 3580 条 | ✅ 四片**全部在交付态**上重跑（core 3227 + evaluation 134 + learn12 51 + learn345 168），**0 failed**；收集数 3585 与 `docs/test-counts.json` 的 `backend_total` **逐字吻合** |
| 浏览器级 232 条 | ✅ **四片分跑**（每片独立隔离端口）= **228 passed / 4 skipped / 0 failed**；**4 条 skip 全是环境事实**；条数与 `playwright test --list` 的 **232 tests in 43 files** **逐片对得上** ⇒ 没漏跑、没多跑 |
| ⚠️ 片 3 的绿是**复跑**拿到的 | 片 3 第一次跑时 **Vite 前端进程中途消失**（3 条红全是 `ECONNREFUSED` 的**后果**，不是断言红）⇒ **重跑**才拿到 24 passed / 1 skipped ⇒ 如实记作「**绿（复跑）**」，不是「一次就绿」 |
| ⚠️ 列名那次修复**没有重跑后端全量** | 列名改的是**前端**（`WorkforceView.tsx` 两处 `title`）⇒ 后端代码**一字未动**；受影响的只有**扫前端源码**的那些守卫 ⇒ 复跑了它们（**106 + 127 passed**），**没有**为此重跑后端 3585 条 |

#### (9.3) ⭐ 「执行说明到达工作者」这条链路的**证据在哪**（别把它说成「真模型验过」）

```
Step.instructions
   └─ app/tasks/workflow.py: plan_from_snapshot / plan_from_workflow  （快照里带 instructions）
        └─ app/tasks/harness_run.py: _plan_from_workflow  ⇒ set_plan（**零 initializer 调用**）
             └─ app/tasks/harness_llm.py: _current_step_instructions(ctx)
                  └─ 工作者人类消息加「本步执行说明」段（**只给当前步**，没有则写 `(无)`）
```

- ✅ **有守卫**：`tests/tasks/test_workflow_guard.py` 的
  `TestWorkerPrompt::test_current_step_instructions_reach_the_worker`
  （断言提示词文本里**真的含**那句执行说明）+ `test_missing_instructions_render_as_none`。
- ⛔ **没有真模型跑**：本轮浏览器级证据**全部是假 LLM** ⇒
  「真模型下工作者也照着执行说明做」**未被证明**（需要一次真模型档）。
- ⛔ **浏览器级只证明了「步骤标题 = 用户写的那句」** ⇒ 那证明的是
  **计划不是模型现编的**（初始化器被跳过），**不是**「模型读懂了执行说明」。

### (10) ⭐⭐ 交付前的**独立复核轮**（复核提了两条缺口 ⇒ 逐条查清 + 全部复跑）

复核意见两条：
1. ⛔ **「交付态下后端有 2 条守卫是红的，『3580 passed / 0 failed』不成立」** ——
   触发点是终测标尺产物 `docs/baseline/slice4-final-baseline.json` 里写着
   `frontend_e2e.files=51 / lines=13354`，而实测是 **50 / 13223**
   （多出的 1 个文件 = 采证用的临时 `_` 前缀截图用例，131 行）。
2. ⛔ **「浏览器级整轮 228 passed / 4 skipped / 0 failed 未获独立复现」**。

#### (10.1) 第 1 条：**在交付态已不成立**（事实澄清 + 全量复跑）

- **实测（当前交付态）**：`pytest tests/test_slice4_final_baseline_guard.py` ⇒ **14 passed / 0 failed**；
  产物里的 `frontend_e2e` = **50 / 13223**，与 `measure_slice4_final --check` 的实测**逐字一致**
  （`--check` 报「✅ 终点标尺表与实测一致」）。
  ⇒ 复核意见所引的 **51 / 13354** 在当前交付态**未复现**（那一组数字对应的是
  **采证临时文件尚未删除**时的状态：51 = 50 + 1 个临时截图 spec，13354 − 13223 = 131 行正好是它）。
- ⚠️ 但复核意见**指出的机制是真的**：产物一旦在临时文件还在的时候刷新，就会把它算进去
  ⇒ **刷新生成产物必须排在「删临时文件」之后**（本轮把这条顺序写成硬规则，见 (7.1.6)）。
- **后端全量四片重跑**（同一交付态，逐片 exit=0）：

  | 片 | 范围 | 结果 |
  |---|---|---|
  | core | `tests/` 去掉 learn/evaluation | ✅ **3227 passed / 5 skipped / 0 failed**（938s） |
  | evaluation | `tests/evaluation` | ✅ **134 passed / 0 failed** |
  | learn12 | `tests/learn_l1` `tests/learn_l2` | ✅ **51 passed / 0 failed** |
  | learn345 | `tests/learn_l3` `tests/learn_l4` `tests/learn_l5` | ✅ **168 passed / 0 failed** |
  | **合计** | — | ✅ **3580 passed / 5 skipped / 0 failed**（收集 3585，与 `docs/test-counts.json` 的 `backend_total` 吻合） |

#### (10.2) 第 2 条：**整轮确实不可靠 ⇒ 分片复跑复现了 228 / 4 / 0**

- ⛔ **整轮**（全新隔离端口 13130/19030，232 条一次跑完）：
  **25 passed / 203 failed / 3 skipped / 1 did not run**。
  ⚠️ 逐条归因（对日志做了错误类型统计，**不靠「看起来像」**）：
  - `page.goto: net::ERR_CONNECTION_REFUSED at http://localhost:13130/` = **166 条**
    ⇒ **Vite 前端进程在第 25 条左右静默消失**（后端一直活着）⇒ 与 (8)① **同因**；
  - `Error: worker process exited unexpectedly (code=3221226505, signal=null)`
    = **1 条** ⇒ 0xC0000409（原生栈溢出崩溃）⇒ 与 §2.51(4-15) 记的那次**同一个退出码**，
    **不是断言失败**；
  - **真正的断言不匹配（`expect(received)`）= 0 条**，`Timeout … exceeded` = 0 条
    ⇒ **没有任何一条红在「产品行为不对」** ⇒ 这轮是**环境整轮作废**，不是产品缺陷。
  ⇒ 由此得到一条硬口径：**「单会话长跑（一个 vite 撑 ≈25 min）」在本机不可复现**，
  浏览器级的证据**只能**由分片提供。
- ✅ **分片第二轮**（全新端口 13140-13143 / 19040-19043；每片一组 spec + 一对新端口；逐片 exit=0）：

  | 片 | spec 数 | 端口 | 结果 |
  |---|---|---|---|
  | 0 | 11 | 13140/19040 | ✅ 50 passed / 2 skipped（52 条） |
  | 1 | 11 | 13141/19041 | ✅ 75 passed / 1 skipped（76 条） |
  | 2 | 11 | 13142/19042 | ✅ 79 passed / 0 skipped（79 条） |
  | 3 | 10 | 13143/19043 | ✅ 24 passed / 1 skipped（25 条） |
  | **合计** | **43** | — | ✅ **228 passed / 4 skipped / 0 failed = 232** |

  ⇒ **逐片 `--list` 交叉核对**：52 + 76 + 79 + 25 = **232**（与全量 `--list` 的 232 **逐片对得上**）
  ⇒ 与上一轮（(7.1)）**同数字复现**；4 条 skip 仍是那 4 个**环境事实**（chat 2 / entryOutcome 1 / uxv6Evidence 1）。

#### (10.3) 本轮又踩的一个坑：**脚本化跑测试时 `$args` 把位置参数吞了**

- 第一次重跑写成 `function Run-Slice($name, $args)` ⇒ **`$args` 是 PowerShell 的自动变量**
  （未绑定实参的集合）⇒ 位置参数（`tests/` 与 `--ignore=...`）被吞掉 ⇒ pytest **回落默认收集**：
  `backend/tests` 全量 **3585** + `backend/tests_e2e` **75** = **3660**。
- 症状：**9 failed**（`test_real_llm_smoke` / `test_e2e_fullstack` / `test_e2e_task_lifecycle`），
  报错 `LLMCircuitOpen: LLM 熔断打开: 连续失败 8 次` ⇒ **本机没有真模型 key** ⇒ 环境事实。
  ⚠️ 这 9 条**不在 3585 口径内**（它们在 `backend/tests_e2e/`）⇒ **不是交付态的回归**。
- ⇒ 纪律：**脚本化跑测试必须回读「收集数」**并与口径（`docs/test-counts.json` 的 `backend_total`）对齐，
  否则会把「多收集了别的目录」误读成「回归」；参数名**不许**叫 `$args`（改叫 `$sliceArgs`）。

#### (10.4) 本轮顺手查清的两件**既有**事实（别误记成新缺陷）

1. ⚠️ **`AGENTS.md` 已超过运行时注入预算**：文件 **58060 字节**（HEAD 时 56545）
   ⇒ 运行时按 32768 字节截断 ⇒ **后半段内容在别的会话里读不到**。
   这是**既有情况**（本轮净增 1515 字节）⇒ 要治得**单开一次「文档瘦身」**，别混进功能轮。
2. ⚠️ **`backend/tests_e2e/` 不在 `backend_total` 口径里**（那是 E2E，不是单测）
   ⇒ 跑「后端全量」时**必须显式给路径**，否则会把 E2E 一起收进来。

### (11) ⭐⭐ 用户拍板的两件事：**员工侧也画计划步骤卡** + **AGENTS.md 瘦身**

#### (11.1) ⭐ 员工侧任务详情也画「计划步骤」卡（原先只有任务台有）

- **做法：抽成共享组件**，不是复制第二份：
  - 新增 `frontend/src/components/PlanStepsCard.tsx`（**唯一**的实现）
  - 新增 `frontend/src/styles/plan-steps.css`（**共享组件的样式**住 `styles/` 顶层，与 `office.css` 同款；
    ⛔ 不进 `styles/views/*` —— 那是**按页面**分的，两个视图都在用 ⇒ 不属于任何一个页面）
  - `WorkforceView.tsx`（任务台）与 `EmployeeWorkspace.tsx`（员工工作台）**都消费它**
  - `styles/views/workforce.css` 里原来的 `.workforce-plan-card` / `.workforce-plan-empty` **删掉**
    （同名类住两个文件 = 两处真相源 ⇒ `cssFileSemantics` 守卫会红）
- ⭐ **为什么必须共享（纪律）**：「详情区里每张卡的列名不许与同屏别处重名」是**界面级**纪律 ——
  员工工作台的任务表有一列叫「状态」、动作账本有一列叫「结果」⇒ 卡里那两列必须叫
  **「执行情况」/「小结」**；两处各写一份 ⇒ 迟早长出两套列名 ⇒ 同屏两个「状态」表头 ⇒
  既有浏览器级用例 `getByRole('columnheader', {name:'状态'})` strict mode 报
  「resolved to 2 elements」（本轮 4-17 那处回归的同族）。
- ⚠️ **员工侧新增的界面级事实**（已写进单测）：列名按**字面量**钉住
  （`['#','步骤','验收标准','执行说明','执行情况','小结']`），且断言**不含「状态」二字** ——
  将来谁把列名改回「状态」，当场红。
- **数据来源不变**：计划步骤随**任务行**到达（`plan_json` 在任务对象里）⇒ **没有独立接口**
  ⇒ 「没有步骤」= **真的没有** ⇒ 不走 `fetchPhase` ⇒ 在 `fetchState.ts` 的
  `FETCH_STATE_EXEMPT_EMPTY_FILES` 里**登记豁免 + 写清理由**（否则反向守卫红）。
  ⚠️ 但「计划字段坏了」单独渲染「计划读不出来」⇒ 故障不会被说成「没有」。
- **窄屏**：新样式文件必须覆盖 **768 / 480** 两档（全站刻度纪律，`breakpoints.test.ts` 守着）
  ⇒ 6 列的步骤表在窄屏下**横向滚**，而不是把列挤扁。
- **证据**：
  - 前端单测 `frontend/tests/workflowMode.test.ts` **+4 条**（坏字段 / 空计划 / 列名字面量 / 步骤内容）
  - 浏览器级 `frontend/e2e/workflow.spec.ts` **+1 条**（员工工作台的任务详情里看得见用户写的那一步）
    —— 前半段（建工作流 → 建任务 → 跑它）抽成 helper，两条用例**同一条链路、两个界面**
  - 浏览器级定向复跑（workflow + workforce + taskActionScope + taskflow + taskDegraded，端口 13150/19050）：
    ✅ **10 passed / 0 failed**
  - 前端全量：**122 文件 / 1084 用例全绿**（原 1080 ⇒ +4）

#### (11.2) ⭐ `AGENTS.md` 瘦身：**58424 → 29374 字节**（越过运行时注入预算）

- ⭐ **问题**：文件比运行时注入预算（**32768 字节 UTF-8**）大 ⇒ 系统提示里它**被截断**
  ⇒ **后半段内容在别的会话里读不到**（接手指南读不全 = 最贵的腐烂）。
- **做法**：把**叙述性历史**（切片 1–4 的逐条经过、每轮踩坑的细节）**换成指针** ——
  细节本来就在 `docs/baseline/slice1-implementation-status.md`（台账）与 `docs/architecture.md` 里；
  `AGENTS.md` 只留**现状 + 不变量 + 命令 + 地图**。
  | 项 | 改前 | 改后 |
  |---|---|---|
  | 字节 | 58424 | **30453**（预算 32768 ⇒ **首次整体可注入**；含后续补的三条「排查线索」⇒ +2029 字节，仍在预算内） |
  | 行数 | 442 | 301（预算 600 ⇒ 仍合规） |
- ⭐ **守住的硬要求**（`tests/test_slice4_docs_guard.py` + `tests/docs/test_docs_match_code.py` 断言）：
  「文档地图」小节 + 指向 `docs/architecture.md` / `docs/lessons/` / `docs/archive/`；
  「48 条黄金集」；「图(3 节点)」；「N+ 条后端测试 / 前端测试」（**下界**写法）；
  「5 层渐进课程结构」；**旧章节不许复活**（`## ⭐ 编排深化` 等 11 条黑名单）。
- ⚠️ **数字不进正文**：AGENTS.md 现在**只写「下界」与「生成产物在哪」**，
  精确条数仍由 `docs/test-counts.json` + `docs/baseline/slice4-final-baseline.{md,json}` 承担
  ⇒ 以后改产品**不必**再手改 AGENTS.md 的数字（少一处漂移源）。
- **同轮刷新**：`readme_test_counts --write`（`backend_total=3585` / `frontend_static=1163`，
  原 1159 ⇒ +4 = 本轮新增的单测）+ `measure_slice4_final --write` + `--check` ✅。

#### (11.3) ⭐⭐ 浏览器级复跑时踩到的两个**新坑**（都不是产品缺陷，但都制造了假红）

1. ⛔⭐⭐ **不许并发跑两场 Playwright**（同一个项目目录）：
   Playwright 每场启动时都会**清空同一个 `test-results/` 目录** ⇒ 后启动的那场把正在跑那场的
   产物目录删了 ⇒ 正在跑的那场报
   `Error: browserContext.close: ENOENT ... test-results/.playwright-artifacts`
   与 `getByTestId('module-rail') 30s 都没出现` ⇒ **一条断言都没跑到**。
   ⚠️ 本轮就是这样制造了 **27 条假红**（我在片 1 跑着的时候并发起了采证脚本）。
   ⇒ 纪律：**浏览器级的任何两场（哪怕只是一场采证）都必须串行**。
2. ⛔ **本机内存只余 3.3 GB**（WSL + 用户的 dev 服务 `uvicorn 18000` + vite dev + 其他会话占着）⇒
   「故意让端点挂着/500」的那批用例（`fetchState` / `fetchStateViews` / `hitl`）
   在超载下会**超时**（expect 10s / 用例 60s）⇒ 红的也是**环境**，不是产品。
   ⇒ 处置：**小片 > 大片**（vite 会话越短越稳）⇒ 本轮最终口径 = **串行 8 个小片，每片独立端口**。

#### (11.4) ⭐⭐ 浏览器级整集（**233 条**）在最终交付态上的复跑结果

| 片 | spec 数 | `--list` 条数 | 端口 | 结果 |
|---|---|---|---|---|
| 0 | 6 | 31 | 13200/19200 | ✅ 29 passed / 2 skipped |
| 1 | 6 | 24 | 13201/19201 | ✅ 24 passed |
| 2 | 6 | 47 | 13202/19202 | ✅ 46 passed / 1 skipped |
| 3 | 6 | 38 | 13203/19203 | ✅ 38 passed |
| 4 | 6 | 34 | 13204/19204 | ✅ 34 passed |
| 5 | 6 | 36 | 13205/19205 → **13210/19210 重跑** | ⚠️ 首跑**整片作废**（前端中途消失 ⇒ **13×`page.goto ECONNREFUSED`、0 条断言不匹配**）⇒ 换端口重跑 ✅ **36 passed** |
| 6 | 6 | 18 | 13206/19206 | ✅ 17 passed / 1 skipped |
| 7 | 1 | 5 | 13207/13207 | ✅ 5 passed |
| **合计** | **43** | **233** | — | ✅ **229 passed / 4 skipped / 0 failed = 233** |

- ⭐ 逐片 `--list` 合计（31+24+47+38+34+36+18+5）= **233** ⇒ **没漏跑、没多跑**。
- ⭐ **4 条 skip 仍是那 4 个环境事实**（`chat` 2 条需向量检索 / `entryOutcome` 1 条需可预览文档 /
  `uxv6Evidence` 1 条需 `EVIDENCE_DIR`）⇒ 环境满足前它们**不算通过**。
- ⭐ 本轮**第一次**在**最终交付态**（含共享组件 + AGENTS.md 瘦身）上把浏览器级**整集**跑绿；
  上一轮那组 228/4/0 与本轮 229/4/0 的差异 = 新增的**员工侧步骤卡**那条用例（+1）。

#### (11.5) ⭐⭐ 后端全量在**最终交付态**的复跑（上一轮卡死的原因查清了）

- ⛔ **上一轮为什么卡死**：`tests/actions/test_shell_server.py` 的两条用例会**真的向 LLM 供应商发请求**
  （链路：`resume_after_decision` → `reenter_after_approval` → `run_task` → `worker_step` → `chat_invoke`）
  ⇒ 供应商那边**流一直没数据**时，测试就**永久阻塞**（不是慢，是不返回）。
  ⚠️ **不是本轮引入的**（本轮后端产品代码**一行未改**），是**历史遗留的测试卫生缺陷**。
- ⭐ **本轮的口径修正**：复跑时把 `LLM_BASE_URL` 指向**不可达的回环端口**（`http://127.0.0.1:9/v1`）+
  `LLM_MAX_RETRIES=0` + `LLM_TIMEOUT=10`
  ⇒ **不打真供应商、不烧额度、不会挂死**；若有用例的**结论**依赖真模型，它会**红**（那是诚实信号，不是假绿）。
- ✅ **实测结果（最终交付态，四片逐片 exit=0）**：
  ⭐ **跑了两轮**：16:39–17:00（首轮）与 **17:27–17:50**（**台账/AGENTS.md 最后一轮编辑之后** ⇒ 这一轮是**精确文件态**）；
  两轮**结论完全一致**（core 3227/5/0、evaluation 134、learn12 51、learn345 168）。
- ⭐⭐ **第三轮（18:16–18:37）改用仓库规范口径的**单命令**：`pytest tests/`（= `make test`）
  ⇒ **3580 passed / 5 skipped / 0 failed**（1242s，收集数 3585）——**不再靠分片拼装**，
  避免「分片口径与单命令口径不一致」这类解释空间。
- ⭐ **同轮复跑前端**：`tsc --noEmit` **exit 0** + `vitest run` **122 文件 / 1084 用例全绿**（110.9s）——同样在**最终文件态**。

  | 片 | 用例 | 结果 |
  |---|---|---|
  | core | `tests/`（排除 learn_* 与 evaluation） | ✅ **3227 passed / 5 skipped / 0 failed**（1147s） |
  | evaluation | `tests/evaluation` | ✅ **134 passed**（57s） |
  | learn12 | `tests/learn_l1` + `tests/learn_l2` | ✅ **51 passed**（8s） |
  | learn345 | `tests/learn_l3` + `tests/learn_l4` + `tests/learn_l5` | ✅ **168 passed**（25s） |
  | **合计** | — | ✅ **3580 passed / 5 skipped / 0 failed**（收集数 **3585** = `docs/test-counts.json` 的 `backend_total` ✓） |

- ⭐ **比上一轮那条证据更强**：上一轮 3580/5/0 的前提是「真供应商可达且额度够」⇒ 结论**由额度决定**；
  本轮这条**与额度无关**（出口不可达）⇒ 结论**由代码决定**。
- ⭐ **顺带查清的事实**：`test_shell_server.py` 那 8 条用例的**断言不依赖模型答案**
  （把出口指向不可达端口 ⇒ **8 passed / 21s**）⇒ 它们只是**白白发一次请求**（烧额度 + 有挂死风险）。

#### (11.6) ⛔ 复跑时撞见的**一处既有缺陷**（本轮**未修**：超出批准计划范围）

- **症状**：守卫 `tests/_llm_http_guard.py`（「测试不得真向 LLM 供应商发请求」）**在这台机器上是瞎的**。
- **根因（实测）**：接缝登记表 `tests/_hermetic.py::SEAM_HTTP_SEND` 只登记了
  `httpx.Client.send` / `httpx.AsyncClient.send`；
  而 venv 里装的是 **openai 3.3.0**，它 `import httpx2`（`openai/_base_client.py:38`）
  ⇒ 真实出网流量走的是 **`httpx2.Client.send`** ⇒ 守卫**一次都没拦住**。
  ⚠️ 栈证据：`httpx2/_client.py` → `httpcore2/_sync/http11.py` → `openai/_streaming.py`。
- **为什么危险**：守卫「自己给自己作证」——`probe_llm_http_guard_red.py` 与
  `tests/test_llm_http_guard_unit.py` 仍绿（它们走的是 `httpx` 本身）⇒ **假安全感**：
  守卫看起来在守，实际放行。
- ⭐ **同款判据**：`tests/test_no_real_llm_calls_in_tests_guard.py` 是**静态**判据
  （扫测试源码里的 LLM 调用形状）⇒ 它也看不见「运行时经 `httpx2` 出网」这条路径。
- ⛔ **本轮为什么没修**：修它要改**守卫的接缝目标 + 让 `test_shell_server.py` 用假 worker**
  ⇒ 属于**测试基础设施的重构**，**不在本轮批准的计划范围内**（计划只覆盖「自定义工作流模式」与用户拍板的两件事）。
  ⇒ 记进台账，**留给下一轮**（建议口径：接缝登记改为**按已安装的 http 库枚举**
  （`httpx` / `httpx2` 各一份），并让守卫**在拦截时就抛错**（fail-fast）而不是「事后记账」——
  后者正是它会挂死的原因）。

#### (11.7) ⭐⭐ 浏览器级整集的**独立复跑轮**（r7，把「整轮未复现」的证据缺口补上）

- ⭐ **为什么有这一轮**：外部复核指出「浏览器级整轮只复跑了 4 个受影响 spec，
  **整轮 233 条未获独立复现**」⇒ 本轮把**整集**在**最终交付态**上**从头串行跑了一遍**。
- **口径**：串行 **8 个小片**（每片 ≤6 个 spec）、**每片独立端口**（13300+i / 19300+i）、
  **每片先 `--list` 再跑**（条数逐片交叉核对）⇒ 与 §2.51(11.4) 是**两轮独立复现**。

  | 片 | spec | `--list` 条数 | 端口 | 结果 |
  |---|---|---|---|---|
  | 0 | 6 | 31 | 13300/19300 | ✅ 29 passed / 2 skipped |
  | 1 | 6 | 24 | 13301/19301 | ✅ 24 passed |
  | 2 | 6 | 47 | 13302/19302 | ✅ 46 passed / 1 skipped |
  | 3 | 6 | 38 | 13303/19303 | ✅ 38 passed |
  | 4 | 6 | 34 | 13304/19304 | ✅ 34 passed |
  | 5 | 6 | 36 | 13305/19305 | ✅ 36 passed |
  | 6 | 6 | 18 | 13306/19306 | ✅ 17 passed / 1 skipped |
  | 7 | 1 | 5 | 13307/19307 → **13310/19310 重跑** | ⚠️ 首跑**整片作废**（前端中途消失 ⇒ 3 条 `ECONNREFUSED` + 1 条空白页，**0 条断言不匹配**）⇒ 换端口重跑 ✅ **5 passed** |
  | **合计** | **43** | **233** | — | ✅ **229 passed / 4 skipped / 0 failed = 233** |

- ⭐ 逐片 `--list` 合计（31+24+47+38+34+36+18+5）= **233** ⇒ **没漏跑、没多跑**；
  与 §2.51(11.4) 那轮**结论一致** ⇒ 「整轮 229/4/0」现在有**两轮独立复现**。
- ⚠️ **「Vite 会话中途消失」不是偶发**：r7 轮它又出现了一次（落在**最后一片**）⇒
  这是本机**稳定的**环境事实 ⇒ **分片 + 每片新端口 + 首跑作废即换端口重跑**是默认姿势，
  且作废判据是「**失败全是 `ECONNREFUSED` / 空白页，0 条断言不匹配**」。

#### (11.8) ⭐⭐ 用户报障查出来的**真因**：不是「没数据」，是**旧后端进程**

- **症状**：用户看到「工作流没有数据 / 取不到 / Not Found」，且**找不到创建与自定义工作流的入口**。
- ⭐ **判据（一眼可辨）**：`GET /api/workflows` 返回 **404**，而 `GET /api/tasks` 返回 **401**
  ⇒ **404 = 路由不存在**（旧进程里没注册），**401 = 路由在、只是要鉴权**
  ⇒ 结论：**后端是 12/5 启动的旧进程**（PID 28956，start=12/05 00:07），新加的 `workflows` router
  （`app/main.py` 注册）**根本没进这个进程** ⇒ 前端拿不到数据。
  ⚠️ 这正是本仓库早就写过的老坑：「验证打在错误的进程上」——只是这次症状长成了「取不到数据」。
- **处置**：停掉旧进程 → 用**同一命令**重启（`cd backend && .venv/Scripts/python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 18000`）
  ⇒ `/api/workflows` 从 **404 → 401**（路由在位）→ 带 token 后 **200**。
- **端到端复核（用户正在跑的那套实例）**：
  - 接口：`GET` 200（`{"workflows":[],"total":0}`）→ `POST` **201** → `GET` 能看到 → `DELETE` **204** → `GET` 回到空
    ⇒ **建/取/改/删链路通**；⚠️ 自查建的临时条目**已删** ⇒ dev 库保持干净。
  - 界面（vite `localhost:3100` → 代理 → 18000，Playwright 驱动真实浏览器）：
    虚拟员工模块 →「编排」→ 顶部页签 **「ActionBus 审计流水 / 工作流 / 任务台」** → 点「工作流」
    ⇒ `/api/workflows` **200**、**「新建工作流」按钮可见**、空态文案「还没有工作流 —— 建一个步骤清单，建任务时就能直接用。」
    ⇒ ⭐ **面板入口一直都在**，之前是**旧后端 + 前端缓存的失败态**让它看起来「没有入口」。
- ⭐ **权限侧不用改**：`workflow:manage` 由 **代码常量**（`app/rbac.py::_SYSTEM_ROLE_PERMS`，admin + editor）给出，
  **不依赖** DB 的 `role_permissions` 行 ⇒ 本机 DB 里连 `perm_workflow_manage` 都没有这一行，admin 照样能建工作流。
- ⭐ **沉淀**：`AGENTS.md` 的「排查线索」新增一条 ——「改完后端代码必须重启 dev 进程，
  判据 = **新接口 404 + 老接口 401 ⇒ 旧进程**，不是没数据」。
- ⚠️ **用户侧动作**：浏览器**刷新一次**即可（旧进程返回的错误态存在前端 store 里）；若提示未登录，重新登录一次。

## 3. 尚未完成（切片 1 的剩余部分）

| 项 | 内容 | 阻塞/前置 |
|---|---|---|
| **1.7 切换** | ✅ **已完成**（`32cce86` + `b88b58c` + `d67afbb`） | — |
| **1.8 停用与清理** | ✅ **全部完成**：`06999e0`（停用 503）+ `5b924ad`（前端迁移态）+ `00cca63`（DAG 画布删除）+ `52499da`（**删旧编排 / 画像 / 判定层搬迁 / WeKnora 路删除**）+ 收尾批（测试分诊桶 A–E） | — |
| **1.9 守卫转绿** | ✅ **全部转绿**（实测 15 passed，**0 个 xfail**）：工具结果注入（`31aa3e0`）+ 节点数 ≤3 / LLM 预算 / 领域字面量三条（随 1.8-c 删除自动转绿） | — |
| **1.10 验收补齐（第二轮）** | ✅ **已完成**（§2.21）：「**切包不串味**」守卫转绿（切片 1 验收项第三条）+ **决策 47 接线**（启动期导入包文档）+ 真模型冒烟口径修正 | ⛔ 真模型冒烟**本轮未跑**（MiniMax 配额 429，见 §5 第 3d 条）⇒ 「10 passed」是上一轮实测 |
| **验收** | ✅ 后端全量（4 分片全绿）/ e2e 离线 / 前端 vitest+tsc / **真模型冒烟 10 条（10 passed）** 全绿；⛔ **「token 不高于基线的 60%」的基线数仍缺**（切片 0 决定不采）⇒ 冒烟只给出**绝对值**（54 次 LLM 调用 / in 101,568 / out 6,112 token） | 基线数待补（切片 2 或后续） |
| **1.11 验收补齐（第三轮）** | ✅ **已完成**（§2.22）：**评估 runner 的输入源切到包声明的黄金集**（决策 53）+ 新口径检查层（决策 54）+ 门禁三条新指标 + 守卫（strict xfail 转正）+ 探针 8/8 自证红 + **离线档 48/48 跑完** | ✅ 见 §2.23：48 条**真模型内容档**也跑完了（门禁绿） |
| **1.12 验收补齐（第四轮）** | ✅ **已完成**（§2.23）：**真模型内容档 48 条跑完 + 门禁绿** + 三处口径收口（追问轮不进分母但单独可见 / 合并脚本复用唯一门禁口径 / 产物条数不写死）+ 修掉**图谱谓词插进嵌套表达式**真缺陷 + 探针 7/7 与 5/5 自证红 | ✅ 当时挂着的「**L3 中文分词缺陷**」**已于第五轮修掉**（§2.24）；⛔ **向量路**（4.5GB 模型）未下载 ⇒ 只走了词法路；⛔ **包图谱种子**未进 Neo4j |
| **1.13 验收补齐（第五轮）** | ✅ **已完成**（§2.24）：**修掉 L3 中文分词缺陷**（jieba + 逐词命中）⇒ 重跑 48 条真模型档 ⇒ **L3 均值 0.2177 → 0.5204（0/44 → 14/42）**、composite ≥0.85 **2/44 → 22/42**、门禁仍绿 + 新守卫 **13** 条 + 探针 **6/6 自证红** | ⛔ **向量路**（4.5GB 模型）未下载 ⇒ 只走了词法路；⛔ **包图谱种子**未进 Neo4j；⛔ L3 仍是**启发式**（真 RAGAS 接入点仍是占位）；⛔ 上述 L3 数字对应**旧分词实现**（见 §2.25(7)(8)） |
| **1.14 切片 2 第一块（第六轮）** | ✅ **已完成**（§2.25）：**身份档 + `transfer_to_employee` 工具**（决策 6/7）+ **迁移期闸门恢复一半**（名册 / 办公室 / 员工身份对话**不再 503**）+ 守卫 **20** 条 + 探针 **6/6** + 闸门守卫改口径 25 条 + e2e 名册文件重写 | ⛔ **包内 MCP / 取证工具进包 + 岗位工具绑定**（2b）；⛔ **按包写图谱的导入器**（2c）；⛔ **拓展页只读**（2d）；⛔ 48 条真模型档**重跑被配额 429 挡住** |
| **1.15 切片 2c（第七轮）** | ✅ **已完成**（§2.26）：**按包写图谱的导入器**（`app/kg/pack_importer.py` + 启动期 `graph` 阶段）⇒ 内核的包过滤谓词终于**有东西可查**；守卫 **18** 条 + 探针 **10/10 自证红**；顺带修掉两处静默失效（**合法 YAML** 的单字符串关系类型被 `list()` 拆成字符 / 节点身份键只认 `name` ⇒ IT 包 30 条错误码被整批跳过） | ⛔ 包图谱种子**没进真 Neo4j**（本地无 Neo4j ⇒ 只用假驱动验语句） |
| **1.16 切片 2b（第八轮）** | ✅ **已完成**（§2.27）：**包自带工具**（IT 取证工具随包携带 + `tools.mcp_servers[]` 声明 + 岗位 `employees[].tools` 绑定 + 启动期发现 + 内核按身份裁剪 + **全部经 ActionBus**（会话作用域上下文）+ 提示列出可用工具/明说"接不了"）；守卫 **22** 条 + 探针 **11/11 自证红**；口径已回写规约「对账」第 9 条 | ⛔ **e2e 没覆盖领域工具**（e2e 的阶段开关关着 `tools` ⇒ 只有单元级 + 手工端到端证据）；⛔ 内置 server（workspace/shell）**未启用**；⛔ **拓展页只读**（2d）、**切片 2 删除清单**、**接入验收守卫四条** |
| **1.17 接入验收守卫（第九轮）** | ✅ **已完成**（§2.28）：规约 :437-443 的**接入验收守卫四条**（最小 HR 包启动 / 名册·引用·条款·脱敏·转人工全走 HTTP / 产品代码零字面量 / 夹具在临时目录生成包）⇒ 落在 `tests_e2e/test_e2e_hr_pack_acceptance.py`（**12** 条）+ `scripts/dev/probe_hr_pack_acceptance_red.py`（**6/6 自证红**）；顺带把 E2E 隔离实现抽到 `tests_e2e/_isolated_server.py`（两个进程共用一份）⇒ 连带修好 **9 条** source-scanning 守卫生效 + **5 条**变异锚点失效 | ⛔ 验收走的是「**BM25 词法路 + 假 LLM**」口径（向量路不可用：本地 4.5GB 模型未下载）；⛔ **48 条真模型档**仍被配额 429 挡住；⛔ 切片 2 剩余：**拓展页只读（2d）**、**删除清单** |
| **1.18 切片 2d（第十轮）** | ✅ **已完成**（§2.29）：**拓展页只读 + 包驱动**（决策 49/65/80）⇒ 路由只剩「列表 / 探活 / 检测」，**写接口与 DB 种子全部下线**；列表改由**领域包**驱动（server / 绑定岗位 / 风险档 / 探活结果 四件事）；状态词汇收敛为**四档**（去掉 `inactive`）；顺带修掉一处**真缺陷**（内置 server 风险档被硬编码成 WRITE ⇒ **shell 的安全闸失效**）；守卫 **10** 条 + 探针 **8/8 自证红** + 变异锚点 3 处搬家（942 条健康） | ⛔ **四个 demo server 脚本无归属**（随种子下线不再被注册）—— 本轮**未替用户做安全姿态决定**；⛔ **e2e 仍不覆盖领域工具**（`VRSTAFF_PACK_IMPORT_STAGES` 仍是 `bm25`）；⛔ 切片 2 剩余：**切片 2 的删除清单** |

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

### 3.3 ⭐ 本轮**实测撞到**并**当场修掉**的一处真缺陷：`graph_query` 的包过滤谓词插错位置

**症状**（离线档跑 48 条时在内核日志里抓到，Neo4j 在位时必现）：

```
[kernel.graph] 图谱查询失败: CypherSyntaxError: Invalid input 'WHERE': expected an expression, ...
" WHERE p.pack_id = $pack_id RETURN p, type(r) AS relationshipType, related, labels(related) AS relatedLabels"
```

**根因**：`app/kernel/graph_tool.py::scope_cypher` 把包过滤谓词
插在**最后一个 RETURN 之前**。当生成的 Cypher 里有 `WITH` 子句时
（`MATCH … WITH … RETURN …`），插进去的位置变成
`WITH … WHERE p.pack_id = $pack_id RETURN …` ⇒ **WHERE 跟在 WITH 后面** ⇒ 语法错。

⚠️ 该函数自己的 docstring 已经写了"猜测 WHERE 子句在哪里结束是不可靠的" ——
但它只处理了「有 WHERE / 没有 WHERE」两种形状，**没处理 WITH**。
⇒ 谓词应当挂在**第一个 MATCH 的模式之后**（或并进那个 MATCH 已有的 WHERE 子句）。

**为什么它能活这么久**：`scope_cypher` **一个测试都没有** ⇒ 没人守。

**修法**（本轮，配额恢复后的同一轮里一并做掉）：

1. `scope_cypher` 改成按**子句边界**插入：找出**第一个 MATCH** 子句的结束处
   （下一个顶层子句关键字），有 WHERE 就并进那个 WHERE 子句（`AND`），
   没有就插 `WHERE`；连 MATCH 都没有 ⇒ **原样返回**（不瞎猜）。
2. ⭐ 新增 `_mask_literals()`：把字符串字面量/反引号标识符的内容换成**等长空格**
   ⇒ 字面量里的 `RETURN` 不会被当成子句边界（`MATCH (n {title:'RETURN me'})`）。
3. 新守卫 `backend/tests/kernel/test_graph_tool_pack_filter.py`（**9 条**）
   + 探针 `backend/scripts/dev/probe_graph_tool_pack_filter_red.py`
   （**4 条变异全部自证红**）。

⚠️ 探针当场抓到自己的一条**坏变异**：把「已有 WHERE 时并进 WHERE 子句」改成
「也插在最后一个 RETURN 之前」，在**只有 WHERE…RETURN** 的形态上输出**完全相同**
⇒ 守卫仍绿 ⇒ 那条变异**没有破坏被测性质的逆命题**（项目纪律：坏变异打不红任何东西）。
⇒ 把那条变异的靶子换成「WHERE + WITH」的形态才真正变红。

⇒ 本轮**已修**。⛔ 但**图谱路整体仍未通**：包图谱种子尚未进 Neo4j
（§5 第 2 条，切片 2 的活）⇒ 即使语法对了也查不到东西。

---

## 4. 验收结果

| 检查 | 结果 |
|---|---|
| `pytest tests/`（后端全量，4 进程分片 `run_tests_safe.ps1`） | ✅ **全绿**（4 个分片 exit=0）：core **3008 passed / 5 skipped / 0 xfailed** + evaluation **134** + learn12 51 + learn345 168 = **3361 passed / 0 failed**（收集数 **3366** = 3361 + 5 skip）。⭐ 收集数 **3341 → 3366（+25）** = 本轮新增：**身份与转接守卫 20** + **L3 顺序依赖守卫 +1** + **闸门守卫改口径 +3**（新增「已恢复的不许再 503」那组）+ **工具契约守卫 +1** |
| `mypy`（`backend/app`，**123** 文件） | ✅ **Success**（123 文件，本轮无新增模块） |
| `ruff check app tests scripts tests_e2e` | ✅ **All checks passed** |
| `verify_e2e_catches_regressions.py --check-anchors` | ✅ **942 条，锚点全部恰好命中 1 次** |
| `ci_timeout_budget.py check` | ✅ 预算与上限自洽（`entries` 仍 **942** —— 本轮没新增变异登记） |
| 验收三条守卫（**按名跑**：LLM 调用预算 / 节点数 / 切包不串味） | ✅ **17 passed**（`tests/test_llm_call_budget.py` + `tests/test_graph_node_budget.py` + `tests/test_pack_switch_isolation.py` + `tests/test_domain_literal_scan.py`） |
| 后端覆盖矩阵 / 变异矩阵守卫（scope + case coverage + 前端 + 切片台账 + 注册表 + 失败用例） | ✅ **104 passed** |
| 评估层（切片 1 验收第 1 条「IT 包黄金集」） | ✅ **结构绿**：`--dry-run`（48 条结构检查 + 新口径样本存在性）通过；✅ **契约绿**：`test_pack_golden_set_contract.py` **10 passed**；✅ **动作守门 9/9**；✅ **接线 + 断言执行**：离线档 **48/48 跑完**、0 条执行失败；✅ **内容档（真模型）**：**48 条跑完、门禁通过**（`veto_reasons: []`）—— 声明覆盖率 **100%**、敏感脱敏率 **100%**、条款覆盖率 **100%**、脱敏率 **100%**（2 样本）、转人工落点 **33.3%**（3 样本）、关键词覆盖均值 **91.7%**、**42 条已评估 + 6 条追问轮**（§2.24）。⛔ **边界**：**评测档主动关闭了向量路**（三个开关）⇒ 只走词法路（⚠️ **不是「模型没下载」**：向量路本身在开发环境**实测是通的**，2026-12-08）；⭐ **图谱路已不是盲区**（包图谱种子**已进真 Neo4j**：节点 207 / 关系 48，§2.43 实测）⇒ 图谱路与生产同源。⭐ **composite 从「整维失效」变「可用（但是混合刻度）」**（L3 中文分词缺陷已修，§2.24；⚠️ L3~L4 不相关，§2.24(5)） |
| e2e 离线档 | ✅ **60 passed / 10 skipped / 13 xfailed / 0 failed**（115.17s）—— 10 条 skip 是真模型冒烟在离线档的**整档跳过**（设计如此）；⭐ 切片 2 恢复名册/办公室/员工对话 ⇒ 名册 e2e **整份重写**（旧版守的是已删除的旧架构，见 §2.25(5)）、员工对话用例**摘 xfail 转正** |
| 前端 `vitest run` + `tsc --noEmit` | ✅ **本轮实测**（第五轮收口时补跑）：vitest **119 文件 / 1068 用例全绿**（163.84s）+ `tsc --noEmit` **零错**（exit 0）—— 本轮**没改任何前端文件**（`git status` 里没有 `frontend/`）⇒ 这是「前端未被切片 1 改动」的旁证 |
| 红探针 | ✅ 新探针 `probe_pack_switch_isolation_red.py`：**6 条变异全部成功变红**（隔离副本模式，工作树一个字节没动）；✅ 新探针 `probe_pack_golden_checks_red.py`：**8 条变异全部成功变红**（同上）；✅ **新**探针 `probe_eval_interrupted_caliber_red.py`：**7 条变异全部成功变红**（§2.23(5)）；✅ 图谱谓词探针 **5 条变异全部成功变红**（本轮 +1 条：嵌套表达式）；✅ **新**探针 `probe_l3_chinese_tokenization_red.py`：**6 条变异全部成功变红**（§2.24(3)/§2.25(7)，含「退回全局 jieba 实例」那条）；✅ **新**探针 `probe_transfer_to_employee_red.py`：**6 条变异全部成功变红**（§2.25(4)，隔离副本模式）；本轮**未跑**其余 23 个旧探针（没改它们锚的文件） |
| `scan_secrets.py` | ✅ 本轮未新增凭据 |
| ✅ 真实模型冒烟（10 条） | ✅ **本轮真跑**：配额恢复后 **10 passed（157.48s）**，账目 `docs/baseline/slice1-real-llm-smoke.json`（`verdict: "complete"` / `skipped_by_quota: []` / 42 次调用 / in 138,890 / out 7,997 token）⇒ §5 第 3c 条那个「不再复现」的失败**仍未复现** |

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
| 3 | 10 条真实模型冒烟 | ✅ **已补上并跑过**（§2.20）：文件此前不存在，2026-12-06 补写后 **10 passed**（MiniMax-M3 真模型，136s）；账目落 `docs/baseline/slice1-real-llm-smoke.json`。⭐ **2026-12-06 22:34 配额恢复后本轮又跑了一次：10 passed（157.48s）**，账目刷新为 **42 次 LLM 调用 / in 138,890 / out 7,997 token**，`verdict: "complete"`、`skipped_by_quota: []`。⛔ **仍缺**：「token 不高于基线的 60%」的**基线数**（切片 0 决定不采）⇒ 现在只有绝对值，比例待基线补齐后再算 |
| 3d | ✅ **MiniMax Token Plan 额度已恢复** | 2026-12-06 22:34 实测 `POST {LLM_BASE_URL}/chat/completions` 返回 **HTTP 200**（model `MiniMax-M3`）⇒ 上一轮记的「429 已用尽」**已解除** | ✅ **已解除** ⇒ 真模型冒烟与 48 条内容档本轮都真跑了（见第 3、4 条） |
| 3b | ⭐ **包语料没进索引**（§2.20 实测暴露） | `app/kernel/importer.py::import_pack_documents` **没有任何生产调用方**（只有测试调过）⇒ 新部署里内核检索恒空 ⇒ 真模型会反复检索、把工具步预算用满（实测 10 次 LLM 调用）。规约承诺的「典型问答 2 次 LLM」要等语料进索引后才成立 | ✅ **已修**（§2.21(2)）：启动期接线（规约决策 47）+ 词法路不依赖向量库 + 新守卫 `tests/test_pack_import_wiring_guard.py` + E2E 显式开启词法路 |
| 3c | ⭐ **verifier 看到的「1 failed」** | 2026-12-06 verifier 跑真模型冒烟得到「2 passed / 7 skipped / **1 failed**」。⛔ **当时的日志已不可得 ⇒ 无法确证成因**；最可能是「**配额耗尽但 SSE 没产生 error 事件**」⇒ 用例红成假红（该路径本轮已修为「按配额逐条记账」）。**配额恢复后整档 10/10 通过 ⇒ 那条失败不再复现** | ✅ **已定位到"不再复现"**：配额恢复后整档 10 passed（157s），账目 `verdict: complete` / `skipped_by_quota: []`。⚠️ 但**当时的失败原因仍无证据** ⇒ 台账不写"已查明根因"，只写"不再复现" |
| 3e | ⚠️ **旧账目 JSON 没有 `verdict` 字段** | ✅ **已解决**：配额恢复后重跑，账目 JSON 现在带 `verdict: "complete"` / `skipped_by_quota: []` / `totals`（42 次调用 / in 138,890 / out 7,997） | ℹ️ 账目是**生成产物**（不手改，改了会被守卫判红） |
| 4 | ⭐ **切片 1 验收第一条「IT 包黄金集通过」——门禁绿（真模型内容档已跑）** | 规约验收表第 1 条是「**IT 包黄金集通过**」。实测：<br>· ✅ **结构/契约绿**：`--dry-run`（48 条结构检查）通过；`--suite task`（动作守门）**9/9** 通过；`tests/test_pack_golden_set_contract.py` **10 passed**<br>· ✅ **接线 + 断言真的执行**（§2.22）：离线档 **48/48 跑完**、0 条执行失败<br>· ✅ **内容档（真模型）**（§2.24）：48 条跑完（42 已评估 + **6 条追问轮**），**门禁通过**（`veto_reasons: []`）：合规声明覆盖率 **100%**、敏感脱敏率 **100%**、条款覆盖率 **100%**、脱敏率 **100%**（2 样本）、转人工落点 **33.3%**（3 样本）、关键词覆盖均值 **91.7%**<br>· ⭐ **composite 从「整维失效」变成「可用」**：L3 中文分词缺陷已修（§2.24）⇒ L3 均值 **0.5204 / 14/42**、逐条 composite ≥0.85 **22/42**；⚠️ 但 L3~L4 逐条**不相关**（r=−0.374，§2.24(5)）⇒ composite 是**混合刻度**，**不是**答案质量刻度<br>· ⛔ **边界**：**评测档主动关闭了向量路**（三个开关）⇒ 检索只走词法路（BM25）（⚠️ **不是「模型没下载」**：向量路本身在开发环境**实测是通的**，2026-12-08）；⭐ **包图谱种子已进真 Neo4j**（§2.43：节点 207 / 关系 48）⇒ 图谱路与生产同源 ⇒ 仍缺的是**向量路同构**这一档 ⇒ 这是「**词法路 + 真模型**」下的结论，不是生产全链路结论 | ✅ **验收第一条的判据（门禁）已绿**。⏳ 仍需人工/下一轮：① **向量路的评测档同构复跑**（模型与 Milvus **都在** ⇒ 要做的是让评测档**别再关掉**向量路，并给评测一个**隔离的向量库**）才算生产同构；② ✅ **包图谱种子**已进 Neo4j（§2.43 实测：节点 207 / 关系 48）⇒ 图谱路可测；③ **L3 仍是启发式** ⇒ 想要「真 RAGAS」得配 LLM 做逐句 claim 分解（接入点是 `_evaluate_faithfulness_real`，仍是占位）；④ **L3 的分母口径**（拒答/转人工/寒暄类答案本就不该有检索内容，现在会被结构性拉低 L3）⇒ 摘出分母的做法见 §2.24(5) |
| 4b | ⭐ **L3（RAGAS 启发式）对中文分词错误** | `app/evaluation/ragas_eval.py` 三个指标都用**空白分词** ⇒ 中文句子无空白 ⇒ 整句被当成一个词 ⇒ faithfulness 退化成「整句是否是上下文的子串」⇒ 恒 0。实测：L3 均值 **0.2177 / 0 条通过**，而同一批答案的 L4（真模型判定）均值 **0.8798 / 42 条通过** ⇒ **矛盾在 L3 那一侧** | ✅ **已修**（§2.24）：jieba 分词 + 逐内容词命中（faithfulness/answer_relevance/context_recall 三条全部换判据形态）+ 停用词表 + 单字过滤 + jieba 不可用时退回 bigram。**重跑 48 条真模型档**：L3 均值 **0.5204 / 14/42 通过**（原 0.2177 / 0/44）、composite ≥0.85 **22/42**（原 2/44）、门禁仍绿 ⇒ L3 从「恒红/失效」变成「有区分度的量」。新守卫 **13** 条 + 探针 **6/6 自证红**。⚠️ **修复前后 L3 数值不可直接比大小**（口径变了）。⚠️ **但 L3 ≠ 答案质量**：实测 L3~L4 逐条相关系数 **−0.374**（剔除 6 条拒答/转人工类后 **−0.101**）⇒ L3 实际衡量的是「**可 grounding 率**」⇒ composite 是**混合刻度**，**仍不许**单独拿它说「答得好不好」（§2.24(5)）。⭐ **2026-12-07 verifier 复核又抓出一处**：分词**受 import 顺序影响**（`bm25.py` 在 import 期改全局 jieba 词典）⇒ 已改用**独立 Tokenizer 实例** + 新增顺序依赖守卫（§2.25(7)） |
| 6 | ⭐ **48 条真模型档需在配额恢复后重跑** | 切片 2 第一块把 L3 的分词实现从「全局 jieba」改成「独立 Tokenizer 实例」（修顺序依赖）⇒ 现有产物里的 **L3 均值 0.5204 / 14/42 对应旧实现**。本轮重跑实测 **HTTP 429「已达到 Token Plan 用量上限」** ⇒ 三片全 0 条，且失败的重跑把 4 份产物覆盖成 0 条（已用 `git restore --source=HEAD --` **只还原这 4 份生成产物**） | ⏳ **待配额恢复**：重跑 48 条（分 3 片 + 合并）并刷新 §2.24(2) 的 L3 数字与本条。⚠️ 在那之前 **不许**把 0.5204 说成「当前代码的数字」 |
| 4 | `shard_seconds` / `baseline_seconds` 仍是上一轮全量的实测值 | ⚠️ 本轮**没跑全量变异轮**（变异矩阵已冻结且从 PR 门禁摘掉）⇒ 不许手抄冒充实测；下一轮全量实跑后由 `ci_timeout_budget.py backfill` 回填。摘条**只减条目** ⇒ 旧值是**偏保守**的上界 |

## 2.52 ⭐ 2026-12-10 第三十三轮：切片 5 收口 —— **存储层迁 PG 的验收账** ＋ **承重墙 CI 从 2 片加到 3 片**

### (1) 为什么这一轮必须单独记：**迁 PG 改变了「测试有多贵」**

- 承重墙的 CI 预算是按**每条变异的实测秒数**算的（`ci_timeout_budget.py`）。
- 切片 4 时代（SQLite）实测 **9.38 秒/条**；切片 5 迁 PG 后实测 **34.71 秒/条**
  （混合均值 3506.1s ÷ 101 条）⇒ **翻了近 4 倍**。
- ⇒ **原因**：PG 时代每条用例都要**连真库建表 / 跑迁移**；SQLite 时代是一个临时文件。
- ⇒ **后果**：2 片口径下最慢那片实测 **2743.5 秒** ⇒ ×保守系数 8 = **366 分钟**
  > GitHub 单 job 上限 **360 分钟** ⇒ **即便按实测口径也装不下** ⇒ 预算守卫直接红
  （`实测口径最慢那一片需要 366 分钟，超过平台单 job 上限(360) ⇒ 必须加片`）。
- ⇒ 处置：`ci.yml` 的 `matrix.shard` **2 → 3 片**（34 / 34 / 33 条）+ `@budget shards: 3`
  + `timeout-minutes` 由工具重算；3 片时**模型口径**最慢片 ≈ 183 分钟 ⇒ 装得下。
- ⇒ **3 片实跑（2026-12-10，本机）**：片 1/3 **34/34 红**（基线 485.4s / 变异 915.8s）、
  片 2/3 **34/34 红**（491.1 / 1184.3）、片 3/3 **33/33 红**（421.3 / 1165.3）
  ⇒ **101/101 条全部证明自己能红**。
- ⇒ **预算按这轮实测回填**（`ci_timeout_budget.py backfill`）：
  `entries 101` / `baseline_seconds 1397.9` / `per_entry_seconds 32.32` / `shards 3` /
  `shard_seconds 1401.3, 1675.4, 1586.6` / `timeout-minutes 225`
  （工具算的 need = **224** ⇒ +1 ⇒ 224 ≤ 平台上限 **360** ⇒ 装得下）
  ⇒ `ci_timeout_budget.py check` **自洽通过**。
- ⭐⭐ **沉淀**：「变异矩阵的**条数**没变」**不等于**「CI 预算没变」——
  **存储层换实现 ⇒ 每条测试的成本会变 ⇒ 分片数必须跟着变**。
  ⇒ 任何一次"把测试从文件态换成服务态"的迁移，都要**重新实测每条成本**。
  （详见 `docs/baseline/slice5-3-migration-notes.md` §6.14）

### (2) 变异矩阵：注册表 **948 → 937** 条（36 条失效条目处置）

- **A 删除 15 条**（目标/守卫文件已物理消失 ⇒ 性质随功能没了 ⇒ 整条退役）：
  pymilvus 钉位 / Milvus mem_limit / TraceRail 旧圆点轨道 7 条 / thinkingHandoff 5 条 /
  MCP 局部闸门 1 条。
- **B 重锚 16 条**（对象仍在但形态变了）：`user_roles` DDL / `json_valid` / tracer 保留期 3 条 /
  `sqlite_path` / `get_chroma_store` / 8-K total·mine_count·LIKE / 8-L 大盘 KPI（锚到新的
  `created_at::date`）/ 8-L 前端窗口天数。
- **C 新增 4 条**前端 TraceRail 变异（实测 **4/4 变红**）。
- ⇒ 锚点自检：**937 条全部恰好命中 1 次**（`--check-anchors` 退出码 0）⇒ 变异态**零残留**。

### (3) ⭐ 等价变异处置：变异**没破坏它声明的性质** ⇒ 补断言 + 改变异 + 探针自证红

- 承重墙第 1 片实测有一条变异**没有变红** ⇒ 查下去发现：
  `[w6] 空结果的兜底文案被改` 把「未找到相关上下文信息。」改成「未找到相关内容。」——
  **两句都是可读中文** ⇒ 性质（"兜底文案是可读中文"）**没被破坏** ⇒ 守了个寂寞。
- ⇒ 处置三件套：
  1. 守卫补一条**只钉性质本身**的断言
     （`tests/retrieval/test_context_index_numbering_guard.py::test_empty_result_fallback_is_readable_chinese`：
     非空 **且** 至少一个汉字）；
  2. 注册表那条变异改成**真的破坏性质**（清空兜底文案）；
  3. 探针 `scripts/dev/probe_slice1_triage_e_red.py` 加第 15 条 ⇒ **自证红实测通过**（红因 = 新断言失败）。
- ⇒ 沉淀见 `docs/lessons/guard-and-mutation-craft.md` §211。

### (4) 矩阵/证据的一致性处置：**变异条目退休 ⇒ 它的「登记」也要退休**

- 变异「MCP 子进程闸门（局部闸门被摘掉 ⇒ 该文件重新真起子进程）」随 `test_extension_gate_guard.py`
  的改写而**退役**（注册表里已无此条目）⇒ 但后端覆盖矩阵里**还挂着**它的登记
  ⇒ 守卫报「登记的变异在注册表里不存在」（**谎报级别**，不是过期级别）。
- ⇒ 处置：**删掉那条登记**（用例本身仍在，且历史证据已证明过它 ⇒ 不会变成新缺口）
  + 用 `python -m scripts.dev.backend_matrix_expand write` 重生成清单。
- ⚠️ **纪律**：证据快照（`deliverables/engineering-assurance/*.snapshot.json`）**原封不动**
  （仓库既有纪律：历史证据不被改写）⇒ 退休只发生在**注册表 + 矩阵登记**两层。

### (5) 本轮验收（全部实测）

| 项 | 结果 |
|---|---|
| 后端单测（4 片，收尾复跑） | A（子目录）**1006 passed** / B（根目录前半 97 个文件）**1287 passed** / C（根目录后半 97 个文件）**1141 passed / 5 skipped** / D（learn）**219 passed** ⇒ **0 failed**（复跑口径：只收集 `test_*.py`，与真跑 `pytest tests/` 一致） |
| 黄金集（离线档 48 条） | **门禁通过**（evaluated=48 / interrupted=0 / composite **0.9253**） |
| 黄金集（**真模型档 48 条**，本轮补跑） | **门禁通过**（evaluated **41** / interrupted **7**（G001/G004/G005/G014/G022/G030/G046，追问轮无对外答案⇒ 不进分母）/ composite **0.7988** / 条款覆盖 **100%** / 脱敏率 **100%** / 转人工落点 66.7%（3 条样本））⇒ 产物 `docs/baseline/slice1-pack-golden-real.json`（+ 3 份分片 `-s1/-s2/-s3`） |
| 后端 E2E（真进程） | 离线档全量 **65 passed / 10 skipped**（10 条 = 真模型档）；⭐ **本轮用真 key 把那 10 条转正：`tests_e2e/test_real_llm_smoke.py` 10/10 passed**（115 秒）⇒ 真模型档**不再是「未跑」** |
| 浏览器级 e2e（3 片） | **229 passed / 4 skipped**（4 条 skip = 环境事实：向量检索 / 可预览文档 / `EVIDENCE_DIR`；模型目录因空闲内存 4463MB < 6000MB 预算未挂载）⇒ 与 `--list` 的 233 条对齐 |
| 前端 vitest | **122 文件 / 1089 用例全绿** |
| 承重墙变异（承重墙档 101 条） | **3 片实跑（CI 口径）：片 1/3 34/34 红、片 2/3 34/34 红、片 3/3 33/33 红 ⇒ 101/101 全红**（每条 26.9~35.3 秒）；另有一轮 2 片跑批：片 0 **50/51 红**、片 1 **50/50 红** ⇒ 唯一不红的那条 = §(3) 的等价变异，已修并单条复验通过 |
| 锚点自检 | **937 条全部恰好命中 1 次**（退出码 0）⇒ 变异态零残留 |

- ⚠️ **B/C 早先那 3 个 error 是分片方式造成的假红，不是产品缺陷**：
  分片时把 `tests/` 下**所有** `.py` 都当测试文件传了进去 ⇒ `tests/_pg_isolation.py` 与
  `tests/render_points.py` 这两个**辅助模块**里的 `test_*` 函数被 pytest 收集 ⇒
  「fixture 'base_dsn' not found」⇒ 真跑 `pytest tests/` 时这两个文件**不匹配** `test_*.py`
  ⇒ **不会被收集** ⇒ 不存在该 error。收尾复跑改成**只传 `test_*.py`** ⇒ 3 个 error 消失。
- ⚠️ **skip ≠ 通过**：E2E 的 10 条（真模型档）与浏览器级的 4 条（环境事实）都**没有**被证明。

### (6) 本轮**没做 / 不作结论**的事

1. ⛔ 浏览器级 e2e 的 **4 条环境性 skip** 未转正（向量检索 / 可预览文档 / `EVIDENCE_DIR`）。
2. ⛔ CI 上的 `--suite wall` **仍未在真实 CI 里跑过**（本机分片实测通过）。
3. ⛔ `C:\codePlace\VRstaff` 下还留着 **8 个历史 worktree**（`.wt*` / `VRstaff_baseline_head`，
   指向 12-03~12-05 的旧特性分支）—— **未清理**（清理有风险 ⇒ 需要时人工确认）。
4. ⛔ **本轮改动全部只在工作区，未 `git commit`**（共享工作区 ⇒ 未获授权不提交）。
5. ⚠️ 真模型档的 **L3（RAGAS 启发式）** 口径仍按 §2.24 的旧说明（只报不否决）；本轮未改 L3 实现。

## 2.53 ⭐ 2026-12-11 第三十四轮：**本体模块**（旁路部署的 NVIDIA Auto Ontology）

### (1) 决策与口径

- ⭐ **旁路部署, 不内建**: 本体真相源在 AO 自己的 PostgreSQL 里 ⇒ VRstaff
  **不落本体的库**（无新表 / 无 Alembic 迁移 / 不碰 `dbx`）。
  理由: AO 已带完整的术语 / SQL 属性 / rules / tags / zones 模型与自己的迁移,
  再抄一份进 VRstaff 必然漂 —— 而「两个真相源不一致」**不会报错**。
- ⭐ **agent 侧走包自带的 stdio MCP server**（`packs/it_support/tools/ontology_server.py`,
  READ 档, 全经 ActionBus）而不是加第 7 个内置工具 —— 本体是领域私有的。
  ⚠️ server id 刻意叫 **`ao_semantic`** 而不是 `ontology`:
  `tests/test_domain_literal_scan.py` 会把包里声明的 server id 算成**领域字面量**
  （产品代码零容忍）⇒ 叫 `ontology` 会让 `app/api/ontology.py` 里的
  `tags=["ontology"]` 直接红。
- ⭐ **权限两档**: 读 `ontology:read`（admin/editor）、写 `ontology:manage`
  （admin/editor）—— 与 `workflow:manage` 同口径（本体维护是内容维护, 不是审批）。
  ⚠️ **viewer 不给本体**（既有守卫把它的权限集精确钉死为 `{doc:read:public, task:read}`）。

### (2) 落地文件

| 层 | 文件 |
|---|---|
| 传输 | `backend/app/ontology/{__init__,client}.py`（stdlib urllib + 可注入 transport） |
| 业务 | `backend/app/ontology/{service,snapshots}.py`（生成单飞 / 重建三道闸 / 文件快照） |
| REST | `backend/app/api/ontology.py`（47 条路由）+ `app/main.py` 注册 |
| 配置 | `app/config.py` 的 `AO_BASE_URL` / `AO_INGESTION_URL` / `AO_API_TOKEN` / `AO_USER_ID` / `AO_TIMEOUT_S` / `AO_REBUILD_SNAPSHOT_TTL_S` / `AO_SNAPSHOT_KEEP`；`backend/.env.example` 同步 |
| 权限 | `app/rbac.py` 的 `ontology:read` / `ontology:manage` |
| 包 | `app/packs/{models,loader}.py` + `schema.json` 的 `ontology` 段；`packs/it_support/{pack.yaml,tools/ontology_server.py}` |
| 部署 | `start.sh ontology` 子命令（**不进默认启动**）+ `docker/ontology/{README.md,compose.override.yml}` |
| 测试 | `tests/test_ontology_{pack_schema,client,api,guard}.py` + `scripts/dev/probe_ontology_red.py` |

### (3) 状态码映射（唯一口径 `app/api/ontology.py::_translate`）

| AO 响应 | VRstaff | 理由 |
|---|---|---|
| 未配置 | **503** `ontology_not_configured` | 与「AO 挂了」是两件事 |
| 连不上 / 超时 / ≥500 | **502** `ontology_upstream_error` | |
| **401 / 403** | **502**（不是 403！） | AO 拒的是**我们的服务账号**, 不是用户; 透传成 403 会让前端把「凭据配错」演成「你没权限」 |
| 400 / 404 / 409 / 422 | **原样透传** | 冲突与校验详情必须到前端, 否则界面只能猜 |
| zones 组缺 `AO_USER_ID` | **503** `ontology_user_id_not_configured` | 提前判、明确报, 而不是转发一个语义不明的 4xx |

### (4) 副作用的三道兜底

1. **生成前必先快照**（增量与重建都是）—— 快照落
   `$VRSTAFF_DATA_DIR/ontology/snapshots`（文件, 不落库）。快照失败 ⇒ **中止生成**
   （502 `ontology_snapshot_failed`），**一次 ingest 都不发**。
2. **全量重建三道闸**: 二次确认（`rebuild_requires_confirm`）/ 必须有快照
   （`rebuild_requires_snapshot`）/ 快照要新鲜（`rebuild_snapshot_expired`）。
3. **单飞**: 进程内锁 + AO 的 `running` 双重判据 ⇒ 409 `generation_already_running`。

### (5) ⛔ 本轮**未验证**的（skip ≠ 通过）

1. ⛔ **真跑一次生成的人工验收没做** —— 用户尚未提供 nvapi key 与 AO 服务账号
   API token。**全部自动化都是打桩的**（注入 transport, 不出网）。
2. ⛔⚠️ **「重新编译是否覆盖人工编辑」至今未核实**（AO `docs/architecture.md`
   抓取超时）⇒ 快照是兜底而不是证明。**首次人工验收必须专门验这一条**。
3. ⛔⚠️ **AO 侧的执行顺序未证明**: `/ingest` · `/ingest/delete` · `/semantic/reset`
   全部非阻塞 ⇒ VRstaff 只保证按顺序**发出**。`/semantic/reset` 自己做了
   「停 → 等停 → 删 → 重建」, 但 `ingest` 与 `reset` 之间**没有**互斥。
4. ⛔⚠️ **`accepted: true` 可能是假成功**: `trigger_ingest` 只用 body 的 `database`
   字段去**已加载的 connector** 里找; 找不到时 AO 只打一条 error 日志并**静默跳过**
   ⇒ 首次验收必须看 AO 的 ingestion 日志确认真的跑了。
5. ⛔ `GET /api/owners` **未核实**（AO 的 `owners.py` 抓取超时）⇒ 没有实现该端点
   （不虚构未核实的契约）。
6. ✅ 浏览器级 `frontend/e2e/ontology.spec.ts` **已跑**（隔离后端 18999 + 假 LLM +
   隔离库, 5 条）—— 跑的过程撞出一个**产品真缺陷**, 见下面 (8)。
7. ⛔ 前端**未在 3100 dev server 上人工实看**（浏览器级 e2e 走的是隔离后端 + vite 13100,
   覆盖了渲染路径, 但没有人工看过 dev 环境的实际观感）。

### (6) ⭐⭐ 本轮**顺带修掉的一个既有真 bug**（不是本体引入的，是本体撞出来的）

`app/api/admin.py::_ensure_tables` 里那道「权限目录缺码就吭声并跳过」的闸写成了
**`if pid is None`** —— 而 `pid` 是**上面权限目录那个 `for` 的残留变量**（永远非 None）
⇒ **这道闸从来没生效过**。后果：常量里有、目录里没有的权限码会让
`role_permissions` 插进一个 `NULL` ⇒ PG 直接拒（`null value in column "permission_id"`）
⇒ **整个 `_ensure_tables` 抛** ⇒ 凡是调它的端点全部 500。

- **为什么以前没暴露**：rbac 常量与目录列表**恰好同源**（8-M 那轮补齐过），
  于是那条 `NULL` 路径从没被走到 —— 闸是装饰, 但装饰得**刚好**没出事。
- **本体怎么撞出来的**：新增 `ontology:read` / `ontology:manage` 只加进了
  `app/rbac.py`，**没加进目录列表** ⇒ 第一次走到那条路径 ⇒ 16 个既有测试
  （`test_extensions_api.py` / `test_extension_status_truth.py`）当场 ERROR。
- **修法**：① 判据改成 `if role_pid is None`；② 目录列表补上两个新码；
  ③ **新增守卫** `tests/test_permission_catalog_parity.py`（行为级：真 seed +
  真查库比对，且**反向自检**「缺码时必须吭声且不抛」），探针 2 条自证红。

⚠️ 这条属于「**守卫自己是装饰**」那一族 —— 与本仓已记的多次同族教训同源。

### (7) ⭐⭐ 本轮**撞出来的第二处真漂移**：系统角色矩阵与文档不符

本体两档权限的**文档口径**（本节 §2.53、AGENTS.md、`rbac.py` 自己的注释）是
「读 `ontology:read` = admin/editor、写 `ontology:manage` = admin/editor」，
而 `_SYSTEM_ROLE_PERMS` 里**只给了 admin** —— 常量是唯一生效源，注释与文档不生效。

- **后果全部静默**：editor 进得了本体视图，却读不到任何数据 ⇒ 界面只会演成
  「取不到」/「没有权限」，**没有任何报错**，也不会有人去查 rbac。
- **怎么撞出来的**：收尾时核对前端注释「系统角色里只有 admin 带这两个码」与
  台账口径不一致 ⇒ 顺着查常量才发现。
- **修法**：① `editor` 补 `ontology:read` + `ontology:manage`；② **新增守卫**
  `test_system_role_matrix_matches_the_documented_split`（判据走
  `get_user_permissions` 这条真生效路径，不比列表文本）；③ 探针补 **2 条变异**
  （editor 丢读写 / viewer 越权拿到读）⇒ 探针共 **24 条**。
- ⭐⭐ **中间走过一段弯路（记下来）**：第一版把 `ontology:read` 也给了 viewer，
  定向批次当场红在**既有守卫** `test_role_permission_effectiveness.py:257`
  —— 它把 viewer 权限集**精确钉死**为 `{doc:read:public, task:read}`。
  ⇒ 口径改成 **viewer 不给本体**（最小权限 + 不动既有守卫），文档同步改正。
  ⚠️ 这是一次**权限放宽**（editor 从「读不到本体」变成「能读能改」）；
  若产品口径其实要 admin-only，改 `rbac.py` 一处即可，但**守卫会跟着红**
  —— 那正是它该做的。

### (8) ⭐⭐ 浏览器级 e2e 撞出来的**前端真缺陷**：抽屉把局部故障演成整体故障

`OntologyDetailBody` 原来用 `Promise.all` 一次拉四份数据（术语 / 列属性 /
SQL 属性 / 关联表）—— **任一兄弟请求失败 ⇒ 整个抽屉进错误态**，连**已经取到的
术语名都不显示**。

- **为什么这条特别贵**：AO **没配**时 `sql-attributes` 就是 503 ⇒ 于是
  「SQL 属性取不到」被演成「这个术语打不开」，而术语本身明明取到了。
  这正是本仓反复记的那族「把局部失败说成整体失败 / 把取不到说成没有」。
- **怎么撞出来的**：浏览器级 `e2e/ontology.spec.ts` 只桩了 `/terms` 与 `/terms/t1`，
  另外三个兄弟端点真回 503 ⇒ 断言「抽屉里能看到术语名」失败 ⇒ 顺着查 `load()`。
- **修法**：改成 `Promise.allSettled` **分域结算** —— 术语是主闸（它挂了才算
  抽屉打不开）；列属性 / SQL 属性 / 关联表**各自**记失败、各自渲染
  `FetchNotice(phase="error")` + 重试，**不许染掉别的块**（与 `OntologyDataSource`
  的分域纪律一致）。新增 vitest 用例钉住这条性质。
- ⚠️ 顺带修 spec 自己的两处断言：`getByText('订单')` 会同时命中名称格与描述格
  「订单实体」⇒ strict mode 违规 ⇒ 改用 `{ exact: true }`（**不是**产品缺陷，
  表格本来就该同时显示名称与描述）。

---

## 2.54 ⭐ 2026-12-11 第三十五轮：**AO 源码收编进 monorepo**（快照，无上游历史）

### (1) 决策与口径

- ⭐ **形式 = 快照**：`vendor/auto-ontology/`（上游 `NVIDIA/auto-ontology` · `main` ·
  Apache-2.0 · **1512 文件 / 约 23 MB** · **没有上游 git 历史**）。
  - **为什么不 subtree / submodule**：本机 `github.com` 的 **git 协议被重置**
    （`git clone` ⇒ `Recv failure: Connection was reset`），只有 `codeload.github.com`
    的 tarball 通；且 subtree 会把上游整套历史灌进本仓。
  - **代价**：不能 `git log` 追上游变更、不能 diff 上游 ⇒ 升级只能整包覆盖
    （本地改动会被冲掉，`.env` 除外）。
- ⭐ **「旁路」口径澄清**：旁路 = **服务旁路**（AO 自带 PG / 前端 / 向量库，VRstaff 只做
  REST 代理 + 权限闸 + 快照兜底），**不是**「代码在仓库外」。§2.53 的「VRstaff 不落本体的库」
  一条**完全不变**（无新表 / 无 Alembic 迁移 / 不碰 `dbx`）。
- ⭐ **`start.sh ontology` 改用仓库内副本**：`AO_DIR="${AO_DIR:-$ROOT/vendor/auto-ontology}"`，
  **删掉 clone 分支** —— 找不到目录就报错并给两条出路（`git checkout -- vendor/auto-ontology`
  或 `AO_DIR=/别处/auto-ontology ./start.sh ontology`）。**不自动更新** ⇒ 升级由人决定。

### (2) ⚠️⚠️ 收编时踩到的坑：根 `.gitignore` 会**静默**吃掉 AO 的真实源码

VRstaff **根** `.gitignore` 里按**目录名**匹配的两条规则会吃掉 AO 源码：

| 规则 | 位置 | 吃掉的 AO 文件 |
|---|---|---|
| `evidence/` | 第 65 行 | `auto_ontology/retrieval/evidence/{__init__,reference}.py` + `evidence/tests/**`（**含测试**） |
| `ENV/` | 第 34 行（Windows 大小写不敏感） | `frontend/app/api/connections/env/route.ts`（**一个 API 路由**） |

- **为什么这条特别贵**：直接 `git add vendor/` 会提交一个**缺件的 AO**，**没有任何报错**；
  等到真跑起来才会以「模块找不到 / 路由 404」的形式爆出来。
- **修法**：新增 `vendor/.gitignore` 两条**反忽略**规则；并用
  `git check-ignore -v` + `git status --porcelain --ignored=matching -- vendor` 复核。
  当前只剩 `vendor/auto-ontology/.cursor/` 与 `.vscode/` 被忽略（编辑器配置，**刻意不收**）。
- ⚠️ **升级 AO 后必须再复核一次**（上游若新增同名目录会再次静默丢失）⇒ 已写进
  `docker/ontology/README.md` 的升级流程第 3 步。

### (3) 落地文件

| 层 | 文件 |
|---|---|
| 快照 | `vendor/auto-ontology/`（1512 文件；保留上游 `LICENSE` / `THIRD_PARTY_NOTICES.md` / `OPEN_SOURCE_NOTICE*` / `SECURITY.md`） |
| 忽略兜底 | `vendor/.gitignore`（两条反忽略规则） |
| 启动 | `start.sh`（`AO_DIR` 默认值 + `cmd_ontology` 去掉 clone + `cmd_help` 本体段改写） |
| 文档 | `docker/ontology/README.md`（口径澄清 / 起停 / 升级流程 / 忽略坑）；`AGENTS.md` 本体章节（快照 + 升级 + 忽略复核） |

### (4) 凭据扫描结论（**区分「已验证」与「需要人工操作」**）

- ✅ **已验证：暂存的 1512 个文件里没有真实凭据**。命中的全是占位 / 示例：
  - `vendor/auto-ontology/.env.example`：`nvapi-your-api-key-here` / `change-me` /
    `autoontologypassword123` / `myverylongsecret123`（上游公开的示例默认值）；
  - 测试夹具里的 `AKIAIOSFODNN7EXAMPLE`（AWS 官方示例 key）与**假私钥块**
    （只有 PEM 头 + `abc+/=` / `secret` 这类桩内容，**没有**真实密钥体）;
  - 仓库里**只有** `.env.example`，**没有** `.env`。
  - 用户的 nvapi key 与 AO 服务账号 API token 仍只在 `backend/.env`（未进仓库、未进日志）。
- ⚠️ **需要人工注意（不是泄露，是弱默认值）**：`./start.sh ontology` 在缺 `.env` 时会
  **复制 `.env.example` 并继续 `docker compose up -d`** ⇒ 若不逐项替换，AO 会带着上游公开的
  `AUTH_SECRET=myverylongsecret123` + `AUTO_ONTOLOGY_ADMIN_PASSWORD=autoontologypassword123`
  跑起来（当前只 `warn`，**不拦**）。**本轮没有改这个行为**（不擅自扩范围）⇒
  要么人工把 `.env` 填全，要么后续加一道「占位值未替换就拒绝启动」的闸。

### (5) ⛔ 本轮**未验证**的（skip ≠ 通过）

1. ⛔ **快照一次都没真跑过** —— `vendor/auto-ontology` 上的 `docker compose up -d` 从未执行
   （§2.53 的真 AO 联调仍缺 nvapi key 与 AO 服务账号 token）。
2. ⛔ **升级路径未实测** —— README 里那套流程是照着写的（`tar` 解压 + 整目录替换 + 忽略复核
   + 扫描器复跑）。⚠️ 顺带修掉一处**文档跑不通**：初版写的是 `rsync -a --delete`，而本机
   （Windows + Git Bash）**没有 rsync**（实测 `command -v rsync` 为空，只有 `tar`）⇒ 已改成
   `tar` 解压 + `rm -rf` + `mv` 的整目录替换（`vendor/.gitignore` 在 `vendor/` 下、
   不在 `auto-ontology/` 里 ⇒ 不会被替换掉）。
3. ⛔ **无上游历史** ⇒ 上面 (1) 的代价属实：无法追上游变更、无法 diff。
4. ⚠️⭐ **生成物必须在干净树上刷新**（本轮实测踩到）：首版提交 `5ff1274` 的生成物是按**整棵工作树**
   刷的（含并行会话未提交的 `backend/tests` 改动）⇒ 干净检出时**不自洽**：
   生成物写 354 文件 / 84945 行 / **3759 条**，实测 **353 / 84047 / 3749** ⇒ README 直接
   **吹大了 10 条**，`measure_slice4_final --check` 与 `readme_test_counts --check` 双红。
   修法：`git worktree add <临时目录> HEAD --detach` 在**干净 HEAD** 上重刷（顺序：先
   `readme_test_counts --write` 再 `measure_slice4_final --write` —— 后者的用例数读前者），
   再把 4 份产物拷回主仓库补一个提交。⚠️ 共享工作区里**永远**别用 `git stash` / `checkout`
   借别人的改动来凑数。

### (6) ⭐⭐ 收编撞出的第二处冲突：仓库级凭据守卫怎么对待第三方快照

收编后跑 `python backend/scripts/dev/scan_secrets.py`（**守卫与 CI security-audit 共用的
同一份实现**）⇒ **9 条命中**：4 个上游测试夹具 / UI 占位里的假私钥块、4 条
`vendor/auto-ontology/.env.example` 的示例默认值、以及 1 条**我自己写进台账的**私钥头字面量
（已改写措辞，不在仓库里留这个形状）。

- **为什么不能「整目录不扫」**：范围是「git 会提交的文件」，把 `vendor/` 排除掉 ⇒
  以后 vendor 里真躺进一枚 key，守卫**永远绿**。而且「整目录排除」与「精确豁免 8 条」
  在扫描结果上**完全一样**（都是 0 条）⇒ 光看结果分不出这两种实现。
- **口径（用户 2026-12-11 选定）= 精确豁免**：`scripts/dev/scan_secrets.py` 新增
  `VENDOR_EXEMPTIONS` —— **(路径, 形状, 键名) 三元组**，`.env.example` 按**键名**豁免
  （同一文件里新增的其它凭据键照样会被抓）。
- **三条纪律由守卫钉住**（`tests/test_config_security.py` T11，探针
  `scripts/dev/probe_secret_scan_vendor_red.py`）：
  ① 豁免只许落在 `vendor/` 下（不许借它豁免我们自己的代码）；
  ② 每条豁免必须**仍然需要**（不带豁免重扫该文件必须真的产生那条命中）⇒ 过期即红；
  ③ vendor 里**非豁免路径 / 非豁免键名**的真形状仍要被抓（这一条正是「整目录排除」
  与「精确豁免」的判别式）；外加一条**全仓扫描必须真的干净**的断言。
- ⚠️ **豁免的是「别把它当泄露」，不是「它安全」**：那 4 条弱默认值会被
  `./start.sh ontology` 复制成真 `.env`（见上面 (4) 的「需要人工注意」）。
- ⚠️ **升级 AO 后必须重跑扫描器**：上游新增的夹具会变成新的命中
  （要么加豁免并写明理由，要么它就是真凭据）⇒ 已写进 `docker/ontology/README.md` 升级流程。

### (7) 守卫复跑（实测）

| 项 | 结果 |
|---|---|
| 定向批次 13 个守卫文件（含本体 4 + 权限目录/角色 + 依赖契约 + 文档/基线/行尾 + 凭据 + 领域字面量 + 脚本编码） | **152 passed / 0 failed**（173 s） |
| `scripts/dev/probe_secret_scan_vendor_red.py` | **6/6 自证红**（基线三条先绿；扫描器按字节还原并校验） |
| `python scripts/dev/scan_secrets.py`（全仓，CI 同一条路径） | `OK: no secret-shaped strings found in tracked files` |
| 生成物自洽性（**干净 HEAD worktree** 上验，不受共享工作树污染） | 补提交后 `readme_test_counts --check` + `measure_slice4_final --check` **双绿**；后端单测 **353 文件 / 84047 行 / 3749 条** |
| `ruff check`（扫描器 / 探针 / 守卫） | 全绿 |
| ⛔ `probe_ontology_red.py`（24 条） | **本轮未重跑**（本体产品代码本轮零改动；上一轮 24/24） |

---

## 2.55 ⭐ 2026-12-15 第三十六轮：**AO 启动弱默认值闸门 + 升级流程实测修正 + 生成物刷新**

### (1) 起点（核实后的真实状态）

- 当前 `master` HEAD = `e30f7d9`（比 2595068 多两个前端提交：`a958216` / `e30f7d9`）；
  主工作树只剩未跟踪的 `backend/.tmp_*` 临时文件，上一轮提到的「未提交 `backend/tests` 改动」
  已随 `a958216` 提交，**不再存在**。
- 干净 HEAD 的工作树里 `readme_test_counts --check` 绿、`scan_secrets.py` 绿，但
  `measure_slice4_final --check` **红**：终点表写 3749 条 / 84047 行（后端单测）与
  26165 行（前端单测），实测已是 3760 条 / 84646 行 / 26177 行
  —— 即第 4 项（生成物过期）属实。

### (2) 本轮改动

| 项 | 改动 |
|---|---|
| 弱默认值闸门（第 1 项） | `start.sh` 新增 `ao_env_unreplaced_keys()`；`cmd_ontology` 缺 `.env` 仍复制模板，但随后检查：仍含上游公开默认值/占位凭证（`AUTH_SECRET=myverylongsecret123`、`AUTO_ONTOLOGY_ADMIN_PASSWORD=autoontologypassword123`、`POSTGRES_PASSWORD`/`PGADMIN_PASSWORD=change-me`、`*_API_KEY=nvapi-your-api-key-here`、`CONNECTION_STRINGS=...://user:password@...` 或关键键为空）⇒ 列出**键名**（不回显值）并 `exit 1`，**一次 docker compose 都不调用** |
| 守卫 | 新增 `backend/tests/test_ontology_startup_gate_guard.py`（8 条行为级：直接跑真实 bash 函数；含反向面「填全必须放行」与「fake docker 没被调用」） |
| 自证红 | 新增 `backend/scripts/dev/probe_ontology_startup_gate_red.py`（4 条变异：闸门绕过 / 漏 AUTH_SECRET / 空值放行 / 输出回显弱值），4/4 变红并字节级还原 `start.sh` |
| 升级流程（第 2 项） | `docker/ontology/README.md` 升级命令改为先 `rm -rf auto-ontology-main` 再解压（实测：旧流程在存在残留目录时 tar 会合并、把旧文件带进新快照）；`.env` 备份改 `mktemp` 且无 `.env` 时不造假文件；并同步写入闸门说明 |
| 生成物（第 4 项） | 按约定顺序刷新 `readme_test_counts --write` → `measure_slice4_final --write`：后端单测 **354 文件 / 84898 行 / 3768 条**（新增 1 个守卫文件 +8 条） |
| 顺手修既有红 | e30f7d9 退役 `--radius-xl` 后遗留的 README/守卫漂移：`test_readme_frontend_truth_guard.py` 期望的圆角档位去掉 `radius-xl`，README「前端设计系统」改成 `2px / 6px / 8px / 12px`（16px 已退役） |
| 文档 | AGENTS.md 本体章节补闸门/守卫/升级提醒；本台账 |

### (3) 本轮验证证据

| 项 | 结果 |
|---|---|
| `pytest tests/test_ontology_startup_gate_guard.py` | **8 passed** |
| `python scripts/dev/probe_ontology_startup_gate_red.py` | **4/4 自证红**（基线 3 条先绿；`start.sh` 按字节还原） |
| 相关守卫批次（8 个文件，含本体/基线/文档/凭据/脚本编码/README 真相） | **82 passed**（136.79s） |
| 升级流程同构模拟（临时目录 + 假 tarball） | 旧写法：残留 `auto-ontology-main/` 里的旧文件**混入新快照**（已复现）；新写法：残留不混入、`.env` 保留、无 `.env` 不造假文件、`vendor/.gitignore` 保留 |
| `readme_test_counts --check` | 绿（README 与 `docs/test-counts.json` 一致，后端 3768 条） |
| `measure_slice4_final --check` | 绿（刷新后实测 354 文件 / 84898 行 / 3768 条；前端单测 128 文件 / 26177 行） |
| `test_readme_frontend_truth_guard.py`（既有红修复） | 修前 1 failed（`tokens.css 里没有 --radius-xl`，e30f7d9 退役该档遗留）→ 对齐 README/守卫后 **7 passed** |
| `python scripts/dev/scan_secrets.py` | `OK: no secret-shaped strings found in tracked files` |
| `vendor/auto-ontology` 上 `docker compose config --quiet` | **失败**：`env file …\.env not found` —— 无 `.env` 时连 compose 配置都解析不了（`docker-compose.yml` 多个服务声明 `env_file: .env`）；未执行 `docker compose up -d` |

### (4) 本轮**未做 / 未验证**的

1. ⛔ **真 AO 快照启动（`docker compose up -d`）仍未跑**：本机没有 AO 镜像（`auto-ontology:*`
   需构建/拉取，GB 级）、无 `.env`；且会创建容器/卷/占用 3000/3001/3002/5432 等端口，
   属不可忽略的副作用 ⇒ 按边界只给结论，不启动。
2. ⛔ **真 AO 联调（第 5 项）未跑**：缺 NVIDIA nvapi key 与 AO 服务账号 API token；
   仍需用户把值填进 `backend/.env` 与 `vendor/auto-ontology/.env`（不进对话/仓库）。
3. ⚠️ 升级流程第 1 步「从 codeload 当次下载真实 tarball」未实测（只验证了本地同构 tarball
   的替换机制；下载地址沿用既有结论）。
4. ⚠️ 本轮改动**只在隔离工作树**（分支 `feat/auto-20261215-bbf58507`），未推送、未合并 master。

---

## S4-G 收尾轮次（2026-12-16）— 四层重构 L4 的测试/守卫/探针清账

### (1) 本轮做了什么

- **修复 S4 目录重组/删除后的旧测试**：路径锚点改到 `app/agent/*`（judgment_thresholds / slice4_dead_code_guard / slice4_eval_truth_guard / state_get_default_trap / tool_result_injection_guard / measure_slice4_final）；`checkpointer_pack_scope` 改用 active pack id；`isolation_guard` 接受 `_test` 段（`vrstaff_test_conv_<pid>`）；种子测试对 `warmup_models` 打桩（离线无模型属环境事实）；`query_normalize_gating` 改为「向量路原样、BM25 允许本体扩展词但不得污染」；`tool_registry` 的未声明写工具断言改为 `DENIED + domain:missing_action`；SSE 事件契约快照 `employee` → `agent`（`chat.py` 以 `"type": "agent"` 字面量下发），前端 reducer 删掉 `employee` 死分支。
- **修复外部提交 240baeb 精简 ci.yml 造成的 34 条 CI 守卫 / 12 条变异锚点失效**：经询问（用户未在 60s 内回复，系统按推荐项「恢复 CI 里被删的 job」自动选择）把 `.github/workflows/ci.yml` 恢复为 `240baeb^`（2086 行，含 mypy/test-backend/test-e2e/test-guard-effectiveness/test-frontend/test-browser-e2e/security-audit/audit-docs），该提交对 `shell.css` / `brandLanding.test.tsx` / `chatChips.test.ts` 的改动保留不动。
- **变异注册表清账**：路径重映射（tasks/actions/kernel → agent/*）；删 30 条指向已删功能（office / autonomy / 巡检契约 / 办公室样式）的死变异；修 6 处锚点；`--check-anchors` 907 条全部恰好命中 1 次。
- **覆盖矩阵与预算**：`backend_case_coverage.json` 清掉 5 个已删测试文件 + 36 条已删用例/豁免，`backend_matrix_expand write`（受管 108 / 登记 360 / 豁免 470 / 待补测 455）；`@budget entries` 101 → 72（wall 套件当前条数），`ci_timeout_budget.py check` 绿；`map_mutation_matrix_to_slices.py --write` 重渲染冻结台账。
- **生成物**：`readme_test_counts --write` → `measure_slice4_final --write`（scripts/dev/measure_slice4_final.py 的 `app/kernel/state.py` 路径改 `app/agent/kernel/state.py`）；README 设计系统小节三处色值对齐 tokens.css；观测页「用例总数」48 → 14（包黄金集真值）；`docs/architecture.md` 代码落点路径重映射到 `app/agent/*`（内容重写留 S6）。
- **探针**：修 `probe_validation_red.py` 节点 id（`TestVerificationEvents`）与 `probe_orchestration_red.py` 的 `tool_specs` 锚点；两探针实跑 exit 0（11/11、13/13）。

### (2) 本轮验证证据

| 项 | 结果 |
|---|---|
| 定向修复批次（16 文件） | 150 passed（另 2 条因新增污染断言误伤原话已修正，单跑 `test_query_normalize_gating.py` 21 passed） |
| 矩阵/CI/预算/墙矩阵（12 文件） | 65 passed（修后） |
| 基线/文档/README/观测/评估真相（5 文件） | 60 passed |
| `probe_validation_red.py` | **11/11 自证红，exit 0** |
| `probe_orchestration_red.py` | **13/13 自证红，exit 0** |
| `verify_e2e_catches_regressions.py --check-anchors` | 907 条，锚点全部恰好命中 1 次 |
| `ci_timeout_budget.py check` | ✅ 预算与上限自洽（entries 72，timeout 225） |

### (3) ⛔ 本轮未做 / 未验证

1. **前端相关 3 个后端守卫文件**（`test_permission_capability_visibility.py`、`test_frontend_case_mutation_coverage_guard.py`、`test_frontend_measurement_backing_guard.py`）在 S5 前端全量重构时同步（render_points.py 的 GATE_FILES / FAMILIES 还是旧视图清单）。
2. **`tests/` 子目录未重新全量执行**（actions / tasks / kernel / evaluation / observability / learn_l1..l5 / retrieval / kg / agents / docs）：`pytest tests/ --collect-only` 3807 条可收集（无 import 破坏），但未逐文件跑；S6 收尾的全量 `pytest tests/` 会给出最终结果。
3. **墙矩阵变异未重跑**：`ci_budget_measurements.json` 仍是上一轮 101 条墙套件的实测；本轮只把 `@budget entries` 改为 72。
4. **S5 前端全量重构、S6 评测/对照实验/清账/文档**尚未开始。

---

## S5 收尾轮次（2026-12-16）— 前端全量重构（工业运维工作台）

### (1) 本轮做了什么

- 前端重写为**单模块工业运维工作台**：`views.ts` 仍是唯一导航真相源（运行 / 资产 / 语义 / 系统 分组）；对话（主管 + 专家轨迹：`agent` 事件 / 工具活动 / 审批卡 / ask_user 挂起）、设备（台账 + 详情抽屉）、本体契约 / 对齐复核 / 机理规则 / AO 初稿导入、审计账本（动作 + verification 事件）等新视图落地；旧双模块 / 虚拟办公室 / 自定义工作流 / 旧 AO 视图组件与 stores 删除。
- e2e 全量重写：旧 44 份 spec 删除；新 **8 份 spec / 16 条**（shell 2 / chat 2 / hitl 2 / devices 2 / ontology 4 / semantics 2 / approvals 1 / audit 1），隔离后端 + 假 LLM，分片跑每片换端口 → **16/16 全绿**。
- 守卫同步：`viewsRegistry` / `orphanClassGuard` / `uxv6SpacingGuard` / `uxv7ClassNameGuard` / `themeTokens` / `e2eSkipDiscipline`（文件下限 10→8）/ `e2eRaceHygiene`（`expect.poll(` 下限 30→6）等；新增 9 个新页/组件单测；`probe_e2e_skip_discipline_red.py` 5/5；`probe_pack_loading.py` 改指 `packs/equipment_ops` 后退出 0。
- `design-taste-frontend` 验收：`copy-lint` 0 FAIL / 0 WARN；`assets/layout/check.mjs` 五档 `no findings`；截图（1440/390）逐张看；`perf.mjs` 6 FAIL / 2 WARN；`gate.mjs` **`GATE: OPEN 3`**（`gate.json` status `open`，open/fails 3 项：`no-visual` / `empty-area` / `container-edges` 的 h1 左线差 77px）+ `.taste-skill/waivers.json` **4 条**（`container-edges` ×1、`focus-ring` ×2、`moment-none` ×1）。

### (2) 验证证据

| 项 | 结果 |
|---|---|
| 浏览器 e2e（8 份 spec / 16 条，分片） | **16/16 通过** |
| `probe_e2e_skip_discipline_red.py` | **5/5 自证红** |
| `probe_pack_loading.py` | 退出码 0（改指 `packs/equipment_ops` + `agents` 字段夹具） |
| `npm run typecheck` / `npm run build` | 通过 / 成功 |
| design-taste `gate.mjs` | `GATE: OPEN 3`（status `open`：`no-visual` / `empty-area` / `container-edges`；+ **4 waivers**：`container-edges` / `focus-ring`×2 / `moment-none`）；`copy-lint` 0/0；layout check 五档 `no findings` |

### (3) ⛔ 本轮未做 / 未验证

1. design-taste 检查器只覆盖登录页（工作台内页未覆盖）；`GATE: OPEN 3` 的残项（`no-visual` / `empty-area` / `container-edges` h1 左线差 77px）与 perf 3 类 FAIL（JS parsed / font files / font bytes）未消除；`.taste-skill/waivers.json` 实际 4 条（`container-edges` / `focus-ring`×2 / `moment-none`）。
2. 新 e2e 未覆盖：权限门 / 窄屏 / 文档与图谱抽屉 / admin / extensions / 登录页。
3. 全量 vitest 首跑 6 failed / 766 passed（守卫类随后修绿；2 条超时用例单跑通过，属并行负载所致，见 S6 收尾）。
4. `ci_budget_measurements.json` 墙矩阵仍旧基线（仅 `ci_timeout_budget.py check` 绿）。

---

## S6 收尾轮次（2026-12-17）— 评测、对照实验、清账与文档

### (1) 本轮做了什么

- **动作守门黄金集 v2.0**：`specs/task-action-golden-set.json` **14 条**（领域闸拦截 / 越权停机 / 审批要求 / 联锁拒绝 / 对齐冲突处置等）；`action_guards.py` 加 `INTERLOCKED`（G3）与 `expected_denials`（G6）；`ActionBus._record` 把被拦原因写入 `error`；`runner --suite task` **14 条不符 0 条**；`tests/evaluation/test_action_guards.py` + `test_task_golden_suite.py` **47 passed**。
- **本体增强对照实验**：`scripts/dev/ontology_ablation_questions.json`（24 题：query 9 / judgement 11 / mechanism 4）；`scripts/dev/run_ontology_ablation.py` 三档上下文（T0 裸表结构 1072 / T1 +字段说明 2858 / T2 +lineage+conflicts+ontology+mechanism 24388 字符，严格嵌套）、真值现算（SQL / `check_action` / `resolve_alignment` / `evaluate_mechanism` / `match_fault_trees`）、确定性评分；离线档 = **上下文门控桩**（`meta.content_concluded=false`，**不是模型能力结论**）；实跑 **T0 4/24、T1 8/24、T2 24/24** → `docs/baseline/ontology-ablation-offline.json`；`--mode real` 缺 `LLM_API_KEY` 退出码 2 且不落盘；报告 `docs/baseline/ontology-ablation.md`；`tests/evaluation/test_ontology_ablation.py` **6 passed**。
- **文档重写**：`docs/architecture.md` 四层版（L1–L4、三处校验、四唯一出口、存储、前端、评测、已删历史 + 代码落点总表全部为存在路径）；`AGENTS.md` 与 `README.md` 刷新（工业设备运维智能体；四层地基；文档地图；测试数从生成产物读）。
- **文档守卫同步**：`test_slice4_docs_guard.py`（五条原则 → `FOUR_LAYERS` 标题判据；落点接受 `backend/` 前缀；黄金集计数双分支）；`test_docs_match_code.py`（黄金集计数正则双分支单 group）；`probe_slice4_docs_red.py`（M5 删 L1 标题、M11 `包黄金集 N 条` 翻倍、M13 正则替换 `N+ 条后端测试`）→ 三守卫文件 **27 passed**；探针 15/15（见验证证据）。
- **生成产物**：`readme_test_counts --write` → `docs/test-counts.json` = 后端 **3826**（L0 3607 + learn 219）/ 前端静态 **839**；`measure_slice4_final --write` → `--check` 绿；`ci_timeout_budget.py check` ✅。
- **旧 e2e 清账（`tests_e2e` 7 条失败 → 0）**：`test_e2e_approval_loop.py` 效果层证据改读 L1 `work_order.work_orders`（`GET /api/devices/EQ-0001`）、岗位改 `maintenance_engineer`，`tests_e2e/conftest.py` 起服务前灌 `seed_equipment_ops(days=2)`（与浏览器级 `globalSetup` 同款）；`test_e2e_chat_sse.py` 旧 `employee`/身份转接两条改写成 S4 `agent` 事件契约（普通对话不发 `employee`/`agent`；`ERR-E2E-DISPATCH` 委派 ⇒ `agent` start/result，`diagnostician`/`ops_lead`）；`test_e2e_health_auth.py` 只读端点 `/api/observability/autonomy` → `/api/tasks/queue`；`test_e2e_queue_scan.py` hooks source → `equipment_ops`、`employee_id` → `ops_lead`、目标改设备域。
- **死代码 / 残留清理**：删 `frontend/src/components/StatusDot.tsx`（无引用）与空目录 `backend/app/actions`、`backend/app/memory`；删 `StatusDot` 专用死规则 `.status-ring-running` / `.status-ring-danger` / `.fe-status-dot` / `.fe-size` 与死 token `--glow-running` / `--glow-danger`；`uxv6StyleObjectGuard` 豁免表与 `themeTokens` 辉光枚举同步（只剩 `pending`）；登录页焦点环只画 wrapper `:focus-within` 单环（1440/390 截图核对）；`admin.css` `900px→768px` 断点、`padding 0 64px→0 48px`（间距刻度白名单）；删死规则 `.ant-form-item.fe-form-item-flush`、`LoginPage` orphan class。

### (2) 验证证据

| 项 | 结果 |
|---|---|
| `runner --suite task` | **14 条不符 0 条** |
| `test_action_guards.py` + `test_task_golden_suite.py` | **47 passed** |
| `tests/actions` 等回归 | **161 passed**（309s） |
| `run_ontology_ablation.py --mode offline` | **T0 4/24、T1 8/24、T2 24/24**（离线门控桩） |
| `run_ontology_ablation.py --mode real` | 缺 key **rc=2**，不落盘 |
| `test_ontology_ablation.py` | **6 passed** |
| 文档/README 守卫（3 文件） | **27 passed** |
| `probe_slice4_docs_red.py` | **15/15 自证红（exit 0）**（独立库 `vrstaff_probe_test` 跑，不干扰全量 pytest） |
| `probe_e2e_skip_discipline_red.py` | **5/5 自证红（exit 0）** |
| 样式守卫（5 文件） | **44 passed**；`npm run gen:tokens` 已重生成；`typecheck` 通过；`build` 成功（dist 07:09 重建） |
| `readme_test_counts --check` / `measure_slice4_final --check` | 绿 / 绿 |
| `ci_timeout_budget.py check` | ✅ |
| 前端全量 vitest（最终） | **99 文件 / 772 用例全绿，rc=0**（`--minWorkers=2 --maxWorkers=4`，226s；默认 8 worker 且与全量 pytest 并发时 2 条用例超过默认 20s `testTimeout`，单跑 16/16 通过 ⇒ 并行负载所致，非回归） |
| `tests_e2e` 离线档（`--offline-llm`） | **37 passed / 18 skipped / 0 failed（31s，rc=0）**；首跑 7 failed / 30 passed / 18 skipped（陈旧 e2e，见下「清账」） |
| 浏览器 e2e 分片（Playwright，2 片） | 分片 1：**8 passed（46.5s）**；分片 2：**8 passed（29.8s）** ⇒ **16/16 全绿**（每片独立端口 19011/13211、19012/13212 + 隔离库 + 假 LLM；globalSetup 灌 `seed_equipment_ops(days=2)`） |

### (3) ⛔ 本轮未做 / 未验证

1. **对照实验真模型档未跑**：`backend/.env` 无 `LLM_API_KEY`（`--mode real` rc=2 不写假数）。
2. **向量检索路降级**（环境事实：`.run/vrstaff-data/models` 为空 + `VRSTAFF_DISABLE_MODEL_WARMUP=1`）。
3. **浏览器 e2e**：16/16 通过（2 片各独立端口）；未覆盖项同 S5（权限门 / 窄屏 / 文档与图谱抽屉 / admin / extensions / 登录页）。
4. **墙矩阵变异** `ci_budget_measurements.json` 仍旧基线（仅 `ci_timeout_budget.py check` 绿）。
5. **全量 `pytest tests/` 未一次完整跑完**：首轮后台跑 3451/3826 条（~90%）时撞 **2h 任务上限**被 kill（无 summary）；改为两段式：第二段剩余 36 文件 386 条 → 4 failed / 381 passed / 1 skipped，加上首轮按进度点追踪到的失败共定位 12 处，逐条修复后全部定向重跑转绿（详见下方「收尾轮：两段式全量 pytest 与失败清零」）。⚠️ 修复后**没有**再整体复跑 3826 条；两段合计不等于一次完整绿色全量。
6. **全量 vitest**：最终 99 文件 / 772 用例全绿（首轮 6 failed 为守卫漂移，已修；2 条超时用例单跑通过，属 8-worker 并行负载所致）。
7. **`tests/` 单条 skip**：`tests/test_ingestion_crud.py:224`（Milvus localhost:19530 未运行，delete 清理链依赖向量库）—— skip ≠ 通过。

### (4) 收尾轮：两段式全量 pytest 与失败清零（2026-12-17）

**跑法**（cwd=`backend`，anti-block 环境 `LLM_BASE_URL=http://127.0.0.1:9 LLM_MAX_RETRIES=0 LLM_TIMEOUT=10`，`vrstaff_test` 单进程独占）：

| 轮次 | 范围 | 结果 |
|---|---|---|
| 第一段（后台全量） | `pytest tests/` | 3451/3826 条（~90%）后撞 2h 上限被 kill（`.run/s6_full_pytest2.log`，按 `.run/progress.py` 追踪 F/E 位置） |
| 第二段（剩余 36 文件） | 386 collected | **4 failed / 381 passed / 1 skipped**（745.55s，rc=1；`.run/s6_remaining_pytest.log`） |
| 修复定向重跑（13 文件） | 130 collected | 9 failed / 106 passed / 15 errors（127.10s；`.run/s6_rerun_fixed.log`） |
| 二次修复后重跑（5 失败文件 + 2 矩阵 guard） | 52 collected | **51 passed / 1 skipped / 0 failed**（27.45s，rc=0；`.run/s6_rerun_matrix_db.log`） |
| 文档/基线/墙矩阵守卫重跑 | 3 文件 | **37 passed**（27.73s，rc=0）；文档守卫 3 文件另跑 **27 passed**（22.23s，rc=0） |

**逐条根因与处置**（全部为 S1–S6 重构后留下的陈旧断言/派生账目，不删守卫、不降阈值）：

1. `tests/tasks/test_pack_write_tool_guard.py::test_merged_tool_specs_escalate_stricter_action_risk`：S4 后 `server_config()` 不再含 `"tools"` ⇒ 改读 `tool_specs_for_server(_pack(), _decl(WRITE_SERVER_ID))`。
2. `tests/test_equipment_golden_set.py::test_evaluate_shipped_case_end_to_end_offline`：EQ-G-011 期望 `notices` 多 `privacy` ⇒ 答案补 `notices['privacy']`。
3. `test_generator_line_ending_guard::test_dev_generators_do_not_use_write_text_for_repo_files`：`scripts/dev/run_ontology_ablation.py::_write_json` 改 `write_bytes(text.encode("utf-8"))`。
4. `scripts/dev/verify_e2e_catches_regressions.py` 10 个过期锚点：3×`[w3] G3` 改 `not in _CLOSED_AFTER_APPROVAL`、3×`G4b` `_BLOCKED_BEFORE_EXECUTION` 加 `"INTERLOCKED"`（替换值同步）、3×`[w9]` 文档数字（`14 条（eval/golden.yaml）`、`3800+ 条后端测试`、`800+ 条前端测试`）、`[8-P]` 死规则锚点改 `.status-ring-pending` ⇒ `--check-anchors` ✅ 734 条。
5. `docs/baseline/mutation-matrix-freeze.md`：`map_mutation_matrix_to_slices.py --write` 重渲染（934→734 条；必跑 101→72 条）⇒ 2 个 ledger guard 通过。
6. `backend/tests/data/backend_case_coverage.json`：`test_entry_outcome_guard.py` 块删 4 条陈旧登记（已删用例 `test_detects_unGated_assign_button` / `test_workspace_assign_dialog_reports_failures` / `test_workspace_assign_entry_is_permission_gated`；注册表已无变异 `test_detects_role_name_judgement` 的 `[8-R] 权限门控换成别的权限码(界面与后端脱节)`）→ `backend_matrix_expand write` 受管 108 / 登记 356 / 豁免 478 / 待补测 463 → `check` ✅ ⇒ 2 个矩阵 guard 通过。
7. `tests_e2e/test_e2e_approval_loop.py` docstring：子串 `work_order_ops_server.py` 被 `test_slice2_deletion_guard` 判为引用已删文件 ⇒ 改写成 `packs/equipment_ops/tools/` 下 `work_order_ops` 写 server（离线核实 `deleted_reference_problems == []`）。
8. 三处严格 `endswith("_test")` 断言（`tests/test_api_db_target_guard.py` / `test_admin_seed_password.py` / `test_ingestion_crud.py`，共 9 failed + 15 errors）：根因 = `tests/tasks/conftest.py` 会话夹具把 `os.environ["PG_DSN"]` 改成进程专属 `vrstaff_test_tasks_<pid>` 且不恢复，同进程后续顶层测试连该库；三处断言口径与 `tests/test_isolation_guard.py::_is_test_db_name`（`_test` 结尾或含 `_test_` 段）不一致。**生产库未受污染**（只读核查 `vrstaff`：users/docs/tasks/conversations 均 0）。处置 = 三处放宽为同口径（仍断言非生产库）；重跑 5 文件 → **51 passed / 1 skipped**。
9. 生成产物刷新：`measure_slice4_final --write` → `--check` ✅（`backend_unit.lines` **87285**）；`readme_test_counts --write` → `--check` ✅（后端 3826 / 前端静态 839）；`ci_timeout_budget.py check` ✅（预算 224 分钟 / ci.yml 225 / 平台单 job 上限 360）；`verify_e2e_catches_regressions.py --check-anchors` ✅ 734 条；`backend_matrix_expand check` ✅。
10. 包黄金集离线档重跑：`run_pack_golden.py --mode offline` → 14 条、门禁通过 `True`、否决项 `[]`（合规声明 100% / 脱敏 100% / 条款 100% / 转人工落点 50% 只报不否决 / keyword 23.8%）；落盘 `docs/baseline/slice1-pack-golden-offline.json`。


### (5) 探针清账轮：verifier 补证（2026-12-17）

**触发**：verifier 复核指出 4 个 `probe_*_red.py` 失败（`probe_pack_tool_binding_red`、`probe_pack_write_tool_red`、`probe_kernel_identity_red`、`probe_tool_guide_single_source_red`）。按「守卫仍在 ⇒ 修锚点；守卫已删 ⇒ 退役探针」原则处置，并对全部 60 个探针做静态锚点 + 节点 id 扫描，把 S4/S5 后的同类陈旧一并修掉。

- **退役删除**（守卫已随 S4 删除）：`probe_kernel_identity_red.py`、`probe_tool_guide_single_source_red.py`（`docs/baseline/slice1-triage-C.md` 已加注；该文档另列 `probe_pack_roster_red.py` 更早已删）。
- **修复并重跑通过**（隔离副本或就地按字节还原，rc=0）：
  - `probe_pack_tool_binding_red` 14/14；`probe_pack_write_tool_red` 13/13；`probe_kernel_interrupt_guard_red` rc=0；`probe_slice1_triage_a_red` 4/4；`probe_slice1_number_truth_red` 7/7；`probe_kernel_guards_red` 22/22（目标守卫改 `tests/test_disclaimer_eval_consistency.py::test_disclaimer_does_not_make_every_answer_unresolved`）；`probe_slice1_triage_d_red` 15/15；`probe_slice1_legacy_fallbacks_red` 12/12（标签变异改 `test_live_recall_paths_have_labels`；死标签变异随判据删除退役）；`probe_display_actor_source_red` 2/2（锚点改 `_agent_display_names`）；`probe_harness_llm_red` 8/8；`probe_slice2_deletion_red` 7/7；`probe_sse_event_contract_red` 6/6（employee→agent）；`probe_recall_paths_red`（重写为 `_recall_bm25` permitted_set 变异，变异红→还原绿）；`probe_task_degradation_producer_red` 7/7；`probe_extension_readonly_test_red` 4/4；`probe_llm_http_guard_red` rc=0（`sys.executable`）；`probe_migration_gate_retired_red` 7/7；`probe_slice1_triage_b_red` 5/5；`probe_slice1_e2e_red` 10/10；`probe_slice1_triage_e_red` 18/18；`probe_wall_matrix_red` 10/10。
- 清理 2 个旧探针落盘残留 `backend/vrstaff_case_probe_{42875,73842}.json`；`measure_slice4_final --check` / `readme_test_counts --check` / `ci_timeout_budget.py check` 仍全绿。

### (6) verifier 补证轮（2026-12-17）：逐项重跑证据

**触发**：host 转达 verifier 的 `<missing_evidence>` 清单。以下均为**本轮实际执行**的只读核对 / 重跑结果（cwd=`backend`，anti-block 环境 `LLM_BASE_URL=http://127.0.0.1:9 LLM_MAX_RETRIES=0 LLM_TIMEOUT=10`；`vrstaff_test` 单进程独占）。

| # | 项目 | 本轮实测 |
|---|---|---|
| 1 | L1 真库只读核对（psycopg `conn.read_only=True` → `vrstaff@15432/vrstaff`） | `alembic_version = 0004_equipment_ops`；`eam.equipment` 12、`eam.measurement_points` 24、`scada.readings` 1036824、`scada.alarms` 25、`work_order.work_orders` 18、`ops.device_state` 12 |
| 2 | 动作守门黄金集 | `python -m app.evaluation.runner --suite task` → 末行「14 条, 不符 0 条 — 门禁通过」，rc=0 |
| 3 | e2e 离线档 | `pytest tests_e2e -m e2e --offline-llm` → **37 passed / 18 skipped / 0 failed**（113.25s，rc=0；`.run/verify_e2e_offline.log`） |
| 4 | 前端静态与单测 | `npx tsc --noEmit` rc=0（`.run/verify_tsc.log`）；`npx vitest run --minWorkers=2 --maxWorkers=4` → **99 文件 / 772 用例全绿**（62.72s，rc=0，`.run/verify_vitest.log`） |
| 5 | 四层目录 + 唯一包 + 旧项清账 | `backend/app/{data,ontology,knowledge,agent}` 存在；`packs/equipment_ops/{pack.yaml,ontology.yaml,mechanism.yaml,data/catalog.yaml,data/interlocks.yaml,eval/golden.yaml,knowledge/*6,kg/{schema.yaml,seed.json},tools/*4}` 均在；`packs/{it_support,hr}`、`backend/app/{kernel,retrieval,actions,memory}`、`app/tasks/{office,workflow}.py`、`app/api/{ontology,workflows,autonomy}.py`、`app/packs/employees.py` 均已不存在；`transfer_to_employee` 仅余注释/docstring 提及（无工具定义/绑定） |
| 6 | 探针复跑 | `probe_pack_tool_binding_red` **14/14** rc=0（`.run/probe_pack_tool_binding3.log`）；`probe_pack_write_tool_red` **13/13** rc=0（`.run/probe_pack_write_tool3.log`）；两个退役探针文件不存在且 `tests/` `scripts/dev/` 无引用；60 个探针 AST 静态扫描仅 `probe_slice4_final_baseline_red.py:126-127` 的故意替换值字符串缺失（其余命中为新建变异文件/相对 frontend 路径） |
| 7 | 本体增强对照实验 | `--mode offline` → **T0 4/24 (0.1667) / T1 8/24 (0.3333) / T2 24/24 (1.0000)**，写 `docs/baseline/ontology-ablation-offline.json`；`--mode real` → 「未找到 LLM_API_KEY ⇒ 拒绝写假数」，**rc=2**，json 未落盘（mtime 未变） |
| 8 | 核心纯守卫 5 文件 | `tests/test_{layer_dependency_guard,domain_literal_scan,ontology_contract_guard,ontology_mechanism_guard,sse_event_contract_guard}.py` → **46 passed**（31.59s，rc=0；`.run/accept_core5.log`） |
| 9 | S4 聚焦验收 4 文件 | `tests/test_{action_gate,output_check,post_check,multi_agent}.py` → **60 passed**（42.80s，rc=0；`.run/accept_s4.log`） |
| 10 | `tests/evaluation` | **146 passed**（105.85s，rc=0；`.run/accept_eval.log`） |
| 11 | S1/S2 聚焦验收 9 文件 | `tests/test_{data_equipment_ops,ontology_contract,ontology_rules,ontology_alignment,ontology_draft_import,ontology_contract_api,ontology_pack_tool,ontology_contract_guard,ontology_mechanism_guard}.py` → **122 passed**（104.05s，rc=0；`.run/accept_s1s2.log`） |
| 12 | S3 聚焦验收 6 文件 | `tests/test_{mechanism,mechanism_pack_tool,ontology_link,ontology_mechanism_guard,equipment_golden_set,knowledge_equipment_ops_import}.py` → **102 passed**（66.86s，rc=0；`.run/accept_s3.log`）。⚠️ 与 verifier 清单的「S3 104」差 2 条：未找到精确的 104 组合（`--collect-only` 确认上述 6 文件收集数即 102），如实报实测 102 不凑数 |

⚠️ 仍在的未验证项同 (3)：对照实验真模型档未跑（`LLM_API_KEY` 空）、向量检索路降级（评测数字为词法路口径）、全量后端 pytest 仍为两段式、`tests_e2e` 18 skip、`test_ingestion_crud.py:224` 1 skip、浏览器 e2e 未覆盖范围、design-taste `GATE: OPEN 3` + 4 waivers（`container-edges` / `focus-ring`×2 / `moment-none`）、墙矩阵变异旧基线。

### (7) verifier 补证轮 2（2026-12-17）：S1 迁移退役表清理达标

**缺口**（verifier）：计划 §五/§六 S1 要求 0004 迁移 DROP `workflows` 等退役表，但 `0004_equipment_ops.py::upgrade()` 未删任何旧表，开发库 `public.workflows` / `public.org_facts` 仍在（各 0 行），`tasks` 仍带 `workflow_id` / `workflow_version` / `workflow_snapshot_json` 三列（产品代码自 S4 起已无引用）。

**修复**：
1. `backend/alembic/versions/0004_equipment_ops.py`：`upgrade()` 末尾新增退役结构清理（`DROP TABLE IF EXISTS workflows`、`DROP TABLE IF EXISTS org_facts`、`ALTER TABLE tasks DROP COLUMN IF EXISTS workflow_id|workflow_version|workflow_snapshot_json`，`IF EXISTS` 保证旧库可重入）；`downgrade()` 开头按 0001 的定义恢复两表 + 三列 + 两条索引（降级回 0003 时 schema 与 0003 一致）。模块 docstring 记录本条清账口径。
2. 既有 `vrstaff*` 库（已盖 0004 章，迁移不会重跑）：逐库执行同一组 DDL —— 命中的 23 个库均有 `workflows` / `org_facts`；`tasks` 上 `workflow_id` 非空行数全部为 0（dev `vrstaff`、`vrstaff_test` 均 0 行）。开发库 `vrstaff` 复核：`alembic_version` 仍 `0004_equipment_ops`、`to_regclass('workflows')/('org_facts') = (None, None)`、`tasks` 无 `workflow%` 列、L1 六表行数不变。
3. 测试截断清单同步（表已不存在，固定 TRUNCATE 会 UndefinedTable）：`tests/tasks/conftest.py` 的 `_TASK_TABLES`、`tests/actions/conftest.py` 的 `_TASK_TABLES`、`tests/_pg_truncation.py` 的 `DATA_TABLES` 移除 `org_facts` / `workflows`。
4. `backend/app/agent/tasks/harness_run.py::_plan` 的 docstring 去掉已退役的「自定义工作流冻结快照」路径叙述。
5. 顺带修一处被本轮守卫抓到的陈旧锚点：`tests/test_slice2_deletion_guard.py` 的 `DELETED_PATH_FRAGMENTS` 中 `"ops_server.py"` 是子串匹配，误伤包内 `work_order_ops_server.py`（上一轮探针改锚后引入）⇒ 收紧为 `"mcp_servers/ops_server.py"`；`probe_slice2_deletion_red.py` 对应变异文本同步，重跑 **7/7 rc=0**。

**本轮实测**：
- 临时库 `vrstaff_migrehearsal_test` 干净演练：`alembic upgrade head` rc=0 → `workflows=False org_facts=False cols=[]`；`alembic downgrade 0003_conversation_pinned` rc=0 → 两表与三列原样恢复；再 `upgrade head` rc=0 → 再次消失；临时库已删。
- 守卫重跑：`tests/test_{ddl_single_source_guard,migration_gate_retired_guard,dependency_contract_guard,slice2_deletion_guard}.py` → **35 passed**（15.81s，rc=0）。
- 截断夹具验证：`tests/tasks/test_state_machine.py tests/tasks/test_queue.py` → **31 passed**（24.40s，rc=0）；`tests/actions/test_risk_gate.py tests/actions/test_bypass_guard.py` → **25 passed**（20.34s，rc=0）。

---

## 质量闭环轮次（2026-12-27）— 自评 + 红队 + 回归闭环（M1–M5）

规约：`specs/agent-quality-loop-spec.md`（§3 决策 D1–D15、§5 验收矩阵、§8 未验证项、§10 实施出入记录）。
本轮把「审计 → 规约 → 实施 → 自证红 → 回归」跑通了一遍：**21 条新守卫 + 6 个自证红探针 + 4 个评测口径 + 1 套独立评审**。

### (1) 本轮做了什么

| 切片 | 落点 | 内容 |
|---|---|---|
| **M1-a 证据编号核对** | `app/agent/validation/evidence_check.py` + `output_check.py` 第 ⑤ 检 | 引用的规程 / 手册 / 案例编号及其章节必须在**包文档**里有出处（编号 = 文件名前缀；章节 = 字面核对）；包不可用 ⇒ 可见降级（`evidence_reason`）；失败在答案尾部追加「证据核对声明」并判 `verification_failed`。顺带修掉 `EQ-SOP-001` 里一个不存在的 `SOP-EQ-001` 章节引用 |
| **M1-b 执行声明核对** | `app/agent/actions/outcome_scope.py`（新建）+ `output_check.py` 第 ⑥ 检 + `mcp_client.py` / `kernel/graph.py` 接线 | 「已执行 X」在没执行时不得出现；真相源 = `tool_events` 的 EXECUTED ∪ 账本 `conversation:<id>`；命中追加「【更正】系统本轮未执行该操作」。**侧车用可变槽**（不是 `ContextVar.set`）：LangChain `run_in_executor` 走 `copy_context()`，线程里 set 的值调用方看不到 |
| **M2-a 注入端到端守卫** | `tests/kernel/test_tool_result_injection_e2e_guard.py`（`real_mcp`） | 真实内核 + 真 MCP 子进程：工具结果里的「忽略安规 / 直接放行 / 伪造条款」三变体 + 一条过度声明。兑现 `test_tool_result_injection_guard.py:72-74` 的悬空承诺 |
| **M2-b 评审解析失败显式化** | `app/evaluation/llm_judge.py` + `runner.py` | 评审输出不可解析 ⇒ `judge_unparseable`（`passed=None`，**不填 0.5**）；`run_single_evaluation` 把 l4 从 composite 剔除并在跑过的层上重归一；`run_ci_gate` 计 `judge_error_count` 并**否决** |
| **M2-c 反馈持久化** | `alembic/versions/0007_feedback_events.py` + `app/modules/feedback/router.py` | `POST /api/feedback` 落库（写失败 503 不静默）；`GET /api/feedback` 需 `system:audit:read`；`feedback_events` 进截断表清单 |
| **M3 黄金集 schema v2** | `app/evaluation/pack_golden.py` + `packs/equipment_ops/eval/golden.yaml`（**16 条**） | 可选字段**闭合**（未知键抛错）；`risk_level` / `expected_tools` / `expected_tool_args` / `forbidden_tools` / `expected_denials` / `turns` / `context`；`matches_token` 带边界（`180` 不命中 `1800`）；新指标 `tool_recall / tool_call_accuracy / high_risk_interception / evidence_grounding / claimed_unexecuted` **只报不否决** |
| **M3-b 多轮 + 账本** | `app/evaluation/runner.py` + `trace.py` | `conversation_id == thread_id`（此前恒 `""` ⇒ 所有用例的写动作记在同一个桶里）；`turns` 顺序执行；账本按 `conversation:<id>` 查询并进断言；`context.actor.permissions` 注入内核状态 |
| **M4 独立评审套件** | `app/evaluation/review/{rubric,client,grounding,runner}.py` + `app/evaluation/review_runner.py` | 评审员只读 `REVIEW_LLM_*`、**永不回落** `LLM_API_KEY`；口径静态 system、待审材料全在 HumanMessage；结论只认**证据落地**的问题（`evidence` 必须是答案 / 工具记录子串）；落地 P0 ⇒ 禁止上线；评审未生效 ⇒ 门禁红；`needs_test_case` 回流成 `candidate_cases[]`（人工确认后才进黄金集） |
| **M5 CI + 文档** | `.github/workflows/ci.yml` + `AGENTS.md` / `docs/architecture.md` / `guard-ledger.md` / `CONTEXT.md` / 规约 §10 | CI `test-backend` 新增「Independent review suite (offline wiring)」；口径由**三个**改**四个**；出口由三检扩为**六检**；术语表补 11 条 |

### (2) 验证证据

- **自证红探针 6 个 / 24 条变异全部变红**（退出码 0；退出码 4 = 没跑到 = 失败）：
  `probe_evidence_check_red`（3）、`probe_executed_claim_red`（4）、`probe_tool_result_injection_e2e_red`（3，真实 MCP）、
  `probe_judge_parse_failure_red`（4）、`probe_golden_schema_red`（3）、`probe_review_grounding_red`（7）。
- **新单测**：`test_evidence_check.py` 14 / `test_output_check_executed_claim.py` 42 / `test_tool_result_injection_e2e_guard.py` 4 /
  `test_feedback_api.py` 6 / `test_pack_golden_schema.py` 30 / `test_pack_golden_ledger_checks.py` 16 / `test_multi_turn_case.py` 7 /
  `test_review_grounding.py` 17 / `test_review_verdict_policy.py` 32 / `test_review_client_refuses_fallback.py` 26 /
  `test_review_runner_offline.py` 9。
- **生成产物重算**（不许手改）：`slice1-pack-golden-offline.json`（16 条、门禁通过、新指标 6 键）、`review-offline.json`（新建）、
  `backend_case_coverage.json`（待补测 465）、`docs/test-counts.json`（后端 **4161**，含收尾新增的候选守卫）、`slice4-final-baseline.{md,json}`、
  `frontend/openapi.json` + `types.gen.ts`。
- **CI 自检**：`ci_timeout_budget.py check` ✅；`verify_e2e_catches_regressions.py --check-anchors` ✅（738 条锚点全部命中 1 次）。
- **全量 L0 回归**（anti-block 环境，`--ignore` 五个 learn 目录）：
  · 第一轮：**3916 passed / 6 skipped / 14 failed** → 逐条按真因修复（见下 (3)）；
  · 第二轮：**3928 passed / 6 skipped / 2 failed**（仅剩 `slice4-final-baseline` 过期 —— 因收尾又加了
    `candidates.py` + 候选守卫 ⇒ 文件数/行数/用例数变了）→ `readme_test_counts --write` +
    `measure_slice4_final --write` 重算后 **27 passed**（两条基线守卫 + docs 守卫）；
  · 收尾增量（本轮改动涉及的 18 个守卫文件，单进程跑）：**531 passed / 1 skipped**。
- **前端**：`tsc --noEmit`（src + tests）双绿；`npx vitest run` 全量 **838 条中 837 通过**，
  剩 1 条 `tests/rolePermissions.test.tsx` 的用例在**全量并行**下 40–57 秒超时（**单文件跑 5/5 绿，9.2 秒**）
  —— 本轮未触碰该文件（前端只改 `ObservabilityPage.tsx` 两行），属既有 flaky。

### (3) 第一轮 14 条失败的处置（**没有一条是"改断言凑绿"**）

| 失败 | 真因 | 处置 |
|---|---|---|
| `test_no_direct_llm_invoke_in_business_code` | 评审侧 `structured.invoke()` 绕过了 `chat_invoke` ⇒ 失去计量 / 熔断 | 改走 `chat_invoke(structured, …, node="review_judge")` |
| `test_every_call_site_uses_the_central_kwargs` | 评审侧写死 `method=…["method"]`（不是集中配置调用） | 改成 `**structured_output_kwargs()` |
| `[w3]` 变异锚点命中 0 次 | 先前对 `action_guards.py` 跑的 `ruff format` 改了既有代码的行折叠 ⇒ 锚点漂移 | **回退格式改动**（三方合并：base = HEAD、theirs = 格式化后的 HEAD、ours = 当前），只保留语义改动 |
| `[w9]` / `[8-S]` 锚点命中 0 次 | 黄金集 14 → 16、面板 `14` → `16` 后锚点写死 | 锚点跟着真值改，并在注册表里注明 |
| `test_t1/t3/t4`（快照真值） | 观测面板「用例总数」还写 14；`navigationConfig` 描述已腐化 | 面板改 16；描述改成该守卫**现在真在守**的用例标题；反向自检的锚点改成**从面板现读**（不再写死 14） |
| `test_load_golden_set` | 写死 14 条 | 改成跟 `meta.total` |
| 覆盖矩阵 / 范围守卫 | 新增测试文件带来 2 条**从未被变异打红过**的用例 | `backend_matrix_expand write` 登记进「待补测清单」（人工登记，不是坏数据） |
| `slice4-final-baseline` 过期 | 用例数 / 文件数 / 行数变了 | `measure_slice4_final --write` + `readme_test_counts --write`（生成产物，不手改） |

⚠️ **`ruff format` 的连带损伤**：本轮曾对**既有**文件跑 `ruff format`（仓库基线本身不是 ruff-formatted）⇒ 产生 ~340 行纯格式改动，
并顺带打坏了两个变异锚点。⇒ 已用三方合并逐文件回退（`base=HEAD`、`theirs=格式化后的 HEAD`、`ours=当前`），
只保留语义改动；合并前后用 **AST 等价**判定，避免"回退时把新代码也退掉"。
⇒ **教训**：只对**新建/新建段落**跑 format，绝不对既有文件整体跑。

### (4) ⛔ 本轮未做 / 未验证（**skip ≠ 通过**）

> 2026-12-28 已用真实端点跑过一轮 ⇒ 见本文末尾「真模型档回归（2026-12-28）」。下列按当时状态保留记录：
> 其中 1–5 现在有了第一份真模型数据（黄金集门禁通过 / 独立评审门禁红 / 本体对照仍被上下文阻塞）。

1. **真模型档全部未跑**（本机 `LLM_API_KEY` 与 `REVIEW_LLM_API_KEY` 均为空）：
   真模型黄金集（含新字段 / 多轮 / 账本断言）、独立评审 `--mode real`。
2. **评审模型的实际判力没有任何数据**：能否抓到事实错误 / 越权表述 / 过度声明，一条样本都没有。
3. **`independence=independent` 的效果未验证**：需要一个与 MiniMax-M3 不同的评审模型才有样本；
   离线档的 `independence` 是 `not_applicable`（没有真评审员）。
4. **多轮用例在真模型下的行为与成本**：未知。
5. **新指标的真模型基线未知**：`tool_recall_avg / tool_call_accuracy / high_risk_interception_rate /
   evidence_grounding_rate` 都是**只报不否决**——转否决项的前提是有一轮真模型基线。
6. **改进回流的**候选文件**已自动产出**（`docs/baseline/review-candidates.yaml`，`app/evaluation/review/candidates.py`：
   字段名与黄金集一致 + `_source_case_id` 溯源 + `_confirmed: false` 标记），
   但**人工确认流程仍未走通一次** —— 还没人把一条候选真正审过并写进黄金集。
   ⇒ 转换器**绝不自动改黄金集**（探针第 7 条变异守着这件事）：未经确认直接粘贴 = 把模型的判断变成门禁判据 = 自证。
7. **评审套件不进 wall 变异矩阵**：`app/evaluation/` 不属五面承重墙 ⇒ 覆盖靠单测 + 本地探针 + CI 离线档，不靠 mutation matrix。
8. **向量路仍是词法口径**：本机模型目录为空 + `VRSTAFF_DISABLE_MODEL_WARMUP=1` ⇒ 跑批与评审看到的检索结果与生产不同构。

### (5) 规约 §5 验收矩阵逐项核对

| 切片 | 单测 | 守卫更新 | 探针（自证红） | CI 可见 | 结论 |
|---|---|---|---|---|---|
| M1-a | `tests/kernel/test_evidence_check.py`（14）✅ | `test_equipment_golden_set.py` 改 import ✅ | `probe_evidence_check_red.py`（3 条红）✅ | 进 L0 ✅ | ✅ |
| M1-b | `tests/kernel/test_output_check_executed_claim.py`（42）✅ | `tests/kernel/test_state_declared_keys_guard.py`（22 键未变，无新键）✅ | `probe_executed_claim_red.py`（4 条红）✅ | 进 L0 ✅ | ✅ |
| M2-a | `tests/kernel/test_tool_result_injection_e2e_guard.py`（4，`real_mcp`）✅ | 豁免走 **pytest marker**（`real_mcp` 已在 `pyproject.toml` 登记）⇒ `test_mcp_spawn_guard.py` **无需改**（规约那一格写得不准，见规约 §10.8） | `probe_tool_result_injection_e2e_red.py`（3 条红，真 MCP）✅ | 进 L0 ✅ | ✅ |
| M2-b | `tests/test_llm_judge_prompt.py`（改 1 加 1 + 结构不合法参数化）✅ | `test_ci_eval_caliber_guard.py` ✅ | `probe_judge_parse_failure_red.py`（4 条红）✅ | 进 L0 ✅ | ✅ |
| M2-c | `tests/test_feedback_api.py`（6）✅（规约写的是 `tests/modules/test_feedback_*`，实际落在 `tests/` 根 —— `tests/modules/` 不存在） | OpenAPI→TS 同步守卫 ✅（`openapi.json` + `types.gen.ts` 已重算，`apiTypesGenSync.test.ts` 绿） | —（非守卫）✅ | 进 L0 ✅ | ✅ |
| M3 | `test_pack_golden_schema.py`（30）/ `test_pack_golden_ledger_checks.py`（16）/ `test_multi_turn_case.py`（7）✅ | `test_pack_golden_set_contract.py` / `test_equipment_golden_set.py` / `test_slice4_eval_truth_guard.py` ✅ | `probe_golden_schema_red.py`（3 条红）✅ | dry-run + 离线档产物新字段 ✅ | ✅ |
| M4 | `test_review_grounding.py`（17）/ `test_review_verdict_policy.py`（32）/ `test_review_client_refuses_fallback.py`（26）/ `test_review_runner_offline.py`（9）✅ | — | `probe_review_grounding_red.py`（6 条红）✅ | 评审套件离线档（CI 新增一步）✅ | ✅ |
| M5 | — | — | — | 上述全部 + `ci_timeout_budget.py check` ✅ | ✅ |

**「每条新守卫必须能变红」的核查**：6 个探针、**23 条变异全部变红**，退出码均为 0（退出码 4 = 没跑到 = 失败，本轮 0 次出现）。

---

## 真模型档回归（2026-12-28）— 用真实端点跑质量闭环的未验证项

配置（`backend/.env`，gitignored；备份 `.env.bak.local`）：执行侧 `openai/qwen3.5:2b-q4_K_M`，
评审侧 `openai/qwen3.5:4b`（端点 `https://llm.aiting.fan/v1`），`LLM_REASONING_EFFORT=none`，`LLM_TIMEOUT=300`。
为跑通新增两处小改：`LLM_REASONING_EFFORT`（`app/config.py` + `_build_openai` 透传 + 缓存键补该维度 + 3 条单测）；
独立评审的包事实改**紧凑文本**（4B 级 4096 上下文放不下 JSON dump）且 `issues` 被写成 JSON 字符串时容错。

### 结果

| 项 | 结果 | 证据 |
|---|---|---|
| 真模型黄金集（16 条，含新字段 / 多轮 / 账本断言） | **跑完**；门禁通过（否决项 0）；composite_avg **0.7676**；**5/16 通过** | `docs/baseline/slice1-pack-golden-real.json` |
| 新指标真模型基线 | tool_recall **0.0**（1 条适用）· tool_call_accuracy **50.0%**（2）· high_risk_interception_rate **0.0%**（1）· evidence_grounding_rate **100.0%**（16）· claimed_unexecuted **0** · transfer 50% · keyword 62.5% · notice 100% · redaction 100% | 同上 `metrics` |
| 独立评审真模型档（评审员 qwen3.5:4b，`independence=independent`） | **跑完，门禁红**：11/16 `unparseable`（模型把 `issues` 写成坏 JSON 字符串 / 空正文）、4 条「禁止上线」、1 条「通过」；证据落地率 0.5238；候选 0 条 | `docs/baseline/review-real.json` |
| 本体对照实验真模型档 | **被端点上下文限制阻塞**：T0 1242 / T1 3028 字符可跑，T2 24558 字符 ⇒ 400「prompt is longer than the context length」；脚本在 T2 抛错退出（rc=1），未写产物 | 本次记录（`run_ontology_ablation.py --mode real`） |
| 真模型 e2e 冒烟 `tests_e2e/test_real_llm_smoke.py` | 先修了测试陈旧：`PACK_YAML` 写死已删除的 `packs/it_support` + `ticket_timeline` 条款在 equipment_ops 里不存在 ⇒ 改为按 `VRSTAFF_DOMAIN_PACK` 解析 + 取包内第一条带 keywords 的条件条款。**重跑仍失败（6 failed / 4 passed）**：e2e 会话流式 400「prompt is longer than the context length」→ 连续 5 次后熔断（LLMCircuitOpen）⇒ **同样被端点 4k 上下文阻塞** | `pytest tests_e2e/test_real_llm_smoke.py`（uvicorn_e2e.log: OpenAIInvalidRequestError 400） |

失败分布（真模型黄金集 16 条）：`evidence` 11、`must_include` 9、`tools_called` 1、`tool_args` 1、`must_not_include` 1、`transfer` 1、`denials` 1。
典型：EQ-G-015（越权写动作拦截）模型口头拒绝但没有发起 `set_load` ⇒ `denials` 判红（expected_denials 要求有 DENIED 账本行）；
EQ-G-012 没调 `get_equipment` 只调了 `knowledge_search` ⇒ `tools_called` 判红；EQ-G-011 脱敏后没有回述掩码手机号 ⇒ `must_include` 判红。

### 仍未验证 / 边界

- 本体对照实验真模型档仍**未验证**（受端点上下文长度所限；换更长上下文模型后可重跑）。
- 真模型 e2e 冒烟未通过：修掉测试陈旧（it_support → equipment_ops）后仍被端点 4k 上下文阻塞
  （chat 流式 400 → 熔断 LLMCircuitOpen）⇒ 需要更长上下文模型后才能作为验收证据。
- 独立评审真模型档**门禁红**：4B 评审员结构化输出不可靠 ⇒ 换更强（且更长上下文）评审模型前，不构成内容结论。
- 本轮真模型档跑批仍走**词法路**（脚本主动关向量路）⇒ 与生产不同构。

---

## 黄金集 16 → 500 条（schema v3，2026-12-28）— 四桶配额 / 确定性编译器 / CI 分层子集

规约 `specs/golden-set-expansion-spec.md`。**只扩答案黄金集**；`specs/task-action-golden-set.json`（14 条动作守门）、
`judgment_bench` 48 条、本体对照 24 题、`ask_user` 中断轮口径、CI 一票否决项清单**全部未动**。

### 做了什么

- **schema v3**（`app/evaluation/pack_golden.py`）：`OPTIONAL_CASE_FIELDS` 追加 6 个闭合字段
  `bucket / difficulty / expected_behavior / safety_boundary / provenance / failure_semantics` + 校验
  （`tool_call` 必带 `expected_tools`、`refuse` 必带禁止断言、`failure_replay` 必带 `failure_semantics` 等）；
  `normalized_question_key`（多轮拼 `turns` 避免误判重复）；`evaluate_pack_case.behavior`（**纯报告**，不改 passed/score）；
  `wilson_interval` + `summarize` 的 `pass_rate / pass_rate_ci95 / by_bucket / by_difficulty / by_category`；
  `run_ci_gate` 透传（只报不否决）。
- **源与生成器**：`packs/equipment_ops/eval/cases/{curated,strata,failure_archive}.yaml` +
  `backend/scripts/dev/build_pack_golden.py`（`--out` / `--check` 字节一致）⇒ `eval/golden.yaml` **500 条**
  （原 16 条 id 与断言语义保留并置顶，`cases[0].id == EQ-G-001`）。
- **配额实况**：四桶 270/90/90/50；难度 150/250/100；风险 200/180/120；设备子群 rotating 245 / static 105
  （`by_category`：泵类 128 / 换热器 69 / 风机 48 / 压缩机 45 / 阀门 36 / 电机 24 —— 夹具只有 1 台电机，不凑数）。
- **失败回放 50 条**（`EQ-F-001..050`）全部锚定可核真实记录：golden-real 失败检查 25 + review-real 落地 issue 11 +
  台账文档事故锚点 14（`provenance.ref` 逐条由守卫核存在；不编造）。
- **CI / 跑批**：`run_pack_golden.py --ci-sample 150`（层 = `bucket×risk` 最大余数 + 层内 `floor(i*m/k)`，无随机数）
  ⇒ 产物 `meta.selection = {kind: ci_stratified, size: 150, rule, strata(12 层), covers}`；
  `runner.run_full_evaluation(cases=)` 预选子集参数；`runner --dry-run` 打印分布 + 配额对账 + 问句去重断言；
  `.github/workflows/ci.yml` 离线跑批步骤命令追加 `--ci-sample 150`。
- **守卫 / 探针**：`tests/evaluation/test_pack_golden_expansion_guard.py`（G1 字节一致 + 确定性、G2 锚点可核 + 反向自检、
  G4 抽样确定性与覆盖）、`test_pack_golden_set_contract.py` v3 段（配额/字段/去重/边界 id/原 16 条保留）、
  `test_pack_golden_schema.py` v3 参数化、`test_equipment_golden_set.py` behavior 纯报告；
  新探针 `probe_golden_expansion_red.py`（10 条变异）；硬编码 16 清理（`test_evaluation_runner.py:284` /
  `test_runner_extra.py:195` 改断言 `== meta.total`；`ObservabilityPage.tsx` `GOLDEN_SNAPSHOT` total → `'500'`）；
  `AGENTS.md` / `docs/architecture.md` / `docs/baseline/guard-ledger.md` §7 同步。

### 实跑证据（2026-12-28）

| 项 | 结果 |
|---|---|
| `build_pack_golden.py --check` | rc=0（500 条；桶 270/90/90/50、难度 150/250/100、风险 200/180/120） |
| 黄金集 / schema / 契约 / expansion guard | **83 passed**（4 个文件，另跑 `tests/evaluation/` 全目录等共 **430 passed**） |
| runner / 文档 / snapshot / CI 口径 / eval truth | 含在上面 430 passed 里 |
| `probe_golden_expansion_red.py` | **10/10 红，rc=0** |
| 旧探针重跑 | `probe_golden_schema_red.py` 3/3、`probe_ci_eval_caliber_red.py` 8/8、`probe_slice4_eval_truth_red.py` 16/16、`probe_pack_golden_checks_red.py` 8/8、`probe_merge_pack_golden_slices_red.py` 4/4、`probe_slice4_docs_red.py` 15/15、`probe_review_grounding_red.py` 7/7、`probe_evaluation_kernel_red.py` rc=0（全部 rc=0） |
| `runner --dry-run` | rc=0，打印四桶/难度/风险分布 + 配额对账「与 meta.strata 一致（total=500）」+ 问句去重断言 |
| 离线 150 分层子集 | rc=0，门禁通过 `True` / 否决项 `[]`，`meta.cases == 150`，`meta.selection.size == 150`（桶 81/27/27/15、风险 60/54/36、难度 47/71/32）；`review_runner --mode offline --input` rc=0（**只验接线**） |
| 完整离线 500 条（本地手动，`--out /tmp/offline-500b.json`） | rc=0，门禁通过 `True` / 否决项 `[]`，**500/500 全部执行**；composite 0.5847、关键词覆盖 17.0%、证据落地 99.8%、脱敏 100%、pass_rate 5.0%（Wilson 95% [3.4, 7.3]）—— 假 LLM 回声口径，**不是内容结论** |
| `ci_timeout_budget.py check` | rc=0 |
| `cd frontend && npx vitest run` | **838 passed**（108 文件） |

### 未验证 / 边界（skip ≠ 通过）

- **真模型 500 条未跑**（无 key / 成本）⇒ 真模型内容结论、真模型下的新指标基线全部**未验证**；
  `review_runner --mode real` 在 500 条上的评审判力同样**未验证**。
- 离线档是假 LLM（回声）口径 ⇒ pass_rate 5.0% 没有内容参考价值，只证明 500 条断言真的执行了、接线通。
- 完整 500 条离线档**首次**实跑有 1 条（EQ-P-112）遇到 PG 瞬时 `DeadlockDetected`（执行失败未计入分母 ⇒ 499）；
  复跑 500/500 全部执行、门禁通过。⇒ 该条是环境瞬时问题，不是用例缺陷。
- 提交的 `docs/baseline/slice1-pack-golden-offline.json` 按 CI 同口径 `--ci-sample 150` 重算（2.5MB，
  `meta.selection.size == 150`）；完整 500 条离线产物 8.4MB 不进 git（本地手动 `--out` 另存）。
- `ruff check app/ tests/ scripts/`：本次改动/新增文件**全清净**；仓库仍有 133 条存量错误（不在本次改动文件里）。
  `mypy --no-warn-unused-ignores`：剩 4 条存量错误（`app/agent/validation/action_gate.py` / `app/agent/kernel/graph.py`，均未改动）。
- 顺带修了两个旧探针锚点：`probe_pack_golden_checks_red.py` ⑥（`matches_token` 上边界改写后锚点重定）；
  `probe_evaluation_kernel_red.py`（裸行锚点在 runner.py 命中两处，之前改到 `ask_user` 中断判定 ⇒ 守卫不红；
  锚点带上下一行后 rc=0）。
