# VRstaff 技术栈与编排优化机会清单（审计版）

> 日期: 2026-10-21 · 范围: 技术栈 / 编排 / 检索 / 可观测 / 评估 / 交付纪律
> 方法: 4 个只读子代理分头审计（编排层、检索与数据层、技术栈与基础设施、可观测与评估层），
> 父代理对 P0/P1 关键条目**逐条读源码复核**。全部结论为**静态代码与配置证据**，未运行
> pytest / 探针脚本 / 容器 / 评估（故凡标注"未实跑"者均属推导，需实跑确认）。
> 复核状态: ✅ = 父代理亲自读过源码确认；⚠️ = 仅子代理证据，未实跑验证。

---

## 0. 一句话结论

项目的**守卫纪律**已是同类 Demo 的上游水平（后端 2498 passed / 变异守卫 46/46 全能变红 /
CI 门禁首次通过）。真正的欠账**不在"能力"，而在三类**：

| 类别 | 一句话 | 代表 |
|------|--------|------|
| ① **谎报型静默缺陷** | 系统对外宣称"做过了"，实际没做 | 精排报"已生效"实则被 0.0 顶掉；员工分支报"有来源"实则一条没有 |
| ② **可观测性底座未接线** | 仪表盘建好了，电线没接 | `setup_logging()` 生产零调用；成本面板"精确档"恒空；trace 无保留期 |
| ③ **交付纪律欠账** | 门禁存在但跑不到，依赖存在但对不上 | CI job 超时杀掉唯一的守卫有效性验证；pymilvus 区间与服务端差一个大版本 |

**190 个文件、+9398 行改动全部未提交**（123 modified + 66 untracked），是当下第一位的交付风险。

> 📌 **实施进展（2026-10-21 当轮实跑）**：交付风险已清零（拆成 4 个 commit）；
> 批次 7-A 的谎报型缺陷（A-1/A-2/A-3/A-5/A-6）、C-1/C-2 门禁、E-2 新机可跑、
> D-3 回环语义（人工决策"改"）**已落地并逐条验过守卫能红**。
> 详见 **§11 批次 7-A 实施结果**；§1~§10 其余条目仍是待办。

---

## 1. A 组：谎报型静默缺陷（最高优先——用户看得见，守卫测不出）

### A-1 ⭐ 精排被"未打分候选的 0.0"顶掉，而对外仍报 `reranked=True`

- **证据** ✅ `backend/app/retrieval/graph_rag.py:820-837`
  ```python
  rerank_result = reranker.rerank(question, doc_texts, top_n=settings.RERANK_TOP_N)
  index_map = {r["index"]: r["relevance_score"] for r in rerank_result}
  if not any(index_map.values()):        # 负分是 truthy → 全负分不触发降级
      raise RuntimeError("重排后端返回全 0 分(精排未生效), 保持 RRF 顺序")
  for i, item in enumerate(fused):
      item["rerank_score"] = index_map.get(i, 0.0)   # 未打分的 10 条 = 0.0
  fused.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)
  ```
- **机制**: cross-encoder 输出是 **logit，可为负**。负分 < 0.0 < 未打分项的 0.0 →
  **真正被打过分的候选被排到"从没被打分"的候选之后**；`top_k=5` 取到的很可能是
  cross-encoder 从没看过的 RRF 序条目。而 `reranked=True` 照旧上报给 `/api/traces`。
- **影响**: 精排对最终答案**零贡献甚至负贡献**，且状态面板显示"已精排"。
- **修法**: 未打分项用 `-inf`（或只对已打分集合排序、其余按 RRF 序追加到末尾）；
  `any()` 判据改为"存在正分"。
- **代价**: 改 3 行 + 新增一条"负分不被 0.0 顶掉"的守卫。现有测试全用正分替身
  （`tests/test_rerank_top_n.py`、`test_rerank_pipeline.py`）→ **测不到这个 bug**。
- **前置**: 先用一段探针打印真实 20 条候选的分数分布（⚠️ 未实跑，负分常态未证实）。

### A-2 ⭐ WeKnora 独立浏览端点恒 500（真实函数签名不匹配，被 mock 掩盖）

- **证据** ✅ `backend/app/api/weknora.py:99` 调 `search_weknora(query, kb_ids=kb_list)`；
  ✅ `backend/app/retrieval/weknora_client.py:36-42` 签名是
  `(query, match_count=5, vector_threshold=0.3, keyword_threshold=0.2, timeout=None)`
  —— **没有 `kb_ids`** → `TypeError` → 被 `except` 吞成 `HTTPException(500)`。
- **掩盖机制**: ⚠️ 守卫 `backend/tests/test_weknora_search_endpoint.py:108` 用
  `patch("app.api.weknora.search_weknora")` 替身，**签名从不校验** → 典型
  "替身比生产宽容 = 假绿"（本项目已连栽 3 次的同族坑）。
- **修法**: 给 `search_weknora` 加 `kb_ids: list[str] | None = None`（默认取
  `settings.WEKNORA_KB_IDS`）+ 一条**不 mock 函数本身**、只 mock httpx 的测试；
  `kb_ids` 需过现成的 SSRF 校验（`weknora_client.py:89`）。

### A-3 ⭐ 员工分支不写 `retrieval_results` → 引用溯源在员工路径整体失效

- **证据** ⚠️ `backend/app/agents/employees.py:432-444` 节点只返回
  `agent_outputs/intent/requested_employee`；`:413-419` 明明调了 `grounded_retrieve`
  却丢弃结果。SSE `sources` 只从 `node_output["retrieval_results"]` 收集
  （`backend/app/api/chat.py:994-1019`）；safety 用 state 的 `retrieval_results`
  取 `context_text` 做引用校验（`backend/app/agents/safety.py:317-320`）。
- **影响**: 员工分支 `context_text` 恒为 `""` → `has_evidence=False` →
  `citations` 侧车恒空 → **用户看不到来源、答案里无 `[n]`**；
  引用率指标在员工路径恒 0，"没跑"与"跑出来是 0"不可区分。员工恰是产品门面与最新分支。
- **修法**: 员工节点回传 `retrieval_results`（注意 `permitted_doc_ids` 三态语义，
  `employees.py:405-419` 已正确处理，搬运时别写成 `or None`）。

### A-4 `[n]` 编号与来源面板编号不同源 → 用户看到 [7] 找不到来源 7

- **证据** ⚠️ 答案编号来自 `graph_rag.py:934-950` 对 `merged` 取下标（可到 `top_k*2`，
  空 content 时**占号跳过** → 跳号）；前端编号来自数组下标
  `frontend/src/components/ChatWindow.tsx:368` `[{i + 1}]`，而数组是
  `chat.py:996-999` 过滤空 content + `[:5]` 截断后的 `merged_items`。
- **影响**: ① 答案引用 [6]/[7] 时面板无对应条目；② merged 有空 content 时编号整体错位；
  ③ 检索超 5 条被静默截断，用户不知道。
- **修法**: 编号真相源定在**后端**——`sources` 事件带每条的 `index`，
  前端只渲染后端给的 index；截断要标注"还有 N 条未展示"。

### A-5 `handoff_rejected_reason` 未在 `AgentState` 声明 → 被 LangGraph 静默丢弃

- **证据** ✅ 写：`backend/app/agents/employees.py:294,315`；
  ✅ `backend/app/graph/state.py:44-167` 的 `AgentState` **无该字段**；
  ✅ 读：`backend/app/api/chat.py:428` 从**节点返回值**读（不是从 state）→ SSE 正常，
  掩盖了问题。
- **影响**: SSE 看起来正常，但 state/checkpoint 里没有"转交被拒原因" → 恢复轮、
  审计、下游节点都读不到。这正是约定 #11 的形态（已踩 3 次）。
- **修法**: 要么在 `AgentState` 声明该键，要么改写 `task_events`（`employees.py:298-310` 已有通道）。

### A-6 判定层"铺在主链路上但默认全关"——读者会误以为它在工作

- **证据** ✅ 6 个开关默认全 False（`backend/app/config.py:295,316-320`）；
  生产接入点 4 处（`intent.py:261-293` / `safety.py:478-506` / `supervisor.py:271-284` /
  `graph_rag.py:869-886`）；阈值是官方占位值（`utils/judgment_thresholds.py:18-22` 自述"待回填"）。
- **影响**: 代码量与实际价值严重不匹配；`judgment/tool_dispatch.py:236-290` 开启后
  每次 supervisor 多 2 次 HTTP，但建议**没有消费方**（只写进 state 不参与决策）→ 纯开销。
- **修法**: 二选一——真的开（先跑 bench 回填阈值），或明确标注"判定层未上线"并把
  tool_dispatch 这种无消费方的接入点摘掉。

#### ✅ 本轮处置（人工决策：保留接入点 + 显式标注 + 强制守卫）

**复核更正（原结论部分不成立）**: "tool_dispatch 的建议**没有消费方**"经复核**不成立**。
它经 `api/chat.py:470-471` 的 `tool_suggestion` 下发到 SSE，前端
`ThinkingProcess.tsx:439` 会展示它 —— 有**观测消费方**，只是**不参与决策**。
所以"摘掉接入点"会白摘掉一条已接好的观测线；正确处置是**保留 + 标注成本模型 + 挡住开启**。

| 动作 | 位置 | 说明 |
|------|------|------|
| 上线状态单一真相源 | `app/utils/judgment_thresholds.py` | 新增 `THRESHOLDS_BACKFILLED=False` 与 `JUDGMENT_NOT_LIVE_MARKER="判定层未上线"` |
| 构造期硬闸 | `app/config.py::_guard_judgment_not_backfilled` | 阈值未回填时，**任何一个**判定开关为 True → `Settings()` 直接抛错。理由："默认关"挡不住 `.env` 里的一行 `JUDGMENT_ENABLED=true`，而占位阈值一旦上线，生产路由会被没校准的数字改写且**全程无报错** |
| 4 个接入点自报家门 | `intent.py` / `safety.py` / `supervisor.py` / `graph_rag.py` | 每个接入点所在函数内带「判定层未上线」横幅 |
| 纯开销项标注 | `judgment/tool_dispatch.py::is_enabled` | 写清成本（每轮 +2 次 HTTP）与"不参与决策"的事实 |
| 守卫 | `tests/test_judgment_not_live_guard.py`（22 条） | 三态校验：硬闸拒绝 / 横幅存在 / 横幅与标志**双向一致** |

**"回填后守卫主动要求更新自己"**: 期望状态由 `THRESHOLDS_BACKFILLED` 决定 ——
未回填 → 横幅**必须**在；已回填 → 横幅**必须不在**（留着就是一句谎话）。
翻这一个布尔值就会让守卫变红，逼着维护者同时更新标注与守卫。

**采集流程不被闸门堵死**: `evaluation/judgment_bench.py` 直接调 `DecisionClient.ask()`，
而 `ask()` **不看总开关**（守卫 `test_bench_collection_path_ignores_master_switch` 守着这条）——
否则"要回填得先开、要开得先回填"就是死锁。

---

## 2. B 组：可观测性底座（仪表盘建好了，电线没接）

### B-1 ⭐ `setup_logging()` 生产零调用 → 20 处 `logger.info` 全部丢失

- **证据** ✅ `backend/app/utils/logging_config.py:63` 定义 `setup_logging()`，
  全仓调用点**只有 `backend/tests/test_logging_config.py:100,127`**；生产路径零调用。
  `app/**` 内 `logger.info(` **20 处**（10 个文件）；`logger.warning/error(` **97 处**（22 个文件）；
  唯一 structlog 调用点 `agents/fusion.py:235` 因未 setup 也不输出 JSON；
  `app/main.py` 全部用 `print()`。
- **精确影响**: 无 handler 时 root logger 只走 `logging.lastResort`（stderr，WARNING 以上）→
  ① **WARN/ERROR 仍会进 `logs/backend.log`**（`start.sh:563-565` 把 stdout+stderr 重定向到该文件），
  但**无格式、无时间戳、无 trace_id、无级别过滤**；② **20 处 INFO 全部静默丢弃**；
  ③ `setup_logging` 的 JSON 结构化能力与 `set_trace_id` **从未生效**；
  ④ 日志**无轮转**（`backend.log` 单调增长）；⑤ `app/main.py` 的 print 与 logger 混流。
- **修法**: lifespan 里调用 `setup_logging(level=..., json_output=...)`；确认
  `set_trace_id` 与请求 trace_id 打通；加轮转。
- **代价**: JSON 日志会改变 `backend.log` 格式，解析脚本需同步（先找消费方）。

### B-2 ⭐ 成本口径两处系统性偏差："精确档"在生产恒空 + 工具 schema 不计入输入

- **证据** ⚠️ `backend/app/config.py:98-101` 声明 `LLM_INCLUDE_USAGE: bool = True`，
  但 `include_usage` / `stream_options` 在 `app/**` **零命中** → **开关从未接线**；
  `utils/llm.py:406,434` 全局 `streaming=True`。另一侧：`utils/llm.py:525-542` 的
  `_messages_text` 只拍平 messages，而 `supervisor.py:293-298`、`agents/employees.py:483`
  都是 `llm.bind_tools(tools)` → **工具 schema 不在 messages 里**，却用它估 `tokens_in`。
- **影响**: ① 对不自发回 usage 的 OpenAI 兼容端点，`llm_calls_exact` 恒 0、
  `llm_calls_estimated` = 全部 → "精确/估算分开报"的精确档**永远是空的**，
  成本 = 估算 token × 单价（估值的估值）；② supervisor（绑 4 个 subagent 工具）与
  员工（绑动作工具）输入 token 被**系统性低估**，而这恰是最贵的两类 →
  成本面板"谁在烧钱"的相对排序失真。
- **修法**: 要么按 provider 注入 `stream_options={"include_usage": True}`（端点不支持要能 400 回退），
  要么**删掉该配置**并在注释写明"本项目 token 口径恒为估算"；估输入时把绑定工具的
  schema 一并计入或在 meta 记 `tool_schema_bytes` 供事后校正。

### B-3 node span 按嵌套 chain 重复写 → 计数虚高 + 事件循环被同步 commit 放大

- **证据** ⚠️ `backend/app/observability/tracer.py:601-611`（`on_chain_start` 对每个带
  `langgraph_node` 的 chain 都开一条 span，无去重）；`:393/442` 聚合直接 `SUM(...)`；
  生产库同一节点一行内 ×11（见 `deliverables/engineering-assurance/orchestration-deepening-2026-10-21.md:265-267`，
  已列为"已知遗留，本轮未修"）；每条 span 一次**同步 SQLite commit**（`tracer.py:360-377`），
  而 `on_chain_end` 回调跑在事件循环线程上。
- **影响**: `avg_node_ms` 可超过请求墙钟耗时；span_count / runs 比虚高；
  **事件循环被阻塞的次数放大约 10 倍**——这条比"计数偏高"更值钱，它是延迟来源。
- **修法**: `on_chain_start` 只认该节点的**最外层** chain（按 hop/step 区分而不是按节点名，
  回环多轮必须区分）；span 写加 `meta.span_version=2`，聚合按版本过滤。
- **代价**: 历史行与新行不可比（报告要显式标注台阶）；已有守卫
  `tests/observability/test_llm_span_coverage_guard.py:137`、`tests/test_observability.py:68`
  依赖现写入语义，要同改。

### B-4 `agent_traces` 无 TTL / 无归档 / 与对话历史同文件

- **证据** ⚠️ 全仓无 `DELETE FROM agent_traces` / `VACUUM` / TTL；
  `tracer.py:298/362` 写 `settings.SQLITE_PATH` = `conversations.db`（`config.py:325`）；
  只有两个索引（`tracer.py:325-330`）。`record_span` 已支持 `db_path`（`tracer.py:347`）→ 拆库成本低。
- **影响**: 单文件无界增长（被 B-3 放大 ~10 倍）；对话库备份/导出体积被 trace 撑大；
  没有"删对话连带删 trace"的机制。

### B-5 引用校验"只观测"但**没有任何观测出口**

- **证据** ⚠️ `backend/app/agents/citation.py:26` 自称"引用合规率、幻觉引用率都能进大盘"；
  `safety.py:318-319` 算出 report 与 `citations` 并写进 state（`safety.py:516`）；
  但 `citations` / `degradations` 在 `app/api/**` 与 `app/observability/**` **零命中**
  → 没有 span meta、没有 API、没有前端；唯一消费者是评估侧 `evaluation/multihop.py:161-183`。
- **影响**: 生产环境"引用了不存在的编号"的比例完全不可见——这是**幻觉引用率**的唯一测量点。
- **修法**: 把 `citation_report` 聚合写进 safety 节点 span 的 `meta`；大盘加一行
  "引用合规率 / 幻觉引用率"。

### B-6 span 级 trace 在产品里不可见，SSE `done` 不带 `run_id` → UI 与库两套真相

- **证据** ⚠️ `backend/app/api/traces.py:53`（`/recent`）与 `:78`（`/{run_id}`）暴露了
  span 明细，但 `frontend/src/api/traces.ts` 只用 `/traces/summary` 与 `/traces/cost`
  → **两个端点无前端消费者**；`chat.py:1221-1227` 的 `done` 事件不带 `run_id`
  → 用户从会话**无法跳到自己的 trace**。
- **影响**: 节点/工具/LLM 逐条 span 只能手敲 API；UI 的"思考链路"（TraceRail/ThinkingProcess）
  来自 SSE `step` 事件，与库里存的 trace 是**两套来源**，出错时可能互相矛盾。

### B-7 评估的 Judge 调用与多跳套件不在被评估 run 内 → "运行量"与成本被污染

- **证据** ⚠️ `evaluation/runner.py:281-287` 的 `set_trace_context/reset` 只夹住
  `graph.ainvoke`；`evaluate_l4` 在 `runner.py:304-315` 之后才跑 → 落到
  `run_local_<uuid>`（每次一个新 run）；多跳轨更彻底：`evaluation/multihop.py:235-243`
  只传 `thread_id`，**既不挂 handler 也不设 context**。
- **影响**: 48 条用例 → 48 个独立 judge run；`COUNT(DISTINCT run_id)` 把每个 judge 调用
  算成"一次运行" → 大盘运行量高估、`avg_llm_ms` 退化成单次调用耗时。

---

## 3. C 组：门禁与评估可信度

### C-1 ⭐ CI job 超时**杀掉唯一的守卫有效性验证**

- **证据** ✅ `.github/workflows/ci.yml:81` E2E job `timeout-minutes: 25`，
  其内 `:120-123` 跑 `scripts/dev/verify_e2e_catches_regressions.py`
  —— 该脚本按项目自己的记录耗时 **~45–50 分钟**
  （`orchestration-deepening-2026-10-21.md:299` / `intent-boundary-alignment-2026-10-21.md:306`）。
  ⚠️ 另一处: `ci.yml:21` Backend Tests job `timeout-minutes: 15`，而本机
  core 分块单跑就要 **917.20s（15.3 分钟）**（`orchestration-deepening-2026-10-21.md:147`），
  还没算安装时间。
- **影响**: "新守卫必须证明自己能红"的**唯一拦截点**在 CI 里跑不完 → 门禁要么常态红、
  要么形同虚设；而这正是本项目最强的方法论资产。
- **修法**: 变异验证拆成独立 job（`timeout-minutes: 60`）或按变异分片并行；
  Backend Tests job 提到 30 分钟。

### C-2 ⭐ CI 从不执行真实门禁，且最该进 CI 的套件没进

- **证据** ⚠️ `ci.yml:70-73` 只有 `python -m app.evaluation.runner --dry-run`
  （仅验结构：ID 唯一、字段齐、负向用例存在，`runner.py:610-641`）；
  `runner.py:643-680` 里 task/multihop 各自 `sys.exit` → **三个 suite 没有一条命令**；
  Makefile **无 eval 目标**。
- **影响**: PR 合并不会因为"意图准确率掉了"而红。而 `task` 套件是**纯账本断言、
  不调 LLM、秒级、含负向用例**（`action_guards.py:230-236` + `runner.py:634-638`
  的负向存在性守卫）→ 本该是最适合做硬门禁的东西，却在门外。

### C-3 composite 门槛 0.85 不进任何 veto → "4 层评估"实际只有 3 个数字在拦

- **证据** ⚠️ 阈值散落 7 处: `runner.py:220`（composite≥0.85）、`runner.py:539/541/543`
  （1.0/1.0/0.95）、`reference.py:139`（L2≥0.7）、`ragas_eval.py:173`（L3≥0.6）、
  `llm_judge.py:120`（L4≥0.7）、`multihop.py:292`。`run_ci_gate`（`runner.py:481-552`）
  只产 3 个 veto，**逐条 `passed`（= composite≥0.85）完全没被读**。
- **影响**: L3 RAGAS 与 L4 Judge 只影响 `composite_avg`（没人看的聚合数）→
  读者会以为"4 层都在拦"。

### C-4 L4 Judge 解析失败静默填 0.5，且逐条落盘不记 L3/L4

- **证据** ⚠️ `evaluation/llm_judge.py:105-115`（JSON 解析失败 → 四维全 0.5 +
  `comments="LLM Judge 解析失败"`）；`runner.py:354-382` 的逐条落盘只存 l1/l2 的 checks、
  composite、answer → **不存 l3/l4 分、不存 judge comments**。
- **影响**: "judge 挂了"与"答案质量差"在数据上不可区分；"解析失败"这个明确信号
  只活在内存里，落盘报告也看不到 → 排障会去查 prompt 而不是查解析。
  （约定 #22 记的是同类坑的另一面。）

### C-5 意图准确率门禁被 LLM 温度污染，余量恰好等于噪声幅度

- **证据** ✅ 温度**不是全局固定**：`config.LLM_TEMPERATURE` 默认 0.1（`config.py:68`），
  但 intent 用 0.0、judge 用 0.0、diagnostic 用 0.1、闲聊用 0.7；
  ⚠️ `runner.py:530-533` 自陈"同一份 prompt 连跑 48 条里 1~2 条会翻转"。
- **影响**: 门禁余量 = 41×5% → 最多错 2 条，而噪声幅度恰好等于这个上限 →
  绿灯不代表每条都对，红灯也可能是噪声。
- **修法**: PR 层用确定性门禁（见 C-2）；qa 轨改为**按相对上一轮恶化**判红
  （逐条 id 对齐后 diff，报告已逐条落盘 → 基础设施已具备）；判定层 A/B 继续走
  `judgment_bench.py` 的配对自助法人工决策。

---

## 4. D 组：编排收口（可维护性）

### D-1 ⭐ 加一个业务 agent 要改 7 处，其中边映射硬编码 4 节点

- **证据** ⚠️ ① profile `IntentSpec`（`domain/profiles/it_support.py:102-233`）；
  ② `graph/supervisor.py:79-85` `_AGENT_BY_NODE`；③ `:91-97` `_AGENT_CLASS_BY_NODE`
  （②③ 两张**并行表**）；④ `:646-651` `add_node`；⑤ `:718-728` **硬编码边映射**
  （只写死 4 个节点）；⑥ `domain/loader.py:43-55` `GRAPH_NODES`；
  ⑦ `it_support.py:443-446` `ANSWER_STREAM_NODES`（必须**严格等于** ②③ 键集，
  `tests/test_agent_output_keys.py:140`）+ `fusion_priority`。
- **风险**: ⑤ 只覆盖 4 个节点，而 `route_after_supervisor` 可返回
  `INTENT_TO_NODE.values()` 里**任意**节点 → profile 加第 5 个业务节点即**运行期 KeyError**
  （项目已知坑，`tests/graph/test_llm_cost_guard.py:222` 明写"条件边返回未注册节点时
  LangGraph 要到运行期才炸"）。同文件的 entity 边却是**派生**的
  （`supervisor.py:715`）—— 同一份文件里两种做法。
- **修法**: 把 ②③④⑤⑥⑦ 收敛成一张 `node → agent 类` 注册表，由它派生两张表、
  add_node、边映射、GRAPH_NODES 交集、stream 白名单；profile 只允许引用注册表里的节点。

### D-2 state 键守卫是逐字段手写，没有"节点返回键 ⊆ schema"的通用守卫

- **证据** ⚠️ 全部是手写清单：`tests/graph/test_employee_nodes.py:79-86`、
  `tests/graph/test_escalation_guard.py:297-302`、`tests/test_unresolved_counter.py:114-117`。
  A-5 的漏网字段正是这个原因。
- **修法**: 加一条 AST 守卫，扫 `app/agents/**`、`app/graph/**` 的 `return {...}` 字面量键
  ⊆ `AgentState.__annotations__`（仓库已有 AST 守卫范式：`tests/actions/test_bypass_guard.py`）。

### D-3 回环第二跳的产出可能被 fusion 静态优先级整条丢弃（付 3 次 LLM 的零收益）

- **证据** ⚠️ 升级判据 `graph/escalation.py:118-131`；第二跳换人 `supervisor.py:229-236`；
  fusion 取主答案按静态优先级 `agents/fusion.py:64-69` + `it_support.py:525-527`
  （business > knowledge > troubleshoot > claim）；**safety 的升级判据读的也是
  `select_primary` 选出的主答案**（`safety.py:274,280,320`）。
- **场景**: hop1=business（写 `business`）→ 升级 → hop2=knowledge（写 `knowledge`）
  → `select_primary` 仍取 `business` → **第二跳产出对用户完全不可见**；
  且升级信号仍是同一条 business 答案重算（仍"没引用"）→ 信号不随跳推进。
- **修法**: (a) hop≥1 时升级判据改判"**本跳新产出**"；(b) 第二跳发起前先算
  "新答案的 output_key 在 fusion_priority 中是否压得住主答案"，压不住就放弃（省 2 次 LLM）。
- **⚠️ 这是产品决策**（"最后一跳优先"会破坏"business 优先"的设计意图），不建议实现侧自行改。

### D-4 supervisor 的 prompt 拿不到 intent 与 entities → 同一问题被分类两次

- **证据** ⚠️ `supervisor.py:293-300` 只传 `SystemMessage(SUPERVISOR_SYSTEM_PROMPT)` +
  `HumanMessage(user_message)`；`state["entities"]` **完全没进 prompt**——
  而错误码/工单号在 intent 的合并调用里**已经抽出来了**（`intent.py:69-72,375-378`），
  且 `routing_desc` 明写判据是"错误码 ERR-XXXX"（`it_support.py:168-171`）。
- **影响**: 同一问题被分类两次，第二次只能靠模型重新识别字符串；上游已产出的结构化证据被丢弃；
  intent 与 supervisor 决策**不一致时无人观测**（`dispatch_log` 只记 decision，不记 intent）。
- **修法**: HumanMessage 附 `intent` + 实体摘要；`dispatch_log` 增一条 `intent_vs_decision`。
- **⚠️ 代价**: 动派单 prompt 会改黄金集基线（门禁余量只有 2 条）→ 必须按批次 6 的做法
  做 3 轮多数票 A/B。

### D-5 直连路由用**模型自报置信度**当闸，且绕过唯一仲裁点

- **证据** ⚠️ 置信度来自模型自报（`intent.py:362,398-399`）；直连三前置
  `supervisor.py:457-473` + `config.py:115`（0.8）。目前只有 troubleshoot/claim 开了
  `direct_route`（`it_support.py:180,203`），而这两个恰恰依赖"错误码/工单号是强信号"。
- **影响**: 自报置信度普遍偏高；直连一旦误判，**再没有第二意见**（supervisor 是唯一仲裁点）。
- **修法**: 闸门改为"是否带强信号实体（ERR-/TKT-）"这类**可判定条件**。

### D-6 员工分支与业务分支的答案模板不同源 + 机制重复 3 处

- **证据** ⚠️ 员工自拼 prompt（`agents/employees.py:551-555`：无 `[n]` 引用契约、
  无"上下文不足诚实告知"）；业务 4 agent 走 `agents/answer_prompt.py:66-105`；
  "无结果"话术**第三份**硬编码在 `employees.py:543-547`（唯一真相源是
  `answer_prompt.py:123-138` 的 profile `no_result_text`）。
  机制重复集中在 3 件事：检索调用 5 处各自拼 `permitted_doc_ids/user_id/user_roles`
  （同一段三态语义注释抄了 4~5 遍）、输出键写入、intent 回写。
- **修法**: 抽一个 domain-agnostic 内核 `run_grounded_answer(state, *, persona,
  principles, output_key)`，4 个业务 agent + 6 个员工共用；检索参数由一处读取。
  （复制粘贴改一处漏一处就是权限语义事故——`[] or None` 已发生过。）

---

## 5. E 组：技术栈与交付纪律

### E-1 ⭐ pymilvus 客户端与服务端/代码的版本契约互相矛盾

- **证据** ⚠️ `backend/requirements.txt:31` `pymilvus>=2.4.0,<2.5`；
  服务端 `docker/docker-compose.yml:81` `milvus:v3.0.2`；代码全部按 3.0.2 行为写
  （`retrieval/chroma_store.py:60` "pymilvus 3.0.2 的 Collection.search 把
  output_fields=None 原样传给服务端"、`:289` "pymilvus 3.0.x 没有 utility.has_index"、
  `tests/test_retrieval_content_integrity.py:119`）。
- **影响**: 新机按 requirements 装到 2.4.x → 与 3.0.2 服务端行为不一致，
  `output_fields=None` 那类**静默少返字段**的坑正是这个家族。
- **修法**: 钉 `pymilvus>=3.0.2,<3.1` 并注明"必须与 compose 的 milvus:v3.0.2 同主版本"。

### E-2 ⭐ `.env.example` 缺 `JWT_SECRET_KEY` 且 Neo4j 端口写错 → 新机照文档走起不来

- **证据** ⚠️ 全仓 grep `JWT_SECRET_KEY` 只命中 `README.md:91`、`SECURITY.md:102`、
  `ci.yml:52` 与代码，**`.env.example` 里没有这个键**；而 `app/main.py:146-152` 启动
  fail-fast 拒绝启动，`start.sh:209-213` 只 `cp .env.example .env` 不生成密钥。
  端口：`.env.example:41` `NEO4J_URI=bolt://localhost:7687`，而 compose 映射
  `27687:7687`（`docker-compose.yml:54`）、`app/config.py:131` 默认 `bolt://localhost:27687`。
- **影响**: `.env` 覆盖默认值 → 后端连不上图库（图谱路静默降级）或因缺密钥直接起不来。
- **修法**: `.env.example` 补 `JWT_SECRET_KEY=`（空 + 生成提示）与
  `NEO4J_URI=bolt://localhost:27687`；`start.sh::ensure_env_file` 首次生成随机密钥。

### E-3 CI 安全扫描"报告不阻断" + 密钥扫描覆盖面窄

- **证据** ⚠️ `.github/workflows/ci.yml:244` `pip-audit -r requirements.txt --strict || echo "::warning::..."`；
  `:249` 的硬编码密钥 grep 只扫 `backend/app backend/.env.example`
  （漏 `backend/mcp_servers/`、`backend/scripts/`、`frontend/src/`、`docker/`、`start.sh`）。

### E-4 Python 侧无 lock；可选依赖被写成硬依赖；未声明依赖靠传递侥幸可用

- **证据** ⚠️ 无 `requirements.lock`/`uv.lock`/`poetry.lock`；`httpx`/`mcp`/`ragas`/`pypdf`/
  `modelscope`/`python-jose`/`jieba`/`rank_bm25` 均无上限（`backend/requirements.txt:28-30,50,53,57,64`）；
  `FlagEmbedding>=1.2.0`（:35）实际可缺省（AGENTS.md:1210 "无此包时自动回退 CrossEncoder"）；
  `langchain_anthropic` 被 `app/utils/llm.py:421` import 但**未声明**；
  `aiosqlite`（`app/graph/router.py:68`）、`numpy` 同样未声明。
- **修法**: 生成 lock 并在 CI 用 `--require-hashes`；`FlagEmbedding`/`ragas`/`langchain-anthropic`
  移入 optional-dependencies。

### E-5 `start.sh` 的依赖探测只看两个包 → requirements 变更后永远装不上新依赖

- **证据** ⚠️ `start.sh:511-518` `if ! "$PY_WIN" -c "import fastapi, langgraph"` 才装依赖；
  已有 venv 里新增任何依赖都跳过安装 → 运行期 ImportError，报错点离根因很远。
  而本仓正新增依赖（`langchain-anthropic`、`aiosqlite` 等）。

### E-6 无独立 worker：任务执行 + 巡检 + SSE 挤在一个 uvicorn 进程

- **证据** ⚠️ `app/api/tasks.py:222-239` `POST /tasks/{id}/run` 直接 `await execute_task(...)`；
  `app/main.py:250-255` 调度器 `asyncio.create_task` 常驻同进程；`start.sh:563-564` 单 worker；
  `retrieval/graph_rag.py:698` 用**同步** `ThreadPoolExecutor` + `.result()`（无超时），
  而 `agents/judgment/rag_gate.py:201-207` 自述"hybrid_retrieve 是同步函数"。

### E-7 无迁移框架；唯一的"迁移"是 ALTER + 吞异常（自述后果：大盘整个 500）

- **证据** ⚠️ 全部内联 `CREATE TABLE IF NOT EXISTS`（`tasks/queue.py:58-75` 等 6 张表）；
  唯一迁移在 `observability/tracer.py:315-324`（`ALTER TABLE ... ADD COLUMN` +
  `except sqlite3.OperationalError: pass`），其自述后果为"老库缺列 → 聚合查询直接报错
  → **大盘整个 500**"；库里**没有 `schema_version`**。

### E-8 SQLite 未开 WAL、19 处裸 connect

> ✅ **已修（2026-10-22 批次 7-E，本报告 §16）**：WAL + 连接纪律已落地，
> 守卫 `tests/test_sqlite_wal_guard.py` 存在且 WAL 变异已进注册表（§39.9）。
> 直接引用本节原文会把已修项报成未修（2026-11-04 回填横幅）。

- **证据** ⚠️ 全仓无 `PRAGMA journal_mode=WAL`；19 处 `sqlite3.connect` 无 `timeout`/
  `isolation_level`（`tasks/queue.py:98`、`tasks/repo.py`、`auth/user_repo.py`(7)、
  `observability/tracer.py:298,362`、`api/{admin,conversation,extensions,traces}.py`）。

### E-9 compose 无资源上限；healthcheck 只验进程；`/api/health` 降级仍回 200

- **证据** ⚠️ compose 全文无 `deploy.resources`/`mem_limit`；backend/frontend/neo4j **无 healthcheck**；
  `app/main.py:373-384` 在 Neo4j/Milvus 故障时仍返回 HTTP 200 + `status="degraded"`；
  `start.sh:171-187` 的 `wait_http` **只看 curl 退出码** → 依赖全挂时仍打印"后端就绪"。

---

## 6. F 组：流程债（父代理自查，非子代理）

| # | 问题 | 证据 |
|---|------|------|
| F-1 | ✅ **已清零**：190 个文件改动按主题拆成 4 个 commit（`b10f72a` / `ec12382` / `59be7b5` / `0a41851`） | `git log --oneline -4`；见 §11.1 |
| F-2 | 文档漂移：`docs/interview/README.md:37` 写 "1927 条后端测试 + 235 条前端测试"（实际 2498 / 323）、`:141` 写"图(18 节点+2 条件边)"（实际 19 节点） | 读 `docs/interview/README.md` |
| F-3 | `deliverables/engineering-assurance/ai-system-optimization-2026-10-04.md` 的状态看板**已过期**：P4/P5/P7/P8 标 "❌ 未做"，但 P4（`answer_prompt.py`）已在 10-21 那批落地 | 该文件 §0 看板 vs `orchestration-deepening-2026-10-21.md` |
| F-4 | 方案原文 `artifacts/plan.md` **不在仓库里** → "方案 §9 未决第 6 条"这类决策依据已丢失 | `glob **/plan*.md` 无命中 |

---

## 7. 建议的三批执行顺序

### 批次 7-A：把"谎报"改掉 + 把门禁跑得起来（估计 1 天）
1. A-1 重排负分（3 行 + 1 条守卫，先用探针打印分数分布）
2. A-2 WeKnora 端点签名 + 不 mock 函数本身的测试
3. A-3 员工分支回传 `retrieval_results`
4. A-5 `handoff_rejected_reason` 声明进 `AgentState`
5. C-1 CI job 超时（变异验证独立 job + 60 分钟；Backend Tests 提到 30 分钟）
6. C-2 `task` 套件进 CI（纯账本断言、秒级、不调 LLM —— 最划算的一步）
7. E-2 `.env.example` 两行（`JWT_SECRET_KEY` + Neo4j 端口 27687）

### 批次 7-B：可观测底座接线（估计 1~2 天）
8. B-1 `setup_logging()` 接线 + 轮转 + `set_trace_id` 打通
9. B-2 `LLM_INCLUDE_USAGE` 要么接线要么删（别留死配置）
10. B-3 node span 去重 + `meta.span_version`
11. B-4 trace 保留期 / 拆独立库
12. B-5 引用校验出口（span meta + 大盘一行）
13. B-6 `done` 事件带 `run_id` + TraceRail 加"查看本次 trace"入口
14. A-4 编号真相源定在后端

### 批次 7-C：编排收口 + 依赖纪律（估计 2~3 天）
15. D-1 节点注册表（消除"改 7 处"）
16. D-2 state 键通用 AST 守卫
17. D-6 员工/业务共用答案内核
18. E-1 pymilvus 版本钉死 / E-4 lock / E-5 start.sh 依赖探测 / E-8 WAL
19. D-3、D-4、D-5、A-6 属**产品决策**，需人工拍板后单独开批次

---

## 8. 明确排除项（有意设计，别当问题改）

1. **transfer 短路绕过 safety** —— 有意。合规声明按"每条对外答案"补在 fusion 层
   （`fusion.py:258-283`），守卫 `tests/agents/test_transfer_disclaimer_guard.py`。
2. **空答案路径曾整层跳过 safety** —— 已修（E9，`safety.py:285-309`）。
3. **intent 与 entity 合并成一次调用** —— 有意优化；剩余问题只在降级路径没继承标记。
4. **knowledge/business 不走直连** —— 有意（边界永远重叠，直连 = 必须一次判对）。
5. **判定层只观测不阻断** —— 有意（概率组件不进红线路径）。
6. **员工 output_key 复用 `knowledge`/`business`（覆盖）** —— 有意
   （`dispatch_log.py:98-115` 用 `producers`/`collisions` 记录归因）。
7. **`SUPERVISOR_MAX_HOPS=2` 默认可回环 / `=1` 即回滚** —— 有意。
8. **同步 `get_graph()` 无 checkpointer** —— 仅测试用。
9. **WeKnora / 扩展源不按 `permitted_doc_ids` 过滤** —— **已声明豁免**且可观测
   （`graph_rag.RECALL_SCOPE_POLICY` + `scope_exempt_paths`）；真实部署需租户/密钥级隔离。
10. **P4/P5/P8 等 10-04 报告的"未做"项** —— 多数已在 10-21 那批落地，别重复做。

---

## 9. 未验证清单（诚实列出）

以下结论为**静态推导**，需实跑确认后才能定级：

1. bge-reranker 的**真实分数分布**（A-1 的前提：负分是否常态）—— 未加载模型、未推理。
2. **实际安装的 pymilvus 版本**（E-1）—— 未核对本机 venv。
3. Milvus `query()` 无 limit 的行为（超窗口是截断还是报错）—— 未连 Milvus。
4. 真实语料规模（文档数 / chunk 数 / 每问实体数）—— P1-9/P1-12 的量化影响随规模线性变化。
5. `agent_traces` 实际增长速度与 `conversations.db` 体积 —— 未访问数据根。
6. D-3 第二跳被压制的**实际发生率** —— 需跑 `--suite multihop` + 查 `agent_traces`。
7. 端点是否在流末自发回 usage（B-2）—— 无网络/无 key。
8. 同一 thread 并发两请求时 checkpointer 层是否交错 —— 未实测。
9. CI 超时的**实际后果**（job 被 GitHub kill vs 脚本先失败）—— 未实跑。
10. 前端产物体积 —— 未跑 `npm run build`。

---

## 10. 复现命令（本机无 make）

```powershell
$env:PYTHONIOENCODING='utf-8'; $env:PYTHONPATH='C:\codePlace\VRstaff\backend'
$B='C:\codePlace\VRstaff\backend'

# 后端全量（4 进程分块；日志 $env:TEMP\vrstaff_testsafe.txt）
& "$B\scripts\dev\run_tests_safe.ps1"

# 黄金集 48 条（~13 min，门禁口径）
& "$B\.venv\Scripts\python.exe" -m app.evaluation.runner

# 动作守门套件（秒级，不调 LLM —— 最该进 CI 的那个）
& "$B\.venv\Scripts\python.exe" -m app.evaluation.runner --suite task

# 多跳套件（秒级）
& "$B\.venv\Scripts\python.exe" -m app.evaluation.runner --suite multihop

# 变异验证（~50-60 min，53 条行为变异）—— ⚠️ 会临时改写产品文件，别与别的任务并发
& "$B\.venv\Scripts\python.exe" "$B\scripts\dev\verify_e2e_catches_regressions.py"

# ruff / 前端
& "$B\.venv\Scripts\python.exe" -m ruff check "$B\app" "$B\tests" "$B\scripts"
npm --prefix C:\codePlace\VRstaff\frontend run test
```

---

## 11. 批次 7-A 实施结果（2026-10-21 实跑，非推导）

> 本节记录**已落地并实跑验证**的部分；§1~§10 的其余条目仍是待办。
> 复核状态：本节全部 ✅ = 父代理亲自实跑/逐行核对过。

### 11.1 交付风险已清零（F-1 ✅）

190 个未提交文件（123 modified + 66 untracked，+9398 行）已按主题拆成 4 个 commit：

| commit | 主题 |
|--------|------|
| `b10f72a` | fix(storage): 数据根单一真相源 + 调用预算看门狗 + seed 导入顺序修复 |
| `ec12382` | feat(orchestration): 回环 supervisor + 分层融合 + 逐答案安全规则 + 引用契约 + 成本账目 |
| `59be7b5` | feat(frontend): 浅色单主题迁移 + 样式层 + 设计系统守卫 |
| `0a41851` | docs: 同步 AGENTS.md 边界约定 + 面试手册 + 规约 + 交付物 |

提交前体检：ruff `All checks passed!`；前端 vitest 36 文件 / 323 测试全绿。

### 11.2 A 组：谎报型缺陷（6 条里落地 5 条）

| # | 处置 | 守卫（变红已验） |
|---|------|------------------|
| A-1 | `graph_rag.py` 新增 `_UNSCORED_RERANK_SCORE=-1e9` 作**纯 sort 比较键**（不进 item，避免 `-Infinity` 污染 JSON）；未打分项不再写 `rerank_score` | `tests/retrieval/test_rerank_negative_score_guard.py`（3 条变红） |
| A-2 | `search_weknora` 增 keyword-only `kb_ids`，判据用 `is not None`（显式空列表 ≠ 没配置）；局部变量改名 `target_kb_ids` | `tests/retrieval/test_weknora_kb_ids_contract.py`（6 条全红，**不 mock 被测函数本身**） |
| A-3 | 员工节点返回值补 `retrieval_results`（此前 safety 的 `context_text` 恒空 → 引用率在员工路径恒 0） | `tests/agents/test_employee_retrieval_results_guard.py` |
| A-5 | `AgentState` 声明 `handoff_rejected_reason`，`create_initial_state` 每轮清空 | `tests/graph/test_state_declared_keys_guard.py`（3 条变红） |
| A-6 | 见 §1 的 A-6 处置小节（标注 + 构造期硬闸） | `tests/test_judgment_not_live_guard.py`（22 条；4 类变异分别验红） |

**A-4 未在本批次**：编号不同源需要前端与后端一起定真相源，跨端改动，单列。

### 11.3 D-3：回环第二跳产出优先于静态优先级（人工决策：改）

`fusion.py` 新增 `select_primary_for_state(state)`：按 `dispatch_log` 里 `type=="produce"`
且 `hop == current_hop(state)` 取**本跳**产出为主答案，无产出记录才退回静态 `fusion_priority`。
`safety.py` 与 `fusion.py` 的 `__call__` 同步改用它。

**连带坑（当轮发现并修掉）**: 上一跳的答案已经带过合规声明，合并时会再贴一次 →
声明出现两次。处置：fusion 合并前对补充要点也做 `split_notices`，主答案没有的提示段才补回。
守卫 `tests/agents/test_hop_primary_priority_guard.py`（8 条；4 条变红 + 1 条声明重复变红）。

### 11.4 C 组：门禁跑得起来

- **C-1** CI：Backend Tests `timeout-minutes` 15 → 30；变异验证从 E2E job 拆成
  **独立 job `test-guard-effectiveness`（60 分钟）**（原来挂在 E2E job 里，超时被连带 kill）。
- **C-2** Backend job 新增 `python -m app.evaluation.runner --suite task`（秒级、纯账本断言）。
  多跳套件需真 LLM，**不进 CI**——它的确定性不变量已由 `tests/evaluation/test_multihop_suite.py` 覆盖。

### 11.5 E-2：新机照文档走得通

- `.env.example` 补 `JWT_SECRET_KEY=`（空值 + 说明）与 `NEO4J_URI` 端口 **7687 → 27687**
  （原值与容器映射/后端默认都不一致 → 图谱路**静默降级**，答案照样出）。
- `start.sh::ensure_env_file` 首次生成 `.env` 时自动生成 64 位随机 `JWT_SECRET_KEY`
  （已有值**绝不覆盖**，否则重启一次换一次密钥、所有人已签发 token 全失效）。
- 守卫 `tests/test_env_example_bootstrap_guard.py`（真跑 bash 函数，不 grep 源码；2 条变红）。

### 11.6 ⭐ 变异验证工具本身的假绿（当轮新发现，已修）

`scripts/dev/verify_e2e_catches_regressions.py` 判定"守卫能红"的口径是
**pytest 返回码非 0**。但返回码非 0 有两种完全不同的原因：

1. 守卫断言失败 —— 这才是"守卫能红"的证据；
2. **收集期就炸了**（语法错误/导入失败）—— 守卫**根本没跑**，但照样打印"✅ 变异后变红"。

**清单里 9 条替换串写了转义引号（`\"`），落盘后是语法错误 —— 这 9 条一直是靠 (2) 在"通过"的，
从来没证明过自己**（与本项目"替身比生产宽容 = 假绿"同族）。

三处修正：

| 修正 | 位置 |
|------|------|
| 9 条替换串改成"写入即合法"的文本（单引号外层 + `\\1`） | `BEHAVIOR_MUTATIONS` |
| `_mutate` **落盘前**编译校验 `.py`（语法错误直接报错，不落盘） | `_mutate` |
| 主循环改**三态**判定：收集期报错 ≠ 守卫能红（新增 `_is_broken_mutation`） | `main` |

登记纪律（脚本自带 `_check_registry_freshness` 反向点名"新守卫没进清单"）：
本轮 7 个新守卫**全部登记**，行为变异 46 → **53** 条。

#### 全量复跑暴露的第二种假绿：变异点选错了分支

首轮全量复跑（53 条）有 **1 条**报"变异后仍绿"：`转人工提示改回整轮次标志`。
**不是守卫坏了，是变异选错了分支**：

- `safety.py` 里有**两处** `if _hint not in answer:`（①「连续 3 轮未解决」分支、
  ②「本轮高风险拒答」分支），而 `re.search` 只匹配**第一处**；
- ① 必然蕴含 `_turn_unresolved` ⟹ ① 与 ② **总同时触发** → 把 ① 改成整轮次标志
  在生产里**行为等价**（提示照样由 ② 加上）→ 守卫**正确地**保持绿；
- 处置：用**定长 lookbehind** 精确锁定行为可观测的那一支（②）。
  本地验证：该变异让 `test_transfer_hint_reaches_new_answer` 当场变红
  （"第 2 跳的新答案没有转人工提示 —— 同一个作用域缺陷"）。

⭐ **判据（可复用）**：看到"变异后守卫仍绿"，**先问"这个变异是空操作吗"**，
再问"守卫是不是坏了"。特别地：**变异点所在的分支是不是总与别的分支一起触发**——
一起触发就意味着改它可能什么也没改变。

### 11.7 本轮实跑结果

| 项 | 结果 |
|----|------|
| `tests/` 后端全量 | **2554 passed / 5 skipped / 0 failed**（980.86 s = 16:20；基线 2498 → +56） |
| 动作守门套件 `--suite task` | 9 条，不符 0 条，门禁通过 |
| 多跳套件 `--suite multihop` | 6/6 通过，最大轮数 = 1，门禁通过 |
| 前端 vitest | 36 文件 / **323** 测试全绿（61.73 s） |
| ruff `app tests scripts` | All checks passed! |
| **变异验证（53 条行为变异，全量复跑）** | **53/53 全部变红，0 条仍绿，0 条未还原告警，退出码 0** |

⚠️ **工具自检点名的两个既有守卫（本轮未登记）**：
`tests/test_admin_user_update_semantics.py`、`tests/test_driver_api_contract.py`
—— 变异脚本的 `_check_registry_freshness` 按设计把它们点出来（报告不阻断）。
它们**不是**本轮新增的守卫，本轮未为其设计变异（避免又一次"变异点选错分支"的假绿），
留作下一批补齐项。**工具的这项自检本身是有效的**：它证明"登记清单"这件事有人在盯。

### 11.8 交付物清单（本轮 6 个 commit）

| commit | 主题 |
|--------|------|
| `82bb61b` | fix(retrieval): 精排负分 + WeKnora kb_ids 契约 |
| `d1b235c` | fix(orchestration): 员工分支回传检索结果 + state 键声明 + 回环第二跳产出优先 |
| `3f4cb61` | feat(judgment): 判定层未上线标注 + 构造期硬闸 |
| `e0a7035` | ci: 变异验证独立成 job + 动作守门套件进 CI + 新机照文档走得通 |
| `0eae722` | fix(tooling): 变异验证的假绿 + 行尾不污染工作区 |
| `6460306` | docs: 审计报告 §11 + AGENTS.md §15/§24 + CHANGELOG + 面试手册数字 |

工作区状态：**干净（0 处改动）**。

---

## 12. 批次 7-B 阶段一实施结果（2026-10-22 实跑，非推导）

> 本节只写**已落地并实跑验证**的 B-1 / B-2 / B-3。B-4~B-6 与 A-4 留到下一轮
> （决策已锁定，见 §12.5）。复核状态：本节全部 ✅ = 父代理亲自实跑 / 逐行核对过。

### 12.0 本轮用户决策（问卷拍板，全部采纳推荐项）

| 决策点 | 结论 |
|--------|------|
| 7-B 先做哪几项 | **先做 B-1 + B-2 + B-3**（可观测三件套）；B-4 / B-5 / B-6 / A-4 下一轮 |
| B-2 怎么接 | **接线** usage 开关（保留估算降级），不是"默认关" |
| B-4 保留期与存储 | **保留 7 天 + 同库定期清理**（不拆独立库） |
| A-4 编号真相源 | **后端检索格式化层**为准，前端按同一份编号渲染 |

### 12.1 B-3：node span 嵌套重复去重（虚高的 `node_ms` 修掉了）

**先量后修**（只读探针 `backend/scripts/dev/probe_span_dup_stats.py`，生产库 `mode=ro`）：

| 指标 | 实测值 |
|------|--------|
| node span 总行数 / 覆盖 run 数 | 4268 / 275 → **15.5 行/run** |
| `(run_id, name)` 重复组 | **827** |
| 最重复的 (run, node) | `run_e6869ed8d726 / agent` **15 行**（3 行各 ~4.3~4.5s） |
| `run_0005c97978f9 / intent_recognition` | **11 行**，耗时 `[6413.1, 6395.2, 6344.7, 39.7, 34.6, ...]` |

`intent_recognition` 一个节点在 275 个 run 里累计写了 **2419 行**（≈8.8 行/run）。
**3 行各 ~6.4 秒 = 同一个节点被算了 3 遍** → 大盘 `node_ms` 虚高 ≈ **2.7 倍**，
`span_count` 同样虚高，且每行一次同步 sqlite commit 也翻三倍。

根因：LangGraph 把节点的 `metadata` 传给节点**内部**的每一条链，于是"节点自身"与
"节点内部的链"带着**同一个** `langgraph_node`。

处置（`backend/app/observability/tracer.py`）：

- `SPAN_VERSION = 2`（`tracer.py:89`）写进节点 span 的 `meta` —— 老行没有这个标记，
  聚合时能把"去重前/去重后"分开看，**不假装历史数据也是准的**。
- `on_chain_start`（`tracer.py:636` 附近）判据用**父链同名**：
  父链是同名节点 → 判为同一次执行的内层链 → 跳过；
  父链是**别的**节点（子图）→ 那是一次不同的节点执行 → 照记。
  单独维护 `_chain_node_root`（跳过时**继承**父链的根与名字）——
  只查 `_open` 会让第三层把自己当顶层 → 仍然重复。
- `_close` 对被跳过的 run_id **明确不写 span**。

**历史重复行不做清理迁移**：可能误删"同一 run 内合法的同名节点两次执行"。
老数据口径用 `meta.span_version` 区分（当前生产库 `span_version=2` 的行数为 **0**，
因为修复后服务还没跑过新请求 —— 这一栏在下一轮跑完真实流量后应重新量）。

守卫：`backend/tests/observability/test_node_span_dedup_guard.py`（6 条）。
变异验证：摘掉去重后**单元级 + 真实图路径两条同时变红**（真实图复现 `alpha` 写 3 行）。

### 12.2 B-1：`setup_logging()` 接线 + 请求级 trace 打通

**为什么这是"静默"的**：改前 `setup_logging()` **全仓无人调用**，而且它只配了 structlog；
而业务代码里 **39 处**走的是 stdlib `logging.getLogger(__name__)`。
stdlib root logger 没有 handler 时，INFO/DEBUG **直接消失**（只有 WARNING 以上走
`logging.lastResort` 打到 stderr，格式还不是 JSON）。
于是"日志系统存在"与"日志真的打出来"是两件事 —— 而后者从来没成立过。

处置：

| 位置 | 做什么 |
|------|--------|
| `backend/app/utils/logging_config.py:223` | `install_root_log_handler()`：**接管 stdlib root logger**（stdout，JSON 行）。⭐ **不用 `basicConfig(force=True)`** —— 它会拔掉 root 上已有的 handler（pytest 的 caplog 就在里面），把"handler 没装上"伪装成"日志没产生" |
| `backend/app/utils/logging_config.py:134` | `TraceIdFilter`：给每条 stdlib 日志注入 `trace_id`（请求级）与 `run_id`（span 级）。`run_id` 从 tracer 的 trace 上下文读 → 业务代码**零改动**自动带上，日志与 span 靠它对齐 |
| `backend/app/utils/logging_config.py:348` | `TraceIdMiddleware`：**纯 ASGI** 中间件。⭐ 不用 `BaseHTTPMiddleware` —— 它把下游丢进另一个 task，而 Starlette 的 `StreamingResponse` 在 ASGI spec < 2.4 时又会在第三个 task 里迭代 body，contextvar 在"设置"与"读取"之间隔着任务边界，SSE 路径最先受害 |
| `backend/app/main.py:44` + `:165` | `_configure_logging()` 在 lifespan **第一件事**里接线；测试进程自动降级到 WARNING（root 级别是**进程级**的，提到 INFO 会让整个 pytest 会话刷屏） |
| `backend/app/main.py:349` | `app.add_middleware(TraceIdMiddleware)`（放在 CORS **外面**）；响应回 `X-Trace-ID`，CORS `expose_headers` 放行 |
| `backend/app/config.py:469-470` | `LOG_LEVEL` / `LOG_JSON` 两个可调面 |

**两个 id 的分工**（刻意不合并）：`trace_id` = 请求级（一个 HTTP 请求一条链，响应头回它）；
`run_id` = span 级（一次图执行 = 一个 run，与 `agent_traces.run_id` 同值）。
日志同时带两者 → 既能按请求串，也能按 run 定位到具体 span。

守卫：`backend/tests/test_logging_wiring_guard.py`（11 条）+ 给既有的
`backend/tests/test_logging_config.py` 补了 **root logger 复位夹具**
（不复位 → 一次 `setup_logging(level="INFO")` 会把整个会话后续日志级别抬到 INFO）。
变异验证（2 轮 4 处）：不装 root handler / 删掉 lifespan 接线 / 不注入 trace_id /
不注册中间件 —— **对应的守卫全部变红**。

⚠️ **有意不做**：日志文件轮转。`start.sh` 已把后端 stdout/stderr 重定向到
`logs/backend.log`，再加一个 `RotatingFileHandler` 写**同一个文件**就是两个写者抢一个文件
（交错 + 轮转把重定向打断）。轮转应在 `start.sh` 侧做，本轮未动那个脚本
（启动脚本在本机无法实跑验证，改它的风险高于收益）—— 列为下一轮待办。

### 12.3 B-2：`LLM_INCLUDE_USAGE` 从死配置接到客户端

改前：`config.LLM_INCLUDE_USAGE` 定义了、注释也写了"端点不支持时自动回退"，
但**全仓无人读它** → 端点从不被要求回 usage → 流式下 usage 恒缺 →
成本面板的"精确档"**永远是空的**，只剩估算档。而"默认不请求 usage"也不是好答案。

处置（`backend/app/utils/llm.py`）：

- `_usage_request_enabled()`（`:297`）读 `settings.LLM_INCLUDE_USAGE`；anthropic 协议除外
  （它天然回 usage，不需要开关）。
- `_build_openai(..., include_usage)` → `ChatOpenAI(stream_usage=include_usage)`
  → langchain-openai 在流式请求上加 `stream_options={"include_usage": true}`
  （已核对安装版本 `langchain-openai 1.6.6` 的 `_should_stream_usage` 实现）。
- `_llm_cache_key(cfg, include_usage)`（`:339`）把 usage 维度**进键**：
  否则降级后 `get_llm()` 还会拿回那个"会 400"的实例。
- **自验证式降级**（`chat_invoke`）：带 usage 失败 → 去掉 usage 重试一次 →
  **成功才**认定端点不支持并永久降级（`_USAGE_UNSUPPORTED` 进程级标志 + warning 日志）；
  去掉 usage **也**失败 → 抛**原始**错误。
  ⭐ 判据 `_is_bad_request_error()`（`:304`）只认 400/404/413/415/422，
  **不含 401/403/429**（密钥/权限/限流不是 usage 的锅，重试只是白花请求）；
  取不到状态码时**保守**（只在消息里出现明确的 400 形状时才认）。

守卫：`backend/tests/test_llm_usage_switch_guard.py`（19 条；用**真 ChatOpenAI**
只替换 `invoke` —— 降级走的是 `llm.model_copy(...)`，替身必须与生产的 pydantic 语义一致，
"替身比生产宽容 = 假绿"）。
变异验证（2 轮 6 处）：不接开关 / 缓存键丢维度 / 把 401 也当 400 / 去掉 usage 也失败时
仍然永久降级 —— **对应的守卫全部变红**。

⚠️ **未实连验证**：本轮禁网，**没有**对真实端点验证过 MiniMax/DeepSeek 是否接受
`stream_options.include_usage`。自验证式降级就是为此准备的兜底（端点拒绝 → 自动降级 +
显式 warning + token 口径回落到估算并标注）。**首次接真实端点时应看那条 warning 有没有出现**。

### 12.4 变异清单登记（本轮新增 10 条，53 → 63）

新增守卫 3 个文件、37 条用例，全部登记进
`backend/scripts/dev/verify_e2e_catches_regressions.py` 的 `BEHAVIOR_MUTATIONS`：

| 变异 | 期望变红的守卫 |
|------|----------------|
| 节点 span 不去重 | `tests/observability/test_node_span_dedup_guard.py` |
| `setup_logging` 不接管 stdlib root logger | `tests/test_logging_wiring_guard.py` |
| lifespan 不调用 `_configure_logging` | 同上 |
| 日志不注入 `trace_id`/`run_id` | 同上 |
| 不注册请求级 trace 中间件 | 同上 |
| usage 开关不接到客户端 | `tests/test_llm_usage_switch_guard.py` |
| 实例缓存键丢掉 usage 维度 | 同上 |
| 把 401/403 也当成"端点拒绝 usage" | 同上 |
| 去掉 usage 也失败时仍然永久降级 | 同上 |
| 降级分支不落 llm span | 同上 |

⭐ 三条踩坑记录（**锚点选择**）：

1. `raise` 在 `llm.py` 里有**两处**（降级分支内 16 空格 / 外层 except 8 空格）——
   锚点必须写死缩进（`^( {16})raise$`），否则会变异到另一处，守卫不会红。
2. 降级分支的 `except Exception:` 改成单行 `except Exception: _X = True` 会让
   **后续语句变成非预期缩进** → 落盘即语法错误 → 守卫在收集期就炸（假绿）。
   改用 `;` 同行语句（`_USAGE_UNSUPPORTED = True; raise`）才是合法替换。
3. ⭐⭐ **`re.search` 只命中第一处同名代码** → 见 §12.7（本轮真实踩中）。

### 12.7 ⭐ 本轮真实踩中：变异点选错分支 = 变异成了**空操作**

上一轮全量复跑（62 条）结果是 **61 变红 + 1 条仍绿**：
`chat_invoke 不落 span（计量出口自废 = 覆盖率归零）`。

**不是守卫坏了** —— 守卫是对的：B-2 在 `chat_invoke` 里新增了一处**同名**的
`_record_llm_span(node, llm, t0, status="ok", messages=messages, response=response)`
（降级分支，12 空格），它**排在主成功路径（4 空格）之前**；
而 `_mutate` 用的是 `re.search` → 只命中**第一处** → 变异落到降级分支上，
而主路径照常写 span → **行为等价** → 守卫正确地保持绿 → 被脚本读成"守卫没在守"。

这与 §11.6 记录的"定长 lookbehind 锁分支"是**同一族**问题，但这次的成因更隐蔽：
不是"变异点所在的分支总与别的分支一起触发"，而是**同一行代码在文件里出现了两次**。

处置（三处一起改）：

| 改动 | 内容 |
|------|------|
| 锚点锚死缩进 | `r"^(    )_record_llm_span\(...\)"`（4 空格 = 主成功路径），不再用 `\s+` |
| 补一条变异 | 降级分支那处（12 空格）单独登记，并补断言 `test_downgraded_call_still_records_span` —— 降级路径也必须落 span，否则"被降级的那次调用"（最需要被看见的一次）在成本面板上整条消失 |
| 手工验红 | 主路径那处 → `test_llm_span_coverage_guard` 3 条变红；降级分支那处 → 新断言当场变红 |

⭐ **可复用的判据**：登记变异时，替换串若**不是全文件唯一**，就必须把锚点收紧到
"缩进 + 上下文"级别；否则它会在你**新增同名代码行**的那一刻悄悄变成空操作。
自查方式：对每个替换串做 `re.findall` 计数 —— 命中数 > 1 就必须加限定。

### 12.8 ⚠️ 验证环境隔离：同一仓库的并发会话

复跑期间发现**另一个会话**（`mvs_33c80e13…`「添加虚拟办公室员工工作状态页面」）
正在同一工作区改 `app/api/tasks.py` / `app/tasks/repo.py` 并新增 office 相关测试。

- 危害不是"代码互相污染"（各改各的文件），而是**变异脚本会临时改写产品文件**：
  对方此刻保存同一个文件 → 被我的还原覆盖 → **毁掉对方的工作**。
- 处置：把复跑放进 **git worktree 隔离副本**（`C:\codePlace\vrstaff-verify`，
  checkout 到我的 HEAD），主工作区完全不动；worktree 里没有 `.env`，
  由环境变量补齐运行所需（`VRSTAFF_DATA_DIR` 取 AGENTS.md 已记录的值、
  `JWT_SECRET_KEY` 本地随机生成，不读取真实 `.env` 的密钥值）。
- ⭐ 附带一条**自检结论**：`.env` 缺失时，受影响的两个测试都会**优雅跳过/计算**
  （`test_backend_port_alignment` 的 `if not env.exists(): return`，
  `test_api_db_target_guard` 只做纯计算），所以隔离副本的基线与主工作区等价。

### 12.5 已锁定但本轮不做的决策（下一轮直接执行）

| 项 | 决策 |
|----|------|
| **B-4** trace 保留期 | **保留 7 天 + 同库定期清理**（不拆独立库）；清理走 `agent_traces` 的时间索引 |
| **A-4** `[n]` 编号真相源 | **后端检索格式化层**；前端来源面板按同一份编号渲染（不再各自编号） |
| B-5 / B-6 | 引用校验的观测出口、span 级 trace 在产品里的可见性 —— 下一轮 |
| 日志文件轮转 | 在 `start.sh` 侧做（不加第二个写者），下一轮 |

### 12.6 本轮实跑结果

| 项 | 结果 |
|----|------|
| 新增守卫 | `test_logging_wiring_guard.py` 11 条 + `test_llm_usage_switch_guard.py` 20 条 + `test_node_span_dedup_guard.py` 6 条 = **37 条全绿** |
| 手工变异验红 | B-1 2 轮 4 处、B-2 2 轮 6 处 → **对应守卫全部变红**，还原后复跑全绿 |
| 变异清单锚点自检 | 63 条逐条"正则命中 + 替换后能编译" → **0 problems** |
| ruff `app tests scripts` | All checks passed!（**注**：另一会话在途的 office 新文件有 4 处 ruff 报错，**不属于**本轮改动） |
| **后端全量 pytest** | **2590 passed / 5 skipped / 0 failed**（996.50 s = 16:36；基线 2554 → **+36**，正好等于本轮新增守卫数） |
| **离线 E2E（真实 uvicorn 子进程 + 真实 HTTP）** | **39 passed**（非 fullstack 档），其中**聊天 SSE 5 条全过** → 新加的纯 ASGI 中间件**没有打断真流式** |
| 变异验证全量复跑 | 见 §12.9 |

⚠️ **E2E fullstack 档（7 条）在隔离环境里必然红**：它要 Docker + Milvus + Neo4j +
本地 bge-m3 模型 + 已种子的 BM25 语料，而隔离副本（`VRSTAFF_DATA_DIR` 指向空目录）
这些都没有 → 报"嵌入模型加载失败, 冷却中"与"bm25_index.pkl 不存在"。
这是**环境缺失**，不是回归（同一套档需在主工作区 + 依赖就绪时才可跑）。

### 12.9 变异验证全量复跑结果（63 条）

在 **git worktree 隔离副本**（`C:\codePlace\vrstaff-verify`，checkout 到本轮 HEAD）
里跑完整轮，主工作区完全不动（原因见 §12.8）。

| 项 | 结果 |
|----|------|
| 行为变异条数 | **63**（本轮新增 10 条 + 修正 1 条锚点） |
| 变异后**变红** | **63 / 63** ✅ |
| 变异后**仍绿** | **0** |
| 变异把文件改坏（收集期报错 = 假绿） | **0** |
| 还原告警（工作区残留） | **0**（`git status` 干净） |
| 脚本结论行 | `✅ 全部守卫都证明了自己能红 —— 把被它们守的行为破坏掉, 它们确实会红, 不是永远绿的摆设` |
| 基线 | 绿（46 个守卫测试文件全通过） |

其中本轮 10 条新变异**逐条变红**：

```
B-3 节点 span 不去重(嵌套链各写一行)
B-1 setup_logging 不再接管 stdlib root logger
B-1 lifespan 不再调用 _configure_logging
B-1 日志不再注入 trace_id/run_id
B-1 不注册请求级 trace 中间件
B-2 usage 开关不接到客户端
B-2 实例缓存键丢掉 usage 维度
B-2 把 401/403 也当成'端点拒绝 usage'
B-2 去掉 usage 也失败时仍然永久降级
降级分支不落 llm span（被降级的那次调用在成本面板上消失）
```

⚠️ 工具自检仍点名两个**既有**守卫未登记（本轮未新增，故未补变异）：
`tests/test_admin_user_update_semantics.py`、`tests/test_driver_api_contract.py`（报告不阻断）。

---

# 13. 批次 7-B 阶段二实施结果（2026-10-22 实跑，非推导）

本轮做 **A-4 + B-4 + B-5 + B-6** 四项，全部由用户问卷拍板（四项分叉均采纳推荐项）。

## 13.0 本轮用户决策

| 分叉 | 决策 |
|------|------|
| 范围 | **4 项全做**（A-4 + B-4 + B-5 + B-6）；编辑前先查文件归属，验证用 worktree 隔离 |
| B-6 做到哪层 | **SSE done 带 run_id + 前端一个「查看本次 trace」入口**（**不**把 TraceRail 改成读库） |
| B-4 触发方式 | **独立保留期循环**，`TRACE_RETENTION_ENABLED` 默认开、每小时删 7 天前的行（**不**依赖 `TASK_SCHEDULER_ENABLED`） |
| B-5 出口深度 | **span meta + `/api/traces/summary` 两个字段 + 前端大盘加一行**（不落半截） |

## 13.1 A-4：引用编号对齐（谎报型缺陷）

### 症状与根因

答案里的 `[7]` 在来源面板上**永远找不到** —— 面板只显示 `[1]..[5]`。用户点不到依据，
看起来像"编的"。

根因不是某一处写错，而是**编号规则有两份**：

| | 位置 | 规则 |
|---|------|------|
| 写侧 | `app/retrieval/graph_rag.py::_build_context_text` | 按 merged 全表序号 `i+1` 编号，**空 content 占号但不渲染**（跳号，刻意） |
| 读侧 | `app/api/chat.py` 的 sources 事件 | 先 `[:5]` 再滤空 content，然后拿**数组下标**当编号 |

两套规则各算各的。另有第三处错位：`sources_acc` **跨检索节点累加** —— 回环路径下
同一个编号被下发多次，面板上的 `[1]` 可能来自第一跳、`[3]` 来自第二跳。

### 处置

- **新增 `app/retrieval/context_index.py`**：编号规则的**唯一真相源**
  （`numbered_entries` / `build_context_text` / `source_label`）。
  `graph_rag._build_context_text` 改为薄封装 —— 写侧与读侧（`api/chat.py`）同源。
- **新增 `chat.py::_build_sources_payload`**：每条来源带后端编号 `index`，
  并下发 `total` / `displayed` / `hidden`。
- **选取规则**：**被答案引用的优先入选**，其余按编号升序补位。
  理由：面板的意义是让用户点得到依据；答案引 `[8]` 时面板必须有 `[8]`。
- **只留最后一个检索节点**（= state 的覆盖语义 = safety 做引用校验时用的那份上下文）。
- 前端 `SourcesPanel` 渲染 `{s.index}`，后端缺 `index` 时**不渲染编号**而不是编一个；
  截断时显式显示"还有 N 条未展示"。

### 两条"独立"的正确性（都要守）

只把编号改对**不够**：旧实现"先 `[:5]` 再滤空"意味着，即使编号对了，
只要被引用的那条排在第 6 位之后，面板照样没有它 —— 用户依然点不到依据。
所以"编号对"与"引用的那条在面板里"是**两件独立的事**，守卫分开守。

## 13.2 B-4：trace 保留期

- `tracer.purge_traces_older_than(days)`：删除 N 天前的行。
  **days ≤ 0 一律拒绝执行** —— 参数写错（0/负数）就等于"清空整个可观测历史"，
  不可逆，所以在入口挡住。
- `config.py`：`TRACE_RETENTION_ENABLED=True` / `DAYS=7` / `INTERVAL_SECONDS=3600`。
- `main._trace_retention_loop()`：**独立于 `TASK_SCHEDULER_ENABLED`** 的清理循环。
  那个开关默认**关**（演示/测试要确定性），挂上去等于保留期形同虚设 ——
  库照旧无限增长，而配置看上去"已经配过了"。保留期是**运维需求**，不是业务功能。
- 同步 SQLite 写经 `asyncio.to_thread` 挪出事件循环。

## 13.3 B-5：引用合规率 / 幻觉引用率

- `tracer._citation_meta(outputs)`：从节点输出里提取引用计数。
  ⭐ **探针实测**（本轮新写 `scripts/dev` 临时探针）：LangGraph 的**节点链**
  `on_chain_end` 收到的 `outputs` **就是节点的返回值**（safety 节点 =
  `{"citations": [...], ...}`）；图级链也会触发 `on_chain_end`，但它没有
  `langgraph_node` 元数据 → `on_chain_start` 早退 → `_close` 找不到开口 →
  **不会多写一行 span**。这条结构只有真跑一遍图才知道，所以守卫真跑了一张最小图。
- 三个口径：`citation_cited`（指向真实证据）/ `citation_unknown`（幻觉）/
  `citation_available`（可用证据条数）。
- `aggregate_traces`：近 30 天聚合出 `citation_compliance_rate` 与
  `hallucination_citation_rate`，分母 = 合规引用 + 幻觉引用。
  ⭐ **分母为 0 时返回 `None` 而不是 0** —— "没测过"与"测过且没有幻觉"是两回事；
  0% 是在断言"没有幻觉"，混为一谈会让大盘给出**虚假的安心**。
- ⭐ `json_valid(meta)` 守卫：`meta` 是 TEXT，非法 JSON 会让 `json_extract` 抛错 →
  整个聚合查询失败 → **大盘所有指标归零**。一个坏行不该让整块大盘失明。
- 前端：`CitationQualityPanel` 加进大盘（Row 6），**没数据显示 "—" 而不是 0%**；
  比率不在前端算（后端已算好，前端再乘一遍 100 就是两份真相源）。

## 13.4 B-6：`done` 带 run_id + 「查看本次 trace」入口

- 症状：`/api/traces/{run_id}` 端点**一直存在**，但**零消费者** ——
  库里明明按 run 存着 span，前端却拿不到 id。**不是"功能没做"，是链路断在中间**：
  后端（存了，有端点）──✗── 前端（拿不到 run_id，无入口）。
- 处置：后端 `done` 事件（正常轮 + 挂起轮）带 `run_id`；
  前端 `chat` store 存 `runId`，消息底部加「查看 trace」入口，
  新增 `TraceRunDrawer`（展示本轮节点/LLM/工具逐条耗时 + safety 的引用校验计数）。
- **刻意不做**：不改 TraceRail 去读库 —— 流式阶段库里还没有本轮的 span，读出来是空的；
  TraceRail 继续管"正在发生什么"，抽屉管"已经发生了什么"。

## 13.5 本轮新增守卫（7 个文件）

| 文件 | 断言数 | 守的是什么 |
|------|--------|-----------|
| `backend/tests/retrieval/test_context_index_numbering_guard.py` | 10 | 编号规则**只有一份**（graph_rag 必须**委托** context_index，函数体里不得再出现 `i+1`）；写侧产出的编号与 `citation.py` 读侧解析的编号一致 |
| `backend/tests/test_sources_index_alignment_guard.py` | 11 | 每条来源带后端编号；**被引用的优先入选**；截断条数显式下发；跨节点不累加 |
| `backend/tests/observability/test_citation_metrics_guard.py` | 8 | 真跑最小图断言 span meta 带引用计数；分母 0 → `None`；坏 meta 不让大盘失明 |
| `backend/tests/observability/test_trace_retention_guard.py` | 8 | 默认开 + **独立于**任务调度器；只删超期行；days ≤ 0 拒绝执行 |
| `backend/tests/test_sse_run_id_guard.py` | 4 | `done` 带 run_id（挂起轮也带）；**三处 id 同号**（done 下发 == handler.run_id == trace 上下文） |
| `frontend/tests/sourcesCitationIndex.test.ts` | 10 | 前端编号照搬后端（不许用数组下标）；`hidden` 搬进 store；截断要显式告知 |
| `frontend/tests/traceRunEntry.test.tsx` | 11 | `done` 记 run_id；入口与抽屉真的接上；**没数据显示 "—" 不显示 0%** |

合计 **后端 41 + 前端 21 = 62 条断言**。

> ⭐ 数字来源：**实跑收集数**，不是手数。
> 后端用 `pytest --collect-only -q` 对这 5 个文件定点收集（实测 41 tests collected）；
> 前端数 `it()`/`test()` 调用点。
> 初稿里写的是「后端 39 / 合计 60」—— **手数会错**：写文档时按当时的印象记了分文件条数，
> 而文件在提交前又增删过用例（`test_sources_index_alignment_guard.py` 实际是 11 条，不是 12）。
> 交付物里的数字必须能被一条命令复现，否则下一个人没法判断它是不是还成立。

### 两条既有守卫被本轮改动撞到（改的是断言位置，不是意图）

- `tests/test_sources_jump.py::test_sources_payload_includes_doc_id_key`：
  断言 `"doc_id"` 出现在 `_stream_response` 源码里；载荷构造搬进 `_build_sources_payload` 后
  位置变了。**改成两段断言**：载荷函数里有 `doc_id` **且** `_stream_response` 确实调用它 ——
  只查载荷函数会让人把它与 SSE 路径断开而守卫照样绿（假绿）。
- `frontend/tests/chatStoreEmployeeEvents.test.ts`：TRANSIENT_RESET 的精确列表从
  11 项 → **13 项**（新增 `sourcesHidden` / `runId`）。
  ⭐ 顺手补了一条守卫：TRANSIENT_RESET 的每个键都必须是 `SseSlice` 的真实字段 ——
  精确列表断言只能盯住 TRANSIENT_RESET 自身的增删，**拼错一个键名**（如 `sourcesHiden`）
  它照样绿，而那个字段永远不会被清。这条守卫当场抓出一处**既有**漂移：
  测试里的 `initial()` helper 连早前的 `stopNotice` 都没镜像。

## 13.6 变异清单

- **新增 9 条**（A-4 三条 / B-5 三条 / B-4 两条 / B-6 一条），登记在
  `backend/scripts/dev/verify_e2e_catches_regressions.py`。
- ⭐ **顺手收紧两条既有锚点**（此前 `re.findall` 命中 **2 次**，只靠"先出现的那处"取胜）：
  - Milvus flush：`chroma_store.py` 里有**两处** `collection.flush()`（插入路径 / 删除路径），
    缩进一模一样 → 改用**插入路径独有的后续注释**做前瞻；
  - 图谱权限：`app/api/graph.py` 里有**两处**同形调用（全图查询 12 空格 / 节点详情 8 空格）
    → 改用**精确缩进**。

  两者仍指同一行，**行为零变化**，但不再依赖"文件里谁先出现" ——
  哪天前面多一行同名代码，变异就会落到别处变成**空操作**（守卫照样绿）。
  这正是本项目已沉淀的教训："同一行代码出现两次时必须锚死缩进/上下文"。
- ⚠️ **前端守卫暂不进清单**：本脚本的用例跑器要能按扩展名分发到 vitest，
  而那套分发尚在落地中。若在只有 pytest 跑器时登记 `.ts` 用例，pytest 会报
  `file or directory not found` —— 返回码非 0 但**不是断言失败**，会被误判成
  "守卫抓到了变异" = **假绿**，比不登记更糟。
  前端守卫的"能红"证明先用**手工逐条变异**完成（见 §13.7）。

## 13.7 本轮实跑结果

| 项 | 结果 |
|----|------|
| 新增守卫 | 后端 5 文件 41 条 + 前端 2 文件 21 条 = **62 条全绿**（条数取实跑收集数，见 §13.5） |
| **前端守卫手工变异验红** | 4 条（编号不映射 / hidden 不搬运 / done 不记 run_id / 没数据显示 0%）→ **全部变红**，按字节还原后全量 vitest 恢复绿 |
| 变异清单锚点自检 | 77 条逐条"正则**唯一命中** + 替换后可编译 + 探针可见 + **非空操作**" → **0 problems** |
| **前端全量 vitest** | **39 文件 / 368 测试全绿**（基线 367 → +1 = 本轮补的那条 TRANSIENT_RESET 键名守卫） |
| ruff `app tests scripts` | ⚠️ 初稿写的"All checks passed"当时只对我**列出来的 6 个文件**跑过，**不是全量**；补跑全量后发现**新增守卫文件里有 9 个错**（UP035/UP006/I001/F401），**会直接打断 CI**（CI 的 lint 步骤就是 `ruff check app/ tests/ scripts/`，`.github/workflows/ci.yml:53`）→ 已修（`e4231e0`），复跑 **All checks passed!** |
| **后端全量 pytest** | 见 §13.9 |
| 变异验证全量复跑 | 见 §13.9 |
| 离线 E2E | 见 §13.9 |

## 13.8 ⭐ 本轮真实踩中：工作区被**变异验证脚本的兜底还原**覆盖（本轮新发现，已定位到具体代码行）

本轮实施中途，我改过的 5 个后端文件（`api/chat.py` / `main.py` / `config.py` /
`observability/tracer.py` / `retrieval/graph_rag.py`）在 **同一秒**（mtime 全部
`10/22 06:13:42`）被**回退到 HEAD**，而**未跟踪的新文件、测试文件与前端文件
都活了下来**。

取证结论（**已定位到具体代码行，并逐条独立复核过**）：

### 根因：不是 git 操作，是变异脚本的兜底还原路径

**`backend/scripts/dev/verify_e2e_catches_regressions.py` 的 `finally` 兜底**：

- 启动时对每个待变异文件拍一张**字节快照** `pristine`（`:1133`）；
- 结束时在 `finally` 里调 `_assert_all_restored()`（`:1215`），
  其判定条件是 **「当前字节 != 启动快照」即视为"未还原"，并 `p.write_bytes(pristine[p])`
  写回启动快照**（`:1138-1148`）。

于是：**脚本运行期间有人改了同一个文件 → 与启动快照不同 → 被判"未还原" → 被写回旧快照
→ 那份改动消失**。而写回的正是 HEAD 内容，所以 `git status` / `git diff`
**显示干净、零信号** —— 最阴的一点：不是"改坏了"，是"把你改的东西抹掉了，还装作没动过"。

### 三条互相独立的硬证据

1. **脚本自己的输出直接点名了受害者**：`%TEMP%\vrstaff_mutverify2.log`（mtime
   `10/22 06:13:42`）里有
   `[verify] ⚠️ 以下文件未还原, 正在恢复: graph_rag.py, chat.py, tracer.py, config.py, main.py`
   —— 点名的 5 个文件名与被回退的 5 个**完全一致**。
2. **mtime 全部相同**（= 06:13:42），与该脚本退出时刻（epoch 1792620822517 = 06:13:42.5）
   **同一秒**。正常路径的还原走 `_mutate` 的内存快照（**保留原 mtime**）；
   只有兜底路径的 `write_bytes` 会把 mtime 刷成当下 —— 这正是它们 mtime 全同的原因。
3. **reflog 干净是对的**：脚本不碰 git，直接按字节覆写文件。

> ⚠️ 初稿在这里归因成「**外部进程**（另一会话或其工具链）未知回退」——
> **方向对、根因链条错**：当时排除了 git 与测试套件，却把"变异脚本"也排除了
> （理由是"它只做内存快照还原"），**没看到它还有一条 `finally` 兜底路径会按字节写回启动快照**。
> ⭐ 教训：**排除一个候选时，要排除它的**所有**路径，而不是它最常见的那条**。
> （定位线索来自另一会话的独立分析，我逐条复核后确认成立，并补上了代码行号与日志原文。）

⭐ **处置与教训**：

1. **改完立刻提交**。本次在回退发生后重做了 5 个文件的改动并分 3 个 commit 入库；
   之后每次改完一个文件组就提交 —— 被回退时 `git checkout HEAD -- <文件>` 秒级恢复。
2. **提交时只暂存自己的 hunk**。`verify_e2e_catches_regressions.py` 正被另一会话改着
   （他们加了 vitest 跑器与"虚拟办公室"变异条目）。做法：
   在 **worktree** 里改出"HEAD + 我的改动"的版本 → `git diff --output=<patch>` →
   `git apply --cached <patch>` → 提交。工作区里对方的改动**原样保留**
   （提交后状态是 `MM`：暂存区是我的，工作区里还叠着他们的）。
3. ⭐ **因为这个耦合，前端变异才不进清单**：我登记的前端变异依赖对方的 vitest 分发器；
   若我的提交不含它，pytest 拿到 `.ts` 文件会"报错但被判成守卫能红" = 假绿。
   与其埋一颗定时炸弹，不如先手工验红 + 在清单里写明原因与补登记条件。
4. ⭐ **本轮后续所有变异验证都改在隔离 worktree 里跑**（`git worktree add --detach`），
   主工作区**一行都没被碰** —— 这条纪律是这次事故换来的，也是本轮 72/72 复跑能
   与另一会话并行进行的前提。

## 13.9 本轮全量实跑结果（隔离 worktree，主工作区不动）

| 档位 | 命令 | 结果 |
|------|------|------|
| **变异验证全量复跑** | `python scripts/dev/verify_e2e_catches_regressions.py`（隔离 worktree，72 条行为变异） | **72/72 全部变红 / 0 仍绿 / 0 改坏（假绿）**；结论行「✅ 全部守卫都证明了自己能红」 |
| **后端全量 pytest** | `pytest tests/` 分 4 组顺序跑（明细见下） | **2632 passed / 5 skipped / 0 failed** |
| **离线 E2E（常规档）** | `pytest tests_e2e -m "e2e and not fullstack" --offline-llm` | **39 passed**（212.74 s） |
| **离线 E2E（fullstack 档）** | `pytest tests_e2e -m "e2e and fullstack" --offline-llm` | **7 passed / 1 failed**（144.15 s）—— 失败项是**既有**缺陷，见 §13.10 |
| **前端全量 vitest** | `vitest run`（⚠️ 在**含另一会话在途改动**的主工作区跑 → 两侧无互相干扰） | **39 文件 / 368 测试全绿** |
| **ruff** | `ruff check app/ tests/ scripts/`（= CI 那一行） | All checks passed!（修完 9 个错之后） |
| **tsc** | `tsc --noEmit` | exit 0 |

### 后端全量 pytest 的分组明细

| 组 | 范围 | 结果 | 耗时 |
|----|------|------|------|
| g1 | `tests/`（排除 `learn_l1..l5` 与 `evaluation`） | **2311 passed / 5 skipped / 0 failed** | 916.82 s |
| g2 | `tests/evaluation` | 102 passed | 23.54 s |
| g3 | `tests/learn_l1` + `tests/learn_l2` | 51 passed | 9.60 s |
| g4 | `tests/learn_l3` + `l4` + `l5` | 168 passed | 20.11 s |
| | **合计** | **2632 passed / 5 skipped / 0 failed** | ≈ 16.5 min |

⭐ **数字可对账**：改动前基线 **2590 passed / 5 skipped**；
本批次新增 5 个后端守卫文件共 **41** 条（§13.5），`tests/test_sources_jump.py`
把一条断言拆成两条（+1）→ 2590 + 41 + 1 = **2632**。
实测与推导**完全一致** → 既没有漏跑，也没有多跑。

⚠️ 分 4 组顺序跑是刻意的：Windows 下全量单进程有内存崩溃史（`make test-safe` 的由来），
分组既能规避它，又能把失败**按组归因**（本轮就靠它把问题锁在 g1 的一个文件里）。

### ⚠️ 首跑 5 条失败：定位为**隔离副本缺 `.env`**，不是产品回归

首跑 g1 报 5 条失败，全在 `tests/test_isolation_guard.py`：
`test_writing_conversation_does_not_touch_prod_db` / `..._message_...` /
`test_users_table_also_isolated` / `test_documents_table_also_isolated` /
`test_under_test_path_is_not_production`。

- **失败形态**：`prod` 与 `tmp` **打印出来是同一个路径**（都在 pytest 临时目录下）。
- **根因**：`_prod_db_path()`（`backend/tests/test_isolation_guard.py:44`）**只读 `backend/.env` 文件**
  —— 它刻意**不能**读 `settings.SQLITE_PATH`：守卫生效时那个值已被指向 tmp_path，
  读了断言就永远成立 = 假绿。隔离副本里没有 `.env` → 落到回落分支③
  「返回 live settings.SQLITE_PATH」→ **prod 恰好等于 tmp** → 5 条核心防线自证失败。
- **处置**：在隔离副本补一个**最小** `.env`（只写
  `SQLITE_PATH=C:/vrstaff-data/sqlite/conversations.db`）→ 同文件 **10 passed**；
  主工作区（真 `.env`）同文件也是 **10 passed**。
  ⭐ 补 `.env` 时**只写 `SQLITE_PATH`、不写 `VRSTAFF_DATA_DIR`**：
  根一旦显式，派生规则会把根当权威、连 conftest 显式给的隔离路径一起覆盖 →
  E2E 会直接写生产库（这是本项目"分裂脑"的同款陷阱）。
- ⭐ **本轮的一个提醒**：隔离副本不是"少依赖就能跑"——
  **凡是从 `.env` 文件读配置的守卫，都要求副本里有等价的 `.env`**。
  否则它会拿"临时库"当"生产库"来比，5 条防线一起红，而报错完全指不到真因。

### 本轮踩到的三个环境坑（报错全都指错方向）

1. **`Start-Process -ArgumentList` 不给含空格的参数加引号**：
   `-m "e2e and not fullstack"` 被拆成 4 个参数 → pytest 报
   `ERROR: file or directory not found: and`（exit 4，3 秒就退）。
   症状像"用例写错了"，真因在**启动方式**。修法：自己拼 `'"' + expr + '"'`。
2. **PowerShell 5.1 按 ANSI 读无 BOM 的 `.ps1`**：
   脚本里的中文注释被按 GBK 解码，可能把语法搞坏，表现为**变量静默变 `$null`**
   （`Test-Path` 报"参数为 Null"、`-ArgumentList` 报"元素包含 Null 值"）。
   修法：临时脚本一律**纯 ASCII**。
3. ⭐ **验证范围要等于宣称范围**：§13.7 那句「ruff app tests scripts → All checks passed」
   当时只对我**列出来的 6 个文件**跑过，却写成了全量口径；补跑全量才发现 9 个错会**打断 CI**。
   这与"替身比生产宽容"同族：**验证比宣称窄，比失败更贵**。

## 13.10 本轮新发现（当时未修；处置见 §14）

**摄取 `status=ok` 但图谱抽取零产出**
（fullstack 档 `test_e2e_fullstack.py::test_ingest_populates_graph_metadata` 变红）

- **现象**：`status=ok`、`chunk_count > 0`，但 `entity_count=0`、`relation_count=0`。
- **证据**（E2E 子进程日志 `uvicorn_e2e.log`）：
  `[extractor] 单块抽取失败（跳过）: JSONDecodeError: Expecting value: line 1 column 1 (char 0)`
  —— 抽取器逐块解析 LLM 返回时 JSON 解析失败，**逐块跳过**（不是整体抛错）。
- **根因（两处叠加）**：
  ① `app/ingestion/ingest.py:607` 的 `except Exception` 只在**整块抽取抛异常**时才把
     `status` 降级为 `partial`；而 `app/ingestion/extractor.py` 逐块 catch 后**跳过该块**
     → 不抛异常 → `status` 留在 `ok`，计数却是 0。
     即：**状态字段没有反映"抽取全失败"这件事** —— 对外表现是"摄取成功，但图谱是空的"。
  ② 本次离线档里，假 LLM 没有"图谱抽取"剧本（`backend/scripts/dev/fake_llm_server.py`
     的剧本表只有 `IntentResult` 结构化输出与业务工具两类），返回的不是抽取 JSON
     → 每块都 JSONDecodeError。**即使换真 LLM**，只要某块的返回不是合法 JSON，
     也会落到同一条"静默跳过"路径。
- **与本轮改动的关系**：**无关**。本轮只动引用编号 / 来源载荷 / trace 保留期 / 引用指标 / run_id，
  抽取链路（`app/ingestion/`）一行未动。
- **建议修法**（等你拍板，本轮**未动代码**）：
  在 `extract_from_chunks` 里统计**解析失败的块数**，
  **全部块都失败**时抛异常 → `status` 自然降级为 `partial`
  （与 `ingest.py` 既有注释里写的语义一致）；部分块失败保持 `ok` + warning。
  守卫：断言"抽取全失败 ⇒ `status=partial` 且计数字段存在"。
  ⚠️ 这要改 `ingest.py` 的状态语义，属于**本轮批准范围之外**，所以先记录不实施。

### 发现 2：变异验证脚本的兜底还原会**摧毁并发编辑**（工具缺陷，本轮未修）

- **现象与根因**：见 §13.8。`verify_e2e_catches_regressions.py:1138-1148` 的
  `_assert_all_restored()` 判定条件是「当前字节 != **启动快照**」= "未还原"，
  然后 `write_bytes` **写回启动快照**。
  ⭐ 判据把"**别人在我运行期间写的改动**"当成了"我没还原干净" → **主动覆盖掉它**。
  而 `_mutate` 本身是**逐条变异、逐条还原**的，正常路径根本不需要这条兜底 ——
  兜底是为"脚本中途崩了"准备的，它却在"一切正常"时误伤。
- **建议修法**（本轮**未实施**，理由见下）：
  ① 兜底只针对**本次 `_mutate` 实际动过**的文件（记录 `mutated_paths`），
     而不是全部 `pristine` 列表 —— 后者把"我之外的人改过的文件"也纳入了还原范围；
  ② 兜底触发时**先报告再写回**（把被写回的文件名打进日志已经做了，
     但要额外提示"这些文件可能包含你在运行期间的编辑"）；
  ③ 长期解法：跑变异验证**一律在隔离 worktree 里**（本轮已改，见 §13.8 教训 4）。
- ⚠️ **为什么本轮不动它**：
  ① 该脚本在另一会话有**在途改动**（vitest 跑器 + 办公室变异条目）→ 写集耦合，
     改它要重做"只暂存自己的 hunk"那一套；
  ② 它是 **CI 的验证基础设施**，改兜底语义后必须重跑一次全量变异验证（60+ 分钟）
     才能证明"改完没把验证能力改坏"；
  ③ 对方已声明不再跑它 → 短期风险已下降。
  → 列为下一轮单独处理项（属于"验证工具自身可靠性"，与产品代码无关）。
  ⚠️ **2026-10-22 批次 7-C 已修**：见 §14.3（工具兜底只认"自己的残留"）。
  另在本轮复跑中发现该脚本的另一类事故源（另一会话的旧基线 checkout 会**静默回退**
  已入库的工具修复，并删掉已提交的守卫文件），见 §14.3.3。

---

# 14. 批次 7-C：§13.10 两条发现的修复 + ⭐ E2E 跨进程路径隔离（2026-10-22 实跑）

## 14.0 本轮做了什么

| # | 项 | 类型 | 提交 |
|---|---|---|---|
| 1 | 摄取状态诚实性（全块抽取失败 ⇒ `status=partial`） | 产品 | `078d27e` |
| 2 | 假 LLM 补图谱抽取剧本（按 system 提示词匹配） | 测试基础设施 | `078d27e` |
| 3 | 变异脚本兜底还原只认"自己的残留" | 工具 | `1e59905` |
| 4 | AGENTS.md 第 25 条纪律（三条） | 文档 | `d0c52d9` |
| 5 | ⭐ E2E 用例读被测进程文件时必须用**被测侧权威路径** | 测试基础设施 | `94c7c8e` |
| 6 | 路径隔离守卫补强（权威路径"名字在但值是空"也要红） | 守卫 | `5d8249d` |
| 7 | AGENTS.md 第 26 条纪律（跨进程路径纪律） | 文档 | `ef43ee1` |
| 8 | CHANGELOG 批次 7-C 条目 | 文档 | `885d5c1` |
| 9 | 变异脚本：清单补登记 4 条 + stdout UTF-8 重配 | 工具 | ⏳ 未提交（属另一会话写集，已合并，等对方提交） |

**5 是本轮真正的收获**：它不是"修一个红"，而是**发现 7-B 报告里的一次"全绿"是假绿**。

## 14.1 发现 1 的修法：状态字段不许撒谎

- **产品**（`app/ingestion/extractor.py`）：新增 `ExtractionFailed`；内部 `_extract_one()` 返回
  `(结果, 是否成功)`；`extract_from_chunks` 在**全部块都失败**时抛 `ExtractionFailed`
  → 下游**已有的**降级路径接管（`ingest.py:607` 的 `except Exception` → `status=partial`
  + 降级日志，向量仍写入 = 合法降级）。
  ⚠️ 部分块失败**不抛**（其余块的产出仍然有效），只记汇总 warning。
  ⚠️ `extract_from_chunk` 的公共契约（失败返回空结构、不抛）**没动** —— 4 条既有测试依赖它。
- **为什么是"全部失败才抛"**：部分失败时向量仍然写进去了、图谱有一半内容，
  `status=ok` + 计数字段是**诚实的**；全部失败时图谱是空的而状态说"成功"，那才是撒谎。
- **测试基础设施**（`scripts/dev/fake_llm_server.py`）：假 LLM 增加 `ScriptedTextReply`
  —— 按 **system 提示词**匹配回纯文本（特征串取自产品常量 `EXTRACT_SYSTEM_PROMPT` 首行）。
  ⭐ 原先的剧本表只按**工具名**匹配，而图谱抽取是**无 tools 的普通 invoke** → 永远命中不上
  → 每块都 JSON 解析失败 → 抽取零产出。
- ⚠️ **为什么不只改产品**：只改产品（`status` → `partial`）会让 fullstack 档"变绿"，
  但那条用例的断言是 `if status == "ok": ...` 的形状 —— 降级后**断言整段被跳过**
  → 图谱写入路径**无人验** → 变成**橡皮章**。所以必须同时让离线档真走到 `status=ok` + 计数 > 0。

## 14.2 发现 2 的修法：工具兜底只认"自己的残留"

- `MUTATED_SNAPSHOTS`：登记**本次运行实际变异过**的文件与当时的**变异态字节**。
- `_restore_leftover_mutations(pristine)`（模块级函数，可被守卫直接调）：
  - 当前字节 == 我的变异态 ⇒ 是我的残留 ⇒ **还原**；
  - 当前字节 == pristine ⇒ 本来就没脏；
  - **两边都不等 ⇒ 有人在我运行期间改了这个文件 ⇒ 只报告，绝不写回**。
- 那行 `⚠️ 以下文件未还原, 正在恢复` 现在只列**我的**残留；别人的改动走
  `ℹ️ ... 不动它们`。⭐ 那一行曾经是**事故报告**而不是警告（它点名的恰恰是受害者）。
- 守卫：`backend/tests/test_mutation_script_restore_scope_guard.py`（5 条，直接调模块级函数）。
- 手工验红 **5/5**：3 条登记在清单里的正则变异（抽取守卫那三条）
  + 2 条针对工具自身修复的变异（把"只报告不写回"改回"见到差异就写回"）。

## 14.3 工具侧细节 + 变异清单治理

### 14.3.1 工具修复的代价：必须重跑一次全量变异验证

改的是 **CI 的验证基础设施** → 必须证明"改完没把验证能力改坏" → 全量复跑（**79 条**，
隔离 worktree，脱离会话跑，实测 ≈ 25 分钟）。

### 14.3.2 变异清单的新登记纪律：反向点名

脚本内 `_check_registry_freshness()` 会扫 `tests/` 下所有"名字像守卫"的文件，
**没进清单就点名报出**。本轮新增的 `tests/test_e2e_path_isolation_guard.py` 会被它点名 →
所以必须登记。⭐ 这比"靠自觉"可靠：**新守卫忘了登记，会被工具当场叫出来**。

### 14.3.3 ⭐ 另一类事故源：并发会话的旧基线 checkout 会**静默回退**已入库的修复

本轮开工时 `git status` 出现两条既不属于我、也不像有意为之的改动：

- `D backend/tests/test_mutation_script_restore_scope_guard.py` —— **已提交**的守卫文件在工作区被删；
- `backend/scripts/dev/verify_e2e_catches_regressions.py` 里 `MUTATED_SNAPSHOTS` /
  `_restore_leftover_mutations` **0 处命中**，而 HEAD 版本有 6 处 —— 该文件回到了**旧基线**。

⇒ 另一会话在某个时刻做过 `git checkout <旧基线> -- <路径>` 这类操作：
它会把**别的工作区里已入库的修复**一起回退（`git checkout <commit> -- .` 会**删除**
目标 commit 里没有的文件），而且**不留任何痕迹**（git 只知道自己被要求做的事）。

**处置（不代劳重写）**：我的修复以 `git diff 078d27e 1e59905` 形式生成补丁，
`git apply --check` 确认**能干净套用**在对方的旧基线版本上 → 套用 → 双方改动共存
（对方的 vitest 跑器增量 + 我的兜底范围修复）。此后对方无论怎么提交，
**提交出去的那份都带着我的修复** ⇒ 回退风险消除。
⭐ 教训：发现对方工作区"看起来像旧版本"时，**先确认能不能干净合并**，再决定是
"通知对方重贴"还是"我方套补丁"—— 后者能**当场消除风险**，而不只是转达。

### 14.3.4 ⭐ 清单的"反向点名"当场抓出**我自己的漏登记**

第一次全量复跑时，脚本开头就打出了：

```
[verify] ℹ️ 以下守卫尚未进变异清单(未被证明有效, 也不阻断 CI):
[verify]    · tests/test_admin_user_update_semantics.py
[verify]    · tests/test_driver_api_contract.py
[verify]    · tests/test_mutation_script_restore_scope_guard.py
```

- 第 3 条是**我本轮自己新增**的守卫（`test_mutation_script_restore_scope_guard.py`）
  —— 我做完"5/5 手工验红"就以为齐了，**没登记进清单** ⇒ 它从未被流水线证明过。
  ⭐ 这正是该机制存在的意义：**"忘了登记"是纪律失效最常见的形态，而且它不会报错。**
- 前两条是**既有**缺口（本轮之前就没人登记），不是本轮引入。

**处置**：三条全部补登记，并各自配一条**破坏产品行为**的变异：

| 守卫 | 变异 | 期望 |
|---|---|---|
| `test_mutation_script_restore_scope_guard.py` | 把兜底改回"见到差异就写回启动快照"（**变异本脚本自己**） | 别人的改动被写回 ⇒ 守卫红 |
| `test_admin_user_update_semantics.py` | `if "team_id" in sent:` → `if req.team_id is not None:` | 显式 null 不再清空团队 ⇒ 守卫红 |
| `test_driver_api_contract.py` | 图谱统计的 `.data()` → `.fetchall()`（sqlite3 取数法） | 恒为 0 的那块面板 ⇒ 守卫红 |

⚠️ 第一条**变异的是验证脚本自己** —— 但运行中的进程用的是**已加载的字节码**（不受影响），
子进程 import 时才看到变异态 ⇒ 守卫能红，而**这一轮验证自身的安全网完好**。
⚠️ `app/api/dashboard.py` 是 **CRLF** 文件 ⇒ 锚点**不能带裸 `$`**
（`$` 只匹配 `\n` 之前，遇到 `\r\n` 会落在 `\r` 后面 → 匹配不到）。三条锚点均已用
`re.findall` 核过命中数 = 1。

### 14.3.5 ⭐ 插曲：基线红 —— 根因是**我自己强杀留下的残留**

复跑第一轮，脚本在基线阶段就报「❌ 基线就红, 变异验证无意义」，
两条红在 `tests/test_permissions_semantics.py`。第一反应是"产品回归"，
但 diff 显示 worktree 里 `app/agents/employees.py` 有一处：

```diff
-            permitted_doc_ids=state.get("permitted_doc_ids"),
+            permitted_doc_ids=state.get("permitted_doc_ids") or None,  # 变异
```

⇒ 这是**我强杀上一轮变异脚本时留下的变异态**（`Stop-Process -Force` 不走 `finally`
兜底 ⇒ 还原逻辑没执行）。

⭐ 三条可复用的结论：
1. **强杀变异脚本会留下变异态** —— 处置是在**隔离 worktree** 里 `git checkout -- <file>`；
   在**主工作区**绝不能这么干（会抹掉别人的在途改动）。
2. 脚本"基线就红就中止"这个设计是对的：它把"环境/残留问题"与"守卫无效"分开了 ——
   否则一整轮变异结果全是噪声。
3. 残留的**识别特征**是文件里带 `# 变异` 标记 —— 一眼可辨，不必逐行读 diff。

## 14.4 ⭐⭐ 本轮新发现：E2E 两条 BM25 用例转红 —— 根因在**测试基础设施**，不是产品

### 14.4.1 现象

批次 7-C 复跑离线 E2E，fullstack 档 **6 passed / 2 failed**，两条红的失败形态是：

```
FileNotFoundError: [Errno 2] No such file or directory:
  'C:\\Users\\王海彬\\AppData\\Local\\Temp\\vrstaff_e2e_iso\\bm25_index.pkl'
```

（`test_bm25_keyword_path_is_reachable_after_ingest` / `test_failed_ingest_does_not_overwrite_existing_bm25`）

### 14.4.2 根因：两个进程，两个环境

| 进程 | `BM25_INDEX_PATH` 从哪来 | 实际值 |
|---|---|---|
| uvicorn 子进程（被测） | `tests_e2e/conftest.py:246` 注入 | `<pytest tmp>/e2e_server0/bm25_index.pkl` |
| pytest 本体（测试） | 自己的 env / `.env` | `%TEMP%\vrstaff_e2e_iso\bm25_index.pkl`（我的 runner 脚本设的） |

而用例读的是**测试进程自己**的 `settings.BM25_INDEX_PATH`（修前 `test_e2e_fullstack.py:501`、`:542`），
服务端写的是**子进程**的那条路径 —— **两条路径不是同一个**。

### 14.4.3 四条独立证据（排除"产品回归"）

1. 服务端日志里 BM25 是**活的**：`[graph_rag] 召回路径 3/5 路无结果: 存活=['vector', 'bm25']`
   （`pytest-1592\e2e_server0\uvicorn_e2e.log`）。
2. 服务端**确实写了**索引文件：`pytest-1592\e2e_server0\bm25_index.pkl`，**34913 字节**，
   mtime `08:38:41`（= 摄取完成时刻）。
3. 失败路径 `%TEMP%\vrstaff_e2e_iso\bm25_index.pkl` 在磁盘上**不存在**
   （该目录下只有 `uploads/`）—— 服务端从没往那儿写。
4. 同一批产物的**常规档**日志写着 `[bm25] 索引文件不存在: ...\pytest-1591\e2e_server0\bm25_index.pkl`
   —— 常规档没有摄取，索引本就不该存在，与本条红无关（排除"索引从未被写过"这一解释）。

⇒ **服务端写入路径一直是对的**（`ingest.py:368` 的 `index.save(settings.BM25_INDEX_PATH)`
用的是子进程 env 注入的路径）。错的只有"测试读哪一份"。

### 14.4.4 ⭐ 更值钱的一半：7-B 那次的"绿"**验的不是被测进程写的那份文件**

7-B 报告里 fullstack 档是「7 passed / 1 failed」，这两条 BM25 用例**当时是绿的**。
按上面的路径错位反推：那个"绿"**不成立**。下面每一条都是**可证实的事实**，
不依赖任何猜测：

1. **两个路径确实不是同一个**（代码事实）：服务端写 `tmp_dir/bm25_index.pkl`
   （conftest 注入子进程 env）；用例读 `settings.BM25_INDEX_PATH`（**pytest 进程自己**的）。
2. **pytest 进程那个路径究竟指向哪**（实测）：在隔离副本里跑
   `python -c "import app.config as c; print(c.settings.BM25_INDEX_PATH)"` →
   **`D:/vrstaff-data/sqlite/bm25_index.pkl`** —— 因为隔离副本的最小 `.env`
   只钉了 `SQLITE_PATH`、**没有钉数据根** → 根仍是默认值 `D:/vrstaff-data`。
   ⇒ 即：**7-B 那两条用例读的是 `D:` 上那个索引，而 E2E 服务端从头到尾没往那儿
   写过一行**（服务端写的是它自己的 tmp 目录）。
3. ⇒ 那三条断言（索引非空 / 搜『报销』能命中 / 新文档关键词能搜到）验的是
   **另一个文件**，不是被测进程写出的那份。
4. **为什么当时还能"绿"**：那个文件**当时恰好存在且可读**，而它的内容来自
   **共享的开发 Milvus**（fullstack 档按设计会真写 Milvus）⇒ 别的进程重建出来的
   索引里会混进 E2E 上传的文档。
   ⭐ 实证：**当前生产索引 `C:\vrstaff-data\sqlite\bm25_index.pkl`（120 条）里
   躺着 3 份 E2E 测试文档**，含 T7 那个 `-9001` 探针的独特关键词：
   `doc_ffd9729bc039_chunk_0` = "ZQ1612c8ab-9001"。
   ⇒ 断言之所以能成立，靠的是**别的进程恰好在运行期间重建过那个索引**，
   属于**时序运气**，不是被测行为。
5. 顺带一个更糟的隐患：那次读的是 **`D:`**（2026-10-20 起就是每 16 秒复位一次的
   USB 外接盘）⇒ 一旦它读不到，E2E 会**挂住**而不是红。

⭐⭐ **同一个坑在同一个文件里踩了两次**：SQLite 版（用例直接改 `settings.SQLITE_PATH`，
改的是**生产库**，见 `test_e2e_fullstack.py:421-429` 的注释）当时修了，
**BM25 版没顺手修** —— 因为两处长得不一样、看起来不像同一类问题。
⇒ 教训：**修了同一类问题的一个实例，要问"还有哪些实例"，而不是"这个改好了"**。
⚠️ 附带纠正一处纪律：那条用例当时**读了 E2E 隔离目录之外的文件**，
违反 `tests_e2e/conftest.py` 文件头写的「数据绝对隔离 —— 绝不碰生产库」。

### 14.4.5 修法：单一真相源 + 被测侧权威路径

1. `tests_e2e/conftest.py`：四条隔离路径**只算一次**
   （`bm25_index` / `sqlite_path` / `checkpoint_db` / `upload_dir`），
   子进程 env 与 fixture 暴露的权威路径**引用同一个变量**；
   `e2e_server` 命名空间新增 `bm25_index_path` / `sqlite_path` /
   `checkpoint_db_path` / `upload_dir`。
2. `tests_e2e/test_e2e_fullstack.py`：T6/T7 改用 `e2e_server.bm25_index_path`。
3. 顺手把 pytest 进程自己的 `os.environ["BM25_INDEX_PATH"]` 也指向同一条（第二道防线：
   防止有人在测试进程里直接用 `settings.BM25_INDEX_PATH` 而**读生产文件**）。
   ⚠️ 它只是防线、不是机制 —— `app.config` 若已被提前 import（单例已建），
   改环境变量不生效。**机制是 fixture 暴露的权威路径**。

### 14.4.6 守卫：`backend/tests/test_e2e_path_isolation_guard.py`（5 条）

| 条 | 守什么 |
|---|---|
| 1 | `tests_e2e` 目录存在且有 `.py`（守卫自身写错路径要能立刻发现，而不是"扫了 0 个文件"） |
| 2 | ⭐ `tests_e2e` 下**不许**出现 `settings.<路径字段>` 访问（AST 扫描） |
| 3 | `e2e_server` 命名空间必须暴露 4 条权威路径，**且值不是 None/空** |
| 4 | 隔离路径**单一真相源**：`"bm25_index.pkl"` 字面量只出现一次，env 与命名空间引用同一变量 |
| 5 | BM25 两条用例确实用 `e2e_server.bm25_index_path`（"不许用 A"不等于"必须用 B"） |

- ⭐ **为什么用 AST 而不是字符串扫描**：用例里有一段注释**正是拿 `settings.SQLITE_PATH`
  当反面教材**讲坑的 → 字符串扫描会误报；AST 只看真实代码。
- ⭐ 第 3 条是补强出来的：初版只查**字段名**在不在，实测把值改成 `None` 时初版全绿
  → 补上"值不能是空"。
- 手工验红 **4/4**：M1（用例改回 `settings`）→ 2 条红；M2（权威路径置 `None`）→ 2 条红；
  M3（env 改用第二处字面量 = 真相源分裂）→ 1 条红；M4（改成随手取路径）→ 1 条红。
- 变异登记 1 条（锚点唯一性已核：`re.findall` 命中 **1** 处，用前瞻把 T6 那处单独锁住 ——
  T6/T7 两处缩进一模一样，靠"先出现的那处"取胜就是**空操作**的温床）。

## 14.5 本轮新增守卫汇总

| 文件 | 条数 | 覆盖 |
|---|---|---|
| `backend/tests/test_extraction_failure_status_guard.py` | 11 | 抽取状态诚实性 + 假 LLM 剧本 |
| `backend/tests/test_mutation_script_restore_scope_guard.py` | 5 | 工具兜底不摧毁并发编辑 |
| `backend/tests/test_e2e_path_isolation_guard.py` | 5 | E2E 跨进程路径隔离 |

## 14.6 本轮实跑结果

全部在**隔离 worktree**（`vrstaff-verify2` / `vrstaff-e2e`）跑，**主工作区一行未动**。

| 档位 | 命令 | 结果 |
|------|------|------|
| **变异验证全量复跑** | `python -u scripts/dev/verify_e2e_catches_regressions.py`（隔离 worktree，**79** 条行为变异） | **79/79 全部变红 / 0 仍绿 / 0 改坏（假绿）**；结论行「✅ 全部守卫都**证明了自己能红**」；stderr **0 字节** |
| **离线 E2E（常规档）** | `pytest tests_e2e -m "e2e and not fullstack" --offline-llm` | **39 passed**（216.95 s） |
| **离线 E2E（fullstack 档）** | `pytest tests_e2e -m "e2e and fullstack" --offline-llm` | **8 passed**（137.03 s）—— ⭐ 比 7-B 的「7 passed / 1 failed」**多一条绿**（图谱抽取那条也转绿了），且两条 BM25 用例是**对着服务端自己的索引**验的 |
| **后端全量 pytest** | `pytest tests/` 分 4 组顺序跑（明细见下） | **2653 passed / 5 skipped / 0 failed**（≈ 15.7 min） |
| **手工变异验红** | 逐条改 → 跑守卫 → 必须红 → 按字节还原 | 抽取守卫 **6/6**、工具守卫 **5/5**、路径隔离守卫 **4/4**（M1~M4 四种破坏形态） |
| **ruff** | `ruff check app/ tests/ scripts/`（= CI 那一行） | **All checks passed!** |

### 后端全量 pytest 的分组明细

| 组 | 范围 | 结果 | 耗时 |
|----|------|------|------|
| g1 | `tests/`（排除 `learn_l1..l5` 与 `evaluation`） | **2332 passed / 5 skipped / 0 failed** | 870.27 s |
| g2 | `tests/evaluation` | **102 passed** | 19.71 s |
| g3 | `tests/learn_l1` + `tests/learn_l2` | **51 passed** | 8.79 s |
| g4 | `tests/learn_l3` + `l4` + `l5` | **168 passed** | 18.20 s |
| | **合计** | **2653 passed / 5 skipped / 0 failed** | ≈ 15.7 min |

⭐ **数字可对账**：7-B 基线 **2632 passed / 5 skipped**；本批次新增 3 个后端守卫文件
共 **21** 条（§14.5）→ 2632 + 21 = **2653**。实测与推导**完全一致** → 既没漏跑也没多跑。

⚠️ 本轮**没有跑前端 vitest / tsc**：本批次改动**不涉及任何前端文件**
（`git diff --stat` 只含 backend 与文档）⇒ 沿用 7-B 的前端结论，
不在本轮宣称范围内。

### ⭐ fullstack 档 8/8 的含义（与 7-B 的「7 passed」不可比）

| 用例 | 7-B | 7-C 修前 | 7-C 修后 |
|---|---|---|---|
| `test_bm25_keyword_path_is_reachable_after_ingest` | ✅（但**验的是另一个文件**） | ❌ `FileNotFoundError` | ✅ **验的是服务端自己写的索引** |
| `test_failed_ingest_does_not_overwrite_existing_bm25` | ✅（同上） | ❌ `FileNotFoundError` | ✅ 同上 |
| `test_ingest_populates_graph_metadata` | ❌（图谱抽取零产出） | ❌ | ✅（假 LLM 补了抽取剧本） |

⇒ 本轮 E2E 的「全绿」与 7-B 的「全绿」**不是同一件事**：
7-B 的两条 BM25 绿是**验错了对象**（§14.4.4），本轮的绿是**真验了**。

### 变异清单的构成（79 条）

| 段 | 条数 | 说明 |
|---|---|---|
| 既有 | 72 | 7-B 结转 |
| 批次 7-C · 摄取状态诚实性 | 3 | 全失败不抛 / 假 LLM 不按提示词回剧本 / 特征串手抄 |
| 批次 7-C · E2E 路径隔离 | 1 | 用例改回读自己进程的 settings |
| 批次 7-C · 清单反向点名补登记 | 3 | 工具自身守卫（自变异）/ 用户更新字段语义 / 驱动 API 契约 |

⚠️ 变异清单里的**自变异**（工具自己变异自己）看着吓人，实测安全：
运行中的进程用的是**已加载的字节码**（不受文件改动影响），子进程 import 时才看到变异态
⇒ 守卫能红，而这一轮验证**自身的安全网完好**。

## 14.7 遗留与待办

- ⭐ **变异脚本对"目标文件不存在"没有守卫**（另一会话独立核实）：
  `verify_e2e_catches_regressions.py` 的 pristine 快照是**无条件** `path.read_bytes()`，
  没有 `path.exists()` 判断 ⇒ 清单里只要有一个目标文件被改名/删除，
  整轮验证会在**构建快照时** `FileNotFoundError` 直接崩掉 ⇒ **全轮 0 结果**
  （不是"那一条变异失败"，是其余全部证据一起丢）。
  ⇒ 建议：缺目标时**跳过该条 + 打印点名 + 结论里列出**，其余照常验完
  （已就该项与用户确认中）。
- **跨会话写集冲突**：另一会话的 `verify_e2e_catches_regressions.py` 与我的工具修复已合并
  （§14.3.3），对方已独立复核（AST 通过 / ruff 全绿 / 语义自洽），
  并就「是否提交」向用户确认；该文件**目前仍未提交**（属他们的写集）。
- **生产侧 BM25 索引里混进了 E2E 测试文档**（§14.4.4 实证：120 条索引里有 3 份
  E2E 上传的文档）—— fullstack 档按设计会真写开发 Milvus，而生产索引是从
  **同一个开发 Milvus** 重建的 ⇒ E2E 数据会流进生产索引。
  ⚠️ 这是**既有设计**（"Milvus 真写入 + run_id 前缀隔离"）的副作用，不是本轮引入；
  但它意味着"生产索引非空"不能当作"E2E 检索链路是通的"的证据。
- `%TEMP%\vrstaff_*` 约 200 个临时脚本/日志：本机删除被硬策略拦截（mavis-trash 不可调用），
  需人工清理：
  `Get-ChildItem $env:TEMP -Filter 'vrstaff_*' | Remove-Item -Recurse -Force`

---

## 15. 批次 7-D：依赖契约 + 密钥扫描覆盖面 + 文档数字对账（2026-10-22）

> 选题依据：§5 的 **E-1 / E-3 / E-4** 三条仍成立，§6 的 **F-2** 文档漂移仍成立。
> （**D-2** 已被 7-A 修掉，不再是候选。）

### 15.1 本批范围

| 项 | 类别 | 状态 |
|---|---|---|
| **E-1** pymilvus 钉位与服务端镜像主次版本不一致 | 谎报型（装完才发现） | ✅ 已修 |
| **E-4** 4 个第三方依赖只靠**传递依赖**侥幸可用 | 谎报型（换台机就炸） | ✅ 已修 |
| **E-3** 密钥扫描覆盖面只到 `backend/app`，canary 还是明文 | 谎报型（门禁一直绿灯） | ✅ 已修 |
| **F-2** 文档里的测试条数 / 节点数硬编码且已漂移 | 流程债 | ✅ 已修 |

⭐ 本批的共同主题：**"门禁看着在，其实在漏"**。E-1/E-4 是"声明与事实对不上"，
E-3 是"扫描器与真实泄露点对不上"，F-2 是"文档与代码事实对不上" ——
三类都是**同一个形状**：某个"真相源"被手抄了一份，而那份抄件没人负责更新。

### 15.2 E-1：pymilvus 钉位对齐到服务端镜像

**历史事实**：`backend/requirements.txt` 钉 `pymilvus>=2.4.0,<2.5`，
而 `docker/docker-compose.yml` 跑的是 `milvus:v3.0.2`，**代码也全部按 3.0.2 的
行为写**（如"pymilvus 3.0.2 的 `Collection.search` 把 `output_fields=None`
原样传给服务端"）。

⇒ 新机照 requirements 装 2.4.x → 客户端与服务端行为不一致 →
`output_fields=None` 那族**静默少返字段**的坑正是这个家族。

**修法**：钉位改成 `pymilvus>=3.0.2,<3.1`，并加守卫把"钉位 ↔ 镜像 tag 同主次版本"
钉死（§15.4）。

⭐ **实测：只有清单在撒谎，运行环境一直是对的**。本机 venv 里**实际安装**的版本：

| 发行名 | 已安装 | 新钉位 | 吻合 |
|---|---|---|---|
| pymilvus | **3.0.2** | `>=3.0.2,<3.1` | ✓ |
| langchain-core | 1.6.9 | `>=1.0,<2` | ✓ |
| aiosqlite | 0.22.1 | `>=0.20` | ✓ |
| numpy | 2.4.6 | `>=1.26` | ✓ |
| langchain-anthropic | 1.7.5 | `>=0.3` | ✓ |

⇒ 这 5 条新声明描述的是**现状**，不是凭空写的下界。
⇒ 也说明这个缺陷的真正危害：**本机跑得好好的**（因为 venv 是对的），
换一台机器照清单装就会装到 2.4.x —— **错误只在"按文档/按清单重建环境"时才显形**，
这类缺陷正是"本地全绿、交付即炸"的典型。

⭐ 顺带修掉一个**自相矛盾**：requirements.txt 文件头写着
「keep this file pure ASCII（pip 在中文 Windows 用 GBK 读它）」，
而文件里却有 2 行**中文注释** ⇒ 实测该文件**在 GBK 下解码失败于第 2434 字节**
⇒ 它自己违反了自己文件头的规矩。两行注释改英文。

### 15.3 E-4：补声明 4 个"靠传递依赖侥幸可用"的依赖

| 发行名 | 谁在 import | 此前为什么能用 |
|---|---|---|
| `langchain-core>=1.0,<2` | `app/agents/*`、`app/graph/state.py` 到处直接 import | langgraph 1.x 把 langchain-core 带到 1.x |
| `aiosqlite>=0.20` | `AsyncSqliteSaver` 的异步驱动（`app/graph/router.py`） | `langgraph-checkpoint-sqlite` 恰好把它带进来 |
| `numpy>=1.26` | `app/utils/embedding_client.py` | torch / sentence-transformers 传递带进来 |
| `langchain-anthropic>=0.3` | anthropic provider 适配器 | 父包传递带进来 |

**为什么这四条值得单独声明**：传递依赖是**运气**，不是契约 ——
父包改 pin / 换实现 → import 断 → **报错点离根因很远**（"No module named
'langchain_core'" 会让人去查 langchain，而不是去查谁改了 pin）。

⭐ `langchain-anthropic` 是**惰性降级**的（`app/utils/llm.py` 里 try/except 包着），
按纪律**也要声明**：否则用户第一次把 provider 切成 anthropic 才撞上，
而那正是他需要它工作的时刻。

### 15.4 新守卫：`backend/tests/test_dependency_contract_guard.py`（3 条）

| 条 | 守什么 | 手法 |
|---|---|---|
| 1 | `requirements.txt` 必须**纯 ASCII** | 字节解码 + 逐行定位非 ASCII 字符 |
| 2 | ⭐ pymilvus 钉位与服务端镜像 tag **同主次版本** | 解析 requirements + compose |
| 3 | ⭐ 代码 import 的第三方模块**都必须在 requirements 里声明** | **AST** 扫描 `app/` `scripts/` `mcp_servers/` |

- ⭐ **为什么用 AST 而不是字符串扫描**：requirements.txt 里有大量注释
  （本文件就是例子），字符串扫描会把注释里的包名也当成"已声明"或"未声明"。
- ⭐ **为什么要一张别名表**：import 名与 PyPI 发行名**不一定同名**
  （`jose`→`python-jose`、`dotenv`→`python-dotenv`、`docx`→`python-docx`、
  `yaml`→`pyyaml`、`bs4`→`beautifulsoup4`、`Crypto`→`pycryptodome` …）。
  没有别名表，这条守卫会一直误报 —— 而**一直误报的守卫等于没有守卫**。
- ⛔ **主动放弃的一条**（写在文件里，避免以后有人再捡起来）：
  「声明了但没 import = 拼错？」**做不了**。三类无法机械判定的情形：
  `langchain`（代码不 import 它，但它是 deepagents 的**版本地板**）、
  `langgraph-checkpoint-sqlite`（提供的是**子命名空间**，顶层 import 名仍是 `langgraph`）、
  `python-multipart`（FastAPI `Form()`/`UploadFile` 的**运行时**要求，代码永不 import）。
  ⇒ "拼错发行名"这个失败模式由**守卫 3** 覆盖：拼错 → 被 import 的模块在声明表里找不到 → 直接红。

### 15.5 E-3：密钥扫描 —— 明文 canary → SHA-256 指纹，范围 → git 跟踪文件

**旧守卫（`backend/tests/test_config_security.py`）的两个结构性缺陷**：

1. ⭐ **它自己就是泄露载体**：把真实 Key 的**明文字面量**写进测试文件当 canary。
   源文件修好了，载体还在。
2. ⭐ **扫描范围只到 `backend/**.py` 且跳过 tests 目录**（自己豁免自己）。

**新做法的三处改变**：

| 维度 | 旧 | 新 |
|---|---|---|
| canary | 明文字面量 | **SHA-256 指纹**（不可逆，仓库里不再有明文） |
| 范围 | `backend/**.py`（跳过 tests） | **git 跟踪文件集合**（任意类型，含文档/脚本/前端/报告 JSON） |
| 形状 | 只有那一枚 | `sk-` 高熵 + **私钥块 / AWS Access Key / GitHub token / Slack token** |

⭐ **为什么范围是 git 跟踪文件**：「仓库里有什么」的**准确定义**是
**git 会把它提交进去的文件**。直接遍历文件系统会扫到一堆**根本不属于仓库**的东西：

- `backend/.env` —— 本来就该放真 Key（gitignored）⇒ 扫它 = 每次必红的假阳性；
- `.mimosa/` / `.review/` / `.workbuddy/` —— 外部工具的会话状态，
  仓库自己的 `.gitignore` 已声明"非项目代码"，但目录里躺着工具 token（高熵形状）；
- `node_modules/` / 各种缓存 —— 慢且无意义。

⇒ 范围收敛**不是削弱守卫**：它把守卫从"扫一堆无关目录"变成"扫该扫的东西"，
真阳性不再被噪声淹没。实测耗时从 **12.29 s → 2.61 s**。

⚠️ 指纹拦不住的：改了 Key 一位 → 指纹就不同了。所以指纹守的是
「**这枚**泄露过的 Key 不许再出现」，通用形状扫描守的是「**任何**高熵 key 形状不许进仓库」。
两条互补。

### 15.6 ⭐ 覆盖缺口的实证：旧守卫对真泄露点**完全失明**

这不是推理，是**实测**（隔离 worktree `vrstaff-keyproof`，把真 Key 追加进
`deliverables/engineering-assurance/review_results.json`）：

| 守卫 | 结果 | 结论 |
|---|---|---|
| **旧守卫**（HEAD 版） | **6 passed / 0 failed** | 🔴 **完全看不见**真泄露点 |
| **新守卫** | **2 failed / 7 passed** | 🟢 抓到了（`test_no_leaked_key_anywhere_in_repo` + `test_no_high_entropy_key_anywhere_in_repo`） |

⇒ 旧守卫"全绿"**不代表仓库干净**，只代表**它没看那儿**。这正是 §5 E-3 的实质。

### 15.7 CI 密钥扫描：行内 grep → **单一真相源脚本**

**CI 原来那一行**：

```bash
grep -rE "sk-(test-[A-Za-z0-9_-]{20,}|<硬编码字面量>)" backend/app backend/.env.example
```

两个结构性缺陷（不是"没配好"，是**设计错了**）：

1. **路径太窄** —— 只扫 `backend/app` + `.env.example`。真泄露点在 `deliverables/`，**不在范围内**。
2. **形状太窄** —— 唯一能匹配真 Key 的分支是**硬编码字面量**（只认那一枚）。
   换一枚新泄露的 Key，压根匹配不上。

而且「CI 的 grep」与「本地守卫」是**两套实现**，规则一改就不同步。

**修法**：抽成 **`backend/scripts/dev/scan_secrets.py`**（**只用标准库** → CI 不用装后端依赖），
`tests/test_config_security.py` 与 CI 的 security-audit 步骤**调同一个脚本** ⇒ 不可能漂移。

- 仓库文件范围的权威查询抽到 `backend/scripts/dev/repo_files.py::git_tracked_files`
  （密钥扫描与文档守卫共用，只回答"哪些文件属于仓库"，**不读内容**）。
- CI 步骤已换成 `python backend/scripts/dev/scan_secrets.py`。
- ⭐ 守卫的 T4/T5 断言本身就是这个脚本的调用方 ⇒ 一处实现。

**实测（CI 入口，红/绿各一次）**：

| 场景 | 返回码 | 输出 |
|---|---|---|
| 仓库里有真 Key | **1** | `::error file=report.md::known_leak: sk-WNAfIk40A...` + `FAIL: 1 suspicious string(s) found` |
| 仓库干净 | **0** | `OK: no secret-shaped strings found in tracked files` |

⇒ `::error file=...` 是 GitHub Actions 的注解格式 ⇒ 门禁红了会**直接标到文件上**。

### 15.8 报告脱敏 + `.mimosa/` 移出索引

- `deliverables/engineering-assurance/code-review-vrstaff-2026-09-20.md`：**2 处**明文 → 占位符。
- `deliverables/engineering-assurance/review_results.json`：**1 处**明文 → 占位符
  （它是评审工具的产物，里面**内嵌了旧版守卫的源码快照**，连 canary 一起带进去了）。
  ⚠️ 脱敏后**校验过 JSON 仍可解析**；行尾保持 LF（脱敏前后 25914 个 LF、0 个 CRLF，
  字节差 29 = 替换文本长度 ⇒ **只改了那一处**）。
- `git rm --cached -r .mimosa backend/.mimosa`：**699 个**工具会话产物文件移出索引
  （**磁盘文件全部保留**）。依据是 `.gitignore:193` 自己的声明
  「ZCode 插件会话产物（Mimosa 安全扫描状态，非项目代码）」。
  ⚠️ 顺带：这些被跟踪的文件里躺着 `sk-review-se...` 形状串（工具自己的 token）——
  正是旧扫描范围**看不见**的那一类。

### 15.9 F-2：文档数字对账 —— 指向权威来源，而不是再抄一遍

**漂移实证**（`docs/interview/README.md`）：

| 位置 | 原文 | 实际 |
|---|---|---|
| :37 | "2554 条后端测试 + 323 条前端测试全绿" | 后端收集 **2717** 条 / 前端 300+ |
| :106 | "755 tests + 门禁" | 差了好几倍 |
| :146 | "确认 755+ 全绿" | 同上 |
| :141 | "图(19 节点)" | ✅ **正确**（运行时 21 − `__start__`/`__end__` = 19） |

**修法不是"再抄一遍当前数字"**（那必然再次漂移），而是**让数字指向权威来源**：

| 数字 | 权威来源 | 口径 |
|---|---|---|
| 意图黄金集 48 条 / 任务黄金集 9 条 | `specs/evaluation-golden-set.json` | **精确** |
| 图 19 个业务节点 | **运行时**编译出来的图（`build_graph().get_graph().nodes`） | **精确** |
| 后端测试条数 | `pytest tests/ --collect-only -q` | **下界** |
| 前端测试条数 | `frontend/tests/**` 里 `it(`/`test(` 的静态计数 | **下界** |

⭐ **为什么测试条数用下界（"2600+ 条"）而不是精确值**：精确值每加一条测试就过期
⇒ 每批都要改文档 ⇒ 改到最后没人改 ⇒ 又是漂移。**下界只在"文档吹大了"时才红**
（实际 < 声称），而**长测试永远不红**。守卫要卡的是"说谎"，不是"数字变老"。

### 15.10 新守卫：`backend/tests/test_docs_interview_numbers_guard.py`（4 条）

| 条 | 守什么 |
|---|---|
| 1 | 文档里的黄金集条数 == `evaluation-golden-set.json` 的实际条数（精确） |
| 2 | 文档里的图节点数 == **运行时**那张图的业务节点数（精确，README 与 glossary 两处都要对） |
| 3 | 文档声称的后端测试条数 ≤ `pytest --collect-only` 实际收集数（下界） |
| 4 | 文档声称的前端测试条数 ≤ 前端测试文件的静态用例计数（下界） |

⭐ **"找不到数字声明"也要红**：每条守卫都先断言"文档里确实有这类数字声明"
（正则找不到 ⇒ 直接失败并说明）。否则有人把那段话删了，守卫就变成"永远绿"的摆设。

### 15.11 ⭐ 顺带修掉变异验证工具的一个**误判**（它自己抓出来的）

新登记的变异第一次实跑时，第二条被判成
「❌ 变异**自身**把文件改坏了(收集期报错), 守卫根本没跑」。

**根因**：`_is_broken_mutation()` 的实现是「整段输出里 `in` 一下异常类名就算数」。
而**依赖契约守卫的断言文案里提到了 `ImportError`**
（提示语写"try/except ImportError(可降级)"）⇒ 守卫**正确地红了**，
却被读成"收集期报错" ⇒ 这条变异**不算数**、整轮报失败。

| | 旧 | 新 |
|---|---|---|
| 裸标记 | `error during collection` / `INTERNALERROR` / `Failed to load` / `Transform failed` | 不变 |
| 异常类名 | `SyntaxError` / `ImportError` / `ModuleNotFoundError`（裸 `in`） | ⭐ 必须**紧跟冒号**才算命中 |

判据来自真 traceback 的形状（`ModuleNotFoundError: No module named 'x'`）
与断言文案的形状（句子里提到类名，后面跟的是别的字符）。

⚠️ 方向说明：这个误判是**保守**的（把"真的红了"读成"不算数"，**不会放行假绿**），
但它会让人以为自己的新守卫证明不了自己 —— 而真实原因只是**文案里提了一句异常名**。

- 守卫：`tests/test_mutation_script_restore_scope_guard.py` **+2 条**
  （断言文案提到异常名 ⇒ **不**算 broken；真 traceback / vitest 收集失败 ⇒ 仍算）。
- ⭐ 顺带把**我自己的**断言文案也改了（不再出现裸 `ImportError`）—— 两处都修，才不靠巧合。

### 15.12 本轮新增守卫汇总

| 文件 | 条数 | 覆盖 | 变异登记 |
|---|---|---|---|
| `backend/tests/test_dependency_contract_guard.py` | 3 | 依赖声明 ↔ 代码 import ↔ 服务端镜像 | 2 |
| `backend/tests/test_config_security.py`（重写） | 10 | 指纹认人 + 全仓形状 + 扫描范围自证 | 0（自带 canary 验真） |
| `backend/tests/test_docs_interview_numbers_guard.py` | 4 | 文档数字 ↔ 权威来源 | 1 |
| `backend/tests/test_mutation_script_restore_scope_guard.py`（+2） | 7 | 工具自身的 broken-mutation 误判 | 0（工具自变异已登记） |

⭐ `test_config_security.py` 的"自带 canary 验真"与 `ALREADY_JUSTIFIED` 里
`test_bypass_guard.py` / `test_exit_point_guard.py` 同款：它自己造违规文件
（临时 git 仓库里放合成 key / 私钥形状）证明检测器能红，**不需要**外部变异登记。

### 15.13 本轮实跑结果

除特别标注外，全部在**隔离 worktree**（`vrstaff-7d` / `vrstaff-mut7d` / `vrstaff-keyproof`）跑，
**主工作区一行未动**。

| 档位 | 命令 | 结果 |
|------|------|------|
| **3 条新变异逐条实跑** | 隔离 worktree 内调用脚本自己的 `_mutate` + `_run_tests` | 基线绿 + **3/3 全部真变红**，**0 条**被判成"改坏文件"（假绿） |
| **密钥守卫新旧对照** | 把真 Key 注入 `review_results.json` 后各跑一次 | 旧守卫 **6 passed / 0 failed**（**完全失明**）→ 新守卫 **2 failed / 7 passed**（抓到了） |
| **CI 入口脚本 红/绿对照** | `scan_secrets.py --root <临时 git 仓库>` | 有泄露 → **exit 1** + `::error file=report.md::known_leak: ...`；干净 → **exit 0** |
| **扫描范围自证** | 守卫在 `tmp_path` 里建**真 git 仓库**放合成 key | 范围覆盖到已跟踪文件且被抓到 ✓（扫不到 = 范围机制坏了 = 守卫永远绿） |
| **后端全量 pytest** | `pytest tests/` 分 4 组顺序跑 | 见下表 |
| **ruff** | `ruff check app/ tests/ scripts/`（= CI 那一行） | **All checks passed!** |
| **本轮 4 个守卫文件（主工作区）** | `pytest tests/test_config_security.py tests/test_dependency_contract_guard.py tests/test_docs_interview_numbers_guard.py tests/test_mutation_script_restore_scope_guard.py` | **24 passed**（10 + 3 + 4 + 7） |

### 后端全量 pytest 的分组明细

| 组 | 范围 | 结果 | 耗时 |
|----|------|------|------|
| g1 | `tests/`（排除 `learn_l1..l5` 与 `evaluation`） | **2345 passed / 5 skipped / 0 failed** | 908.85 s |
| g2 | `tests/evaluation` | **102 passed** | 22.28 s |
| g3 | `tests/learn_l1` + `tests/learn_l2` | **51 passed** | 7.25 s |
| g4 | `tests/learn_l3` + `l4` + `l5` | **168 passed** | 21.74 s |
| | **合计** | **2666 passed / 5 skipped / 0 failed** | ≈ 16 min |

⭐ **数字可对账（三重一致）**：

| 口径 | 数值 |
|---|---|
| 实跑合计 | 2345 + 102 + 51 + 168 = **2666 passed** / 5 skipped / 0 failed |
| 7-C 基线 | 2653 passed / 5 skipped |
| 本批次新增断言 | 依赖契约 3 + 密钥守卫 +4（6→10）+ 文档数字 4 + 变异工具 +2（5→7）= **13** |
| 推导 | 2653 + 13 = **2666** ⇒ 与实跑**完全一致**（既没漏跑也没多跑） |
| 收集数交叉验证 | `pytest --collect-only` 收集 **2671** 条 = 2666 passed + 5 skipped ✓ |

⚠️ 本轮**没有跑前端 vitest / tsc**：本批次改动**不涉及任何前端文件**
⇒ 沿用 7-C 的前端结论，不在本轮宣称范围内。
⚠️ 本轮**没有跑离线 E2E**：改动不触及 E2E 链路（`tests_e2e/` 未改）⇒ 同上。

### 15.13.1 ⚠️ 踩坑：隔离副本没有 `.env` ⇒ 运行时路径回落 D: 盘 ⇒ 测试**挂住**（不是变红）

首次在隔离 worktree 跑全量 pytest 时，g1 跑了 **35 分钟仍未结束、日志 0 字节**
（7-C 的同一组只要 14.5 分钟）。第一反应是"我改的东西把它拖慢了"，但**不是**。

**根因（三步，全部有证据，不是推测）**：

1. `backend/tests/conftest.py` 的全局隔离 fixture **只隔离 `SQLITE_PATH` 与 `UPLOAD_DIR`**
   （`_isolate_sqlite`）；其余 4 个运行时路径（`MODELS_DIR` / `BM25_INDEX_PATH` /
   `CHECKPOINT_DB_PATH` / `WORKSPACE_DIR`）由 `app/config.py` 的**默认值**给出 ——
   而默认值是 `D:/vrstaff-data/...`。
2. 隔离副本里**没有 `.env`**（它被 gitignore）⇒ `conftest` 的 `load_dotenv` 什么也没加载
   ⇒ `config` 拿到的就是默认的 **D:** 路径。
3. D: 是每 16 秒复位一次的 USB 外接盘 ⇒ **读操作"永不返回"而不是抛异常**
   ⇒ 碰到它的测试**挂住**，pytest 于是永远不会输出任何东西。

**两个反直觉的细节**：

- ⭐ `pytest --collect-only` 在**同一个副本**里 **19.7 s 就完成了**（收集只 import 模块，
  不碰磁盘）⇒ **"收集不卡"不代表"执行不卡"** —— 这就是第一轮查不到原因的原因。
  我先怀疑是新写的文档守卫派生了收集子进程，探针一测就排除了。
- ⭐ 补上 6 个路径的**环境变量**（用**文档记录的值** `C:/vrstaff-data`）后，同一组立刻正常推进。

⚠️ **不要设 `VRSTAFF_DATA_DIR`**：设了根，`config._derive_runtime_paths` 会按根
**重算全部 6 个路径**（`config.py:429-431`）⇒ conftest 的每测试隔离
（`monkeypatch.setenv("SQLITE_PATH", tmp)`）会被**覆盖成生产库** ⇒ 测试数据写进生产库。
这正是 `AGENTS.md` 说的"**分裂脑**"。⇒ 隔离副本要补的是**那 6 条路径**，不是根。

**修法（已落进守卫）**：文档守卫的收集子进程加 **600 s 超时**，超时 → **响亮地失败**
并把上面这段修法直接写进报错文案。
⚠️ **挂死比失败更糟**：CI 只会留下"job 超时"的日志、**没有一条失败断言**，
看的人会误判成"某条用例不稳定" —— 而真因是收集期卡在不可达的盘上。

⚠️ **同一趟还踩到第二个坑（同一个机制的两副面孔）**：补齐路径后 g1 跑完了，
但 `tests/test_isolation_guard.py` 的 **5 条核心防线一起红**。
读代码才看清：`test_isolation_guard._prod_db_path()` **只读 `.env` 文件**
（刻意不读 `settings.SQLITE_PATH` —— 守卫生效时那个值已被指向 tmp_path，
读了断言就永远成立 = 假绿）。副本里没有 `.env` ⇒ 落到回落分支
「返回 live settings.SQLITE_PATH」⇒ **prod 恰好等于 tmp** ⇒ 5 条一起红，
而报错完全指不到真因。
⇒ 修法（`AGENTS.md` 里已写明）：**给副本补一个只含 `SQLITE_PATH` 的 `.env`**
（**别写根**，理由同上）。补上后这 5 条全绿。
⚠️ 这条**不是本轮引入的**，是"在隔离副本里跑全量"这个动作本身的固有坑，
此前只是没人把隔离副本与「无 `.env`」两件事放在一起看。

### 15.13.2 变异清单的构成（本轮新增 3 条 ⇒ 共 82 条）

| 段 | 条数 | 说明 |
|---|---|---|
| 既有 | 76 | 7-C 结转 |
| 批次 7-C · 工具自变异等 | 3 | 7-C 登记的补登项 |
| 批次 7-D · 依赖契约 | 2 | 钉位退回与服务端不一致的旧版 / 删掉 numpy 声明 |
| 批次 7-D · 文档数字 | 1 | 把面试手册里的图节点数改错 |

⚠️ 变异脚本**整体仍未提交**（属另一会话写集），详见 §15.14。

### 15.14 遗留与待办

- ⭐ **那枚百炼 key 是否已在供应商侧吊销/轮换，只有用户能确认**。
  本轮做的是**止血**（仓库里不再有明文 + 守卫能挡住再犯），
  **不等于**凭据已失效 —— 真凭据一旦进过 git，改文件不等于止损。
  ⇒ 建议：供应商侧吊销/轮换该 key（`bailian.console.aliyun.com` 的 API Key 管理），
  轮换后本机的 `backend/.env` 与 `DASHSCOPE_API_KEY` 同步更新。
- ⭐ **git 历史里仍含那枚 key**（历史 blob + 已提交的 699 个 `.mimosa/` 文件）。
  本轮只移除了**当前**索引里的 `.mimosa/`；彻底清除需 **history rewrite**
  （`git filter-repo`），会改写全部 commit SHA ⇒ **必须由用户决定**。
- **变异脚本仍属另一会话写集、未提交** —— 本轮新增的 3 条变异登记
  （依赖钉位 / 依赖声明 / 文档数字）与 broken-mutation 判据修复都在那个文件里，
  与对方的改动**共存**（增量合并，未覆盖对方任何一行）。
- ~~**变异脚本对"目标文件不存在"没有守卫**（7-C §14.7 遗留）~~ → **已在 7-E 修掉**，
  见 §16.7（不再是"整轮 0 结果"，而是跳过并点名）。
- `%TEMP%\vrstaff_*` 临时脚本/日志：删除被硬策略拦截，需人工清理。

---

## 16. 批次 7-E：编排注册表收口 + 运行期纪律（D-1 / E-5 / E-8 / F-3）

### 16.1 本批的共同主题：同一份真相被手抄了几遍

7-D 的主题是「门禁看着在，其实在漏」。7-E 治的是它的**上游**：

| 条目 | 真相源 | 被手抄成 |
|---|---|---|
| **D-1** | 业务节点 → Agent 类的映射 | 4 处并行清单（两张表 + `add_node` + 条件边映射） |
| **E-5** | `requirements.txt`（依赖的唯一真相源） | `import fastapi, langgraph` 两个包的 import 探测 |
| **E-8** | SQLite 的运行模式 | **没人设过** —— 默认 rollback-journal 一直生效，直到它变成 bug |
| **F-3** | 「某条建议到底做没做」 | 报告里的结论被抄进状态看板，没人对着代码核 |

四条的形状一致：**某个清单在 N 处各写一份，而那份抄件没有主人**。

本批的做法统一成一句话：**能派生的就派生；派生不了的就让它启动即失败。**
——"启动即失败"之所以可接受，是因为它把「运行期才炸、且只在某条特定提问上炸」
换成了「进程起不来、且报错文案直接点名缺什么」。

### 16.2 D-1：节点注册表单一真相源

**改前**：`_AGENT_BY_NODE` / `_AGENT_CLASS_BY_NODE` 两张并行表 + `build_graph` 里
5 行 `add_node` + supervisor 条件边映射（只写死 4 个节点），
再加 profile 侧的 `answer_stream_nodes` 与 `fusion_priority` ⇒ **7 处**。

**改后**：`app/graph/supervisor.py::_BUSINESS_AGENT_CLASSES` 是唯一真相源，
其余全部派生：

- 两张表（`_AGENT_BY_NODE` / `_AGENT_CLASS_BY_NODE`）
- `add_node` 调用
- supervisor 条件边的目标映射
- 每个业务节点到安全层的收敛边

⇒ 加一个业务 agent 的改动点从 **7 处降到 2 处**（注册表 1 处 + profile 3 个字段），
且其中 3 个字段有交叉守卫盯着。

**三处必须踩准的实现细节**（每一条都是实测踩出来的）：

1. ⭐ **类必须在调用时解析，不能在 import 期捕获**。
   `tests/test_graph_router.py` 用 `monkeypatch.setattr(sup, "TroubleshootingAgent",
   替身)` 替换 agent 类，而替身是**零参 lambda 工厂**。若注册表存 import 期捕获的
   真类，替身装上了、代码还在用真类 ⇒ 表现为
   `TypeError: 替身() takes 0 positional arguments but 1 was given`。
   ⇒ `_agent_class()` 按**类名**回查模块全局。
   ⚠️ 而且工厂要**零参**调用拿实例、再把 state 交给实例 —— 少写一层 `()` 就会变成
   "把 state 传给工厂"（实测踩过，报错文案完全指不到根因）。
2. ⭐ **诊断门归属不能挂在可被替换的类上**。
   `troubleshooting → diagnostic_gate` 是 HITL 门。若把它写成"哪个 agent 声明了
   `via_diagnostic_gate`"，测试把该类换成替身后属性就没了 ⇒ **诊断门被静默跳过**，
   表现为"追问功能不生效"，而所有加载期校验都是绿的。
   ⇒ 改为从 **profile 的 `focus_entity_types`** 派生（领域声明，替不掉）。
3. ⭐ **建图期要做三方交叉自检**（`_assert_registry_consistent`）：
   注册表 / profile 声明的业务节点 / `loader.GRAPH_NODES` 白名单。
   最关键的一条是「profile 声明的业务节点 ⊆ 注册表」——
   **它正是"运行期 KeyError"那个洞**：profile 的节点会进 `INTENT_TO_NODE`，
   而 `route_after_supervisor` 能返回它的任意值；条件边映射表现在从注册表派生，
   节点没进注册表 ⇒ 映射表里没有它 ⇒ LangGraph 到运行期才抛。
   ⇒ 现在不一致就在**建图期**抛（进程起不来），不是等用户提问。

**副作用（已核）**：建出的图仍是 **19 个节点、节点顺序不变**；
边只多了一条 `supervisor → general_conversation`
（原来写死 4 个落点，现在从注册表派生 ⇒ 多一个**永远走不到**的目标，
因为 `general` 意图的 `node=None`，`route_after_supervisor` 返回不到它）。

### 16.3 为什么 loader 不能反过来派生注册表（踩过的 import 环）

最"干净"的做法是让 `loader.GRAPH_NODES` 直接从注册表派生 —— **做不到**，会成环：

```
loader → node_registry → agents.knowledge → retrieval.graph_rag
      → agents.judgment(__init__) → agents.judgment.intent
      → app.domain.loader.get_profile()      ← 模块级调用
```

`app/agents/judgment/intent.py:51` 在**模块级**执行 `_DOMAIN = get_profile()`，
而 `get_profile()` 会跑 `_validate()`，`_validate()` 又要用节点白名单 ⇒ 白名单若来自
注册表 ⇒ loader 就得 import 注册表 ⇒ **环**。
症状是 `cannot import name 'get_profile' from partially initialized module`
——而且它在 import 期炸，排查时看起来像"依赖装坏了"。

⇒ 结论：**单向**耦合。注册表 →（建图期自检）→ 白名单。
两处各写一份 + 一条交叉自检，是这个环下唯一不靠运气的做法。
（把这条写进两处注释，是为了防止下一个人"顺手合并"它。）

### 16.4 E-8：SQLite 开 WAL —— 读者不再阻塞写者

**事实**：全仓 19 处 `sqlite3.connect` 共享 `settings.SQLITE_PATH`，
写入分布在同一个 uvicorn 进程的多个并发路径上（每轮 LLM 落 trace span、
任务执行/审批/巡检、SSE 对话写会话）。

**失效形态**：默认 rollback-journal 模式下，**读者会阻塞写者** ——
写者提交时要拿 EXCLUSIVE 锁，而还开着的读事务持着 SHARED 锁。
症状是零星的 `database is locked`，且**只在并发时出现**，极难复现。

**为什么只改一处就够**：`PRAGMA journal_mode=WAL` 是**数据库文件的持久属性**，
不是连接属性 —— 任何连接切一次，之后所有连接都受益。
⇒ 不必改那 19 处 `connect`，启动期切一次即可。

**关键实现点**：`PRAGMA journal_mode=WAL` 在切不成时**静默返回原模式**（不抛异常），
所以必须**读回返回值**判断是否真切成功；切不成要**告警**而不是假装成功
（"日志说已开启、并发问题原封不动"比不切更糟，因为它让人以为问题已经解决）。

**行为证据**（守卫里带反证，不是文档里的说法）：

| 场景 | 结果 |
|---|---|
| 不开 WAL，读者持有 SHARED 锁，另一个连接写并提交 | `database is locked`（写失败） |
| 开了 WAL，同样的场景 | **写入成功** |

第一行是**反证**：没有它，第二行可能只是"碰巧过了"。

### 16.5 E-5：依赖安装判据改指纹戳

**旧判据**：`python -c "import fastapi, langgraph"`。
只看**两个包** ⇒ 清单新增任何依赖都判"已装" ⇒ 永远不装 ⇒ 运行期 ImportError，
而报错点离根因（清单变了）很远。本仓正在新增依赖
（7-D 那批就补了 `langchain-core` / `aiosqlite` / `numpy` / `langchain-anthropic`），
这条判据正好会踩中。

**新判据**：给 `requirements.txt` 算 sha256 指纹，与安装时留下的戳比对。
指纹变了 = 清单变了 = 需要重装。

- **为什么用指纹而不是逐个 import 检查**：逐个检查要维护一张"分发名 → import 名"的
  映射表，而那张表必然漂移（`python-multipart`/`multipart`、
  `python-dotenv`/`dotenv`…）。指纹对"清单变了没有"这件事是**完备**的 ——
  清单是唯一真相源。代价是"清单没变但环境被破坏"发现不了 ⇒ 额外保留一个廉价的
  顶层包冒烟检查（`find_spec`，不 `import`），两者都过才算就绪。
- **装不上不一定要命**：离线机器上"清单变了但环境其实够用"是常态。
  基础导入正常就放行并**明确告警**；放行时**不写戳** ⇒ 下次启动仍会重试安装，
  不会把问题永久盖住。

### 16.6 F-3：状态看板与代码对账

看板把 P4 标成"❌ 未做"并写「`app/agents/answer_prompt.py` 至今不存在」——
而那个文件**确实存在**，且已被 knowledge/business/troubleshoot/claim 四个 agent 共用
（含 `[n]` 引用编号契约）。

看板过期比没有看板更糟：下一个人会照着"未做"去实现一个**已经做完**的东西。

本批按**当前代码**逐条核实后回填（而不是照抄上一份报告的转述），并新增对账守卫：
「代码改了而看板没改」红、「看板改了而代码没改」红、「新增条目没登记」红。

逐条判定尽量用**行为**判据而不是 grep：

| 条目 | 判据 |
|---|---|
| P8 | `route_after_intent({"intent": "knowledge"})` 现在还会不会先过实体抽取 |
| P9 | `rrf_fuse` 现在还会不会把前 100 字符相同的两段文本并成一条 |
| P3 | `RECALL_SCOPE_POLICY` 里 weknora/extension 现在还是不是 `exempt` |

⇒ 代码改了，判据**自动翻转**，不需要人来改守卫。

⚠️ §6 那行的"残留未清"是**本机状态**（根目录 `models/`、`data/*.db`），
换台机器就不一样 ⇒ 不纳入自动对账，板面上已注明。

### 16.7 顺带修掉：变异脚本对"目标文件不存在"没有守卫

7-C §14.7 的遗留项，本批修掉。

**旧行为**：构建 pristine 快照时对每个变异目标 `path.read_bytes()` ——
目标不存在（指向还没入库的新文件）⇒ **FileNotFoundError** ⇒
**整轮 0 结果**：前面所有变异白跑，而且失败点在"读快照"这一步，
看不出是"清单里有条变异指向不存在的文件"。

**新行为**：目标不存在 ⇒ **跳过并点名**（跳过是保守且正确的：目标不在 ⇒
那条性质此刻无从破坏）。同时基线用例列表也要过滤掉**文件不存在**的用例 ——
否则会得到"no tests ran"（非零返回码）而被误判成"基线红"。

⇒ 这条修好之后，变异脚本才**可以被安全提交**（clean checkout 里跳过缺失目标，
而不是整轮崩）。本批**已把它与 5 条新变异一并提交**（见 §16.9 的说明：脚本文件与
另一会话共享，提交里含对方登记的办公室条目，那些条目在对方文件入库前会被
"目标不存在"逻辑跳过 ⇒ 干净 checkout 上不会误红）。

### 16.8 实跑数据

**后端全量 pytest**（隔离 worktree，分 4 进程，与 `make test-safe` 同切分）：

| 组 | 结果 | 耗时 |
|---|---|---|
| g1（tests/ 去掉 learn_l1~l5 与 evaluation） | **2388 passed / 5 skipped** | 909.24s |
| g2（tests/evaluation） | 102 passed | 20.05s |
| g3（tests/learn_l1 + learn_l2） | 51 passed | 6.39s |
| g4（tests/learn_l3 + learn_l4 + learn_l5） | 168 passed | 21.86s |
| **合计** | **2709 passed / 5 skipped / 0 failed** | — |

**新增守卫 45 个 pytest 收集项**（13 + 7 + 13 + 12），全部通过。

⚠️ **口径说明（函数数 ≠ 收集项数）**：这 45 项只来自 **37 个测试函数** ——
`test_optimization_status_board_guard.py` 是 4 个函数，其中 `test_status_matches_code`
按 `BOARD_CHECKS`（P1–P9 共 9 条）参数化 ⇒ 1 个函数展开成 9 项，3 + 9 = 12 项。
写"新增 45 条"而不说清是收集项还是函数，下次有人按函数数复核就会对不上
（这正是本节下面那条口径教训的同族问题）。

**ruff**：`app/ tests/ scripts/` → `All checks passed!`

⭐ **口径对账（这一步差点得出错误结论，必须记下来）**：
第一反应是「2709 与 7-D 基线 2666 推导出的 2711 差 2 条 ⇒ 有测试消失了」。
逐条查证后结论是**没有消失**：

1. 用 `--collect-only` 在**同一口径**下比：7-D 提交态 **2348** → 本批 **2393** ⇒ **+45**，
   正好是本批新增的守卫数。
2. 测试 ID 级 diff：**零删除**（唯一的 4 条"删除"是参数化用例 ID 里含换行导致的
   行级 diff 噪声 —— 同 4 条 ID 在两次采集里被拆成了不同的行数）。
3. 那 2 条的真正来源：**7-D 的基线实跑（2666）包含 2 条当时还没提交的测试**
   （`backend/tests/test_mutation_script_restore_scope_guard.py`：提交态 5 条，
   工作副本 7 条 —— 我的 +2 至今未提交，因为它们与共享脚本的修复必须一起落地）。
   ⇒ 提交态基线是 **2664**，2664 + 45 = **2709** ✅ 与实跑分毫不差。

⇒ **教训**：「本批新增 N 条」与「总数比上次少了 M 条」这两个数**不能直接相减** ——
基线那次实跑的**工作区状态**未必等于它**提交后的状态**。对账必须先统一口径
（同一 collect 方式、同一提交态），再比差值。

### 16.9 遗留与待办

- ⭐ **变异脚本已随本批提交**（`backend/scripts/dev/verify_e2e_catches_regressions.py`）。
  该文件与另一会话（虚拟办公室）共享，本批的 5 条变异登记（节点注册表 ×2 / WAL /
  依赖指纹 / 状态看板）与三处健壮性修复都是**增量合并**进去的，未覆盖对方任何一行。
  ⇒ 本批的 5 条变异**已进入 CI 的 Guard Effectiveness job**（实跑 exit=0，见 §16.10）。
  ⚠️ 但提交里含**对方登记的 5 条办公室变异**，它们指向尚未入库的文件 ⇒ **本轮（7-E 这一轮）**
  被跳过 ⇒ **在本轮基线（`7274451` + 只带脚本改动）上，那 5 条性质尚未被验证**。
  ✅ **该待办已由 §20.5（批次 7-I）那一轮关闭**：办公室入库后的提交态
  （`bcb78a1 → 477693d（办公室入库）→ e543e71`）实跑 **128 条全部变红 / 0 条仍绿 / 0 条跳过**，
  且 §20.5 末尾专门订正过「办公室前端徽标守卫」那条 ——
  实跑证明它**正常跑了并变红**（不是"干净 checkout 里被跳过"）。
  ⇒ ⚠️ **引用这条时务必带「本轮」限定词**：它是 **7-E 那一轮**的口径，
  与 §20.5 的「0 条跳过」并排读起来像自相矛盾，其实是**两个不同基线**。
  （提交本身不影响对方会话：提交不改工作区字节，对方照常提交自己的文件即可。）
- ⭐ **那枚百炼 key 是否已在供应商侧吊销/轮换，只有用户能确认**（7-D 起未决，见 §15.14）。
- ⭐ **git 历史里仍含那枚 key** 与 699 个 `.mimosa/` 文件；彻底清除需 history
  rewrite（`git filter-repo`），会改写全部 commit SHA ⇒ **必须由用户决定**。
- **D-3 / D-4 / D-5 仍属产品决策**：D-3（回环第二跳被 fusion 优先级整条丢弃）、
  D-4（派单 prompt 拿不到 intent/entities，需按批次 6 的做法做 3 轮多数票 A/B，
  且会改黄金集基线）、D-5（直连路由用模型自报置信度当闸）。本批**未动**。
- **D-6（员工/业务答案模板不同源）** 未做：需要抽 domain-agnostic 内核
  `run_grounded_answer(...)`，改动面比 D-1 大，且要同时动 `agents/employees.py`
  与 4 个业务 agent —— 建议单独开一批。
- `E-7`（无迁移框架）、`E-9`（compose 无资源上限/healthcheck）未做。
- `%TEMP%\vrstaff_*` 临时脚本/日志：删除被硬策略拦截，需人工清理。

### 16.10 变异验证（守卫证明自己能红）

本批新增 5 条变异登记 + §16.7 的"跳过缺失目标"修复，都在共享脚本
`backend/scripts/dev/verify_e2e_catches_regressions.py` 里（脚本已随本批提交，见 §16.9）。

| # | 变异点 | 期望变红的守卫 | 实跑 |
|---|---|---|---|
| 1 | supervisor 条件边映射少一个落点（退回硬编码 4 个的老形状） | `test_node_registry_guard.py` | ✅ 变红 |
| 2 | 建图时不调用 `_assert_registry_consistent` | `test_node_registry_guard.py` | ✅ 变红 |
| 3 | 启动时不调 `enable_runtime_wal()` | `test_sqlite_wal_guard.py` | ✅ 变红 |
| 4 | 依赖判据不再比指纹（退回"只看两个包"的老形状） | `test_requirements_stamp_guard.py` | ✅ 变红 |
| 5 | 把状态看板的 P4 改回"❌ 未做" | `test_optimization_status_board_guard.py` | ✅ 变红 |

⚠️ 变异 1/2/4/5 复现的**都是真实历史缺陷的形状**（边映射漏一个 / 自检没被调用 /
判据不看清单 / 看板与代码脱节），不是凭空造的反例。

5 条锚点的唯一性已核（`re.findall` 命中数均为 1 —— 命中 >1 的变异会变成
"空操作"，守卫正确地保持绿，却被误读成"守卫无效"）。

**实跑环境**：隔离 worktree（工作区内 `.wt7e`，detached 在 `7274451`），
本批对脚本的改动随工作副本带入；基线 61 个守卫文件**分 3 块**跑（每块 20 个）。

**实跑结果**（`exit=0`）：

| 指标 | 数值 |
|---|---|
| 变异后变红 | **87** |
| 变异后仍绿 | **0** |
| 变异**自身**把文件改坏（broken） | **0** |
| 跳过（目标文件不存在） | 4 |
| 跳过（锚点不适用） | 1 |
| 清单总条数 | 92（87 执行 + 5 跳过） |

结论段原文：「✅ 全部守卫都**证明了自己能红** —— 把被它们守的行为破坏掉,
它们确实会红, 不是永远绿的摆设」。

⭐ **最值得记的一条：`_AnchorMiss` 是被实战验出来的，不是设计出来的。**
清单里「办公室降级守卫」那条锚点指向 `app/api/tasks.py` 里**同伴会话尚未提交**
的一行 ⇒ 干净 checkout 里锚点匹配不上。
**旧实现会在此处 `raise AssertionError` ⇒ 整轮崩、0 结果**（前面 80 多条变异全白跑，
连结论段都打印不出来）；
新实现跳过并点名 ⇒ 后面 10 条变异照样跑完，整轮 exit=0。
⇒ 这就是"局部事实不该毁掉全局结果"的实际代价与实际收益。

⚠️ **残余（不能算已验证）**：5 条跳过全部是「虚拟办公室」那批 ——
4 条指向尚未入库的新文件（`app/tasks/office.py`、`OfficeDeskCard.tsx` 等），
1 条锚点指向未提交的 `api/tasks.py` 改动。
⇒ **那些性质本轮没有被验证**，等办公室那批入库后需要补跑一次。

**冗余断言分析**：1 条 —— 「flush 断言」剥掉后整条仍绿（因 insert 断言仍在），
即那条断言不是唯一判据。属已知非阻断项。

**附带实证（解掉了一个我自己的顾虑）**：这次跑的是 `.wt7e` 里**已提交的 5 条**守卫
（`test_mutation_script_restore_scope_guard.py` 的提交态版本）对着**我改过的脚本** ⇒ 基线绿。
⇒ 「脚本改了而守卫没跟上 ⇒ 干净 checkout 会红」这个顾虑**实测不成立**：
我改的三处（缺失目标 / 锚点不适用 / 基线分块）都不在那 5 条的判据面上。
⇒ 所以脚本与守卫**可以分开提交**，不必绑定成一次提交。

**连带修正：CI 门禁的超时上限同步上调**（`.github/workflows/ci.yml` 75 → 130 分钟）。
该 job 的 `timeout-minutes` 原是按"53 条变异"定标的（注释里写明"每条都要跑一次目标测试
文件，耗时随之增长"），而清单现在已到 **92 条**（干净 checkout 上实际执行 87 条）。
按同一口径外推：75 / 53 ≈ 1.42 分钟每条 ⇒ 87 条 ≈ **123 分钟** ⇒ 上限取 130（留余量）。

⚠️ 之所以必须改：CI 注释自己写了「上限卡太紧的后果不是"门禁红"，而是"**没有失败断言
只有超时日志**"，看的人会误判成"某条变异没抓住"。
⇒ 超时与"变异没抓住"**长得很像，代价完全不同**：前者是门禁没跑完，后者是门禁漏了。
⇒ 注释里同时写进了外推公式，避免下一个人凭感觉改。

---

## 17. 批次 7-F：答案契约与检索装配各自单源（D-6）

### 17.1 本批主题：还是那一句话——同一份真相被手抄了几遍

7-D 治"门禁看着在，其实在漏"，7-E 治"清单被手抄成 4 份并行表"，7-F 治的是**答案长什么样**
与**检索参数怎么装配**这两件事。

D-6 在 2026-10-21 审计里被记为"员工分支与业务分支的答案模板不同源 + 机制重复 3 处"。
本批开工前**逐条复核到源码行**（不照抄审计报告），结论是：**两条病灶仍然成立，一条已过期**。

| 病灶 | 复核结论（2026-10-22） |
|---|---|
| 检索调用 5 处各自拼 `permitted_doc_ids/user_id/user_roles`，同一段三态语义注释抄了 5 遍 | **仍然成立**（knowledge/business/claim/troubleshoot/employees 各一份） |
| 员工 prompt 无 `[n]` 引用契约 ⇒ 引用溯源在员工路径恒失效 | **仍然成立**（`employee_prompt.build_system_prompt` 里没有任何引用契约） |
| "无结果"话术**第三份**硬编码在 `employees.py` | ⚠️ **部分过期**：话术仍在 `employees.py`（`_answer` 里内联），但它**不是** `profile.no_result_text` 的副本，而是**岗位化**的另一种话术（见 §17.4） |

⚠️ 这条"证据过期"本身值得记：**审计报告里的证据也会过期**，半年后照着它动手会改错东西。
⇒ 处置原则不变：动手前先读源码。

### 17.2 F-1：检索装配单一真相源（`app/agents/retrieval_args.py`）

**改后**：全仓只有一处装配检索参数——

```python
# app/agents/retrieval_args.py
retrieval = retrieve_for_answer(
    state,
    question=user_message,
    retrieve=grounded_retrieve,   # ← 各模块的全局名
)
```

⭐ **为什么被调函数要"注入"而不是内核自己 import**——这是本批最关键的一个设计决定：

现有测试把 `grounded_retrieve` 作为**各 agent 模块的属性**来替身
（`monkeypatch.setattr(kn_mod, "grounded_retrieve", fake)`），
依赖的是"**调用发生在哪个模块的全局名字空间**"。
如果内核自己 `from app.retrieval.graph_rag import grounded_retrieve`，
**所有那些替身会一起失效** ⇒ 测试会打到真检索链路 ⇒
症状是"测试变红/变慢/打真服务"，而根因（替身失效）离症状极远。
⇒ 所以：**被调函数由调用方在自己的全局里解析后传进来**，内核只负责**装配参数**。

这与 D-1 的教训同款（"类必须在调用时解析，不能在 import 期捕获"）——
**同一个坑在检索侧的对应物**，只是这次体现在"哪个模块的全局"上。

⚠️ **问题文本仍由调用方决定**，内核不统一：
业务 4 agent 取 `state["messages"][-1].content`，
员工路径取"**反向扫描的最后一条非空消息**"——两者**不等价**
（员工那条更抗尾部空消息），统一会把其中一个路径的行为悄悄改成另一个。

### 17.3 F-2：员工路径接入统一答案契约（这是本批真正修掉的功能缺陷）

`answer_prompt.py` 拆出三个可复用件：`contract_block()` / `context_section()` / `context_block()`。
业务路径与员工路径用**同一份**契约与**同一段**脚手架。

病灶不止"少一条规则"，而是**三条**：

1. **员工答案没有 `[n]` 引用编号** ⇒ 引用溯源在员工路径恒失效。
   而员工恰是产品门面与最新分支（7-C 刚修好它丢弃 `retrieval_results` 的问题，
   引用侧车的数据已经通了，**只差答案里那句"标出编号"**）。
2. ⭐ **契约指向一个不存在的段落**——引用契约原文写的是
   "若「**上下文信息**」里的段落带有 [n] 形式的编号"，
   而员工 prompt 里**根本没有「上下文信息」这一段**（上下文是字符串拼进去的，没有标题）。
   ⇒ 等于给模型一条**无法执行的指令**。
   这条比"少一条规则"更隐蔽：它不报错、不降级，只是**静默地让引用失效**。
3. **员工边界块里另有一份"检索不到依据时直接说没查到…"**，
   与 `NO_EVIDENCE_RULE` 是**同一件事的第二份** ⇒ 已删除。

⇒ 员工作答的消息形状也改成与业务路径同形：
`SystemMessage`（身份+能力+边界+**契约**）+ `HumanMessage`（`## 上下文信息` / `## 用户问题` / `## 你的回答`）。

⚠️ **业务路径的 prompt 必须逐字不变**——它改了会影响 4 个 agent 的既有行为，
而那种漂移极难分辨是"改坏了"还是"预期变了"。
⇒ 用**黄金快照**锁住（守卫见 §17.6）。

### 17.4 F-3：员工兜底话术归位（纯函数层）

原先那段话硬编码在 `employees.py` 的 `_answer` 里 ⇒ 既不可单测（要造一个员工实例才能调），
又容易在改 prompt 时被顺手改掉。
⇒ 移进 `employee_prompt.render_no_result(spec)`（纯函数，**唯一副本**）。

⚠️ **刻意没有**改用 `profile.no_result_text`：

| | 回答的问题 | 内容 |
|---|---|---|
| `profile.no_result_text` | 按**意图**的通用话术 | "根据您目前的问题，暂时没有找到足够的信息……" |
| `render_no_result` | 按**岗位**的下一步建议 | "把场景再说细一点，或者直接问 X 之外的对应岗位" |

合并会**丢掉岗位化建议**（用户不知道下一步该找谁）；
而只留通用话术等于让员工"查不到就闭嘴"，那正是产品最不想要的形态。
另外 `profile` 的 `general` / `transfer` 意图话术是**空的**
⇒ 直接改用 `no_result_text()` 会引入一条**新的崩溃路径**
（`no_result_text` 对空话术是抛 `ValueError` 的）。

⇒ 结论：**它们回答的不是同一个问题，不该合并**；该做的是让每一份**只有一份**。

### 17.5 新守卫与"守卫换判据"

**新增** `backend/tests/test_answer_contract_single_source_guard.py`（13 条）：

| 守卫 | 守的性质 |
|---|---|
| `test_business_prompt_output_is_unchanged` | 业务路径 prompt 的**黄金快照**（收口只许复用，不许改写） |
| `test_employee_system_prompt_carries_the_shared_contract` | 员工 prompt 带**同一份**契约 |
| `test_contract_text_is_identical_not_a_paraphrase` | 契约**逐字**相同，不是转述 |
| `test_evidence_rule_is_not_duplicated_in_the_boundary_block` | "证据不足"只有一份说法 |
| `test_contract_references_a_section_that_actually_exists` | 契约指向的段落**真的存在** |
| `test_employee_answer_prompt_carries_the_context_section` | 员工作答消息带「## 上下文信息」段 |
| `test_employee_no_result_text_has_exactly_one_copy` | 兜底话术只有一份副本 |
| `test_business_agents_build_prompt_through_the_shared_template` | 4 个业务 agent 都走共享模板 |
| `test_employee_path_builds_prompt_through_the_shared_pieces` | 员工路径走共享件，不手写段落标题 |
| `test_all_five_paths_go_through_the_shared_retrieval_assembly` | 5 条路径共用同一个检索内核 |

⭐ **重写** `tests/test_permissions_semantics.py` 的反向覆盖判据——这条必须单独说，
因为它是本批**最容易被忽略的一类失效**：

旧判据是"扫 `app/agents/`，找出所有转发 `permitted_doc_ids` 的模块，断言它们都在
`AGENT_MODULES` 清单里"。检索装配集中之后，agent 模块里**不再有转发点**
⇒ 旧判据会扫到**零个**模块 ⇒ "没有未登记的"**恒成立** ⇒ **守卫静默失效**。

⚠️ 这正是那条守卫**自己**警告过的形态（"清单/白名单过期 = 守卫静默失效"），
只不过这次过期的是**判据本身**。

⇒ 新判据更强：全仓 `app/agents/` 下，转发 `permitted_doc_ids` 给检索的模块
**必须恰好是** {内核} ∪ {已单独验过的闭包注入者}。
多一个 ⇒ 绕过内核的**新越权通道**；少一个 ⇒ 内核自己没转发。
另加一条"内核必须真的转发"——集合相等管"没有第二个出口"，这条管"这个出口通"。

⭐ **判据用 AST 取字符串字面量，不用全文搜字符串**：
本文件与 `employee_prompt.py` 里都有一段注释**正是拿那个反模式当教材**讲的
（"删掉了原来这条：…"），字符串扫描会把它当成重复条款 ⇒ 守卫误报。
（这个坑我踩了两次：第一次写完守卫就红，查下去才发现是自己的注释被判成违规。）

### 17.6 变异验证：5 条新变异逐条变红

| # | 变异点 | 期望变红的守卫 | 实跑 |
|---|---|---|---|
| 1 | 检索装配把零权限改写成不过滤（`or None`） | `test_permissions_semantics.py` | ✅ 变红 |
| 2 | 员工 prompt 去掉回答契约 | `test_answer_contract_single_source_guard.py` | ✅ 变红 |
| 3 | 员工路径绕过内核，自己拼检索参数 | 两条守卫 | ✅ 变红 |
| 4 | 「上下文信息」段落标题改成别的 | `test_answer_contract_single_source_guard.py` | ✅ 变红 |
| 5 | grounding 契约被改写（业务 prompt 漂移） | `test_answer_contract_single_source_guard.py` | ✅ 变红 |

⚠️ 变异 1 复现的是**活跃越权漏洞**的原始形状（`[] or None`），
变异 3 复现的是"有人把装配逻辑又抄回一份"——都不是凭空造的反例。

**整轮结果**（隔离副本，基线 61 个守卫文件分 3 块跑）：

| 指标 | 数值 |
|---|---|
| 变异后变红 | **91** |
| 变异后仍绿 | **0** |
| 变异**自身**把文件改坏（broken） | **0** |
| 跳过（锚点不适用） | 1（另一会话尚未提交的「办公室降级守卫」） |
| 跳过（目标文件不存在） | 4（「虚拟办公室」那批，指向未入库的文件） |
| 清单总条数 | 97（含冗余断言分析用条） |

结论段原文：「✅ 全部守卫都**证明了自己能红** —— 把被它们守的行为破坏掉,
它们确实会红, 不是永远绿的摆设」。

⭐⭐ **本轮最有价值的产出是"变异登记时被工具自己抓到的两个错"**：

写完 5 条变异登记后我先跑了一次**探针**（用脚本自己的 `_mutate` 机制逐条试），
结果 5 条里**有 2 条在落盘前就被拒**：

```
[probe] C 员工绕内核: MUTATE FAILED -> 变异把 employees.py 改成了语法错误:
        守卫将无法运行(会变成假绿): unexpected indent (employees.py, line 425)
[probe] D 段落标题: MUTATE FAILED -> 变异把 answer_prompt.py 改成了语法错误:
        守卫将无法运行(会变成假绿): 'return' outside function (answer_prompt.py, line 109)
```

根因是**同一个**：我的锚点**漏了捕获组**。
`_mutate` 用 `match.group(1)` 取缩进再回填 `\1`；没有组 ⇒ 缩进变成空串
⇒ 替换后的代码**顶格** ⇒ 语法错误。

⇒ 如果没有脚本自带的**落盘前编译校验**，这两条会以"守卫能红"的面目混进清单
（因为它们确实会让测试变红——语法错误也会让 pytest 变红），
而实际上**守卫根本没跑**——那是**假绿**。
⭐ 这就是"变异把文件改坏了"这条判据存在的意义：**它把一类假绿挡在门外**。

⭐ 顺带记一条**新踩的坑**（本批第一次遇到）：
锚点里的 `^(\s+)` 里，`\s` **会匹配换行** ⇒ 多行正则下
`^(\s+)` 可能从**上一行**的行首开始匹配，把那一行的缩进一起吞进捕获组。
⇒ 锚点应写 `^([ \t]+)`（只匹空白、不吃换行）。

⭐ **本轮还发现一条"因重构而永久失效"的旧变异，并做了处置**：
原来那条「权限三态守卫」变异的是 `employees.py` 里**内联**的
`permitted_doc_ids=state.get("permitted_doc_ids"),`。
F-1 把装配收口成**单一内核**后，`employees.py` 里不再有这行
⇒ 该变异**永久不适用**（每轮都被"锚点不适用"跳过并点名，
成了 CI 结论里一条常驻噪声，**而它守的性质其实没丢**）。

⇒ 处置：**删除该条**，并把理由写进代码注释。
它守的性质现在由新登记的「检索装配三态守卫」覆盖——
那条变异打在**内核**上，而内核是**所有**路径的唯一转发点
⇒ 比原来那条（只盖员工路径）**更强**，不是更弱。
⚠️ 这正是"锚点不适用 → 跳过并点名"这条机制的价值：
它把"这条变异已经过期"**变成了一条可见的信息**，而不是一条悄悄的假绿。

### 17.7 实跑数据

**后端全量 pytest**（隔离 worktree `.wt7f`，4 组，切分与 `make test-safe` 同款）：

| 组 | 结果 | 耗时 |
|---|---|---|
| g1（tests/ 去掉 learn_l1~l5 与 evaluation） | **2406 passed / 5 skipped** | 1064.87s |
| g2（tests/evaluation） | 102 passed | 22.15s |
| g3（tests/learn_l1 + learn_l2） | 51 passed | 6.83s |
| g4（tests/learn_l3 + learn_l4 + learn_l5） | 168 passed | 22.45s |
| **合计** | **2727 passed / 5 skipped / 0 failed** | — |

**ruff**：`app/ tests/ scripts/` → `All checks passed!`

**口径对账**（这一步**又一次**差点得出错误结论，必须记下来）：

1. 同口径 collect-only（同一环境、同一 collect 方式、同一提交态）：
   7-E 提交态（`b481fef`）**2718** → 7-F 提交态（`ea24d9a`）**2732** ⇒ **+14**。
2. **+14 完全可归因**：新增守卫文件 **13** 条 + 一条守卫拆成两条（15 → 16）= **+14**。
   **零文件消失、零测试消失**；node id 级 diff 只有 **1 条**"消失"，而它是**故意改名**的那条
   （`test_every_agent_forwarding_permitted_doc_ids_is_registered`
   → `test_retrieval_forwarding_has_exactly_one_source` + `test_the_single_source_actually_forwards`）。
3. 实跑 2727 + 5 skipped = **2732** = collect 数 ⇒ 完全对得上 ✅

⚠️⚠️ **但不能拿本轮的 2727 去减 7-E 报告里的 2709** ——
7-E 那次实跑的 `models` 目录是**空的**（当时指向 `C:\codePlace\vrstaff-data`），
本轮指向**真实的** `C:\vrstaff-data\models`（6.9GB 的 bge-m3 + reranker）
⇒ **同一个提交态在两个环境下收集到的用例数不同**
（7-E 提交态在真实环境下 collect 到 2718，在空 models 环境下只 collect 到 2714）。
⇒ 差出来的 4 条是**环境差异**，既不是本批新增，也不是"测试消失"。

⇒ 这是 §16.8 那条教训的**第二次应验**：「基线那次实跑的工作区/环境状态未必等于它
提交后的状态」，对账必须先统一口径（同一 collect 方式、**同一环境**、同一提交态）再比。

**隔离副本的环境配方**（两处细节是"环境不等价 ⇒ 挂住或假绿"的正解）：

- 副本建在**工作区内部**（`.wt7f`）：桌面策略禁止写工作区外路径。
- 副本的 `.env` **只含** `SQLITE_PATH` + `PORT`，**刻意不设 `VRSTAFF_DATA_DIR`** ——
  设了根，`config._derive_runtime_paths` 会把 6 条路径**全部重算**，
  **覆盖掉** conftest 每测试注入的临时 `SQLITE_PATH`
  ⇒ 测试会写进真实生产库（分裂脑）。
- `SQLITE_PATH` 指向**真实生产库** ⇒ `tests/test_isolation_guard.py` 的探针
  **真的在盯生产库**；若指向一个不存在的路径，那条守卫会**空转通过**（假绿）。
- 运行时 6 条路径指向真实的 `C:\vrstaff-data`（环境等价，不是空壳）。

### 17.8 遗留与待办

- ⭐ **变异脚本已提交**（7-E 的 `bcb78a1`），本批的 5 条变异登记随之入库
  ⇒ CI 的 Guard Effectiveness job 已覆盖它们（超时上限同步按条目数重定标，见 §16.10）。
- **D-3 / D-4 / D-5 仍属产品决策**（回环第二跳被丢弃 / 派单 prompt 缺 intent / 直连路由置信度闸）。
  ⏪ **这条当时就有一半是过期的**：D-3 的回环语义已在**批次 7-A** 落地并验过守卫能红，
  所以 7-F 当时真正还挂着的只有 **D-4 / D-5**（详见 §19.7 的订正）。
- **D-6 本批只做了"契约与装配单源"这一半**；另一半是
  "员工/业务**答案模板**统一"（不只是契约统一，而是让员工走 `build_answer_prompt` 那套脚手架）——
  本批刻意没做：员工身份 prompt 的形状（身份+能力+边界+工具）与业务 prompt（一句人格+原则）
  **本质不同**，强行套同一个函数会把两种形状揉在一起，反而又多一份真相。
  ⇒ 需要一次单独的设计讨论（是否让员工也用"人格"表达身份）。
- **E-7（无迁移框架）/ E-9（compose 无资源上限/healthcheck）** 未做。
- 那枚百炼 key 是否已在供应商侧吊销/轮换、git history 是否 rewrite、
  `%TEMP%` 临时文件清理 —— 仍需用户处理（见 §16.9）。

## 18. 批次 7-G：state 键通用守卫 + 健康语义说真话（D-2 / E-9）

> 本批的用户拍板（2026-10-22，问卷超时自动采纳推荐项）：
> ① 范围 = D-2 + E-9；② 依赖降级时 `/api/health` 回 **503**，
> `start.sh` 以「200 且 `body.status=healthy`」判定就绪，**降级打警告但继续启动**；
> ③ compose 只给 milvus / etcd 设 `mem_limit`（4g / 2g），不设 cpu。

### 18.1 本批主题：把"看不见"的两层变成看得见的

前几批（D-1 / D-6 / 7-F）都在收"同一份真相被手抄了几遍"。
本批换了个角度：**不是抄多了，而是本来就没人看**。

- D-2 管的是 **state 键** —— LangGraph 会**静默丢弃**未声明的 key。
  此前只有一份**逐文件手写清单**（`employees.py` + `supervisor.py`），
  ⇒ 新加的节点写了一个没声明的键，只要落在别的文件里就没人管。
- E-9 管的是 **健康语义** —— 2026-10-20 那晚 Milvus 在会复位的 USB 外接盘上
  陷入无限重启循环（实测一晚 750 次），而 healthcheck **只认进程退出**
  ⇒ 容器永远不报 unhealthy ⇒ 用户只看到"健康检查超时"，
  看不到"依赖早就没了"。

两件事的共同形状是：**出问题时没有任何信号**。

### 18.2 D-2：把"逐文件手写清单"升级为通用口径

审计原文（§4 D-2）的修法是"加一条 AST 守卫，扫 `app/agents/**`、`app/graph/**`
的 `return {...}` 字面量键 ⊆ `AgentState.__annotations__`"。

⚠️ **直接全扫会假红**。7-G 开工前先做了探针实测（`app/agents/**` + `app/graph/**`
全部 `return {...}` 字面量）：

| 类别 | 数量 | 说明 |
|------|------|------|
| 真 state 更新（return） | 24 | 键全部已声明 |
| state 更新（`with_producer` 实参） | 5 | 同上 |
| **载荷型 dict**（未声明键） | **60** | 引用校验报告 / 判定层结果 / 升级日志条目 |
| **混合型**（既含 state 键又含载荷键） | **0** | ⭐ 这是启发式成立的前提 |

⇒ 判据取**两个正交口径**：

#### 18.2.1 口径 1「位置 + 启发式」（规则 A）

state 更新只可能出现在三个位置：

1. `return {...}` 字面量；
2. `return <局部变量>` 且该变量在同函数里被赋成 dict 字面量
   —— `safety.py` 就是这种（`result = {...}` → `return result`）；
3. `with_producer(state, {...})` 的 dict 实参。

命中任一位置，**且含至少一个已声明键** ⇒ 判定为 state 更新 ⇒
它的**每一个键**都必须已声明。

启发式的前提已由探针证实：载荷 dict 一个 state 键都不碰，混合型 0 处。
（若哪天出现混合型，规则 A 会**误报**——方向是保守的：多要求声明，不会漏放。）

#### 18.2.2 口径 2「节点入口」（规则 B）

- **节点集合取运行期真值**：`build_supervisor_graph().get_graph().nodes` → **19 个**，
  不用手写清单（7-E 的 D-1 已经是这个思路）。
- **源码侧**按类属性 `name = "<节点名>"` 定位每个节点的类，
  含**跨模块继承解析**（6 个员工类的 `__call__` 继承自 `BaseEmployeeAgent`，
  `researcher_employee` 的基类在 `deep_employee.py` 之外）。
- 其 `__call__` 里 return 的 dict 键**必须全部已声明** ——
  这条**不设启发式豁免**，因为节点入口返回的 dict 按定义就是 state 更新。

实测：运行期 19 个节点与源码定位到的 19 个类**完全相等**。

⭐ **规则 B 不是重复**：键名打错一个字母（`"intent"` → `"intent_guess"`）时，
返回的 dict 里**一个已声明键都没有** ⇒ 规则 A 把它当载荷放过去 ⇒
**只有规则 B 能抓住**。而那正是 A-5 的原始形状：
节点返回的键被 LangGraph 静默丢弃 —— 不报错、不告警、日志里也看不出来。

#### 18.2.3 三条防空转断言

判据过期 ⇒ 断言空转，是本项目踩过的坑（见 §17 与记忆里的教训）。因此：

1. 规则 A 必须扫到 **≥20** 处 state 更新位置（实测 29）；
2. 规则 B 必须**每个运行期节点都解析到源码类**，少一个就红；
3. **反向断言**：包里**确实存在**载荷型 dict（≥10 处，实测 60）
   ⇒ 证明分类器不是"把所有 dict 都当 state 更新"（那等于没有分类，
   或者有人为了让它变绿而把载荷挪进 schema）。

#### 18.2.4 已知盲点（诚实列出）

- `return {**spread, "k": v}` 只能看到字面量键，`**spread` 里的键看不到；
- `out["k"] = v` 这种**下标赋值**构造出来的 state 更新看不到
  （`base.py::with_producer` 就是这种，但它只写已声明的 `dispatch_log`）；
- 判定用的 `AgentState.__annotations__` 是**运行期**读取 ⇒ schema 少声明字段，
  规则 A 与既有回归点会同时变红（已用变异登记覆盖）。

### 18.3 E-9：把"降级仍回 200"改掉

#### 18.3.1 先复核审计原文 —— 有一条**已经过期**

审计（§5 E-9）写的是"compose 全文无 `deploy.resources`/`mem_limit`；
backend/frontend/neo4j **无 healthcheck**"。复核源码发现：

- ⭐ **neo4j 本来就有 healthcheck**（`cypher-shell ... RETURN 1`）—— 审计说"无"是漏看；
- ⭐ **etcd 没有独立服务**（`ETCD_USE_EMBED=true`，与 Milvus 同容器）
  ⇒ 用户拍板的"给 etcd 设 mem_limit 2g"**无处可设**；
  它共享 Milvus 容器的那份预算（另起一个 etcd 容器会改变部署形态，
  且 named volume 的 fsync 延迟问题会回来 —— 见 compose 里那段长注释）。

⇒ 实际落地：Milvus `mem_limit: 4g` + backend/frontend 补 healthcheck。
**这是与用户拍板的偏离，已在交付说明里显式标出。**

#### 18.3.2 后端契约：降级 503 + 存活/就绪分开

- `/api/health` 依赖降级时回 **503**（不再是 200），**body 结构不变**
  —— 约定 #14「降级不崩，但必须吭声」仍然成立，改的只是**状态码**。
  用 `Response.status_code` 而不是抛 `HTTPException`：抛异常会让 body
  变成 `{"detail": ...}` ⇒ 客户端就拿不到"哪一路挂了"。
- 新增 **`/api/health/live`**：恒 200，不碰任何依赖。
  ⭐ "活着"与"能用"是**两件事**：存活探针若用"能用"来判，
  依赖一降级容器就被标 unhealthy ⇒ 触发无谓的重建/重启风暴
  ——而降级通常**不是容器自己的错**（这正是 2026-10-20 那晚的教训）。

调用方同步改了 6 处（不会漏）：`tests/test_main.py`（3 条降级用例改判 503）、
`tests_e2e/conftest.py`（就绪等待改成"收到 HTTP 响应"即进程已起）、
`tests_e2e/test_e2e_health_auth.py`（状态码与 body 必须一致 + live 端点）、
两个 dev 探针脚本。

⚠️ **E2E 那处不改会假死**：依赖不在环时 `/api/health` 回 503，
若就绪等待仍用 `== 200` ⇒ 全套 E2E 永远等不到 ⇒
**没有任何失败断言**，CI 上只留下"job 超时"，看的人会误判成"某条用例不稳定"。

#### 18.3.3 compose

- **milvus**：`mem_limit: 4g`。没有上限时，宿主机内存吃紧 ⇒ 内核 OOM killer
  在**随机进程**里挑一个杀 —— 而 Milvus 与内嵌 etcd 是**同进程**，
  被杀一次就是数据面直接消失。4g 是 standalone + bge-reranker（约 2GB 常驻）
  下的安全档；调小会在导入大语料时被 OOM，调大会与后端的两个 ~2GB 模型抢内存
  ——而那个抢法在 2026-10-20 那晚表现为"读操作永不返回"。
- **backend**：healthcheck 打 **`/api/health/live`**。
  镜像里**没有 curl**（`python:3.11-slim`）⇒ 用标准库 `urllib`。
- **frontend**：healthcheck 用 `wget --spider`（`nginx:alpine` 自带 busybox）。

#### 18.3.4 start.sh

- 新增 `http_code()` 与 `wait_backend_ready()`：就绪判据 =
  **HTTP 200 且 `body.status == "healthy"`**；503 = 起来了但依赖不全
  ⇒ 打警告并**继续启动**（用户拍板）。
- ⛔ **后端就绪不再用 `wait_http`**：它只看 curl 退出码，而
  **curl 不带 `-f` 时任何状态码都返回 0** ⇒ 依赖全挂也照打"后端就绪" ⇒ 谎报。
- `status` 子命令现在区分"依赖健康 / 依赖降级 / 未运行"。

### 18.4 守卫与变异登记

| 守卫 | 条数 | 守什么 |
|------|------|--------|
| `tests/graph/test_state_declared_keys_guard.py`（重写） | 9 | 规则 A + 规则 B + 三条防空转 |
| `tests/test_health_semantics_guard.py`（新增） | **17** | 后端契约（行为）+ compose（YAML 解析）+ start.sh（文本 + **4 条行为级**）+ E2E（AST） |

⭐ **其中 4 条是行为级**（`TestStartScriptReadinessBehavior`）：
真起一个本地 HTTP 桩服务，把 `start.sh` 里的 `http_code` / `wait_backend_ready` /
`warn` 三个函数**原样抽出来**，交给 Git Bash 真跑一遍，断言退出码：

| 场景 | 期望退出码 |
|------|-----------|
| 200 + `body.status=healthy` | 0（就绪） |
| 503 + `body.status=degraded` | 2（警告但继续启动） |
| 200 + `body.status=degraded`（老版本后端） | 2（不能算就绪） |
| 连不上（空端口） | 1（超时，而不是把"死了"当降级） |

为什么非做行为级不可：文本级断言（脚本里有没有 `503` / 有没有"依赖降级"字样）
在"**退出码写错了**"这类错误面前**全部照常通过** ——
降级仍然被识别、仍然打了警告，只是 `return 2` 写成了 `return 0` ⇒
启动脚本把它当成"完全就绪" ⇒ 谎报回到最后一米。
（这条错误已作为第 9 条变异登记，定向实测**只有**这 4 条行为级守卫抓得住。）

⚠️ Windows 上 PATH 里的 `bash` 是 **WSL 启动器**（`C:\Windows\System32\bash.exe`）
—— 它跑的是 WSL 发行版，看不到 Windows 路径，里面也未必有 curl
⇒ 守卫里显式优先找 **Git Bash**。

变异登记 **9 条**（共享脚本 `backend/scripts/dev/verify_e2e_catches_regressions.py`），
**逐条定向实测 RED(good)、bad=0**：

| 变异 | 触发的口径 |
|------|-----------|
| 节点把 state 键拼错（`intent` → `intent_guess`） | ⭐ 规则 B 独有 |
| schema 里删掉一个已声明字段 | 规则 A |
| 节点往返回里塞了一个没声明的键 | 规则 A |
| 依赖降级不再回 503 | E-9 后端契约 |
| compose 的存活探针改用就绪端点 | E-9 compose |
| Milvus 的内存上限被删 | E-9 compose |
| `start.sh` 的就绪判据只看状态码 | E-9 start.sh |
| E2E 就绪等待不再接受 503 | E-9 E2E |
| **`start.sh` 把依赖降级当成就绪**（`return 2` → `return 0`） | ⭐ **只有行为级守卫抓得住** |

⚠️ **本批新踩的锚点陷阱**：CRLF 文件（`start.sh` / `docker-compose.yml`）的正则
**不能带 `$` 锚点** —— `$` 匹配的是 `"\n"` 之前的位置，而行尾是 `"\r\n"`
⇒ 带 `$` 的模式**永远 0 命中**（实测 0 命中，差点被当成"这条变异不适用"跳过）。
同理 `knowledge.py` 有两处同形的 `"retrieval_results": retrieval,`
⇒ 用 `^ {8}` **定长缩进**消歧。
（第二轮又踩了一次变体：定长 lookbehind 里也**不能**写 `\r?` ——
lookbehind 必须定长 ⇒ 改用捕获组把"告警行 + 换行 + 缩进"整段圈住，
由 `_mutate` 的 `group(1)` 原样回填。）

### 18.5 实跑数据（2026-10-22 实跑，非推导）

> 全部在**隔离副本** `C:\codePlace\VRstaff\.wt7g`（detached `3f3826c`）里跑，
> 主工作区全程不动（另一会话当时正在途编辑 24 个文件）。
> 副本的 `.env` 只含 `SQLITE_PATH` + `PORT`，**绝不设 `VRSTAFF_DATA_DIR`**
> （设了根会按派生规则覆盖测试自己的路径隔离 ⇒ 测试写生产库）。

| 项 | 结果 |
|----|------|
| **后端全量 pytest**（4 组，同 `make test-safe` 切分） | **2748 passed / 5 skipped / 0 failed** |
| ├ g1（tests/ 主体） | 2427 passed / 5 skipped（856.11 s = 14:16） |
| ├ g2（tests/evaluation） | 102 passed（16.77 s） |
| ├ g3（learn_l1+l2） | 51 passed（4.66 s） |
| └ g4（learn_l3+l4+l5） | 168 passed（13.88 s） |
| **变异验证（全量）** | 注册表 **105 条** → 干净 checkout 上执行 **100 条** → **100 变红 / 0 仍绿 / 0 broken**，**5 条跳过**，脚本 `exit=0` |
| ├ 跳过的 5 条 | 4 条「目标文件不存在」+ 1 条「锚点不匹配」—— **全部是同伴那批尚未入库的办公室变异**（不属于本批） |
| └ 本批新增 9 条 | 逐条在清单里**实测变红**（含 3 条 D-2 + 6 条 E-9） |
| ruff `app/ tests/ scripts/` | All checks passed! |
| `tsc --noEmit`（前端） | exit 0 |
| `bash -n start.sh` | exit 0 |
| `docker compose config` | exit 0 |
| 变异注册表自检 | 105 条无重复登记；每条锚点**命中恰好 1 处**；替换后 Python 可编译 |
| 新守卫交叉验证 | 26 条（D-2 9 + 健康 17）在**含同伴在途改动**的主工作区也全绿 |

⭐ **+21 的逐项对账**（7-F 的 2727 → 本批 2748），一条不多一条不少：

| 来源 | 条数 |
|------|------|
| D-2 守卫文件从 6 条换成 9 条 | +3 |
| 新增健康语义守卫 | +17 |
| `test_main.py` 新增 live 端点用例 | +1 |
| **合计** | **+21** ✅ |

⚠️ **本批实跑的一个环境事实**：这台机器当时同时跑着用户自己的后端
（`uvicorn` 占 18000）、Docker 与另一会话的在途工作。
第一轮 g1 在这种负载下 25 分钟没跑完（被我主动停掉），
重启后同一组 **14:16** 跑完 ⇒ **整机负载对单组耗时影响很大**。
⇒ 长跑一律**脱离会话 + 按 PID/产物跟踪**，不要按"进程还在不在"判断完成。

### 18.6 E-9 造成的契约变更带来的连带影响：E2E 离线档的 4 条失败（已定位，非本批回归）

E2E 离线档（`pytest tests_e2e -m e2e --offline-llm`）实跑：
**4 failed / 36 passed / 8 skipped**（43:41）。4 条失败全在
`test_e2e_approval_loop.py::TestApprovalLoop`（`marker=llm`），
症状统一是 `httpx.ReadTimeout`（`HTTP_TIMEOUT` 的 **read=600s**）。

⚠️ 因为本批改了 `/api/health` 的状态码，这 4 条失败**必须查清是不是我造成的**。
服务端日志（`uvicorn_e2e.log`，251 行）给出的时间线是决定性的：

| 时刻 | 事实 |
|------|------|
| 16:49:49 | 服务启动；`GET /api/health -> **503**`（新契约）⇒ **E2E 的就绪等待没有卡住** ✅ |
| 16:49:50 | `[bm25] 索引文件不存在`（隔离环境无种子数据，已知缺口） |
| 16:50:20 | 召回路径 4/5 路无结果 |
| **16:50:20 → 17:32:40** | **42 分钟内服务端没有任何请求被处理** ⭐ |
| 17:32:40 | `[watchdog] 重排模型加载 超过 120.0s 预算, 放弃等待并降级` + `reranker 加载失败或超时, 降级保序` |
| 17:32:47 起 | 恢复：此后 30 秒内 `POST /api/chat`、`POST /api/tasks/.../run` 全部 200 |
| 17:33:09-21 | `GET /api/health -> 503` 与 `GET /api/health/live -> **200**` 被真实调用并**按设计返回** ✅ |

⇒ **根因**：隔离 E2E 环境**没有 bge-reranker 模型**（`MODELS_DIR` 从数据根派生
⇒ 隔离目录里没有模型，这是**已文档化的缺口**，见 `frontend/e2e/globalSetup.ts` 的注释）
⇒ 首次需要精排时**懒加载**去拉 `BAAI/bge-reranker-v2-m3`（本机无网络）⇒
**挂住 42 分钟** ⇒ 这段时间事件循环被占，审批定案的 `POST /api/approvals/{id}`
排队 ⇒ 超过 600s 读超时 ⇒ `ReadTimeout`。
（顺带暴露一件事：**watchdog 的 120s 预算只让调用方"放弃等待"，并没有真的中断那个加载**，
所以实际阻塞远超预算 —— 预算与真实阻塞时长之间没有闭环。）

⇒ **三条独立证据说明这不是本批回归**：

1. ⭐ 仓内**没有任何地方内部 HTTP 调用 `/api/health`**（`grep app/` 只命中端点定义
   与注释）⇒ 状态码变更**不可能**影响任务/审批链路；
2. 本批新增的两个语义在真实运行里**都按设计工作**：
   `/api/health` 回 **503**、`/api/health/live` 回 **200**（日志 L25 / L129 / L130）；
3. 根因在**检索/模型层**（隔离环境缺模型 + 无网络），而本批只动了
   `/api/health` 的状态码、compose、start.sh 与前端 E2E 的一行判据。

⇒ **对照实验**（把"推理"变成"实证"）：在 **7-G 之前的提交 `38c8b34`** 上
（`main.py` 里**没有** 503 也没有 `/api/health/live`）跑**同样这 4 条用例**，
看是否同样出现"长时间静默 + 审批 POST 超时"。
结果：见 §18.6.1。

### 18.6.1 对照实验：同一条失败在 7-G 之前就存在

⚠️ 第一版对照只做了"7-G 之前 vs 7-G 之后"一次，结论是**不充分**的
（7-G 之前那次跑得快，环境状态已经变了）。⇒ 补了**第二组对照**：
**同一份 7-G 代码再跑一次**（只跑那 4 条）。

| 实验 | 代码版本 | 结果 | 服务端静默时长 |
|------|---------|------|--------------|
| ① 首跑（完整 E2E 档） | 7-G（`3f3826c`） | **4 failed**（ReadTimeout） | **42 分钟** |
| ② 对照 A：7-G 之前 | `38c8b34`（无 503 / 无 live） | **4 passed**（115.51 s） | 无 |
| ③ 对照 B：**同一份 7-G 代码复跑** | 7-G（`3f3826c`） | **exit=0 全过** | 无 |

⇒ **同一份代码，第一次失败、第二次通过** ⇒ 失败**不是代码版本造成的**，
而是一次性的**环境事件**（首次触发重排模型拉取时的网络超时）。
（实验 ③ 的服务端日志同样显示 `GET /api/health -> **503**` 后就立即正常推进 ——
**新契约在两种情况下都按设计工作** ✅。）

⚠️ 但**不能因此说"只是环境问题、与产品无关"**：那 42 分钟的事件循环阻塞
**确实**是真实缺陷（watchdog 的预算只让调用方放弃等待，没有真的中断阻塞），
第一次运行时它**确实**造成了 4 条用例失败。
⇒ 准确口径是：**本批改动没有引入它，但它是一个真实存在、这次恰好被触发的缺陷**
⇒ 已单列为本轮新发现（§18.7），留给下一批处理。

### 18.7 ⭐ 本轮新发现（不在本批范围，但已定位到根因）

**「watchdog 的预算只让调用方放弃等待，并没有真的中断阻塞」** —— 预算与真实阻塞时长之间**没有闭环**。

实测（E2E 隔离环境）：`MODEL_LOAD_BUDGET_SECONDS = 120.0`，
而重排模型懒加载**实际阻塞了 42 分钟**（`[watchdog] 重排模型加载 超过 120.0s 预算, 放弃等待并降级`
这条日志是在 42 分钟后才打出来的 —— 它是"预算用尽"的通知，不是"阻塞被中断"的证据）。

⭐ **为什么"放弃等待"救不了现场**：`call_with_budget` 把阻塞调用放进线程，
主协程超时后返回 ⇒ **调用方**降级了；但那个线程**仍在跑**，
而模型加载是**持 GIL 的重活**（反序列化 2GB 权重）⇒ **事件循环被拖住**
⇒ 期间所有请求排队 ⇒ 审批定案 POST 超过 600s 读超时。

⚠️ 这个形状与 2026-10-20 那晚的 D 盘事故**同款**：
"连得上、但不返回" ⇒ 表面上的 `except` 降级分支其实是**死代码**。
AGENTS.md 里写的是"加时间预算"—— 但**时间预算只能救调用方，救不了事件循环**。

**可能的修法**（需单独开一批，未在本批做）：

> ✅ **2026-10-22 更新**：本条已在**批次 7-H** 里定位到根因并部分修复 ⇒ 见 **§19**。
> 结论：修法 ②（预检 + 显式禁用）落地了；修法 ①③（子进程加载 / watchdog 语义改成
> "可验证的中断"）**仍未做** —— 见 §19.7。

1. 模型加载走**子进程**（或 `asyncio.to_thread` + 真正的取消），
   让持 GIL 的重活**不落在主进程的事件循环里**；
2. 预检：模型目录不存在/不可达时**直接跳过加载**（本例中 `MODELS_DIR` 是空目录，
   完全可以"不加载"而不是"试着加载再超时"）；
3. 把 watchdog 的语义从"放弃等待"改成"**可验证的中断**"——
   判据是"预算到期后**后续请求的 P99 延迟**仍正常"，而不只是"日志打了降级"。

⚠️ 本批**未动**这条（不在 D-2/E-9 范围，且改动面与风险都超出本批）。

### 18.8 遗留与待办

- ⭐ **AGENTS.md 本批未更新**（新不变量：`/api/health` 降级回 503、
  新增 `/api/health/live`、state 键通用守卫口径）——
  **该文件正由另一会话在途编辑**，两个写入者同时改同一个文件会互相覆盖
  （本项目 2026-10-22 已经踩过一次：变异脚本的兜底还原把对方在途的编辑
  覆盖成启动快照，`git status` 还显示干净）。⇒ 等对方提交后由我方补写。
- ⭐ **与用户拍板的一处偏离**：用户选的是"给 milvus / etcd 设 mem_limit
  （4g / 2g）"，但 **etcd 没有独立服务**（`ETCD_USE_EMBED=true`，
  与 Milvus 同容器）⇒ 那 2g **无处可设**，它共享 Milvus 的 4g 预算。
  另起一个 etcd 容器会改变部署形态，且 named volume 的 fsync 延迟问题会回来。
- ⭐ **D-2 的两个已知盲点**（诚实列出，守卫拦不住）：
  ① `return {**spread, "k": v}` 只能看到字面量键；
  ② `out["k"] = v` 这种下标赋值构造出的 state 更新看不到
  （`base.py::with_producer` 是这种形态，但它只写已声明的 `dispatch_log`）。
- ⭐ **本批顺带订正一条过期信息**（2026-10-22 批次 7-H 复核时发现）：
  原先这里写着「**D-3 / D-4 / D-5 / A-6** 仍属产品决策，未做」——
  但 **D-3 与 A-6 其实早在批次 7-A 就落地了**（§11 的批次小结写着
  "A-1/A-2/A-3/A-5/A-6 已落地并逐条验过守卫能红"、"D-3 回环语义（人工决策"改"）
  已落地"，且 `backend/tests/test_judgment_not_live_guard.py` 22 条守卫在库）。
  ⇒ **真正还挂着的只有 D-4 / D-5**（外加 D-6 第二半、E-7）。
  ⭐ 这条本身就是"审计结论会过期"的又一次现场：清单抄的是 §1~§10 的原始待办，
  没跟上 7-A 之后的进展 ⇒ 报告会让人去重做已完成的事。
- **D-6 第二半**（员工/业务答案模板统一）未做 —— 需一次设计讨论
  （员工身份 prompt 与业务 prompt 形状本质不同）。
- **E-7**（无迁移框架）未做。
- 那枚百炼 key 是否已在供应商侧吊销/轮换、git history 是否 rewrite、
  `%TEMP%\vrstaff_*` 临时文件清理 —— 仍需用户处理（见 §16.9）。
- `C:\codePlace\VRstaff\.wt7e_run\` 那个误建的空壳目录仍需**用户手动删**
  （删除动作被桌面硬策略拦截：只允许走可恢复删除的 trusted launcher，
  而本机 `mavis-trash` 不可调用）。

---

## 19. 批次 7-H：模型加载三道闸 + E2E 数据隔离（含一条更严重的越界写生产库）

> 本批起因是 §18.7 那条"本轮新发现"——**watchdog 的预算对 GIL 被霸占的重活无效**。
> 本批把它拆成了两个可落地的动作，并在排查过程中**顺带查出另一条更严重的缺陷**：
> **E2E 的"数据隔离四件套"在有 `.env` 的机器上完全无效，E2E 写的是生产库。**

### 19.1 ⭐ 根因链（用 E2E 服务端日志的时间线钉死，不是推演）

证据来源：`%TEMP%\pytest-of-王海彬\pytest-2178\e2e_server0\uvicorn_e2e.log`
（7-G 离线档首跑那次的后端日志，38KB）。把带 `timestamp` 的 52 条事件按时间排序后，
最大的空洞是 **2540 秒（42.3 分钟）**：

| 时刻 | 事件 |
|------|------|
| 16:50:20 | `[graph_rag] 召回路径 4/5 路无结果: 故障=['bm25'] 存活=['vector']`（向量路活着，说明 bge-m3 已加载） |
| **↓ 2540 秒零事件** | 期间所有请求排队 ⇒ 审批 POST 超过 600s 读超时 ⇒ **4 条用例失败** |
| 17:32:40 | `[watchdog] 重排模型加载 超过 120.0s 预算, 放弃等待并降级。`<br>`[embedding_client] reranker 加载失败或超时, 降级保序` |

⇒ ⭐⭐ **这行"预算已到期"的通知，在 42 分钟之后才打出来**——这才是要害：

1. `call_with_budget` 的 `worker.join(120)` 在 120 秒时**逻辑上就已经返回**；
2. 但主线程要执行 `logger.warning(...)` 与 `return default`，**必须拿到 GIL**；
3. 而那会儿加载线程正在 torch 反序列化 ~2.2GB 权重，**长时间独占 GIL**；
4. ⇒ 主线程连"降级"这行日志都执行不了 ⇒ **整个事件循环连同请求线程一起冻住**。

**所以"时间预算"只对"能快速失败或肯失败"的依赖有效**；对**GIL 被霸占的重活**，
它既不能中断阻塞，也不能让降级逻辑及时执行。这与 2026-10-20 那晚 D 盘事故
同款："连得上、但不返回" ⇒ 表面上的 `except` 降级分支其实是**死代码**。

⚠️ 诚实标注推断边界：
- **已证实**：冻结发生在重排模型加载期间；120s 预算到期后主线程因拿不到 GIL
  而无法执行降级逻辑。
- **已证实**：7-G 那次离线档跑在**隔离副本**里（没有 `.env`），于是
  `MODELS_DIR` 落回 config 的默认值 `D:/vrstaff-data/models`——而 D: 正是
  AGENTS.md 里记着的那块**每 16 秒复位一次**的 USB 外接盘（"读操作永不返回
  而不是抛异常"）。
- **高置信推断**：那 42 分钟里，加载线程正是在从这块盘上读 2.2GB 权重。
  （没有复跑旧代码去逐秒对照，但 7-H 的 E2E 复跑已不再出现该现象。）

### 19.2 ⭐⭐ 顺带查出：E2E 的"数据隔离四件套"在有 `.env` 的机器上**完全无效**

`conftest.py` 一直往子进程注入 `SQLITE_PATH` / `UPLOAD_DIR` /
`CHECKPOINT_DB_PATH` / `BM25_INDEX_PATH` 四条路径，指望它们指向 pytest 临时目录。
**但 `config._derive_runtime_paths` 的契约是**：

> 根被显式设置 → **根是整棵树的权威**，6 条派生路径一律按根重算，
> **不管它们自己有没有被单独设置过**。

而 `backend/.env` 里通常钉着 `VRSTAFF_DATA_DIR`（本机：`C:/vrstaff-data`）
⇒ 子进程读到 `.env` 后根就是显式的 ⇒ **那 4 条注入被逐条覆盖**。

实测（在 `backend/` 下往 `os.environ` 注入 tmp 路径后再读 `settings`）：

```
VRSTAFF_DATA_DIR in os.environ: None          ← 根来自 .env, 不是环境变量
SQLITE_PATH            = C:/vrstaff-data/sqlite/conversations.db   ← 生产库
BM25_INDEX_PATH       = C:/vrstaff-data/sqlite/bm25_index.pkl     ← 生产索引
```

⇒ **E2E 写的是生产库与生产 BM25 索引**。这比 §18.7 那条"预算无效"更严重：
它不是"某次环境故障"，而是**每一次**在有 `.env` 的机器上跑 E2E 都在发生。

⚠️ 为什么之前没被发现：这个目录已经踩过两次同款坑（SQLite 版、BM25 版），
但两次都修在"用例别读自己进程的 settings"这一侧，**没人回头看 conftest 注入的
那 4 条到底有没有生效**——它们一直没生效。`tests/test_e2e_path_isolation_guard.py`
守的是"用例不许用 settings"，**守不到"注入的路径有没有被根吃掉"**。

### 19.3 修复一：本地模型加载的三道闸

| 闸 | 位置 | 作用 |
|----|------|------|
| ① **预检本地目录** | `embedding_client._assert_local_model_ready` | 目录不存在 / 缺 `config.json` / 缺权重文件 ⇒ **进库之前**失败 |
| ② **禁网** | `SentenceTransformer` / `CrossEncoder` 的 `local_files_only=True` | 预检被绕过时也不联网 |
| ③ **可禁用** | `settings.RERANK_ENABLED`（默认 `True` = 零行为变化） | 关掉后**完全不碰**模型，连线程都不起 |

①为什么必须有：本地目录不存在时，`sentence_transformers` / `huggingface_hub`
会把这个**路径字符串当成仓库 ID**，去 huggingface.co 找对应仓库并下载。
离线环境下那不是"快速失败"，而是**长时间静默重试**。

③为什么必须有：受限环境（E2E）里"不加载"是唯一可靠的降级。E2E 本来就
"在环档不验精排"——**但那条约定此前只写在注释里，代码并不执行**，
重排模型照样在请求路径上被懒加载 ⇒ 7-G 首跑整整卡了 42 分钟。

⭐ 附带修掉的可观测性缺陷：失败消息原来只报**模型名**
（`模型目录 BAAI/bge-reranker-v2-m3`——而它根本不是目录），排查者无从知道
"它到底去哪儿找了"。现在一律报**真实本地路径**。

### 19.4 修复二：E2E 显式隔离数据根

- env 里**显式给 `VRSTAFF_DATA_DIR` = 本次运行的临时目录**
  （pydantic-settings 的优先级：环境变量 > `.env`，能压过它）⇒ 6 条路径彻底隔离；
- 目录布局与 config 的派生规则**逐字一致**（`<root>/sqlite/...`、`<root>/uploads`、
  `<root>/workspace`、`<root>/models`），并补齐了此前漏掉的
  `WORKSPACE_DIR` / `MODELS_DIR`（它们也是派生路径，不写就落到默认的
  `D:/vrstaff-data/...`，即迁移前的旧副本所在的那块盘）；
- `RERANK_ENABLED=false`：让"不验精排"那条约定**真正落地**；
- 真实模型目录按**只读链接**挂进隔离数据根（与浏览器级 E2E 同一套路），
  拿不到就退化成"向量路不可用"（快速降级），**绝不猜 config 的默认值**。

### 19.5 守卫与变异登记

**新增守卫 14 条**：
- `backend/tests/test_model_local_load_guard.py`（新建，10 条）：预检拦住进库、
  目录不完整同样拦住、`local_files_only=True` 确实传给了模型库、错误消息给真实
  路径、禁用时不起任何加载线程、禁用时对外错误说清"显式禁用"、预热报告不谎称
  `rerank_ok=True`、E2E env 必须显式关掉重排（AST 扫）。
- `backend/tests/test_e2e_path_isolation_guard.py`（+4 条）：env 必须显式给
  `VRSTAFF_DATA_DIR`、6 条派生路径必须都指向隔离目录、**行为级**（用真的
  `Settings` 解析一遍并断言解析值与 conftest 布局**逐条相等**）、
  conftest 不许硬编码数据路径（AST 扫，注释进不来）。

**变异登记 +8 条**（注册表 105 → **113** 条）：去掉两处预检 / 两个
`local_files_only` / 忽略 `RERANK_ENABLED` / E2E 重新加载重排模型 /
删掉 `VRSTAFF_DATA_DIR` / 改 config 的派生规则。全部锚点**命中恰好 1 处**、
替换后**仍可编译**（`scripts/dev/verify_e2e_catches_regressions.py` 自带的校验）。

### 19.6 实跑数据

跑在隔离副本 `.wt7h`（detached `0c6909d`）上，判定完成靠**产物标记**而非进程存活。

#### 19.6.1 ⭐ E2E 离线档：42 分钟 → 65 秒

| 项 | 7-G 首跑（`3f3826c`） | 7-H（`0c6909d`） |
|----|----------------------|------------------|
| 结果 | **4 failed** / 36 passed / 8 skipped | **40 passed / 8 skipped / 0 failed** |
| 用时 | **43 分 41 秒** | **65.65 秒** |

⇒ 那 4 条 `httpx.ReadTimeout`（审批闭环）**全部通过**，冻结消失。

后端日志（`%TEMP%\pytest-of-王海彬\pytest-2188\e2e_server0\uvicorn_e2e.log`）
显示新契约按设计工作：

```
[graph_rag] 重排服务不可用, 保持 RRF 顺序 (答案质量降级):
  RuntimeError: 重排后端不可用: 已通过 RERANK_ENABLED=false 显式禁用
  (检索按 RRF 原始顺序保序作答)
```

⚠️ 与 7-G 那次的对照：当时同一位置打的是
`重排后端不可用: FlagEmbedding 与 CrossEncoder 均无法加载 (模型目录 BAAI/bge-reranker-v2-m3)`
—— 现在既说了**真实原因**（显式禁用，不是加载失败），又给出了**处置口径**
（按 RRF 原始顺序保序作答）。

#### 19.6.2 ⭐ 隔离真的生效了（实证）

E2E 的隔离数据根（`pytest-2188/e2e_server0/`）实际内容：

```
\models   DIR   ← Junction → C:\vrstaff-data\models   (只读链接)
\sqlite   DIR   ← conversations.db / checkpoints.db(.wal/.shm)
\uploads  DIR
\workspace DIR
\uvicorn_e2e.log
```

而**生产数据根** `C:/vrstaff-data/sqlite/` 的三个文件 mtime 全部**早于**本次 E2E：

| 文件 | mtime |
|------|-------|
| `bm25_index.pkl` | 2026-10-22 16:29 |
| `conversations.db` | 2026-10-22 05:18 |
| `checkpoints.db` | 2026-10-21 23:31 |

⇒ 修复前，这次 E2E 会写的就是这三个文件。

#### 19.6.3 全量回归与变异验证

**变异验证**（注册表 113 条，干净 checkout）：

| 项 | 结果 |
|----|------|
| 执行 | **108 条**（跳过 5 条：全是同伴尚未入库的办公室变异，目标文件不在干净 checkout 里） |
| 变红 | **108** |
| 仍绿 | **0** |
| broken（变异把文件改坏、守卫根本没跑） | **0** |
| 退出码 | **0**（脚本只在"每条都红、且无 broken"时才返回 0） |

⭐ 本批新增的 **8 条**逐条在变红列表里：两处预检各 1 条、两个
`local_files_only` 各 1 条、`RERANK_ENABLED` 1 条、E2E 重排开关 1 条、
E2E 数据根 1 条、config 派生规则 1 条。

**全量回归**（4 组，同 `make test-safe` 的切分）：

| 组 | 结果 | 与 7-G 对比 |
|----|------|------------|
| g1（主测试集） | **2442 passed / 5 skipped / 0 failed**（889.51s） | 2427 ⇒ **+15**（本批新增守卫） |
| g2（`tests/evaluation`） | **102 passed** | 与 7-G 相同 ✅ |
| g3（learn_l1 + learn_l2） | **51 passed** | 与 7-G 相同 ✅ |
| g4（learn_l3~l5） | **168 passed** | 与 7-G 相同 ✅ |
| **合计** | **2763 passed / 5 skipped / 0 failed** | 2748 ⇒ **+15** |

⚠️ g1 首跑出现 4 条失败（`tests/test_backend_port_alignment.py`），
**根因是我自己给隔离副本写的 `.env` 里放了 `PORT=18099`** ——
端口对齐守卫断言的是 `config.PORT == 18000 == vite 代理 == start.sh`，
而副本的 `.env` 把端口改成了 18099。
⇒ **不是产品回归**，是隔离环境产物；去掉 `.env` 里的 PORT 后重跑
⇒ **2442 passed / 0 failed**（g1r=0）。

⚠️ 这条本身是个值得记的教训：**隔离副本的 `.env` 不能随便写 `PORT`**——
仓库里有一条守卫把 `config.PORT` 与 `start.sh` / 前端代理钉在一起，
改端口就会红。红得"对"，但它指的是我的环境，不是产品。

### 19.7 遗留与待办

- ⭐ **`AGENTS.md` 仍未更新**（本批新不变量：模型加载三道闸、E2E 数据根隔离）——
  该文件仍由同伴会话在途编辑，双写入者会互相覆盖 ⇒ 等其提交后补写。
- ⭐ **watchdog 的"可中断"语义仍未解决**：本批把 GIL 被霸占这个**触发条件**
  消掉了（受限环境不加载重排），但**能力**没补上——若生产环境真的需要在大模型
  加载时保持服务响应，唯一可靠的做法是把加载移出进程（子进程/独立服务），
  那是另一个量级的改动，留给下一批评估。
- **`D:/vrstaff-data` 的旧副本（约 18GB，含两个模型目录）仍在**——本批已让
  E2E 不再碰它，但**产品默认路径仍指向它**（`.env` 覆盖只在装了 `.env` 的机器上
  生效）。清理需要用户手动做（删除动作被桌面硬策略拦截）。
- ✅ **浏览器级 E2E 已同步 `RERANK_ENABLED=false`**（2026-10-22 批次 7-H 补做）：
  它的 `globalSetup.ts::linkModels` 按**空闲内存**决定要不要挂模型目录，挂上时
  两个 ~2GB 模型都会进进程 ⇒ 同样有 GIL 争抢风险。
  ⇒ 现在两级 E2E 口径一致（都不加载重排），并有守卫
  `test_browser_e2e_env_does_not_load_reranker` + 对应变异。
- ⭐ 顺带确认：浏览器级 E2E 的隔离做法（**设数据根 + 把真实模型目录挂进隔离根**）
  正是本批给后端 E2E 补上的同一套设计 —— 两边现在口径一致了。
- 同伴那条变异登记「办公室前端徽标守卫」指向 `tests/virtualOffice.test.tsx`
  （真身在 `frontend/tests/`）⇒ 路径不对，该条在干净 checkout 里会被跳过。
  属同伴在途改动，我方未代改。
- ⭐ **真正还挂着的"待决项"清单**（经 7-H 逐条复核源码后订正）：
  | 项 | 内容 | 为什么需要人拍板 |
  |----|------|------------------|
  | **D-4** | 派单 prompt 拿不到 intent/entities | 修法要按批次 6 的做法做 3 轮多数票 A/B，**会改黄金集基线** ⇒ 影响所有回归对照 |
  | **D-5** | 直连路由用模型自报置信度当闸 | 置信度不可靠 ⇒ 要定"什么算可信"，属产品定义 |
  | **D-6 第二半** | 员工/业务答案模板统一 | 员工身份 prompt 与业务 prompt **形状本质不同**，强行套同一个函数会揉在一起 ⇒ 需一次设计讨论（是否让员工也用"人格"表达身份） |
  | **E-7** | 无迁移框架 | 要不要建、建到什么程度（schema 版本？回滚？） |
  | **模型服务的进程边界** | 7-H 只消掉了"重物在请求路径上"的触发条件，**没补"可中断"的能力** | 生产环境真要在加载大模型时保响应，只能把加载移出进程（子进程/独立服务）⇒ 改部署形态与 TTFT |
  | ~~D-3~~ / ~~A-6~~ | — | ✅ **已在批次 7-A 落地**（见上面的订正），不要再做 |

## 20. 批次 7-I：模型加载收敛到启动期预加载 + 派单上下文带 intent/entities（D-4 的可观测那一半）

> 本批(2026-10-23)的范围由用户拍板：**只做「启动期预加载 + 请求路径不再加载模型」**
> （不做独立进程/独立服务），**D-4 只把 intent/entities 补进派单上下文**
> （不动 prompt 模板、不动黄金集基线），**D-6 第二半暂不做**。
> 节奏照旧：查清事实 → 改代码 → 加**能变红**的守卫 → 登记变异 → 隔离副本实跑 → 写报告。

### 20.1 先说清楚"这批没做什么"（避免读报告的人误判）

| 审计条目 | 本批状态 | 原因 |
|---|---|---|
| **D-4**（派单 prompt 拿不到 intent/entities） | ⚠️ **只做了可观测那一半** | 黄金集跑的是**整图**（`evaluation/runner.py::run_case` → `get_graph_async().ainvoke`，含 supervisor）⇒ 任何 prompt 改动都会挪动基线，而门禁余量只有 2 条 ⇒ 用户拍板「不动 prompt 模板、不动黄金集基线」。可观测那一半（派单记录带 intent/entities + 不一致可见）已落地，prompt 那一半**仍挂着**。 |
| **D-5**（直连路由用模型自报置信度当闸） | ❌ 未动 | 属产品定义（"什么算可信"），本批无新证据可推进 |
| **D-6 第二半**（员工/业务答案模板统一） | ❌ 未动 | 用户拍板暂不做 |
| **模型服务的进程边界**（把加载移出进程） | ❌ 未动 | 用户拍板只做进程内收敛；这条仍是"保响应"的唯一可靠解法，挂着 |

### 20.2 I-1：加载收敛到启动期预加载 —— 请求路径不再加载模型

#### 20.2.1 病灶：懒加载把"永不返回"放在用户请求里

本地嵌入模型（bge-m3，~2GB）是**懒加载**的，首触发点在用户对话请求内。
裸看这只是个"首请求慢 25s"的小事，但叠上 7-H 查清的那条故障形态，它就不是小事了：

- 模型目录在一条**会复位的 USB 盘**上时，读 2GB 权重的表现是 **永不返回**而不是抛异常
  ⇒ 调用方的 `except` 降级分支**永远不触发**（它只在"肯失败"时才生效）；
- watchdog 的 120s 预算**形同虚设**：2026-10-22 E2E 首跑实测 —— 预算早就到期，
  但主线程**拿不到 GIL**（torch 反序列化在 C 层独占），连那行"放弃等待"的日志都
  打不出来 ⇒ 整个事件循环冻了 **42 分钟**，审批 POST 排队到 600s 读超时；
- 每次**重试**加载 = 再起一个**回收不掉**的线程（卡在内核 I/O 里，连进程都杀不掉），
  每个约 1GB。

⇒ 结论不是"再加一道闸"，而是**把加载收敛成唯一入口**：加载只在启动期发生（有预算、
有冷却、失败即粘住），请求路径只做两件事——**取已就绪的模型**，或者**快速降级**。

#### 20.2.2 改法：预加载状态机 + 请求路径闸门

`app/utils/embedding_client.py`：

- **预加载状态机**（模块级）：`not_started → pending → ready / failed(粘住) / skipped`，
  外加每个模型的**原因**（失败原因/跳过原因）与一个"预加载已结束"的 `Event`；
- **请求路径入口** `request_embedder()` / `request_reranker()`：闸门在外层，单例缓存在内层；
- 加载只允许发生在 `warmup_models()`（启动期预加载）里 —— 裸加载器 `_get_embedder()` /
  `_get_reranker()` **只在本模块内**被调用（AST 守卫钉住，见 20.4）。

三条语义（都是踩过才知道的）：

1. **预加载失败要粘住**：请求路径**不再重试加载**，直接快速降级（向量路标 failed，
   BM25/图谱/扩展源继续作答）。理由见上面"重试 = 线程泄漏"。
2. **预加载进行中：嵌入等、重排不等**。嵌入是向量路的命脉，早到的请求等它就绪，
   好过一次检索少一路；重排只是**增强**（保序降级即可），让它等 = 为了锦上添花把请求挂住。
3. ⭐ **闸门必须在外层**（不能塞进 `lru_cache` 装饰的那个函数里）：
   闸门在内层时，"预加载进行中"的请求会**穿过**缓存未命中 → 进入函数体 → 放行 →
   **再加载一次** ⇒ 两个 ~2GB 模型同时在内存里 + 两条卡死的线程。

顺带修的一处信息丢失：watchdog 的 `call_with_budget` 只返回 `default`，原始异常只进日志
⇒ 状态机里记下的会是"加载失败"这种空话。现在把**根因**捞出来（超时则不编造原因）。

`app/config.py`：两个开关，**都有明确的默认与理由**：

| 开关 | 默认 | 含义 |
|---|---|---|
| `MODEL_PRELOAD_ENABLED` | `True` | 启动期是否预加载 |
| `MODEL_LOAD_ON_REQUEST` | `False` | **逃生舱**：请求路径是否被允许按需加载 |

`app/main.py`：

- ⭐ **构造期硬闸**：两个开关都关 ⇒ **没有任何路径能加载模型** ⇒ 向量检索永久不可用，
  且**不报错**（症状与"知识库里没有相关内容"完全同形）⇒ 启动期直接 **fail-fast**
  （与 JWT SECRET_KEY 同款处置：宁可起不来，也不要起来了但检索恒空）。
- **告警**：预热被 env/config **显式**跳过且没放行按需加载 ⇒ 启动日志喊出来
  （约定 #14：降级必须吭声）。测试进程的跳过**不喊**（那不是运维选择，是必然）。
- **健康检查新增 `models` 字段**：`embedder:ready, reranker:skipped` ⇒
  "向量路降级"从不可见变成可见。⚠️ `overall` **不**因此变 degraded —— 模型是增强，
  让它判死服务是错的。

`app/retrieval/reranker.py`：改走带闸门的入口，并区分**三种**处置
（显式禁用 / 预加载没就绪 / 加载失败）—— 三者的处置完全不同，混成一句话会把排查者
引到错误的方向。

#### 20.2.3 对既有行为的影响（逐条列明）

| 面 | 变化 | 是否可观测 |
|---|---|---|
| 生产启动 | 后台预热线程**照旧**（不阻塞启动）；模型在**启动后**就绪 | ✅ 日志 + `/api/health` 的 `models` 字段 |
| 生产请求 | 预热就绪 ⇒ 与今天**逐字同形**（命中单例，0 额外开销） | — |
| 生产请求（预热失败） | **快速降级**（今天：等 25s~42 分钟，且失败后还会重试） | ✅ `models:embedder:failed` + 状态里的根因 |
| 单元测试 | 三份测"加载机制本身"的用例显式打开逃生舱 | — |
| E2E | 显式关预热 ⇒ 显式放行按需加载 ⇒ 与 7-H **逐字一致** | — |

### 20.3 I-2：派单上下文带上 intent/entities（D-4 的可观测那一半）

#### 20.3.1 为什么"不动 prompt"是硬约束（而不是偷懒）

审计 D-4 的修法写的是「HumanMessage 附 intent + 实体摘要」。本批**没有**这么做，
理由是查清的一条事实：**黄金集跑的是整图**（`evaluation/runner.py::run_case` →
`get_graph_async().ainvoke`，supervisor 在图里）⇒ 改 supervisor 的 prompt 就会挪动
黄金集基线，而门禁余量只有 2 条 ⇒ 属于"动一处、动全局"的改动。
用户拍板：**只把 intent/entities 补进派单上下文，不动 prompt 模板、不动黄金集基线**。

#### 20.3.2 改法

- `app/graph/dispatch_log.py`：新增 `upstream_context()` / `append_dispatch()` /
  `intent_mismatches()`。
  - 每条派单记录自动带 **intent + entities**（上游已产出的结构化证据不再被丢弃）；
  - 每条派单记录带 **intent_node**（该 intent 映射到哪个节点）
    ⇒ "**决策与 intent 不一致**"从"猜测"变成**可读事实**（此前 `dispatch_log` 只记
    `decision`，不一致时**无人观测** —— 这正是 D-4 列的三条影响之一）。
- `app/graph/supervisor.py`：五条派单记录全部带上 `intent_node`。
  静态兜底三条的 `decision` 正是这个值 ⇒ **天然一致，不制造假告警**。
  ⚠️ **prompt 一个字未动**。
- `app/agents/employees.py`：员工派单**留痕**（此前**一条派单记录都没有** ⇒ trace 里
  看不出"这个任务为什么落到这个岗位"），类型用 `employee_dispatch` 而不是 `dispatch`
  —— 后者会被 `used_agents()` 计入，污染 supervisor 第二跳"已派过谁"的过滤口径
  （`base.py::with_producer` 也是同一个理由才用 `produce`）。
- ⭐ `app/observability/tracer.py`：**派单摘要落进 span meta**
  （`decision` / `intent` / `intent_node` / **`mismatch`** / 实体数 / 来源）。

#### 20.3.3 ⭐ 自查出来的一个窟窿："可计算" ≠ "看得见"

上面这套做完，我在自查时发现：**sidecar 只存在于图状态里** —— 没有任何 API 暴露它。
⇒ 那样只是"**可计算**"（代码里有个 `intent_mismatches()` 能算出不一致），
而不是"**看得见**"（人在 trace / 大盘里不用跑代码就能看到）。
⇒ 而"算过了但谁都不知道"正是本项目反复吃的那个老毛病（`dispatch_log` 只记
`decision` 时就是这个问题）。

⇒ 补：`tracer.py::_dispatch_meta()` 从节点返回值（LangGraph 的 `on_chain_end`
收到的就是节点返回的 dict）里取**最后一跳**的派单摘要，`_span_meta()` 与引用计数
合并 ⇒ `/api/traces` 的 span 明细能读到 ⇒ 前端的 trace 视图也能显示。

⚠️ 合并时保持"**没有就是没有**"而不是"全 0"（与 `_citation_meta` 同款语义：
`None` = 没有信息，聚合时不能当成 0 计入分母）。

#### 20.3.4 把"不动 prompt"变成**能变红的守卫**

约束写在报告里只是一句话 ⇒ 下一个批次很容易顺手就把 intent 塞进 prompt（那是 D-4 最
直觉的修法）⇒ 于是本批把这条约束**变成守卫**：

> `test_supervisor_prompt_is_verbatim`：supervisor 发给 LLM 的消息必须**逐字**等于
> 用户原话，系统提示词必须**逐字**等于 `SUPERVISOR_SYSTEM_PROMPT`；且原话里没有的
> intent/实体 token 一律不许出现在 prompt 里。

⇒ 以后谁想动它，必须**先显式改这条守卫**（而不是悄悄挪动黄金集基线）。

### 20.4 守卫与变异

新增守卫 **33 条**（三个文件），每条都必须能变红：

- `backend/tests/test_model_preload_gate_guard.py`（17 条）：请求路径默认不加载 /
  预加载失败粘住 / 成功不二次加载 / 进行中等待不重复加载 / 配置矛盾 fail-fast /
  逃生舱存在且显式 / **AST 守卫**（`app/` 里除 `embedding_client` 外不得直调裸加载器
  —— 否则闸门形同虚设且没人知道）/ 健康检查暴露状态且不触发加载 / E2E env 放行按需加载。
- `backend/tests/test_dispatch_context_guard.py`（10 条）：派单记录必须带 intent+entities /
  员工派单留痕 / 不污染 `used_agents` / intent 与决策不一致可观测 / **prompt 逐字未变** /
  entities 归一（`None → []`，AGENTS.md §11.2 那个坑）且不与 state 共享列表。
- `backend/tests/test_trace_dispatch_visibility_guard.py`（6 条）：派单摘要必须**并进
  span meta**（不并 = 仍然看不见）/ 分歧必须被标出来 / 一致与"直接作答"不算分歧 /
  取**最后一跳**的派单 / 没有信息时整体 `None`（不是全 0）。

变异登记 **+14 条**（注册表 114 → 128）：加载闸门 8 条（去掉闸门 / 失败不再粘住 /
配置矛盾不再 fail-fast / 绕过闸门 / E2E 不放行 / 健康检查不暴露 / 重排不再保序降级 /
不再理会重排开关）+ 派单上下文 4 条（不带上下文 / 员工派单记成 produce / 不一致不再可见 /
**把上游证据拼进 prompt**）+ 浏览器级 E2E 1 条（不放行按需加载 ⇒ 向量召回路恒不可用）+
派单可见性 2 条（不再判定分歧 / 派单摘要不并进 span meta）。

⚠️ 其中 7-H 那条「不再理会重排开关」的锚点**因本批的重构而失效**（`_get_reranker` 里的
`if not settings.RERANK_ENABLED` 被抽成唯一真相源 `_rerank_disabled()`）⇒ 已改指新的
真相源。**锚点失效若不查，会以"守卫没抓到"的面目悄悄消失** —— 这也是为什么本批在花钱跑
全量之前先跑了一遍注册表校验（锚点命中数必须恰好 1 + 替换后仍可编译 + 无重复登记）。

⚠️ **本批自己踩了一次同款坑**：改 `tracer.py`（`_citation_meta` → `_span_meta`）之后，
7-B 那条「引用计数落盘」的锚点**也**失效了（它指向 `meta=_citation_meta(outputs)`）
⇒ 那条变异会被**跳过**而不是"被守卫抓到" ⇒ 它的有效性从此无人验证。已改指新的唯一
真相源（`meta = dict(_citation_meta(outputs) or {})`），并重新跑注册表校验。

⭐ **顺带查出来的一个真实缺口**（登记第 12 条变异时才暴露的）：**浏览器级 E2E**
（`frontend/e2e/globalSetup.ts`）**也**显式关掉了预热（`VRSTAFF_DISABLE_MODEL_WARMUP=1`），
却**没有**放行按需加载 ⇒ 本批的闸门会让它的向量召回路**永远**不可用 —— 而那一层的
职责恰恰包含向量召回（那行注释本身就写着"bge-m3 保留：向量召回路要它"）。
⇒ 已补 `MODEL_LOAD_ON_REQUEST: 'true'`（与后端 E2E 同口径；重排仍然不加载），
并加守卫 `test_browser_e2e_env_allows_load_on_request`（**精确字面量**计数 ——
注释里的同名 token 不算配置）。

⚠️ 同类缺口还有一处：`scripts/dev/probe_ingest_timing.py`（诊断探针）走
`embed_texts` ⇒ 会被闸门挡住 ⇒ 已显式打开逃生舱（且**必须在 import `app.*` 之前**设：
`settings` 是 import 期构造的单例）。

⇒ **通则**：**改了"谁能加载模型"这类全局契约，就要逐个找出所有依赖旧契约的调用点**
—— 本批是在"给 E2E 放行逃生舱"时顺手发现了浏览器级 E2E 的缺口，而不是靠想。

### 20.5 实跑结果

全部在**隔离副本**（`git worktree` 于 `.wt7i/`，detached 在最终提交 `e543e71`）里跑，
理由见 §20.1：副本的运行时路径全部指向临时目录（`SQLITE_PATH` 在副本内），
`MODELS_DIR` 指向本机真实的 `C:/vrstaff-data/models`（**不碰 `D:`**）。

| 项 | 命令 / 位置 | 结果 |
|---|---|---|
| 回归组 1（主套件） | `pytest tests/`（排除 learn/evaluation） | **2528 passed, 5 skipped**, 69 warnings, 1030.96s |
| 回归组 2（评估层） | `pytest tests/evaluation` | **102 passed**, 19.52s |
| 回归组 3（教学 L1-L2） | `pytest tests/learn_l1 tests/learn_l2` | **51 passed**, 6.07s |
| 回归组 4（教学 L3-L5） | `pytest tests/learn_l3 tests/learn_l4 tests/learn_l5` | **168 passed**, 19.79s |
| 静态检查 | `ruff check app/ tests/ scripts/` | **All checks passed** |
| 变异注册表自检 | 锚点命中数=1 + 替换后可编译 + 无重复登记 | entries=**128**, problems=**1**（我的校验脚本误报，见下方订正） |
| 变异验证（全量） | `python scripts/dev/verify_e2e_catches_regressions.py` | **rc=0**；**128 条全部变红 / 0 条仍绿 / 0 条跳过** ⇒ 脚本结论「全部守卫都证明了自己能红」 |
| E2E 离线档 | `pytest tests_e2e -m e2e --offline-llm` | **40 passed, 8 skipped** in 62.32s（8 个 skip 缺 Docker 的 Neo4j/Milvus，环境性） |
| 前端类型检查 | `npx tsc --noEmit` | **通过**（rc=0，无输出） |

四组回归合计 **2849 passed / 5 skipped / 0 failed**（5 个 skip 是既有的占位实现：
RAGAS 真 LLM 集成未配置，与本批无关）。

⚠️ **对账纪律**：上表的每一个数字都来自**同一个提交态**（`e543e71`）。
本批之前有两次 g1 实跑被**作废** —— 第一次是因为它在 `6d7da13` 跑了、而最终提交是 `e543e71`；
第二次是因为工作区在跑的过程中被推进了提交 ⇒ 报告里的"全量通过"与提交对不上号，
那样的数字没有意义。⇒ **跨提交态的实跑结果一律不作数**。

⚠️ **变异验证首轮整轮作废（值得单独记一笔）**：隔离副本是干净 checkout ⇒
**没有 `frontend/node_modules`** ⇒ 前端跑器 `node node_modules/vitest/vitest.mjs`
直接 `MODULE_NOT_FOUND` ⇒ 脚本按"跑器契约三态化"把它判成
**「基线没真正跑起来」**（而不是"没红"）⇒ 退出码非 0、**整轮结论作废**。

- 症状长得很像"产品回归"：基线日志里甚至有 `60 passed`（前几块真跑了），
  只有最后一块炸 ⇒ 只看最后几行会误判成守卫有问题。
- 修法：`mklink /J` 把主仓的 `frontend/node_modules` junction 进副本
  （Windows 上 junction **不需要管理员**；`os.symlink` 会报 WinError 1314）。
- ⇒ **教训**：隔离副本的"环境等价"不只是 `.env`，**依赖目录**同样属于等价性清单；
  而验证工具必须能区分「**没红**」与「**没跑到**」—— 否则"缺依赖"会被读成
  "守卫有效"⇒ 那是**假绿**。

⚠️ **实跑推翻了我自己写进本报告的一条判断**（订正，留作证据）：上文"注册表自检
problems=1"指向同伴那条「办公室前端徽标守卫」登记 `tests/virtualOffice.test.tsx`，
我此前判断它"路径不对，干净 checkout 里会被跳过"。**实跑证明我是错的**：前端跑器
的 `cwd` 是 `frontend/`，该路径相对 `frontend/` 解析 ⇒ 真实文件
`frontend/tests/virtualOffice.test.tsx` **存在**，那条变异**正常跑了并变红**
（本次实跑日志里能看到它）。
⇒ 是**我的校验脚本**把路径当成"相对仓库根"来判存在性（判据错了），
不是同伴的登记有问题 ⇒ 我方未代改同伴的登记，但**自己的校验脚本判据该修**。

⇒ 同款教训：**审计/校验报告里的结论是"线索"，不是"事实"** ——
动手前要读源码，跑完更要以实跑结果为准。本次这条差点变成"同事的 bug"被记进账上。

### 20.6 遗留与待办

- ⭐ **D-4 的 prompt 那一半仍挂着**：本批只做了可观测侧。要动 prompt，必须按批次 6 的
  做法做 3 轮多数票 A/B，并接受"黄金集基线可能挪动"（门禁余量只有 2 条）。
- ⭐ **模型的进程边界仍未解决**：本批把"加载发生在请求路径上"消掉了（进程内能做的
  极限），但**没补"可中断"的能力** —— 若生产环境真要在加载大模型时保持服务响应，
  唯一可靠的做法仍是把加载移出进程（子进程/独立服务），那是另一个量级的改动。
- ⭐ **员工分支的实体是"原始实体"、没经过链接**：员工分支从 `intent_recognition` 直接
  进 `employee_dispatch`，**不经过 `entity_extraction`** ⇒ `state["entities"]` 是
  intent 节点合并调用里产出的**原始**实体（`{"type","value"}`），而业务路径拿到的是
  **已链接**实体（`canonical/label/linked/score`）。⇒ 员工侧的图谱邻居扩展能力弱于
  业务路径。本批**未动**（那是拓扑改动 = 产品决策），但已查清并记录在此。
- ✅ **`AGENTS.md` 已更新**（提交 `9463749`）：新增 §25「模型加载只在预加载期」与
  §26「派单上下文带证据 + prompt 不动」两条纪律。
  ⚠️ §19（批次 7-H）里那条"AGENTS.md 仍未更新"的旧遗留**已过期**，本条为准。
- ✅ **订正**：同伴那条变异登记「办公室前端徽标守卫」指向 `tests/virtualOffice.test.tsx`
  （真身在 `frontend/tests/`）—— 我此前判断"路径不对、干净 checkout 里会被跳过"是
  **错的**：前端跑器的 `cwd` 就是 `frontend/`，该路径相对 `frontend/` 解析 ⇒ 实跑里
  它**正常跑了并变红**。⇒ 有问题的是**我方校验脚本的判据**（把路径当相对仓库根），
  不是同伴的登记。详见 §20.5 的订正段。
- 仍未决（老账）：那枚百炼 key 是否已在供应商侧吊销/轮换；git history 是否 rewrite；
  `%TEMP%\vrstaff_*`（370+ 个）与 `C:\codePlace\VRstaff\.wt7e_run\` 手动删除；
  `D:\vrstaff-data` 迁移前旧副本（约 18GB）清理。

## 21. 批次 7-L：P5 员工 prompt 单一真相源 + P7 工具循环降级看得见（2026-10-23）

> ⚠️ **批次号是共享命名空间**：本批最初按"下一个字母"取名 7-J，提交后才发现
> 同伴会话已把 7-J 用在「虚拟办公室」、7-K 用在「脚本编码」⇒ 本批顺延为 **7-L**。
> ⇒ 教训：取批次号前先 `git log` 看一眼**已被占用哪些**（本项目的批次号由
> 各会话并行取用，不存在中心登记）。⚠️ 已提交的四笔 commit message 里写的仍是
> "7-J"（同伴已在其上提交，改历史风险大于收益 ⇒ 不重写，**以本节与 CHANGELOG
> 的 7-L 为准**）。

### 21.1 范围：为什么是 P5 + P7

审计状态板（`ai-system-optimization-2026-10-04.md`）里还挂着 **P5–P9 五项未做**。
本批由用户拍板：**P5 + P5 的邻居 P7**，理由是这两项都属于
「让事实说话 / 让约束只有一个出处」，**不碰黄金集基线**。

| 项 | 内容 | 本批处置 | 理由 |
|---|---|---|---|
| **P5** | 员工 prompt 同一约束写两遍 | ✅ **做** | 纯"单一真相源"，不动检索/路由，基线零风险 |
| **P7** | 工具循环降级不可观测 | ✅ **做** | 纯可观测：降级此前只有一行 warning，且**降级侧车根本没有 API 暴露** |
| P6 | supervisor 派单 prompt 缺注入防护 | ❌ 不做 | 改系统提示词 ⇒ **挪黄金集基线**（门禁余量只有 2 条）⇒ 要动必须做 3 轮多数票 A/B |
| P8 | 每轮固定 4 次串行 LLM 调用 | ❌ 不做 | 拓扑改动（条件跳过实体抽取），面最大，且会动图谱邻居扩展 |
| P9 | RRF 去重键用内容前 100 字符 | ❌ 不做 | 会改检索融合行为（真丢召回），要用多跳套件当闸，另起一批更合适 |

⇒ **P6/P8/P9 仍然挂着**，不是"忘了"，是"这一批不做"。

### 21.2 P5：员工 prompt 的工具契约收成**唯一真相源**

#### 病灶

同一句规则在**两个地方**写着，**措辞还不一样**：

- `employee_prompt.py::_system_block`
  → 「需要我**实际执行**时, 必须调用工具, 不许只口头说已经办好了。」
- `employee_prompt.py::build_system_prompt`（tool_names 段）
  → 「需要执行操作时**必须调用工具**, 不要只口头描述已经做了。」

⇒ 两个后果：① 改一处漏一处 = 某个路径悄悄不守；
② 员工**同时**有业务系统与工具时，**拼出来的 prompt 把同一条规则说两遍**。

#### 改法

- 新增模块级常量 `TOOL_CALL_CONTRACT` —— 这条规则的**唯一出处**；
- `_system_block` 只说"我已接入业务系统: X"（边界信息一个不少），不再复述规则；
- tool_names 段引用该常量。

⭐ **顺带一条审计原文没提、但代码事实要求的收紧**：
规则**只在真的有工具时**出现 —— 没有工具时说"必须调用工具" = 给模型一条
**无法执行**的指令（与 7-F 修掉的"契约指向不存在的段落"同族）。
⚠️ 审计 §3.1(c) 给的理由是「tool_names 为空时 `_system_block` 本来就走没接入分支」
—— **这个理由不成立**：该分支判的是 `bound_systems`，不是 `tool_names` ⇒
绑了业务系统但工具发现失败时，旧代码会把"必须调用工具"发给一个**没有工具**的员工。

#### ⭐ 判据按"会不会进 prompt"算，不按"源码里有没有这个字面量"算

守卫第一版用"文本出现次数"判副本 ⇒ **自己先红了一次**：本模块的注释里**故意**
引用了旧措辞与契约原文（在讲为什么改）⇒ 被当成了副本。
⇒ 改成 **AST 取代码里的字符串常量**（剔除 docstring）——"副本"要数的是
**会被拼进 prompt 的代码字符串**。
⭐ 同款通则：要按"引用了什么"判定 ⇒ 就取结构，不要绕道文本。

### 21.3 P7：工具循环降级**留痕**而且**看得见**

#### 病灶

工具循环降级（`bind_tools` 失败 → 退化为单趟作答）此前**只有一行 warning** ⇒
症状是"**用户的答案看起来完全正常**"：员工照常检索、照常作答，只是这一轮
**一个工具都没调**。而员工 prompt 里恰好写着"必须调用工具" ⇒ 用户拿到的答案
可能在描述一件**从未发生**的事。⇒ 无人观测得到。

#### 改法（两步，缺一不可）

① 降级落进 `degradations` 侧车 —— 本项目**唯一**的降级通道
（`safety`/`fusion`/`supervisor` 都在用它）；
② 降级摘要进 **span meta** ⇒ `/api/traces` 的 span 明细读得到。

⭐ **只做 ① 是"可计算"不是"看得见"** —— sidecar 只存在于图状态里，没有任何 API
暴露它（7-I 的同款教训：算过了但谁都不知道）。本次两处一起做。

#### 三个容易踩错的点

1. ⭐ **不另开 `tool_loop_degraded` 布尔字段**：那会是同一件事的**第二个真相源**
   ⇒ 迟早不同步 ⇒ 违反 AGENTS.md §27「状态字段不许撒谎」。
   ⇒ 审计原方案是"在 AgentState 声明该字段"，本批**刻意不做**，并把状态板的
   对账判据一并改成行为级（否则看板与代码会互相指控）。
2. ⭐ **长生命对象不许挂实例级状态**：员工 agent 实例随图编译一次就长期复用
   ⇒ 实例级降级标记会**跨请求泄漏**（上一单员工的降级出现在下一单员工的返回值里）。
   ⇒ 降级必须沿**返回值**流回节点（state 是唯一安全的载体），
   `_run_turn` / `_run_tool_loop` 的返回值因此从 `str` 变成 `(答案, 降级记录)`。
3. ⭐ **没有降级时不得写 `degradations` 键**：LangGraph 的 state 更新是**按键覆盖**的
   ⇒ 写一个空列表等于替上游（supervisor/上一轮）**擦掉**记录。
   ⇒ 只在真有降级时才写，且用公共助手 `append_degradation` **并入**旧值。

#### 公共助手的落点

`append_degradation` 放在 `app/graph/state.py`，`supervisor.py` 原有的私有
`_append_degradation` 改为复用它（**单一真相源**）。
⚠️ 助手不能放 `supervisor.py`：`app.agents.employees` **不能**反向 import 它
（supervisor 依赖 employees ⇒ 成环）。

#### ⭐ 研究员路径（deepagents）：P7 的补丁，与一次**假红**

P7 的第一版只覆盖了 `employees.py` 里的**普通员工**。研究员员工
（`deep_employee.py`）**重写**了 `_run_turn`，它有**三条**同款的
"退化为单趟作答"路径：

| 路径 | 触发点 | reason |
|---|---|---|
| LLM 取不到 | `get_llm()` 抛错 | `llm_unavailable` |
| deepagents 工厂失败 | `build_deep_agent()` 抛错 | `deep_agent_factory_failed` |
| invoke 失败 | `deep_agent.invoke()` 抛错 | `deep_agent_invoke_failed` |

三条此前**同样只有一行 warning** ⇒ 同一款病灶 ⇒ 一并纳入 P7。

- 修法：`_run_turn` / `_run_deep_agent` 的返回契约从 `str` 改成
  `(答案, 降级记录)`，与父类**同形**。
  ⚠️ 这是**重写**父类方法 ⇒ 契约必须一起改：父类节点里是
  `answer, degradations = self._run_turn(...)` ⇒ 重写者还返回 `str` 的话，
  研究员员工一进节点就 `TypeError`（解包 str）⇒ 直接崩。
  ⇒ "重写者必须与父类同契约"这件事本身要有守卫（**AST** 扫返回注解）。
- 三条路径**各留一条**记录且 reason 可区分 ⇒ 排查者不用猜。
- ⭐ 守卫的 D8 从"只跑一条路径"改成**参数化覆盖三条** —— 只跑一条的话，
  "三条路径都留痕"只是注释里的愿望：另外两条不写记录，那条用例照样绿。

##### 一次**假红**：断言失败 ≠ 生产有 bug

第一次实跑，研究员路径的守卫红了：`degradations == []` ⇒ 看起来像
"生产没留痕"（P7 的病灶复发）。诊断脚本证明**生产代码是对的**（替身被调用
1 次、降级记录正确产出 `{'stage': 'tool_loop', 'reason': 'llm_unavailable',
'fallback': 'single_pass', 'error': 'RuntimeError'}`）⇒ 是 **pytest 环境**问题：

- `backend/tests/conftest.py::_reset_app_modules` 在**每个测试前**把
  `sys.modules` 里的 `app.*` **整个清掉**（防上一个测试的 fake state 污染下一个）；
- 守卫文件在**模块级** import 到的 `employees` 是**会被丢弃的旧模块对象**
  ⇒ `monkeypatch` 打在那份旧对象上 = **打空**；
- 被测代码在**调用时**解析全局名时拿到的是**新实例** ⇒ 真检索 / 真 MCP 工具
  被调到了（日志里能看到 graph_rag / weknora / milvus 的真调用）。

⇒ 修法：守卫**不在模块级** import 被测对象，改成每个测试**现取活模块**；
跨模块的替身还要注意**取模块的顺序**（先取 `employees`，再 import
`deep_employee` ⇒ 后者顶层 `from app.agents.employees import BaseEmployeeAgent`
才拿到**同一份**已被 monkeypatch 的模块）。

⭐ **通用判据（已写进 AGENTS.md §29④）**：断言失败时**先问"替身装上了吗"，
再问"生产对吗"** —— 顺序反了，就会把"测试写错了"当成"产品有 bug"去改产品
（本次差点把产品改回去）。
⭐ 鉴别法：日志里出现**真链路**的调用（真检索 / 真 MCP / 真网络）⇒
是"替身没装上"，不是"产品没走那条路"。

### 21.4 守卫与变异

- 新增守卫 **25 条**：`tests/agents/test_employee_prompt_single_source_guard.py`（13）
  + `tests/agents/test_tool_loop_degradation_visibility_guard.py`（**12**，
  P5/P7 核心 8 条 + 研究员路径 3 条 + 重写契约 1 条）。
- 变异登记 **+9 条**：
  ① P5/P7 核心 **+5**（注册表 129 → 134）；
  ② 研究员路径三条降级 + 重写契约 **+4**（135 → **139**；中间那 1 条是
  同伴会话登记的 `.ps1` 编码变异）。
  ⚠️ 重写契约那条是**纯静态**的：`deep_employee` 有
  `from __future__ import annotations` ⇒ 注解**不被求值** ⇒ 改注解不影响
  运行时 ⇒ 它证明的是"契约守卫"这条性质本身有效，不靠运行时巧合变红。
- 状态板 P5/P7 改为「✅ 已做」，对账判据从"字面量/字段存不存在"改成**行为**：
  P5 判据 = 拼出来的 prompt 里契约恰好一次；P7 判据 = **真的跑一遍**员工节点
  （`bind_tools` 必炸），看降级有没有落进侧车。

#### ⭐ 登记变异时踩到的坑：锚点带 `$` ⇒ 变异是**空操作**

新写的 5 条锚点都以 `$` 结尾（行尾锚定）⇒ 校验时**命中 0 次**。

- 根因：`.gitattributes` 规定 `*.py text eol=lf`，但**工作区**里随时可能是 CRLF
  （任何写盘的工具都可能改行尾）；而多行模式下 `$` 只在 `\n` 前匹配，
  中间那个 `\r` 就把锚点挡掉了。
- 危害：锚点 0 命中 ⇒ 那条变异是**空操作** ⇒ 它会以"守卫没抓到"的面目
  **静默消失**（AGENTS.md §24 的同族，但更隐蔽：空操作**不报错**）。
- 修法：锚点**不带行尾 `$`**（或 `\r?$`）；每次改完注册表都跑校验
  （命中数必须**恰好 1** + 替换后仍可编译 + 无重复登记）。
- ⭐ 顺带**发现并修掉了 4 条既有锚点的同类脆弱性** —— 它们当时正好命中 0 次，
  因为我改动的三个文件被写成了 CRLF ⇒ 已把那三个文件按 `.gitattributes` 归位 LF。
- ⚠️ 反向的同款坑：**校验脚本自己也会误报**。我的校验器把前端用例路径当成
  "相对仓库根"来查存在性 ⇒ 把同伴那条 `tests/virtualOffice.test.tsx` 报成
  "文件不存在"。而前端跑器的 `cwd` 就是 `frontend/` ⇒ 那条路径**相对 frontend/**
  解析 ⇒ 真实文件存在、那条变异**实跑里正常变红**。
  ⇒ 校验器的判据也要被质疑，别把它的结论当事实（这条已写进 AGENTS.md §29③）。

### 21.5 实跑结果

全部在**隔离副本**（`git worktree` 于 `.wtfe/`，detached 在提交态 `9aca00f`）里跑，
理由同 §20.1：副本的运行时路径全部指向临时目录（`SQLITE_PATH` 在副本内），
`MODELS_DIR` 指向本机真实的 `C:/vrstaff-data/models`（**不碰 `D:`**）。

| 项 | 命令 / 位置 | 结果 |
|---|---|---|
| 回归组 1（主套件） | `pytest tests/`（排除 learn/evaluation） | **2578 passed, 5 skipped**, 68 warnings, 856.72s (14:16) |
| 回归组 2（评估层） | `pytest tests/evaluation` | **102 passed**, 18.46s |
| 回归组 3（教学 L1-L2） | `pytest tests/learn_l1 tests/learn_l2` | **51 passed**, 28 warnings, 6.26s |
| 回归组 4（教学 L3-L5） | `pytest tests/learn_l3 tests/learn_l4 tests/learn_l5` | **168 passed**, 21.86s |
| E2E 离线档 | `pytest tests_e2e -m e2e --offline-llm` | **40 passed, 8 skipped** in 66.82s（8 个 skip 缺 Docker 的 Neo4j/Milvus，环境性） |
| 静态检查 | `ruff check`（本批改动的 5 个 .py） | **All checks passed** |
| 变异注册表自检 | 锚点命中数=1 + 替换后可编译 + 无重复登记 | entries=**140**, problems=**0** |
| 变异验证（全量） | `python scripts/dev/verify_e2e_catches_regressions.py` | ⭐ **rc=1**；**139 条变红 / 0 条仍绿 / 0 条跳过 / 1 条被误判成「守卫根本没跑」** ⇒ **这轮没通过**（那条其实红了 2 条真断言，是**分类**错了）⇒ 见 §22 |
| 本批守卫复跑（最终内容） | P5 13 + P7 12 + deep_employee 10 + 看板守卫 13 | **48 passed** |

四组回归合计 **2899 passed / 5 skipped / 0 failed**（5 个 skip 是既有的占位实现：
RAGAS 真 LLM 集成未配置，与本批无关）。

⚠️ **对账纪律**：上表的每一个数字都来自**同一个提交态**（`9aca00f`）。
⚠️ **第一轮实跑整轮作废**：它跑在 `6cc31a7`（本批的 `deep_employee` 修复与新增守卫
尚未提交）⇒ 提交态与最终代码对不上 ⇒ 数字没有意义 ⇒ **停掉重跑**。
⇒ **跨提交态的实跑结果一律不作数**（同 §20.5 的教训）。

⚠️ **提交态与最终提交的关系**：上表跑在 `9aca00f`；此后 7-M **改了产品代码**
（`observability/tracer.py` 的降级摘要形态 + 变异脚本的分类判据 + 前端降级栏）
⇒ **上表不是最终结论** ⇒ 最终数字见 **§22**（在同一棵树的最终提交态上重跑）。

⚠️ **变异全量里"部分覆盖"与"跳过"的口径**（同 §24）：本轮 0 条跳过
（CI 闸门 `^\[verify\] ℹ️ .*跳过` 命中 0）⇒ 140 条性质**全部**被验证；
"剥断言后仍绿"那一行属于**冗余断言分析**，不计入"守卫能红"那个断言的分子。

#### ⭐ 本批 4 条新变异**逐条**在"变红"名单里

```
[verify] ✅ 变异后变红: 研究员降级留痕守卫（LLM 取不到时退化为单趟却不留痕）
[verify] ✅ 变异后变红: 研究员降级留痕守卫（deepagents 工厂失败时不留痕）
[verify] ✅ 变异后变红: 研究员降级留痕守卫（deepagents invoke 失败时不留痕）
[verify] ✅ 变异后变红: 重写契约守卫（研究员的 _run_turn 返回注解不再是元组）
```

⇒ "守卫能红"这件事**不是**从注释里读出来的，是这一轮实跑**打印出来的**。

⚠️⭐ **这一轮（`9aca00f`）并没有通过 —— 它又抓出了一个新坑。**

上一轮实跑（副本 `.wt7j/`，提交态 `3550323`）的结论是「139 条全部变红」，
但**自审**时单条复核发现：其中**唯一一条带前端用例**的变异是**假红** ——
守卫一句断言都没执行（详见 §21.6）⇒ 那条守卫当时其实**什么也没证明**。
⇒ 修掉假红后在本提交态（`9aca00f`）重跑 ⇒ **rc=1**：
139 条变红，剩下 1 条被记成「❌ 变异**自身**把文件改坏了（守卫根本没跑）」。
⇒ 拆开看：**那条守卫真的红了 2 条断言**（真实 AssertionError），
分类却把它说成"守卫根本没跑" ⇒ **是分类错了**，不是守卫没抓住。
⇒ 根因是 7-L 的修法引入的**自撞**：哨兵 `[变异把文件改坏了]` 被放进
「全文扫描的标记词集合」，而**守哨兵的那个守卫**的失败输出里恰好有
这个常量的 repr（pytest 会打印）⇒ 它把自己判成"文件坏了"。
⇒ 修法与最终数字见 **§22**。

⇒ ⭐ **教训（连着两轮）**：「变异后变红」这个结论本身也需要**抽样单条复核**；
而且**修复本身也会引入新的假红/误判** ⇒ 每一轮修复都必须**再跑一遍全量**
才敢说"过了"。

### 21.6 ⭐ 自审时抓到的一个**假红**：变异脚本的「变异改坏了」判定曾**失明**

这一节是本批**自审**出来的：核「139/139 全部变红」时，我顺手**单条**复核了
注册表里**唯一一条带前端用例**的变异 ⇒ 发现它是**假红** —— 守卫一句断言
都没执行，却被记成「✅ 变异后变红」。

#### 现场（隔离副本实测，用脚本自己的 `_mutate` / `_run_vitest`）

变异：`frontend/src/components/OfficeDeskCard.tsx`
- 锚点：`^(\s+)const showPendingBadge = employee\.waiting_approval_count > 0 && !isPending$`
- 替换：`\1const showPendingBadge = false  # 变异: 等审批徽标被吞掉`

- ⭐ `#` 是 **Python 风格**的注释 ⇒ 在 **TypeScript** 里是**语法错误**
  ⇒ esbuild 转译失败 ⇒ vitest 收集到 **0 个用例** ⇒ 返回码非 0。
- vitest 实测输出：`Tests  no tests` / `Error: Transform failed with 1 error:` /
  `Syntax error "1"` ⇒ **守卫一句断言都没执行**。
- 而脚本按返回码判 ⇒ 记成「✅ 变异后变红」。

#### 第二个根因：框架的「改坏了」判定**只看尾部窗口**

`_run_vitest` 返回给调用方的是 `out[-800:]`（尾部窗口），而
`_is_broken_mutation` 判的就是这个窗口 ⇒ 标记词 `Transform failed` 落在
窗口**之外**时判定为 False：

| 判定输入 | `_is_broken_mutation` |
|---|---|
| 完整输出（1802 字符） | **True** |
| 尾部 800 字符（脚本实际用的） | **False** ⇐ 失明 |

⇒ 框架在这个场景**恰好失明** ⇒ 假红成立。

#### 修法（两处，各管一头）

① **条目层**：替换串必须是**该语言的合法语法** ⇒ `#` 改 `//`。
   改完实跑是**真断言红**：

```
❯ tests/virtualOffice.test.tsx (23 tests | 1 failed)
× ⭐ 多任务时两件事不互相吞 (R3.1) > 主状态执行中 + 存在等审批任务 → 扫动条**和**琥珀徽标同时在
→ Unable to find an element by: [data-testid="office-pending-it_support"]
```

② **框架层**：判定移到**跑器**里做（那时完整输出还在手上），结论用
   **哨兵前缀**到窗口上 ⇒ 调用方在窗口上也能判出来；判定抽成**纯函数**
   `_window_with_broken_flag()`（可被守卫直接断言，不必真的跑 vitest）。

#### 守卫与变异

- 新增 `backend/tests/test_mutation_broken_detection_guard.py`（5 条）；
- 变异登记 **+1**（注册表 139 → **140**）；
- ⭐ 已**实跑证明能红**：施加登记的那条变异 ⇒ **2 failed**（真实 AssertionError）。

#### ⭐ 顺带记一笔：**我自己的探针也犯了同一类错**

第一次证明「新守卫能红」时，我的探针判据是「pytest rc ≠ 0」⇒ 打印了
「✅ 守卫变红」—— 而那次 rc=4 是 **`file or directory not found`**（守卫文件
还没进副本）⇒ **守卫根本没跑**。⇒ 与脚本同款的三态判据是必须的：
**rc≠0 有三种含义**（守卫抓到了 / 守卫没跑 / 变异自己坏了），只有第一种
才叫「能红」。

⇒ ⭐ **通则（本批又一条）**：任何"跑一遍看返回码"的判定，都必须区分
**「没红」与「没跑到」**；**「守卫没跑」永远不能读成「守卫没抓到」**。
（这与 §21.3 的「先问替身装上了吗」同族：都是"失败"有多种含义。）

### 21.7 遗留与待办

- **P6 / P8 / P9 仍挂着**（见 §21.1 的理由）—— 下一批的候选。
- **降级摘要只在 `/api/traces` 可见，前端 trace 抽屉还没渲染它**
  （`TraceRunDrawer.tsx` 目前只渲染引用计数那一行）⇒ 后端契约已就位，
  UI 那一步留给前端批次（同伴正在改前端，避免写集冲突）。
- **员工自述文本少了一句**：`_system_block` 里那句"需要我实际执行时…"
  随重复副本一起删了 ⇒ `render_self_intro`（用户可见的自述）不再带这句。
  这是**有意的**（自述是给用户看的，模型指令不该混进去），但属于**用户可见文案变化**，
  已在 §21.2 记录。
- **黄金集基线未变**（本批不动 prompt 契约与检索行为）⇒ 评估门禁余量保持原样。
- **本批与同伴会话共用同一个工作区**（同伴在跑「虚拟办公室」与「脚本编码」两批）：
  ⇒ ① 实跑一律放**隔离副本**，不在主工作区跑（主工作区随时可能被别人改到一半）；
  ⇒ ② 提交只 `git add` **自己的**文件（绝不 `git add -A`），
  提交前先 `git log -1` 看有没有别人的新提交；
  ⇒ ③ 共享文件 `backend/scripts/dev/verify_e2e_catches_regressions.py` 双方都在改
  ⇒ 每次改完都跑注册表校验（命中数恰好 1 + 替换后可编译 + 无重复登记）。
  ⚠️ 实测撞到过一次：同伴的变异验证**正在共享工作区里改文件**（`office.py` 一度
  处于变异态）⇒ 那段时间在主工作区跑的任何测试，结论都不可信。
- 仍未决（老账，同 §20.6）：百炼 key 吊销/轮换、git history 是否 rewrite、
  `%TEMP%\vrstaff_*` 与 `.wt7e_run/` 手动删除、`D:\vrstaff-data` 旧副本清理。

### 22. 批次 7-M：把降级摘要接到**人眼前**，并修掉一个会**报错信息**的隐患

7-L 把降级写进了 span meta，但**前端一个消费者都没有** ⇒ 降级只到 API 层 ⇒
「可计算」不是「看得见」（7-I 的同款教训）。

本批把最后一环接上；接的过程中挖出两个隐患 —— 一个会**报错信息**，
另一个让**判据自己踩自己埋的雷**。

#### 22.1 ⭐ 挖出来的隐患：两个平行数组被当成了配对信息

7-L 给 span meta 的降级摘要是两个**扁平数组**：

```
degradation_stages:  ["tool_loop", ...]
degradation_reasons: ["bind_tools_failed", ...]
```

且两者是**各自独立**产出的（`stages.append(stage)` 与 `reasons.append(reason)` 各写各的）。

⇒ 一条**只有 reason 没有 stage** 的记录，会让 `reasons` 比 `stages` 长 1
⇒ 下游 `zip(stages, reasons)` 就是**张冠李戴**：

| 原始记录 | 扁平数组 | zip 之后 | 真相 |
|---|---|---|---|
| `{stage: "", reason: "orphan_reason"}` | stages=1 条 | `{"stage": "tool_loop", "reason": "orphan_reason"}` | 这条**没有阶段** |
| `{stage: "tool_loop", reason: "bind_tools_failed"}` | reasons=2 条 | （被截断丢弃） | 这条才是工具循环 |

⇒ 前端会报「工具循环降级」，实际发生的是「一条没标阶段的降级」
⇒ **排查者被带偏** —— 这正是「降级看得见」的**反面**：看见了，但看见的是错的。

**修法（两头都改）**

- **后端**（`observability/tracer.py::_degradation_meta`）：**逐条**产出配对记录
  `degradation_entries: [{stage, reason}]`；两个扁平数组改为**由它派生**
  （只用于聚合统计，**不许**拿来配对）；
  `degradation_count` 改为数**记录条数**（原先数 stage 条数 ⇒ 少报）。
- **前端**（`frontend/src/degradations.ts`）：**只**从配对记录读；
  库里**已存**的旧行没有这一项 ⇒ 退化成「两栏分列」，**绝不硬配**。

⇒ ⭐ **通用化写进 AGENTS.md §30①**：凡是要「两两对应」的信息，
就必须以**配对形态**落库/落盘 —— 两个平行数组只在「只做集合统计」时才安全。

#### 22.2 前端：降级这一栏真的渲染出来了

- `frontend/src/degradations.ts`（新，纯模块）：码表 + `degradationSummary()` + `degradationText()`；
- `frontend/src/components/TraceRunDrawer.tsx`：新增降级栏
  （每条降级**各自**一行；条数用**后端给的** count —— 前端不自己数）；
- ⭐ 未知码**原样显示**（前端不许猜一个不存在的降级原因）。

⇒ 「工具循环降级后答案看起来完全正常、而这一轮一个工具都没调」这个症状，
从此在抽屉里有据可查。

#### 22.3 顺带修掉的两处「白卡涂白＝隐形」

`TraceRunDrawer` 的引用横幅、`DocumentPreview` 的错误框与代码块，
此前都用 `var(--bg-subtle)` 当凹陷面 —— 浅色主题下它是白（`#FFFFFF`），
而抽屉/面板底**也是白** ⇒ **底色等于没画**（只剩一根发丝边）。
改用 `var(--bg-hover)`（`styles/tokens.css` 纪律 2 早就写明「代码块/次级面板用它」）。

#### 22.4 ⭐⭐ 7-L 的**重跑**又抓出一个新坑：判据不许扫全文

7-L 在提交态 `9aca00f` 上的重跑**没通过**（`rc=1`）：140 条变异里 **139 条变红**，
剩下 1 条被记成「❌ 变异**自身**把文件改坏了（守卫根本没跑）」。

⇒ 拆开看：**那条守卫真的红了 2 条断言**（真实 AssertionError），
分类却把它说成「守卫根本没跑」⇒ **是分类错了**，不是守卫没抓住。

⇒ **根因（自撞）**：7-L 的修法给窗口加了个哨兵 `[变异把文件改坏了]`，
并把它放进「**全文扫描**的标记词集合」—— 而**守哨兵的那个守卫**，
pytest 会把**常量的 repr** 一并打进失败输出：

```
E    +  where '[变异把文件改坏了]' = vm._BROKEN_SENTINEL
```

⇒ 它把自己判成「文件坏了」⇒ **自己踩了自己埋的雷**。

⇒ **修法（三条同时做，缺一不可）**

1. 哨兵**只靠前缀**判定（`out.startswith(...)`），**不做全文扫描**
   —— 哨兵是**跑器自己加的前缀**，不是证据；
2. 判据**先看跑器自己的失败计数摘要**
   （pytest `2 failed, 300 passed` / vitest `Tests  1 failed | 22 passed`）
   ⇒ 有失败计数 ⇒ 就是**守卫红了**，哪怕断言文案里出现了标记词；
3. 分判抽成**纯函数** `_classify_mutation(failed, out) -> "broken"|"red"|"green"`。

⇒ ⭐ **通则写进 AGENTS.md §30④**：凡是「靠输出里的某个词」下判据的工具，
都必须问一句「这个词会不会出现在**我自己的断言/日志**里」—— 会的话，它就是一颗雷。
（**我的探针也犯了同款**：第一版判「这条能红」时扫输出找标记词，
把一条**真断言红**判成「变异自己坏了」⇒ 复用产品里的那个纯函数才是正解。）

#### 22.5 守卫与变异

| 守卫 | 条数 | 守的是 |
|---|---|---|
| `backend/tests/observability/test_degradation_pairing_guard.py` | 7 | 配对记录逐条来自原始记录（不许 zip 扁平数组）；count 数记录不数 stage；没有降级时不出现降级字段 |
| `frontend/tests/traceDegradation.test.tsx` | 11 | 条数用后端给的；旧行长度不等**不许配对**；未知码原样显示；没有降级**不渲染**这一栏；白面容器里不许出现 `var(--bg-subtle)` |
| `backend/tests/test_mutation_broken_detection_guard.py`（重写） | 8 | 哨兵只靠前缀判定；断言文案里的标记词不得误判；端到端「文件坏了」必须被分类成 `broken` |

变异登记 **+6**（注册表 140 → **146**）：

```
[verify] ✅ 变异后变红: 降级配对守卫（配对记录退回扁平数组 zip ⇒ 张冠李戴）
[verify] ✅ 变异后变红: 降级可见性守卫（前端不再渲染降级这一栏）
[verify] ✅ 变异后变红: 降级前端配对守卫（旧行也硬配扁平数组 ⇒ 张冠李戴）
[verify] ✅ 变异后变红: 变异分类守卫（不再按前缀判'文件坏了' ⇒ 假红复活）
[verify] ✅ 变异后变红: 变异分类守卫（不再先看失败计数 ⇒ 断言文案里的标记词又会被当真）
[verify] ✅ 变异后变红: 变异分类守卫（哨兵又被放回'坏了'的标记词集合）
```

⭐ 六条都**实跑证明能红**（用脚本自己的 `_mutate` + `_run_tests` 逐条跑，
并逐字节校验还原）；其中「配对退回 zip」抓到的是
`{'stage': 'tool_loop', 'reason': 'orphan_reason'}` —— **张冠李戴本身**。

#### 22.6 实跑结果

全部在**隔离副本**（`git worktree` 于 `.wtfm/`，detached 在提交态 `2721e7f`）里跑，
理由同 §20.1：副本的运行时路径全部指向副本内的临时目录，
`MODELS_DIR` 指向本机真实的 `C:/vrstaff-data/models`（**不碰 `D:`**），
`frontend/node_modules` 用 **junction** 指向真身（否则 vitest 直接 MODULE_NOT_FOUND）。

| 项 | 命令 / 位置 | 结果 |
|---|---|---|
| 回归组 1（主套件） | `pytest tests/`（排除 learn/evaluation） | **2588 passed, 5 skipped, 66 warnings in 909.53s (0:15:09)** |
| 回归组 2（评估层） | `pytest tests/evaluation` | **102 passed in 21.22s** |
| 回归组 3（教学 L1-L2） | `pytest tests/learn_l1 tests/learn_l2` | **51 passed, 28 warnings in 7.05s** |
| 回归组 4（教学 L3-L5） | `pytest tests/learn_l3 tests/learn_l4 tests/learn_l5` | **168 passed in 22.86s** |
| E2E 离线档 | `pytest tests_e2e -m e2e --offline-llm` | **40 passed, 8 skipped in 69.75s (0:01:09)**（skip 是缺 Docker 的 Neo4j/Milvus，环境性） |
| 静态检查 | `ruff check app/ tests/ scripts/` | **All checks passed** |
| 前端类型检查 | `npx tsc --noEmit` | **0 errors** |
| 前端测试 | `npx vitest run` | **Test Files  40 passed (40) / Tests  379 passed (379)**（含 7-M 新增的 `traceDegradation.test.tsx` 11 条） |
| 变异注册表自检 | 锚点命中数=1 + 替换后可编译 + 用例文件存在 | entries=**146**, problems=**0** |
| 变异验证（全量） | `python scripts/dev/verify_e2e_catches_regressions.py` | **rc=0**；**146 条变红 / 0 条仍绿 / 0 条「自身改坏」/ 0 条跳过** |
| 本批守卫复跑（最终内容） | P5 13 + P7 12 + deep_employee 10 + 看板守卫 13 + 哨兵守卫 8 + 配对守卫 7 | **63 passed, 1 warning in 19.03s** |

四组回归合计 **2909 passed / 5 skipped / 0 failed**。

⚠️ **对账纪律**：上表每一个数字都来自**同一个提交态**（`2721e7f`）；
此后**只**改了报告（§22.6）⇒ **产品代码逐字未变** ⇒ 上述结论对最终提交同样成立。

⭐ **这一轮特别值得记的**：变异段 **rc=0**、**146 条全红 / 0 条仍绿 / 0 条自身改坏** ——
而上一轮（`9aca00f`）正是**卡在这最后一条**上（被误判成"自身改坏"⇒ rc=1）。
⇒ 分类判据修好之后，那条「哨兵」守卫也终于被**正确记成"守卫能红"**。

### 23. 批次 7-O：把「锚点写错」从**静默跳过**变成一条会红的常驻守卫（2026-10-23）

> ⚠️ **批次号更正**：本批的**代码提交** `5176076` 的提交信息里写的是「批次 7-N」——
> 那时同伴的办公室批次（也是 7-N）尚未落库，两个批次**撞号**了。
> 办公室那批从 2026-10-22 就在进行（更早）⇒ **本批以 7-O 为准**，
> 代码提交信息**不改**（不重写已提交历史），以本文与 CHANGELOG 的 7-O 为准。

同伴的虚拟办公室场景化提交（`6b554a5`）落地之后，本会话做了一次**对账**：
把「别人提交的字节」当成**待审的代码**重新过一遍守卫与变异基线。
查出两处**没人看着**的缺口 —— 一处会让 CI 闸门红而没人知道原因，
一处会让最贵的几条前端守卫**永远绿**；
顺带在自查时揪出**我自己引入的一处真回归**（§23.5：会让 CI 直接崩）。

#### 23.1 ⭐ 缺口①：锚点命中 0 次 ⇒ 静默跳过

同伴新增的「办公室场景守卫（给排队态挂上循环动画）」，锚点写成：

```python
r"^([ \t]+)badgeSuffix === 'pending' \? ' office-badge-breathe' : '',$"
```

而代码里是（`frontend/src/components/OfficeDesk.tsx:130`）：

```tsx
badgeSuffix === 'pending' ? 'office-badge-breathe' : '',
```

⇒ **引号后多了一个空格** ⇒ 锚点**命中 0 次**
⇒ 该条被判成「本 checkout 不适用」而**跳过**
⇒ 症状（「一切正常」）与「变异写错了」**完全一样**，没有任何报错
⇒ CI 的「0 跳过」闸门会红，但**没人知道是哪一条**。

⚠️ 替换串里那个空格也得一起去掉：类名带前导空格时
`classList.contains('office-badge-breathe')` 仍为 false
⇒ 守卫会**看不见**这次变异 ⇒ 变成「改了但仍绿」。

#### 23.2 ⭐ 缺口②：办公室「数据通路」的守卫一条变异都没有

场景化之后前端守卫分成两份（同伴自己在文件头写明了分工）：

| 文件 | 守的是 |
|---|---|
| `frontend/tests/officeScene.test.tsx`（27 条） | 画面语义：四态在场景里长什么样、房间零件、样式与动效纪律 |
| `frontend/tests/virtualOffice.test.tsx`（14 条） | 数据与并发：拉得到/拉不到、过期响应、抽屉竞态、轮询语义 |

而 7-M 的注册表（146 条）里**没有任何条目指向 `frontend/src/stores/office.ts`**
⇒ 「过期响应丢弃」「抽屉竞态」「轮询幂等」「详情失败记 error」这几条最贵的守卫，
把实现删掉**一条都不会红**。

补 **7 条**变异（注册表 150 → **157**；第 8 条见 §23.7 ——
把**校验器自己**也纳入基线 ⇒ 最终 **158**）：

| # | 变异 | 它破坏的性质 | 被哪条守卫抓到 |
|---|---|---|---|
| 1 | 概览的过期响应不再丢弃 | 慢响应覆盖新状态 ⇒ 员工状态「倒着跳回去」 | 「过期响应被丢弃」 |
| 2 | 详情竞态守卫反转 | 抽屉里的详情显示成别人的 | 「详情竞态」 |
| 3 | 不再校验 `employee_id` | A 的数据顶着 B 的标题 | 「详情 employee_id 对不上」（**新增**） |
| 4 | 轮询不再幂等 | 视图反复挂载 ⇒ 堆出 N 个定时器 ⇒ 请求量翻 N 倍 | 「startPolling 幂等」 |
| 5 | `stopPolling` 不清计时器 id | 停了之后轮询**再也不回来**，无任何报错 | 「stopPolling 之后再 start 会重新建一个」 |
| 6 | 详情失败不再记 error | 取不到被演成「这个人没任务」 | 「详情失败 → 记 error」 |
| 7 | `unknown` 态没有文案 | 界面上是一块空白 | 「work_state 的文案表覆盖全部取值」 |

⚠️ **锚点必须唯一**：命中 2 次也是问题 ——
「变异落到哪一处全靠谁先出现」＝ 不可复现。
第 1/2 条都踩到（`seq !== overviewSeq` 在 `try` 与 `catch` 各一处）⇒ 用**前瞻**锁定，
且前瞻要允许**跨过注释行**。

#### 23.3 顺带补上一条**没人守**的防线，并修掉它的后果

`stores/office.ts` 里「返回的员工不是我要的那个」这条分支原先只 `return`：

```ts
if (detail.employee_id !== employeeId) return
```

⇒ `loadingDetail` 永远停在 true ⇒ **抽屉转个不停**
⇒ 而「转个不停」既不像「没这个人」也不像「出错」
⇒ 补 `set({ loadingDetail: false })` + 一条守卫。

（这条分支是**防御性**的 —— 后端保证返回的就是请求的那个人 ——
但正因为罕见，它的后果才最容易被忽略：少一行 `set` 就是「界面永远在转」。）

#### 23.4 ⭐ 新增常驻守卫：让「清单本身」也进守卫范围

`backend/tests/test_mutation_registry_guard.py`（**8 条**）：

- **R1** 真清单必须健康（跑脚本自带的 `--check-anchors`）：
  锚点**恰好命中 1 次** / 目标文件在 / 用例文件在 / `.py` 替换后仍能编译；
- **R2** ⭐ **反向自检**：造一条坏条目（锚点打空 / 打重 / 目标缺失 / 用例缺失 / 改出语法错）
  ⇒ 必须报出问题；造一条好条目 ⇒ 必须**不**报
  ⇒ 判据自己坏了它会红，而不是永远绿；
- **R3** 清单必须仍是**字面量列表**（下一节那道 CI 依赖它）。

脚本新增两个模式：

| 模式 | 用途 |
|---|---|
| `--check-anchors` | 只校验清单本身，**不跑测试**（给常驻守卫调） |
| `--only=<子串>` | 只跑子集（证明单条能红用） |

⚠️ 子集模式的结论**不许**说「全部」⇒ `_render_conclusion` 加 `subset_label`，
子集结论**自己声明是子集** —— 否则没跑的那些守卫会被说成「也证明了」= claim > evidence。

⭐ 这道检查**当场抓到了我自己两处漂移**：前瞻没算上中间的注释行 /
被改形态的那一行没同步 ⇒ 这正是静默跳过**抓不到**的那类错。

#### 23.5 ⭐⭐ 顺带修掉一个**我自己引入的真回归**（CI 会崩）

上一笔（`5176076`）给 `--only` 加子集过滤时，做法是把 `BEHAVIOR_MUTATIONS`
**重新赋值**成一个 ListComp。看着无害 —— 但：

```yaml
# ci.yml「Report mutation registry size」
for t in getattr(node, "targets", []):
    if isinstance(t, ast.Name) and t.id in {"BEHAVIOR_MUTATIONS", "TEST_MUTATIONS"}:
        print(f"[ci] registry {t.id} = {len(node.value.elts)}")
```

⇒ 名单被重新赋值 ⇒ `node.value` 是 ListComp ⇒ **`.elts` 是 AttributeError**
⇒ **CI 那一步直接崩** ⇒ job 红在「报告条数」上
⇒ **真正的变异验证根本没开始**
⇒ 而症状（CI 红）完全看不出是「名单被改了形态」。

⇒ 修法：**改变量形态，不改工具**
- 名单 `BEHAVIOR_MUTATIONS` / `TEST_MUTATIONS` **保持字面量列表**；
- 过滤结果另起名字 `_BEHAVIOR_MUTATIONS_SELECTED` / `_TEST_MUTATIONS_SELECTED`；
  ⚠️ 新名字里**必须含** `BEHAVIOR_MUTATIONS` —— 结论段的守卫
  （`test_mutation_conclusion_guard.py`）是按 for 循环 iterator 的**子串**判作用域的
  ⇒ 改名会把它误判成 TEST 作用域 ⇒ 守卫反而红；
- 执行循环与 `total_behavior` 改用选中后的名单；
  「目标文件是否存在」的预检与「清单覆盖度」仍用**全量**名单 ——
  子集运行里报「这些守卫没进清单」是**截断产物**，不是生产缺口
  （AGENTS.md「别拿探针/截断输出当生产事实」）；
- 并把这条依赖**钉成守卫**（§23.4 的 R3）。

⭐ **同一个坑当天先在 TEMP 校验器上崩过一次** ⇒ 我当时只修了**工具**，
没意识到**CI 步骤也依赖同一形态** ⇒ 那一次修的才是根因。
⇒ 泛化：**改变量形态前先问「还有谁按这个形态读它」**；
公共数据（清单 / 注册表 / 配置表）要当**公共接口**对待。

#### 23.6 ⭐ 顺带一条纪律：变异脚本优先在隔离副本里跑

本批我**犯过一次**：在**主工作区**跑 `--only` 探针，脚本正在原地改
`frontend/src/stores/office.ts` ⇒ 我 `git diff` 时看到的是
`if (seq === overviewSeq) return  // 变异: …` ——
**变异态**就在我的提交窗口里，差一步就提交进去。

⇒ **提交前必须逐字看自己那几个文件的 diff**（文件名会变，但内容是别人的）；
⇒ **变异验证只在隔离副本（worktree）里跑** ——
主工作区跑 ⇒ 一旦被硬杀（Windows 上 `task_stop` 是硬杀，Python 的 `finally` 不执行）
变异态就**留在**工作区。

（AGENTS.md「跑变异脚本前后的工作区纪律」讲的是**在主工作区跑**时的留底/还原/复核；
本条是**更优先**的做法 —— 能用副本就别在主工作区跑。）

#### 23.7 守卫与变异

| 守卫 | 条数 | 守的是 |
|---|---|---|
| `backend/tests/test_mutation_registry_guard.py`（新） | 8 | 清单健康（锚点恰好 1 次 / 目标在 / 用例在 / 替换后能编译）+ **反向自检**（判据坏了要红）+ 清单仍是**字面量列表**（CI 依赖它） |
| `frontend/tests/virtualOffice.test.tsx`（+1） | 15 | 详情 `employee_id` 对不上 ⇒ 绝不落到抽屉里；且**必须把 loading 收掉** |

变异登记 **+8**（注册表 150 → **158**）：

```
[verify] ✅ 变异后变红: 办公室数据通路守卫（概览的过期响应不再丢弃）
[verify] ✅ 变异后变红: 办公室数据通路守卫（详情的竞态守卫反转）
[verify] ✅ 变异后变红: 办公室数据通路守卫（详情不校验 employee_id ⇒ A 的数据顶着 B 的标题）
[verify] ✅ 变异后变红: 办公室数据通路守卫（轮询不再幂等 ⇒ 视图反复挂载会堆出 N 个定时器）
[verify] ✅ 变异后变红: 办公室数据通路守卫（stopPolling 不清计时器 id ⇒ 之后再 start 建不出来）
[verify] ✅ 变异后变红: 办公室数据通路守卫（详情失败不再记 error）
[verify] ✅ 变异后变红: 办公室数据通路守卫（unknown 态没有文案 ⇒ 界面上是一块空白）
[verify] ✅ 变异后变红: 注册表自检守卫（清单有问题时不再报 ⇒ 锚点写错又退回静默跳过）
```

⭐ 八条都**逐条实跑证明能红**：
前七条用子集跑（基线绿 → 变异后红，结论自报「子集」），
第八条（把**校验器自己**纳入基线）同样实跑变红。

⚠️ 第八条不是凑数：把那个 `problems.append(...)` 去掉，
校验器就会对**任何**坏条目说「没问题」⇒ 本批修的那个坑原地复活，
而且**没人看得出来**。同时它也让新守卫文件**不再**出现在
「尚未进变异清单」里（否则那条提示对它是**假信号**）。

#### 23.8 实跑结果

全部在**隔离副本**（`git worktree` 于 `.wto/`，detached 在提交态 `4ed8a1a`）里跑，
理由同 §22.6：副本的运行时路径全部指向副本内的临时目录，
`MODELS_DIR` 指向本机真实的 `C:/vrstaff-data/models`（**不碰 `D:`**），
`frontend/node_modules` 用 **junction** 指向真身（否则 vitest 直接 MODULE_NOT_FOUND）。

| 项 | 命令 / 位置 | 结果 |
|---|---|---|
| 回归组 1（主套件） | `pytest tests/`（排除 learn/evaluation） | **2596 passed, 5 skipped, 67 warnings in 1010.93s (0:16:50)** |
| 回归组 2（评估层） | `pytest tests/evaluation` | **102 passed in 23.02s** |
| 回归组 3（教学 L1-L2） | `pytest tests/learn_l1 tests/learn_l2` | **51 passed, 28 warnings in 6.48s** |
| 回归组 4（教学 L3-L5） | `pytest tests/learn_l3 tests/learn_l4 tests/learn_l5` | **168 passed in 20.47s** |
| E2E 离线档 | `pytest tests_e2e -m e2e --offline-llm` | **40 passed, 8 skipped in 66.76s (0:01:06)** |
| 前端类型检查 | `npx tsc --noEmit` | **0 errors** |
| 前端测试 | `npx vitest run`（副本内） | **Test Files 41 passed (41) / Tests 398 passed (398)** |
| 变异注册表自检 | `--check-anchors`（锚点恰好 1 次 / 目标在 / 用例在 / 替换后能编译） | entries=**158**, problems=**0** |
| 变异验证（全量） | `python scripts/dev/verify_e2e_catches_regressions.py` | **rc=0**；**158 条变红 / 0 条仍绿 / 0 条「自身改坏」/ 0 条跳过** |
| 本批守卫复跑（最终内容） | 注册表自检 8 + 结论段 13 + 哨兵 8 + 还原范围 + 配对 7 + P5 13 + P7 12 + deep_employee 10 + 看板 13 | **96 passed, 1 warning in 21.45s** |

⚠️ **对账纪律**：上表每一个数字都来自**同一个提交态**（`4ed8a1a`）；
本次实跑**中途作废过一次** —— 起因是发现「名单被改成 ListComp ⇒ CI 的
『报告条数』那一步会 AttributeError 崩掉」这个我自己引入的真回归，
修完（`4ed8a1a`）**重建副本重跑**，不复用任何跨提交态的旧数字。

⭐ 这一轮的两个新数字：
- 变异清单从 **150 → 158** 条，且**0 条跳过**
  ⇒ 「锚点写错 ⇒ 静默跳过」这个洞从此有 `--check-anchors` + 常驻守卫兜着；
- 守卫文件 `tests/test_mutation_registry_guard.py` **自己也进了变异基线**
  ⇒ 「校验器坏了」也有变异证明它会红。

四组回归合计 **2917 passed / 5 skipped / 0 failed**
（比 7-M 的 2909 **正好多 8 条** —— 本批新增的 8 条注册表守卫，算术自洽）。

#### 23.9 遗留与待办

- **批次号撞车**：代码提交 `5176076` 的信息写的是「7-N」，与同伴的办公室批次撞号；
  已按上文更正为 **7-O**，代码提交信息不改（不重写已提交历史）。
- **同伴那批的 `virtualOffice.test.tsx` 仍有一批守卫没有对应变异**：
  「概览失败 → 显式错误态」「degraded 横幅」「空名册空态」「点击工位 → 抽屉」
  「键盘可达」这 5 条目前**没有**变异条目证明它们能红 ⇒ 已登记为下一批的候选。
- **`stores/office.ts` 的 `stopPolling` 语义**：`clearInterval` 之后必须把
  `pollTimer` 置回 `null`（已由新增守卫钉住）。
- 下一批的候选（**需要用户拍板**）：P6（改 supervisor 系统提示词，会挪黄金集基线）/
  P8（拓扑改动）/ P9（改检索融合行为）。

### 24. 批次 7-P：办公室「页面层」的 5 条守卫进变异基线（2026-10-23）

用户拍板：下一批做**零风险**的那一件 —— 把同伴 7-N 场景化之后
`tests/virtualOffice.test.tsx` 里**页面层**的守卫补进变异基线
（7-O 补的是「数据通路」那一半）。

#### 24.1 ⭐ 缺口是怎么藏住的：「覆盖度自检是**文件级**的」

- 7-N 把前端守卫分成两份（同伴在文件头写明了分工）：

  | 文件 | 守的是 | 7-O 后的变异条目数 |
  |---|---|---|
  | `frontend/tests/officeScene.test.tsx`（27 条） | 画面语义：四态载体、房间零件、样式与动效 | 5 |
  | `frontend/tests/virtualOffice.test.tsx`（15 条） | 数据与并发 + 页面层 | 7 |

- ⇒ 页面层那几条（概览失败错误态 / degraded 横幅 / 空名册空态 / 点击工位→抽屉 / 键盘可达）
  **一条都没有对应条目** ⇒ 把实现删掉**一条都不会红**。

- 而自检工具 `_check_registry_freshness()` 报的是**文件级**：
  「这个守卫文件在清单里出现过没有」⇒ `virtualOffice.test.tsx` 出现过（7 条引用）
  ⇒ 自检报「已覆盖」⇒ **同文件里没被引用的那几条，它看不见**。

- ⇒ ⭐ 通则：**粒度不够，检测就是假的** —— 覆盖度自检的粒度必须**对齐**要证明的粒度。
  判据要问「**这条守卫本身**被哪条变异条目证明过？」，
  而不是「**这个文件**在清单里出现过吗？」

- ⚠️⚠️ **同伴记的「5 条」是「主题级」计数；按 `it()` 级实测是 7 条**
  （degraded 横幅一个主题拆成 **2 条** `it()`：摆出横幅 / 健康时不摆；
  另有 **2 条排序**断言不在页面层主题里）。
  ⇒ **谈覆盖度必须先说清按什么粒度数** —— 主题级会**系统性少报**。
  （这条数字口径的纠正，由 §24.5 的**逐用例矩阵**给出，见下。）

#### 24.2 补的 6 条变异（对应 5 条守卫）

| # | 变异 | 它破坏的性质 | 被哪条守卫抓到 |
|---|---|---|---|
| 1 | 概览失败不再走显式错误态（`error && employees.length === 0` → `> 0`） | 失败被说成「没人」（另一种谎报） | 「概览失败 → 显式错误态」 |
| 2 | 降级横幅的显示条件反转（`degraded &&` → `!degraded &&`） | 降级时不摆横幅 / 健康时反而摆 | 「degraded → 摆出横幅」+「健康状态下没有降级横幅」 |
| 3 | 横幅文案不再说「状态未知」 | 横幅还在，但它开始**撒谎** | 「degraded → 明说状态未知」 |
| 4 | 空名册文案不再是「名册里还没有员工」 | 「没人」与「出错」分不清 | 「空名册 → 空态文案」 |
| 5 | 点击工位不再打开抽屉（`onOpen={selectEmployee}` → 空函数） | 主交互失效，而页面看起来一切正常 | 「点击工位 → 打开抽屉」 |
| 6 | 工位不再可键盘聚焦（`tabIndex={0}` → `-1`） | 键盘用户**根本走不到**工位（鼠标照常可用 ⇒ 鼠标测试看不见） | 「键盘可达」 |

#### 24.3 ⭐ JSX 里 `//` 注释的三个位置，容错度**实测**过（2026-10-23）

⚠️ **先纠正一处口误**：本节初稿写的是
「JSX 属性表里写 `// 注释` ⇒ 非法语法 ⇒ esbuild 转译失败 ⇒ 假绿」。
**实测证明那是错的** —— esbuild 对属性表里的 `//` 注释**照收不误**
（丢弃注释、转译 `exit 0`）⇒ 既**不会**转译失败，也**不会**造成假绿。
⇒ 下面几条都是**实测**结果，不是推断（实测方式见 §24.3.1）。

1. **JSX 文本节点里写 `// 注释` ⇒ 它会被当字面量渲染出来**
   （实测：esbuild 输出的 children 就是字符串 `"// 变异: …"`）
   ⇒ 界面上多出一串「// 变异: …」⇒ 替换串在文本节点里**只能给纯文本**。
2. **JSX 属性表里写 `// 注释` ⇒ 合法**（实测 `exit 0`，注释被丢弃）
   ⇒ **不会**假绿；但代价是注释**不会留在产物里**
   ⇒ 事后看 diff **看不出痕迹** ⇒ 排查变难。
3. **JSX 表达式容器 `{…}` 里的 JS**（`{cond && (` 之后）⇒ 那里就是**普通 JS**，
   `//` 照常可用 ✅。

| 位置 | 能带 `//` 注释吗 | 实测结果 |
|---|---|---|
| 普通 JS 语句（函数体、`if` 行） | ✅ 可以 | 正常 |
| JS 表达式容器 `{…}` 里的 JS | ✅ 可以 | 正常 |
| JSX 文本节点 | ❌ 会**渲染**出来 | children 变成字面量 |
| JSX 属性表 | ✅ 合法（但痕迹消失） | 注释被丢弃，`exit 0` |

⚠️ 真正的「假绿」防线**不在替换串的写法上**，而在脚本的**三态判定**：
`_classify_mutation()` 靠 `_BROKEN_SENTINEL` 把
「变异把 `.tsx` 改坏 ⇒ 收集期就炸 ⇒ 守卫一句断言都没执行」
与「断言失败 ⇒ 守卫真的能红」**分开** ⇒ 前者会被记成
「变异**自身**把文件改坏了」，**不算**「守卫能红」。
（`_mutate()` 只对 `.py` 做 `compile()` 语法预检；`.tsx` 靠这一层兜住。）

⇒ 另附一条写锚点的经验：**锚点里遇到中文全角引号 ⇒ 用 `.` 吃掉它**
（逐字转义既难读又易错，打错一个字符就是「命中 0 次」的静默跳过）。

##### 24.3.1 实测方式（可复现）

```bash
# 属性表里写 // 注释 —— 实测: 正常输出, exit 0, 注释被丢弃
esbuild <file>.tsx
# 文本节点里写 // 注释 —— 实测: children 变成字符串 "// 变异: …"
esbuild <file>.tsx
```

⇒ 已写进 AGENTS.md §32② 的表。

#### 24.4 锚点一次命中

`--check-anchors` ⇒ **164 条，锚点全部恰好命中 1 次**
（6 个新锚点**一次写对**，没走「打错 → 静默跳过」的弯路 ——
上一批刚把这类洞堵上，这批就直接受益了）。

#### 24.5 实跑结果

全部在**隔离副本**（`git worktree` 于 `.wtp/`，detached 在提交态 `e4c0a8e`）里跑。

| 项 | 命令 / 位置 | 结果 |
|---|---|---|
| 回归组 1（主套件） | `pytest tests/`（排除 learn/evaluation） | **2596 passed, 5 skipped, 68 warnings in 899.89s (0:14:59)** |
| 回归组 2（评估层） | `pytest tests/evaluation` | **102 passed in 19.07s** |
| 回归组 3（教学 L1-L2） | `pytest tests/learn_l1 tests/learn_l2` | **51 passed, 28 warnings in 6.71s** |
| 回归组 4（教学 L3-L5） | `pytest tests/learn_l3 tests/learn_l4 tests/learn_l5` | **168 passed in 21.40s** |
| E2E 离线档 | `pytest tests_e2e -m e2e --offline-llm` | **40 passed, 8 skipped in 64.37s (0:01:04)** |
| 前端测试（副本内） | `npx vitest run` | **Test Files 41 passed (41) / Tests 398 passed (398)** |
| 前端类型检查 | `npx tsc --noEmit` | **0 errors** |
| 变异注册表自检 | `--check-anchors` | entries=**164**, problems=**0** |
| 变异验证（全量） | `python scripts/dev/verify_e2e_catches_regressions.py` | **rc=0**；**164 条变红 / 0 条仍绿 / 0 条「自身改坏」/ 0 条跳过**（CI 闸门命中 **0** 行）；变异段 **20:21:01 → 20:58:29** |
| ⭐ 本批新增的 6 条 | 「办公室页面守卫（…）」 | **6 / 6 条变红** |
| 守卫复跑（收尾） | `pytest <守卫清单>` | **96 passed, 1 warning in 21.52s** |

##### ⭐ 逐用例（`it()` 粒度）覆盖矩阵 —— **实测**，不是推断

> 注册表里的每条变异只记「哪个**文件**里的守卫应该变红」⇒ 粒度是**文件级**。
> 要回答「**这一条**断言被哪条变异证明过」，只能**把每条前端守卫类变异真的施加一遍**
> → 跑 vitest 的 **json reporter** → 读出**具体哪几个 `it()` 变红** ⇒ 得到「用例 × 变异」矩阵。
> 本轮施加 **164 条里的前端守卫类 20 条**，**0 条失败**。
> ⚠️ 自检：每个文件的**源码 `it()` 数**必须与 vitest 报的用例数相等，不等即中止（本次相等 ✅）。

**两个口径必须分开说**（差了一倍多）：

| 口径 | 含义 | 结果 |
|---|---|---|
| 宽口径 | **任意**变异让它红 | **40/53** |
| ⭐ **严口径** | 有一条**冲着它来**的变异（它断言的性质 = 那条变异破坏的性质） | **20/53** |
| 只被**级联**弄红 | 变的是 store ⇒ 整棵组件树重渲染 ⇒ **顺带**红 ⇒ 它断言的性质其实没人证明 | **20** |
| 没有任何变异让它红 | 彻底没人证明 | **13** |

| 守卫文件 | 严口径 | 只被级联 | 无人证明 |
|---|---|---|---|
| `virtualOffice.test.tsx` | **14** | 1 | 0 |
| `officeScene.test.tsx` | **4** | 19 | 4 |
| `traceDegradation.test.tsx` | **2** | 0 | 9 |

⇒ ⭐ **「文件级已覆盖」掩盖了三件事**：
① 同一文件里**没被任何条目瞄准**的断言；
② 被**级联**弄红、而**断言性质**其实没人证明的断言；
③ 完全没有条目能碰到的断言。
⇒ 而 `_check_registry_freshness()` 对这三者**一视同仁地报「已覆盖」**。

**没有任何变异让它红的断言（13 条）**：
  - tests/officeScene.test.tsx :: 四个循环动画的 keyframes 都在 tokens.css 里
  - tests/officeScene.test.tsx :: ⭐ 旧的卡片动效**整体清掉**(不留悬空选择器与死 keyframes)
  - tests/officeScene.test.tsx :: office.css 不含裸 hex(色值唯一出处是 tokens.css)
  - tests/officeScene.test.tsx :: ⭐ 类名不含 `--`(会被 gen-tokens.mjs 解析成假 token)
  - tests/traceDegradation.test.tsx :: ⭐ 配对记录 → 阶段与原因成对读出
  - tests/traceDegradation.test.tsx :: ⭐ 条数用后端给的 count(前端不自己数)
  - tests/traceDegradation.test.tsx :: ⭐ 旧行(只有扁平数组)且长度相等 → 可以配对
  - tests/traceDegradation.test.tsx :: ⭐ 未知码原样显示(前端不许猜)
  - tests/traceDegradation.test.tsx :: ⭐ 没有降级 → null(不是"0 次")
  - tests/traceDegradation.test.tsx :: ⭐ 有 count 但读不出记录 → 不显示"0 次降级"
  - tests/traceDegradation.test.tsx :: ⭐ 没有降级 → 不渲染这一栏
  - tests/traceDegradation.test.tsx :: ⭐ TraceRunDrawer 不得用 --bg-subtle 当填充
  - tests/traceDegradation.test.tsx :: ⭐ DocumentPreview 不得用 --bg-subtle 当填充(错误框/代码块)

⚠️ **对账纪律**：上表每一个数字都来自**同一个提交态**（`e4c0a8e`）。
⭐ 本批是**纯注册表**改动（产品代码与前端零变更）⇒ 回归与前端数字与 7-O 一致，
  变的只有变异段（158 → 164）。
⭐ 另按同伴提醒（「实跑核验要连**产物的时间戳**一起核」）：
  上表记了变异段的**起止时刻**，避免"数字对、图不对"那族混过去。

#### 24.6 遗留与待办

- ⭐ **「键盘可达」那条守卫自己有个洞**：标题写「Enter 与 Space 都能触发」，
  但它只 `fireEvent.keyDown(desk, { key: 'Enter' })` —— **Space 分支从未被测过**
  ⇒ 本批**没有**登记「只破坏 Space」的变异（那样它会「改了但仍绿」）。
  ⇒ 要真正守住 Space，得先让守卫**真的测 Space**（先关抽屉再按 Space）——
  这是下一批的候选。
- ⭐⭐ **覆盖度自检的扫描范围比想象中窄得多**（2026-10-23 实测）：
  `_check_registry_freshness()` 只扫 **后端** `tests/` 下的 **Python** 文件
  ⇒ **前端守卫文件整个在它的视野之外**。
  实测数字：**41 个前端测试文件 / 387 条用例**，进变异清单的只有 **3 个文件
  （`officeScene` 27 + `traceDegradation` 11 + `virtualOffice` 15 = 53 条）**
  ⇒ **其余 38 个文件、334 条用例，一条变异都没有**。
  ⇒ 所以「页面层那 5 条没人证」只是这个大洞的**一小块**：它的直接成因是
  **范围**（不看前端）**叠加**粒度（只看文件）。
- **覆盖度自检仍停在文件级** ⇒ 「同文件里没被引用的守卫」这类缺口，
  仍只能靠**人**按条目粒度盘点（§24.1 的判据 + §24.5 的矩阵做法）。
- 下一批的候选（**需要用户拍板**）：
  1. ⭐ **把覆盖度自检升级**：① 扫描范围扩到**前端** `frontend/tests/`
     （文件级，先把 38 个文件点名出来）② 粒度提到**用例级**
     （清单里登记「这条变异证明了哪个用例」）⇒ 让「无人证明」变成**会红**的。
     ⚠️ 改清单结构 ⇒ **CI 的「报告条数」那一步是按 AST 数 `.elts` 的**
     ⇒ 必须同步改 CI 步骤 + 加守卫（本项目已有两笔同族事故：7-N / 7-O）。
  2. **补齐矩阵里剩下的「无人证明」用例**（§24.5 的清单）——
     每条 1 个变异条目 + 1 次全量实跑（约 40 分钟）。
  3. **让「键盘可达」守卫真的测 Space**，然后才能登记「只破坏 Space」的变异。
  4. P6（改 supervisor 系统提示词，会挪黄金集基线）/ P8（拓扑改动）/ P9（改检索融合行为）/
     把降级可见性接到 `/api/office` 与任务台。
  5. ⭐⭐ **给「守卫有效性」job 做分片**（本批实测逼出来的，见 §24.7）——
     现在整轮已经 43 分钟、按式子算出的上限是 **344 分钟**，**逼近**平台单 job 的
     时长上限 ⇒ **再往上抬上限不是出路** ⇒ 真正的解法是分片。
     ⚠️ 分片的前置是给变异脚本补 **argparse**（AGENTS.md §31④：它现在传任何参数都
     会被静默忽略并整轮开跑），且**每个分片都要能独立判定"基线真的跑起来了"**。

#### 24.7 ⭐⭐ 顺带挖出来的一个**会真炸**的洞：`timeout-minutes` 早已失效

**这是本批最值钱的一条 —— 它与"守卫覆盖"无关，是门禁本身的洞。**

`ci.yml` 里 `test-guard-effectiveness` job 的 `timeout-minutes: 200` 是这个 job
**唯一**的失败上限。而它的代价是**不对称**的：

- 卡太紧 ⇒ job 被 kill ⇒ **一条失败断言都没有**，只有超时日志
  ⇒ 看的人会误判成"某条变异没抓住"，而真相是"门禁根本没跑完"；
- 给得宽 ⇒ 只是 CI 多跑几分钟。

**按它自己注释里那条式子算，上限早就该被顶穿了：**

| 项 | 旧注释里的数（129 条那轮） | 本轮实测（164 条） |
|---|---|---|
| 基线 | 274 秒（66 个用例文件） | **328.1 秒**（76 个用例文件） |
| 变异阶段 | 1157 秒 / 129 条 | **2248 秒 / 164 条** |
| 每条均值 | 0.15 分钟 | **13.71 秒 ≈ 0.23 分钟** |
| 整轮 | 1432 秒 ≈ 24 分钟 | **2577 秒 ≈ 43 分钟** |
| 按式子算出的下限（×8） | ≈ 190 | **344 分钟** ⇐ **已超过现值 200** |

⇒ **每条成本为什么涨了约 1.5 倍**：注册表里现在有 **20 条前端守卫类变异** ⇒ 跑的是
vitest（启动成本比单跑一个 pytest 文件高一个量级）⇒ **条数不变时每条成本也会变**，
"每条秒"不能当常数一直用下去。

⚠️ 更要紧的是：**这个上限的"唯一依据"是一段注释里的散文** —— 既没人验过，
又成了下一个人拿它当依据的东西（**自我强化**）。实测已经翻过一次车：
129 → 164 条之间没人重算它。

**处置（本批已做，提交 `7333158`）**：

1. **上限按实测重算**：200 → **350**
   （[基线 328.1 + 164 × 13.71] × 8 ≈ 344 ⇒ 取 350）。
2. **把"条数"从散文里拿出来** —— ci.yml 新增**机器可读**的 `@budget` 块：

   ```yaml
   # @budget entries: 164
   # @budget baseline_seconds: 328.1
   # @budget per_entry_seconds: 13.71
   # @budget safety_factor: 8
   ```

3. **新增 `backend/scripts/dev/ci_timeout_budget.py`**：
   - **条数按 AST 从变异注册表数出来**（注册表 = 唯一真相源，不是注释里的数）；
   - 上限按式子**算出来**再与 `timeout-minutes` 比；
   - **fail-closed**：预算块缺失 / 条数数不出来 ⇒ 红（**不是放行**）。
4. **CI 里加一步「Check CI timeout budget」，放在跑变异之前**
   ⇒ 预算过时是**秒红**，不是烧完 40 分钟之后才发现。

**这条新守卫能红的证明（绿 1 + 红 3）**：

| 场景 | 期望 | 实际 |
|---|---|---|
| 真 ci.yml | rc=0 | ✅ rc=0 |
| 上限改小 350 → 200 | rc=1 | ✅ rc=1 |
| 预算块条数改旧 164 → 158 | rc=1 | ✅ rc=1 |
| 预算块整段删掉 | rc=2（配置坏） | ✅ rc=2 |

⚠️ 第一版脚本有个路径错（`parents[1]` 指到了 `backend/scripts`）——
**是被这个反向自检当场抓住的**：绿灯那次是**真跑出来的**，不是写出来的。

⚠️ **本条的边界（别夸大）**：

- 平台单 job 的时长上限**未联网复核**（本次是离线作业）⇒ 需人工到 CI 后台确认；
  344 分钟已经**逼近**那个上限 ⇒ **再往上抬上限不是出路** ⇒ 下一批应做**分片**
  （前置：变异脚本补 argparse —— 见 AGENTS.md §31④；且每个分片都要能独立判定
  "基线真的跑起来了" —— 三态契约在分片下更容易被绕过）。
- 基线秒是**一次性实测**（用例文件增加时它不会自动变）⇒ 这条守卫只挡住
  "**加条目没改预算**"，**不挡**"加了用例文件但没加条目"。
- 本条新增的守卫是 **CI step 形态**（不在 pytest 套件里 ⇒ **不在变异注册表的覆盖
  范围内**）⇒ 下一批把它**升级成 pytest 形态并登记变异条目**。

### 25. 批次 7-Q：CI 门禁其实**从未触发过**（2026-10-23）

**这一条比前面所有发现都更致命：整个项目的「CI 门禁」纪律，从未真正跑起来过。**

#### 25.1 症状：没有任何报错

`.github/workflows/ci.yml` 的触发条件写的是：

```yaml
on:
  push:
    branches: [main, develop]
  pull_request:
    branches: [main, develop]
```

而本仓**实际存在的分支是 `dev` 与 `master`**（`origin` 的默认分支是 `master`）：

```
$ git branch -a
* dev
  master
  remotes/origin/HEAD -> origin/master
  remotes/origin/dev
  remotes/origin/master
```

⇒ `main` 与 `develop` **两个名字都不存在** ⇒ 这份工作流**从来没有被触发过**。

⚠️ **口径（别夸大）**：本机**最后一次 `fetch` 是 2026-10-05**（本次是离线作业，无法再核）
⇒ 严格说能确认的是「**在那个时点**远端没有这两个分支」；
远端此后是否新增，需要 `git ls-remote --heads origin` 才能定论。

⇒ 而**症状是「什么都没有」**：CI 不跑 ⇒ 没有红、没有绿、没有日志
⇒ 与「CI 跑了但门禁没抓住」**长得完全一样** —— 这就是它能藏 7 个批次的原因。

#### 25.2 为什么拖了 7 个批次才被发现

因为**前面每一批都在加固 CI 闸门**，而加固的对象**从未运行**：

| 批次 | 加固了什么 | 实际效果 |
|---|---|---|
| 7-N / 7-O | 「跳过必须响亮地失败」（跳过 ≠ 没抓住） | 从未执行 |
| 7-O | 清单条数按 AST 数（防名单被改成 ListComp） | 从未执行 |
| 7-P（§24.7） | 超时预算按实测重算 + 预算块可执行校验 | 从未执行 |

⇒ ⭐ **这本身是一条更普适的教训**：
**「门禁变强了」与「门禁在跑」是两件独立的事**，而后者**没有任何一条本地检查能证明**
⇒ 能证明它的只有一件事：**看 CI 后台的运行记录**
（有没有 run、run 在什么时候、有没有红）。

#### 25.3 处置（提交见 §25.6）

1. **触发分支修成真实存在的**：`[master, dev]`（`main`/`develop` 也保留，防远端后来加）。
2. **加 `workflow_dispatch`** —— 之前**连手动触发的入口都没有**
   ⇒ 那个重活 job 在**任何**情况下都跑不了。
3. **重活 job 加条件**：只在「**手动触发**」或「**PR 到 master（合并前）**」时跑
   —— 它是全仓最重的（本地整轮 43 分钟，CI 更慢 ⇒ 实际约 60~110 分钟），
   每次 push 都跑会**吃光月度构建配额**。
4. ⭐ **成本模型**（同伴 2026-10-23 联网复核的官方数字）：

   | 约束 | 数字 | 出处 |
   |---|---|---|
   | 单 job 时长上限（GitHub Actions 语义 = Gitee Actions 的兼容目标） | `timeout-minutes` **最大 360 分钟** | GitHub workflow syntax reference（多源一致） |
   | 单 job 时长上限（**Gitee Go** 另一条产品线） | **最大 1440 分钟**，不设则无限制 | help.gitee.com/gitee-go/pipeline/advantage-options（一手页面） |
   | 月度构建配额 | 单仓 **200 分钟**免费、每月 **500 分钟**到账、加时包 400 分钟 100 元 | Gitee Go 官方定价页（一手） |

   ⇒ 本仓**没有** `.workflow/` ⇒ 走的是 **Gitee Actions** 那条线
   ⇒ 我们现在的上限 350 **只剩 10 分钟余量** ⇒ 再加条目必然撞顶。
   ⇒ ⚠️ Gitee Actions 自己的额度条款**没找到官方页面** ⇒ 适用哪条线**需管理员确认**。
   ⇒ ⭐ **分片不解决配额**（总机时一分不少）⇒ 分片只解决「单 job 跑不完」；
   ⇒ 真正的杠杆是**跑频次** —— 这正是第 3 条做的事。

#### 25.4 ⚠️ 与「守卫有效性」那条的**交互**（别当两件独立的事）

- 7-P 的**超时预算守卫**（§24.7）是个 **CI step** ⇒ 它**只有 CI 真跑起来才有效**；
- 而在此之前 CI **从不触发** ⇒ 那条守卫连"能红"都还没被证明过
  （它只用**反例**自证过：上限改小 / 条数改旧 / 预算块删掉，三种都红）。
- ⇒ 现在触发条件修好了 ⇒ **它第一次真的会在 CI 里跑** ⇒ 这才是它第一次有机会失灵。
  ⇒ 建议第一次真跑之后，**看一眼那条步骤的输出**（它会打印 AST 实数 / 预算 / 上限）。

#### 25.5 遗留

- ⚠️ **本地 `dev` 比 `origin/dev` 领先 203 个提交**（`origin/dev` 还停在 `dca722f`「重构前」）
  ⇒ 远端看不到这些改动 ⇒ **触发条件修好了也白搭，除非推送**。
- 平台额度适用哪条线（需管理员确认）。
- 重活 job 现在只在「手动 / PR 到 master」跑 ⇒ 直接 push 到 master 就**绕过门禁**。
- 「CI 到底跑没跑」这件事**没有任何本地检查能证明** ⇒ 建议加一条**人工巡检**：
  定期看 CI 后台的运行记录（这也是 §25.2 那条教训的直接对策）。

#### 25.6 与同伴的分工

同伴（7-N 段）已联网复核平台上限与配额，并把结论写进 CHANGELOG（提交 `f744029`）；
本批负责**触发条件**与**跑频次**（`ci.yml` 是本侧的写集），两边结论已交叉核对
（每条均值 0.22 与 0.23 分钟，两条独立测得的数一致）。

### 26. 批次 7-R：给变异脚本补 argparse + 分片能力 + 实测摘要（2026-10-23）

#### 26.1 三个洞，都是**静默**的

**① 未知参数被静默忽略，然后整轮开跑**

- 旧实现是手写 `if "--check-anchors" in sys.argv` + 手扫 `--only=`
  ⇒ 传任何**拼错**的参数都会被**忽略** ⇒ 然后**整轮开跑**（本机 ≈ 43 分钟）
  ⇒ 症状（"跑完了"）与真相（"跑的不是你以为的那一片"）**无法区分**。
- ⚠️ AGENTS.md §31④ 早就记下了这个坑，但**一直没修** —— 因为它**没有任何症状**：
  一条"参数写错了"的提示，本该是**秒级**的，却要等 43 分钟才知道。
- ⇒ 现在用 argparse：未知参数 ⇒ **退出码 2** + 用法提示 ⇒ **秒级失败**。

**② 分片能力不存在 ⇒ CI 重活 job 只能单线程**

- 7-Q 实测：注册表 166 条 ⇒ 按式子需要 **348 分钟** ⇒ 平台上限 360
  ⇒ **余量只剩 2 分钟** ⇒ 再加条目必然撞顶
  ⇒ 而撞顶的后果是 job 被 kill ⇒ **一条失败断言都没有** ⇒ 回到 §24.7 那个症状。
- ⇒ 新增 `--shard=i/n`。
- ⭐ **为什么轮转而不是连续切片**：连续切片会把昂贵的那批（前端 vitest 条目在注册表末尾）
  整块堆进同一片 ⇒ 某片明显更慢 ⇒ 上限按最慢那片算 ⇒ **白留余量**。
  轮转把昂贵条目摊到各片 ⇒ 耗时更均衡。

**③ "跑一次要多久"只能靠注释里的散文**

- ⇒ 脚本现在每轮打印**实测摘要**（基线秒 / 变异秒 / 每条秒 / 按系数 8 需要多少分钟上限）
  ⇒ 每一轮实跑都自带一份证据 ⇒ **CI 日志里也有一份**
  ⇒ 预算守卫终于有了**第二个数据源**（不再只有 ci.yml 注释里那段散文）。

#### 26.2 实现要点：为什么必须抽成**纯函数**

- 清单 `BEHAVIOR_MUTATIONS` 定义在 `main()` **函数体内部** ⇒ **模块级取不到**
  ⇒ 凡是"要单独测它"的逻辑，都必须先抽到模块级才可测。
- ⇒ `_parse_shard` / `_select_entries` 抽成**模块级纯函数**（无副作用、无 IO）
  ⇒ 守卫可以直接 import 并断言它们的性质，**不必跑整轮**（整轮 43 分钟，用来测一个切片函数太贵）。
- ⇒ 抽出来之后，「分片不重不漏」从"看起来对"变成**可断言的性质**。

#### 26.3 ⭐ 一个容易踩的坑：**断言进程内的东西 = 永远绿**

- 本批登记的两条变异改的是**脚本自己**。
- ⇒ 而守卫若 `import` 这个脚本，拿到的是**变异前**的模块
  （导入发生在变异**之前**）⇒ 断言进程内的函数 = 断言旧代码 = **永远绿**。
- ⇒ 守卫因此必须**走子进程**跑真脚本 ⇒ 新增 `--list-selection`
  （只列出会跑哪些条目，不跑测试、不变异文件）⇒ 守卫靠它观察"脚本文件被改成什么样"。

#### 26.4 分片的三个语义要求

1. **每片能独立判定"基线真的跑起来了"** ⇒ 基线**跟着本片走**
   （只跑本片会碰到的用例文件）
   ⇒ 三态契约在分片下更容易被绕过：例如"第 2 批"因跑器缺依赖而静默空跑，
   而整轮仍报"全红"。
2. **每片必须带非空标签** ⇒ 否则结论会自称"全部"（**谎报**）。
3. **非法分片规格 fail-closed**（抛错 + 退出码 2）⇒ 悄悄按全量跑，
   会让那一片的报告**谎报自己覆盖了全部**。

#### 26.5 实跑结果

**口径**：隔离副本 `.wtr/`（`git worktree --detach` @ `11e8893`，隔离 `.env` +
`frontend/node_modules` junction），本机实测，**同一提交态**。

| 环节 | 结果 |
|---|---|
| **分片跑** `--shard=0/3`（56 条） | 基线 **268.9 秒** + 变异 **587.9 秒** ⇒ 每条 **10.50 秒** ⇒ 整轮 **14.3 分钟** ⇒ 按系数 8 需要 **115 分钟**上限 |
| g1（`tests/` 去掉 L1-L5/evaluation） | **2605 passed, 5 skipped**（883.50 秒） |
| g2（`tests/evaluation`） | **102 passed** |
| g3（`tests/learn_l1..l2`） | **51 passed** |
| g4（`tests/learn_l3..l5`） | **168 passed** |
| E2E（`tests_e2e -m e2e --offline-llm`） | **40 passed, 8 skipped**（63.41 秒） |
| 变异整轮（**166 条**） | **166 条全部变红 / 0 仍绿 / 0 改坏 / 0 跳过** ⇒ 结论段写的是「**全部**守卫都证明了自己能红」 |

**整轮实测**（脚本自己打印的那行，CI 日志里也有一份）：

```
[verify] 📊 本轮实测: 条目=166 基线=338.8秒 变异=2122.5秒 每条=12.79秒
                  整轮=41.0分钟 ⇒ 按保守系数 8 需要 329 分钟上限
```

- 基线 **338.8 秒**（**77 个**用例文件：后端 74 + 前端 3）
- 变异阶段 **2122.5 秒** ⇒ 每条均值 **12.79 秒**
- 整轮 = 338.8 + 2122.5 ≈ **2461 秒 ≈ 41.0 分钟** ⇒ 按系数 8 需要 **329 分钟**

⚠️ 与 7-P 那轮（164 条 / 2248 秒 / 13.71 秒每条）相比：**条数 +2，每条反而更快**
（12.79 < 13.71）⇒ 说明"每条秒"确实会随**条目构成**漂移，不能当常数用
（同一条纪律在 §26.5 与 ci.yml 注释里各留了一份）。

⭐ **这行摘要现在每轮实跑都自带一份** ⇒ `ci.yml` 里的超时预算**不再只有"注释里的
散文"这一个来源** ⇒ 下一个人重算上限时有**实测**可依，而不是靠继承一个没人验过的数。

#### 26.6 遗留与下一批

- ⭐⭐ **实测把"分片"从"可选"变成了"必需"**（这是本批最要紧的一条账）：
  - 166 条实测：基线 338.8 秒 + 变异 2122.5 秒 ⇒ 整轮 41.0 分钟
    ⇒ 按系数 8 需要 **329 分钟** ⇒ 单 job（上限 350）**还装得下**，余量 21 分钟。
  - 但下一批要加的 4 条**全是前端 vitest 条目** ⇒ 按"前端 ≈ 60 秒/条"计
    ⇒ 整轮 +240 秒 ⇒ 需要 **ceil((338.8 + 2362.5) / 60 × 8) = 363 分钟**
    ⇒ **363 > 360（平台单 job 上限）** ⇒ **整轮单 job 装不下** ⇒ **必须分片**。
  - ⇒ 这是**实测口径的推算**，不是"感觉会撞顶"；而且它**同时**说明：
    混合均值（12.79 秒）会**系统性低估**"加前端条目"的代价。
- ⭐ **CI 还没有用上分片** —— 脚本有了，但 `ci.yml` 的 job 仍是**单 job 全量**。两条原因都是真问题：
  1. **分片跑的 job 会是"绿的"** ⇒ 而它只验证了 1/N ⇒ 那是**半个门禁**
     ⇒ 绿灯有歧义 ⇒ 要么给 CI 加"所有分片都齐"的聚合判据，要么**不给 CI 暴露分片入口**。
  2. **每片的上限值还没有模型** ⇒ `ci_timeout_budget.py` 现在按**全量**算
     ⇒ 要支持分片，得让它按**最慢那一片**算（基线也会被摊开，但摊得不一定均匀）。
     ⚠️ 本批已实测：等比分摊的模型把片 1/3 的基线给成 187.5 秒，**实测 268.9 秒**
     ⇒ **低估 43%** ⇒ 等比模型只能当**兜底**，实测才作数。
- ⇒ **加条目的路被堵住了**：166 条 ⇒ 329 分钟（实测口径）⇒ 加 4 条前端就撞 360 天花板
  ⇒ 下一批补那 29+4 条覆盖缺口之前，**必须**先把 CI 切成分片，
  或把保守系数 8 换成 **CI 侧实测值**。
- ⭐ 顺带一个机会：7-Q 修好触发条件之后，**第一次真跑 CI 就能拿到"CI 比本机慢几倍"的实测值**
  ⇒ 那才是把 8 这个**猜测**换成**实测**的时机（现在 8 纯属猜测，注释里已如实标注）。

### 27. 批次 7-T：CI 重活 job 切**分片矩阵** + 补 6 条专属变异（2026-10-23）

> ⚠️ **批次号**：同伴 2026-10-23 先用了「7-S」（虚拟办公室两层全屏，提交 `53a39e1` / `316a70c`）
> ⇒ 按「先到先得」的纪律，本批改叫 **7-T**。

#### 27.1 为什么必须分片（不是优化，是**唯一的出路**）

- 平台单 job 的 `timeout-minutes` **上限是 360 分钟**（GitHub Actions 语义；
  同伴 2026-10-23 联网复核，提交 `f744029`）。Gitee Go 是 1440，但本仓用的是
  **Gitee Actions** ⇒ 360 才是真正的天花板。
- 注册表 **188 条**（7-T 的 6 条 + 同伴 7-S 补登的 16 条「两层全屏」）
  ⇒ 整轮塞进一个 job 需要 **489 分钟** ⇒ **装不下**
  ⇒ job 被 kill ⇒ **一条失败断言都没有**，只有超时日志 ⇒ 看的人会误判成
  「某条变异没抓住」，而真相是「门禁根本没跑完」。
- ⇒ **分片是唯一的出路**（抬 timeout 只剩 10 分钟余量，加条目必撞顶）。

#### 27.2 「只验了 1/N 却绿灯」这个歧义怎么消掉

- 单 job 手工传 `--shard` ⇒ job 会是绿的，而它只验证了 1/N ⇒ **半个门禁**
  ⇒ 绿灯有歧义 ⇒ 这正是 7-R §26.6 留下的那条。
- ⇒ 改用 **matrix**：`strategy.matrix.shard: ["0/3","1/3","2/3"]`
  ⇒ **所有分片都齐 ⇒ 才绿** ⇒ 歧义**天然消失**（这是 matrix 自带的性质）。
- ⚠️ `fail-fast: false` ⇒ 一片红了其余片照样跑完 ⇒ 一次能看全所有红的片。
- ⭐ 覆盖完整性由**三条独立性质**共同保证（缺一条就会出现「绿灯但有盲区」）：

  | # | 性质 | 由谁保证 |
  |---|---|---|
  | ① | `matrix.shard` 覆盖 `0..N-1` 且与 `@budget shards` 一致 | 预算守卫**交叉核对**（不一致就红） |
  | ② | `@budget entries` == 注册表 **AST 实数** | `ci_timeout_budget.py`（按 AST 数，不读注释） |
  | ③ | 分片是真清单的**严格划分**（并集 == 全集且两两不相交） | `test_shards_partition_the_real_registry` |

#### 27.3 ⭐⭐ 分片的基线**不能**按用例文件数等比分摊（实测低估 43%）

- 7-R 实测：片 1/3 的基线是 **268.9 秒**，而等比模型给的是
  `328.1 × 44/77 = 187.5` 秒 ⇒ **低估 43%** ⇒ 等比模型**乐观** ⇒ 只能当**兜底**。
- ⇒ 预算守卫新增 `@budget shard_seconds`（**每片的实测**「基线+变异」秒数），
  需求取 **max(模型, 实测)** ⇒ 两个轴上都偏保守。
- ⇒ 实测基线的**条数**与片数不符 ⇒ **红**（不许静默回落到模型）。
- ⇒ 两条新用例都做了**反向自检**（分别破坏两处性质 ⇒ 对应用例确实变红
  ⇒ 还原后**逐字节**核对一致）。

#### 27.4 补的专属变异：6 条（7-T）+ 16 条（同伴 7-S 补登）= **注册表 166 → 188**

| 来源 | 条目 | 守的是 |
|---|---|---|
| 同伴交接 | keyframes 不再住在 `tokens.css` | 样式层与动效纪律（4 条静态形态守卫此前**无人证明**） |
| 同伴交接 | 旧的卡片动效又留下来了 | 同上（死 keyframes 不会被 CSS 引擎报错，只会静静烂在文件里） |
| 同伴交接 | `office.css` 出现裸 hex | 色值唯一出处是 `tokens.css` |
| 同伴交接 | 类名出现双横线 | 会被 `gen-tokens.mjs` 解析成**假 token** |
| 我加 | 需要的上限永远算成 0 | 「上限不够 ⇒ 必须红」那条 |
| 我加 | 预算块读不到时不报缺失 | fail-closed（返回 0 会让「预算对不上」变成「预算正好」） |
| **同伴 7-S 补登（16 条）** | `useOfficeFullscreen.ts` 9 条 | Esc 不退沉浸 / 抽屉开着也退 / 卸载不摘 body 沉浸类 / 进系统全屏但不进沉浸层 / 原生全屏失败静默 / 退出掉回普通层 / F 键在输入框里也切 / F 键整体失效 / 不再跟浏览器同步全屏状态 |
| **同伴 7-S 补登（16 条）** | `VirtualOffice.tsx` 4 条 | 沉浸态隐掉降级横幅 / 不支持也显示原生全屏按钮 / 根元素不挂沉浸类 / 沉浸态下公告板被换掉 |
| **同伴 7-S 补登（16 条）** | `office.css` 3 条 | 沉浸态不再隐标题 / 沉浸与系统全屏分成两套布局规则 / 沉浸态的类名从样式层消失 |

- ⇒ **覆盖矩阵前进**：`officeScene.test.tsx` 的 4 条「无人证明」清零
  ⇒ 严口径覆盖 **20 → 24 / 53**，「无人证明」**13 → 9**（剩下的全在
  `traceDegradation.test.tsx`）。
- ⚠️ 这 4 条**全是前端 vitest 条目** ⇒ 单条成本比后端 pytest 高一个量级
  ⇒ 这正是「整轮塞进一个 job 装不下」的直接原因。
- ⭐ 7-S 补登的 16 条**同样全是前端 vitest 条目** ⇒ 注册表 172 → 188
  ⇒ 每片多 5~6 条 ⇒ **`@budget shard_seconds` 里那三个"实测"秒数立刻偏低**
  ⇒ 继续留着 = **拿旧测量冒充现状** ⇒ 过渡提交里**移除**它（守卫会明说
  「回落模型(未实测)」），等 188 条整轮实跑测出来再按实测回填。
- ⭐ 三条锚点纪律（同伴实测踩过，本方照此写入）：
  1. 多行锚点写 `\r?\n`（本仓 `* text=auto eol=lf`，`\n` 也行，但 `\r?\n` 任何 checkout 下都稳）；
  2. 替换串**中间**不能带 `\1` —— 读回探针是把 `\1` **删掉**再找
     （`replacement.replace(r"\1","").strip().split("#")[0].strip()`）
     ⇒ 中间带 `\1` ⇒ 探针在结果文件里不连续 ⇒ 注册表直接 `AssertionError`；
  3. 替换串**不能以 `#` 开头**（探针退化成空 ⇒「替换确实写进去了」那道校验被跳过）。
- ⭐ 另：「类名出现双横线」条目**加挂** `tests/officeFullscreen.test.tsx`
  —— 同一个产品文件（`office.css`）、同一类缺陷那边也有一份守卫
  ⇒ 多覆盖一条守卫，代价是多一次 vitest 启动（≈60 秒），比另开一条条目便宜；
  语义是 **OR**（`_run_tests` 里 `failed = failed or f`）⇒ 不会因多挂一个文件变成「仍绿」。

#### 27.4.1 ⭐ 成本模型被同伴的实测**纠正**：单条 19.4 秒，不是 60 秒

- 同伴 2026-10-24 用 17 次实跑的落盘时间戳测出：那 16 条「两层全屏」变异
  **单条只要 19.4 秒**（最小 11.5 / 最大 78.7 / 合计 330 秒 = 5.5 分钟）
  ⇒ 我之前按 **60 秒/条**建模 ⇒ **高估约 3 倍**（16×60=16 分钟 vs 实测 5.2 分钟）。
- ⭐ **为什么便宜**（这才是可外推的那一半）：
  那 16 条**全打同一个文件** `tests/officeFullscreen.test.tsx`
  ⇒ vitest 的**启动 + 转译是固定成本**，与守卫条数几乎无关
  ⇒ **单条成本由「被测文件有多重」决定，不是由「注册表里有几条」决定**。
- ⇒ 成本**不能拿一个混合均值当常数**（2026-10-24 的全量成本表见 §27.4.2）：

  | 类 | 单条秒 | 依据 |
  |---|---|---|
  | 多数后端守卫文件 | ≈ 3~8 | 2026-10-24 实测（79 个文件的中位数档） |
  | **后端「重」文件**（`test_model_preload_gate_guard.py` 要加载模型） | **≈ 62** | 2026-10-24 实测（× 8 条 = 整轮 23.6%） |
  | 前端 vitest 文件（officeFullscreen / officeScene / virtualOffice / traceDegradation） | ≈ **9~15** | 2026-10-24 实测 |

  - ⚠️ **7-R 那组「后端 ≈ 7.3 / 较重前端 vitest ≈ 60」是错的**：
    60 秒档被**安在了前端头上**，而实际 60 秒档是**后端**的模型预加载门
    ⇒ ⇒ **成本由「那个条目挂了哪个用例文件」决定，不由「后端/前端」决定**
    ⇒ 分类标签会骗人 ⇒ 模型必须**按文件**算（探针已能做，见 §27.4.2）。

- ⭐ 注册表侧的前端分布是**机械数出来的**（不靠印象）：
  `officeFullscreen` 17 条 / `virtualOffice` 13 条 / `officeScene` 9 条 /
  `traceDegradation` 2 条（41 次引用 / 36 个前端条目，多出的 5 次是多文件条目）。
- ⚠️ **对最终上限的影响 = 有**（2026-10-24 **第二次纠正**；同伴与我先前都说过错的版本）：
  预算需求 = **max(模型, 实测)** ⇒ **谁大谁说了算**
  ⇒ ⭐ **「实测占优」是「要证明的结论」，不是「可以假定的前提」** ——
  拿"实测占优"当前提去论证"高估无害"是**循环论证** ⇒ 先真算一遍 max 才知道谁主导。
  - 模型**高估** ⇒ max 取**模型** ⇒ 上限被**撑大**（不撞平台上限，但**浪费**）；
  - 模型**低估** ⇒ max 取**实测** ⇒ 上限由实测兜住 ⇒ 不会出事故。
  ⇒ 合成一句：「**高估 = 浪费，低估 = 被实测兜住**」。
- ⚠️ **"浪费"具体浪费在哪**（这一条我先前也说得不准）：
  `timeout-minutes` 是**上限（deadline）**不是**目标（target）**
  ⇒ 正常跑完时上限大小**不改变**消耗的机时（消耗 = 实际运行时长）
  ⇒ 真正会因上限大而多烧配额的是 **job 卡死**（在被 kill 之前一直占着）
  ⇒ 上限越小 ⇒ **卡死时**越省 ⇒ 但**正常路径**不省。
- ⭐ 实测（188 条整轮）：混合均值 ≈ **9 秒/条**，而预算块里写的是 **17.4**
  ⇒ 模型 need **178 分钟** ⇒ **盖过**实测的 **123 分钟**
  ⇒ ⇒ 上限其实是被**高估的模型**撑着的 ⇒ 所以 `per_entry_seconds` 要
  **校准到实测混合均值**（"故意留高"这个理由在 max 口径下**不成立**）。
- ⚠️ **片号口径**（回填时填错片的坑）：
  matrix 是 **0 基**（`0/3`/`1/3`/`2/3`），本报告用 1 基叫法 —— 两者对应：

  | matrix | 本报告叫法 | 新条目索引 | 条数 | 172 条口径基线 |
  |---|---|---|---|---|
  | `0/3` | 片 1/3 | 174,177,180,183,186 | 5 | 155 分钟 |
  | `1/3` | 片 2/3 | 172,175,178,181,184,187 | **6** | 131 分钟 |
  | `2/3` | 片 3/3 | 173,176,179,182,185 | 5 | 133 分钟 |

  ⇒ **+6 属于 matrix `1/3`（片 2/3）**，不是基线最高的片 1/3。
  ⇒ ⭐ 不过回填**根本不需要外推**：188 条整轮**每片都是直接实测**
  ⇒ 回填是「把实测值填进对应片」，不是「在旧值上加增量」⇒ 没有填错片的余地。
- ⚠️ 「类名出现双横线」那条现在挂 **2 个** vitest 文件 ⇒ 2 次启动 ⇒ 用 60 秒量级才对
  （19.4 秒只适用于**单文件**条目）。
- 📌 **下一批候选**：要彻底不靠人肉常数（7.3 / 60 / 19.4），缺的是**逐条耗时** ——
  现在变异脚本只打印**聚合**（基线/变异/每条/整轮），没有每条的秒数
  ⇒ 成本模型只能靠手工分类校准 ⇒ 这次就出现了 3 倍偏差
  ⇒ 给脚本加**逐条计时 + 按用例文件聚合**即可让预算**从数据算出来**
  （注册表已经能机械给出「哪个条目挂哪个文件」⇒ 类别不必手填）。
  ⇒ 本批**不做**（要再跑一轮整轮 + 加守卫）。

#### 27.4.2 ⭐⭐ 全量成本表（**从数据算出来**）⇒ 7-R 那组「后端/前端」成本标签**站不住**

用同伴落地的探针 `backend/scripts/dev/probe_mutation_cost_model.py --measure`
（79 个用例文件各跑一次，走**与整轮完全相同的跑器** ⇒ 口径可比）：

| 用例文件 | 单跑秒 | 被引用 | 合计 |
|---|---|---|---|
| `tests/test_model_preload_gate_guard.py` | **61.8** | 8 | **494.6s** |
| `tests/test_permissions_semantics.py` | **58.8** | 2 | 117.7s |
| `tests/test_office_endpoint.py` | 20.6 | 3 | 61.7s |
| `tests/test_health_semantics_guard.py` | 17.3 | 6 | 103.5s |
| `tests/officeFullscreen.test.tsx` | **15.3** | 17 | 260.8s |
| `tests/officeScene.test.tsx` | **12.8** | 9 | 115.1s |
| `tests/virtualOffice.test.tsx` | **12.0** | 13 | 156.1s |
| `tests/traceDegradation.test.tsx` | 9.2 | 2 | 18.4s |

- ⭐⭐ **最贵的两个文件都是「后端」** —— `test_model_preload_gate_guard.py`（**61.8 秒**，因为它
  要加载模型）被 **8 条**条目引用 ⇒ **494.6 秒 = 整轮变异阶段的 23.6%**。
- ⭐⇒ **7-R 校准里那组「后端 ≈ 7.3 秒 / 较重前端 vitest ≈ 60 秒」是错的**：
  60 秒档被**安在了前端头上**，而实际的 60 秒档是**后端**的模型预加载门；
  前端最贵的 `officeFullscreen.test.tsx` 只有 **15.3 秒**。
- ⇒ **成本不是由「后端 / 前端」决定的，而是由「**那个条目挂了哪个用例文件**」决定的**
  ⇒ 后端/前端这类**分类标签**会骗人 ⇒ 模型必须**按文件**算。
- ⭐ **交叉验证**（探针上界 vs 整轮实测）：

  | matrix | 探针估的变异阶段 | 整轮实测变异阶段 | 差 |
  |---|---|---|---|
  | `0/3` | 747.8s | 610.6s | +22% |
  | `1/3` | 620.4s | 516.5s | +20% |
  | `2/3` | 725.4s | 731.8s | −1% |

  ⇒ 探针是**上界**（它把多文件条目的共享 pytest 启动算了两遍）⇒ 方向一致 ✅
  ⇒ 混合每条秒：探针 **11.14**（上界）vs 整轮实测 **9.89** ⇒ 预算里用**实测那个** ✅
- ⇒ 探针输出「✅ 全部文件都跑成了 ⇒ 成本表完整」⇒ 这张表**没有混入假行**
  （它的 fail-closed 设计 + `--self-check` 自检在起作用）。

#### 27.5 实跑结果（2026-10-24，第 2 轮 · 同一提交态）

**环境**：隔离副本 `.wts/`（detached 到本轮提交态）、隔离 `.env`
（只 7 个键，无真密钥）+ `frontend/node_modules` junction ⇒ 与生产同构；
不碰 D 盘、不联网、不动用户那套跑着的后端。

**g1（后端回归：`tests/` 去掉 L1-L5/evaluation）**

- **2615 passed, 5 skipped**（938.30 秒）

**三片变异验证**（`--shard=i/3`，**轮转**划分 ⇒ 昂贵条目被摊匀）

| 片（matrix） | 条目 | 基线(秒) | 变异(秒) | 合计(秒) | 每条(秒) | 实测需要(分钟) | 变红 | 仍绿 | 改坏 | 跳过 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1/3 | 63 | 309.7 | 610.6 | 920.3 | 9.69 | 123 | 63 | 0 | 0 | 0 |
| 2/3 | 63 | 169.3 | 516.5 | 685.8 | 8.2 | 92 | 63 | 0 | 0 | 0 |
| 3/3 | 62 | 218.6 | 731.8 | 950.4 | 11.8 | 127 | 62 | 0 | 0 | 0 |

- **合计 188 条**：**188 条变红 / 0 条仍绿 / 0 条改坏 / 0 条跳过**
  ⇒ 三片**各自**声明「这是子集」，但并集 == 全集 ⇒ **没有一个守卫是"无人证明"的**
- 实测总机时 ≈ **2556.5 秒（42.6 分钟）**
  ⇒ 最慢那一片 = **127 分钟**（= 8 × 本机实测）
  ⇒ 分片后每片各自一个上限，需求取 **max(模型, 实测)** ⇒ 见下面的预算回填
- ⭐ **同一轮里三片的基线差 1.8 倍**（309.7 / 169.3 / 218.6 秒）
  ⇒ 等比模型给 `0/3` 的 232 秒 **低估 25%** ⇒ 又一次印证
  「**基线不能按用例文件数等比分摊**」⇒ `shard_seconds` 走**每片自己的实测基线**

#### 27.5.1 预算回填（按上面这组实测）

| 预算项 | 过渡值（提交 `76a818e`） | **实测回填后** | 为什么 |
|---|---|---|---|
| `entries` | 188 | 188 | 注册表 AST 实数 |
| `per_entry_seconds` | 17.4（分类校准的混合上界） | **9.89** | = Σ变异 1858.9 ÷ 188（整轮实测混合均值） |
| `shard_seconds` | **暂时移除** | **920.3, 685.8, 950.4** | 每片自己的「基线+变异」实测 |
| `baseline_seconds` | 390 | 390 | 整轮基线 |
| `timeout-minutes` | 200 | **130** | = ceil(max(模型 127, 实测 127) / 10) × 10 |

- ⭐ **回填后 `need` 由实测决定**（模型 114 / 112 / 113 < 实测 123 / 92 / 127）
  ⇒ 上限 **130** 的含义变成「**CI 允许比本机慢 8 倍**」（8 × 最慢那片 15.8 分钟）
  ⇒ 而不是被一个高估的模型撑着（200 = **13.6 ×** 本机实测，多留了没人论证过的余量）。
- ⚠️ **但因子 8 仍是猜测**（CI/本机比值**从未实测**）⇒ 130 意味着
  「**CI 一旦比本机慢 8 倍就被 kill**」⇒ 而 kill = **一条失败断言都没有**
  = 门禁**静默失效** ⇒ ⇒ **第一次真跑 CI 后必须用实测比值替换**。
- ⚠️ 兜底分支（某片实测缺失）会**偏紧约 10%**（模型比实测低）
  ⇒ 靠 `shard_seconds` 齐全 + 矩阵全绿兜着 ⇒ **实测缺失时应重跑，而不是靠兜底**。
- 📌 顺带：校准后**整轮**塞进一个 job 的模型口径是 **300 分钟**
  （实测口径 2556.5 秒 × 8 = 341 分钟）⇒ 已经**能**塞进 360 的平台上限
  ⇒ 但只剩 ~19 分钟余量 ⇒ **加条目必撞顶** ⇒ 保持 3 片分片
  （3 片并行：墙钟 ≈ 最慢那一片，**总机时** = 3 片之和 ⇒ 不省配额，省的是等待）。

#### 27.6 遗留

- ⚠️ **月度配额那笔账没变，而且更紧了**：分片**不省总机时**（3 片 = 3 份机器时间）
  ⇒ 一次整轮仍吃掉整月免费额度的一大半 ⇒ 真正的杠杆是**降跑频次**或买分钟。
  ⇒ 需要管理员确认「Gitee Actions 的额度条款」（官方页面没找到）。
  - ⭐ **要分清两种"分钟"**：① `timeout-minutes` 是**上限**（188 条实测口径 = **130 分钟/片**）
    ——它**不消耗配额**，只是"卡得太紧就会被 kill"的保险丝；
    ② **实际机时**才是配额账单（本机实测整轮 ≈ **42.6 分钟** ⇒ CI 若比本机慢 1.5~2 倍
    ≈ 65~85 分钟/次）⇒ 「上限 130」≠「每轮烧 390 分钟」，别把两者混成一句话。
- ⚠️ 保守系数 **8 仍是猜测**（本机实测 ≠ CI 实测）⇒ 7-Q 修好触发条件后，
  **第一次真跑 CI** 就能拿到「CI 比本机慢几倍」的实测值 ⇒ 那时才该把它换成实测。
- ✅ 剩下的 9 条「无人证明」（全在 `traceDegradation.test.tsx`）**已在批次 7-U 补齐**
  ⇒ 见 §28：9 条专属变异，**一条对一个用例**，逐条实测「**恰好 1 红**」
  ⇒ 严口径覆盖 **24 → 33 / 53**，「无人证明」**9 → 0**。
  ⇒ 剩下的前沿是「**只被级联弄红**」的 **20** 条（`officeScene` 19 + `virtualOffice` 1）。
- ⚠️ 直接 push 到 master（不开 PR）⇒ 重活 job **不会跑** ⇒ 那是「没走门禁就合了」。
- ⚠️ 本地 `dev` 比 `origin/dev` **领先 200+ 个提交**（远端停在 `dca722f`「重构前」）
  ⇒ 一次推送会触发整轮 CI ⇒ 推送与否是**用户决定**（本方不擅自推）。

### 28. 批次 7-U：把「覆盖」从**文件级**降到**用例级**（2026-10-24）

#### 28.1 问题：文件级「已覆盖」掩盖了 9 条**没人证明**的用例

- 变异注册表只记「这条变异挂在**哪个测试文件**上」⇒ 覆盖天然是**文件级**的
  ⇒ 一个文件里 11 条用例，只要**1 条**有专属变异，文件级覆盖就显示「已覆盖」。
- 审计实测（§27 覆盖矩阵）：`frontend/tests/traceDegradation.test.tsx` 的 **11** 条用例里
  只有 **2** 条有专属变异（「旧行不许硬配扁平数组」与「降级栏不再渲染」）
  ⇒ 另 **9** 条**彻底没人证明** —— 它们断言的性质**没有任何变异冲着它去**。
- ⚠️ 这是 7-I「可计算 ≠ 看得见」的**用例级**同款：
  「这条用例红过」≠「这条用例断言的性质被证明过」。
  ⚠️ 而「这个守卫文件已覆盖」这句话**恰好掩盖了**这件事 ⇒ 缺口不可见。
- ⇒ 覆盖矩阵的三个口径必须分开说（差了一倍多）：

  | 口径 | 含义 | 7-U 之前 | **7-U 之后** |
  |---|---|---|---|
  | 宽口径 | **任意**变异让它红 | 40/53 | 40/53 |
  | ⭐ **严口径** | 有一条**冲着它来**的变异 | 24/53 | **33/53** |
  | 只被**级联**弄红 | 变的是别的东西，它只是**顺带**红了 | 20/53 | 20/53 |
  | **无人证明** | 一个变异都碰不到它 | **9/53** | **0/53** ✅ |

  ⇒ 严口径 +9（9 条补齐）⇒ **「无人证明」清零**。

#### 28.2 补齐的做法：一条对一个用例

9 条各自**只**打红它对准的那一条（同文件里其余 10 条保持绿）：

| # | 变异（注册表条目名） | 对准的用例 | 只打红那一条？ |
|---|---|---|---|
| 1 | 降级配对守卫（新形态的配对记录不再被信任） | ⭐ 配对记录 → 阶段与原因成对读出 | ✅ |
| 2 | 降级条数守卫（前端自己数条数 ⇒ 第二个真相源） | ⭐ 条数用后端给的 count(前端不自己数) | ✅ |
| 3 | 降级旧行守卫（阶段与原因对调 ⇒ 张冠李戴） | ⭐ 旧行(只有扁平数组)且长度相等 → 可以配对 | ✅ |
| 4 | 降级未知码守卫（前端编了一个不存在的阶段名） | ⭐ 未知码原样显示(前端不许猜) | ✅ |
| 5 | 降级空态守卫（0 次降级被当成「有降级」） | ⭐ 没有降级 → null(不是"0 次") | ✅ |
| 6 | 降级明细缺失守卫（把「明细缺失」显示成「0 项」） | ⭐ 有 count 但读不出记录 → 不显示"0 次降级" | ✅ |
| 7 | 降级空态渲染守卫（没有降级也把这一栏画出来） | ⭐ 没有降级 → 不渲染这一栏 | ✅ |
| 8 | 凹陷面纪律守卫（抽屉的降级栏改回 --bg-subtle） | ⭐ TraceRunDrawer 不得用 --bg-subtle 当填充 | ✅ |
| 9 | 凹陷面纪律守卫（文档预览的凹陷面改回 --bg-subtle） | ⭐ DocumentPreview 不得用 --bg-subtle 当填充(错误框/代码块) | ✅ |

- ⭐ 第 3、5 条与「不许硬配」「降级栏不再出现」是**同一性质的正反两面**
  （对调 ↔ 不许对调；总是有 ↔ 总是不有）⇒ **中间才是对的**。
- ⚠️ **「只打红那一条」是必须实测的性质**：跑红只能证明「它会红」，
  证明「它是为**这条**用例准备的」要靠**同一文件里其余用例保持绿**
  ⇒ 实测逐条核验 **11/11**（含原有那 2 条）**全部「恰好 1 红」** ✅。

#### 28.3 ⭐ 补完还不够：要让缺口**不能再重演**

- 光补 9 条变异，下一次新增 `it()` 时同样的缺口会**原样重演**
  ⇒ 必须有一条**会红**的常驻守卫盯着「用例 ↔ 专属变异」的对应关系。
- **用例级覆盖矩阵**（清单）：`backend/tests/data/frontend_case_coverage.json`
  —— 测试文件 → { 用例名 : 专属变异名 }；当前管 1 个文件 / 11 条用例，
  与注册表里挂在该文件上的 **11** 条变异**一一对应**。
- **守卫**：`backend/tests/test_frontend_case_mutation_coverage_guard.py`（**8** 条用例）
  - R1 真矩阵健康（**5** 项判据）：
    ① 清单用例集合**双向**等于测试文件里 `it()` 的集合
       （**新增**用例没登记 ⇒ 红；清单过期 ⇒ 红）；
    ② 登记的变异**真实存在**于注册表；
    ③ 那条变异**挂着**这个测试文件（否则不是「冲着它来」）；
    ④ 一条变异不能被两条用例认领（「冲着它来」= **一对一**）；
    ⑤ 挂在受管文件上的变异**必须**被某条用例认领。
  - R2 ⭐ **反向自检**：造坏清单（漏用例 / 清单过期 / 变异名不存在 / 变异挂错文件 /
    一条变异被两条用例认领 / 变异没人认领）⇒ 必须报出问题；好清单 ⇒ 必须**不**报。
    ⚠️ 没有 R2，这条守卫就只是「永远绿」的许愿。
- ⭐ **反例打在失效路径上**：注册表新增第 **198** 条 ——
  把某条变异的**名字**改掉 ⇒ 清单取不到它 ⇒ 守卫必须红。
  （「有人重命名了变异而清单没跟着改」是极常见的静默失效：
  症状「矩阵检查还是绿的」与真相「那条用例没人证明了」**完全一样**。）

#### 28.4 实跑结果（2026-10-24，隔离副本 · 同一提交态）

**环境**：隔离副本 `.wts/`（detached 到本轮提交态 `089267e`）、隔离 `.env`
（只 7 个键，无真密钥）+ `frontend/node_modules` junction ⇒ 与生产同构；
不碰 D 盘、不联网、不动用户那套跑着的后端。

**g1（后端回归：`tests/` 去掉 L1-L5/evaluation）**

- **2623 passed, 5 skipped**（802.44 秒）
- ⭐ **最终提交态复跑**（提交 `b0ec7f5`：含**回填后**的 `ci.yml` 预算块 + 全部文档）
  ⇒ **2623 passed, 5 skipped**（779.61 秒）✅ 条数与上面那次**完全一致**
  ⇒ ⚠️ **为什么必须再跑一次**：整轮实跑是在 `089267e`（那时 `shard_seconds` 还处于
    「暂时移除」的过渡态）⇒ 那次 g1 **并没有覆盖**回填后的 `ci.yml`
    ⇒ 预算守卫那条用例得在**最终形态**下再绿一次，结论才站得住。

**三片变异验证**（`--shard=i/3`，**轮转**划分 ⇒ 昂贵条目被摊匀）

| 片（matrix） | 条目 | 基线(秒) | 变异(秒) | 合计(秒) | 每条(秒) | 实测需要(分钟) | 变红 | 仍绿 | 改坏 | 跳过 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1/3 | 66 | 263.4 | 625.1 | 888.5 | 9.47 | 119 | 66 | 0 | 0 | 0 |
| 2/3 | 66 | 197.5 | 555.3 | 752.8 | 8.41 | 101 | 66 | 0 | 0 | 0 |
| 3/3 | 66 | 226.2 | 635.2 | 861.4 | 9.62 | 115 | 66 | 0 | 0 | 0 |

- **合计 198 条**：**198 条变红 / 0 条仍绿 / 0 条改坏 / 0 条跳过**
  ⇒ 三片**各自**声明「这是子集」，但并集 == 全集 ⇒ **没有一个守卫是「无人证明」的**
- 实测总机时 ≈ **41.7 分钟**
  ⇒ 最慢那一片 = **14.8 分钟**（= 8 × 本机实测）
- ⚠️ 与 7-T 那轮（188 条）逐条吻合 ⇒ 注册表从 188 加到 198 条**没有引入回归**。

#### 28.5 预算回填（按上面这组实测）

| 预算项 | 7-T 之后 | **7-U 回填后** | 为什么 |
|---|---|---|---|
| `entries` | 188 | **198** | 注册表 AST 实数 |
| `per_entry_seconds` | 9.89 | **9.17** | = Σ变异 ÷ 条数（整轮实测混合均值） |
| `shard_seconds` | 920.3, 685.8, 950.4 | **888.5, 752.8, 861.4** | 每片自己的「基线+变异」实测（**替换**不是追加） |
| `baseline_seconds` | 390 | **390.0** | 整轮基线 |
| `timeout-minutes` | 130 | **120** | = ceil(max(模型, 实测) / 10) × 10 |

- ⭐ 回填后 **need 由实测决定** ⇒ 上限的含义是「**CI 允许比本机慢 8 倍**」。
- ⚠️ **因子 8 仍是猜测**（CI/本机比值**从未实测**）⇒ 上限意味着
  「CI 一旦比本机慢 8 倍就被 kill」⇒ 而 kill = **一条失败断言都没有**
  = 门禁**静默失效** ⇒ ⇒ **第一次真跑 CI 后必须用实测比值替换**。

#### 28.6 遗留

- ⭐⭐ **本节原先写的数字被 7-V 的实测推翻了**（2026-10-24）——
  原写：「**只被级联弄红**的 20 条还没处理（`officeScene.test.tsx` 19 + `virtualOffice.test.tsx` 1）」。
  ⭐ **实测真相**（把注册表里挂在两个文件上的每条变异各跑一遍、抓**完整**输出里的 FAIL 行）：
  - `officeScene.test.tsx`：**9** 条变异**各自恰好打红 1 条** ⇒ 27 条用例里
    **18 条**属于「**一个变异都碰不到它**」的「**无人证明**」档 ——
    ⚠️ **不是**「19 条只被级联弄红」；
  - `virtualOffice.test.tsx`：13 条变异**把 15 条用例全部碰得到** ⇒ **0 条无人证明**；
    但其中「工位顺序按 API 给的顺序」「前端不按活跃度重排」这 **2 条**
    只是被**别的**变异（概览过期响应 / 轮询幂等 / stopPolling 那几条大范围变异）**顺带**弄红
    ⇒ 属于「**级联**」档 ⇒ 这 2 条的性质同样**没人证明**。
  ⇒ ⇒ **真实待补 = officeScene 18 条 + virtualOffice 2 条 = 20 条**（数字对得上，
    但**归属**全变了：一半是「无人证明」，不是「级联」）。
  ⚠️ **为什么这个纠正重要**: 「级联」意味着「**有人**碰它，只是**顺带**的」；
    「无人证明」意味着「**根本没有变异冲着它去**」——
    两者的**修法与紧迫度**不同，而旧表把最严重的那一半写成了较轻的那一半。
- ⚠️ 补法与本批同款：一条对一个用例 ⇒ 但 `officeScene` 的 18 条**共用**同一批产品文件
  ⇒ 锚点要逐条重新定位（不能照抄本批的写法）。
  ⇒ 7-V 的做法见 **§29**。
- ⚠️ **「级联」本身要当心**：级联红**不是**证明（它红是因为别的东西坏了）
  ⇒ 但级联也**不等于**"这条用例没用" ⇒ 补齐时要**一条对一个**，
  否则又变成"9 条变异证明 1 条用例"。
- ⚠️ **月度配额那笔账没变**：分片**不省总机时**（3 片 = 3 份机器时间）
  ⇒ 一次整轮仍吃掉整月免费额度的一大半 ⇒ 真正的杠杆是**降跑频次**或买分钟。
- ⚠️ 本地 `dev` 比 `origin/dev` **领先 200+ 个提交** ⇒ 一次推送会触发整轮 CI
  ⇒ 推送与否是**用户决定**（本方不擅自推）。

### 29. 批次 7-V：把「用例级覆盖」从 1 个文件扩到 3 个 —— **20 条「没人证明」清零**（2026-10-24）

#### 29.1 起因：先**推翻**自己上一批的结论，再动手

- §28 做完之后，报告 §28.6 里留了一句「**只被级联弄红**的 20 条还没处理
  （`officeScene.test.tsx` 19 + `virtualOffice.test.tsx` 1）」——
  ⚠️ **这句话本身没有实测支撑**，它是从 7-U 的审计表**推**出来的。
- ⇒ 7-V 第一件事不是写变异，而是**把这句话实测一遍**：
  把注册表里挂在这两个文件上的**每一条**变异各跑一遍，抓**完整**输出里的 `FAIL` 行
  （剥 ANSI、不截尾部窗口 ⇒ 两个坑见 §37⑤），数出**每条变异究竟打红了哪几条用例**。
- ⭐ **实测推翻了旧结论**：

  | 文件 | 用例数 | 实测结果 | 真正的缺口 |
  |---|---|---|---|
  | `officeScene.test.tsx` | 27 | 挂的 9 条变异**各自恰好打红 1 条** | **18 条「无人证明」**（不是「19 条级联」） |
  | `virtualOffice.test.tsx` | 15 | 13 条变异**把 15 条用例全部碰得到** | **2 条**（工位顺序两条）**只被级联**弄红 |

- ⇒ ⇒ 真实待补 = **officeScene 18 条 + virtualOffice 2 条 = 20 条**（总数对得上，
  但**归属全变**了：最严重的那一半原被写成了较轻的那一半）。
- ⭐⭐ 顺带挖出一个更要紧的事实：`virtualOffice` 那 13 条变异里有 **4 条是「大范围」变异**
  （打红 **8~9 条**用例）——
  「概览的过期响应不再丢弃」「轮询不再幂等」「stopPolling 不清计时器 id」
  这几条一旦破坏，**整个页面的数据通路**都塌了 ⇒ 页面级的用例一起红。
  ⚠️ 这不是「变异写错了」，而是**真实的耦合**：数据通路一坏，画面上什么都对不上。
  ⇒ 它提醒了一件事：**「一条变异打红几条用例」是这个系统的真实指标**，不是变异写得好不好。

#### 29.2 补法：15 条新专属变异 + 5 条既有变异**跨文件挂载**（注册表 198 → 214）

- ⭐ **核心手法：一条变异挂两个测试文件**。
  `_run_tests` 的语义是 **OR**（任一用例文件变红即算红）⇒
  同一个行为被两份守卫文件各自断言时（"概览失败 → 显式错误态"、"点击工位 → 打开抽屉"、
  "键盘可达"、"工位顺序"、"降级横幅"），**一条变异挂两个文件**才是诚实的 ——
  它在**每个文件里各自**证明了一件事，而不是"一条变异冒充两件事"。
- ⇒ 5 条既有变异改为跨文件挂载：
  「概览失败不再走显式错误态」「降级横幅的显示条件被反转」「点击工位不再打开抽屉」
  「工位不再可键盘聚焦」「前端把工位按姓名重排」。
- ⇒ 15 条**新**专属变异（注册表 198 → 213），逐条对着**一条**用例的语义挑锚点：

  | # | 新变异 | 对准的用例 | 打红几条 |
  |---|---|---|---|
  | 1 | 场景容器退回卡片栅格 | 渲染出场景容器(.office-scene) | 1 |
  | 2 | 房间里的绿植被搬走了 | 房间环境完整 | 1 |
  | 3 | 名牌不写岗位了 | 工位带名牌(名字 + 岗位两行) | 1 |
  | 4 | 执行中的徽标类名被改了 | 执行中 → 屏幕代码滚动 + 品牌色徽标 | 1 |
  | 5 | 等审批的徽标类名被改了 | ⭐ 等审批 → 桌上待批文件 + 琥珀徽标 | 1 |
  | 6 | 空闲态也挂了徽标 | 空闲 → 杯口热气, **无**徽标 | 1 |
  | 7 | work_state 缺失就猜成空闲 | work_state 缺失 → 也按「状态未知」处理 | 1 |
  | 8 | 主状态就是等审批时也重复挂便签 | 主状态就是等审批 → **不重复**渲染便签 | 1 |
  | 9 | 零个待批也挂了便签 | 没有等审批任务 → 不渲染便签 | 1 |
  | 10 | 降级横幅永远显示 | 健康状态下没有降级横幅 | 1 |
  | 11 | 房间少了一个工位 | 6 人 → 房间 9 个位置 | 1 |
  | 12 | 空工位变得可点击了 | 空工位不可点击、无人物、无名牌 | 1 |
  | 13 | 公告板把执行中的计数算成排队 | 四个计数与 API 一致 | 1 |
  | 14 | 悬停卡不显示当前任务标题 | 悬停工位 → 浮出当前任务标题 | 1 |
  | 15 | 前端把工位按活跃度重排 | ⭐ 前端不按活跃度重排 | 1 |

- ⇒ 另加**第 214 条**：一条专门打红「跨文件共享」这条**新判据**的反例（见 §29.3）。
- ⇒ **`virtualOffice.test.tsx` 那 15 条**的专属变异与**实测打红范围**
  （「打红几条」= 这条变异在**这个文件里**打红了几条用例）：

  | 用例 | 专属变异 | 打红几条 |
  |---|---|---|
  | 概览失败 → 显式错误态 | 办公室页面守卫（概览失败不再走显式错误态） | 1 |
  | degraded → 摆出横幅 + 文案 | 办公室页面守卫（降级横幅的文案不再说「状态未知」） | 1 |
  | 健康状态下没有降级横幅 | 办公室页面守卫（降级横幅的显示条件被反转） | **2** |
  | work_state 文案表覆盖全部取值 | 办公室数据通路守卫（unknown 态没有文案） | 1 |
  | ⭐ 工位顺序按 API 给的顺序 | 办公室场景守卫（前端把工位按姓名重排） | 1 |
  | ⭐ 前端不按活跃度重排 | 办公室场景守卫（前端把工位按活跃度重排） | 1 |
  | 空名册 → 空态文案 | 办公室页面守卫（空名册的文案不再是「名册里还没有员工」） | 1 |
  | ⭐ 点击工位 → 打开抽屉 | 办公室页面守卫（点击工位不再打开抽屉） | **2** |
  | ⭐ 键盘可达 | 办公室页面守卫（工位不再可键盘聚焦） | 1 |
  | startPolling 幂等 | 办公室数据通路守卫（轮询不再幂等） | **9** |
  | stopPolling 之后再 start | 办公室数据通路守卫（stopPolling 不清计时器 id） | **8** |
  | ⭐ 过期响应被丢弃 | 办公室数据通路守卫（概览的过期响应不再丢弃） | **8** |
  | ⭐ 详情竞态 | 办公室数据通路守卫（详情的竞态守卫反转） | **2** |
  | ⭐ 详情 employee_id 对不上 | 办公室数据通路守卫（详情不校验 employee_id） | **2** |
  | 详情失败 → 记 error | 办公室数据通路守卫（详情失败不再记 error） | 1 |

  - ⭐ **「无人证明」清零**：15 条用例**每一条**都有专属变异认领 ⇒
    严口径 **13/15**（打红 1 条）+ **2/15**（打红 2 条，但认领明确）。
  - ⭐ **`officeScene` 27 条**：**25 条**打红 1 条、**2 条**打红 2 条 ⇒ 同样 **0 条无人证明**。
  - ⭐ **打红范围分布**（实测）：`officeScene` 27 条变异里 **25 条打红 1 条**、**2 条打红 2 条**；
    `virtualOffice` 15 条里 **8 条打红 1 条**、**4 条打红 2 条**、**3 条打红 8~9 条**。
  - ⚠️ **打红 8~9 条的那几条不是「变异写坏了」**：数据通路一坏，画面上什么都对不上
    ⇒ 那是**真实的耦合** ⇒ 它们的价值恰恰在于"能一次打红一片"。

- ⭐⭐ **挑锚点的纪律（本批踩到并解决的三处）**：
  1. **锚点要能区分同一文件里的两处相似代码**：
     `employee.title || '未声明岗位'` 在 `OfficeDesk.tsx` 里出现**两次**
     （aria-label 与名牌）⇒ 不限定就会命中错的那处 ⇒ 锚点必须带上 `office-nameplate-title`。
  2. **改动必须只伤那一条用例在意的东西**：
     「空闲态也挂了徽标」不能写成"把 idle 画成 running"（那会**级联**到别的用例），
     只能改 `BADGE_SUFFIX` 里 idle 那一档 ⇒ 于是「执行中/等审批/排队/未知」四态**原封不动**。
  3. **排序要稳定**：「按活跃度重排」用 `-1/1` 权重会把"全是 running"的那一组也打乱
     ⇒ 级联到「工位顺序」那条 ⇒ 改用 `0/1` 权重（同态保持原序）才只伤目标那一条。

#### 29.3 ⭐⭐ 守卫判据④必须放宽 —— 而且要**证明**它能变红

- 7-U 的判据④是「**一条**变异不能被**两条**用例认领」（**全局**一对一）。
  ⇒ 7-V 一旦让一条变异挂两个受管文件，规则⑤（"挂在受管文件上的变异必须被某条用例认领"）
  就要求它在**两个文件里都被认领** ⇒ **全局一对一与规则⑤直接互斥** ⇒ 矩阵必然整片红。
- ⇒ 判据④改成 **按文件分组**：`owners[(文件, 变异)] ⇒ 同一文件内一对一`，跨文件共享合法。
- ⭐ **「合法」这件事本身也要钉住**：新增用例 `test_allows_cross_file_sharing`
  断言真清单里那 5 条跨文件共享的变异**不许**被判成冲突
  ⇒ 否则判据哪天被改回全局一对一，症状是「清单突然坏了」，而真相是「判据被改窄了」。
- ⇒ 注册表第 **214** 条就是这个反例：把判据改回"跨文件也算冲突"
  ⇒ 实测 **3 failed / 6 passed** ⇒ **守卫确实会红** ✅
  （⚠️ 只改**判据那一行** ⇒ 文件仍能编译 ⇒ 是「守卫红了」而不是「文件坏了」——
  后者会被脚本判成 `broken` ⇒ 那条变异**不算数**。）
- ⇒ 覆盖矩阵清单（`backend/tests/data/frontend_case_coverage.json`）从
  **1 个文件 / 11 条用例**扩到 **3 个文件 / 53 条用例**（traceDegradation 11 + officeScene 27 + virtualOffice 15），
  与注册表里挂在这三个文件上的变异**一一对应**（同文件内）。


#### 29.4 实跑结果（2026-10-24，隔离副本 · 同一提交态）

**环境**：隔离副本 `.wts/`（隔离 `.env` + `frontend/node_modules` junction）⇒ 与生产同构；
不碰 D 盘、不联网、不动用户那套跑着的后端。

**g1（后端回归：`tests/` 去掉 L1-L5/evaluation）**

- **2624 passed, 5 skipped**（810.47 秒）
- ⭐ **最终提交态复跑**（`c1d6c1a`，含全部文档提交 + 回填后的 `ci.yml`）：
  **2624 passed / 5 skipped**（938.62 秒，rc=0，0 failed / 0 error）✅
  ⇒ 与上一条**条数完全一致** ⇒ 「全量通过」的结论来自**最终提交态**，
  不是某个中间态（⇒ 「同一提交态」这条纪律不是口号）。
  ⚠️ 两次耗时差 128 秒（810 → 939）⇒ 同一套用例的墙钟波动约 **16%**
  ⇒ 拿单次耗时当"实测秒数"用时，得知道它本身有这么大抖动。

**三片变异验证**（`--shard=i/3`，**轮转**划分 ⇒ 昂贵条目被摊匀）

| 片（matrix） | 条目 | 基线(秒) | 变异(秒) | 合计(秒) | 每条(秒) | 实测需要(分钟) | 变红 | 仍绿 | 改坏 | 跳过 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1/3 | 72 | 346.7 | 904.8 | 1251.5 | 12.57 | 167 | 72 | 0 | 0 | 0 |
| 2/3 | 71 | 235.4 | 777.7 | 1013.1 | 10.95 | 136 | 71 | 0 | 0 | 0 |
| 3/3 | 71 | 234.9 | 717.1 | 952.0 | 10.1 | 127 | 71 | 0 | 0 | 0 |

- **合计 214 条**：**214 条变红 / 0 条仍绿 / 0 条改坏 / 0 条跳过**
  ⇒ 三片**各自**声明「这是子集」，但并集 == 全集 ⇒ **没有一个守卫是「无人证明」的**
- 实测总机时 ≈ **53.6 分钟**（最慢那片 20.9 分钟）
  ⇒ ⚠️ **分片不省总机时**（3 片 = 3 份机器时间）⇒ 月度配额那笔账**没变**。

#### 29.5 预算回填（按上面这组实测）

| 预算项 | 7-U 之后 | **7-V 回填后** | 为什么 |
|---|---|---|---|
| `entries` | 198 | **214** | 注册表 AST 实数 |
| `per_entry_seconds` | 9.17 | **11.21** | = Σ变异 ÷ 条数（整轮实测混合均值） |
| `shard_seconds` | 888.5, 752.8, 861.4 | **1251.5, 1013.1, 952.0** | 每片自己的「基线+变异」实测（**替换**不是追加） |
| `baseline_seconds` | 390 | **390** | 整轮基线（**用例文件没变** ⇒ 不变） |
| `timeout-minutes` | 120 | **170** | = ceil(max(模型, 实测) / 10) × 10 |

- ⭐ 回填后 **need 由实测决定** ⇒ 上限的含义是「**CI 允许比本机慢 8 倍**」。
- ⚠️ **因子 8 仍是猜测**（CI/本机比值**从未实测**）⇒ 上限意味着
  「CI 一旦比本机慢 8 倍就被 kill」⇒ 而 kill = **一条失败断言都没有**
  = 门禁**静默失效** ⇒ ⇒ **第一次真跑 CI 后必须换成实测比值**。
- ⚠️ **过渡态的做法值得记一笔**：注册表一改（198 → 214），旧的 `shard_seconds`
  **立刻退化成「偏低的下界」**（新加的 15 条全是前端 vitest 条目，比混合均值贵）
  ⇒ 过渡提交里**先把该字段移除**（让工具明说「回落模型(未实测)」），
  `per_entry_seconds` 先按**条目构成校准**成一个过渡值并**写清它是过渡值**，
  等整轮实跑回来再回填 ⇒ ⇒ 宁可中间态"看起来不够精确"，也不要拿旧测量冒充现状。

#### 29.6 遗留

- ⚠️⚠️ **CI 成本被这批推高了约 40%**（实测，别只看条数）：
  - 7-U：单片本机 ≈ **14.8 分钟** ⇒ 按因子 8 ⇒ 单片上限 **119 分钟**
  - 7-V：片 1 本机 = 基线 346.7s + 变异 904.8s = **1251.5 秒 ≈ 20.9 分钟**
    ⇒ 按因子 8 ⇒ 单片上限 **167 分钟**
  - ⇒ 原因：新加的 15 条**全是前端 vitest 条目**（`officeScene` 14 + `virtualOffice` 1）
    ⇒ 实测**整轮混合均值从 9.17 秒/条涨到 11.21 秒/条**（7-U → 7-V）
    ⇒ 而片 1 的实测每条 = **12.57 秒**（904.8 ÷ 72）⇒ 正是 7-T 那条纪律
    「**加贵条目 ≠ 加 N × 均价**」的又一次应验。
    ⚠️ 口径说明：**12.57 是片 1 的整片均值**，不是「15 条新条目各自的单价」
    —— 逐条计时目前**还没有**（见 §29.6 最后一条），所以这里只报**片级实测**。
  - ⭐ **但「上限 167 分钟」不等于「CI 会烧 500 分钟」**：
    上限是 **deadline**，真正的消耗 = **真实运行时长** = 真实比值 × 本机总时长。
    ⇒ 而真实比值**从未实测**（因子 8 是**猜测**）
    ⇒ ⇒ **第一次真跑 CI 后立刻量出这个比值**，是眼下**最值钱**的一步：
    比值 ≈ 3 ⇒ 一轮 ≈ **160 分钟**（53.6 × 3，配额可承受）；
    比值 = 8 ⇒ 一轮 ≈ **430 分钟**（53.6 × 8，吃掉整月额度）。

- ⚠️ **`frontend/tests/officeFullscreen.test.tsx`（19 条用例）还没进覆盖矩阵**
  ⇒ 它是 7-S「两层全屏」那批的守卫，注册表里已有 **17** 条变异引用它
  ⇒ 但**用例级**还没登记 ⇒ 下一批（7-W）的候选。
  ⇒ ⚠️ 但按上面的成本账，**每加一条前端用例级变异 ≈ +12~13 秒/轮**
  （**探针上界**：officeScene 12.8s / virtualOffice 12.0s —— 不是整轮实测的单条单价）
  ⇒ 加之前要先决定「这批前端条目还要不要再涨」。
- ⚠️ **严口径只做到「每条用例有专属变异」，没做到「每条专属变异只打红它那一条」**：
  实测里仍有 **4 条**变异打红 **2 条**用例（横幅反转 / 点击工位 / 详情竞态 / 详情 employee_id），
  另有 **3 条**打红 **8~9 条**（数据通路那三条大范围变异）⇒ 它们的**认领**是明确的，
  但「只打红那一条」这条更强的性质**没满足**。
  ⇒ 要满足它，得把「横幅反转」「点击工位」这类**成对**的性质**拆成两条**
  （"要有"与"不能有"各一条）—— 7-V 只拆了横幅的一半。
- ⚠️ **「大范围变异」是系统真实耦合，不是变异写坏了**：数据通路一坏，画面上什么都对不上
  ⇒ 这类变异的价值恰恰在于"它能一次打红一片" ⇒ 不必强行拆窄。
- ⚠️ **月度配额那笔账没变**：一次整轮仍吃掉整月免费额度的一大半
  ⇒ 真正的杠杆是**降跑频次**或买分钟。
- ⚠️ **逐条计时还没有**：变异脚本目前只报**片级**实测（基线/变异/合计）
  ⇒ 「**哪几条**变异贵」仍然只能靠推断（本报告里 12.57 秒/条是**片 1 的整片均值**，
  不是那 15 条各自的单价）
  ⇒ ⇒ 成本模型**彻底改成按被测文件 / 按条目算**（探针产出逐条计时 →
  预算模块消费实测数据、删掉人肉常数）仍是候选。
- ⚠️ 本地 `dev` 比 `origin/dev` **领先 200+ 个提交** ⇒ 一次推送会触发整轮 CI
  ⇒ 推送与否是**用户决定**（本方不擅自推）。

### 30. 批次 7-W：把成本账目从**人肉常数**变成**逐条实测**（2026-10-24）

#### 30.1 起因：预算里的两个关键数**都是猜的**

- `ci.yml` 的 `@budget per_entry_seconds` 是**人肉常数** ——
  「实测」二字只活在旁边的散文里 ⇒ 而散文会被下一个人改口径、悄悄换掉数字，
  **没有任何东西会红**。
- `@budget safety_factor: 8`（=「CI 比本机慢多少倍」）**从未实测**，
  却是「`timeout-minutes` 该给多少」的**唯一**依据。
- 7-V 实测又证明：**加贵条目 ≠ 加 N × 均价**
  （新增 15 条前端 vitest 条目 ⇒ 整轮混合均值 9.17 → 11.21 秒/条）
  ⇒ 想回答「每加一条前端用例值不值」，成本必须能**从数据算出来**。

#### 30.2 做法：**逐条计时** + 机器可读的**成本制品**

- `verify_e2e_catches_regressions.py`
  - 行为变异循环里**逐条计时**（只包住「跑测试」那段；变异写入与还原不算成本）
  - 新增 `--timings-out <路径>`：把本轮逐条耗时写成 **JSON 制品**
    （`measured` / `not_ran` / `by_file` / `slowest` / `totals`）
  - 渲染抽成纯函数 ⇒ 守卫能拿**真实渲染出来的行**去撞 CI 的**真实闸门正则**
  - ⚠️ **不改**：结论行逐字不变、产品行为不变、判定口径不变
- 新守卫 `tests/test_mutation_timing_artifact_guard.py`（**15** 条），
  并**登记进变异清单**（注册表 **214 → 216**）⇒ 每轮 CI 都持续证明它能红。

**⭐ fail-closed（这批最要紧的一条）**

- 没跑成的条目（`ran=False`）**不进**求和 ⇒ 单独进 `not_ran`。
- 理由：「没跑成的样本」若以极短耗时混进成本表，就是一行**看不出问题**的假数据
  ⇒ 比「表里少一行」危险得多（后者一眼看得出）。
- ⚠️ 这条守卫**当场就抓到了一个真 bug**：制品的 `measured` 条目**没带 `ran` 字段**
  ⇒ 消费方无法自查 ⇒ 已修。

#### 30.3 ⭐⭐ 实测数据**推翻**了我们对「贵在哪」的直觉

- ⚠️ 动手之前的直觉是：「前端 vitest 最贵 ⇒ 优化前端」。
  ⇒ **实测不是这么回事**（216 条整轮，逐条实测）：

  | | 条目数 | 耗时 | 占比 | 每条 |
  |---|---|---|---|---|
  | 前端（vitest） | 64 | 677.4 秒 | **31.2%** | 10.59 秒 |
  | 后端（pytest） | 152 | 1495.3 秒 | **68.8%** | 9.84 秒 |

- ⭐ 而且成本**极度集中**（不是均匀摊在 216 条上）：

  | | 条目数 | 占整轮变异阶段 |
  |---|---|---|
  | 最贵 10% 的条目 | 21 | **36.9%** |
  | 最贵 20% 的条目 | 43 | **51.4%** |
  | 最贵 50% 的条目 | 108 | 77.6% |

- ⭐⭐ **单点元凶**：`tests/test_model_preload_gate_guard.py`
  —— **8** 条变异 = **455.6 秒**（每条 **56.94** 秒）= 整轮变异阶段的 **21.0%**。
  ⇒ 这正是 7-T 那条纪律的又一次应验：
  **成本由「被测对象有多重」决定，不由「清单里有多少条」决定**。

- 按**被测文件**归因的前几名（每条变异的秒数归到它挂的用例文件）：

  | 用例文件 | 种类 | 条目 | 秒 | 每条 |
  |---|---|---|---|---|
  | `test_model_preload_gate_guard.py` | pytest | 8 | 455.6 | **56.94** |
  | `officeScene.test.tsx` | vitest | 27 | 323.6 | 11.98 |
  | `virtualOffice.test.tsx` | vitest | 15 | 217.6 | 14.50 |
  | `officeFullscreen.test.tsx` | vitest | 17 | 176.0 | 10.35 |
  | `test_permissions_semantics.py` | pytest | 2 | 110.4 | **55.18** |
  | `test_health_semantics_guard.py` | pytest | 6 | 104.7 | 17.45 |

#### 30.4 ⭐⭐⭐ 真正的降本杠杆：**「只跑目标用例」**（实测潜力 + 一个实质性的代价）

- 既然每条变异都把**整个用例文件**重跑一遍 ⇒ 那就用 `-t`（vitest）/ `::test_name`（pytest）
  **只跑它声称守护的那一条**。实测三组对照：

  | 用例文件 | 用例数 | 整文件跑 | 只跑 1 条 | 省 |
  |---|---|---|---|---|
  | `test_model_preload_gate_guard.py`（pytest） | 17 | 68.27 秒 | **3.31 秒** | **95.2%** |
  | `test_permissions_semantics.py`（pytest） | 16 | 62.59 秒 | **2.77 秒** | **95.6%** |
  | `officeScene.test.tsx`（vitest） | 27 | 14.23 秒 | 9.72 秒 | 31.7% |

  ⇒ ⭐ **后端省 ~95%**（那些守卫的**每条用例本身就很重**，固定成本可忽略）；
  ⇒ **前端只省 ~32%**（vitest 的启动 + 转译是固定成本，占大头）。
  ⇒ 按 216 条整轮的构成推算：变异阶段 **2172.7 秒 → 约 670 秒**（省 ~**69%**），
  整轮 **49.7 分钟 → 约 16 分钟** ⇒ 单片上限 170 → 约 **75 分钟**。
  ⚠️⚠️ **这是上界**：它假设**每条**变异都有明确的目标用例 ——
  而现在的用例级清单只覆盖 **3 个前端文件 / 53 条用例**，
  **后端一条都没有** ⇒ 落地前必须先补后端映射（见 §30.6）。

- ⚠️⚠️ **但它有一个实质性的代价，必须说清楚（不能只报收益）**：
  - 7-V 建立的**严口径** = 「有一条冲着它来的变异」**且**「同一文件里其余用例保持绿」。
  - ⇒ 改成只跑目标用例后，CI 轮**不再验证「其余用例保持绿」**
    ⇒ **严口径降级成宽口径**。
  - ⇒ 而且**必须 fail-closed**：用例名对不上（被改名）⇒ 过滤匹配到 **0** 条
    ⇒ 「没跑到测试」与「跑完了没红」在返回码上**长得一样** ⇒ 必须**点名跳过**，
    绝不能静默当绿（否则就是**门禁静默失效**）。
  - ⇒ 所以这件事**不是纯优化**，是一笔「**验证强度 ↔ 机时**」的交易
    ⇒ **需要用户拍板**，下一批（7-X）再动。

#### 30.5 实跑结果（2026-10-24，隔离副本 · 同一提交态 `083afea`）

**g1（提交态 `083afea`）**

- **2639 passed, 5 skipped**（1008.87 秒）
  ⇒ 比 7-V 的 2624 多 **15** 条 = 正好是本批新增守卫的条数 ✅
- ⭐ **最终提交态复跑**（`8e8c2e3`，含全部文档提交 + 回填后的 `ci.yml`）：
  **2639 passed / 5 skipped**（982.50 秒）✅ 与上面**条数完全一致**
  ⇒ 「全量通过」的结论来自**最终提交态**，不是某个中间态。
  ⚠️ 两次耗时差 26 秒（1008.87 → 982.50，抖动 ≈ **2.6%**）
  ⇒ 7-V 那次同一套用例的抖动是 **16%** ⇒ **抖动大小本身会变**
  ⇒ 所以「用单次耗时当实测值」这件事的误差，比想象中更不稳定。

**三片变异验证**（`--shard=i/3`，**轮转**划分）

| 片（matrix） | 条目 | 基线(秒) | 变异(秒) | 合计(秒) | 每条(秒) | 实测需要(分钟) | 变红 | 仍绿 | 改坏 | 跳过 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1/3 | 72 | 346.2 | 917.4 | 1263.6 | 12.74 | 169 | 72 | 0 | 0 | 0 |
| 2/3 | 72 | 234.5 | 603.3 | 837.8 | 8.38 | 112 | 72 | 0 | 0 | 0 |
| 3/3 | 72 | 218.2 | 657.4 | 875.6 | 9.13 | 117 | 72 | 0 | 0 | 0 |

- **合计 216 条**：**216 条变红 / 0 条仍绿 / 0 条改坏 / 0 条跳过**
  ⇒ 三片**各自**声明「这是子集」，但并集 == 全集 ⇒ **没有一个守卫是「无人证明」的**
- 实测总机时 ≈ **49.6 分钟**（最慢那片 21.1 分钟）

**逐条耗时（成本制品合并）**

- 已测 **216** 条 / 合计 **2172.7 秒** / 每条 **10.06 秒**
- 前端 **64** 条 = **677.4 秒**（31.2%）
  ｜ 后端 **152** 条 = **1495.3 秒**（68.8%）
  ⇒ 与片 1 的结论一致：**后端才是大头**

**预算回填**

| 预算项 | 过渡态 | **回填后** |
|---|---|---|
| `entries` | 216 | **216** |
| `per_entry_seconds` | 11.15（过渡值） | **10.06** |
| `shard_seconds` | *（已移除）* | **1263.6, 837.8, 875.6** |
| `timeout-minutes` | 170 | **170** |

⇒ need = max(模型 169, 实测 169) ⇒ timeout **170**


#### 30.6 遗留与下一批

- ⭐⭐ **「只跑目标用例」是下一批（7-X）的主线**，但它需要三件先备的东西：
  1. **后端也要有用例级映射**（pytest 函数名，容易提取）——
     现在的清单只覆盖 **3 个前端文件 / 53 条用例**，
     而后端占成本的 **68.8%** ⇒ 不补后端，这个杠杆只吃到三成。
  2. **0 条匹配必须 fail-closed**（点名跳过，绝不静默当绿）。
  3. **严口径降级的取舍要用户拍板**（验证强度 ↔ 机时）。
- ⚠️ **`safety_factor: 8` 仍是猜测** ⇒ 第一次真跑 CI 后，
  **从 CI 日志里那行「⏱ 成本制品: … 每条 Y 秒」直接读出 CI 的每条秒数**
  ⇒ 与本机比值即可算出真实倍率 ⇒ 把猜测换成实测。（本批已把这句话**印在 CI 日志里**。）
- ⚠️ **逐条计时只覆盖行为变异**（冗余断言分析那个循环没计时）——
  那部分条数很少，暂不影响成本账。
- ⚠️ 本地 `dev` 比 `origin/dev` **领先 200+ 个提交** ⇒ 一次推送会触发整轮 CI
  ⇒ 推送与否是**用户决定**（本方不擅自推）。

### 31. 批次 7-X（阶段一）：「这条变异打红了哪几条用例」—— **测出来**，而不是人写映射表（2026-10-24）

> ⚠️ **本阶段只做观测**：不改跑法、不改判定口径、不改产品行为。
> 真正的「只跑目标用例」（省机时的大头）在**阶段二**，需要**用户拍板**（见 §31.6）。

#### 31.1 为什么先做这一步（而不是直接改跑法）

- 7-W 实测证明：「只跑目标用例」是唯一的大杠杆（后端实测省 **95%**，见 §30.4）。
- 但它需要一张 `mutation → 用例` 的映射表。而**人写的映射表会静默过期**：

  | 人写的那张会怎么坏 | 症状 |
  |---|---|
  | 用例被改名 ⇒ 映射指空 | 过滤匹配到 **0** 条 |
  | 「没跑到测试」与「跑完了没红」返回码**长得一样** | ⇒ **门禁静默失效** |

- ⇒ 映射表必须**从完整输出里抽**（实测），不是人写。
- ⇒ 本阶段就只做这一件事：**让制品自己记下「每条变异打红了哪几条用例」**。

#### 31.2 ⭐⭐ 实测踩出来的四个坑 —— **手写夹具全错**

⚠️ 本批先按「想当然」写了解析器与守卫，**守卫全绿**，然后**真跑一遍**抓原始字节 ⇒ 四个地方全错：

| 跑者 | 手写夹具（想当然） | **实测原文** | 不改会怎样 |
|---|---|---|---|
| vitest | `FAIL  tests/x.test.tsx > suite > case` | `\x1b[31m\x1b[1m\x1b[7m FAIL \x1b[27m…`（**带 ANSI 颜色码**） | 行首是 ESC 而不是 `FAIL` ⇒ 正则**永远**匹配不上 ⇒ 抽取器**静默失明** |
| pytest | `FAILED tests/x.py::test_a - …` | `FAILED tests\x.py::test_a - …`（**Windows 反斜杠**） | 映射表里的用例名与命令行 nodeid **长得不一样** ⇒ 过滤匹配 0 条 |
| vitest | （完全没想到） | 输出里还有一堆**含 "fail" 字样但**不是**失败用例**的行 | 映射表里多出一堆**根本不存在的用例名** |
| pytest 参数化 | （完全没想到） | 非 ASCII 参数被转义成 `\uXXXX` 形态 | 归一化路径时把**转义里的反斜杠**也换成 `/` ⇒ nodeid **损坏** ⇒ 过滤匹配 0 条 |

- ⇒ **纪律**：守卫的夹具必须是**真跑一遍抓回来的原始行**（带 ANSI、带反斜杠、带噪声、带转义），
  **不是**手写的理想形态。
- ⇒ 否则症状（一切正常）与真相（抽取器失明）**完全一样** ——
  正则写对了、守卫全绿、真实输出一行都抽不到。
- ⇒ **纪律**：**归一化只能动该动的那一段** ——
  路径归一化**只准改 `::` 之前**的路径部分；参数部分**原样保留**
  （否则改的不是路径，是**数据**）。

⚠️ 第四个坑是**第一轮整轮跑完后**才暴露的：我去**检查映射表里用例名的可用性**，
看见 `test_unrelated_number_is_not_expanded[/u62a5/u9500…]` ⇒ **`\uXXXX` 的反斜杠变成了正斜杠**
⇒ nodeid 被**损坏** ⇒ 拿它当过滤器必然匹配 0 条。
⇒ ⭐ **教训**：「归一化」这类操作最容易**连坐** ⇒ 必须问「我要改的到底是**哪一段**」。

⚠️ 另有一处**隐患**（不是 bug，是设计味道）：本批新造的 `_ANSI_RE` 与文件里**早已存在**的
同名常量**后定义覆盖先定义** ⇒ 行为取决于它们在文件里的**先后顺序**
⇒ 已收敛成复用既有的 `_strip_ansi`（**同一件事只能有一个出处**）。

#### 31.3 做法：抽取器 + 接线 + 制品 + 日志行

| 件 | 是什么 | 为什么要**抽成纯函数** |
|---|---|---|
| `_failed_test_names(out)` | 从**完整**输出里抽失败用例名 | 守卫能**直接断言**它，不用跑整轮变异 |
| `_cases_for_verdict(verdict, out)` | 「**什么时候**该点名」：只有「红」才点 | 绿/坏/没跑成**都不该**点名 —— 点名了等于替没红的守卫背书 |
| `_entry_record(...)` | 造一条变异的**逐条记录**（含 `cases`） | 循环里造的字典**此前没人守** ⇒ 有条变异打偏了（见 §31.4.1） |
| `_render_coverage(t)` | 渲染「变红 N 条(其中点名用例 M 条)」 | 失明时 M<N ⇒ 差异**当场**出现在 CI 日志里 |

- 成本制品（`--timings-out`）：每条记录多一个 `cases` 字段；
  `totals` 多 `red_entries` / `red_entries_with_cases`；**schema 1 → 2**。
- ⭐ **fail-closed 的形态不是「禁止出现」，而是「出现时必须被看见」**：
  「red 却没点名用例」**不禁止**，但必须**暴露在 `totals.red_entries_with_cases` 里**
  ⇒ 否则抽取器失明了也没人知道。

#### 31.4 守卫与变异

- 新守卫 `backend/tests/test_mutation_failed_cases_guard.py`（**29** 条）：
  ① 解析（9 条：两种跑者的格式 / **只认行首标记词** / 空输出返回空 / **实测夹具**）
  ② 接线（5 条：红才点名、绿/坏/没跑成不点名）
  ③ 记录形状（4 条：记录带 `cases` / **记录 → 制品的形状契约** / 记录**拷贝**入参）
  ④ 制品（5 条：`cases` 字段在 / 覆盖度可推导 / **失明必须暴露** / 绿不该有点名）
  ⑤ 日志行（4 条：两个数都印 / 失明看得见 / **绝不含「跳过」二字**）
- 注册表 **216 → 222**（新增 **6** 条**专属变异**，
  全部变异抽取器自身 ⇒ 与已有 12 条同类先例一致（变异脚本自身被变异共 18 条））：
  ① 不剥 ANSI ② 不归一化路径 ③ 绿/坏也点名 ④ 制品不落 `cases`
  ⑤ 覆盖度不看 `cases` ⑥ 日志不印覆盖度
- ⚠️ 新增变异**全部**只改**判据那一行** ⇒ 文件仍能编译
  ⇒ 是「守卫红了」而不是「文件坏了」（后者会被判成 `broken` ⇒ 那条变异**不算数**）。

#### 31.4.1 ⭐⭐ 实测抓到一条**打偏的变异**（它「仍绿」，而真因不是守卫坏了）

- 首轮实跑（片 1）报出：**6 条新变异里 1 条仍绿** ⇒ 它**打偏了**。
- ⭐ 真因：那条变异改的是**循环里**的记录字典（`"cases"` → `"cases_dropped"`），
  而守卫只测了制品构建器（拿**合成**记录喂它）
  ⇒ 守卫**一条断言都没碰到** ⇒ 那条变异**等于什么都没改** ⇒ **什么都没证明**。
- ⇒ 症状（「守卫坏了」）与真相（「变异打偏了」）**长得一样**。
- ⇒ **修法**：把被守护的构造**本身**也抽成纯函数（`_entry_record`）
  ⇒ 守卫能直接断言「记录带 `cases`」+「记录 → 制品的**形状契约**」
  ⇒ 那条变异终于有东西可打。
- ⇒ 顺带暴露并堵上了一个**真实缺口**：循环里造的那条记录**此前没人守**。
- ⇒ **纪律**（已写进 AGENTS §40 ⑤）：写专属变异时先问
  「**我改的东西，有守卫在断言吗**」。
- ⭐ 修完复跑：这 6 条**全部变红** ✅

#### 31.5 实跑结果（2026-10-24，隔离副本 · 提交态 `279debc`）

**g1（全量 pytest，提交态 `b40aa1a`）**

- **2668 passed / 5 skipped**（940.28 秒 = 15 分 40 秒）
  ⇒ 比 7-W 那轮的 2639 多 **29** 条 = **正好是本批新增守卫的条数** ✅
- ⚠️ 「全量通过」的结论来自**最终提交态**（含报告 §31 与回填后的 `ci.yml`），
  不是某个中间态。
- ⭐ 脚本与守卫在 `279debc`（整轮实跑的提交态）→ `b40aa1a`（最终态）之间
  **逐字节一致**（只改了 `ci.yml` 与本报告）⇒ 「222 条全红」的结论对最终态同样成立。

**三片变异验证**（`--shard=i/3`，轮转划分）

| 片 | 条目 | 基线(秒) | 变异(秒) | 合计(秒) | 每条(秒) | 实测需要(分钟) | 变红 | 仍绿 | 改坏 | 跳过 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1/3 | 74 | 331.9 | 896.9 | 1228.8 | 12.12 | 164 | 74 | 0 | 0 | 0 |
| 2/3 | 74 | 248.2 | 781.8 | 1030.0 | 10.56 | 138 | 74 | 0 | 0 | 0 |
| 3/3 | 74 | 306.5 | 892.4 | 1198.9 | 12.06 | 160 | 74 | 0 | 0 | 0 |

- **合计 222 条**：**222 条变红 / 0 条仍绿 / 0 条改坏 / 0 条跳过**
- ⭐⭐ **抽取器覆盖度 = 222 / 222 = 100.0%** ⇒ **零失明**
  ⇒ 「每条变异打红了哪几条用例」这件事**第一次被实测出来**。

**mutation → 用例 映射（实测）**

- 被点名的用例实例 **424** 次 / **不同用例 363** 个 / 涉及 **82** 个文件
- 每条变异平均点名 **1.91** 条
- ⭐ **全量映射已落成快照**：`deliverables/engineering-assurance/7X-mutation-case-map.snapshot.json`
  （96 KB / 222 条目）
  ⚠️ **它是证据，不是配置** ⇒ 文件里带 `_note` 明说
  「用例被改名 ⇒ 这份快照会**静默过期**」⇒ 阶段二把它变成配置时，
  **必须**同时加「新鲜度守卫」+「0 条匹配 fail-closed」。
- 示例（摘自制品）：

- **Milvus flush 守卫（删掉产品里的 flush 调用）**
  - `tests/test_milvus_flush_guard.py::TestAddDocumentsFlush::test_insert_is_followed_by_flush`
  - `tests/test_milvus_flush_guard.py::TestAddDocumentsFlush::test_flush_failure_propagates`
  - `tests/test_milvus_flush_guard.py::TestAddDocumentsFlush::test_flush_also_called_without_metadata`
- **假 LLM 守卫（改成一个不存在的工具名）**
  - `tests/test_fake_llm_scripts.py::TestFakeLLMScripts::test_every_script_tool_name_exists`
  - `tests/test_fake_llm_scripts.py::TestFakeLLMScripts::test_action_scripts_use_namespaced_names`
  - `tests/test_fake_llm_scripts.py::TestFakeLLMScripts::test_repeated_call_is_answered_with_text_to_terminate_loop`
  - `tests/test_fake_llm_scripts.py::TestFakeLLMScripts::test_approval_loop_action_is_scripted`
- **query 补全门控（去掉上下文判断 = 回到数字污染的 bug）**
  - `tests/test_query_normalize_gating.py::TestNoPollutionOnUnrelatedNumbers::test_unrelated_number_is_not_expanded[\u62a5\u9500\u91d1\u989d`
  - `tests/test_query_normalize_gating.py::TestNoPollutionOnUnrelatedNumbers::test_unrelated_number_is_not_expanded[2024`
  - `tests/test_query_normalize_gating.py::TestNoPollutionOnUnrelatedNumbers::test_unrelated_number_is_not_expanded[\u9650\u989d\u662f`
  - `tests/test_query_normalize_gating.py::TestNoPollutionOnUnrelatedNumbers::test_unrelated_number_is_not_expanded[\u7248\u672c`
  - `tests/test_query_normalize_gating.py::TestNoPollutionOnUnrelatedNumbers::test_regression_amount_case_exactly`
  - `tests/test_query_normalize_gating.py::TestGatingIsActuallyWired::test_guard_would_fail_without_gating`
- **user_roles DDL 单一真相源（把 NOT NULL 去掉 = 回到弱约束副本）**
  - `tests/test_ddl_single_source_guard.py::TestSchemaIsSingleSource::test_schema_is_declared_not_null`
  - `tests/test_ddl_single_source_guard.py::TestActualSchemaOnDisk::test_ensure_creates_not_null_columns`
  - `tests/test_ddl_single_source_guard.py::TestActualSchemaOnDisk::test_idempotent_second_call`
  - `tests/test_ddl_single_source_guard.py::TestActualSchemaOnDisk::test_reuses_caller_connection`
  - `tests/test_ddl_single_source_guard.py::TestActualSchemaOnDisk::test_null_role_id_rejected`
  - `tests/test_ddl_single_source_guard.py::TestGuardCanGoRed::test_missing_not_null_really_allows_null`
- **chat_invoke 不落 span（计量出口自废 = 覆盖率归零）**
  - `tests/observability/test_llm_span_coverage_guard.py::test_graph_node_llm_call_writes_exactly_one_llm_span`
  - `tests/observability/test_llm_span_coverage_guard.py::test_chat_invoke_and_callback_do_not_double_count`
  - `tests/observability/test_llm_span_coverage_guard.py::test_three_calls_write_three_spans`

**逐条耗时（成本制品合并）**

- 已测 **222** 条 / 合计 **2565.5** 秒 / 每条 **11.56** 秒
- ⭐ 与 7-W 那轮（216 条 / 2172.7 秒 / 每条 10.06 秒）对比 ⇒ 见 §31.6 的抖动说明

**预算回填**

| 预算项 | 过渡态 | **回填后** |
|---|---|---|
| `entries` | 222 | **222** |
| `per_entry_seconds` | 10.06（旧口径） | **11.56** |
| `shard_seconds` | *（已移除）* | **1228.8, 1030.0, 1198.9** |
| `timeout-minutes` | 170 | **165** |

⇒ 每片 need = max(模型, 实测)（预算工具的口径）⇒ 最慢那片 **164** 分钟
⇒ timeout **165**（**上限是 deadline，不是目标**）

#### 31.6 遗留与下一批（7-X 阶段二：**需要用户拍板**）

- ⚠️⚠️ **阶段二才是真正省钱的那一步**（默认改成「只跑目标用例」），
  而它有一笔**实质性的代价**（§30.4 已列）：CI 轮**不再验证「同文件里其余用例保持绿」**
  ⇒ 7-V 的**严口径降级成宽口径**。
- ⚠️⚠️ **2026-10-24 批次 7-Y 实测订正**：**「阶段二才是真正省钱的那一步」这个前提不成立** ——
  §30.4 的「省 ~69%」是按**同进程内**的秒数比值算的（**上界**），
  而真实实现里**每条目标用例各起一次跑者进程** ⇒ **固定成本被乘以了用例数**：
  - 「每条用例一个进程」⇒ 实测**反而慢 57.6%**；
  - 「一次进程跑该文件的所有目标用例」⇒ 实测**只省 16.0%**。
  ⇒ ⇒ **建议阶段二先不做**（收益 ~16% 撑不起「永久失去其余用例保持绿」这条性质）
  ⇒ 详见 **§33**。
- ⇒ 阶段二的**前置**（缺一不可）：
  1. **映射表必须入库**（本批已把它**测出来**，但它现在是**证据**，不是**配置**），
     且**必须有新鲜度守卫** ⇒ 否则它会退化成 §31.1 说的「人写的映射表」，
     重新踩回静默过期那条路；
  2. **0 条匹配必须 fail-closed**（点名跳过，绝不静默当绿）；
  3. **保留一条「全量」通道**（抽样 / 定期复核）⇒ 否则「其余用例保持绿」这条性质
     **再也没人验证**。
- ⭐ **两种过滤形态不一样**（阶段二必须分开处理，**别拿同一条正则**）：
  - pytest：`tests/x.py::TestC::test_a[param]` ⇒ 过滤形态 = **整条 nodeid**
    （pytest 接受 `::` 与 `[...]`；⚠️ 参数里的**转义 unicode 必须原样带上**）。
  - vitest：`tests/x.test.tsx > suite > case` ⇒ `-t` 匹配的是
    **`suite > case`**（**不含文件路径**）⇒ 过滤形态 = **去掉第一段**。
    ⇒ ⭐ 这就是为什么「路径归一化只动路径那一段」很重要 ——
    统一成 `/` 之后，两边都能按「文件」分组，但**过滤形态仍然不同**。
  - ⚠️⚠️ **2026-10-24 批次 7-Y 实测订正**（上面这段原来是**人写**的，错了两处）:
    ① vitest 的 `-t` 匹配的不是 `suite > case`，而是 **`getTaskFullName`** ——
       **suite 路径 + 用例名、用空格连接**（`@vitest/runner` `chunk-tasks.js`）
       ⇒ 而且它是**正则 + 子串匹配** ⇒ 必须**转义 + `^...$` 锚定**
       ⇒ 实测：原样写法 **5/5 选不中**，转义+锚定后 **5/5 精确选中 1 条**；
    ② pytest 侧真正的问题**不是**「转义 unicode 要原样带上」，而是
       **映射表里存的用例名本身就是残缺的**（参数化 id 带空格 ⇒ 被截断）
       ⇒ 详见 **§32**。
- ⚠️ **实测抖动**：本批（222 条）与 7-W 那轮（216 条）的**每条秒数**与**片级秒数**
  都有**几个百分点**的差异 ⇒ 单次实跑当实测值，误差不可忽略
  ⇒ 「提交态复跑 + 条数完全一致」是最低要求，数字本身仍有抖动
  （§30.5 已记 2.6% / 16% 两次实测的抖动差）。
- ⚠️ `safety_factor: 8` **仍是猜测** ⇒ 第一次真跑 CI 后，
  从 CI 日志里那行「⏱ 成本制品: … 变红 N 条(其中点名用例 M 条) … 每条 Y 秒」读出真实比值
  ⇒ 把猜测换成实测。

### 32. 批次 7-Y：pytest 侧的用例名**反解不出来** —— 改用**结构化**来源（2026-10-24）

> ⚠️ 本批是**修缺陷**，不是新功能：
> 7-X 阶段一交付的映射表里混进了**错误的用例名**（实测 424 个用例实例里 **4** 个是残缺名）。
> 本批**不改跑法、不改判定口径、不改 CI 行为** ⇒ 不需要用户拍板。
> 真正的「默认只跑目标用例」仍在 **§31.6** 那笔交易里，等用户拍板。

#### 32.1 起因：阶段二的前置实测，炸出了**两个**「形态问题」

阶段二（把 CI 轮改成「只跑目标用例」）的**硬前置**是：
**映射表里存的用例名，必须能被跑者在命令行上选中**。
⇒ 于是在隔离副本里做了一轮**可行性实测**（探针输出归档在 `.run/7Y-evidence/`）：

| 跑者 | 写法 | 实测结果 |
|---|---|---|
| pytest | 报出来的形态（原样） | ❌ **选不中**（`not found`） |
| pytest | 还原 `\uXXXX`（原始形态） | ❌ **也选不中** |
| pytest | **精确 nodeid**（`--collect-only` / `report.nodeid`） | ✅ **精确选中 1 条** |
| vitest | 原样（`" > "` 形态） | ❌ **5/5 选不中** |
| vitest | `re.escape(空格连接全名)` | ✅ **5/5 精确选中 1 条** |
| vitest | `^` + `js_escape(空格连接全名)` + `$` | ✅ **5/5 精确选中 1 条** |

⇒ 结论：**两个形态问题都有解**，但**解法完全不同** —— 而且**原来的写法两个都是错的**。

⚠️⚠️ **其中 vitest 那条是 §31.6 里「人写」错了**：它写的是「`-t` 匹配 `suite > case`」，
实测是匹配 **`getTaskFullName`**（**suite 路径 + 用例名、用空格连接、不含文件**，
`@vitest/runner` `chunk-tasks.js`），而且它是**正则 + 子串匹配**
⇒ 必须**转义 + `^...$` 锚定**。
⇒ §31.6 那段已就地订正（保留旧结论 + 新真相 + 为什么这个纠正重要）。

#### 32.2 ⭐⭐ 真因：`FAILED <nodeid>` 那行**反解不出** nodeid（三个独立的坑）

pytest 9.1.1 `terminal.py::_get_line_with_reprcrash_message` 源码级：

```python
line = f"{word} {node}"                     # word=FAILED, node=nodeid
available_width = tw.fullwidth - line_width
msg = _format_trimmed(" - {}", msg, available_width)
```

⇒ `_format_trimmed` 在**宽度不够**时返回 `None` ⇒ **整段消息被丢弃**
⇒ 失败行有**两种**形态（`FAILED <nodeid>` / `FAILED <nodeid> - <msg>`），**不一致**。

而 nodeid 本身（**真跑抓回来的原文**，`tests/test_query_normalize_gating.py`）：

```
FAILED tests\test_query_normalize_gating.py::TestNoPollutionOnUnrelatedNumbers
       ::test_unrelated_number_is_not_expanded[\u62a5\u9500\u91d1\u989d 5001
       \u5143\u7684\u5ba1\u6279\u6d41\u7a0b\u662f\u4ec0\u4e48\uff1f]
```

| 坑 | 实测形态 | 后果 |
|---|---|---|
| ① **含空格** | `test_x[\u62a5\u9500\u91d1\u989d 5001 \u5143…]` | 按 `\S+` 切 ⇒ **截断** ⇒ 残缺名 |
| ② **含 " - "** | `test_x[a - b dash] - AssertionError: …` | 按 `" - "` 切 ⇒ **有歧义** |
| ③ 消息**时有时无** | 见上 | 不能靠「切掉后缀」还原 |

⇒ **文本抽取在原理上就不可靠** ⇒ 唯一可靠来源 = **report 对象**（`report.nodeid`）。
⇒ 实测：插件拿到的 nodeid 与 `--collect-only` 打印的**逐字一致**，
且用它能在命令行上**精确选中 1 条**（含带空格、带 `" - "` 的参数化 id）。

⭐⭐ **顺带发现一个更隐蔽的问题**：守卫里那个标着「实测原文」的夹具
**是手写的** —— 它把「参数被截断」+「多一个 ` - AssertionError` 后缀」当成了**期望**
⇒ **把缺陷钉成了规范** ⇒ 守卫在真实输出上其实一直是**失明**的。
⇒ 本批换成**真跑抓回来**的原文（用临时插件逼失败，仓库文件**一行未改**）。

#### 32.3 修法

- 新增 `backend/scripts/dev/_plugins/vrstaff_case_probe.py`（pytest 插件）：
  惰性（没设 `VRSTAFF_CASE_PROBE_OUT` 就不写任何文件）⇒ 可以安全地 `-p` 挂上；
  ⚠️ 插件**加载失败**会让 pytest 直接启动失败 ⇒ 那一轮判「未真正执行测试」
  ⇒ 上游**点名跳过**（fail-closed）⇒ 不会静默降级成「抽不到用例名」。
- `_run` 挂上插件并回传名单；`_merge_cases` 明确分工：
  **pytest 形态只认结构化来源**，**vitest 形态只认文本抽取**（vitest 的 FAIL 行不会被截断）。
- `_normalize_pytest_nodeid`：归一化**只准动 `::` 之前**的路径段。
- `_selector_for_case` + `_js_regex_escape`（**纯函数**）：推导「只跑目标用例」的选择器 ——
  pytest = 整条 nodeid；vitest = `文件` + `-t`（**空格连接**的 suite+case，**转义 + 锚定**）。

#### 32.4 守卫与变异

- 守卫 `tests/test_mutation_failed_cases_guard.py`：**29 → 58** 条
  （新增：插件行为 / 合并语义 / 归一化 / 选择器推导 / **1 条真起 pytest 的接线集成测试**）。
- 变异注册表：**222 → 228** 条（6 条专属），**全部实测变红**（6/6，隔离副本 `--only` 复跑）。

#### 32.5 实跑结果（隔离副本，提交态 `6b5dde1`）

- 三片 **228** 条（各 76）：**228 变红 / 0 仍绿 / 0 改坏 / 0 跳过**
- 抽取器覆盖度 = **226 / 228 = 99.1%**
  ⇒ ⭐ 缺的 2 条**恰好就是那两条「故意让插件瞎掉」的变异**
  （「插件永远写空名单」/「插件不记 nodeid」）⇒
  **这不是失明，是被设计成失明** ⇒ 反过来证明**失明计数真在数**，不是恒等于 100% 的摆设。
- 映射规模：**433** 个用例实例 / **371** 个不同用例 / **82** 个文件
- 逐条制品：228 条 / **2029.7** 秒 / 每条 **8.90** 秒
- 片级「基线+变异」实测：1039.6s / 806.6s / 933.8s ⇒ need = max(模型 122, 实测 139) = **139** ⇒ timeout **140**
- 整轮机时 **46.3** 分钟（7-X 那轮 222 条 / 57.6 分钟）
- ⭐ **截断名清零**：映射里**再没有**括号不配对的用例名（7-X 那轮有 4 个）
- ⚠️ **「每条秒」又变了**：7-W 10.06 → 7-X 11.56 → **7-Y 8.90**（-23%）
  ⇒ 第三次证明**它不是常数** ⇒ 口径**每轮都得重测**，不许当常数用。
- ⭐ **最终提交态 g1**（`27489b4`）：**2697 passed / 5 skipped**（807.37s）
  ⇒ 7-X 那轮是 2668 passed / 5 skipped ⇒ **正好 +29** = 新守卫的条数（29 → 58）✅
  ⇒ 且 `6b5dde1`（实跑态）→ `27489b4`（最终态）之间，
    **脚本 / 守卫 / 插件 0 处改动**（只改了 ci.yml 与文档）
  ⇒ 这份 g1 覆盖的**正是**整轮跑的那份代码。

#### 32.6 结论：阶段二还差什么

- ✅ 前置之一「**用例名必须可选中**」现在**有了实测依据**：
  pytest 侧靠**结构化来源**（report.nodeid），vitest 侧靠**转义 + 锚定的正则**。
- ⚠️ 阶段二**仍然**是那笔交易（§31.6）：验证强度（不再验证「同文件里其余用例保持绿」）
  ↔ 机时 ⇒ **需要用户拍板**。
- ⇒ 本批把「拍板前必须先查清的两件事」查清了：
  ① 过滤形态（**两种跑器不一样**，已实测）；
  ② 映射表里的名字**可不可选中**（**原来不可选中**，已修成可选中）。

### 33. 阶段二省时的**实测**：§30.4 那个「省 69%」的上界**被推翻了**（2026-10-24）

> ⚠️ 本节是**只读实测**（不改产品行为、不跑变异）——
> 目的是给「阶段二值不值得做」这个拍板提供**实测数**，而不是又一个估算。
> ⭐ 结论先说：**按 §30.4 的收益预期去做，会失望**（实测省 ~16%，不是 ~69%）；
> 按「每条用例各起一个进程」去做，**反而更慢**。

#### 33.1 §30.4 那个数是怎么来的，为什么不成立

§30.4 用的是「**整文件跑** vs **同进程内只跑一条**」的秒数比值
（后端 ~95%、前端 ~32%），并据此推算「变异阶段 2172.7 秒 → 约 670 秒（省 ~69%）」。
⚠️⚠️ 那个比值是**同进程内**测的（跑者已经起来了，只少跑几条用例）；
⇒ **真实实现里每条目标用例都要单独起一次跑者进程**
⇒ **固定成本被乘以了「目标用例数」** ⇒ 比值**不成立**。

#### 33.2 实测（分层抽样 24 条：按逐条耗时排序后等距取，覆盖整条分布）

| 实现形态 | 抽样合计 | 相对整文件 | 选择精度 |
|---|---|---|---|
| **v1**：每条目标用例**各起一个进程** | 161.3s → **254.2s** | ❌ **反而慢 57.6%** | **49/49 精确选中 1 条** ✅ |
| **v2**：一次进程跑**该文件的所有**目标用例 | 161.3s → **135.5s** | ✅ **省 16.0%** | **24/24 选中数恰好等于目标用例数** ✅ |

⇒ 整轮（228 条）推算：变异阶段 **2029.7s → 1704.7s**，即 **33.8 分钟 → 28.4 分钟**。

⭐⭐ **两条实测结论**

1. ⭐ **选择器推导是端到端可用的**：v1 的 49 次调用、v2 的 24 个条目，
   **每一次都精确选中了目标用例**（一条不多、一条不少）
   ⇒ 7-Y 的 `_selector_for_case` 不只是「形态推导对」，而是**真能选中**。
2. ⭐ **真正的瓶颈是「进程启动」，不是「用例条数」**：
   - vitest 一次启动 + 转译 ≈ **10 秒** ⇒ 跑 1 条与跑 27 条**几乎一样**
     ⇒ 前端**基本省不到**（实测：`1 passed | 26 skipped (27)` 仍是 ~9.5s）；
   - pytest 启动 ≈ **1.5~2 秒** ⇒ 后端能省，但只限**用例数多**的文件；
   ⇒ ⭐ **v1 的「慢 58%」就是这么来的**：一条文件有 5 条目标用例
     ⇒ 5 次进程启动 ≈ 5 × 2s（后端）或 5 × 10s（前端）⇒ 远超整文件一次。

⚠️ **顺带被实测钉死的实现细节**：映射里的 nodeid 路径是**仓库根相对**的
（`backend/tests/...`）⇒ 跑的时候必须按 cwd **重新锚定**（`tests/...`）
⇒ 否则**匹配 0 条** ⇒ 「没跑到测试」与「跑完了没红」返回码**长得一样**
⇒ **门禁静默失效**。这条必须写进阶段二的实现清单。

#### 33.3 ⇒ 阶段二这笔交易，现在应该怎么算

| | 原来的认知 | 实测后 |
|---|---|---|
| 收益 | 省 ~69%（上界） | **省 ~16%**（且**只有 v2 形态**才有） |
| 代价 | 验证强度降级（不再验证「其余用例保持绿」） | **不变** |
| 实现形态 | 未定 | ⭐ **必须是 v2**（否则**更慢**） |

⇒ ⇒ **建议：阶段二先不做**。
理由：收益（~16%）相对代价（**永久失去「同文件其余用例保持绿」这条性质**）偏小，
而 §33.2 同时指出**更大的杠杆在别处**（固定成本本身，不是用例条数）。
⇒ **除非** CI 配额成为硬约束，否则这笔交易不划算。
⇒ 若将来仍要做，**前提清单**（比 §31.6 多两条）：
1. 必须按 **v2 形态**实现（一次进程跑该文件的所有目标用例）；
2. **0 条匹配必须 fail-closed**（点名跳过，绝不静默当绿）；
3. nodeid 路径**按 cwd 重新锚定**；
4. 映射表入库 + **新鲜度守卫**；
5. 保留一条「全量」通道（抽样 / 定期复核）。

### 34. 批次 7-AA：守卫套件在**测试期真读 ~1.2GB 模型权重** —— 成本模型曾经**依赖机器**（2026-10-24）

> ⭐ 本批**不碰产品行为**，只改**测试与变异清单**；但它是 7-Z 之后**收益最大**的一步。
> 7-Z 的结论是「阶段二只省 ~16%，且永久失去『同文件其余用例保持绿』这条性质 ⇒ 建议先不做」，
> 而 7-Z 顺手指到了**更大的杠杆**：**固定成本本身**。
> ⇒ 本批就是去动那个杠杆 —— 而且**不动**阶段二。

#### 34.1 怎么找到的：先量分布，再问「它凭什么贵」

7-Y 的整轮实测给了逐条耗时 ⇒ 按**被测文件**摊机时（**不按「后端/前端」分类** ——
分类标签会骗人，见 §31.9）：

| 排名 | 被测文件 | 条目 | 机时 | 占比 | 每条 |
|---|---|---|---|---|---|
| 1 | `tests/test_model_preload_gate_guard.py` | 8 | 398.3s | **19.6%** | **49.8s** |
| 2 | `frontend/tests/officeScene.test.tsx` | 27 | 287.2s | 14.1% | 10.6s |
| 3 | `frontend/tests/virtualOffice.test.tsx` | 15 | 197.1s | 9.7% | 13.1s |
| 4 | `frontend/tests/officeFullscreen.test.tsx` | 17 | 160.6s | 7.9% | 9.4s |
| 5 | `tests/test_health_semantics_guard.py` | 6 | 102.4s | 5.0% | 17.1s |

⇒ **前 5 个文件吃掉 56.4%**，前 10 个吃掉 74.8%。
⇒ **成本是长尾** ⇒ 按「条目数 × 均价」估会系统性错 ⇒ 要**盯重文件**。

#### 34.2 真因：`warmup_models()` 里有一句会**真读权重**的 `rerank(...)`

`pytest --durations=25` 逐条实测（提交态 `db4248a`）：

| 用例 | 耗时 |
|---|---|
| `test_failed_preload_is_sticky` | **27.18s** |
| `test_failed_preload_state_is_reported` | 11.14s |
| `test_ready_preload_is_reused_without_second_load` | 7.52s |
| `test_pending_preload_is_awaited_not_duplicated` | 7.23s |
| `test_health_body_exposes_model_state` | 4.69s |
| `test_contradictory_policy_fails_fast` | 3.50s |
| 其余 11 条 | ≤ 0.6s |
| **整文件** | **65.53s** |

⇒ **最慢的 4 条恰好就是那 4 条调 `warmup_models()` 的用例**。

顺着往下读 `app/utils/embedding_client.py::warmup_models()`，找到那一句：

```python
rerank("预热查询", ["预热文档"], top_n=1)   # 触发 reranker 加载 + 一次打分
```

⇒ 它走 `request_reranker()` → `_get_reranker()` → `_load_reranker()`
⇒ **真去读 ~1.2GB 权重**（首次 27s，之后走 OS 页缓存 11s / 7.5s / 7.2s）。

⭐ 而**这个文件一条断言都不依赖重排权重** —— 它守的是「加载闸门」这四件事：

1. 请求路径**默认不加载**（闸门默认关）；
2. 预加载失败 ⇒ **粘住**（不再重试加载）；
3. 预加载成功 ⇒ 请求路径命中单例，**不二次加载**；
4. 预加载进行中 ⇒ 请求路径**等**它。

⇒ 那 53 秒是**纯浪费**。

⭐⭐ **更阴的连带效应：成本模型依赖「本机有没有装权重」**

| 机器 | 同一个文件 |
|---|---|
| 装了权重的开发机（`MODELS_DIR` 指向 `C:/vrstaff-data/models`） | **65.5s** |
| CI（不下模型 ⇒ 预检直接失败 ⇒ 快速降级） | **~12s** |

⇒ **差 5 倍** ⇒ 预算按哪台机器的数算都对不上另一台
⇒ 也就是说，**当时的成本模型本身是不可信的**（它把「本机恰好有权重」当成了普遍事实）。

#### 34.3 修法：替身只替「**读权重**」这一步，**加载路径一节不少**

替身放在**加载闸门守卫自己**里（不放在全局 conftest —— 那会改变 2697 条用例的环境，风险不对称）：

```python
@pytest.fixture(autouse=True)
def _stub_reranker_weights(monkeypatch):
    calls: list[int] = []

    def _fake_load():
        calls.append(1)
        return _FakeReranker()

    monkeypatch.setattr(ec, "_load_reranker", _fake_load)
    return calls
```

⚠️ **为什么这不损失验证强度**：

- 替身只替换「读权重」这一步；
  `request_reranker()` → **闸门** → `_get_reranker()` → `_load_reranker()` **一节不少照走**
  ⇒ 上面那四条不变量**一条不少**地被验证；
- 该文件**没有一条断言**依赖重排权重 ⇒ 原本就是纯浪费；
- 实测：整文件 **65.53s → 12.2s**（20 条用例，含新加的那条）。

⇒ **零验证强度损失、且不需要用户拍板**（只改测试，不改产品语义）。

#### 34.4 守恒律 + 新守卫 + 2 条新变异

⭐ **只钉「替身存在」是不够的** —— 有人可以**绕过**它去真加载。
⇒ 加一条**守恒律**用例（断言同时依赖「变异改的那一处」与「守卫判的那一处」）：

```python
def test_warmup_attempts_reranker_load_without_reading_weights(...):
    ec.warmup_models()
    assert _stub_reranker_weights, "预热没有尝试加载重排模型 —— 加载路径被跳过了"
```

- 守卫判的那一处：替身被调用 ⇒ 权重**没有**被真读（没到 1.2GB 的 I/O）；
- 变异改的那一处：预热里的重排分支被删 ⇒ 替身**一次都没被调**。

⇒ 两条合起来才把「真读了权重」排除掉。

新守卫 `backend/tests/test_no_real_model_weights_in_tests_guard.py`（2 条断言）：

1. 加载闸门守卫**必须**替身 `_load_reranker`（成本护栏，防退化回 65s/轮）；
2. 全仓 `backend/tests/**` 里**直接调用**真加载器的文件必须都在**登记清单**里
   （当前只有 `test_model_local_load_guard.py` —— 因为它把**模型库本身**替身了：
   `sys.modules` 里注入假 `sentence_transformers` + `FlagEmbedding` 置 `None`）。

⚠️ **为什么这两条断言要分在两个文件**：加载闸门守卫自己**也在被变异**
（注册表里有一条变异直接改它的替身那行）⇒ 两条断言写在**同一个文件**里
⇒ 那条变异会被**两条用例同时认领** ⇒ 覆盖矩阵的「唯一性」判据就废了
⇒ 分成两个文件 ⇒ 每条变异在每个被测文件里**恰好**一条用例认领。

⚠️ **一个实测踩到的坑**：本仓有 4 个测试文件带 **UTF-8 BOM**
（`test_ingestion_ingest.py` / `test_isolation_guard.py` /
`actions/test_action_sink.py` / `learn_l5/test_l5_03_score_composite.py`）
⇒ 用 `read_text(encoding="utf-8")` 读会留下 `U+FEFF`
⇒ `ast.parse` 直接 `SyntaxError: invalid non-printable character U+FEFF`
⇒ 新守卫因此用 **`utf-8-sig`**（对有/无 BOM 都能读）。

变异注册表 **228 → 230**：

| 新变异 | 打的是什么 | 期望变红 |
|---|---|---|
| `加载闸门守卫（预热不再加载重排模型）` | **产品侧**：`warmup_models()` 里删掉重排加载 | 加载闸门守卫的守恒律用例 |
| `权重替身守卫（加载闸门守卫不再替身重排加载器）` | **测试侧**：把替身那行删掉 | 加载闸门守卫（守恒律）+ 新守卫（2 条） |

⚠️ 第二条变异的是**测试文件** —— 这条守的是「测试期不得真读权重」这条**成本属性**，
产品侧没有对应的判定分支可破坏 ⇒ 它的「变异」就是把替身删掉，
而那**正是它守护的场景本身**（同款：文档守卫的变异就是把文档改错）。

#### 34.5 实跑结果（隔离副本 `.wts/`，提交态 `299dee9`）

三片 **230 条**（77 / 77 / 76）：**230 变红 / 0 仍绿 / 0 改坏 / 0 跳过**

| 片 | 条目 | 基线 | 变异 | 合计 | 每条 | 实测需要 |
|---|---|---|---|---|---|---|
| 1/3 | 77 | 288.9s | 789.6s | 1078.5s | 10.25s | 144 分 |
| 2/3 | 77 | 176.4s | 773.8s | 950.2s | 10.05s | 127 分 |
| 3/3 | 76 | 232.0s | 767.3s | 999.3s | 10.10s | 134 分 |
| **合计** | **230** | — | — | **2325.0s** | **10.11** | **144 分** |

- 抽取器覆盖度 = **228 / 230 = 99.1%**（缺的那几条**逐条点名**，见下）
- 映射：**436** 个用例实例 / **373** 个不同用例 / **83** 个用例文件
- 整轮墙钟：18.0 + 15.8 + 16.7 分钟（三片串行）

⭐ **本批真正省下来的时间 —— 用「同条目 Δ」量，不看整轮总数**

| 口径 | 7-Y | 7-AA | Δ |
|---|---|---|---|
| **本批触及**的条目（8 条） | 398.3s | 129.7s | **-67.4%** |
| **没触及**的条目（220 条） | 1631.4s | 2094.5s | **+28.4%** |

本批触及的条目逐条 Δ（7-Y → 7-AA）：

| 条目 | 7-Y | 7-AA | Δ |
|---|---|---|---|
| 加载闸门守卫（预加载失败不再粘住） | 52.1s | **15.3s** | **-36.8s** |
| 加载闸门守卫（配置矛盾不再 fail-fast） | 50.2s | **13.6s** | **-36.6s** |
| 加载闸门守卫（健康检查不再暴露模型状态） | 49.1s | **13.5s** | **-35.6s** |
| 加载闸门守卫（重排不可用时不再保序降级） | 47.1s | **13.1s** | **-34.0s** |
| 加载闸门守卫（业务代码绕过闸门直取裸加载器） | 48.1s | **14.1s** | **-34.0s** |
| 加载闸门守卫（E2E 不再放行按需加载） | 46.4s | **14.1s** | **-32.3s** |
| 加载闸门守卫（浏览器级 E2E 不再放行按需加载） | 45.9s | **14.1s** | **-31.8s** |
| 加载闸门守卫（请求路径不再被拦） | 59.3s | **32.0s** | **-27.4s** |

⚠️ ⭐ **整轮每条均值反而从 8.90 涨到 10.11 —— 不是本批改回去的**：

- 本批触及的条目 **普遍快了**（上表）；
- 而**没触及**的条目 **普遍慢了 +28%**（同一台机器、同一天、同一批测试）
  ⇒ **今天的机器比 7-Y 那天慢**（用户的后端进程一直在跑、磁盘页缓存状态也不同）
  ⇒ ⇒ **跨轮次的「整轮总数」不可直接比较**；
  ⇒ ⇒ 能比的是**同一个被测文件的 Δ** —— 上表那张就是。
- ⇒ 本轮的数字因此是**保守偏高**的（机器慢 ⇒ 预算偏宽），
  而**本批的收益被这层噪声盖住了** —— 真实收益要看上表的 **Δ**，不是整轮均值。

⭐⭐ **把机器速度折算回去 —— 本批的真实收益**：

以「没触及的 220 条」当**机器速度标尺**（+28.4%），
把 7-AA 的数字折算回 7-Y 的机器口径：

| 口径 | 7-Y | 7-AA（折算后） | Δ |
|---|---|---|---|
| 本批触及的 8 条 | 398.3s | **101.0s** | **-74.6%**（省 297.3 秒） |

⇒ **本批让整轮省下约 297 秒（7-Y 机器口径），≈ 整轮的 14.6%** ——
  **而且零验证强度损失、不需要用户拍板**（对比阶段二：省 ~16%，但**永久失去**一条验证性质）。

⚠️ 另注：本批**新增**的「权重替身守卫」那一条**故意**走真加载（它要证明「把替身删掉 ⇒ 变慢且会变红」）⇒ 它自己就花了 ~89 秒；
  ⇒ 它**不在**上面那张对照表里（7-Y 没有这条）⇒ 表里的 8 条是**纯收益**。

覆盖度缺口（**逐条点名**，不是只报百分比）：

- `用例抽取守卫（插件永远写空名单 ⇒ pytest 侧一条用例都点不出名）`
- `用例抽取守卫（插件不记 nodeid ⇒ 名单永远是空的）`


- ⭐ **最终提交态 g1**（`ea8093e`）：**2700 passed / 5 skipped**（877.66s）
  ⇒ 7-Y 那轮是 2697 passed / 5 skipped ⇒ **正好 +3**
  = 新增守卫的条数（加载闸门守卫 +1 守恒律用例、新守卫文件 +2）✅
  ⇒ 且 `299dee9`（整轮实跑态）→ `ea8093e`（最终态）之间，
    **脚本 / 守卫 / 插件 0 处改动**（只改了 ci.yml 与文档）
  ⇒ 这份 g1 覆盖的**正是**整轮跑的那份代码。

#### 34.6 结论

- ⭐ **这条收益比阶段二大，而且代价方向相反**：
  阶段二是「省 16% + **永久失去**一条验证性质」；
  本批是「省 X% + **零**验证强度损失 + **不需要用户拍板**」。
- ⭐ **「省 X%」的上界依然要用真实形态实测**（§42 的纪律，本批再次成立）：
  账面推算（该文件 19.6% 机时）vs 实测（整文件 65.5s → 12.2s）——
  两者的差来自**那条被引用 8 次的路径**，只有实测才知道。
- ⭐ **成本模型必须与机器无关** —— 「同一份代码在开发机与 CI 上差 5 倍」
  本身是**一条该修的缺陷**，不是「环境差异」。
- ⚠️ **阶段二仍然建议先不做**（§33.3 的 5 条前提一条没少）——
  本批**没有**动阶段二，也没有碰它的任何性质。

### 35. 批次 7-AB：测试期**真拉 MCP 子进程 / 真连 Milvus·Neo4j / 可能真打 LLM** —— 整轮最贵条目的真因（2026-10-24）

> 本批同样**不碰产品行为**，只改**测试与变异清单**。但它揭穿的是 7-AA 之后的**下一个最贵条目**，
> 而且**同一缺陷类别**的严重度比 7-AA 高一级：
> 7-AA 是「测试期真读 ~1.2GB 大文件」；本批是「**真起子进程 + 真连开发者正在跑的容器 + 可能真打付费 LLM**」。

#### 35.1 怎么找到的：先**证伪**最顺手的假设，再逐条量耗时

7-AA 之后 `tests/test_permissions_semantics.py`（16 条用例）成了整轮**最贵条目**（单条 62.2s）。
第一个假设是**继承下来的老形状**：「conftest 每个用例前后清 `app.*` ⇒ 重导入要付 16 次固定成本」。

⇒ **直接测，结论是假设错了**：

| 场景 | 实测 |
|---|---|
| 冷启动（解释器首次 import，含第三方依赖） | `app.retrieval.graph_rag` **4.56s** + 其余 0.58s = **5.14s**（**只付一次**） |
| 清 `app.*` 后重导入（第三方依赖仍在 `sys.modules`） | **每轮 0.11s**（三轮稳定：0.110 / 0.103 / 0.113） |

⇒ 16 个用例 × 0.11s ≈ **1.8s**，与 62.2s 差两个数量级 ⇒ **假设被证伪**。
（这正是 §42 的纪律：**「省 X%」的上界要用真实形态实测**，此处反过来用：**先证伪，再往下挖**。）

⇒ 于是换一把尺子：`pytest --durations=30` 逐条量。成本**集中得异常**：

| 用例 | 耗时 |
|---|---|
| `troubleshoot` × 2（转发参数） | 12.25 + 10.56 = **22.8s** |
| `_hybrid_with_capture` × 3（三态行为） | 10.10 + 9.75 + 9.70 = **29.6s** |
| `employees` 行为用例 | **3.44s** |
| `knowledge` 转发用例 | **3.12s** |
| 其余 10 条 | **各 ≤ 0.2s** |

⇒ **≈10 秒一个**的整齐节奏，是「外部调用超时」的典型签名，不是「本地计算慢」。

#### 35.2 真因：三条，缺一不可

**真因 1：假检索的语义与注释相反。**
这个文件的假检索返回 `is_high_risk=True`，注释写着「**短路：不调 LLM**，本文件只测参数转发」。
那句话对 `knowledge` / `business` / `claim` **成立**（它们的 `is_high_risk=True` 分支就是「无结果，不调 LLM」），
但对 `troubleshoot` **恰好相反** —— 全仓唯一「**无结果 = 进诊断模式**」的 agent：

```python
# app/agents/troubleshoot.py
if not retrieval["is_high_risk"]:
    ...chat_invoke(...)          # KB 命中 → 生成
# ↓ is_high_risk=True 落在这里
diagnosis_report, waiting_for_user = self._diagnose_with_agent(state)   # ← 诊断模式
```

⇒ 于是这两条用例**真跑了一整条诊断链**：`DiagnosticAgent` → `search_kb_tool` → **真检索**
（真 Milvus / 真 Neo4j / 真 MCP 子进程）+ **真 LLM**（主仓 `.env` 有 key 时是真调用 ⇒ 真花钱）。

**真因 2：第五路（扩展源）没被替身。**
`hybrid_retrieve` 的第五路会 `list_enabled()` 读 `extensions` 表，而该表被 `_ensure_extensions_table()`
**播种了 4 个 `enabled=1` 的内置 demo MCP server** ⇒ 每次检索都把它们逐个真跑一遍
⇒ 每个拉起一个 **stdio 子进程**（实测每个 ~1.7s）。
⚠️ 产品侧其实有缓存（`list_mcp_tools_cached`），但 **conftest 每个用例都清 `app.*` ⇒ 缓存被清掉 16 次**
⇒ 实测该文件共拉起 **32 次**子进程。

**真因 3：外部访问没有闸门。**
任何一条新分支只要碰到检索层，就会静默地去真连外部依赖，
而症状只是「**这个文件变慢了**」—— 不报错、不告警、测试照样全绿。

#### 35.3 修法：让 agent **停在检索接缝处**，并给外部访问装上**记账式探针**

**改动 1（根因 1）：假检索改成「抓到参数就抛异常」。**

```python
class _RetrievalObserved(Exception):
    """假检索抓到参数后抛出 —— 让 agent **停在检索接缝处**。"""
```

⇒ agent 在**唯一被断言的那一处**（转发参数）止步，**绝不继续往下走** ——
而「往下走」正是「走进外部依赖」的那一步。
⭐ 断言因此更准（不再依赖「假检索返回什么」这个与被测性质无关的选择），成本归零。

**改动 2（根因 2）：第五路清单替身成「一个启用的扩展源都没有」。**
语义就是「没配扩展源」—— 不是「扩展源坏了」（第五路的降级行为由
`tests/test_graph_rag_extension_bug.py` 等文件**自己** patch 后单独验）。

**改动 3（根因 3）：`backend/tests/_hermetic.py` —— 记账式探针。**

- `hermetic(label, seams=...)`：在指定**外部接缝**上装探针；
  探针**先记账再抛异常**。
  ⭐ **记账而非抛异常**是刻意的：产品里的降级路径大量 `except Exception: return None`
  ⇒ 探针抛的异常会被安静地吃掉 ⇒ 只看「有没有抛」会漏判；**先记账 ⇒ 吞掉也不掉**。
- 接缝登记表：诊断检索 / 诊断 LLM / 扩展源清单 / MCP stdio / 出站 HTTP。
- `no_extensions()`：第五路清单替身（**一处定义**，后续收口别的文件是一行 import + 一行 with）。
- ⚠️ 探针住在**独立模块**而不是被守护文件里：注册表里有直接改那个测试文件的变异 ⇒
  探针与被测对象同生共死的话，变异顺手删掉它就变成 **no-op（打偏）**，而那条变异
  反而「证明」了这条性质（7-X 踩过的坑）。

**为什么不损失验证强度**：被断言的性质是「**转发参数**」，
哨兵让它在**那一处**被验证得更准（而不是更松）；探针只**增加**一条「零外部访问」的断言，
不替换任何原有断言；`test_permissions_semantics.py` 原有 16 条用例**一条没删**。

#### 35.4 守恒律 + 新守卫 + 3 条变异

**新守卫 `backend/tests/test_no_external_calls_in_tests_guard.py`（3 条用例）**：

| 用例 | 钉住的不变量 | 变红方式 |
|---|---|---|
| `..._must_install_the_hermetic_gates` | 探针装了 + 扩展源清单替身了 | 删掉任一项 ⇒ 静态断言红 |
| `..._must_stop_at_the_retrieval_seam` | 哨兵用上了 + 抛了 | 删掉哨兵 ⇒ 静态断言红 |
| `test_the_tripwire_actually_records_an_external_call` | **探针自己真的会响** | 探针不记账 ⇒ 记账单为空 ⇒ 红 |

⭐ 第三条是**守恒律**：只钉「探针存在」不够 —— 有人可以让探针**装上但不响**。
它故意触发一个外部接缝，断言**记账单非空** ⇒ 探针是摆设时立刻红。

⚠️ 三条断言写在**另一个文件**里（而不是塞进权限语义守卫自己）：
注册表里有变异直接改权限语义守卫 ⇒ 同一文件里两条用例认领同一条变异 ⇒
覆盖矩阵的「唯一性」判据就废了（7-AA 确立的同款纪律）。

**变异注册表 230 → 233**（3 条专属，**全部实测变红**）：

| 变异 | 打在 | 后果 |
|---|---|---|
| `权限语义守卫（agent 不再停在检索接缝处）` | `tests/test_permissions_semantics.py` | agent 继续往下走 ⇒ 诊断分支 ⇒ 真检索 + 真 LLM |
| `权限语义守卫（第五路扩展源清单不再替身）` | 同上 | 第五路去拉 4 个 MCP 子进程 |
| `外部接缝探针（记账失效 ⇒ 探针变摆设）` | `tests/_hermetic.py` | 探针装上但不响 ⇒ 整条守卫**根本没生效** |

**实测（隔离副本 `.wts/`，提交态 `80d1a72`）**

- 3 条新变异：**3/3 变红**（逐条 `--only` 定向跑）。
- `--check-anchors`：**233 条，锚点全部恰好命中 1 次**。
- `tests/test_permissions_semantics.py` 整跑：**61.65s → 7.60s（−87.7%）**，
  且 Milvus / Neo4j 的连接告警**一并消失**（此前每次跑都在连开发者正在跑的容器）。

**决定性实验（把 `list_enabled()` 短路成空，逐条对照）**

| 用例 | 短路前 | 短路后 | Δ |
|---|---|---|---|
| hybrid × 3 | 13.6s | 2.6s | **−11.0s** |
| troubleshoot × 2 | 13.3–13.8s | 2.6s | **−10.6 ~ −11.2s** |
| employees | 6.6s | 2.6s | −4.0s |
| knowledge | 2.7s | 2.4s | −0.3s |

⇒ **那 10 秒的来源被钉死在「扩展源路拉 MCP 子进程」上**，不是别的。

#### 35.5 实跑结果（隔离副本 `.wts/`，提交态 `ab86c30`）

整轮实跑（隔离副本 `.wts/`，提交态 `ab86c30`；三片串行）

- 三片 **233 条**（78 / 78 / 77）：**233 变红 / 0 仍绿 / 0 改坏 / 0 跳过**

| 片 | 条目 | 基线 | 变异 | 合计 | 每条 | 实测需要 |
|---|---|---|---|---|---|---|
| 1/3 | 78 | 227.1s | 748.7s | 975.8s | 9.60s | 131 分 |
| 2/3 | 78 | 200.8s | 819.7s | 1020.5s | 10.51s | 137 分 |
| 3/3 | 77 | 167.1s | 658.1s | 825.2s | 8.55s | 111 分 |
| **合计** | **233** | — | — | **2220.3s** | **9.53** | **137 分** |

- 抽取器覆盖度 = **231 / 233 = 99.1%**（缺的那几条**逐条点名**，见下）
- 映射：**449** 个用例实例 / **382** 个不同用例 / **84** 个用例文件
- 整轮墙钟：16.3 + 17.0 + 13.8 分钟（三片串行）

⭐ **本批真正省下来的时间 —— 用「同条目 Δ」量，不看整轮总数**

| 口径 | 7-AA | 7-AB | Δ |
|---|---|---|---|
| **本批触及**的条目（2 条同名可比） | 125.5s | 21.0s | **-83.2%** |
| **没触及**的条目（228 条） | 2199.5s | 2174.6s | **-1.1%** |

本批触及的条目逐条 Δ（7-AA → 7-AB）：

| 条目 | 7-AA | 7-AB | Δ |
|---|---|---|---|
| 员工路径绕过检索内核（自己拼参数） | 63.3s | **9.8s** | **-53.5s** |
| 检索装配三态守卫（把零权限改写成不过滤） | 62.2s | **11.3s** | **-50.9s** |
| 外部接缝探针（记账失效 ⇒ 探针变摆设） | （本批新增） | 5.0s | — |
| 权限语义守卫（agent 不再停在检索接缝处） | （本批新增） | 9.0s | — |
| 权限语义守卫（第五路扩展源清单不再替身） | （本批新增） | 10.7s | — |

⚠️ ⭐ **整轮每条均值 9.53s vs 7-AA 的 10.11s（-0.58s / -5.7%）—— 要看同条目 Δ，不是整轮均值**：

- 本批触及的条目 **普遍快了**（上表）；
- 而**没触及**的条目 **-1.1%**（同一台机器、同一天、同一批测试）
  ⇒ ⇒ **跨轮次的「整轮总数」不可直接比较**；能比的是**同一个被测文件的 Δ**。
- ⚠️ 整轮均值之所以**也降了**，是因为本批把**最贵的那一档**拉了下来（63.3s / 62.2s → 9.8s / 11.3s）
  ⇒ 成本分布被**压平**了，而不是所有条目都变快 ⇒ 以后**再加一个「重文件」**仍会立刻拉高均值。

⭐⭐ **把机器速度折算回去 —— 本批的真实收益**：

以「没触及的 228 条」当**机器速度标尺**（-1.1%），把 7-AB 的数字折算回 7-AA 的机器口径：

| 口径 | 7-AA | 7-AB（折算后） | Δ |
|---|---|---|---|
| 本批触及的 2 条 | 125.5s | **21.3s** | **-83.0%**（省 104.2 秒） |

⇒ **本批让整轮省下约 104 秒（7-AA 机器口径），≈ 整轮的 4.5%** ——
  **零验证强度损失、不需要用户拍板**（对比阶段二：省 ~16%，但**永久失去**一条验证性质）。

覆盖度缺口（**逐条点名**，不是只报百分比）：

- `用例抽取守卫（插件永远写空名单 ⇒ pytest 侧一条用例都点不出名）`
- `用例抽取守卫（插件不记 nodeid ⇒ 名单永远是空的）`

⭐⭐ **那 2 条「抽不到用例名」不是缺口，是被验证过的性质** —— 它们是 7-Y **故意**加的
两条变异（把抽取器弄瞎）⇒ 它们**本来就该抽不到** ⇒
**231 / 233 = 99.1% 恰恰是正确值**；若这里是 100%, 反而说明计数器是摆设
（它必须能看见失明，否则「失明不可见」这件事本身不可见）。

- ⭐ **最终提交态 g1**（`da40fdb`）：**2703 passed / 5 skipped**（753.90s）
  ⇒ 7-AA 那轮是 2700 passed / 5 skipped ⇒ **正好 +3**
    = 新增守卫文件 `tests/test_no_external_calls_in_tests_guard.py` 的 3 条用例 ✅
  ⇒ 且 `ab86c30`（整轮实跑态）→ `da40fdb`（最终态）之间，
    **产品代码 / 测试 / 守卫 / 变异注册表 0 处改动**
    （只改了 `ci.yml`、三份文档、映射快照；另有同伴会话新增的一个**独立导出工具**
      `backend/scripts/dev/dump_supervisor_topology.py` —— 没有测试碰它）
  ⇒ 这份 g1 覆盖的**正是**整轮跑的那份代码。
  ⇒ g1 墙钟 7-AA **877.66s** → 7-AB **753.90s**（**-123.76s**）；
    **可归因**的部分 = 权限语义文件自身（61.65s → 7.60s ≈ **-54.05s**）；
    ⚠️ **其余 -69.71s 未单独归因** —— 整轮口径只量到「没触及的条目」**-1.1%**
    （样本集与 g1 的全量套件**不同**）⇒ **不拿它当结论，也不写进收益**；
    要归因得**逐条再量一次**，本批没做。



#### 35.6 影响面审计：全量 `backend/tests` 共拉起 **125 次** MCP 子进程，其中 **102 次是「意外」**

**探针方法**：在**第三方包** `mcp.client.stdio.stdio_client` 上装短路探针 ——

- ⭐ 第三方包**不在** conftest 的 `app.*` 清理范围内 ⇒ 补丁**活得过用例**
  （打在 `app.*` 上的补丁会被每个用例清掉 ⇒ 这正是本批把探针放进
  `tests/_hermetic.py` 并在**用例内**安装的原因）；
- 短路它 ⇒ 不起子进程 ⇒ 整轮快约 **180 秒**；
- 副产物：**20 条「真 MCP」用例变红** —— 正好反证探针确实拦住了子进程。

| 文件 | 子进程次数 | 性质 |
|---|---|---|
| `test_permissions_semantics.py` | **32** | 意外 —— **本批已收口** |
| `test_chat_retrieval_filter.py` | **24** | 意外 |
| `test_graph_rag.py` | **12** | 意外 |
| `test_graph_rag_extra.py` | **12** | 意外 |
| `graph/test_employee_nodes.py` | **8** | 意外 |
| `agents/test_employee_retrieval_results_guard.py` | **8** | 意外 |
| `test_state_get_default_trap.py` | **6** | 意外 |
| `actions/test_workspace_server.py` | 7 | **合法**（就是测 MCP 的） |
| `actions/test_real_mcp_path.py` | 6 | **合法** |
| `actions/test_demo_mcp_servers.py` | 4 | **合法** |
| `actions/test_shell_server.py` | 4 | **合法** |
| `test_mcp_retrieval_capability.py` | 1 | **合法** |
| `test_extension_status_truth.py` | 1 | **合法** |

⇒ **意外 102 / 合法 23**。

⭐ **为什么本批只收口 1 个文件**（而不是 7 个一起改）—— 这是**范围决策**，不是偷懒：

- 这 6 个「意外」文件里，**只有** `agents/test_employee_retrieval_results_guard.py`
  在**变异注册表**里 ⇒ 其余 5 个影响的是**常规 CI 的 pytest job**，
  不影响**变异门禁**（那才是贵的那条）；
- 而「全局改 conftest」（把扩展源清单默认清空）会波及
  `test_extensions_api.py` / `test_extensions_dedup.py` ——
  它们**直接断言** `list_enabled()` 的返回值 ⇒ 需要开口子
  ⇒ 「测试期扩展源默认不存在」是一条**测试环境的语义决策**，属于**独立一批**；
- 收口方式**已就位**：`from tests._hermetic import no_extensions` + 一行 `with`
  ⇒ 下一批是**机械活**，不需要再调查。

#### 35.7 结论

- ⭐⭐ **「测试期不该发生」是一张**分级**的清单**，越往下越贵：
  7-AA 是「真读 ~1.2GB 大文件」（秒级、只影响本机）；
  本批是「**真起子进程 + 真连开发者正在跑的容器 + 可能真打付费 LLM**」
  （**~10 秒级**、**会花钱**、**会连活服务**）⇒ 后者**更贵也更危险**。
- ⭐⭐ **「整齐的秒数」是外部调用超时的签名**：
  每条都 ≈10 秒 ⇒ 不是本地计算慢（那会参差）⇒ 直接怀疑外部调用，
  别再往「重导入 / 缓存 / 算法」上想。
  ⇒ 定位手法（一锤定音）：把那个外部接缝**短路掉**再跑一遍，Δ 就是它的账。
- ⭐⭐ **同一个假对象在不同被测对象上，语义可能是反的**：
  `is_high_risk=True` 对 3 个 agent 是「无结果」，对第 4 个是「进诊断模式」
  ⇒ 一句注释只能覆盖**一种**实现 ⇒ 假对象的语义必须**逐个被测对象验**。
- ⭐ **让被测对象「停在接缝处」**：断言只关心「参数有没有被转发」时，
  让它在**那一处**止步（假对象抓到参数就抛哨兵）比「跑完整条链再断言」
  **更准**、**更省**、**更稳**。
- ⭐ **探针要「先记账再抛异常」**：降级路径大量 `except Exception: return None`
  ⇒ 异常会被吞掉 ⇒ 只看「抛没抛」会漏判；**先记账** ⇒ 吞掉也不掉。
- ⭐ **成本模型必须与机器无关**（7-AA 的结论在这里**更极端**）：
  本机跑着 Milvus / Neo4j 容器 ⇒ 单测会**真的去连**；
  CI 上没有这些容器 ⇒ **同一份代码在两台机器上的成本根本不是一回事**。
- ⚠️ **阶段二仍然建议先不做**（§33.3 的 5 条前提一条没少）—— 本批没动它。

### 36. 批次 7-AD：测试期**真拉 MCP stdio 子进程**（70 次「意外」）—— 闸门的三次失败与定稿（2026-10-24）

> 本批同样**不碰产品行为**，只改**测试环境 / 守卫 / 变异清单**。
> 7-AB 治了**一个**文件（权限语义守卫，32 次子进程）；
> 本批把**其余 70 次**连根拔掉，并给「以后再犯」装上**会红的**闸门。
>
> ⚠️ 本节记录的不只是"修好了"，还有**三次失败**：第一版方案**实测无效**、
> 第二版方案**经济上不成立**、第三版实现里**自己踩了两个坑**。
> 三次失败各有各的教训，都比"最终方案"更值得留下。

#### 36.1 怎么找到的：把「意外」拆成「合法 38 + 意外 70」

7-AB 的全量审计留下一张清单：**整个 `backend/tests` 共拉起 125 次 MCP stdio 子进程，
其中 102 次是「意外」**（本批收口其中的 70 次；剩下 32 次是 7-AB 收口的权限语义守卫）。

本批把探针从「只记文件」升级成「记 **nodeid** + **调用栈**」⇒ 每次拉起都能落到**哪条用例、哪一层代码**：

| 拉起来源 | 次数 | 落在哪 | 命中几条测试 |
|---|---|---|---|
| **第五路（扩展源召回）** `graph_rag._recall_extensions` | **54** | `list_enabled()` 返回 4 个 `enabled=1` 的内置 demo MCP server ⇒ 逐个 `dispatch_query` ⇒ 每个先起一次子进程做工具发现 | 9 条 |
| **agent 工具发现** `registry._mcp_tools` / `employees._mcp_tools_for_employee` | **16** | 同一批扩展源 ⇒ 员工节点建工具时逐个 `mcp_tools_to_langchain` ⇒ 每个 1 次 tools/list | 8 条 |

⭐⭐ **关键发现：两类拉起走的是**同一个**入口 —— `app.api.extensions.list_enabled()`**：

- `graph_rag.py:561` —— `from app.api.extensions import dispatch_query, list_enabled`（**函数体内**）
- `agents/tools/registry.py:139` —— `from app.api.extensions import list_enabled`（**函数体内**）
- `agents/employees.py:135` —— `from app.api.extensions import list_enabled`（**函数体内**）

⇒ **一个替身同时掐掉两类**（7-AB 报告里写的「收口方式已就位：一行 import + 一行 `with`」成立）。

#### 36.2 第一次失败：conftest 级**全局闸门**实测**无效** —— 机制到行

**第一版方案**：在 `backend/tests/conftest.py` 里放一个 autouse fixture，默认把
`app.api.extensions.list_enabled` 替身成 `[]`（测试期语义 =「没配扩展源」），
并留一个 `@pytest.mark.real_extensions` 豁免口给「就是要真扩展源」的文件。

**它为什么不生效？** 这不是猜的，是**探针实测出来的**。在副本的 conftest 里装探针后跑一条用例，
打印顺序是：

```
[GATE] 补丁装上了  id(ext_api)=…  attr=<MagicMock name='list_enabled'>   ← 补丁确实装上了
[RESET] setup done                                                        ← ⭐ _reset_app_modules 在**之后**才跑
[PROBE] id(ext_api)=…（**新对象**）  list_enabled -> <function …>          ← 补丁随旧对象一起被丢弃
```

**机制（三条，缺一不可）**：

1. `conftest._reset_app_modules` 每个用例**前后**把 `sys.modules` 里的 `app` / `app.*` **整个清掉**；
2. ⇒ 补丁装在**会被丢弃的模块对象**上 ⇒ 下一个用例重新 `import` 出一个**新对象**，
   补丁**不在**新对象上 ⇒ 闸门**形同虚设**；
3. ⚠️ **同文件 autouse fixture 的建立顺序 ≠ 定义序** —— `_reset_app_modules`（第 236 行）
   实跑在闸门（第 428 行）**之前** ⇒ 「定义在后面就一定晚于它」这条**隐含假设不成立**。

⭐ 这三条与 2026-09-28 那次「测试写进生产库」是**同一个坑**（`conftest.py` 里那段长注释
就写着「必须在 `_reset_app_modules` **之后**跑」），只是方向反过来：那次是**隔离**失效，
这次是**闸门**失效。

⇒ **依赖只能靠「显式依赖」写出来**，不能靠"定义序恰好对"。

#### 36.3 第二次失败：全局闸门**经济上也不成立**

即使把顺序修对（显式依赖 `_reset_app_modules`），这条路的**账单**仍然不成立：

| 项 | 数量 | 说明 |
|---|---|---|
| 省下的 | ~84 秒 | 70 次子进程 × ~1.2s |
| 付出的 | ~80 秒 | 每用例要 `import app.api.extensions`（≈29.8ms）× ~2700 用例 |

⇒ 净收益 ≈ **0**，而代价是**整个套件多一个每用例的重导入**。
⭐ 而且这条重导入落在**每个**用例上（包括与扩展源毫无关系的用例）⇒ 成本模型被**最坏情况**绑架。

⇒ **结论：全局「预防」不成立**（既躲不开模块身份坑，又在经济上不划算）。
**全局「检测」成立**（第三方包探针 ≈ 每用例 0.1ms ⇒ 几乎零成本）。

#### 36.4 定稿：**局部预防 + 全局 fail-closed 检测**

| 层 | 做法 | 成本 | 治住什么 |
|---|---|---|---|
| **① 预防（局部）** | 6 个「意外」文件各加一个**模块级** autouse 闸门（`tests/_hermetic.py::no_extensions`，仓库**既有惯例**：已有 7 个文件用它） | 每文件 1 次 import（≈30ms × 17 条测试 ≈ 0.5s） | 已知那 70 次 |
| **② 检测（全局）** | 会话级在**第三方包** `mcp.client.stdio.stdio_client` 上装「**记账 + 放行**」探针，逐用例裁决：起了子进程且没豁免 ⇒ **该用例失败** | ≈0（第三方包不在 `_reset_app_modules` 的清理范围 ⇒ 装一次活全程） | **以后**任何新文件 |

⭐ **为什么局部闸门必须住在**文件里**：文件级 fixture 晚于 conftest 的 `_reset_app_modules`
⇒ 补丁打在**活着的**模块对象上（实测 `list_enabled()` 返回空）⇒ 与仓库既有 7 个文件**同一套惯例**。

⭐ **为什么检测探针打在**第三方包**上**：`app.*` 每次用例都被清 ⇒ 补丁活不过一个用例（§36.2）；
第三方包不在清理范围 ⇒ 装一次活全程 ⇒ 这正是「探针要住在**活得久的地方**」的实例。

⭐ **为什么探针是「记账 + 放行」而不是「记账 + 抛异常」**：6 个「就是测 MCP」的文件**必须**真起子进程
⇒ 抛异常会把它们打坏 ⇒ 探针只记账，由 `pytest_runtest_call` 在**用例阶段**裁决
⇒ **违规的那条用例自己红**，报错点直接指到元凶（而不是全局统计"这个套件起过 N 次"）。

⭐ **豁免是显式动作**（`@pytest.mark.real_mcp`，`pyproject.toml` 登记 —— 本仓库开了 `--strict-markers`）：
漏写 marker 的测试**当场红**（fail-closed），而不是「安静地变慢」。

#### 36.5 实现里**自己踩的坑** + 一个工具坑

**坑 1：回填「真身槽」造成自调用环。**
探针要在「守卫自检」时把真身换成假实现（这样验「记账 + 放行」整条链而**不真起子进程**）。
第一版把真身槽做成**可回填**的，并在「探针被别人顶掉时」把真身槽指向**当前的**接缝函数。
⇒ 当另一个探针（离线审计用的 `mcp_spawn_audit`）是「**包着我们**」装的
（它记下的「原函数」就是我们）时 ⇒ **我们 → 它 → 我们** ⇒ `RecursionError`
⇒ 实测一次实跑 **10798 次假账** + 一片红。
⭐ 修法：**真身槽只在安装时捕获一次，之后永不回填** ⇒ 链永远是「别的探针 → 我们 → 原函数」
或「我们 → 别的探针 → 原函数」，两头都不回头 ⇒ 无环。

**坑 2：守卫判据不能是「身份相等」。**
守卫原本断言「第三方包上那个名字**就是**我们的包裹函数」。
⇒ 别的探针也在包同一个属性、谁后装谁占位 ⇒ 身份判据在"有别的探针在场"时**误报失败**
（而实际上我们的探针**仍在链上、记账照旧**）。
⭐ 修法：改成**行为判定** —— 把真身临时换成假实现后**调接缝**，看**计数有没有涨**
⇒ 两种装法都成立 ⇒ 守卫对"自己被别的探针包着"免疫。

**坑 3：给「仓库根路径」新造一个 `REPO_ROOT` 常量 ⇒ 把两个守卫整片打红，
而 `--check-anchors` 照样全绿。**
变异清单会被**两个**求值器消费：

| 消费者 | 命名空间 | 本批踩到的症状 |
|---|---|---|
| ① 变异脚本自己（`main()` 里的 `eval`/直接引用） | **全开放**（模块里有什么就有什么） | — |
| ② `ci_timeout_budget.registry_entry_list()`（读条数、算预算） | **只有 `BACKEND_ROOT` 与 `Path`** | `NameError: name 'REPO_ROOT' is not defined` |

⇒ 我为「仓库根下的 `pyproject.toml`」新造了 `REPO_ROOT = BACKEND_ROOT.parent`
⇒ ② 那边直接 NameError ⇒ **前端覆盖矩阵守卫 9 条全红 + CI 预算守卫 8 条全红**
⇒ 而 `--check-anchors` **全绿**（它走 ①）⇒ ⭐ **「锚点检查通过」≠「清单能被别的消费者求值」**。
⭐ 修法：删掉新常量，条目改用仓库**既有惯例** `BACKEND_ROOT.parent / "pyproject.toml"`
⇒ 并把这条写进该工具的注释（它原本就写着「命名空间只给 `BACKEND_ROOT` / `Path`」）。

**坑 4：登记表一变，所有「派生数字」同时过期 ⇒ 验证轮的**基线**先红。**
注册表 233 → 238 ⇒ ① CI 预算块的 `@budget entries` 过期（守卫要求它等于 AST 实数）
② 覆盖矩阵的清单过期 ⇒ ⭐ 而**基线里跑的就是这些守卫** ⇒ 整轮直接判
「基线就红, 变异验证无意义」（rc=2）。
⚠️ 更阴的一层：**「基线就红」时日志只留最后一块的输出** ⇒ 真失败点被截断
⇒ 现场看起来像「前端坏了」（最后一块恰好是前端 vitest 的 jsdom 噪声）
⇒ 实测绕了一圈才定位到「预算条数过期」。
⭐ 处置：加一步**「预算过渡态」提交**（条数对齐 + **移除已过期的 `shard_seconds`**，
让模型接管 ⇒ 偏保守方向安全），等新一轮实测出来再回填 ——
与 7-AB 的 `ab86c30`（`ci(7-AB): 预算过渡态`）**同款**。

**工具坑：变异替换串里的 `\"` 会把 TOML 写成非法。**
`pyproject.toml` 那条变异（把 `real_mcp` 改名）写成 `r"\1\"real_mcp_OFF:"` ——
raw 字符串里的 `\"` 会留下**一个反斜杠** ⇒ 落盘成 `    \"real_mcp_OFF: …` ⇒ **非法 TOML**
⇒ pytest 根本没启动 ⇒ 那条变异被判成「**未真正执行测试**」而**跳过**（不是变红）
⇒ 看着像"验过了"，其实什么都没验（**假阴性**）。
⭐ 好在工具的判定是 fail-closed：它**跳过并点名**了那条 ⇒ 结论里明确写着「本轮另有 1 条被跳过 ⇒『全部』不成立」。
⭐ 修法：替换串里要含双引号 ⇒ 必须用**单引号**包裹的 raw 字符串 `r'\1"real_mcp_OFF:'`。

#### 36.6 实跑：整轮 **238/238 全红**（3 片），0 仍绿 / 0 改坏 / 0 跳过

**整轮构成**（注册表 AST 实数 238 ⇒ 与预算块 `entries: 238` 一致）：

| 片 | 条目 | 基线 | 变异 | 合计（基线+变异） | 每条 | 变红 | 点名到用例 | 未跑 |
|---|---|---|---|---|---|---|---|---|
| `0/3` | 80 | 191.3s | 664.9s | **856.2s** | 8.26s | **80** | 79 | **0** |
| `1/3` | 79 | 142.1s | 657.8s | **799.9s** | 8.32s | **79** | 78 | **0** |
| `2/3` | 79 | 143.8s | 635.0s | **778.8s** | 8.03s | **79** | 79 | **0** |
| 合计 | **238** | 477.2s | 1957.7s | 2434.9s | **8.20s** | **238** | 236 | **0** |

- ⭐ **238/238 全部变红**；**0 条仍绿**（没有「变异后还绿」）；**0 条改坏**（没有把别的守卫打红）；
  **0 条跳过**（`not_ran_entries = 0` ⇒ 没有「未真正执行测试」的假阴性）。
- ⭐ **用例级覆盖度 236/238 = 99.2%**。⭐ **缺的 2 条逐条点名**（按纪律不许只报百分比）：
  - 「用例抽取守卫（插件永远写空名单 ⇒ pytest 侧一条用例都点不出名）」
  - 「用例抽取守卫（插件不记 nodeid ⇒ 名单永远是空的）」
  ⇒ 这 2 条**就是故意让抽取器瞎掉**的变异（它们守的正是「抽取器失明」这件事本身）
  ⇒ ⇒ **99.2% 恰恰是正确值**；如果这里是 100%，反而说明计数器是摆设。
- ⭐ **5 条新变异在整轮里也各自变红**（不只是定向验红）：

  | 落片 | 变异 | 点名用例数 |
  |---|---|---|
  | `0/3` | MCP 子进程闸门（全局探针不再记账） | 1 |
  | `0/3` | MCP 子进程闸门（豁免白名单被悄悄扩大） | 1 |
  | `1/3` | MCP 子进程闸门（裁决把豁免判反） | 1 |
  | `2/3` | MCP 子进程闸门（局部闸门被摘掉 ⇒ 该文件重新真起子进程） | **3** |
  | `2/3` | MCP 子进程闸门（豁免 marker 的登记被改名） | 1 |

  ⇒ 「局部闸门被摘掉」那条点名到 **3** 条用例（因为它会让**整个文件**重新真起子进程）
  ⇒ 这是**行为判据**在起作用：摘掉闸门后，那个文件里的多条用例都会撞上全局探针。

**预算按实测回填**（数字由工具算，不手抄）：

- `entries: 238`、`per_entry_seconds: 8.20`（= 1952.5 ÷ 238 的混合均值）、`shard_seconds: 856.2, 799.9, 778.8`（**插回**过渡态里移除的字段）
- 每片需要 = `max(模型, 实测)`：**119 / 116 / 119 分钟** ⇒ 最慢片 119 ⇒ **`timeout-minutes: 138 → 120`**
- `ci_timeout_budget.py check` ✅ **自洽**；CI 预算守卫 **10 passed**、前端覆盖矩阵守卫 **9 passed**。

**⚠️ 跨轮成本对账：整轮裸比 −12.1% **不能**算本批的功劳**（7-AB 纪律）

按「拿**没被触及的条目**当机器速度标尺」的做法对账（两轮交集 233 条，按「碰没碰 7-AD 改过的 6 个目标文件」分组）：

| 组 | 条目 | 7-AB | 7-AD | Δ |
|---|---|---|---|---|
| **机器标尺组**（没碰那 6 个文件） | 232 | 2199.3s | 1911.1s | **−288.3s（−13.1%）** |
| **受影响组**（碰了那 6 个文件） | 1 | 21.0s | 7.8s | −13.2s（−62.8%） |
| 受影响组**折算回同一台机器**（÷ 标尺倍率 0.8689） | 1 | 21.0s | 9.0s | **−12.0s（−57.2%）** |
| 7-AD **新增**的 5 条 | 5 | — | **+33.6s** | 新增成本 |

⇒ ⭐⭐ **本轮「每条 9.53s → 8.20s（−12.1%）」里，绝大部分是**机器自己快了 13.1%**，不是本批的收益。
⇒ 本批**真实**的账是：受影响条目 **−12.0s**，但新增 5 条守卫变异 **+33.6s**
⇒ ⇒ **就变异验证这一条轴而言，本批是「略微变贵」的**（+21.6s / 238 条 ≈ +0.09s/条）。
⇒ ⭐ 但**本批要买的东西不是速度，是「以后不再犯」**：
  70 次「意外」子进程被**根除**，且**以后任何新文件**只要漏写豁免 marker 就会**当场红**
  ⇒ 这笔账在 §36.3 的**后端全量套件（g1）**那一轴上（≈84 秒），不在变异验证这一轴上
  ⇒ ⇒ 真实收益看 g1（**最终提交态 g1 的实测数字见收尾补记 §36.7**）。

**⚠️ 顺手记一笔（不在本批修，列为下一批候选）：`baseline_seconds: 390` 已过期**

- 预算块里的 `baseline_seconds` 是 **7-S 时代**（注册表 188 条）的实测；本轮实测基线合计 **477.2s**（**+22%**）
  ⇒ 按仓库自己的规矩（「注册表一变，旧实测立刻退化成『偏低的下界』⇒ 拿旧测量冒充现状 = 谎报」），
  它已经**不配叫"实测"**了。
- ⭐ 但**这一项不影响安全性**：`need = max(模型, 实测)`，而**实测轴是完整的**（`shard_seconds` 带的是本轮真实秒数）
  ⇒ 即便模型轴偏乐观，上限仍被实测轴托住（119 > 115）⇒ 方向是**偏保守**的。
- ⭐ 回填工具**按既有口径不改这一项**（打印里明写「未改: 沿用上一轮口径」）⇒ 本批**不擅自改机制**
  （改它需要配套守卫 + 变异，属下一批的独立主题）⇒ **列为 7-AE 候选**。

#### 36.7 最终提交态 g1（**收尾提交后**复跑 —— 对账纪律）

收尾提交 = `5bab314`（报告 §36 + CHANGELOG 7-AD 段 + AGENTS §45 + 预算按实测回填 + 快照重生）
⇒ 在**该提交态**上复跑后端全量（`pytest tests/ --ignore=tests/learn_l1..l5 --ignore=tests/evaluation`）：

- ⭐ **2708 passed / 5 skipped / 53 warnings in 620.40s**（rc=0，**0 failed / 0 error**）
- 对照 7-AB 的最终提交态 g1（2703 passed / 5 skipped / 52 warnings in 753.90s）：
  裸差 **-133.50s（-17.7%）**
  ⇒ 用例数 2703 → 2708（**+5 = 本批新增的那 5 条守卫**），skipped 不变，warnings 52 → 53

⚠️ **归因：报区间，不报单点**（两个口径对不上，必须说清楚）

| 口径 | 依据 | **省下**的秒数 |
|---|---|---|
| **下界** | 机器标尺（232 条**没被触及**的条目，两轮实测 −13.1%）⇒ 7-AB 的 753.90s 折算到本轮这台机器 ≈ **655.1s** | **34.7s** |
| **上界** | ⭐ **微基准实测**（今天，隔离环境内）：一次 MCP stdio 拉起（spawn + initialize + tools/list + close）**中位数 1.38s** ⇒ 70 次 ≈ **96.6s** | **96.6s** |

⇒ ⭐ **本批的 g1 收益落在 ≈ 35 ~ 97 秒**这个区间里。

⭐⭐ **为什么两个口径对不上（这本身是结论）**：

- 机器标尺是在**变异轮**上量的（每条变异起一次 pytest ⇒ 成本结构被「进程启动」主导），
  而 g1 是**一次 pytest 跑 2708 条** ⇒ ⭐ **标尺从变异轮迁移到 g1 并不精确**
  ⇒ 「下界」是把机器的加速**全部**算给机器、一点不留给本批 ⇒ 它是**保守下界**，不是估计。
- 「上界」是**机理值**：70 次子进程每次 1.38s（微基准，12 次取中位数）⇒ 根除它们的机理收益就是这么多。
- ⇒ 两个数**不能**互相证伪，但**都成立** ⇒ 诚实口径就是**区间**：**≈ 35 ~ 97 秒**。
- ⭐ 顺带修正 §36.3 的一处**估算**：当时按 ≈1.2s/次估成 70 × 1.2 ≈ **84s**，
  今天实测是 **1.38s/次 ⇒ ≈ 97s** ⇒ **当时低估了**（估少了 ≈ 13s），
  但**结论不变**（84s 与 97s 都 ≫ 全局闸门那 ≈80s 的 import 成本 ⇒ 「全局预防经济上不成立」依然成立）。

⇒ ⭐ **本批的收益不在「变异验证」那一轴，而在「后端全量套件」这一轴**：
§36.6 的对账说变异验证轴**略微变贵**（+0.09s/条），而这里才是 70 次「意外」子进程被根除的地方。

#### 36.8 结论

- ⭐⭐ **「症状只是变慢」这类缺陷，治法不是"把那几个文件改快"，是给默认值装上**会红的**闸门**：
  7-AB 治了**一个**文件（32 次）；7-AD 治了**默认值**（70 次 + 未来任何新文件）。
- ⭐⭐ **「全局预防」要先算经济账**：本批实测表明，全局闸门的每用例 import 成本
  （≈80s）几乎抵掉它省下的时间（≈84s）⇒ **全局预防不成立，全局检测才成立**。
  ⇒ 便宜的**检测**（第三方包探针，≈0 成本）+ 局部的**预防**（既有惯例）才是合算的组合。
- ⭐⭐ **「同文件 autouse fixture 的建立顺序 ≠ 定义序」** ——
  conftest 的 `_reset_app_modules` 实跑在**后面定义**的闸门**之前**
  ⇒ 任何跨 fixture 的时序假设都必须写成**显式依赖**，否则它会在某次重构里悄悄失效。
- ⭐⭐ **补丁打在会被丢弃的模块实例上 = 补丁不存在** ——
  与 2026-09-28「测试写进生产库」同源；本批把它测到了行、并落成了可复用的判据。
- ⭐ **探针与别的探针会互相踩**：判据要选**行为**（计数有没有涨）而不是**身份**（是不是我的函数）；
  真身槽**永不回填**（否则自调用环）。
- ⭐ **审计探针本身也是被测对象**：「探针把用例打红」≠「被测代码坏了」
  ⇒ 探针必须**旁路观测**（记账后仍调真身），否则你会把**自己的工具**当成**产品缺陷**去修。
- ⭐ **豁免口必须对着唯一真相源核对**（白名单）—— 否则它就是"贴个标签就能绕过后门"。
- ⚠️ **阶段二仍然建议先不做**（§33.3 的 5 条前提一条没少）—— 本批没动它。

### 37. 批次 7-AE：CI 预算块的**基线**过期（390 vs 实测 477.2）—— 「自洽」不等于「还描述现状」（2026-10-24）

> 本批同样**不碰产品行为**，只改**工具 / 守卫 / 预算块 / 变异清单**。
> 起因是 7-AD 收尾时**自己记下的一个缺陷**（当时判断「不影响安全性」而**故意不改机制**）
> ⇒ 本批就是去改那个机制，并给它装上**会红的**闸门。
> ⭐⭐ 而本批**在自己的产物里**又撞见了**同一个病**（§37.5）⇒ 这比原缺陷更有用：
> 它证明「实测会过期」不是某个文件的疏忽，而是**任何手写字段的宿命**。

#### 37.1 缺陷 A：一句「实测」已经**不描述现状**了

| 项 | 值 | 出处 |
|---|---|---|
| 预算块里的 `baseline_seconds` | **390** | 7-S 时代（注册表 188 条）的实测 |
| 7-AD 那轮的**实测**基线合计 | **477.2** | 三片 `timings_shard*.json` 的 `totals.baseline_seconds` 之和 |
| 偏差 | **+22%**（390 → 477.2） | — |

按仓库自己的规矩（`ci.yml` 预算块旁边的注释就写着）：

> 「注册表一变，旧实测立刻退化成『偏低的下界』⇒ 拿旧测量冒充现状 = **谎报** ⇒ 过渡态宁可**移除该字段**」

⇒ `390` 早已不配叫「实测」了。

⭐⭐ **而真正的问题不是「数字不准」，是「没人会红」**：

- 校验器 `ci_timeout_budget.py check` 查的是**块内自洽**：
  「条数 == 注册表 AST 实数」「上限 ≥ 按式子算出来的需要」⇒ 这两件**一直成立** ⇒ 一直绿。
- 它**没有**一条判据问「这个基线**还新鲜吗**」⇒ 过期这件事**不可见**。

#### 37.2 危害路径：它是**静默**的，而且会**翻转过渡态的方向**

预算块的两条轴（`need = max(模型, 实测)`）：

- **实测轴**：`shard_seconds`（每片实测秒数）—— 完整、可靠；
- **模型轴**：`baseline_seconds` + `per_entry_seconds` + 条数 —— 只在**过渡态**（实测轴被摘掉）时**独自**说了算。

⇒ 正常态下，过期的基线**被实测轴吸收**（实测轴更大 ⇒ 需求取实测 ⇒ 安全）。
⇒ **过渡态**下（注册表一变的那个窗口：`shard_seconds` 还没回填）**只剩模型轴**
⇒ 而模型轴的基线输入**已经过期、偏乐观** ⇒ 需求被**低估** ⇒ 上限**偏紧**

⇒ ⭐ 而「上限偏紧」的后果，正是这个工具存在的理由被它自己破坏：

> job 被 kill ⇒ **一条失败断言都没有**，只有超时日志
> ⇒ 看的人会误判成「某条变异没抓住」，而真相是「门禁没跑完」。

⇒ ⇒ **仓库的规矩「过渡态宁可移除实测（让模型接管 ⇒ 偏保守方向安全）」有个前提：
模型自己的输入必须是新的。** 本批把这个前提**补上**。

#### 37.3 为什么一直没被发现：回填能力**不在仓库里**

| 环节 | 7-AE 之前 | 后果 |
|---|---|---|
| 谁来把实测写回预算块 | 一个**临时脚本**（在 `%TEMP%` 里，跨会话会没） | 仓库里**没有**可复现的入口 |
| 下一批怎么办 | **手抄** | 手抄就会漏 |
| 漏了会怎样 | 漏掉的那个数**不影响块内自洽性** | **没有任何东西会红** |

⇒ ⭐ 7-AD 收尾时我已经把这条写进报告（「列为 7-AE 候选」），但当时的判断是
「**这一项不影响安全性**（实测轴完整 ⇒ 上限仍偏保守）⇒ 不擅自改机制」——
⭐ **这个判断本身是对的**（过渡态之外确实安全），⭐ **但它漏了过渡态那个窗口**
⇒ 这就是本批的起因。

#### 37.4 修法：三层

| 层 | 做法 | 治住什么 |
|---|---|---|
| **① 回填能力搬进仓库** | `ci_timeout_budget.py backfill --timings <t1> [t2 ...]`：读本轮成本制品 ⇒ 把**条数 / 基线 / 每条 / 每片实测**四个数字**全部**写回 ⇒ 上限由**工具自己**算（`need = max(模型, 实测)`）+1 ⇒ 收尾**自检**（写完立刻跑 `check`） | 「手抄就会漏」 |
| **② 测量记录进仓库** | 新增 `backend/tests/data/ci_budget_measurements.json`（基线**下界** / 本轮条数 / 每片实测 / 测于哪个提交 / **出处**），每轮由 ① 一起刷新 | 「没人会红」——`check` 多一条判据：**预算块里的基线不得低于最近一次实测** |
| **③ 守卫证明 ① 与 ② 真的会做** | 新守卫 `test_ci_timeout_budget_backfill_guard.py`（8 条，**运行时夹具**） | 「守卫自己坏了」 |

⭐ **为什么测量记录是「下界」而不是「高水位」**：它记的是**最近一次实测**
⇒ 每轮被刷新 ⇒ **比上轮低也是合法的**（机器变快）⇒ **不会造成永久红**；
而它同时**钉住**了「预算块的基线不许低于上一次实测」⇒ 手改小 / 没刷新 ⇒ **红**。

⭐⭐ **「四个数字一个都不许漏」写成守卫，而不是「回填跑成功了」**：
漏掉任何一个 ⇒ 那个数字永远停在旧值 ⇒ 而漏掉它**不影响自洽性** ⇒ 没人会红
⇒ 所以守卫要**逐个数字核对**（条数 / 基线 / 每条 / 每片实测）。

#### 37.5 ⭐⭐ 缺陷 B：同一个病出现在**本批自己的产物**里

7-AE 把实测记录**提交进仓库**（§37.4 的 ②）之后，收尾自查时发现：

| 字段 | 它写着什么 | 实际是什么 |
|---|---|---|
| `measured_baseline_seconds` 等**数字** | 7-AE 那轮的实测 | ✅ 由 `backfill` 写 |
| `source`（这批数来自**哪些**成本制品） | `.run/7AD-round/…` | ❌ **上一轮**的文件 |
| `measured_at`（哪天测的） | 手写的旧日期 | ❌ 手写 ⇒ 会腐烂 |

⇒ ⭐⭐ **一份叫「实测记录」的文件，指着错的轮次。**

- 根因不是「写错了」，是**结构**：`backfill` 只刷**数字**，**出处是人手写的**
  ⇒ 手写的字段迟早会腐烂（**而且没人会红**：出处错不影响任何一条判据）。
- ⚠️ **比没有出处更糟**：**没有出处**时人知道要去问；**错出处**时人直接信了
  ⇒ 它比空字段**更像**可信的。
- ⇒ **修法**：出处与日期**也由工具写**（从 `--timings` 派生 + 当天日期）
  ⇒ 指着错轮次这件事**结构上不可能**发生。
- ⇒ **守卫**（第 8 条）：夹具里**先放一份指着别的一轮的旧记录**
  ⇒ 回填后必须被替换成这批成本制品的出处 ⇒ 出处写死 ⇒ **红**。
  ⭐ 它抓的是**真症状**（"回填把旧的出处留下了"），不是人造反例。

⭐⭐⭐ **这条比缺陷 A 更值得记**：缺陷 A 是「某个数字忘了刷新」；
缺陷 B 是「**本批刚造出来的机制**，自己又长出了同一个病」
⇒ 说明「实测会过期 / 手写的会腐烂」不是疏忽，而是**所有手写字段的宿命**
⇒ 纪律：**凡是人手写的字段，迟早会腐烂 ⇒ 要么让工具写，要么删掉**
（**删掉比留着一个会腐烂的字段更诚实**）。

#### 37.6 四条新变异：各打**一个不同的性质**

| 变异 | 打的是什么 | 定向验红 |
|---|---|---|
| CI 预算回填（**基线不再取实测**） | 回填写进去的基线与实测无关 | ✅ |
| CI 预算守卫（**基线过期检查被摘掉**） | 「谎报」没人抓 | ✅ |
| CI 预算回填（**上限写死不再按需算**） | 上限不随注册表长大 ⇒ job 被 kill ⇒ 静默失效 | ✅ |
| CI 预算回填（**出处不再记录**） | 实测记录指着**上一轮** ⇒ 记录在撒谎（§37.5） | ✅ |

⇒ 定向跑 `--only "CI 预算"`：**6/6 变红**（含 7-T 那两条旧的 ⇒ 没把旧的打瞎）；
跑完副本 `git status` **干净** ⇒ 工具自己还原了。

#### 37.7 实跑：整轮 **242/242 全红**（3 片），0 仍绿 / 0 改坏 / 0 跳过

**整轮构成**（注册表 AST 实数 242 ⇒ 与预算块 `entries: 242` 一致）：

| 片 | 条目 | 基线 | 变异 | 合计（基线+变异） | 每条 | 变红 | 点名到用例 | 未跑 |
|---|---|---|---|---|---|---|---|---|
| `0/3` | 81 | 200.2s | 768.2s | **968.4s** | 9.42s | **81** | 81 | **0** |
| `1/3` | 81 | 168.6s | 734.9s | **903.5s** | 9.07s | **81** | 80 | **0** |
| `2/3` | 80 | 167.1s | 820.3s | **987.4s** | 10.25s | **80** | 79 | **0** |
| 合计 | **242** | 535.9s | 2323.4s | 2859.3s | **9.58s** | **242** | 240 | **0** |

- ⭐ **242/242 全部变红**；**0 条仍绿**；**0 条改坏**；**0 条跳过**（`not_ran_entries = 0`
  ⇒ 没有「未真正执行测试」的假阴性）。
- ⭐ **用例级覆盖度 240/242 = 99.2%**。⭐ **缺的 2 条逐条点名**（按纪律不许只报百分比）：
  - 「用例抽取守卫（插件永远写空名单 ⇒ pytest 侧一条用例都点不出名）」
  - 「用例抽取守卫（插件不记 nodeid ⇒ 名单永远是空的）」
  ⇒ 这 2 条**就是故意让抽取器瞎掉**的变异（与 7-AD 同款）⇒ **99.2% 恰恰是正确值**。
- ⭐ **4 条新变异在整轮里也各自变红**（不只是定向验红）：

  | 落片 | 变异 | 点名用例数 |
  |---|---|---|
  | `1/3` | CI 预算回填（基线不再取实测） | **5** |
  | `2/3` | CI 预算守卫（基线过期检查被摘掉） | **1** |
  | `0/3` | CI 预算回填（上限写死不再按需算） | **5** |
  | `1/3` | CI 预算回填（出处不再记录） | **1** |

  ⇒ 打红多条用例是正常的：它们破的是**工具的行为**，而工具的输出被**好几条**守卫断言
  ⇒ ⭐ **一条变异能打红多条用例 ≠ 破坏「一条用例 ↔ 一条变异」的一对一判据**
  （那个判据只管**前端覆盖矩阵**）。

**预算按实测回填（数字由**仓库内**的工具算，不手抄）**

```
python backend/scripts/dev/ci_timeout_budget.py backfill \
  --timings .run/7AE-round2/timings_shard{1,2,3}.json --commit 35d155d
```

- `entries: 242`、`baseline_seconds: **535.9**`（三片实测基线之和）、`per_entry_seconds: 9.58`
  （= 2317.3 ÷ 242 的混合均值）、`shard_seconds: 968.4, 903.5, 987.4`（**插回**过渡态里移除的字段）
- 每片需要 = `max(模型, 实测)`：**149 / 145 / 145** ⇒ 最慢片 149 ⇒ **`timeout-minutes: 150`**
- 工具**收尾自检**（写完立刻跑 `check`）✅；`ci_timeout_budget.py check` ✅ 自洽
- ⚠️ 实测记录 `backend/tests/data/ci_budget_measurements.json` **被一起刷新**
  （`measured_baseline_seconds: 535.9` / `measured_entries: 242` / `measured_at_commit: 35d155d`
  / `source: .run/7AE-round2/timings_shard1.json, .run/7AE-round2/timings_shard2.json, .run/7AE-round2/timings_shard3.json`）
  ⇒ 它就是下一轮 `check` 的**下界** ⇒ 而**出处**这次是**工具写的**（§37.5）。

**⭐ 缺陷是「当场红」的，不是我事后比对出来的**

新守卫写完、**还没回填**时，第一次跑就是 **6 passed / 1 failed**，
红的那一条就是**真缺陷本身**：

```
AssertionError: ci.yml 里的 baseline_seconds(390.0) 低于最近一次实测(477.2)
  ⇒ 它已经退化成「偏低的下界」⇒ 跑 `ci_timeout_budget.py backfill` 回填
```

⇒ 然后**用新工具**回填 ⇒ 同一条立刻转绿。
⇒ ⭐ 这是「守卫先立、缺陷被抓、再修」的顺序 —— 修完再补守卫，就永远不知道它抓的是不是真缺陷。

⭐ 第 8 条守卫（出处）同样是「当场红」的：夹具里那份指着别的一轮的旧记录，
被工具原样留着 ⇒ 红 ⇒ 修完工具才转绿。

**⚠️ 跨轮成本：整轮裸比 **不是**本批的功劳**（7-AB 纪律）

按「拿没被触及的条目当机器速度标尺」对账（两轮交集 238 条）：

| 组 | 条目 | 7-AD | 7-AE | Δ |
|---|---|---|---|---|
| **机器标尺组**（没碰本批改过的文件） | 236 | 1939.8s | 2269.9s | **+330.1s（+17.0%）** |
| **受影响组**（碰了 `test_ci_timeout_budget*.py`） | 2 | 12.8s | 16.2s | +1.1s |
| 7-AE **新增**的 4 条 | 4 | — | **+31.2s** | 新增成本 |

⇒ ⭐ **本批在速度这一轴上是略微变贵**
⇒ 而整轮裸比「每条 8.20 → 9.58」里**绝大部分是机器自己慢了 +17.0%**。
⇒ ⭐ **本批买的根本不是速度，是「成本模型不再能撒谎」**。

#### 37.8 最终提交态 g1（补记）

在**最终提交态**（`f33d37d`）上复跑后端全量：

```
2716 passed, 5 skipped, 53 warnings in 651.00s (0:10:50)
```

（rc=0）

- 与 7-AD 的最终 g1（2708 passed / 5 skipped / 53 warnings in 620.40s）比：
  **+8 条用例**（本批新增的守卫文件 7 条 + 出处那条 1 条）、**+30.6 秒**墙钟。
- ⭐ **但墙钟不可跨轮直接比**（今天这台机器在变异轴慢了 **17.0%**）⇒ 只报**同条目 Δ**：
  本批新增的守卫文件**自身**耗时 **5.34 秒**（8 条用例，副本 `@ f33d37d` 实测，
  制品 `new_guard_durations.txt`）
  ⇒ ⇒ **本批在 g1 轴的真实成本 ≈ 5.3 秒**；余下 ~25 秒是**机器**变慢，**不归本批**。
- ⭐ 本批在 g1 轴**既不提速也不减配**：它加的是**守卫**（防「谎报」），
  真正的收益不在速度上 —— 而在**预算块不再能撒谎** ⇒ CI 的 job 不会因为
  「上限偏紧 / 条数过期」被 kill ⇒ **门禁不会静默失效**。

#### 37.9 结论

- ⭐⭐ **「块内自洽」≠「块还描述现状」** —— 每个"实测值"都要有一条**独立的新鲜度判据**；
  自洽的校验器**看不见**输入过期。
- ⭐⭐ **回填能力必须住在仓库里** —— 临时脚本 = 下一个人只能手抄 = **一定会漏**，
  而漏掉的那个数**不影响自洽性** ⇒ **没有任何东西会红**。
- ⭐⭐ **「过渡态让模型接管 ⇒ 偏保守」有个前提：模型自己的输入是新的** ——
  本批把这个前提补上了（模型基线也有下界）。
- ⭐⭐ **凡是人手写的字段，迟早会腐烂** —— 本批在**自己刚造的产物**里又撞见一次
  （实测记录的出处指着上一轮）⇒ 要么让工具写，要么**删掉**（§37.5）。
- ⭐ **测量产物进仓库时当「下界」用，不当「高水位」用** ⇒ 允许它变低 ⇒ 不会造成永久红。
- ⭐ **微基准这类会漂的产物必须冻结** ⇒ 否则「报告 ↔ 证据」永远对不齐（7-AD 为此 amend 了两次）。
- ⚠️ **阶段二仍然建议先不做**（§33.3 的 5 条前提一条没少）—— 本批没动它。

### 38. 批次 7-AF/7-AG：用例级覆盖矩阵补齐 **11 个前端文件**（98 条用例 ↔ 98 条专属变异）（2026-10-24）

> 本批仍然**不碰产品行为**（只改**变异注册表 / 覆盖矩阵 / 预算块 / 守卫**）。
> 起因是 7-AF 收尾时量到的一个**真空**：前端 16 个测试文件共 179 条用例，
> 而进了「用例级覆盖矩阵」的只有 3 个文件 / 53 条 ⇒ **12 个文件、107 条用例**
> **一条专属变异都没有** ⇒ 它们断言的性质**没人证明**（文件级覆盖报告显示「已覆盖」，
> 把用例级的空缺**掩盖**了 —— 与 7-I「可计算 ≠ 看得见」同款）。

#### 38.1 起点：12 个文件 / 107 条用例「一条专属变异都没有」

| 项 | 值 | 出处 |
|---|---|---|
| 前端测试文件总数 | **16** | `frontend/tests/*.test.tsx` |
| 前端用例总数 | **179** | 同上（守卫同款正则机械读出） |
| 7-AF 结束时进矩阵的 | **4 文件 / 72 条** | `frontend_case_coverage.json` |
| **一条专属变异都没有的** | **12 文件 / 107 条** | 逐文件比对 `it()` 与注册表 |

⇒ 缺口不是「少几个文件」，而是**一大半**前端守卫的性质**从未被证明过**。

**本批的构成（两个提交，合计 100 条新变异 / 12 个文件 / 117 条用例）**

| 提交 | 内容 | 新变异 | 进矩阵的文件 |
|---|---|---|---|
| `74baa76`（7-AF commit A） | `officeFullscreen.test.tsx` 补最后两条（「默认就进沉浸态」/「沉浸只能进不能退」） | **2** | officeFullscreen（**19** 条） |
| `af1c67c`（7-AG commit B） | **6 个 worker** 造 11 个文件的专属变异，父单点合并 | **98** | 11 个文件（**98** 条） |
| 合计 | | **100** | **12 个文件 / 117 条用例** |

⇒ 注册表 **242 → 342**；矩阵 **4 文件/72 条 → 15 文件/170 条**。

#### 38.2 方法：6 个 worker 并行造变异，**注册表由父单点合并**

| 决策 | 做法 | 为什么 |
|---|---|---|
| ⭐ **单写纪律** | 每个 worker 只写自己的 3 个交付文件（`%TEMP%\7ag_out\wN_{registry_entries.py,manifest.json,verify.log}`），**注册表由父单点合并** | 并行写同一个注册表文件这条路**堵死**（6 个 writer 撞同一文件 ⇒ 冲突/丢失） |
| ⭐ **一个 worker 一个 worktree** | 6 个 `git worktree`（各带副本内 `.env` + `frontend/node_modules` junction + **独立 `cacheDir`**） | 验证要**改写产品文件** ⇒ 不能共享树；6 个 vitest 并行不共用 `node_modules/.vite` |
| ⭐ **父单点自检** | 合并前逐条核对：片段条数 == 用例数 == `it()` 实数 / 标签跨 worker 唯一 / 锚点在**真仓库**恰好命中 1 次 / 同文件内一对一 | worker 的口头结论**不可信**，父单点**自己复核** |
| ⭐ **用仓库自己的机制验红** | 每个 worker 用 `--check-anchors` + `--only <前缀>` + 覆盖矩阵守卫 | 不自己造验证脚本 ⇒ 验的**就是**CI 跑的那套 |

⇒ 6 个 worker 交付 **98 条**变异，各自**实测**打红它认领的那条用例。

#### 38.3 ⭐ 核实后的排除：`tests/XMarkdown.test.tsx`（9 条）**不进矩阵**

w4 报上来时说的是「造不出变异」。**父单点自己核实**（而不是直接采信）：

```
frontend/tests/XMarkdown.test.tsx 的全部 import：
  vitest / @testing-library/react / @ant-design/x-markdown
```

- 依赖图里**没有任何仓库自有产品代码**；
- 仓库**也没有**自己的 XMarkdown 包装组件
  （`ChatWindow.tsx:30` / `DocumentPreview.tsx:24` 都是**直接 import 第三方**）；
- ⇒ 它是**第三方冒烟测试**，不是仓库守卫
  ⇒ 改仓库产品代码**不可能**让它变红
  ⇒ 「冲着它来」这条变异**造不出来**。

⭐ 顺带把 12 个文件**全扫了一遍**（判据 = 有没有 import 仓库自有模块）：

| 结论 | 文件 |
|---|---|
| 有自有依赖 ⇒ 可进矩阵 | traceRail / employeeActivityBar / employeeAvatar / documentPreview / llmCostPanel / employeeStatusChip / thinkingHandoff / taskRunAction / codeBlock / sidebarConversations / traceRunEntry¹ |
| **纯第三方** ⇒ 不进矩阵 | **XMarkdown**（9 条） |

¹ `traceRunEntry.test.tsx` 的自有依赖是 `await import('../src/stores/chat')` 这种**动态 import** 写法
   ⇒ 「只扫 `from '...'`」的正则会漏掉它 ⇒ **判据本身要按实际 import 形式写，不能凭印象**。

⇒ 本批范围因此是 **11 个文件 / 98 条用例**（不是 12 文件 / 107 条）
⇒ 并把这条结论**写进矩阵 JSON 的说明里**（是**核实过的**排除，不是漏做）。

#### 38.4 ⭐⭐ 本批撞到的真陷阱：**行尾**把 23 条变异**静默**变成了「不执行」

这是本批**最值得记**的一条 —— 它**没有报错**，只是让门禁的一部分**不再运行**。

**经过**（父单点合并时的实测）：

1. 合并脚本用 `Path.write_text()` 落盘 ⇒ 在 Windows 上**默认 `newline=None`**
   ⇒ **把每个 `\n` 翻译成 `\r\n`** ⇒ 整个注册表从 LF 变成 CRLF；
2. 而注册表里有 **23 条「自指型」变异**（变异目标**就是注册表脚本自己**），
   它们的锚点用的是 `^...$`（**不带 `\r?`**）；
3. ⇒ 行尾多出的 `\r` 让 `$` 失配 ⇒ **锚点命中 0 次**；
4. ⭐⭐ **而「锚点失配」是「跳过」不是「变红」** ⇒ 这 23 条变异**静默不执行**
   ⇒ 门禁看起来一切正常，**实际上 23 条断言根本没跑**。

**为什么这条特别危险**：它**不产生任何红灯**。整轮照样跑完、照样「全绿」，
只是**少验了 23 条性质**。这与 7-AD 的「pytest 根本没启动 ⇒ 被判成跳过」是同一种病。

**修法**（三处一起，缺一不可）：

| 层 | 修法 |
|---|---|
| 写入 | 读用 `newline=""`（**不归一化**）、写用 `newline="\n"`（**强制 LF**）⇒ 与 `.gitattributes` 的 `eol=lf` 一致 |
| 写后 | **断言文件是纯 LF**（`data.count(b"\r\n") == 0`）⇒ 违反立刻中止 |
| 目标文件 | 目标文件的锚点写成 `\r?$`（仓库既有约定，注册表 4144 等行就这么写） |

⚠️ **仓库里另有 38 个文件的工作副本是 CRLF**（`git ls-files --eol` 显示 `i/lf w/crlf`）
⇒ 任何 `$` 结尾的锚点对它们都是**脆的** ⇒ 锚点必须 CRLF 容错。

⭐⭐ **父单点的复核也栽在同一处**：它原本用 `Path.read_text()` 读目标文件
⇒ **默认会把 `\r\n` 归一成 `\n`** ⇒ 于是「锚点命中 1 次」是**假绿**
⇒ 而 `--check-anchors` 给的是**真红**。
⇒ 教训：**复核工具的读法必须和被复核对象的读法一致**，
否则复核工具会替被复核对象**撒谎**。

⭐⭐⭐ **「隔离副本必须与真环境等价」—— 连**行尾**都要等价**

这条是本批的**第三层**同一形状的坑，值得单独记：

- w6 交来的 3 条会话侧栏锚点，用的是 `$` 结尾（**没有** `\r?`）；
- w6 **自己的验证是绿的** —— 因为它的 worktree 是**全新 checkout** ⇒ `Sidebar.tsx` 是 **LF**；
- 而父单点的**真仓库**里，`Sidebar.tsx` 的工作副本是 **CRLF**
  ⇒ 同一条锚点在这里**命中 0 次**；
- ⇒ ⭐ **worker 验过 ≠ 在真环境里成立** —— 副本与真环境**不等价**时，
  worker 的绿灯**不能**替真环境背书。
- ⇒ 修法：**锚点本身要容错**（`\r?$`，与仓库既有约定一致），
  而不是去改真仓库的 38 个文件（用户的 uvicorn 还在那个树上跑）。

#### 38.5 合并脚本自己踩的两个坑（干跑是绿的，落地才炸）

| 坑 | 症状 | 根因 | 修法 |
|---|---|---|---|
| ⭐ **嵌套列表** | 落盘后注册表**import 就崩**（`list indices must be integers or slices, not tuple`） | 合并时把片段的**外层方括号**也插进了注册表 ⇒ 列表里多出一个 list 元素 | 只取列表**内容**；补一条**落盘后自检**（`ast.parse` 一遍 + AST 条数 == 旧+新） |
| ⭐ **判据写错** | 干跑报「锚点不是 raw 字符串」**83 条** | `eval` 之后 **raw 前缀已经不存在** ⇒ 从值**反推不出来** | 换成**真正有意义的**判据：值里有无被提前解释的痕迹（`\x01` / 真实 `\t`、`\n`）+ 正则可编译 |

⭐⭐ **「干跑全绿、落地就炸」本身是一条独立教训**：
干跑只 eval **片段**，**从不 import 合并后的注册表**
⇒ 所以「合并结果能不能用」这件事，**干跑根本没验**
⇒ 必须补一条**落盘后**的验证（parse + 条数核对）。

#### 38.6 实跑：整轮 **342/342 全红**（3 片），0 仍绿 / 0 改坏 / 0 跳过

**整轮构成**（注册表 AST 实数 342 ⇒ 与预算块 `entries: 342` 一致）：

| 片 | 条目 | 基线 | 变异 | 合计（基线+变异） | 每条 | 变红 | 点名到用例 | 未跑 |
|---|---|---|---|---|---|---|---|---|
| `0/3` | 114 | 312.4s | 862.3s | **1174.6s** | 7.56s | **114** | 113 | **0** |
| `1/3` | 114 | 239.9s | 911.9s | **1151.8s** | 8.00s | **114** | 114 | **0** |
| `2/3` | 114 | 248.5s | 865.5s | **1113.9s** | 7.59s | **114** | 113 | **0** |
| 合计 | **342** | 800.7s | 2639.7s | 3440.4s | **7.69s** | **342** | 340 | **0** |

- ⭐ **342/342 全部变红**；**0 条仍绿**（0 条仍绿 / 0 条改坏 / 0 条跳过）（`not_ran_entries = 0` ⇒ 没有「未真正执行测试」的假阴性）。
- ⭐ **点名覆盖度 340/342 = 99.4%**⭐ **点名不到的 2 条逐条点名**（按纪律不许只报百分比）：
  - 用例抽取守卫（插件不记 nodeid ⇒ 名单永远是空的）
  - 用例抽取守卫（插件永远写空名单 ⇒ pytest 侧一条用例都点不出名）
- ⭐ **本批 98 条新变异在整轮里也各自变红**（不只是 worker 的定向验红）：**98 条变红，其中 98 条点名到了用例**。
- ⭐ **连带打红 10 条**（打红的是**前提/工具**的行为，**不破坏**「一条用例 ↔ 一条变异」的一对一判据 —— 那个判据只管前端覆盖矩阵）：
  - 追踪轨道守卫（完成态一挂载就展开：把展开态初值从 isStreaming 改成 true） ⇒ 额外打红 5 条：['tests/traceRail.test.tsx > TraceRail > D6: 完成态手动展开后, 不会被后续渲染收回', 'tests/traceRail.test.tsx > TraceRail > Enter / Space 也能切换展开 (role=button 不配键盘处理等于假按钮)', 'tests/traceRail.test.tsx > TraceRail > 再次点击收起', 'tests/traceRail.test.tsx > TraceRail > 完成态点击轨道展开, aria-expanded 翻转, children 出现', 'tests/traceRail.test.tsx > TraceRail > 展开且有来源时, 渲染分隔细线']
  - 追踪轨道守卫（收起后点不开也收不回：把展开态的取反改成恒为 true） ⇒ 额外打红 3 条：['tests/traceRail.test.tsx > TraceRail > D6: 流式中手动收起, 完成后不被自动展开覆盖', 'tests/traceRail.test.tsx > TraceRail > D6: 流式中手动收起完成态保持, 但下一轮流式重新自动展开', 'tests/traceRail.test.tsx > TraceRail > Enter / Space 也能切换展开 (role=button 不配键盘处理等于假按钮)']
  - 追踪轨道守卫（手动展开后立刻被收回：把展开态的取反改成恒为 false） ⇒ 额外打红 3 条：['tests/traceRail.test.tsx > TraceRail > Enter / Space 也能切换展开 (role=button 不配键盘处理等于假按钮)', 'tests/traceRail.test.tsx > TraceRail > 完成态点击轨道展开, aria-expanded 翻转, children 出现', 'tests/traceRail.test.tsx > TraceRail > 展开且有来源时, 渲染分隔细线']
  - 追踪轨道守卫（流式态挂载不展开了：把展开态初值从 isStreaming 改成 false） ⇒ 额外打红 2 条：['tests/traceRail.test.tsx > TraceRail > D6: 流式中手动收起, 完成后不被自动展开覆盖', 'tests/traceRail.test.tsx > TraceRail > D6: 流式中手动收起完成态保持, 但下一轮流式重新自动展开']
  - 追踪轨道守卫（完成时反而被自动展开：把跃迁分支的 isStreaming 判断反了） ⇒ 额外打红 1 条：['tests/traceRail.test.tsx > TraceRail > D6: 流式中手动收起完成态保持, 但下一轮流式重新自动展开']
  - 追踪轨道守卫（空轨道也渲染一个空壳：把「不渲染」改成渲染一个空 div） ⇒ 额外打红 1 条：['tests/traceRail.test.tsx > TraceRail > 在"有步骤"与"无步骤"之间来回切换不会抛 (hooks 顺序恒定)']
  - 文档预览守卫（关闭时不释放 blob URL） ⇒ 额外打红 1 条：['tests/documentPreview.test.tsx > DocumentPreview · blob URL 生命周期 > ⭐ 连续预览多个文档, 每个旧的 blob URL 都被释放']
  - 追踪轨道守卫（点轨道不展开了：把 onClick 换成空函数 ⇒ 轨道变成假按钮） ⇒ 额外打红 3 条：['tests/traceRail.test.tsx > TraceRail > D6: 完成态手动展开后, 不会被后续渲染收回', 'tests/traceRail.test.tsx > TraceRail > D6: 流式中手动收起, 完成后不被自动展开覆盖', 'tests/traceRail.test.tsx > TraceRail > 展开且有来源时, 渲染分隔细线']
  - 追踪轨道守卫（空步骤时直接抛：占位分支去读 steps[0].key ⇒ 来回切换就炸） ⇒ 额外打红 1 条：['tests/traceRail.test.tsx > TraceRail > 流式刚开始、尚无 step 时, 用一个占位节点而不是渲染空轨道']
  - 员工动态条守卫（空态也占一条空条） ⇒ 额外打红 1 条：['tests/employeeActivityBar.test.tsx > 空态 > resetTransient 之后回到空态']

#### 38.7 预算按实测回填（数字由**仓库内**的工具算，不手抄）

```
python backend/scripts/dev/ci_timeout_budget.py backfill \
  --timings .run/7AF-round/timings_shard{1,2,3}.json --commit af1c67c
```

- `entries: 342`、`baseline_seconds: **800.7**`（三片实测基线之和）、
  `per_entry_seconds: 7.69`（= 2639.7 ÷ 342 的混合均值）、
  `shard_seconds: 1174.6, 1151.8, 1113.9`（**插回**过渡态里移除的字段）
- 每片需要 = `max(模型, 实测)`：**186 / 186 / 185** ⇒ 最慢片 **186** ⇒
  **`timeout-minutes: 187`**
- 工具**收尾自检**（写完立刻跑 `check`）✅
- ⚠️ 实测记录 `backend/tests/data/ci_budget_measurements.json` **被一起刷新**
  ⇒ 它的**出处与日期由工具写**（7-AE 修的那个「手写字段会腐烂」的病不再复发）。

#### 38.8 最终提交态 g1 —— **第一次跑红了**（暴露 7-AH 的真缺陷）

在**最终提交态**（`5d6be46`）上复跑后端全量：

```
1 failed, 2715 passed, 5 skipped, 52 warnings in 650.37s (0:10:50)
```

- ⭐ **红的不是本批的产物**，是 `tests/test_ci_timeout_budget_backfill_guard.py::test_backfill_result_passes_check`；
- 而它之所以红，**本批完全没碰过它** ⇒ ⇒ 这是**被本批的改动**「顶红」的：

```
AssertionError: 回填后的预算块不自洽（rc=1）:
  ❌ 预算块里的 baseline_seconds(600.0) 低于最近一次实测(800.7)
```

**根因：夹具的绿灯只是「恰好」没踩到跨文件耦合**

| 环节 | 事实 |
|---|---|
| 守卫 ④ 的夹具 | 用**合成** timings（基线 100/200/300 ⇒ 合计 **600.0**）回填到**临时** ci.yml |
| 夹具验自洽 | 跑 `check <临时 ci.yml>` |
| `check` 的 CLI | **只接一个位置参数** ⇒ `check()` 里那个 `artifact_path`（注释写着「**只为夹具测试留的口子**」）**没被暴露** |
| ⇒ 结果 | 夹具的 `check` 只能读**仓库里那份真实**记录 ⇒ 拿「**合成的 600**」去比「**真实的 800.7**」⇒ **必红** |
| ⭐ 而那个红 | **与夹具本身对不对毫无关系** |

⇒ ⭐⭐ **7-AE 时真实基线是 535.9 < 600 ⇒ 恰好通过；本批真实基线涨到 800.7 ⇒ 露馅。**
⇒ ⇒ 「这条测试一直是绿的」**不构成**「它测的东西没问题」的证据。

#### 38.9 修法（批次 **7-AH**）与复跑

| 层 | 修法 |
|---|---|
| **工具** | `ci_timeout_budget.py check` 改用 argparse，新增 **`--artifact`**（**默认仍是仓库里那份** ⇒ CI 的真实约束**不变**） |
| **夹具** | ④ 号用例改用**夹具自己那份**实测记录 ⇒ **夹具自带它所依赖的文件** ⇒ 不再受仓库现值影响 |
| ⭐ **新守卫 ⑨** | 同时钉住两件事：显式 `--artifact` **真的生效**（给一份下界很高的记录 ⇒ 必须红）／**不给**它时**仍然**用仓库里那份（把基线改小 ⇒ 仍然红）⇒ 防止「为了修夹具而开的口子」把 ⑤ 号那条「谎报」防线架空 |

⭐ **新守卫能红**（实测，不是推理）：把工具的 `--artifact` 支持撤掉后复跑 ⇒

```
2 failed, 7 passed
  FAILED …::test_backfill_result_passes_check
  FAILED …::test_check_honors_explicit_artifact_but_default_still_uses_repo_record
```

⇒ 撤掉修复 ⇒ 两条同时变红 ⇒ 修复**确实**被这两条守着。

**复跑（最终提交态 `37bb8d4`）**

```
2717 passed, 5 skipped, 56 warnings in 641.88s (0:10:41)
```

（rc=0）

- 与 7-AE 的最终 g1（**2716 passed / 5 skipped / 53 warnings in 651.00s**）比：
  **+1 条用例**（本批新增的守卫 ⑨ 号用例）、墙钟 **−9.1 秒**。
- ⭐ **但墙钟不可跨轮直接比**（今天这台机器在变异轴**快了 11.3%**）⇒ 只报**同条目 Δ**：
  本批新增/改动的守卫文件**自身**耗时 **5.98 秒**（**9** 条用例，副本 @ 37bb8d4 实测；
  7-AE 那份是 **5.34 秒 / 8 条** ⇒ 新守卫 ⑨ 自身 **0.65 秒**）
  ⇒ ⇒ **本批在 g1 轴的真实成本 ≈ 6 秒**；余下 ~9 秒的差是**机器**变快，**不归本批**。
- ⭐ `warnings` 数在 **52~56** 之间波动（同一份代码两次跑出来不同）⇒ **不归本批**
  （新守卫文件**不产生** warning —— 逐条核过 warnings summary）。
- ⭐ 本批在 g1 轴**既不提速也不减配**：它加的是**守卫**（防「夹具 ↔ 真实值」耦合），
  真正的收益不在速度上 —— 而在「**夹具的绿灯不再只是『恰好』没踩到耦合**」。
- ⭐ 复跑是**必须的**：第一次 g1 红了（§38.8）⇒ 修完**必须**在**最终提交态**再跑一遍，
  否则「全量通过」这句话**没有同一提交态的证据**。

#### 38.10 结论

- ⭐⭐ **「第三方冒烟测试」不是仓库守卫** —— 它进不了「用例级覆盖矩阵」，
  因为「冲着它来」的变异**造不出来**。⇒ 矩阵的适用边界要**按依赖图判**，不能按文件数判。
- ⭐⭐⭐ **夹具的绿灯可能只是「恰好」没踩到跨文件耦合**（本批 g1 暴露，见 §38.8）：
  夹具用**合成**数据、校验器读**仓库真实**值 ⇒ 夹具的成败被**它没控制的变量**决定
  ⇒ ⇒ **夹具必须自带它所依赖的那份文件**；
  ⇒ ⇒ 而「给校验器开口子」时，**必须同时钉住「默认路径仍然生效」**（守卫 ⑨）。
  ⇒ ⭐ 推论：「某个测试一直是绿的」**不构成**「它测的东西没问题」的证据。
- ⭐⭐ **行尾能让门禁的一部分**「静默不执行」**：锚点失配是**跳过**不是**变红**
  ⇒ ⇒ 凡是 `$` 结尾的锚点，必须 `\r?` 容错；凡是写文件的脚本，必须**写后断言行尾**。
- ⭐⭐ **复核工具的读法必须和被复核对象一致** —— 否则复核工具会替被复核对象撒谎
  （父单点用 `read_text()` 复核 ⇒ 把 CRLF 归一 ⇒ 假绿）。
- ⭐⭐ **「干跑全绿」不等于「落地能用」** —— 干跑只 eval 片段，从不 import 合并结果
  ⇒ 必须补一条**落盘后**的验证（parse + 条数核对）。
- ⭐ **并行造变异 + 单点合并** 是可行姿势：worker 只交自己的 3 个文件，注册表由父单点合
  ⇒ 并行写同一文件这条路堵死；而父单点的那一套自检（条数 / 唯一性 / 锚点实测命中 /
  一对一 / 落盘后 parse）**比 worker 的自证更可信**。
- ⭐ **「宽是诚实的，隐瞒才有害」**：本批 98 条里有 **10 条**是「前提型」
  （打坏默认态/初值 ⇒ 连带打红别的用例）⇒ 已在注册表注释里**逐条写明原因**。
- ⚠️ **阶段二仍然建议先不做**（§33.3 的 5 条前提一条没少）—— 本批没动它。

### 39. 批次 7-AI：后端守卫的「用例级覆盖」补齐（386 条用例 → 357 条专属变异）+ CI 分片 3→6（2026-10-25）

> 📌 **本节数字全部来自仓库内工具的实测输出**，不手抄；未跑到的条目一律点名。

#### 39.1 起点：后端 2891 条用例里只有 297 条（10.3%）被任何变异点名过

- 7-AF/7-AG 收尾时量到（脚本 `.run/vrstaff_measure_backend_gap.py`，只读分析）：
  - 后端测试文件 **261** 个、pytest 用例（函数级）**2891** 条
  - 「被某条变异点名过」的只有 **297** 条（**10.3%**）
  - 文件级**一条变异都没有**的：**177** 个文件
  - 可覆盖面（能不能造出「冲着它来」的变异，判据 = 源码里有没有 import 仓库自有模块
    `app.*` / `scripts.dev`）：**252 文件 / 2851 用例**可造 ⇒ 缺 **2564** 条；
    **9 文件 / 40 用例**造不出来（只依赖第三方 ⇒ 改仓库代码不可能让它变红）
- ⇒ 用户拍板：**只补守卫类**（`*_guard*.py`）⇒ 注册表 342 → **699**，CI 分片 3 → **6**。

#### 39.2 ⭐⭐ 复核：7-AF 报出来的「379 条」是**高估**的 —— 我的量测脚本自己有个归属 bug

- 复核脚本：`.run/vrstaff_recheck_gap.py`（证据：`.run/7AI-round/gap_recheck.txt`）
- **根因一（归属）**：旧的用例抽取器只在遇到「顶格的**非** def/class 语句」时才清空 `cls`
  ⇒ **模块级的 `def test_x`**（紧跟在一个**辅助类**之后，例如
  `tests/graph/test_llm_cost_guard.py` 里的 `_ExplodingLLM`）
  **不会**清空 `cls`
  ⇒ 那条用例被记成 `_ExplodingLLM::test_xxx`（**错的键**）
  ⇒ 与实测快照里的 nodeid（`tests/x.py::test_xxx`）**匹配不上**
  ⇒ 「已被证明过」的用例被当成缺口 ⇒ **缺口被高估 4 条**（strict 口径 389 → 385）。
- **修正**：模块级 `def` / 任何顶格语句都清空 `cls`；只有**缩进**的方法才继承它。
  ⇒ 修正后的抽取器已同步进量测脚本与本批的**新守卫**（两处必须同一套口径）。
- ⭐⚠️ **根因二（口径）—— 比归属更容易漏**：判定「已被证明过」时，
  用**前缀**匹配（loose）还是**精确**匹配 nodeid（strict）？
  loose 会让 `test_foo` 撞上 `test_foo_bar` ⇒ 同一批仓库
  **loose 口径 = 379 / 375**，**strict 口径 = 385**，**差 10 条**。
  ⇒ 本批**实际用的**是 strict 口径（`guard_case_gap.json` 的 `gap_strict_total: 385`）
  ⇒ ⭐ **报数必须带口径**：不写清的话，读者拿 375 去核对证据里的 385
  会当成「报告写错了」，而真相是「两个口径」。
- ⭐ 这条本身也是一条**可复用的教训**：「缺口 N 条」这个数**必须先复核抽取器**，
  否则你会在一个错的基数上排一整批工。

#### 39.3 ⭐ 范围最终是 **386 条**，不是 379 —— 因为**本批自己新建的守卫**也是守卫类文件

- 本批新建了 `backend/tests/test_backend_case_mutation_coverage_guard.py`
  （后端用例级覆盖矩阵守卫，**11 条**用例）
- 它自己也是「守卫类」文件 ⇒ 按**仓库先例**（前端那份
  `test_frontend_case_mutation_coverage_guard.py` 的 6 条用例**同样**在覆盖范围内）
  ⇒ 它的用例也必须有专属变异
  ⇒ 否则「这条守卫自己能不能红」就没人证明。
- ⇒ 守卫类文件 **63 → 64**、用例 **601**、缺口 **386**
  （**strict 口径**：7-AF 的量测 `guard_case_gap.json` 是 600 用例 / 385 缺口，
  **已经含**本守卫文件当时那 10 条 ⇒ +1 是第 11 条 R7 ⇒ 601 用例 / 386 缺口；
  loose 口径则是 590 + 11 = 601 / 375 + 11 = 386 ⇒ **殊途同归但构成不同**）。
- ⇒ 386 = 交付 **357** + 豁免 **29** + **未交代 0**（由 `.run/vrstaff_check_exemptions.py` 双向核对）。
- ⭐ **第 11 条（R7）不是凑数，是本批实测出来的真 bug**：
  写矩阵生成脚本时发现，它的 nodeid 归一化用的是**旧口径**
  （先切 `::` 再砍参数段）⇒ 参数化 id 本身含 `::` 时算出**错键**
  ⇒ 会把「明明打红了」判成「登记与实测不符」。
  ⇒ 该脚本已对齐到守卫的 `_norm_pair`；同时用 **R7**
  （直接断言归一化函数对 6 种 nodeid 形态的行为）把这条口径**钉死**。
  ⇒ R7 本身也配了一条专属变异（打在守卫自己的判据上）⇒ 实测 **RED**。

#### 39.4 方法：11 个 worker 并行造变异 + 父单点自有 1 条，**注册表由父单点合并**（沿用 7-AG 的单写纪律）

- **11 个 worker**，每个一个 **git worktree**（`backend/.env` 指向副本内路径 ⇒ 隔离）
  + 一份**逐用例缺口名单**（`assignment.json`，机械读出，不是人抄）
- 另有 **1 条「父单点自有」条目（w0）**：本批父单点自己新建的守卫文件，它的第 11 条用例（R7）
  也必须有专属变异 ⇒ 这条由父单点自己造、自己验（`RED`）
- ⚠️ 本批 worker 只跑**后端 pytest** ⇒ **不需要** `node_modules` junction
  （7-AG 那批需要，因为跑 vitest）⇒ 少一个「递归删会顺着 junction 删掉主仓 node_modules」的坑
- 父单点给每个 worker **同一个验证工具**（`.run/vrstaff_probe_mutations.py`）
  ⇒ 11 个人不各写一套判定口径 ⇒ 「目标用例是不是真的在打红集合里」是**机械核对**，不是人眼判断
- ⭐ **工具先校准再派活**：正例 → `RED` / 反例 → `STILL_GREEN` / 锚点失配 → `ANCHOR_MISS`
  （用注册表里**已有**的一条变异做正例，避免「拿新写的工具验新写的变异」）
- ⭐ 父单点合并时在**真仓库**（不是 worker 副本）复验每个锚点**恰好命中 1 次**
  —— worker 副本是 LF，真仓有 **62 个** CRLF 文件（git 跟踪口径，7-AF 时是 54 个）
  ⇒ 副本验过 ≠ 真环境成立
- ⭐ **本批 357 条新条目的目标文件里，含 CRLF 的 = 0 条** ⇒ 行尾风险为零
  （但这个结论是**实测**出来的，不是假设的 —— 复验脚本逐条在真仓库上打过）

#### 39.5 12 个 worker（含父单点自有）的交付：一条用例一条专属变异，**豁免 29 条**

| worker | 领域 | 目标用例 | 交付 | 豁免 |
|---|---|---|---|---|
| w1 | 变异工具链 · 用例抽取 | 46 | 42 | 4 |
| w2 | 变异工具链 · 注册表/分片/结论 | 36 | 34 | 2 |
| w3 | 评估层 · 动作守卫 | 39 | 39 | 0 |
| w4 | 图编排 · 升级/状态/调度 | 37 | 35 | 2 |
| w5 | 动作总线 · 旁路/出口 | 24 | 16 | 8 |
| w6 | 检索 · 编号/引用/重排/元数据 | 24 | 24 | 0 |
| w7 | 可观测 · 成本/引用/降级/span | 33 | 33 | 0 |
| w8 | 测试隔离纪律 | 22 | 14 | 8 |
| w9 | CI 预算/需求戳/模型加载 | 39 | 39 | 0 |
| w10 | 节点注册/健康/日志/导入/状态 | 55 | 51 | 4 |
| w11 | 契约单一真相源/agent 层 + 本批新建守卫 | 30 | 29 | 1 |
| **w0** | **父单点自有**（本批新建守卫的第 11 条用例 R7） | 1 | 1 | 0 |
| **合计** | | **386** | **357** | **29** |

- 全部 worker 的工具判定：**`RED`**，`STILL_GREEN` = 0，`ANCHOR_MISS` = 0，`BROKE_FILE` = 0
- ⚠️ 每个 worker 都**如实披露**了过程中的返工（`STILL_GREEN` → 定位 → 改锚点 → 重跑红），
  这正是「工具判定口径」可机械核对的价值：worker 自己就能发现打偏了。
- ⭐ **口径自洽**：386 = 357 + 29 + **未交代 0**
  （由 `.run/vrstaff_check_exemptions.py` 双向核对：豁免的键必须在缺口名单里 ⇒
  防「凭空豁免」与「键打错」；反过来「既没交付也没豁免」的用例会被点名）

#### 39.6 ⭐⭐ 推翻 `ALREADY_JUSTIFIED` 的**文件级**豁免 —— 逐案复核后，63 条里只有 13 条真造不出来

`ALREADY_JUSTIFIED`（注册表内，2026-10-11 逐个看过）共 **8 个文件**，其中 **6 个**落在本批范围内
（`test_chunk_contract.py` / `test_docs_match_code.py` 不是守卫类文件）：

| 文件 | 目标用例 | 逐案复核结论 |
|---|---|---|
| `tests/evaluation/test_action_guards.py` | 27 | **27 条全部有可破坏的产品分支**（`app/evaluation/action_guards.py` 的 G1~G6 六类闸门判据 + `app/actions/risk.py` 的档位表）⇒ **零豁免** |
| `tests/actions/test_bypass_guard.py` | 10 | 5 条造得出（风险分级 / 审批人判定）⇒ **5 条**真造不出（canary 验真 2 + 空表恒绿 3） |
| `tests/actions/test_exit_point_guard.py` | 10 | 7 条造得出 ⇒ **3 条**真造不出 |
| `tests/test_isolation_guard.py` | 10 | 5 条造得出（`app/config.py` 的路径解析 + `app/api/conversation.py` 的 `_ConnMgr` 路径记忆 / 建表标志 / 落盘提交）⇒ **5 条**真造不出 |
| `tests/test_chat_stream_logging_guard.py` | 3 | **3 条全部有杠杆**（原判「纯静态」被推翻）⇒ **零豁免** |
| `tests/test_reexport_guard.py` | 3 | **3 条全部有杠杆**（原判「纯静态」被推翻）⇒ **零豁免** |
| **合计** | **63** | **50 条造得出 / 13 条真造不出** |

⭐ **教训**：`ALREADY_JUSTIFIED` 是**文件级**判断，而「有没有可破坏的产品分支」是
**用例级**判断 ⇒ 文件级豁免会**连带豁免掉本来能造的那些**（本批 63 条里带走了 50 条）。
⇒ 本批的做法：文件级豁免只当**线索**，逐案复核后才落成**用例级**豁免（`_exempt` 清单）。

#### 39.7 ⭐ 29 条**用例级**豁免（逐条理由，机器可核对）

清单：`.run/7AI-round/exemptions.json` ⇒ 由 `.run/vrstaff_check_exemptions.py` 核对
（每个 `(文件, 用例键)` 必须**真在**本批缺口名单里 ⇒ 防止「凭空豁免」与「键打错」）；
成因归类由 `.run/vrstaff_classify_exemptions.py` 给出（关键词命中 + 原文摘录）。

<!-- EXEMPT_CATEGORIES:BEGIN -->
1. **判红通道即被断对象**（2 条）
   用例断言的正是探针插件的两个钩子，或正是 `conftest._apply_isolation()` 直接写进
   `settings` 的那个值 ⇒ 任何破坏它们的变异都会让工具**看不见这次红** / 改不动
   ⇒ 产品侧无分支可破坏。
2. **断言对象在守卫文件自己里**（11 条）
   断言的是夹具常量 / 自身 AST / 自身常量表 / 测试脚手架里的探针函数
   ⇒ 改它 = 变异测试脚手架（本批明令禁止）。
3. **断言对象不是产品代码算出来的（无可破坏分支）**（5 条）
   断言的是**目录本身** / 源码里的**注释短语**（6 处，全是注释）/ `git ls-files` 的**索引集合**
   / **数学上恒等**的差集 / 守卫自己的**扫描根** ⇒ 没有任何产品分支能改变结论。
4. **canary 验真 / 空表恒绿**（5 条）
   守卫自己造违规文件证明检测器能红 ⇒ 检测谓词、扫描集、canary 路径**全在测试侧**
   ⇒ 产品分支管不到。
5. **单条变异打不红「至少有一处 / 全都要」**（3 条）
   例如「app/ 内**至少有一处** `with action_scope(`」要打红必须抹掉**跨 2 个文件的 3 处**绑定；
   「两个标志都要为 False」而两个标志各有**两处**来源 ⇒ 要同时改 4 处（相隔 270 行）
   ⇒ 注册表单条目只允许一处 (文件, 锚点, 替换) ⇒ 诚实地记为无杠杆。
6. **唯一判红通道会污染真实生产库**（3 条）
   用例断言的是「生产库行数不变」⇒ 要它变红只能让写操作真的连到生产库
   ⇒ 在**主仓**复验就会往 `C:/vrstaff-data/sqlite/conversations.db` 插 1 个会话
   + 2 条消息（或写 `users` / `documents` 表）⇒ 副本里安全，但交付的条目会被
   父单点在主仓复验 ⇒ 不硬凑。
   ⭐ 这是本批**最该被记住的一条**：变异测试的「造不出」有时候不是技术问题，
   而是**造出来会伤到用户的数据**。
<!-- EXEMPT_CATEGORIES:END -->



<!-- EXEMPT_TABLE:BEGIN -->
**29 条逐条点名**（由 `.run/7AI-round/exemptions.json` **机械生成** ⇒ 报告 ↔ 清单永远对得上）

| # | 测试文件 | 用例 | 成因 | 理由摘要 |
|---|---|---|---|---|
| 1 | `tests/test_mutation_failed_cases_guard.py` | `TestCaseProbePlugin::test_plugin_module_is_importable` | 判红通道即被断对象 | 该用例断言的正是探针插件的两个钩子（pytest_runtest_logreport / pytest_sessionfinish）—— 而这两个钩子**恰好就是变异验证工具自身的判红通道** ⇒ 任何删掉/改名它们的变异都会让工具**看不见这次红**（cases=[] ⇒ 判成 STILL_GRE… |
| 2 | `tests/test_isolation_guard.py` | `test_isolation_guard_redirects_sqlite_to_tmp` | 判红通道即被断对象 | 判红通道即被断对象: 断言的 app.config.settings.SQLITE_PATH 是**测试脚手架**直接写进去的值 —— tests/conftest.py::_apply_isolation() 在 `from app import config` 之后执行 `_config.set… |
| 3 | `tests/test_mutation_failed_cases_guard.py` | `TestMeasuredParametrizedFailedLine::test_real_line_contains_spaces_in_the_param_id` | 断言对象在守卫文件自己里 | 断言对象是守卫文件**自己**第 78-82 行的字面量常量，断言过程不经过任何产品代码 ⇒ 唯一能改变结论的做法是改夹具本身 = 变异测试脚手架（本批明令禁止）。 |
| 4 | `tests/test_mutation_failed_cases_guard.py` | `TestMeasuredParametrizedFailedLine::test_real_line_has_no_message_suffix` | 断言对象在守卫文件自己里 | 同上：断言对象是守卫文件内的字面量常量 ⇒ 只能改测试文件 ⇒ 不做。 |
| 5 | `tests/test_frontend_case_mutation_coverage_guard.py` | `test_detects_one_mutation_claimed_by_two_cases` | 断言对象在守卫文件自己里 | 被断的性质（矩阵规则④：同文件内一条变异被两条用例认领）的**实现整体在守卫文件内**；而用例自己把两条用例的变异名改成同一条 ⇒ 只要清单里该文件有 ≥2 条用例，规则④必然触发 ⇒ 产品侧唯一能改变结果的改法是把该文件用例降到 <2 条（那会让用例在准备场景时抛 IndexError = 崩溃红… |
| 6 | `tests/test_mutation_shard_guard.py` | `test_unknown_argument_does_not_start_a_full_run` | 断言对象在守卫文件自己里 | 判据是**子串代理**（assert "基线" not in out）。要命中需两处独立改动（未知参数不再报错退出 + 摘掉 --check-anchors 早退），而注册表单条目只有一个锚点；即便两处都改，脚本会真跑整轮基线（≈60 个守卫文件）⇒ 守卫自身 180 秒超时 ⇒ 判成 ERROR … |
| 7 | `tests/test_mutation_conclusion_guard.py` | `test_no_duplicate_top_level_definitions` | 断言对象在守卫文件自己里 | 该用例解析的是**它自己那个测试文件**（Path(__file__)），断言「同一文件内无同名顶层定义」⇒ 唯一能打破它的变异是在测试文件里加一个同名顶层定义 = 变异测试脚手架本身 ⇒ 产品侧无任何判定分支参与该断言。 |
| 8 | `tests/graph/test_state_declared_keys_guard.py` | `TestStateUpdateKeys::test_scan_covers_both_agent_and_graph_packages` | 断言对象在守卫文件自己里 | 断言 covered == {"agents","graph"}，扫描集合完全由**测试文件自身**的常量 _SCAN_GLOBS 与「两个包目录里存在 .py 文件」决定 ⇒ 产品侧唯一能改变结果的做法是删空 app/agents 或 app/graph 整个包（那不是行为变异，且会让全仓 imp… |
| 9 | `tests/actions/test_bypass_guard.py` | `TestGuardCanGoRed::test_canary_is_gone_after_the_test` | 断言对象在守卫文件自己里 | 断言测试自己的 canary 文件事后不存在；该文件由测试创建并在 finally 里删除，测试运行期不执行任何产品代码 ⇒ 产品侧既造不出这个文件、也拦不住删除（要造只能改测试文件 = 变异测试脚手架）。 |
| 10 | `tests/test_api_db_target_guard.py` | `test_probe_itself_does_not_touch_production` | 断言对象在守卫文件自己里 | 被测对象是 tests/test_isolation_guard.py::_prod_db_path()（测试脚手架里的探针，禁变异）；它唯一的产品侧输入是 backend/.env，而该文件是 **.gitignore 的本机配置** ⇒ 拿它当变异目标会在主仓改掉用户活配置，且主仓 .env 没… |
| 11 | `tests/test_script_encoding_guard.py` | `test_scan_scope_reaches_the_known_scripts` | 断言对象在守卫文件自己里 | 断言的是 `git ls-files` 的输出集合（**索引**）包含 start.bat / run_tests_safe.ps1；`git ls-files` 读索引，**与任何文件内容无关** ⇒ 单文件内容变异改不动它（要改就得动索引/.git，属变异测试脚手架）。KNOWN_SCRIPTS… |
| 12 | `tests/test_ddl_single_source_guard.py` | `TestGuardCanGoRed::test_weak_schema_would_be_caught` | 断言对象在守卫文件自己里 | 该用例自带 canary：在测试内**就地**构造弱 schema 字符串并断言其不含 NOT NULL，**全程不触碰任何产品代码** ⇒ 造不出冲着它来的产品变异（改它只能改测试自身的局部字面量 = 变异测试脚手架，纪律禁止）。 |
| 13 | `tests/test_sqlite_wal_guard.py` | `TestWalRemovesReadWriteBlocking::test_without_wal_a_reader_blocks_the_writer` | 断言对象在守卫文件自己里 | 整条链路不经过任何产品代码: _make_db(tmp_path, wal=False) 用裸 sqlite3.connect 建库, 只有 wal=True 时才 import enable_wal ⇒ 本用例连 enable_wal 都没加载。断言的两件事都是 SQLite 原生语义: 新建库默… |
| 14 | `tests/graph/test_state_declared_keys_guard.py` | `test_state_module_docstring_mentions_the_silent_drop_rule` | 断言对象不是产品代码算出来的（无可破坏分支） | 断言 "静默丢弃" in inspect.getsource(app.graph.state)，而该短语在 state.py 里共 6 处、**全是注释** ⇒ 注册表机制是「单锚点单次替换、锚点恰好命中 1 次」⇒ 一次只能抹掉 1 处 ⇒ 断言仍成立（要同时删 6 处 = 改 6 行，其中 4 … |
| 15 | `tests/actions/test_exit_point_guard.py` | `TestGuardIsNotVacuous::test_the_whole_app_tree_was_actually_scanned` | 断言对象不是产品代码算出来的（无可破坏分支） | 断言的是**守卫自己的扫描根**（app/ 下 >20 个 .py、现扫到 144；且 actions/bus.py、retrieval/mcp_client.py、agents/employees.py 在名单里）⇒ 要打红只能删/改名产品文件或改测试里的 APP_DIR ⇒ 非「改产品行为」可办… |
| 16 | `tests/test_optimization_status_board_guard.py` | `TestBoardMatchesCode::test_every_board_item_is_registered` | 断言对象不是产品代码算出来的（无可破坏分支） | 断言 set(看板解析出的项) − set(BOARD_CHECKS) 为空；而解析器只接受 P[1-9]、BOARD_CHECKS 恰好登记了 P1~P9 ⇒ **差集数学上恒为空**。要打红只能改 BOARD_CHECKS 或改解析器正则，两者都在测试文件本身 ⇒ 无产品侧杠杆。 |
| 17 | `tests/test_isolation_guard.py` | `test_under_test_path_is_not_production` | 断言对象不是产品代码算出来的（无可破坏分支） | 断言的两边都不是产品代码算出来的: tmp 侧 = conftest 隔离补丁写进 app.config.settings.SQLITE_PATH 的 pytest 临时目录(tmp_path/test.db); prod 侧 = 用例自己读 backend/.env 推导的路径(根优先, 其次 .… |
| 18 | `tests/test_e2e_path_isolation_guard.py` | `test_e2e_dir_exists` | 断言对象不是产品代码算出来的（无可破坏分支） | 纯仓库布局前置断言: E2E_DIR = Path(__file__).resolve().parents[1] / 'tests_e2e', 断言它是个目录且下面有 .py 文件。断言对象是**目录本身**, 不经过任何产品代码分支 ⇒ 没有可破坏的产品行为; 唯一能让它红的手段是移动/删除 ba… |
| 19 | `tests/actions/test_bypass_guard.py` | `TestBareSdkImport::test_detector_can_go_red` | canary 验真 / 空表恒绿 | canary 验真：测试自己造 app/actions/_guard_sdk_canary_zz.py 并要求真检测函数抓到它。检测谓词（ast.Import/ImportFrom + module=="mcp"）、扫描集、canary 的路径与内容**全部在测试侧** ⇒ 没有任何产品分支能让 c… |
| 20 | `tests/actions/test_bypass_guard.py` | `TestBypassRegistryHygiene::test_no_stale_declarations` | canary 验真 / 空表恒绿 | 遍历**测试文件内**的 DECLARED_BYPASSES，而该表当前为空 ⇒ stale 恒为空、该用例恒绿；只有往测试文件里加登记项才能变红。 |
| 21 | `tests/actions/test_bypass_guard.py` | `TestBypassRegistryHygiene::test_every_exemption_states_a_reason_and_an_expiry` | canary 验真 / 空表恒绿 | 同上：空表 ⇒ 循环体一次都不执行 ⇒ 恒绿 ⇒ 只能改测试文件。 |
| 22 | `tests/actions/test_bypass_guard.py` | `TestBypassRegistryHygiene::test_no_exemptions_remain` | canary 验真 / 空表恒绿 | 断言 DECLARED_BYPASSES == {}，而该表在测试文件里且已为空 ⇒ 恒绿 ⇒ 只能改测试文件。 |
| 23 | `tests/actions/test_exit_point_guard.py` | `TestGuardIsNotVacuous::test_scripts_guard_can_go_red` | canary 验真 / 空表恒绿 | canary 验真：脚本自造 backend/scripts/dev/_guard_scripts_canary_zz.py 并要求守卫抓到。检测谓词 TRANSPORT_FNS、豁免标记 `# guardrail: demo-script-bypass`、canary 路径与内容**全在测试侧**… |
| 24 | `tests/actions/test_exit_point_guard.py` | `TestSingleExitPoint::test_action_context_is_bound_somewhere_in_the_runtime_path` | 单条变异打不红「至少有一处 / 全都要」 | 断言「app/ 内**至少有一处** `with action_scope(`」⇒ 要打红必须抹掉**全部 3 处**绑定（employees.py:482、employees.py:598、memory/org_facts.py:143，分属 2 个文件）⇒ 注册表单条目只允许一处 (文件, 锚点… |
| 25 | `tests/test_health_semantics_guard.py` | `TestStartScriptReadiness::test_degraded_is_warned_not_silent` | 单条变异打不红「至少有一处 / 全都要」 | 断言是「start.sh 里**至少有一处** `503`」+「**至少有一处** `依赖降级`」⇒ 实测这两个子串在 start.sh 里分别出现 **7 次 / 9 次** ⇒ 单锚点变异最多删掉其中一处 ⇒ 子串仍在 ⇒ 断言恒真。要打红只能整体删掉 start.sh 约 600 行 ⇒ 那是… |
| 26 | `tests/test_no_external_calls_in_tests_guard.py` | `test_permissions_test_must_stop_at_the_retrieval_seam` | 单条变异打不红「至少有一处 / 全都要」 | 单条变异打不红『至少有一处』: 该用例的静态判据是 feats['uses_sentinel'] 与 feats['raises_sentinel'] **两个标志都要为 False** 才红, 而这两个标志在 tests/test_permissions_semantics.py 里各有**两处*… |
| 27 | `tests/test_isolation_guard.py` | `test_writing_message_does_not_touch_prod_db` | 唯一判红通道会污染真实生产库 | 唯一判红通道 = 让写操作真的落到生产库: 该用例两条断言都是『生产库 messages/conversations 行数不变』, 而健康运行时写操作被 conftest 的隔离补丁完全挡在临时库之外 ⇒ 生产库计数前后必然相等(两边都是 -1 或同一个数)。⇒ 要它变红只能让 ensure_con… |
| 28 | `tests/test_isolation_guard.py` | `test_users_table_also_isolated` | 唯一判红通道会污染真实生产库 | 唯一判红通道 = 往生产库写 users 行: 用例断言 `_count_rows(prod, 'users') == before`, 而 admin._conn() 连的是 config.settings.SQLITE_PATH(隔离期 = 临时库) ⇒ 生产库计数必然不变。⇒ 要它变红只能让 … |
| 29 | `tests/test_isolation_guard.py` | `test_documents_table_also_isolated` | 唯一判红通道会污染真实生产库 | 唯一判红通道 = 往生产库写 documents 行(2026-09-28 那次整表清空生产库的事故同族): ingest._ensure_documents_table() → _get_db() → conversation.get_db() ⇒ 连的是隔离后的临时库, 生产库计数必然不变。⇒ … |

（完整理由见 `.run/7AI-round/exemptions.json`；合计 **29** 条）
<!-- EXEMPT_TABLE:END -->

（完整理由见 `.run/7AI-round/exemptions.json`；合计 **29** 条）

⚠️ 豁免**不等于**「这条性质没人证明」⇒ 它等于「**在单条变异的粒度下**造不出来」
⇒ 报告里必须**点名**，不能只报一个总数。

#### 39.8 CI「守卫有效性」job：分片 3 → 6，上限由**仓库内工具**算

- **为什么必须分片**：平台单 job 的 `timeout-minutes` **上限 360 分钟**（GitHub Actions 语义）
  ⇒ 注册表 699 条后整轮按模型口径**装不下** ⇒ 分片不是「优化」，是唯一的出路。

<!-- SEC39_8:BEGIN -->
- **为什么是 6 片**：分片数**跟着注册表规模走**，不拍脑袋
  ⇒ 699 条 / 6 片 ⇒ 每片 **116~117** 条、**66~74** 个用例文件
  ⇒ 实测每片 **116~117** 条
  ⇒ 整轮按模型口径需要 **1295 分钟** ⇒ 装不下平台的 **360 分钟** ⇒ 分片不是「优化」，是唯一的出路
  ⇒ 最慢那片（模型口径）需要 **380 分钟**
  ⇒ ⚠️⚠️ **380 > 平台单 job 的硬上限 360** ⇒ 直接把 381 写进 ci.yml 会被**平台拒绝整个 workflow**
    （这不是「跑超时」，是「**根本跑不起来**」⇒ 门禁连启动的机会都没有）
    ⇒ ⇒ 上限必须取 **min(need + 1, 360) = 360**
  ⇒ ⭐ 「截断」**不等于**「够用」：真正够不够由**实测口径**回答 ——
    **实测口径**最慢那片只要 **231 分钟** ⇒ 装得下
    ⇒ 即「只有**模型**口径撞线、而**实测**装得下」⇒ 截断 + **如实记录**（不装作没事）
<!-- SEC39_8:END -->

- ⚠️⚠️ **本提交的范围（2026-10-26 交接时确定）：只含「报告类产物」**
  ⇒ 入库的只有：本节所在的**交付报告**、**CHANGELOG 的 7-AI 条目**、**AGENTS §49**
  ⇒ **未入库**（仍留在工作区，待下一轮补齐）：**`ci.yml` 的预算回填**、
    **`backend/tests/data/backend_case_coverage.json` 矩阵**、
    **`backend/tests/data/ci_budget_measurements.json` 实测记录**、
    **`7X-mutation-case-map.snapshot.json` 实测快照**
  ⇒ ⇒ 读者在**仓库里**看到的：矩阵仍是**占位版**（`_exempt: []`）、
    ci.yml 仍是**过渡态**（模型口径、`timeout-minutes: 196`）、快照仍是 **342 条 @ af1c67c**
  ⇒ ⇒ 本节（及 §39.10 / §39.11 / §39.12）描述的是**这一轮的实测**；
    让「声明 ↔ 实测同源」真正成立的矩阵与快照**随下一轮一起入库**
  ⇒ ⭐ 记这条是因为它本身就是 §46 那条纪律的一个实例：
    **「文档声称的状态」与「仓库里的状态」不一致时，必须写明哪一个是真的** ——
    否则读者按文档去核对仓库，会以为仓库坏了。

- ⭐ **上限不是手抄的**：`ci_timeout_budget.py shard_requirements` 算出来
  ⇒ 文档与配置**同源** ⇒ 不会漂
- ⭐ **两处片数交叉核对**：`@budget shards` 与 `strategy.matrix.shard` 列表
  ⇒ `ci_timeout_budget.py check` 会核对 ⇒ **少一片 = 漏条目，多一片 = 白烧配额**
- **过渡态**：**移除** `@budget shard_seconds`（上一轮每片的实测秒数不再描述当前注册表
  ⇒ 拿旧测量冒充现状 = 谎报 ⇒ 按仓库自己的规矩宁可让上限**回落模型**）
  ⇒ 实跑回来后由 `ci_timeout_budget.py backfill` 按 `max(模型, 实测)` 回填。
- ⚠️ **分片不省总机时**：6 片 = 6 份机器时间 ⇒ 月度配额那笔账**不变**
  ⇒ 真正的杠杆是**降跑频次**或买分钟，不是分片。

#### 39.9 ⭐⭐ 四个「一直是绿的」守卫：三个是**夹具耦合**，第四个是**断言不判红因**（整轮实跑才抓到）

- 改片数不是改一行 YAML 就完事 —— 它**立刻**抓出两个**长期为绿**的守卫：

| 守卫 | 病灶 | 为什么 3 片时代看不出来 |
|---|---|---|
| `test_ci_timeout_budget_guard.py` | `_set_matrix_shards` 原本是**注入**第二个 `strategy:` 块而不删原来的 ⇒ 变体里出现**两个** `shard:` 行 ⇒ 预算工具做**文本扫描**时读到的是**第一个** ⇒ 报「matrix.shard 有 6 项，但预算块写 shards=3」 | 真 ci.yml 恰好也是 **3** 项 ⇒ 两个来源**恰好**同值 ⇒ 混搭看不出来 |
| `test_ci_timeout_budget_backfill_guard.py` | `SHARDS = 3` **写死** ⇒ 夹具造 3 片的成本制品 ⇒ 与真 ci.yml 的 6 片**混搭** ⇒ 报「shard_seconds 写了 3 个值，但 shards=6」 | 同上 |

- ⭐⭐ **第三个是同一形状的「第三个实例」** —— 本批**提交前**主动扫描「夹具里还有没有别的
  写死 / 错配的规模参数」时抓到的（也在 `test_ci_timeout_budget_guard.py` 里）：
  - 病灶：`_with_shard_mode` 造 3 片变体时**只改** `shards` 与 `matrix`，
    **不碰** `@budget shard_seconds`（那是**每片一个值**的序列）
    ⇒ 3 片变体**继承**真 ci.yml 的 6 个实测值
    ⇒ `check()` 会**先**报「shard_seconds 写了 6 个值，但 shards=3」
    ⇒ 变体**因别的原因红** ⇒ 守「上限不足 ⇒ 必须红」的那条**假绿**
      （红的原因不是它要守的性质），守「上限足够 ⇒ 必须绿」的那条**直接红** ⇒ 整轮 g1 挂掉。
  - 为什么 3 片时代看不出来：`backfill` 在 3 片时代写回 **3** 个值 ⇒ 3 片变体继承 3 个
    ⇒ **恰好**匹配 ⇒ 同款病。
  - ⭐ 修法：变体的 `shard_seconds` **个数必须与片数对齐**（多则截断、少则补齐），
    且**期望侧与变体侧取同一份**（否则「变体继承了实测、期望只按模型算」⇒ 期望与现实脱节）。
  - ⭐⭐ **验证方式（两级）**：不是「现在全绿」，而是**反向自检** —— 模拟修复前的夹具行为
    ⇒ 必须复现「shard_seconds 写了 6 个值，但 shards=3」⇒ 复现不出来就说明修复没修对。
    （⚠️ 反向自检的源**必须自带**那个字段：用真 ci.yml（当时没有 `shard_seconds`）⇒ 病当然复现不了。）
  - ⭐⭐⭐ **再加一级 pytest 级的「撤回即红」**（`vrstaff_verify_fixture_fix_3_7ai.py`）：
    第三处修复**只在 ci.yml 里有 `shard_seconds` 时才起作用** ⇒ 此刻它是 **no-op**
    ⇒ 验证必须**自带夹具**：临时给 ci.yml 插一行 6 个值 ⇒ 撤回修复 ⇒ 跑 pytest
    ⇒ 必须红的**正是**那两条守「变体不能因别的原因红」的用例
    （`test_shard_mode_requires_the_slowest_shard` / `test_shard_mode_green_when_enough`）
    ⇒ 验完 ci.yml 与守卫文件**逐字还原**（写后字节比对断言）。
    ⇒ ⭐ 「**红的正好是那两条**」才算证据 —— 随便红一下不算。

- ⭐⭐ **教训（比这三条 bug 本身更值钱）**：
  **「一直是绿的测试」不构成「它测的东西没问题」的证据** ——
  它的绿灯可能只是「**恰好**没踩到那个跨文件耦合」。
  ⇒ 这与 7-AH 的夹具耦合教训同源，但**触发条件不同**：
  7-AH 是「夹具读**真清单**」；本批是「夹具的**两个来源**（自建预算块 / 真 ci.yml 的 matrix）**恰好同值**」。
  ⇒ **纪律**：守卫夹具里凡是「会随仓库状态变的数」（分片数 / 条数 / 文件数）一律**现读现用**；
    且夹具的多个来源必须**同源**，不许一个自建一个读真文件。
  ⇒ **配套 ①**：改仓库的**规模参数**时，**必须全量跑一遍测试** —— 规模参数一变，夹具的「恰好同值」就没了。
  ⇒ **配套 ② ⭐（第三条就是这么抓到的）**：改完规模参数后，**别只跑测试** ——
    **主动扫一遍「同类形状」**：别的夹具里有没有**写死**、或**继承了一个会变长的序列**
    的规模参数？「同款病」不会自己浮出来，只会**被主动找到**。
  ⇒ **配套 ③**：验证修复要**反向自检**（复现原症状），不是「现在全绿」。
- 修法：预算守卫改成**替换**已有的 `shard:` 行（而不是再注入一个块）；
  backfill 守卫改成片数、每片基线/变异秒**都按当前片数生成**（3 片时与历史值完全一致 ⇒ 不改变原有断言的语义）；
  第三处改成变体的 `shard_seconds` **按片数对齐** + 期望侧与变体侧**同源**。

- ⭐⭐⭐ **第四个是另一个维度 —— 而且只有「整轮真跑」才抓得到**：
  病根**不是**夹具耦合，而是**断言只判「红没红」、不判「红的原因」**：

  - 守卫：`test_ci_timeout_budget_guard.py::test_measured_shard_seconds_count_must_match_shards`
    （守的是「实测分片基线的**条数**与片数不符 ⇒ 必须报错」）
  - 它的断言是 `assert rc == 1` ⇒ 而**变体本来就会**因**别的原因**红：
    变体的 `timeout` 取**真 ci.yml** 的值，而变体的 need 是按 **3 片**算的
    ⇒ 实测 need = **329 分钟** > timeout = **196 分钟** ⇒ 「上限不够」而红
  - ⇒ 就算把「条数不符不再报错」那个判据**整个撤掉**，它**照样红**
    ⇒ 断言照样通过 ⇒ **那个性质根本没被守住**，而**没有任何东西会红**
    ⇒ ⭐ 整轮 699 条实跑里**唯一一条** `verdict=green`（= **无效变异**）就是它
  - ⭐ **修法**：断言**红的原因** —— check 的输出里**必须**出现
    「shard_seconds 写了 2 个值，但 shards=3」那条问题
    ⇒ 判据被撤 ⇒ 输出里没有那串 ⇒ 断言失败 ⇒ 守卫**红** ⇒ 变异被检出
  - ⭐⭐ **通用形状：「红」≠「坏掉了它该坏的那条性质」** ⇒ **判红通道必须唯一**。
    ⭐ 而**机械判据**是：每条变异必须打红它**声明的那条**目标用例
    （不是「打红某些用例」）⇒ 由矩阵生成的「声明 ↔ 实测交叉核对」执行
    ⇒ 本批 357 条里 **356 条立刻成立、1 条不成立** ⇒ 名单精确到一条。
  - ⭐ 连带一条**工具级**教训：本批那个「撤回修复 ⇒ 必须变红」的证明脚本，
    它的**撤回串**因被测文件后来被改过而**语法不合法**
    ⇒ 撤回后 pytest **收集阶段**就 IndentationError ⇒ 那是**环境红**、不是**判据红**
    ⇒ 脚本正确判「不成立」⇒ 但**什么也没证明**。
    ⇒ 纪律：撤回后必须**语法合法**；且红的必须是**断言**（不是收集错误）。
    ⇒ 修法：让被撤的分支**恒不成立**（`if False and cond:`），而不是按行块替换。
<!-- FIXTURE_PROOF:BEGIN -->
**修复有效性的实测证据**：

第一、二处（`vrstaff_verify_fixture_fixes_7ai.py`）：

```
① 撤回「替换 shard 行」的修复 ⇒ 预算守卫 rc=1 ⇒ 红 ✅（修复有效·断言失败（真症状））
② 撤回「片数现读现用」的修复 ⇒ backfill 守卫 rc=1 ⇒ 红 ✅（修复有效·断言失败（真症状））
③ 复原后：预算守卫 rc=0（应 0）/ backfill 守卫 rc=0（应 0）
```

第三处（`vrstaff_verify_fixture_fix_3_7ai.py`）——
⭐ 它**自带夹具**：第三处修复只在 ci.yml 里有 `shard_seconds` 时才起作用
⇒ 验证时临时给 ci.yml 插一行 6 个值，验完**逐字还原**；
⇒ 撤回后红的**正是**那两条守「变体不能因别的原因红」的用例：

```
③ 撤回「shard_seconds 对齐到片数」的修复 ⇒ rc=1 | 红的就是那两条: test_shard_mode_requires_the_slowest_shard, test_shard_mode_green_when_enough | FAILURES段=True | 收集错误=False
④ 复原后：预算守卫 rc=0（应 0）
```

⇒ ⭐ 修夹具最危险的一种失败是「**改绿了但没修好**」（你把夹具改到不报错了，可它原来报的那个错其实还在）⇒ 唯一能区分的办法是**把修复撤回 ⇒ 必须看到它重新红**
⇒ 证据: `.run/7AI-round/fixture_fix_proof.txt` / `fixture_fix_proof_3.txt`
<!-- FIXTURE_PROOF:END -->

#### 39.10 ⭐⭐ 整轮实跑：699 条全部「冲着它来」且**实测打红**（6 片串行）

- 跑法：**隔离副本**（`.wts`，git worktree + 副本内 `.env` + `node_modules` junction）
  ⇒ 与用户正在跑的后端（18000 端口）完全隔离；副本 5 条路径全部落在副本内
  ⇒ 生产库 `C:/vrstaff-data/sqlite/conversations.db` **不参与**任何写入。
- 分片：**6 片**串行（分片会改写**同一批**产品文件 ⇒ 必须串行，不能并行）
- 每片一个独立后台任务（单任务 1 小时上限 ⇒ 一片一任务）
- ⚠️ **逐条点名**：每条变异都记录它**实测打红了哪几条用例**（`cases`）
  ⇒ 「0 条仍绿 / 0 条改坏 / 0 条跳过」与「**哪条打红了什么**」是两回事，前者可由闸门判，后者要人看

<!-- SEC39_10:BEGIN -->
**实测结果（6 片串行，全部在 `.wts` 隔离副本上跑）**

| 片 | 条目 | 实测条目 | 实测秒 | 基线秒 | 打红用例次数 | red |
|---|---|---|---|---|---|---|
| 片 1/6 | 117 | 117 | 1291.1 | 388.2 | 232 | 117 |
| 片 2/6 | 117 | 117 | 1183.6 | 376.2 | 236 | 117 |
| 片 3/6 | 117 | 117 | 1297.6 | 427.1 | 195 | 117 |
| 片 4/6 | 116 | 116 | 1176.1 | 407.4 | 217 | 116 |
| 片 5/6 | 116 | 116 | 1304.6 | 347.1 | 261 | 116 |
| 片 6/6 | 116 | 116 | 1149.0 | 357.7 | 206 | 116 |
| **合计** | **699** | | **7402.0** | **2303.7** | **1347** | **699** |

- ⭐ **判定汇总（逐条点名，不是「整轮大概全红」）**：
  - `verdict=red`：**699** 条
  - `verdict=green`（仍绿）：**0** 条
  - 其它判定（改坏 / 报错）：**0** 条
  - **没跑起来**（not_ran）：**0** 条
  - red 但**没点到任何用例**：**2** 条（⇒ 抽取失明 ⇒ 门禁必须知道）
    - ⚠️ 点名：片 1/6 · 用例抽取守卫（插件不记 nodeid ⇒ 名单永远是空的）；片 6/6 · 用例抽取守卫（插件永远写空名单 ⇒ pytest 侧一条用例都点不出名） ⇒ 这类条目**自指**（它断的正是抽取器/点名机制本身 ⇒ 必然点不到用例） ⇒ 它证明的是**元性质**（「抽取器坏了会被抓到」），不是某条具体用例
- ⭐ 打红用例**去重后**共 **867** 条（实测累计点名 1347 次）⇒ 这就是「哪些用例的性质被证明过」的**事实**。
- ⭐ 整轮实测 **基线 2303.7s + 变异 7418.2s = 9721.9s**。
<!-- SEC39_10:END -->

#### 39.11 新守卫「后端用例级覆盖矩阵」：**声明与实测同源**

- `backend/tests/data/backend_case_coverage.json` **不是人写的声明**，而是由**实测**生成：
  输入 = ① 整轮实跑的快照（哪条变异打红了哪几条用例）② worker 交的 manifest（意图）
  ③ 用例级豁免清单；输出 = 矩阵 + `_exempt`。
- ⇒ **谎报/过期一律红**（守卫 R6 与快照交叉核对）
- ⇒ 守卫 R5 的完整性判据是**三选一**：
  ① 矩阵里有专属变异 ② 在 `_exempt` 里带理由 ③ 被**实测**证明过
  ⇒ 既能抓「新增没人证明的用例」，又不要求给已被证明的旧用例补专属变异。
- ⭐ **本批自己的新守卫也在受管范围内**（`--extra`）：7-AF 的缺口名单是**那时**的快照
  ⇒ 本批新建的文件不在里面 ⇒ 必须显式并进来，否则它的 11 条用例**不受完整性约束**。
  ⇒ 这正是「登记表一变，所有派生数字同时过期」的又一个实例。
- ⚠️ **本节的矩阵文件不在本提交内**（仍留工作区未入库）⇒ 见 §39.8 的「本提交的范围」说明。

#### 39.12 快照重生：实测制品必须**跟着注册表**走

- `deliverables/engineering-assurance/7X-mutation-case-map.snapshot.json`
  上一轮是 **342 条 @ af1c67c** ⇒ 注册表长到 699 条后它**静默过期**
  ⇒ 新守卫的 R6（实测背书）会拿旧快照核对新声明 ⇒ 全红。
- 本轮由**整轮的成本制品**（6 份 `timings_shard*.json` 的 `measured[].cases`）派生
  ⇒ **声明与实测同源**，且**出处**写着跑轮的那个 commit（`2493cd0`）。
- ⚠️ 快照生成脚本此前是**一次性**的（不在仓库里）⇒ 与 7-AE 修的「基线靠临时脚本回填」同病
  ⇒ 本轮至少保证了「可由已入库的成本制品复现」。
- ⚠️ **本节的快照文件不在本提交内**（仍留工作区未入库）⇒ 见 §39.8 的「本提交的范围」说明。

#### 39.13 ⭐ 最终**提交态**的全量后端测试（g1）：「全量通过」这句话的证据

- ⭐ 纪律（7-AF 实测踩到并确立）：「全量通过」这句话**必须有同一提交态的证据**
  ⇒ g1 必须在**最后一个提交之后**跑；第一次 g1 可能**红** ⇒ 修完**必须复跑** ⇒ 复跑才是证据。
- ⚠️ 跑 g1 会**抢 CPU** ⇒ 必须与「变异整轮」**错开**（否则实测秒数被污染）
  ⇒ 本批的 g1 排在**整轮 6 片跑完之后**、commit C 之后。
- ⚠️ 口径与 7-AF 一致：`tests/` 全量，忽略 `learn_l1..l5` 与 `evaluation`。
- ⚠️ **墙钟不可跨轮直接比**（机器会变快）⇒ 只报**同条目 Δ**。

<!-- G1_RESULT:BEGIN -->
<!-- G1_RESULT:END -->

#### 39.14 结论、局限与**明确没做**的事

**结论**

1. ⭐ **「守卫红过」≠「这条用例断言的性质被证明过」** ——
   后端 2891 条用例里只有 **297** 条（10.3%）被任何变异点名过；
   本批把**守卫类**的 **386** 条缺口补到 **357 条有专属变异 + 29 条逐条写明为什么造不出来**，
   **未交代 0**。注册表 342 → **699**。
2. ⭐ **文件级豁免是「线索」不是「结论」**：逐案复核推翻了 `ALREADY_JUSTIFIED` 里 **5 个**文件
   （63 条里 50 条其实造得出来）⇒ 豁免必须落到**用例级**、**逐条写理由**、
   并由脚本**双向核对**（键必须在缺口名单里）。
3. ⭐ **规模参数一改，长期为绿的守卫会当场露馅** —— 本批改分片数就抓到两个
   （详见 §39.9）⇒ **「一直是绿的测试」不构成「它测的东西没问题」的证据**。
4. ⭐ **变异测试的「造不出」，有时是「造出来会伤到用户的数据」** ——
   3 条用例的唯一判红通道会往**真实生产库**写数据 ⇒ 诚实地豁免比硬凑好。

**局限（点名，不藏）**

- ⚠️ **2 条变异的「红」是**上游 fail-fast 的连带红**（worker 自报，父单点**按实测证据复核**）：
  - w7：`test_employee_intent_is_declared_for_every_employee` ——
    变异「员工注册表少一条岗位意图」会让该模块**在收集/导入期就炸**
    ⇒ **同文件 11 条用例一起红**（实测红集合 = 11 条）⇒ 目标用例确实红了，
    但它的红是**连带**的，不是它自己的断言被破坏；
  - w7：`test_direct_route_targets_are_registered_nodes` —— 同款（白名单少一个节点 ⇒ 上游先炸），
    实测红集合 = **10 条**。
  ⇒ 这 2 条**仍然是有效杠杆**（变异确实打红了目标用例），但「证明的是哪条性质」
    比另外 355 条**弱一档** ⇒ 报告点名，不当头条。
- ⭐ **父单点复核修正了 worker 的一处自评（过严）**：
  w10 报的 `test_business_node_names_are_not_repeated_in_literals`
  「红的理由与用例名不完全对齐」—— 按**实测红集合**看，它**只红了目标用例本身（1 条）**
  ⇒ 是**精准命中**，不是 fail-fast 连带 ⇒ **不弱一档**。
  ⇒ 这正是「worker 如实披露 + 父单点按证据复核」这一对配合的价值：
  **披露不能直接照抄，也不能直接否掉** ⇒ 要看实测红集合。
- ⚠️ **w8 报告了 3 条结构性连带打红**（`test_switches_journal_mode` 与
  `test_with_wal_the_same_write_succeeds` 的断言互含 ⇒ 任何打红其一的 WAL 变异必然同时打红另一条）
  ⇒ 这类「连带」是**诚实的**（不是造假），已在注册表注释里逐条写明。
- ⚠️ **本批只补了守卫类**：其余 **2564** 条缺口（非守卫类用例）**没动**
  ⇒ 「后端用例级覆盖」这件事**只完成了一半**，且是**风险更低的一半**
  （守卫类用例的断言对象往往是产品分支 ⇒ 杠杆清晰）。
- ⚠️ **快照生成脚本仍未进仓库**（本轮由已入库的成本制品派生 ⇒ 可复现，但入口不在仓库）
  ⇒ 与 7-AE 修的「基线靠临时脚本回填」同病 ⇒ **下一批应把它写进 `backend/scripts/dev/`**。
- ⚠️ **阶段二（把快照变成配置）仍建议先不做** —— §33.3 的 5 条前提一条没少，本批没动它。

<!-- SEC40:BEGIN -->
### 40. 批次 7-AJ：3 个新守卫的 11 条用例「没人证明」⇒ 补专属变异（注册表 699 → 707）（2026-10-26）

#### 40.1 起点：新守卫写好了、测试也全绿，但**没进覆盖矩阵** ⇒ R5 看不见它们

7-AJ 在工作区新建了三个守卫文件（fusion 的 hop 对齐 / enqueue 的并发窗口 / 对话路径的失败落账），共 **11 条用例**。

⚠️ **它们当时是「绿」的，但绿得没有意义**：后端用例级覆盖矩阵守卫的 R5（完整性）只遍历**矩阵里登记的文件** ⇒ 这三个文件不在矩阵里 ⇒ R5 根本不看它们 ⇒
**它们断言的性质没有任何人证明过**。这是比「一条用例缺专属变异」更隐蔽的一档：
不是「登记漏了」，而是**连登记的那张表都没收录这个文件**。

#### 40.2 ⭐ 方法：复用优先（8 新 + 2 复用），而不是「能造就造」

本批登记的变异：**新造 8 条 + 复用 2 条既有变异** ⇒ 注册表 699 → **707** 条。

「复用」的具体做法：把新守卫文件**加进既有变异的用例列表** —— 同一个机制同时打红两处，那是**诚实的连带**（后端矩阵允许跨分支共享；R4 只禁止**同一个文件内**一条变异被两条用例认领）。

| 本批的 11 条新用例 | 矩阵**声明**的变异 | 打法 | 实测背书 |
| --- | --- | --- | --- |
| `test_fusion_hop_alignment_guard.py::test_two_hop_real_sequence_picks_latest_produce` | 回环第二跳产出不再优先(退回静态 fusion_priority) | 复用既有 | ✅ 被实测打红 |
| `test_fusion_hop_alignment_guard.py::test_safety_timing_same_semantics` | [7-AJ] 融合：用 current_hop 判本跳（safety 调用点错开） | 新造 | ✅ 被实测打红 |
| `test_fusion_hop_alignment_guard.py::test_no_produce_falls_back_to_static_priority` | [w4] 融合：无产出记录时不再退回静态优先级 | 复用既有 | ✅ 被实测打红 |
| `test_fusion_hop_alignment_guard.py::test_latest_produce_hop_is_max_of_produce_entries` | [7-AJ] 产出跳数取最早一批（min）而不是最新（max） | 新造 | ✅ 被实测打红 |
| `test_fusion_hop_alignment_guard.py::test_latest_produce_hop_empty_state_is_zero` | [7-AJ] 产出跳数：空状态不再返回 0 | 新造 | ✅ 被实测打红 |
| `test_queue_race_guard.py::test_race_same_payload_returns_winner_task` | [7-AJ] 队列竞态：同载荷输家不再报 dedup | 新造 | ✅ 被实测打红 |
| `test_queue_race_guard.py::test_race_loser_task_is_cancelled` | [7-AJ] 队列竞态：输家任务不再被取消 | 新造 | ✅ 被实测打红 |
| `test_queue_race_guard.py::test_race_different_payload_raises_conflict` | [7-AJ] 队列竞态：不同载荷不再报冲突 | 新造 | ✅ 被实测打红 |
| `test_chat_task_failure_guard.py::test_executing_task_becomes_failed_with_result` | [7-AJ] 对话失败落账：终态写成 WAITING_APPROVAL | 新造 | ✅ 被实测打红 |
| `test_chat_task_failure_guard.py::test_non_executing_task_is_untouched` | [7-AJ] 乐观并发：状态条件被旁路（非执行中的任务也会被改） | 新造 | ✅ 被实测打红 |
| `test_chat_task_failure_guard.py::test_done_task_is_untouched` | —— | **豁免**（无专属变异，性质由连带证明） | ✅ 被实测打红 |

⚠️ 表格里**声明**与**实测**分列：声明来自覆盖矩阵，实测背书来自实测快照（R6 保证每条声明都有实测背书）⇒ 两者对不上就会红。

#### 40.3 ⭐ 那第 11 条用例为什么**没有**专属变异（双层防线，不是偷懒）

`test_done_task_is_untouched` 断言「对着 DONE 任务闲聊失败 ⇒ 状态不被误伤」。
它的性质被**同一处 CAS 条件**保护，而 CAS 之外还有**第二层**：状态机转移表（DONE 是终态 ⇒ DONE→FAILED 非法）。

⇒ 一条变异若只打「CAS 的状态条件」这一层，会被转移表挡住 ⇒ **打不红**；
⇒ 而要打红它，必须**同时**打破两层 ⇒ 那就不是一条「专属变异」了。

⇒ 本批的处理：它进 `_exempt`，理由写明「**没有专属变异，但性质已被实测证明**」（「乐观并发：状态条件被旁路」那条变异会**连带**打红它与 PENDING 那一条）。⚠️ 豁免的含义是「没有**专属**变异」，不是「没人证明」—— 这两者必须分开说。

#### 40.4 ⭐⭐ 同伴会话同分支并行改仓库 ⇒ 提交版必须**机械剔掉**同伴的改动

本批提交的文件里有 `dispatch_log.py` 与 `api/chat.py` —— 这两个文件**同时**含
本批改动与同伴会话（批次 8-A）的改动。文件**不可拆分** ⇒ 提交它们就等于提交同伴的改动。

⇒ 本批的做法（机械、可审计，不靠手改）：

1. 对**能按 hunk 分离**的文件：`git diff` 出 hunk，按标记分类，只保留本批的 hunk，再用 `git apply` 打到 HEAD 版本上；
2. 对**本批与同伴混在同一 hunk** 的文件（注册表）：按**条目块**手术 —— 按标签定位条目块，删掉同伴的条目、把同伴改过的锚点还原成 HEAD 的；
3. 产出一份「**提交版文件集**」，随后 **① 覆盖工作区 → ② 只 add 白名单 → ③ 恢复工作区完整版 → ④ commit** ⇒ 提交内容 = 提交版，工作区内容 = 完整版（同伴的改动原封不动留在工作区）。

#### 40.5 ⭐ 一个工具坑：`core.autocrlf=true` 让 `git apply` 写出 CRLF ⇒ 5 条锚点失配

提交版文件集第一次构建出来时，「提交态自洽」检查报了 **5 条锚点失配**（含本批自己的 2 条）。
症状是「锚点写错了」，真相是：**`git apply` 按工作区转换写回 ⇒ 文件变成 CRLF** ⇒ 锚点里的 `$` 吃不到 `\r` ⇒ 全部失配。

⇒ 修法两处：① `git apply` 加 `-c core.autocrlf=false`；② **落盘硬断言**：提交版文件含 CRLF 就**拒绝落盘**（不靠人眼）。
⭐ 这类坑的共同形状：**工具把产物写坏了，而症状落在别处** —— 「锚点失配」听起来像登记表写错，实际是写文件那一步改了行尾。

#### 40.6 ⭐⭐ 两次「变异判绿」⇒ 两次都揪出**真漏洞**（守卫其实没在守它该守的性质）

本批实跑 57 条变异时，有**两条先后判绿**。它们的形状不同，但**教训同款**：

**① 第一条绿：`[w9] CI 预算回填：实测记录读不到时不再 fail-closed`**

根因：那条守卫只判 `rc == 1`，**不判红因** ⇒ 而它当时**本来就会**因「注册表条数与预算块不一致」而红（副本的 ci.yml 还停在 699 条，注册表已是 707 条）
⇒ 就算「实测记录读不到时不再报错」那个判据被撤走，它**照样红** ⇒ 断言照样通过 ⇒
**那个性质根本没被守住，却没有任何东西会红**。

⇒ 修法：守卫改用 CLI 的 `_run_check` 并**断言输出里确实有**「找不到实测记录」⇒ 红因唯一 ⇒ 性质被守住。

**② 第二条绿：`[w9] CI 预算守卫：分片上限不再按最慢那一片算`**

根因（更隐蔽）：**夹具被平台上限压平了**。判定用的下限是
`platform_floor(need) = min(need, 360)` ⇒ 只要 need ≥ 360，
「最慢那一片」(max) 与「全部之和」(sum) **都被压成 360** ⇒ 两者**不可区分**
⇒ 守「上限按最慢那一片算」的那条守卫**对性质不敏感**
⇒ 变异把 `max` 改成 `sum` 之后，上下限**一模一样** ⇒ 守卫照样绿。

⇒ 修法三处：① 变体里的**保守系数取 1**（让 need 落到平台上限**之下** ⇒ max/sum 可区分）；
② 期望**一律从变体自己算**（`_shard_rows` ⇒ 变体与期望同源 ⇒ 不会「因别的原因红」）；
③ 补一条**夹具敏感度自检**（断言 `need_max < 平台上限` 且 `need_sum > need_max`）
⇒ 把「夹具还敏感吗」从「靠人记得」变成**会红的判据**。

⇒ 修完重测 **14 条 ci-budget 变异**：**14/14 条红**；
其中「分片上限不再按最慢那一片算」那条**打红了它的两条目标用例**
（`test_shard_mode_requires_the_slowest_shard` + `test_shard_mode_green_when_enough`）⇒ 性质真的被守住了。

⭐⭐ **这一节的教训（与 §39.9 同族，但更深一层）**：
「红」≠「坏掉了**它该坏的那条**性质」；反过来「绿」也≠「它测的东西没问题」。
⇒ 一条变异判绿时，**先怀疑夹具与环境**（夹具自相矛盾、基线本身是红、
夹具被某个上限/常量压平），**再怀疑产品** —— 否则会去改一个没坏的守卫，
把唯一能抓这条变异的判据改成「更宽松」⇒ 性质就此失守。

#### 40.7 实跑：改动了产品文件 ⇒ 落在它们上的历史实测全部过期 ⇒ 本轮重跑 57 条

本批改动的**目标文件**共 **6** 个（`app/agents/fusion.py`、`app/api/chat.py`、`app/graph/dispatch_log.py`、`app/tasks/queue.py`、`app/tasks/repo.py`、`scripts/dev/ci_timeout_budget.py`）⇒ 落在这些文件上的历史变异的实测结论**全部过期** ⇒ 本轮实跑 **57 条**（改动文件上的历史变异 + 本批新造 + 复用的两条）。

- 实跑结果：**57/57 条 verdict=red**，其中 57 条带**实测打红的用例名**；0 条仍绿 / 0 条改坏 / 0 条没跑成；
- 实跑耗时 672.0 秒（隔离副本，提交态 `b60d4e1`）；
- 其中 **14 条 ci-budget 变异是在「基线变绿之后」重测的**（第一轮那批的「红」被基线本身的红顶替 ⇒ 红因不可信 ⇒ 必须重测）；
- 其余变异的实测结论沿用上一轮（它们的**目标文件没变** ⇒ 结论不受影响）。

#### 40.8 覆盖矩阵与实测快照：397 = 367 + 30 + 0

- 覆盖矩阵：**受管文件 61 个**；受管用例总数 **397** = 已声明 **367** + 豁免 **30** + 未交代 **0**；
- 实测快照：**707 条**（注册表 AST 实数 707 ⇒ 一致）；打红用例 1364 次 / 去重 879 条。

⚠️ 「受管用例总数」增加 ⇒ 缺口口径随之变化：上一轮报的 **386** 变成了 **397**（= 367 + 30 + 0）—— 口径写在报告里，读者可按 §40.8 的式子自己对上。

#### 40.9 CI「守卫有效性」job：预算按**实测**回填

- 预算块：`entries = 707` / `baseline_seconds = 2303.7` / `per_entry_seconds = 13.75` / `safety_factor = 8.0` / `shards = 6`；
- `timeout-minutes = 360`（平台单 job 硬上限 360 ⇒ 由仓库内工具按 `min(need+1, 360)` 钳制，不再手写）。

⭐ 回填用的数字**全部由仓库内工具**算出（`ci_timeout_budget.py backfill`），报告里只是**读出来** ⇒ 文档与配置**同源**，不会各自漂移。

#### 40.10 ⭐ 最终**提交态**的全量后端测试（g1）

⚠️ **本轮 g1 的第一跑报了 8 条红，根因不是产品回归，而是驱动脚本自己**：
g1 的驱动脚本把子进程的环境变量**替换**成了一个「最小 PATH」
⇒ **git / rg 凭空消失** ⇒ 凡是调它们的守卫（密钥扫描 ×4 / 脚本编码 ×2 /
文档数字 ×1 / code_search ×1）**同时红**，红因是 `FileNotFoundError: [WinError 2]`。

⭐ 判据（可复用）：**「一起红 + 单独跑全绿」⇒ 先怀疑环境，再怀疑产品**
——把那 3 个守卫文件单独跑 = 17 passed ⇒ 环境问题，不是产品问题。
⇒ 修法：驱动脚本改用 `env = dict(os.environ)` + **增量**覆盖（不再手写最小 env）。
⇒ 与 §40.6 同族：**「红」必须先归因到「它该坏的那条性质」**，
否则就会把一次**驱动脚本的 bug** 记成产品的账。

<!-- G1_RESULT:BEGIN -->
**g1 结果**：✅ 全绿 —— **3061 passed / 0 failed**，耗时 850.4 秒。

| 段 | 命令 | 通过 | 失败 | 用时 |
| --- | --- | --- | --- | --- |
| `core` | `pytest tests/ --ignore=tests/learn_l1 --ignore=tests/learn_l2 --ignore=tests/learn_l3 --ignore=tests/learn_l4 --ignore=tests/learn_l5 --ignore=tests/evaluation -q` | 2740 | 0 | 783.9s |
| `evaluation` | `pytest tests/evaluation -q` | 102 | 0 | 27.2s |
| `learn_l1_l2` | `pytest tests/learn_l1 tests/learn_l2 -q` | 51 | 0 | 11.7s |
| `learn_l3_l4_l5` | `pytest tests/learn_l3 tests/learn_l4 tests/learn_l5 -q` | 168 | 0 | 27.6s |

⭐ 口径：跑在**提交态副本**（`C:\codePlace\VRstaff\.wt7aj\backend`）里，分 4 段（与 `make test-safe` 同款分段，规避 Windows 全量内存崩溃）⇒ 主工作区全程不动；**4 段全绿才算绿**。
<!-- G1_RESULT:END -->

#### 40.11 结论、局限与**明确没做**的事

**结论**：

1. 「新守卫写了、测试全绿」**不等于**「它的性质有人证明」—— 缺口有两层（① 登记漏了 ② 连表都没收录），R5 只挡得住第一层；
2. 复用既有变异（把新文件挂进它的用例列表）是**诚实的连带**，比造一条同义变异更可信，也更省；
3. 并行会话改同一分支时，**提交版 ≠ 工作区** ⇒ 必须机械构造提交版并逐项校验。
4. ⭐⭐ **「红」必须先归因到「它该坏的那条性质」** —— 本轮三次「红」都不是产品问题：① 守卫只判 `rc` 不判红因 ⇒ 性质其实没被守住；② 夹具被平台上限压平 ⇒ max/sum 不可区分 ⇒ 守卫对性质不敏感；③ g1 的驱动脚本替换了环境变量 ⇒ git/rg 消失 ⇒ 8 条守卫以 FileNotFoundError 变红。⇒ 三次都是**判据自身**的问题 ⇒ 不先归因，就会把它们记成产品的账。

**局限**：

1. 本轮只重跑了**受影响**的变异（其余沿用上一轮实测）—— 这依赖「目标文件没变 ⇒ 结论不变」，前提是那 650 条变异**不碰**本批改动的 6 个目标文件（已用注册表 AST 逐条核对）；
2. `test_done_task_is_untouched` 仍然**没有专属变异**（双层防线的结构性结果）。

**明确没做**：

1. 没有推倒 7-AI 的 386 条结论 —— 只在其上**追加**本批的 11 条；
2. 没有动同伴会话的 8-A 改动（它整块留在工作区）；
3. 没有跑整轮 6 片（约 3 小时）—— 本批只重跑受影响的子集。
<!-- SEC40:END -->
