# 切片 1 测试分诊 · 桶 D

> 分诊人：桶 D 执行者　|　日期：2026-12-06　|　作业书：`slice1_triage_brief.md`
> 范围：`slice1_triage_D.txt` 的 27 个测试文件（后端对话主链路相关）。
> ⚠️ 本桶**只动** `backend/tests/`（桶 D 文件）、新增 `backend/scripts/dev/probe_slice1_triage_d_red.py`、本记录文件。
> 未动 `backend/app/**`、`backend/tests/conftest.py`、前端、其它桶文件。

---

## 一、结论速览

| 处置 | 数量 | 说明 |
|---|---|---|
| **R1 整文件删除** | 15 | 守的是切片 1 已删除的功能（融合 / 判定护栏 / 派单 / 诊断 ReAct / 旧图命名空间 …） |
| **R2 改写移植** | 11 | 不变量在新架构仍成立 ⇒ 改指 `app/kernel/*`、`app/api/chat.py`、`app/packs/*` |
| **R3 保留不动** | 1 | `tests/test_chat_sse_auth.py` 本来就绿，未改一行 |
| **合计** | 27 | 处置后桶 D 剩 12 个文件，**128 passed / 2 xfailed** |

---

## 二、逐文件结论

### R1 整文件删除（15）

> 依据：规约决策 70「**守卫随功能同生共死**」——删掉的功能连同它的守卫一起删。
> 每条被删守卫的**原不变量**与**为什么随功能没了**如下（不许静默删，所以这里逐条写清）。

| 文件 | 原守卫守的不变量 | 为什么随功能一起没了 |
|---|---|---|
| `tests/agents/test_fusion_supplementary_merge.py` | 分层融合：单 agent 零 LLM 直出；≥2 个 agent 时主答案按 `fusion_priority` 零 LLM 选中、其余作补充要点走一次小 LLM 合并；LLM 挂了就降级为结构化拼接并标注降级 | 「分层融合」是旧 20 节点编排的产物；切片 1 内核只有单 agent，`fusion_priority` / 补充要点合并 / 融合降级三件事**在代码里都不存在了** |
| `tests/agents/test_guardrail_degradation_marker.py` | 判定护栏（System One 判定模型）`available=False` 与 `action="pass"` 必须区分：护栏不可用要记成降级，不能伪装成"看过且通过" | 判定层随旧编排从生产路径删除（现在只在 `app/learn/l5_typed_judgment/_impl/` 作教学材料），生产路径上没有护栏 ⇒ 这条"不可用要留痕"的对象不存在 |
| `tests/agents/test_highrisk_retrieval_return.py` | 高风险早退分支必须**回传检索结果**（`retrieval_results`），否则 safety 的上下文与 citations 侧车恒空、溯源面板在这条路径上撒谎 | 旧 `business/claim` agent 的高风险早退分支随 `app/agents/` 整体删除；新内核里不存在"业务 agent 早退"这条路径，检索结果由 `tools` 节点统一写入 state |
| `tests/agents/test_hitl_observability_guard.py` | ①「证据不可信而改走取证」「取证预算超限」各打一行 warning，且行内不许出现用户内容 / 转人工关键词；②「检索证据态」的 E2E 注入点默认不生效、指定态生效、非法态不生效，不许绕过判据逻辑 | ① 的「取证 / 诊断预算」是旧诊断 ReAct 链的产物，随 `app/agents/diagnostic*` 删除；② 的「检索证据态注入开关」随旧 `app/graph/injection_guard` 删除。新内核的 HITL 是 `ask_user` 工具触发 `interrupt()`，没有取证预算与证据态注入点 |
| `tests/agents/test_hop_primary_priority_guard.py` | 回环第二跳的产出必须成为主答案（人工决策 2026-10-21「第二跳优先于静态优先级」），且合规声明不许出现两次 | 「回环第二跳」是旧编排的回环机制；切片 1 内核是单 agent 单趟，**没有第二跳**，主答案永远来自 `state["messages"][-1]` |
| `tests/agents/test_output_key_producer_attribution.py` | `agent_outputs` 是扁平 dict、多个节点可写同一个键，覆盖是常态 ⇒ 必须能归因到生产者 | `agent_outputs` 这个"扁平答案字典"整体随旧编排消失；新内核答案是 `messages` 里的消息序列，**不存在键覆盖** ⇒ 归因问题不复存在 |
| `tests/agents/test_retrieval_truth_guard.py` | 检索「**命中**」与「**健康**」必须分开：弱证据（只有 BM25 命中、向量路故障）不许冒充答案 | 该守卫绑的是旧 `grounded_retrieve` + `context_text` 那套检索真值口径。**新内核的等价不变量已经改写在别处**：零命中/路径全挂的区分落在 `app/kernel/knowledge.py::format_entries`（`[降级] 检索路径不可用` vs `[KB_EMPTY]`），并由 `tests/agents/test_no_result_degraded_notice.py` 守住 |
| `tests/agents/test_tool_loop_degradation_visibility_guard.py` | 工具循环降级要留痕：① bind_tools 失败要写结构化降级（stage=tool_loop / reason=bind_tools_failed / fallback=single_pass）；② 并进已有 `degradations` 不许清空上游记录；③ 没有降级时**不许**写 `degradations` 键 | 这条守的是**旧员工 agent 的工具循环**（`app/agents/` 下的员工工具循环）。新内核的工具调用是 `bind_tools` + `tools` 节点，且工具循环降级在新架构里没有对应实现。⚠️ 注意：新内核 `tools` 节点**有**一条同族不变量（检索路径挂掉要写 `degradations` 侧车），它由 `tests/agents/test_no_result_degraded_notice.py` 覆盖，未丢失 |
| `tests/test_agent_output_keys.py` | 三套命名空间一致性：图节点名 / 输出键 / 两张白名单必须对得上 | 三套命名空间都是旧 20 节点图的名字；新内核只有 3 个节点、答案从 `messages` 读，节点名与输出键的对应关系整体消失（新版对应守卫见 `tests/test_sse_thinking_detail.py`：**内核节点集合 == 展示文案集合**） |
| `tests/test_agents.py` | Agent 层单元测试（`SafetyComplianceAgent` / `create_initial_state` 等） | 直接 import `app.agents.*` / `app.graph.state`，这两个包已在切片 1 整体删除；等价能力的新家在 `app/kernel/safety.py` 与 `app/kernel/state.py`，已由 `tests/agents/test_safety_rules_per_answer.py` 与 `tests/test_state_get_default_trap.py` 覆盖 |
| `tests/test_dispatch_context_guard.py` | 派单上下文必须带 intent/entities，且 prompt 一个字都不许动（避免同一问题被分类两次） | 「派单」与「意图/实体抽取」是旧编排的两级结构，随 `app/graph/dispatch_log.py` + `app/agents/intent.py` 删除；新内核**不做意图识别**（AGENTS.md：内核不问「这是什么问题」，只问「下一个工具要不要调」） |
| `tests/test_dispatch_injection_guard.py` | 派单注入防护 B-02：用户原文里的越权指令不许改变派单结果（攻击必检出 / 正常输入不误拒 / 未检出时净化结果逐字不变 / 检出时不问模型） | 派单路由整体删除 ⇒ 没有"派单结果"可被越权指令改变。同族的**工具结果注入守卫**在新架构里仍成立，且已有新家 `app/kernel/tool_guard.py`（不在本桶，另桶负责） |
| `tests/test_intent_entity_merge.py` | intent + entity 合并为一次 LLM 调用（性能包）：拓扑不变、intent 节点同时产出 `{intent, confidence, entities}`、`entities_from_intent=True` | 意图识别与实体抽取节点随旧编排删除；新内核没有这两个节点 |
| `tests/test_structured_output_fallback.py` | 结构化输出降级路径的解析鲁棒性 + prompt 形态回归（`INTENT_SYSTEM_PROMPT` / `ENTITY_SYSTEM_PROMPT`） | 这两个 prompt 与结构化输出降级属于旧意图/实体节点；新内核不走 `with_structured_output` 那条路 |
| `tests/test_troubleshoot_integration.py` | `troubleshoot.py` 集成 `DiagnosticAgent`：KB 未命中时正确进入诊断模式 | 排障 agent 与诊断 agent 随 `app/agents/` 整体删除 |

### R2 改写移植（11）

| 文件 | 原不变量 | 新落点 | 改写要点 |
|---|---|---|---|
| `tests/agents/test_no_result_degraded_notice.py` | 「无结果」必须给降级说明而不是空态；降级必须点明并带失效路径名 | `app/kernel/knowledge.py::format_entries` | 零命中 + 路径全挂 ⇒ 返回 `[降级] 检索路径不可用: …`；**禁止**用 `[KB_EMPTY]`（那是"检索跑了、真的没有"的信号）；反向断言"没降级不许说降级"；并钉住渲染口唯一 |
| `tests/agents/test_safety_rules_per_answer.py` | 合规层对**每一条**对外答案都加常驻声明（不只是主答案） | `app/kernel/safety.py::apply_compliance` | 换一条答案照常加；同答案重复过闸幂等；源码钉住 `_contains(text, ...)` 是**内容判定**不是"已加过"标记；签名不许出现"已加过"类入参 |
| `tests/agents/test_transfer_disclaimer_guard.py` | 转人工答案要带声明 + 受理文案；载荷带受理组/热线/工时 | `app/kernel/safety.py` + `app/api/chat.py::_transfer_payload` + `pack.safety.transfer` | 断言载荷**不含** `sla_text`（不许承诺界面上不存在的时效） |
| `tests/agents/test_safety_empty_answer_degradation.py` | 空答案兜底必须产非空正文 + 不缺声明 + 脱敏仍跑 + 不自触发转人工 + 不结算未解决计数；safety 是唯一出口 | `app/kernel/graph.py::safety_node` + `app/kernel/safety.py` | 兜底正文用内核的 `NO_RESULT_TEXT`；转人工判定必须看**用户问题**不看答案正文（否则常驻条款里的词会误触发） |
| `tests/test_sse_node_output_unwrap.py` | SSE 节点输出只认 dict 层、顶层兜底、畸形返回空 dict；内核从 `messages` 读答案；`KernelState` 无 `agent_outputs` | `app/api/chat.py::_node_output` + `app/kernel/state.py` | 顶层 `None` 值不崩；错误不透传上游细节；内核路径读 `node_output.get("messages")` |
| `tests/test_sse_thinking_detail.py` | 每个内核节点都要有展示文案（label + desc）；文案领域中立；reasoning 不吞 step；step 载荷四字段；增量不重发 | `app/api/chat.py::KERNEL_NODE_INFO` + `_iter_graph_events` | 节点文案集合必须**等于**图节点集合 |
| `tests/test_state_get_default_trap.py` | 状态读取不许用 `state.get(k, default)`（默认值会掩盖"键不存在"）；状态键必须先声明 | `app/kernel/` + `app/packs/` + `app/ingestion/` | 形态扫描（匹配**任何**第二实参）+ 正则自证（证明扫描正则本身有效）+ 内核节点 None 值不崩 + extractor 容错 + 名册派生容错 |
| `tests/test_transfer_handoff.py` | 转人工文案要**可执行**（有热线/工时，不承诺界面不存在的入口）；载荷形状；受理组来自包；正常答案不触发转人工 | `app/kernel/safety.py` + `app/api/chat.py::_transfer_payload` | `sla_text` 不存在；`to_agent` 来自包声明（单一真相源，未知组回落第一个声明组）；内核把 transfer 记进 `safety_checks`，chat.py 按 `safety_checks` 下发 |
| `tests/test_unresolved_counter.py` | 未解决计数连续结算：答上来清零、未解决 +1 | `app/kernel/graph.py::safety_node` + `app/kernel/state.py` + `app/api/chat.py`（checkpoint 回读） | 另加 2 条 `strict=True` xfail 钉住真实产品缺口（见第五节） |
| `tests/test_chat_memory.py` | 多轮记忆：checkpointer 按 `conversation_id` 承载会话状态 | `app/kernel/state.py`（`AgentState` → `KernelState`） | 10 条原本就绿，保留；新增「内核状态没有 `agent_outputs`」断言 |
| `tests/test_sse_real_streaming.py` | 真流式：token 来自 `utils/llm.py` 的 `streaming=True`；内核没有 `astream()` 模拟流式 | `app/kernel/graph.py` + `app/utils/llm.py` + `app/api/chat.py` | 断言内核**无** `astream()` / **无** `asyncio.sleep` 模拟流式；token 只来自 `agent` 节点（`on_chat_model_stream` 与 `on_chat_model_end` 两处都要过滤） |

### R3 保留不动（1）

| 文件 | 说明 |
|---|---|
| `tests/test_chat_sse_auth.py` | 本来就绿（12 passed），未改一行 |

---

## 三、移植守卫的变异锚点（实测）

探针：`backend/scripts/dev/probe_slice1_triage_d_red.py`（`--isolated` 隔离副本模式：把 `backend/` 复制到临时目录再变异，**不污染工作区**，也不与主会话并行 pytest 互相干扰）。

**实测结果：15 条变异全部成功变红过一次**（脚本末行输出 `✅ 15 条桶 D 迁移守卫全部成功变红过一次`）。

| # | 变异点 | 期望红因 | 实测红因 |
|---|---|---|---|
| 1 | `app/kernel/knowledge.py`：`if result.failed_paths: return "[降级] 检索路径不可用: …"` → 改成 `return "[KB_EMPTY] …"` | 零命中路径全挂被说成"知识库未命中" | ✅ 3 条红 |
| 2 | `app/kernel/safety.py`：`if not _contains(text, notice.text):` → `if not checks.get('notice_added'):` | 常驻条款改成"加过就不加"⇒ 换答案不加声明 | ✅ 2 条红 |
| 3 | `app/kernel/safety.py`：`if transfer.handoff_text and not _contains(text, transfer.handoff_text):` → `not checks.get('notice_added')` | 转人工受理文案同上 | ✅ 2 条红 |
| 4 | `app/kernel/safety.py`：`request_hit = … any(kw in question …)` → `any(kw in text …)` | 转人工关键词兜底误判到**答案正文**⇒ 空答案自触发转人工 | ✅ 1 条红（`should_transfer: True`） |
| 5 | `app/api/chat.py`：`"hotline": transfer.hotline,` → 加 `"sla_text": "4 小时内响应",` | 载荷承诺界面上不存在的时效 | ✅ 1 条红 |
| 6 | `app/api/chat.py`：`"hotline": transfer.hotline,` → `"hotline": "",` | 载荷丢掉热线（用户不知道找谁） | ✅ 1 条红 |
| 7 | `app/api/chat.py`：`"to_agent": resolved,` → `"to_agent": "IT 服务台",` | 受理组名写死（与包里声明漂移 ⇒ 两份真相源） | ✅ 3 条红 |
| 8 | `app/api/chat.py`：`if isinstance(inner, dict) and inner:` → `if inner is not None:` | 取值不再只认 dict 层（会取到链层文本/结构化对象） | ✅ 3 条红 |
| 9 | `app/api/chat.py`：`msgs = node_output.get("messages") or []` → `node_output.get("agent_outputs") or []` | 内核路径改回读 `agent_outputs`（旧编排取值路径复活） | ✅ 1 条红 |
| 10 | `app/api/chat.py`：删掉 `KERNEL_NODE_INFO` 的 `"tools"` 行 | 内核节点少一个展示文案（面板出现没名字的步骤） | ✅ 3 条红 |
| 11 | `app/kernel/graph.py`：`answer = NO_RESULT_TEXT` → `answer = ""` | 上游空答案时不再产兜底正文（用户收到空白） | ✅ 1 条红 |
| 12 | `app/kernel/graph.py`：`result["unresolved_count"] = prev + 1 if outcome.unresolved else 0` → `else prev` | 未解决计数不再清零（连续语义失效） | ✅ 2 条红 |
| 13 | `app/kernel/state.py`：`added_notice_ids: list[str]` 后加 `agent_outputs: dict` | 内核状态里加回 `agent_outputs`（旧编排答案字典复活） | ✅ 1 条红 |
| 14 | `app/kernel/graph.py`：`state.get("tool_calls_count", 0)` → 保留默认值的 `state.get(k, default)` 形态 | 内核节点用回不安全的 `state.get(k, default)` 形态 | ✅ 1 条红（`assert not ['kernel\\graph.py: state.get("tool_calls_count", 0)']`） |
| 15 | `app/api/chat.py`：`on_chat_model_stream` / `on_chat_model_end` 两处的 `node == "agent"` 过滤同时放开 | token 白名单放开（非 agent 节点的正文也流给用户） | ✅ 1 条红 |

> ⚠️ 首轮有 4 条无效变异（1 条锚点字符串没匹配上、3 条守卫仍绿），已分别修正锚点/加严守卫后复验通过。
> ⚠️ 变异全部用 bytes 读写（`read_bytes`/`write_bytes`），避免 Windows 下 `\n`→`\r\n` 污染工作区 diff。

---

## 四、验收自测

```
$ cd C:\codePlace\VRstaff\backend
$ .venv\Scripts\python.exe -m ruff check <桶D 12 个文件> scripts/dev/probe_slice1_triage_d_red.py
All checks passed!

$ .venv\Scripts\python.exe -m pytest <桶D 12 个文件> -q --no-header -p no:cacheprovider
128 passed, 2 xfailed, 1 warning in 39.51s
```

（`conftest.py` 每个用例会清 `sys.modules` 里的 `app.*` ⇒ 改写后的测试文件一律**函数内** import `app.*`。）

---

## 五、需要产品侧配合的点（我没有权限改的）

### 5.1 真实包的常驻条款与未解决关键词互相冲突 ⇒ **每条正常答案都被记成未解决**

- 现象：`packs/it_support/pack.yaml` 的**常驻条款文案**含「联系运维」，而**同一个包**的 `safety.transfer.unresolved_keywords` 里也有「联系运维」。
- 根因：`app/kernel/safety.py::apply_compliance` 的判定顺序是 **步骤 4 加常驻条款 → 步骤 7 判未解决** ⇒ 条款里新加的词被当成"用户没解决"的证据。
- 实测（真实包 + 正常答案）：`unresolved_count` 由 2 变 3，**只增不减**；用无冲突夹具包时语义正确（答上来清零 / 未解决 +1）。
- 方向建议（三选一，需主会话定）：① 调判定顺序（先判未解决、后加条款）；② 未解决判定只看**用户问题 + 答案主体**，排除新增条款片段；③ 改包声明（把条款文案与关键词解耦）—— 但这属于**包内容**，最省事且不动产品代码。
- 已用 `pytest.mark.xfail(strict=True)` 钉住：`tests/test_unresolved_counter.py::TestKnownProductGaps::test_real_pack_normal_answer_is_not_counted_as_unresolved`。

### 5.2 `settings.UNRESOLVED_TRANSFER_THRESHOLD` 在 `app/` 下**没有任何读取点**

- 规约决策 21「连续未解决即建议转人工，**阈值可配置**」只落了计数，没落阈值判定。
- 方向建议：在 `safety_node` 结算时按 `settings.UNRESOLVED_TRANSFER_THRESHOLD` 产出转人工建议（或写进 `safety_checks` 供前端提示）。
- 已用 `pytest.mark.xfail(strict=True)` 钉住：`tests/test_unresolved_counter.py::TestKnownProductGaps::test_threshold_triggers_a_transfer_suggestion`。
- ⚠️ 两条 xfail 都是 `strict=True`：主会话修好后**必须**去掉标记，否则 xpass 会红。

### 5.3 覆盖矩阵仍登记着本桶已删的 13 个文件名 ⇒ `tests/test_backend_matrix_scope_guard.py` 红

- `backend/tests/data/backend_case_coverage.json` 里还留着 `test_fusion_supplementary_merge` 等已删文件。
- 该守卫文件**不在桶 D**（不许动别的桶的文件）⇒ 需主会话跑 `python -m scripts.dev.backend_matrix_expand write` 重新生成矩阵。
- ⚠️ 该守卫在我动手前就已经红（清单 425 条 / 事实 399 条），不是本桶造成的。

### 5.4 `backend/scripts/dev/verify_e2e_catches_regressions.py` 里的变异注册项仍指向已删文件

- 该脚本是"变异矩阵"总账，里面还有大量指向本桶已删测试文件的注册项 ⇒ 跑到那些条目会因文件不存在而失败。
- 该文件不在桶 D 范围（且已被主会话并行修改）⇒ 需主会话按新的桶 D 结论同步清理。

### 5.5 `app/utils/text_guard.py` 成为孤儿（观察项，未动）

- 旧派单注入守卫（`app/graph/injection_guard.py`）删除后，`app/utils/text_guard.py` **没有任何调用方**。
- 按作业书不许动 `backend/app/**`，故未删；请主会话决定是删还是接到 `app/kernel/tool_guard.py` 上。

---

## 六、其它观察

- `app/kernel/safety.py` 的转人工判定**必须看用户问题而不是答案正文**（变异 #4 证明）。这条已写进 `tests/agents/test_safety_empty_answer_degradation.py`，但真实包一旦在条款里出现转人工关键词，判定顺序仍会出问题 ⇒ 见 5.1。
- `app/kernel/state.py` 的 `KernelState` 现在是**唯一**状态真相源；`agent_outputs` / `output_key` / `fusion_priority` / `ANSWER_STREAM_NODES` 这些概念在切片 1 后整体消失，相关守卫要么删除、要么改写成"答案从 `messages` 读"。
