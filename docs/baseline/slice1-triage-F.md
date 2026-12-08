# 切片 1 测试分诊 · 桶 F（旧编排遗留守卫）

> 作业书：`specs/anthropic-alignment-refactor-spec.md`（决策 5/6/9/10/11/42/48/66~83）+ `docs/adr/0005..0007`
> 分诊口径：`docs/baseline/guard-ledger.md` §2.2 三条
> ① 守的不变量随功能没了 ⇒ **R1 删**（并写清为什么随功能没了）
> ② 不变量还在、只换了落点 ⇒ **R2 改写移植**（不许弱化断言）
> ③ 已被别的守卫覆盖 ⇒ **R1 删**（并写清谁覆盖）
> 本桶清单：8 个测试文件（`backend/tests/` 根 8 个），基线 **19 failed / 125 passed / 1 skipped**

**结论速览**：R1 删 **14 条用例** · R2 改写 **5 条用例**（另**新增 8 条**）· 其余 R3 保留不动。
处置后本桶 **138 passed / 1 skipped / 0 failed**，`ruff check app tests scripts` 全绿，
1 个变异探针（`backend/scripts/dev/probe_slice1_legacy_fallbacks_red.py`，**新增**）共 **13 处变异全部实测打红**。

> 条数对账：基线 145 条（19 failed + 125 passed + 1 skipped）− 删 14 + 新增 8 = **139 条**（138 passed + 1 skipped）。

---

## 逐文件结论

| 文件 | 处置 | 理由（不变量去留） |
|---|---|---|
| `tests/test_extension_gate_guard.py` | **R2 改写清单 + R3 保留守卫** | 守的是「会真起 MCP stdio 子进程的测试文件必须各自带**模块级** autouse 闸门」。守卫本身**不变**（局部闸门 + 全局检测的双保险结构不动）。改的是**清单**：`FILES_WITH_LOCAL_GATE` 里两条要摘掉 —— ① `graph/test_employee_nodes.py`：**文件已随旧编排删除**（守卫再去读它就是 `FileNotFoundError`，报错点离根因很远）；② `test_state_get_default_trap.py`：**已改写成内核版**，当前版本里已无 `no_extensions` 闸门、也不再触碰扩展源 ⇒ 它不再起子进程 ⇒ 条目移除（留着等于给一条**不存在的风险**发通行证）。⚠️ 判据是「清单里只留**当前真实存在、且仍会真起扩展源**的文件」—— 不是「让守卫容忍不存在的文件」。清单里剩下的 4 条（`test_chat_retrieval_filter.py` / `test_graph_rag.py` / `test_graph_rag_extra.py` / `agents/test_employee_retrieval_results_guard.py`）**实测都存在且都带闸门**，逐条核对过。 |
| `tests/test_graph_path_permissions.py` | **R1 删 1 条 + R2 加强 1 条** | 删：`test_permission_ordering_invariant_holds` —— 它守的是「**判定门控**必须排在权限过滤之后」，而判定层已整体搬进教学包 `app/learn/l5_typed_judgment/_impl/`，生产路径 `app/retrieval/graph_rag.py` 上**零门控调用**（`judgment_gate_stats` 只是空统计字段）⇒ 被比较的两端少了一端，不变量随功能同生共死。它**还活着的那一半**（权限过滤必须早于读节点内容）由同类的 `test_graph_rag_imports_and_calls_filter` 覆盖，且那条比原来更直接（原来跨函数比模块源码顺序）。⚠️ 加强：那条留下的守卫原来是**字符串搜** `"filter_visible_nodes" in getsource(_recall_graph)`，而 `_recall_graph` 的**注释里就写着这个词** ⇒ **把调用删掉、只留注释**这种变异照样绿（探针实测：把整段调用换成 `visible = list(raw_nodes)`，守卫仍然全绿 ⇒ 那时的它是装饰）。已按桶 E 的同款教训（`test_judgment_thresholds.py`：注释里写着常量名）升级为 **AST 判据**：必须存在**真实的 `filter_visible_nodes(...)` 调用节点**，且它的行号必须早于第一处 `node.get("description")`。**加强，不是弱化**。 |
| `tests/test_graph_rag.py` | **R2 改写 1 条** | `test_build_context_text_labels_weknora` 守的是「WeKnora 路的检索结果要打上『外部知识库』标签」。WeKnora 检索路已随切片 1 删除 ⇒ 那条标签是**死标签**（永远命中不到，却让人以为还有第五路）。不变量「每条检索结果都带**可区分来源**的中文标签」**仍然活着** ⇒ 改写成 `test_build_context_text_labels_every_current_source`：断言**当前四种来源逐一**有标签（向量检索 / 导入文档 / 关键词检索 / 知识图谱）。断言面比原来**更全**（原来只查两种来源）。 |
| `tests/test_graph_rag_extra.py` | **R2 改写 1 条 + 清理死键** | `test_build_context_text_all_sources` 原来往结果里塞 `source="weknora"` 并断言「外部知识库」标签 ⇒ 同上是死标签。改写成两段：① 四种**当前**来源在上下文里都带标签（写侧）；② ⭐ **标签表 `SOURCE_LABELS` 的键恰好是这四种**（`app/retrieval/context_index.py`，唯一真相源不多不少）—— 这是**加强**：原来只查「某个标签在不在」，现在查的是「标签表与当前检索路一一对应」，已删路径的标签留在表里就会红。顺带清掉本文件两个 mock 字典里残留的 `"weknora_results": []` 死键（返回值形状里已经没有这条路了，留着会让 mock 形状与真实契约漂移）。 |
| `tests/test_llm_factory.py` | **R1 删 2 条 + 新增 3 条（真实缺口）** | 删：`TestIntentEntityUseCentralMethod`（2 条）守的是 `app/agents/intent.py` 与 `app/agents/entity.py` 两处 `with_structured_output` 必须走集中配置 —— 这两个模块随旧编排删除 ⇒ 落点没了。⚠️ **但它守的纪律没有跟着没**：`langchain-openai 1.x` 的 `with_structured_output` 默认 `method="json_schema"`，而实测 json_schema / json_mode 在 MiniMax 与 OpenAI 兼容端点上**都失败**，只有 `function_calling` 通；失败信息还具有迷惑性（`ValueError: expected value at line 1 column 1`，看不出是协议不支持）。而 `app/` 下**已无任何真实 `with_structured_output` 调用点** ⇒ 这条纪律当时**无人守**。⇒ 新增 `TestNoHardcodedJsonSchemaMethod`（3 条）：① `app/` 下**每一个**调用点都不得把 `method` 硬编码成 `"json_schema"`；② 每个调用点都必须从 `structured_output_kwargs()` 拿 method；③ ⭐ **探测器自证**（`test_detector_recognizes_a_call_node`）：探测器自己必须能认出调用点、且不得把文档字符串里的同名文字当调用点 —— 否则前两条会因「探测器写坏了」而**恒绿**，空转的守卫比没有守卫更危险。判据用 **AST**（不是字符串搜），因为 `app/` 下有多处文档字符串提到 `with_structured_output`。既有的 `test_structured_method_is_function_calling` / `test_structured_kwargs_is_a_fresh_dict`（`TestMiniMaxStructuredOutput`）**保留不动**。 |
| `tests/test_retrieval_content_integrity.py` | **R1 删 1 类 1 条** | `TestEntityLinkerNoLongerSearchesTheVectorStore` 守的是「`app/retrieval/entity_linker.py` 不得是 `search()` 的调用方」—— 该模块**已随旧编排删除**；且它当初守的那个理由（Milvus 的 `entities` 集合从来没有写入方）今天**依然成立**：`app/` 下已无该集合的任何引用（`ingestion/extractor.py` 里的 `"entities"` 是抽取结果字段，不是集合名）⇒ 被守的调用方不存在，守卫随功能同生共死。⚠️ 本文件**其余用例一条不动**（`TestSearchRequestsContentColumns` / `TestMilvusCallHasBudget` / `TestBlankContentIsAFault` / `TestUsableItems`）—— 删掉这一条**没有**让「向量路必须带正文」没人守：探针实测把 `output_fields=list(_SEARCH_OUTPUT_FIELDS)` 改成 `None`，本文件 4 条用例立刻变红。 |
| `tests/test_sse_employee_events.py` | **R1 删 10 条 + R3 保留 3 组** | 删：`TestEmployeeStepPayload`（4 条）+ `TestEmployeeDispatchHandoffPayload`（6 条）守的是**员工 step 载荷**与**派单 / 转交节点**（`app/api/chat.py::_build_step_payload` / `STEP_INFO`）—— 派单 / 转交 / 意图与角色节点随旧编排整体删除，生产路径上这两个符号**已不存在** ⇒ 两条不变量随功能同生共死。⚠️ 界面上取而代之的是**工具时间线**（step 事件带决策 11 的四个字段），由 `TestProducersActuallyRun::test_employee_event_is_no_longer_emitted` 继续守着。**保留不动**：`TestProducersActuallyRun`（`task` 事件真的被发出来 + 无 task_id 时不发 + 不再发 `employee` 事件）、`TestAllEventsCarryTaskId`（所有事件都带 `task_id` 键）、`TestApprovalRequiredPayload`（`approval_id` / `expires_at`）。⭐ 「task 事件真被发出来」这条**没有**随删除失去守：探针实测把 `if task_id:` 改成 `if False:`，`test_task_event_is_emitted` 立刻变红；把 `"task_id"` 键改名，`test_emitted_events_have_task_id_key` 立刻变红。 |
| `tests/test_ssrf_security.py` | **R2 改写 2 条 → 7 条（加强）** | 原用例打的是 `app/retrieval/mcp_client.py::_search_sse` —— 该函数已随扩展源检索路删除。SSRF 这条不变量**没有跟着没**：`mcp_client` 仍有**两条会发起网络请求**的 SSE 入口 —— 工具发现 `list_mcp_tools`（`_validate_url` 在建 httpx 客户端之前调用）与动作侧工具调用 `call_mcp_tool`（同款）⇒ 改写成打这两个**仍存在的**入口。**加强**：① 6 条参数化（2 入口 × 3 个危险 URL：元数据地址 / 回环 / `file://`），除「抛 ValueError」外还断言「**httpx 客户端压根没被构造**」—— 先发请求再校验 = SSRF 已经成立；② 1 条**顺序不变量**（`_validate_url` 必须先于 httpx 客户端被调用，用 spy 记账钉住）。`file://` 与内网两类的**协议/地址口径**沿用 `_validate_url` 原有文案，不放宽。其余用例（`TestValidateUrl` / `TestValidateUrlPrivateIPRejection` / `T3` / `T4` / `T6` / `T7`）**一条不动**。 |

---

## 移植守卫的变异锚点

变异方式统一为「**临时改坏产品行为 → 跑守卫 → 统计红因 → 立刻按字节还原**」，
脚本：`backend/scripts/dev/probe_slice1_legacy_fallbacks_red.py`（**新增**，13 处变异；支持 `--isolated`
隔离副本模式 ⇒ 工作树一个字节都不动；支持 `--only 0,1,2` 单条复测）。

⚠️ 探针自带**假红排除**：每条变异都声明「期望出现的用例名」，文件红但没看到目标用例 ⇒ 判失败。

| 守卫 | 变异点 | 期望红因 | 实测 |
|---|---|---|---|
| `tests/test_extension_gate_guard.py` | `tests/test_graph_rag_extra.py`：`with no_extensions():` 被摘掉 | 该文件重新真起 MCP stdio 子进程 | ✅ **1 failed, 1 passed** · `test_unexpected_spawn_files_have_local_gate` |
| `tests/test_graph_path_permissions.py` | `app/retrieval/graph_rag.py`：`visible = filter_visible_nodes(...)` → `visible = list(raw_nodes)` | 图谱路不再过滤无权节点 | ✅ **1 failed, 28 passed** · `test_graph_rag_imports_and_calls_filter`（⚠️ **首轮打不红** —— 旧守卫是字符串搜、注释即可满足 ⇒ 已升级为 AST 判据后打红，见「发现的真实缺口」②） |
| `tests/test_graph_rag.py` | `app/retrieval/context_index.py`：`"vector": "向量检索"` → `"vector": "向量"` | 来源标签被改，用户无法区分这条来自哪路 | ✅ **1 failed, 2 passed** · `test_build_context_text_labels_every_current_source` |
| `tests/test_graph_rag_extra.py` | `app/retrieval/context_index.py`：标签表多一条 `"weknora": "外部知识库"` | 死标签留在表里（让人以为还有第五路） | ✅ **1 failed, 13 passed** · `test_build_context_text_all_sources` |
| `tests/test_llm_factory.py` | `app/utils/llm.py`：新增调用点 `with_structured_output(schema, method="json_schema")` | 硬编码 json_schema | ✅ **2 failed, 36 passed** · `test_no_call_site_hardcodes_json_schema`（连带 `test_every_call_site_uses_the_central_kwargs`） |
| 同上 | 同上：新增调用点 `method="function_calling"`（**没走集中配置**） | method 退回 langchain 默认的 json_schema | ✅ **1 failed, 37 passed** · `test_every_call_site_uses_the_central_kwargs` |
| 同上 | `tests/test_llm_factory.py`：探测器 `_calls_in_tree` 被改成 `return []` | 守卫自己的探测器坏了 ⇒ 空转 | ✅ **1 failed, 37 passed** · `test_detector_recognizes_a_call_node` |
| `tests/test_sse_employee_events.py` | `app/api/chat.py`：`if task_id:` → `if False:` | task 事件不再发 | ✅ **1 failed, 5 passed** · `test_task_event_is_emitted` |
| 同上 | `app/api/chat.py`：task 事件的 `"task_id"` 键改名 | 事件丢 task_id 键 | ✅ **2 failed, 4 passed** · `test_emitted_events_have_task_id_key` |
| `tests/test_ssrf_security.py` | `app/retrieval/mcp_client.py`：`list_mcp_tools` 里的 `_validate_url(url)` 被跳过 | 内网 / 元数据地址可被打到 | ✅ **4 failed, 30 passed** · `test_mcp_sse_entry_rejects_unsafe_url`（含顺序那条） |
| 同上 | 同上：`call_mcp_tool` 里的 `_validate_url(url)` 被跳过 | 动作侧入口没人守 | ✅ **3 failed, 31 passed** · `test_mcp_sse_entry_rejects_unsafe_url`（3 条 `call` 入口变红，`list` 入口仍绿 ⇒ 证明这条守的是**动作侧**那个入口） |
| 同上 | 同上：先建 httpx 客户端再校验 | 请求可能已经发出去 | ✅ **4 failed, 30 passed** · `test_mcp_sse_entry_validates_before_creating_the_client` |
| `tests/test_retrieval_content_integrity.py` | `app/retrieval/chroma_store.py`：`output_fields=list(_SEARCH_OUTPUT_FIELDS)` → `None` | 向量路不再请求正文列（检索恒空） | ✅ **4 failed, 8 passed** · `test_document_column_is_requested` |

---

## 发现的真实缺口

1. ⭐ **「不许硬编码 `method="json_schema"`」失去守**（真缺口，已补）。
   删掉 `TestIntentEntityUseCentralMethod` 时容易顺手把纪律一起扔掉 —— 但纪律还活着
   （langchain 默认就是 json_schema，MiniMax / OpenAI 兼容端点实测失败且报错迷惑），
   而 `app/` 下当前**零调用点** ⇒ 纪律处于「没人守」状态。
   ⇒ 已补 `TestNoHardcodedJsonSchemaMethod`（3 条，AST 判据 + 探测器自证）。

2. ⭐ **`test_graph_rag_imports_and_calls_filter` 当时是装饰**（探针抓到的**既有**弱点，已修）。
   它是字符串搜，而 `_recall_graph` 的注释里就写着 `filter_visible_nodes`
   ⇒ 把调用删掉、只留注释 ⇒ 守卫照样绿（探针实测）。
   ⇒ 已升级为 AST 判据（真实调用节点 + 行号次序）。**这是加强，不是弱化**：
   原来"注释即通过"，现在必须真有调用、且必须早于读内容。

3. ⚠️ **清单类守卫会因文件增删而失真**（本桶顺手修好）。
   `FILES_WITH_LOCAL_GATE` 里挂着两个已不成立的文件（一个已删、一个已改写）⇒
   守卫要么读不存在的路径、要么给不存在的风险发通行证。
   ⇒ 清单按「当前真实存在且仍会真起扩展源」重整（4 条），并在文件里写清判据。

4. ⚠️ **mock 形状里的死键**（本桶顺手清）。
   `tests/test_graph_rag_extra.py` 两个 mock 字典里仍有 `"weknora_results": []` ——
   返回值形状里已没有这条路，留着会让 mock 形状与真实契约漂移 ⇒ 已删。

---

## 未在本桶范围内 / 需要人工的事

- **覆盖矩阵**（`backend/tests/data/*.json`）与 **变异矩阵冻结件**
  （`docs/baseline/mutation-matrix-freeze.md`）本桶**没动** —— 删掉的 14 条用例与新增的
  8 条用例需要在覆盖矩阵里对账（新增用例目前**没有**专属变异登记在册）。
  ⚠️ 本仓纪律是「新写的守卫必须能自证红」：本桶用探针证明了它们能红，
  但**覆盖矩阵的登记**要由主会话/维护者补。
- **变异注册表**（`backend/scripts/dev/verify_e2e_catches_regressions.py`）本桶**没动**：
  与本桶相关的既有锚点（`test_graph_rag.py` 的局部闸门、`test_extension_gate_guard.py` 的
  豁免白名单）经核对**未受本桶改动影响**（锚点依赖的文本行原样保留）。
- 文档侧（`AGENTS.md` / `docs/`）里对旧编排的描述属于**切片 4** 的清理范围，本桶未动。
