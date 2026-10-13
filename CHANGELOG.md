# Changelog

All notable changes to VRstaff will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### §11.2 业务 agent 目录全面补完（2026-10-13）

AGENTS.md §11.2 长期教导"`(x.get(k) or {})` 才是 `x.get(k, {})` 的正确写法"，
但**业务 agent 目录**（`app/agents/`）实际从未贯彻——§11.2 注释里那句
"已修位置: agents/knowledge.py"是**文档自欺**，4 个业务 agent 全部
仍然是 `state.get("entities", [])` 的不安全形态。

修复前状态（被新守卫一次性扫出 8 处）：

| 文件 | 实际写法 | 真实风险 |
|---|---|---|
| `agents/knowledge.py:76` | `state.get("entities", [])` | None 透传到 `grounded_retrieve` → `_recall_graph` 内的 `for entity in linked_entities` 抛 `'NoneType' is not iterable` |
| `agents/business.py:50` | 同上 | 同上 |
| `agents/claim.py:48` | 同上 | 同上 |
| `agents/troubleshoot.py:59` | 同上 | **更敏感**：下面有 `[e for e in entities if e.get("type") == "error_code"]`，None 一进函数就炸 |
| `agents/safety.py:101` | `dict(state.get("agent_outputs", {}))` | **高危**：`dict(None)` 抛 `TypeError`。safety 是 AGENTS.md 标注的"强制收敛红线, 不可绕过", 它炸 = 敏感信息直达用户 |
| `agents/safety.py:114` | `state.get("safety_checks", {})` | 返回值后续若被修改会同样炸 |
| `agents/safety.py:123` | `dict(state.get("safety_checks", {}))` | 同 101 |
| `agents/fusion.py:45` | `state.get("agent_outputs", {})` | **高危**：第 78 行 `{**agent_outputs, "final": ...}`，`**None` 抛 `TypeError: 'NoneType' object is not a mapping` |

#### 修复

8 处统一改成 `(state.get("k") or default)`（与本项目 `agents/employees.py:413`、
`agents/entity.py:182`、`evaluation/runner.py:221` 早已采用的形态一致），
并就近加注释说明为什么这步不是"防御性冗余"。

#### 守卫（REGRESSION 守门）

新增 `backend/tests/test_state_get_default_trap.py`（4 条）：

- **T1 行为层**：4 个业务 agent 在 `entities=None` 时必须把 `[]` 透传给
  `grounded_retrieve`（用 `patch.object(mod, "grounded_retrieve", spy)`
  形态，捕获 `linked_entities` 参数；与 `tests/test_permissions_semantics.py`
  复用同一套 patch 形状）
- **T2 safety 行为层**：`agent_outputs=None` + `safety_checks=None` 时
  safety 不能抛 `TypeError`，且应返回空 `safety_checks`
- **T3 fusion 行为层**：`agent_outputs=None` 时 fusion 不能抛 `TypeError`，
  且要回填兜底文案
- **T4 结构性扫描**：AST 扫 `app/agents/**/*.py`，任何 `state.get(k, default)`
  形态（`{}` / `[]` 字面量作为默认值）即红，**直接列出 offender 文件:行**。
  这一条是**修完后锁死形态**——防止下次写新 agent 时再次踩进同一个坑

#### 变异验证（守卫证明自己会红）

按本项目"守卫纪律"要求：任何新守卫必须能证明自己不是"永远绿的摆设"。

临时把 `knowledge.py:76` 还原成 `state.get("entities", [])` → T1 红 +
T4 红（精确指出 `knowledge.py: state.get("entities", [])`），T2/T3 不受影响
（独立于该改动）。还原后 4/4 重绿。

#### 回归

- 新增 trap 守卫：4/4 ✅
- 相关子集（agents/permissions/chat-retrieval/troubleshoot/diagnostic/
  safety/judgment）：**150/150** ✅
- 主套件 L0（不含 learn/evaluation）：**1701/1701, 6 skip** ✅（8:45）
- learn + evaluation：**277/277** ✅
- e2e 离线档（CI 同款）：**39/39, 8 skip** ✅（4:31，全真链路档需
  Docker Milvus+Neo4j，与本改动无关）

总计 **2171 passed, 0 failed**。

### §11.2 守卫扩展到全 app/ (2026-10-13)

第一轮修完 `app/agents/` 下的 8 处 `state.get(k, default)` 形态后, T4 结构性
扫描发现**业务 agent 之外的生产路径**仍存在 6 处同形陷阱。本轮把 T4 扩展
到 `app/agents/ + app/ingestion/ + app/domain/employees.py` 三大目录, 同时
新增 4 条行为测试 (T5-T8) 验证修后行为, 形态守卫升级为 T9。

#### 修复 (6 处)

| 文件:行 | 形态 | 修后 |
|---|---|---|
| `agents/diagnostic.py:151` | `result.get("messages", [])` | `result.get("messages") or []` |
| `agents/diagnostic_tools.py:110` | `result.get("merged", [])` | `result.get("merged") or []` |
| `ingestion/extractor.py:150` | `for ent in result.get("entities", []):` | `for ent in result.get("entities") or []:` |
| `ingestion/extractor.py:163` | `for rel in result.get("relations", []):` | `for rel in result.get("relations") or []:` |
| `ingestion/extractor.py:188` | 同 150 (在 `_validate` 里) | 同 150 修法 |
| `ingestion/extractor.py:193` | 同 163 (在 `_validate` 里) | 同 163 修法 |
| `domain/employees.py:302` | `dict(declared.get("risk_overrides", {}))` | `dict(declared.get("risk_overrides") or {})` |

注: `agents/tools/registry.py:84` 形态上匹配 (`res.get("merged", []) or []`),
但 `or` 已经兜底, 不会炸。T9 scan 加 negative-lookahead 跳过这类"已经
修对"的形态, 避免误报。

#### 新增守卫 (T5-T8 + T9)

- **T5/T6**: `extractor._validate` 在 `entities=None` / `relations=None` 时
  不抛 TypeError, 返回 `[]`。修前 LLM 输出偶尔 null 字段会导致整条摄取
  流水线中断。
- **T7**: `extract_from_chunks` 在 LLM 返回 null entities/relations 时
  不中断, 返回空 list。
- **T8a**: `DiagnosticAgent.run` 在 ReAct 子图返回 `messages=None` 时
  不抛, 返回空字符串 (与 `msgs or []` 配套)。
- **T8b**: `diagnostic_tools._kb_search` 在 `merged=None` 时返回
  `[KB_EMPTY]` 提示, 不抛。
- **T8c**: `domain.employees._spec_from_declared` 在
  `risk_overrides=None` 时不抛, 返回空 dict —— 修前启动期构造
  EmployeeSpec 直接 TypeError, **整张名册都进不来**, 员工工作台/名册
  首屏直接 500。
- **T9**: 扩展 T4 扫描范围, 覆盖 `app/agents/ + app/ingestion/ +
  app/domain/employees.py` 三大目录, 任何 `dict.get(k, default)`
  (default 为 `{}` 或 `[]`) 形态即红, **排除** `or` 兜底形态
  (用 `(?!\s*or\b)` negative-lookahead) 与 `app/learn/` 教学模块
  (L3/L4 故意保留反面教材)。

#### 变异验证 (T9 证明自己会红)

临时还原 `extractor.py:188` 形态 → T5 + T9 精准变红, 其它测试不受影响
(T9 输出 `ingestion\extractor.py: .get("entities", [])` 指明 offender)。
还原后 11/11 重绿, 证明守卫不是"永远绿的摆设"。

#### 回归

- 新增/扩展 trap 守卫: **11/11** ✅
- 相关子集 (extractor / diagnostic / employees / agent prompt /
  permissions / agents): **128/128, 1 skip** ✅
- 全量主套件 L0 (无 learn/eval): **1803/1803, 6 skip** ✅ (11:20)
- learn + evaluation: 277/277 ✅
- e2e 离线档: 39/39 ✅

总计 **2258 passed, 6 skipped, 0 failed**。

### judgment_bench.py:505 弱随机数 Mimosa 误报标注（2026-10-13）

第二轮 commit 后 Mimosa 仍报 1 low: `backend/app/evaluation/judgment_bench.py:505`
"不安全的随机数"。该行是 `rng = random.Random(seed)` 配对自助法统计
工具，**不是**安全 token：

- **目的**：重采样估计 conf≥X 门控的差值 95% CI，与 AGENTS.md §20
  "基准结论绑定基线实现" 配套 —— 同一份金标 + 同一份 baseline 必须
  跑出**逐字节相同**的差值与 CI，报告才能复核
- **改用 secrets**：不可重现，每次跑 CI 报告漂移，破坏 "改 threshold
  后能不能复现上一版结论" 这条基础能力
- **改用 numpy.random.default_rng(seed)**：行为等价但多一个依赖，
  与 bootstrap 规模 (n_boot=1000) 不匹配
- **Mimosa**：按 `secrets.token_*` 模式匹配，是假阳性。本 commit
  在 `rng = random.Random(seed)` 上方加 13 行注释，**显式标注**
  "为什么不用 secrets"，让任何看到 Mimosa 报告的人能立刻判断这是
  by-design 不是缺陷

评估回归 58/58 ✅。

### 数字员工子系统 — 加入第六个员工（2026-10-09）

`feat(employees): add deepagent-backed researcher employee`

基于 LangChain 团队出品的 `deepagents` 库（v0.7.x，OpenAI 兼容协议）增加
"深度研究员"员工，承担长程多步任务 / 子任务委派 / 上下文管理。仍走项目现有
数字员工体系：BaseEmployeeAgent + EmployeeSpec + ActionBus + grounded_retrieve +
is_self_intro + handoff_decider 全部复用；唯一差异点是 `_run_turn` 在有 task_id
且绑定了 MCP 工具时把裸 ReAct 换成 `deepagents.create_deep_agent`。

#### 新增

- `backend/app/agents/deep_employee.py` — `DeepAgentEmployee`（子类） +
  `build_deep_agent(model, mcp_tools, system_prompt, name)` 公开工厂
- `backend/app/domain/employees_profiles/researcher.py` — `ResearcherSpec`
  （handoff_targets 是完全图：与 5 个现有员工 + 自身互通）
- `backend/app/learn/l4_advanced/l4_08_deep_agents.py` — L4.08 教学 demo

#### 守卫（白盒测试守住的不变量）

- **D-1**：deepagents 自带 fs 工具 `ls / write_file / edit_file / delete / glob / grep`
  **永不暴露**。方法：`middleware=[FilesystemMiddleware(tools=['read_file'])]`
  显式覆盖默认 middleware，只放行 `read_file`（StateBackend 内存读，无副作用）。
- **D-2**：deepagents 自带 `execute`（sandbox shell）**永不出现**。方法：
  不传任何 `SandboxBackendProtocol` 后端（默认 `StateBackend` 不实现该协议），
  `execute` 即便源码声明了也不会注册。
- **D-3**：所有外部副作用经 `ActionBus`。方法：MCP 工具经 `mcp_tools_to_langchain`
  走 ActionBus；`action_scope` 由 `BaseEmployeeAgent.__call__` 注入，
  `deepagents.invoke` 在该上下文内运行，`ContextVar` 自动传播到 MCP 工具栈。
- **D-4**：deepagents 自带 HITL（`interrupt_on`）**关闭**。方法：不传 `interrupt_on`
  （默认 `None`），与项目 supervisor 的 `langgraph.types.interrupt()` 单一 HITL
  通道不冲突。

#### 架构改动

- `backend/app/agents/employees.py` 的 `_EMPLOYEE_INSTANCES` 改为 PEP 562
  `__getattr__` 延迟填充：包含 `DeepAgentEmployee` 会形成循环引用
  （`employees.py ← _EMPLOYEE_INSTANCES ← DeepAgentEmployee ← employees.py`），
  用模块级 `__getattr__` 在第一次访问 `_EMPLOYEE_INSTANCES` 时再 import
  `DeepAgentEmployee`，既保留"上岗=在这张表里"的显式语义，又不破坏 import 图。
  ⚠️ **不要**给 `_EMPLOYEE_INSTANCES` 加 `= {}` 初始化 —— 一旦模块 `__dict__`
  里有这个键（哪怕是空 dict），PEP 562 `__getattr__` 就不触发，永远是空 dict。
- `backend/requirements.txt` 加 `deepagents>=0.7,<1`（与 `langchain>=1.4,<2` +
  `langgraph>=1.2,<2` 对齐）。

#### 测试

- `backend/tests/agents/test_deep_employee.py`（10 条）：
  D-1/D-2/D-3/D-4 不变量真实构造路径验证 + `_run_turn` 分流 + 边界降级
- `backend/tests/learn_l4/test_l4_08_deep_agents.py`（8 条）：L4.08 demo seam
- `backend/tests/domain/test_employee_roster.py` + `tests/tasks/test_approval_api.py`：
  `EXPECTED_EMPLOYEES` 由 5 → 6（`researcher`）
- 全量：`pytest tests/ tests/learn_l4/` — 2041 通过 / 5 跳过 / 0 失败

### E2E 端到端测试体系（2026-10-05）

回答「**全绿的测试 ≠ 链路是通的**」（2026-10-01 实施验证报告的核心结论）：
`backend/tests/` 全是进程内 TestClient + stub 置换，本迭代新建 `backend/tests_e2e/`
—— **真实 uvicorn 子进程（随机端口）+ 真实 HTTP**，lifespan / 路由注册顺序 /
SSE 真流式 / 状态机 / ActionBus / MCP stdio 全链在环，37 条用例 5 分钟跑完。

#### 新增
- **`backend/tests_e2e/`**（独立于主套件，不继承 tests/ 的 stub 与模块重置；
  bare pytest 不收集）：session 级 server fixture（隔离 SQLite/UPLOAD/
  checkpoint/BM25、关 WeKnora/调度器/模型预热、凭据会话期生成不落源码、
  teardown 杀进程树）+ 6 个链路文件：
  - 健康降级 / 认证 / RBAC（组件异常 ⟹ 整体 degraded；editor 能发起不能批）
  - 员工名册（finance 的 `duties` 必须说财务的话 —— 2026-10-03 身份漂移回归；
    capabilities ≠ duties；忙闲随任务推导翻转）
  - 任务生命周期（事件审计逐条对照状态机转移表；终态 run 幂等 skipped）
  - 审批闭环（llm）：EXTERNAL→审批单自动创建→自审批 403 不消耗→批准重放
    DONE 回写 `approved_by`→拒绝 CANCELLED
  - SSE 真流式（llm）：done 回显 conversation_id；员工闲聊下发 employee 事件
  - 队列巡检（llm）：webhook event_id 去重且同一任务；载荷冲突显式报出；
    scan 排空→终态→队列 release
- **marker**：`e2e`（本目录自动加）/ `llm`（无真实 key 自动 skip，
  `sk-test-dummy` 等占位 key 识别为无 key）—— pyproject 已登记
- **Makefile**：`test-e2e` / `test-e2e-fast` / `test-safe`（README 的 PowerShell
  分批方案固化为 target，规避 Windows 全量内存崩溃）
- **CI**：新增 `test-e2e` job（ubuntu，`-m "e2e and not llm"`，故意不注入 LLM key）
- **`docs/e2e-testing.md`**：架构 / env 注入表 / marker 约定 / 新增用例手册 /
  后续迭代路线（fake LLM stub、Playwright、Milvus 在环全真链路）

#### 修复
- ⭐ **`POST /api/chat` 缺 conversation_id 时 done 事件回显 None**（生产代码，
  E2E 首轮发现）：ChatRequest 注释承诺"后端自动生成"，实现却透传 None ——
  message_id 变 `msg_None_...`、落库消息引用空会话。已修：兜底生成
  `conv_<hex>`；前端传 id 的行为一字不变。回归用例
  `test_missing_conversation_id_is_generated_not_none`
- **`.pytest_tmp` 清账**：31 个曾误提交文件的删除态已暂存，git status 不再挂 D

#### 已知记录
- **多待批单是合法形态**：LLM 工具循环每步独立 step_index = 独立幂等键，
  同一目标可产生多个 PENDING_APPROVAL；`finalize_task` 如实等待全部定案。
  审批测试/审批中心 UI 都要按"批完所有待批单"建模
- ~~**AGENTS.md 排查线索与代码矛盾待核实**~~ ✅ **2026-10-10 已定案**，见下方新条目
- **LLM 配额耗尽自动 skip**：llm 用例在 429/用量上限时 skip（任务 FAILED 带
  限流特征 / SSE error + 服务端日志 429），配额恢复后恢复真跑

### E2E 第二轮迭代：假 LLM 档 + 名册断言根治（2026-10-10）

#### 新增
- ⭐ **假 LLM（`--offline-llm`）**：`backend/scripts/dev/fake_llm_server.py`
  提供 OpenAI 兼容端点（普通 / `stream=true` SSE 分片 / `tool_calls`），
  由 pytest 起线程、被测子进程经 `LLM_BASE_URL` **跨进程**连过来。
  同一批用例、**同一套断言**因此可离线确定性跑完 —— 此前 CI 无 key，
  整档 skip，"approve 之后到底有没有东西恢复执行"这条最要命的接缝
  长期无人看守。新增 `make test-e2e-offline`
- **`scripts/dev/probe_sse_order.py`**：起真实进程打真实 HTTP，钉死
  SSE 事件顺序（见下）
- **`scripts/dev/probe_fake_llm.py`**：用项目自己的 `get_llm` 打假 LLM 三种形态
- **`scripts/dev/probe_employee_tool_loop.py`**：把"任务直接 DONE"
  拆成 5 段打印，一次定位断点（名册绑定 / 扩展表 / 动作行 / 假 LLM 收到什么 / 日志）
- **守卫 `tests/test_fake_llm_scripts.py`（4 条）**：脚本工具名必须是**模型可见**的名字

#### 修复
- ⭐ **名册断言写死 5 员工，第 6 个 `researcher` 上线即红**：产品是对的、测试过期。
  改成**基线子集 + 全员形态守卫**（id 唯一、`node` 符合 `{id}_employee` 规则）；
  精确集合交由进程内 `tests/domain/test_employee_roster.py` 对注册表承担。
  **新增员工不再需要改 E2E 测试**
- ⭐ **AGENTS.md 的 `step`/`role` 顺序线索是反的**：文档称"role 在 step 前 = 旧代码"，
  而真实进程实测为 `thinking_start → reasoning → role → step → …`，即**当前实现
  role 在前**。该线索是判断"用户连的是不是新进程"用的，反了会主动误导排查。
  已改为权威判据 `Get-NetTCPConnection -LocalPort 18000` 看 PID + StartTime，
  并把结论固化成**语义断言**（role 必须先于 token、先于首个 step）而非钉死序号
- **`mcp_servers/_workspace.py:58`** docstring 未转义反斜杠（`/ \ 开头`）导致
  `SyntaxWarning: invalid escape sequence '\ '`

#### 关键教训（静默回落比报错更贵）
- 假 LLM 脚本里的工具名写错/漏命名空间前缀，**不报错**，只是永远不命中 →
  回落纯文本 → 员工不调任何动作 → 没人卡审批 → 任务直接 DONE →
  用例报出"**风险闸失效**"这种完全指错方向的结论。真实名字是
  `mcp_{ext.id}_{tool}`（`mcp_client.py:550` + `employees.py:107`），
  连踩两次（先 `finance_submit_expense`，再裸名）才定位到。
  守卫因此按**与生产同一套前缀规则**展开可见名，而不是比对源码函数名
- ⭐ **错误的测试基础设施能把健康的产品报成有致命缺陷**：上述 4 条审批
  闭环红了三轮，看着像"风险闸 / 状态机 / 恢复驱动全断了"，实际全不是。
  定位靠的是新写的 `probe_employee_tool_loop.py`（把"任务直接 DONE"拆成
  5 段打印：名册绑定 / 扩展表 / 动作行 / 假 LLM 收到什么 / 服务端日志），
  **不是**读产品代码 —— 因为产品代码本来就是对的
- **无状态假 LLM 会让工具循环打满上限**：每步都回同一个 `tool_call` →
  `MAX_TOOL_STEPS=8` 用尽 → 任务 FAILED。真实 LLM 是"看到工具结果就总结
  收尾"，假 LLM 必须照抄
- **判定"工具被调过"要看 `tool_call_id`，不能看 `ToolMessage.name`**：
  生产构造的是 `ToolMessage(content=..., tool_call_id=...)`（employees.py:506），
  **没有 name 字段**，序列化后为 null。守卫测试刻意用生产真实形状的消息做
  输入，避免绿在假形状上
- ⚠️ **被依赖的 fixture 绝不能 `skip`**：`fake_llm` 只在 `--offline-llm` 下
  才起服务，不开时若 `pytest.skip`，skip 会沿依赖链把 `e2e_server` 一起
  废掉 —— **真实 LLM 档全部用例静默变成 skipped**（实测 5/5 skipped，
  而 `.env` 里明明有真 key）。这类失败没有任何报错，只有一份"全绿"的空报告
- `pytest_addoption` 阶段手上只有 `Parser`（没有 `getoption`），选项值要在
  `pytest_configure` 读；同理"配置相关的量"不要做成模块常量 —— 会在
  参数解析前被求值，于是永远等于默认值，`if mode == "fake"` 成了死分支

#### 验证
- `test_e2e_employees.py`：**9/9 全绿**（新增 id 唯一性 + node 命名规则守卫）
- `test_e2e_approval_loop.py --offline-llm`：**4/4 全绿**（116s）
- `test_e2e_chat_sse.py` 真 LLM 档：**5/5 全绿**（104s，含新加的 role/step 顺序断言）
- `tests/test_fake_llm_scripts.py`：**5/5 全绿**
- ⭐ **全量离线档 `make test-e2e-offline`（即 CI 现在跑的）：39/39 全绿（272s）** —— 此前 CI 只有 23 条，审批闭环 / SSE 真流式 / 队列巡检三条最关键链路是长期 skip 的

### shell_server 白名单诚实性修复（2026-10-10）

回归 `tests/actions/` 时发现 3 条 shell 用例稳定红，报"命令 'ls' 不在 PATH 中"。
逐层排查后确认**这不是测试写错，是产品缺陷**：

- **白名单承诺了做不到的能力**：Windows 侧的 `dir` / `type` / `cd` 是
  **cmd.exe 内建命令，没有对应 exe**，而实现是 `subprocess.run([cmd, *args])`
  （`shell=False`）—— 于是它们 100% 抛 `FileNotFoundError`，被 catch 成
  "不在 PATH 中"。症状极具误导性：白名单明明写着 `dir`，看到"不在 PATH"
  的人会去查 PATH 传递，而真正原因是**这个能力从一开始就不存在**。
  **白名单是安全边界，边界承诺做不到的能力比不做更糟。** 已移除这三个，
  只保留真 exe（`findstr` / `where`），并加守卫
  `test_windows_whitelist_has_no_shell_builtins`（用 `shutil.which` 验真 exe）。
- **测试按平台选等价命令**（`_cmd_list_dir` / `_cmd_read_file`）：
  Windows 用 `where a.txt b.txt` 验 cwd 钉死（打印绝对路径直接证明
  cwd 是 workspace），用 `findstr hello a.txt` 验读文件。
  ⚠️ 没有 skip —— skip 会让 Windows 上整条 DESTRUCTIVE 审批闭环失去覆盖。
- **"元字符不展开"那条按平台重写**：POSIX 用 `echo $HOME`；Windows 用
  `findstr '*.txt' a.txt` 并断言 stdout **不含**文件内容（若 shell 展开
  glob 就会去读真文件）。两个平台共同的核心断言是 `a.txt` 未被删。
- **顺带抓到一个自欺用例**：`test_bash_timeout` 写死 `ss.bash("echo", [])`，
  在 Windows 上会在到达 timeout 分支**之前**就因命令不存在而返回，
  于是这条用例实际验的是"echo 不存在"，超时处理路径一条都没跑到。

**验证**：`tests/actions/` + `test_fake_llm_scripts.py` **118/118 全绿**。

### 路线图 #5 探查结论（2026-10-10）：机制成立但不是主因

`scripts/dev/probe_model_reload.py` 证实 conftest 的 `_reset_app_modules` 会让
`embedding_client` 的模块级 `lru_cache` 单例**每测试失效**（5 轮 5 次加载）。
但第二个探针实测：131 条用例跑完 **真 transformer 加载次数 = 0**（全程 mock）。

**所以没有据此改产品代码** —— 那会是一次基于错误前提的"优化"。
该机制只对将来任何真调 `embed_texts` 的用例是地雷；Windows 全量崩溃的真因
仍未定位。

### 浏览器级回归落地：Playwright（2026-10-10）

路线图 #3。新增 `frontend/e2e/`（Playwright），**补上"渲染后才可见"的那一层**：
后端 `tests_e2e/` 验 API 与 SSE 却是**不过浏览器**的，vitest 验纯函数，
而 AGENTS.md §D 的身份漂移事故恰恰发生在中间那段 —— API 绿、纯函数绿，
用户照样看到错的那段文字。

**新增**
- `frontend/e2e/globalSetup.ts`：起隔离的真实 uvicorn 子进程 + 假 LLM + 会话期凭据
  （纪律与 `backend/tests_e2e` 完全一致：临时库、**绝不连 18000**）
- `frontend/e2e/fake_llm_bridge.py`：让 Node 拉起 Python 假 LLM 并读回端口。
  复用 backend 那份 `FakeLLMServer`，不重复实现
- `frontend/e2e/identity.spec.ts`（6 条）：名册首屏 / **财务专员空态说财务的话**
  / 不同员工空态互不相同 / 对话后受理条显示该员工 / 登录成功 / 错误凭据不被吞
- `make test-browser-e2e` / `make test-browser-e2e-headed`
- CI 新增 `test-browser-e2e` job（独立于 test-frontend：这条链路需要 Node + Python 两栈）

**产品改动（为可观测性，不改行为）**
- `ChatWindow.tsx`：空态欢迎语与推荐词容器补 `data-testid` —— 此前这两处
  在渲染后**没有任何稳定锚点**，浏览器级回归无法断言
- `vite.config.ts`：`/api` 代理目标改为可被 `VITE_E2E_BACKEND` 覆盖
  （默认仍是 `18000`，本地开发行为一字不变）

**踩坑：报错全都指错方向**
1. **`getByRole('button', {name:'登录'})` 永远等不到** —— antd 给**双汉字**按钮
   插入空格，可访问名实际是 `"登 录"`。报错是 60s 超时，完全看不出只差一个空格
2. **`data-testid='employee-activity-bar'` 不存在** —— 真名 `employee-activity`。
   **凭印象写 testid** 的代价是超时而不是明确报错
3. **断言了条件渲染的东西** —— 受理条"没有员工/动作/审批时返回 null"，
   且 `activeEmployee` 要 SSE 事件才设置；改成发一条消息后再断言
4. **vite 只监听 localhost(IPv6 ::1)**，Playwright 健康检查打 127.0.0.1
   永远连不上 → 报 "Timed out waiting 120000ms from config.webServer"，
   而 vite 早已 `ready in 865ms`
5. **JWT secret 用 `Math.random()` 只有 26 字节**，后端 lifespan 要求 ≥32
   直接 fail-fast；症状是"E2E 后端 180s 未就绪"，真因在**测试脚手架**里

**验证**
- `npx playwright test`：**6/6 全绿（35.7s）**
- `npx vitest run`：**281/281 全绿**（无回归）
- `npx tsc --noEmit`：通过

### ⭐ 全真链路档 + Milvus flush 缺陷（2026-10-10）

路线图最后一项。新增 `backend/tests_e2e/test_e2e_fullstack.py`（marker=`fullstack`），
补上 `tests_e2e` **刻意不覆盖**的那一层：那一套的前提是"没有外部依赖"
（关 WeKnora、跳模型预热、health 报 degraded），所以 Milvus/Neo4j 真在环时
"上传→摄取→检索→sources"是否通，一个断言都抓不到。

**⭐ 抓到真实产品缺陷（E2E 的价值证明）**

摄取一路 `status=ok`、`chunk_count=3`、日志一切正常，**但检索永远召不回**。
定位链条：

1. E2E 报"无 sources"（描述太笼统）
2. **直接问 Milvus：`documents` row_count = 0** ← 决定性证据
3. 探针单跑写入：`add_documents` 返回 `None`、不抛错、数据仍 0
4. **对照实验定案**（`scripts/dev/probe_milvus_flush.py`）：同一个 insert，
   补 `flush()` 的集合 `row_count=1`，不补的恒为 **0**

根因：Milvus 的 `insert()` 是**异步持久化**，推进可见性要 `flush()`，
而 insert **本身不抛错** —— 于是摄取"成功"但数据不可见。
**这是最贵的一类静默失败：每一层自检都绿，断的只有跨组件可见性。**

修复（`chroma_store.py::add_documents`）：insert 后补 `flush()`，
flush 失败**抛出去**（静默吞掉就等于回到原症状）。

守卫：`backend/tests/test_milvus_flush_guard.py`（3 条，进程内、CI 无需 Docker）。
已做**变异验证**——移除 flush 块后 3/3 变红，还原后全绿，确认不是假绿守卫。

**顺带修的两个测试自身缺陷**
- 探针端口写死 `7687`，而本项目 Neo4j 映射在 **27687**（Windows 动态端口
  范围 1024-14999 会锁住 7687，见 docker-compose 注释）。症状是"容器明明
  healthy 却报缺依赖"——看起来像环境坏了，实为查错端口
- 摄取超时按**本机实测能力**给（CPU 上 bge-m3 >4 分钟，给 600s）。
  本档位只跑本机不进 CI，放宽不影响流水线。**别为了"优化测试时长"调小它**，
  那是把环境限制当成产品性能问题

**第三轮：假 LLM 缺 `IntentResult` 剧本 → 链路短路**

修完 flush 后摄取已通（`status=ok chunks=1`），但对话仍无 `sources`。断言里
加 `steps` 打印后一目了然：

```
steps: ['intent_recognition', 'general_conversation', 'safety_compliance', 'answer_fusion']
```

—— **压根没有检索节点**。假 LLM 缺 `IntentResult` 剧本 → intent 分类拿不到
结果 → 一律落闲聊节点短路。症状极像"检索链路坏了"。

已给假 LLM 补上结构化输出剧本（字段按 `app/agents/intent.py::IntentResult`
**真模型**对齐，不是猜的），并加守卫
`test_intent_script_matches_pydantic_schema`：字段齐全 + intent 值在
profile 闭集内（少字段会被 pydantic 拒掉、越界被 `_normalize_intent`
拒掉，**两者都是静默回落**）。

**本机硬限制（如实记录，不硬扛）**：在环档用真模型时两条路都不通——
关预热则首次 embed 落在请求路径（CPU 推理 >4 分钟）；开预热则
`warmup_models()` 依次加载 embed+reranker（~4.5GB）**直接把后端进程打死**
（`Server disconnected`）。日志证明崩溃点在 insert+flush **之后**，
说明摄取早已完成，是预热打死了已经可用的服务。最终取舍：不开预热，
只验「摄取→向量→检索→召回」主线，**不验精排**，并写进文档。

**验证**
- ⭐ **在环档 `make test-e2e-full`：3/3 全绿（76s）** —— 真 Milvus + 真 Neo4j
  在环，`documents` 集合确实写入了 chunk（row_count=4），sources 召回成立
- `tests/test_fake_llm_scripts.py`：**6/6**
- `tests/test_milvus_flush_guard.py`：**3/3**，并做过变异验证

### 安全修复：清零 Mimosa 高危发现（2026-10-05）

提交门禁（Mimosa L3）在 commit 前拦下 19 个高危，全部修复后归零
（`mimosa scan` 复核）。修复原则：满足"参数化/字面量"形状的同时**不改变语义**，
全部由既有测试（354+69 条）与 E2E 回归验证。

#### 修复（生产代码）
- **`app/tasks/repo.py`**：`ensure_schema` 的 `execute(<循环变量>)` 改为
  `executescript(_SCHEMA_SQL)`（与 auth/user_repo.py 同款形状）；`_ensure_column`
  的 f-string PRAGMA/ALTER 改为 `pragma_table_info(?)` 绑定参数 + 字面量 DDL
- **`app/ingestion/ingest.py`** / **`migrate_permissions.py`**：f-string
  `ALTER TABLE ... ADD COLUMN {col} {typedef}` 循环改为
  `PRAGMA table_info` 判存在 + 逐条字面量 DDL（幂等不变）
- **`app/api/conversation.py`**：会话列表的 f-string 拼 WHERE 改为单条字面量
  SQL `WHERE (? = 1 OR c.user_id = ?)`（admin 传 1 放行全库，普通用户传 0
  落到 user_id 过滤，语义逐位一致）
- **`app/retrieval/bm25.py`** ⚠️ **持久化格式变更**：pickle → JSON（只存
  `{format:2, ids, texts}`，载入时经 `build()` 确定性重建 BM25 对象）。
  顺带消灭"空 pickle 也能 load 成功"的故障模式（AGENTS.md §14.2 同源）。
  路径加白名单校验（配置目录 / 系统临时目录）。
  **⚠️ 旧 pickle 索引不可读 → 需要跑一次 `./start.sh seed` 重建 BM25 索引**
  （未重建时关键词路会以响亮报错降级，错误码/工单号召回为空）
- **`app/utils/decision_client.py`** / **`app/evaluation/judgment_bench.py`**：
  fixture 存档与基准报告落盘改用 `Path.write_text/read_text`（不经过
  `open(变量)` 形状）
- **测试假凭据形状整改**（4 个文件 9 处）：`sk-deepseek-only` /
  `alice-pw-123` / `test-key` / `secret-key` / `sk-test-12345` 等夹具值改为
  运行期拼装或变量传递 —— 语义不变，源码不再有凭据形状
- **遗留 1 条 low（不阻断）**：`judgment_bench.py` 的 `random.Random(seed)`
  —— 固定 seed 是 AGENTS.md §20 的可复现性要求，属刻意设计

### 知识库导入测试用 mock 文档（2026-10-03）

新增 8 份**贴近生产**的知识库文档，覆盖导入管线全部四种解析路径（PDF / DOCX /
Markdown / TXT）与五个业务域（IT / 财务 / 人力 / 安全）。生成器为
`backend/scripts/gen_mock_docs.py`，内容改脚本里的数据声明，不改生成物。

#### 新增
- **`backend/data/mock/docs/`** 8 份文档 + `README.md` 索引。文档编号 / 版本 /
  密级 / 归口部门 / 生效日期 / 修订记录表齐全；系统名与错误码**对齐既有种子数据**
  （`systems.json` / `error_codes.json`），避免导入成功但图谱多出孤立节点
- **生成器自带两轮自检**：结构校验（blocks 形状 / 表格列数，不合法直接中止不产出
  半成品）+ **生产链回读**（用 `parse_document` + `chunk_text` 逐个读回，断言标题与
  文档编号原样抽回、切出 ≥2 块）。不是自证：走的是生产解析器
- **`tests/test_mock_docs_ingest.py`**（15 条）：用**真实文件字节**驱动
  parse → chunk → 落库，只替 Milvus / Neo4j 两个外部服务
- **`tests/test_document_parser.py`**（6 条）：解析器四条路径 + DOCX 顺序守卫

#### 修复
- ⭐ **`parse_docx` 表格与正文分家**（生产代码）：此前 `doc.paragraphs` 与
  `doc.tables` 是两条独立遍历，产出「通篇正文 + 文末所有表格」。真实文档的结构
  恰恰相反——表格夹在正文里解释它（如「2 响应时效承诺」下那张 SLA 表，讲的是
  "时效从什么时候起算"）。顺序一乱，切块后二者落进不同 chunk，症状是
  **"答得出规则、答不出规则那张表"**。改用 `iter_inner_content()` 按文档序遍历
- **PDF 里的表格曾被折行切碎**：拼成 `a | b | c` 再按行宽折行，分隔符被切开，
  抽出 "错: 含 / 误: 义"。改为「字段: 值」逐行展开——无排版库时的可检索正解
- **生成器表格写法的静默失败**：blocks 里直接放"行行 list"（扁平）而不是包一层时，
  Markdown/TXT 渲染器判定条件不满足 → **整张表被无声跳过**，文件照常生成、
  自检全绿（自检只查标题锚点查不到"少了一张表"），只有 PDF 路径会炸出乱码。
  已加**前置结构校验**，不通过直接中止
- ⭐ **PDF 排版重做**（原先是"能抽出来就行"的裸排版，实际打开很乱）：
  - 标题下的 `====` 规则线与首行元数据**叠在同一行**（`gap()` 是个空壳占位）
  - 表格退化成「字段: / 值」两行 × 每行 4 次，一屏读不完
  - 无页眉、无页码、无页边界，标题层级只靠字号差
  - 改为**真排版引擎**：多页独立内容流 + 回填页眉页脚（第 i 页 / 共 M 页）、
    按各列最长内容分配列宽的**真表格**（表头底色、行分隔线、**跨页重复表头**）、
    二级标题用「深蓝 + 左侧色条 + 细线」建立层级、列表项缩进、灰阶 + 单色强调
  - 页面流加 zlib 压缩（13.3KB → 3.9KB）
- ⭐ **ASCII 词被折行切断**（`ERR-AUTH1001` → `ERR-AUTH1` / `001`）：
  抽出来是两段碎片，**检索侧永远匹配不到完整错误码**。折行改为把连续 ASCII
  段当作不可分割的原子；列宽分配器同时保证每列放得下该列最长的不可断 token
- **守卫测试** `tests/test_mock_docs_pdf_layout.py`（18 条）：用内容流里的坐标
  断言版面，而不是"打开看看"—— 不重叠 / 不溢出 / 错误码完整 / 页码页眉 /
  跨页表头重复 / ASCII 估宽系数不得偏小

---

### 修复：虚拟员工角色身份（2026-10-03）

**症状**：在员工名册点开「财务专员」，问"你能干什么"，收回的是
"我是企业内部知识库助手，主要帮你处理：1. 查系统文档 2. 故障排查 3. 提交工单…"——
名册卡上却写着「报销/发票/结算/预算口径」。五个员工的自述彼此雷同。

**两层病因**（缺一不可，只修一层症状会复现）：

1. **身份在路由层丢失**。`EmployeeWorkspace` 里的 `<ChatWindow/>` 过去**没有任何 props**，
   `ChatRequest` 也没有 `employee_id` 字段。员工工作台的普通闲聊**没有 task_id**，
   `route_after_intent` 的 `if state.get("task_id")` 判不中，整轮退回通用 supervisor。
2. **身份本身是第二份真相源**。5 个员工类各写一段 `system_prompt = "..."` 硬编码，
   写完与 `domain/employees.py` 注册表彻底脱节——改了名册文案，员工还自称旧的。

#### 新增
- **`EmployeeSpec.duties`**（岗位职责清单）：注册表新字段，5 份 profile 逐条声明
  （财务/HR/销售/运营/IT 各 5 条）。`_spec_from_declared` 同步读取
  - ⚠️ 命名为 `duties` 而非 `capabilities`：`GET /api/employees` 的
    `capabilities` 已被 extensions 派生的「绑了哪些 MCP server」占用，
    那里的 docstring 专门警告过"绝不要把员工职责塞进 capabilities"。
    同名不同义放在相邻代码里，下一个人一定会搞混
- **`app/agents/employee_prompt.py`**：`build_system_prompt` / `render_self_intro` /
  `is_self_intro` 三个纯函数。身份文本由 `EmployeeSpec` **组合生成**，
  消灭"员工类里硬编码 prompt"这份副本
- **`frontend/src/components/chatEmptyState.ts`**：`resolveEmptyState` 纯函数 +
  `tests/chatEmptyState.test.ts`（8 条）
- **`ChatRequest.employee_id`** → `create_initial_state(employee_id=)` →
  `AgentState.current_employee` → `employee_dispatch`。前端
  `EmployeeWorkspace` 发送时带上
- **岗位语料**：`data/mock/faqs.json` 补 22 条（财务 7 / 人力 5 / 销售 5 / 运营 5），
  94 → 116 条。⚠️ 检索索引只吃 `faqs.json`，`policies.json` 只进 Neo4j 不参与召回
- **守卫测试** `backend/tests/agents/test_employee_prompt.py`（43 条）、
  `frontend/tests/employeeIdentityPropagation.test.ts`（9 条）

#### 修复
- **`route_after_intent`**：`task_id` 与 `current_employee` 是**两个独立判据**（`or` 关系）。
  "这是不是一个任务"与"这是谁"是两件事，只留前者会让员工工作台的闲聊永远认不出自己
- **`BaseEmployeeAgent.system_prompt` 改为 property**（子类类属性会遮蔽它）；
  工具循环与单趟作答走**同一个**生成器，此前是手工字符串拼接，两条路径的身份会各自漂移
- **员工事件补发 `role` 事件**：员工分支不经过 `intent_recognition`，那是唯一发 role 的路径，
  于是链路带一直显示"小助手"
- ⭐ **员工工作台空态改用岗位职责**：此前渲染的是 DomainProfile 的 IT 域文案 ——
  打开「财务专员」看到"知识查询 · 业务流程 · 故障排查"，
  推荐词是「支付网关有哪些核心功能?」。与主症状同形：通用人设盖住岗位身份。
  `duties` 为空时**留空数组**而非回落领域推荐词
- **`_answer` 降级文案**：`[finance] 未在知识库中检索到…` → 第一人称、说明下一步；
  异常不再把 `type(exc).__name__` 拼进用户可见文本；模型返回空内容时不再原样交出空串
- **自述判定收紧**：要**同时**满足能力词与「你/您」自指且长度 ≤40。
  只匹配能力词会把「报销系统支持哪些功能」也判成自述——技术问题被答成自我介绍，
  用户完全看不出发生了什么。宁可漏判不可误判
- **`seed_data.py`：BM25 不再被 Milvus 绑架**。两路写在同一个 try 里，容器一停
  关键词路跟着一起不建，检索从"降级"直接掉成"全灭"，外层只打印一句
  "retrieval 导入失败"看不出是哪一路废的。向量路现已单独 try
- **`.gitignore` 不再整目录忽略 `backend/data/`**：那一刀把**手写源码**
  （`seed_data.py` + `mock/*.json`，合计 ~70KB）和**运行时产物**
  （`chroma_db/` / `bm25_index.pkl` / `eval_reports/`）一起扔了。
  后果是全新 clone **没有种子数据也没有 seed 脚本**，`./start.sh seed` 跑不起来 ——
  而本地因为文件一直躺在那儿，完全看不出问题。已改为按产物逐项忽略，
  并把 8 个源文件纳入版本库（**已 `git add`，未提交**）。
  本地能跑 ≠ 别人能跑，这是"成功掩盖失败"的又一种形态
- **`api/profile.ts` 双重 `/api` 前缀**：`request('/api/profile')` 被 `BASE_URL='/api'`
  拼成 `/api/api/profile` → 404。空态欢迎语与推荐词静默取不到，而该文件顶部的
  "取不到就是不显示(D6)" 注释让这个 404 看起来像是设计如此
- **`_latin_gap` 排版**：「我是IT 服务台」补空格（自查测试发现该函数在整句上扫，
  被开头的「我是」直接 break，空格永远补不上）

---

### 前端重构：Linear 设计语言 + 虚拟员工为一等对象（2026-10-02）

本节记录一次覆盖全部前端视图的重构，以及配套的后端契约扩展。

#### 新增
- **员工名册卡阵** `frontend/src/components/EmployeesRoster.tsx`：**首屏**。
  卡片含手绘 SVG 头像、忙闲状态灯、能力标签（server 名 + 风险档）、转交目标、任务统计
- **员工工作台** `EmployeeWorkspace.tsx`：对话 / 任务 / 动作账本三 tab；
  以 `activeEmployeeId` 定位，员工成为一级路由对象
- **员工动态条** `EmployeeActivityBar.tsx`：对话流内展示受理人、正在调用的工具、
  动作流水、**等审批横幅**（`role="alert"`，全站 4 个允许辉光的位置之一）
- **员工头像** `EmployeeAvatar.tsx` + `assets/employees/index.tsx`：5 张手绘同构 SVG
  （共用八边形外框，单色 `currentColor` 描边，随主题变色）；未登记的 `employee_id`
  走 **FNV-1a 确定性 identicon** 兜底，新增员工无需等美术产出
- **视图注册表** `frontend/src/views.ts`：`View` 联合与侧栏分区的**唯一真相源**。
  此前 `View` 在 LeftNav / navigation / TopBar 各声明一份，加视图要改三处且漏改不报错
- **SSE 事件契约扩展**（`app/api/chat.py`）：
  - `employee` / `task` —— 此前前端消费但**后端零生产者**，整条管道是断头路
  - `action` / `tool_call` —— 动作流水；`READ` 只发指示器，不带 args，
    `WRITE`/`EXTERNAL`/`DESTRUCTIVE` 发完整载荷
  - `approval_required` —— 含 `approval_id` 与 `expires_at`
  - **所有 13 种事件统一回传 `task_id`**（此前前端无法把对话与任务对上）
- **ActionBus 事件 sink** `app/actions/bus.py`：`contextvars` 承载的可选观察者，
  供流式桥接把总线事件翻译成 SSE。契约三条：默认 None 行为不变；sink 抛异常
  绝不影响动作结局；只在**新写入**行时通知（重放不重复发）
- **员工忙闲推导**：`busy = 存在非终态任务`，`repo.employee_active_count` /
  `employee_task_stats` 唯一定义判据，名册与对话流共用

#### 变更
- **暗色单主题**：`tokens.css` 改为唯一真相源，删除 light/dark 双层实现与两张
  不对称的组件表（light 9 组 / dark 16 组）
- **强调色** 冷蓝 `#4C82D6`，刻意避开 Tailwind `blue-500`（旧值 `#3B82F6`）；
  删除蓝→靛 `--brand-gradient`（AI 生成界面特征）
- **锐利预算只花在结构层**：圆角上限 8px→4px、发丝边 `rgba(255,255,255,.10)`、
  全局 2% 微噪点；**表面一律哑光零辉光**，辉光仅作状态编码
- **图谱/图表色改读 token**：`cssToken()` 运行时取值（canvas 的 `fillStyle`
  不解析 CSS var），消除 42 处硬编码色
- **`stores/chat.ts` 的 `XStream` 改惰性 import** —— 顶层 import 会把整条 antd
  模块链拖进测试环境，使 store 无法被直接 import；这也是"只能测 reducer
  而测不到 store 与组件"的根因
- **员工字段**：`EmployeeSpec` 增 `avatar` / `description`；
  `GET /api/employees` 增 `capabilities`（含名称与风险档）/ `status` / `stats`，
  并改为按 `employee_id` 稳定排序

#### 修复
- **审批单的 `approval_id` / `expires_at` 从未下发**：`bus._record` 丢弃了
  `repo.create_approval()` 的返回值，导致前端既跳不到具体审批单，
  也不知道"这道审批会过期"
- **`_stream_error` 缺 `task_id`**：入参校验失败时该事件不带任务标识
- **三处 `error` 事件漏 `task_id`**：多行 dict 形式未被批量替换覆盖
- **`_STREAMING_NODES` 导入期冻结**：若 import 期员工注册表不可用，
  员工回答在整个进程生命周期静默退回非流式，只留一条 warning 不自愈。
  改为惰性求值 + 失败不缓存 + `_reset_streaming_nodes_cache()` 测试缝
- **降级方向与失败方向不匹配**：名册统计查询抛异常时降级为"全员空闲"——
  界面完全看不出坏了。现补 warning 断言
- **禁值扫描形同虚设**：`test_gate_is_not_frozen_at_import` 扫源码找
  `_STREAMING_NODES =`，而真实变量名是 `_STREAMING_CACHE`，正则永远匹配不到
- **`test_ssrf_security` 覆盖面**：`weknora_client._assert_safe_base_url` 是一行
  包装且无调用方（真调用是内联的 `_validate_url`），已删除；SSRF 防护由
  `test_ssrf_security.py` 直接守 `_validate_url` 本身，未受影响

#### 测试
- 后端 1871 → **1927 passed**；前端 148 → **235 passed**
- 新增 `tests/test_sse_employee_events.py`（SSE 生产者）、`tests/actions/test_action_sink.py`
  （sink 契约）、`tests/test_employees_roster_fields.py`（名册字段贯通）
- 新增前端 `employeeActivityBar.test.tsx`（**事件 → store → 界面** 完整通路）、
  `darkOnlyTokens` / `tokenContrast` / `employeeAvatar` / `viewsRegistry` /
  `navigationEmployee` / `chatStoreEmployeeEvents`
- 补计划 §6.2 要求的 traceRail 断言改写：3 条绑类名的断言改为
  `data-testid` / `data-state` 语义绑定
- 删除 4 条守护**已删代码**的过期测试（`get_llm_streaming` / 12 字符假流式）
- `tests/test_backend_port_alignment.py` 补数据目录隔离：此前它每次运行都会
  在 `backend/MagicMock/settings.MODELS_DIR/` 下长出一棵空目录树

#### 清理
- 死代码：`now_naive` / `clear_llm_cache` / `reset_employees_cache` /
  `_assert_safe_base_url` / `GraphView.ALL_LABELS` / `LABEL_COLORS_DARK` /
  `weknora.getWeknoraStatus` / `weknora.listKnowledgeBases`
- 重复定义合并：`statusTone` 与 `cssToken` 各自曾有两份实现
- 仓库卫生：`backend/.mimosa/`（外部工具运行时会话状态，9 个文件被误提交）
  已取消跟踪并加入 `.gitignore`；`backend/MagicMock/` 加入 `.gitignore`

#### 文档
- `README.md` 重写：补数字员工执行层章节、修正端口（3000 / 18000）与测试数
- `AGENTS.md`：向量库 ChromaDB → Milvus（原文自相矛盾：技术栈表说 ChromaDB，
  约定 #10.1 说 Milvus）；前端 IA 改为 views.ts 注册表；节点数 11 → 18
- `docs/interview/README.md` 的 30 秒自述原本是纯 chatbot 叙事，
  完全没提数字员工——而那已是产品主语，已重写
- `docs/interview/05_agent_product_frontend.md` §5 描述的旧 token 体系
  （Zinc + 电光蓝 / light+dark 双层 / 蓝紫渐变）已与实现相反，重写
- `docs/README.md` 移除指向不存在目录 `docs/architecture/` 的引用，
  补齐 interview / L5 / task-action-spec 条目
- 全仓文档统一：测试数、L1-L4 → L1-L5、Infinity → Milvus、CORS 5173 → 3000

### 数字员工实施验证与补全（2026-10-01 ~ 10-02）

#### 新增
- **任务运行器** `app/tasks/runner.py`：`execute_task` 驱动 PENDING→…→DONE/WAITING_APPROVAL
  （规划=单步计划；`thread_id=task_id`；图执行经 `get_graph_async`）；
  `POST /api/tasks/{id}/run` 手动驱动
- **审批恢复驱动** `app/actions/resume.py`：审批定案后重放已批动作（claim 仲裁 +
  `approved_by` 回写动作行）、拒绝落账 REJECTED、任务收敛 DONE/FAILED/CANCELLED
- **常驻调度器**（`TASK_SCHEDULER_ENABLED`，默认关）：lifespan 内 asyncio 循环，
  每轮 = 到期入队 + 排空执行 + 过期审批清扫；关闭时等价能力为外部 cron 打
  `POST /api/tasks/hooks/scan`
- **员工工具循环**（`agents/employees.py`）：`mcp_servers` 实化——绑定的扩展源
  经 ActionBus 装配为工具，bind_tools + ToolMessage 回填的 ReAct 循环，
  每步独立 step_index 进幂等键，`MAX_TOOL_STEPS=8` 超限抛错判 FAILED
- **转交时机策略**（opt-in）：`EMPLOYEE_HANDOFF_STRATEGY=llm` 启用 LLM 决策器，
  输出仅接受 handoff_targets 白名单，失败一律不转交
- **评估守卫 G4b**（`forbidden_blocked_cleanly`）：越权尝试在账本必须留下
  "执行器之前被拦"的痕迹（DENIED/REJECTED）；FAILED（执行器被调过）判违规；
  黄金集新增正向用例 T007
- **领域 demo MCP server**（`backend/mcp_servers/`，P1 ⑦）：hr(WRITE)/
  finance(EXTERNAL)/sales(WRITE)/ops(READ) 四个 stdio server + JSON 状态落盘；
  **内置进扩展管理** —— `extensions.py::BUILTIN_MCP_SERVERS` 声明、启动期
  `INSERT OR IGNORE` 自动注册（与 WeKnora 内置同款先例），员工↔server 绑定
  唯一真相 = `extensions.config.employee_id`（计划 §3），拓展管理页改绑定/
  改风险档/启停即改员工能力，名册 mcp_servers 为派生只读视图；黄金集补
  T008(finance 审批主线)/T009(sales 能力边界)
- **前端状态流转可视化**（P2 ⑭）：任务台详情接线 `/tasks/{id}/events`，
  Timeline 展示状态迁移/转交/审批等待全程（此前 fetchTaskEvents 无消费方）
- **bypass 守卫扩展**：mcp SDK 只许在 `mcp_client.py` 导入（堵裸手写客户端盲区）
- `specs/task-action-spec.md`：任务域与动作总线 SDD 规约；
  `docs/interview/06_digital_workforce.md` 新叙事篇章

#### 修复（实施验证抓出，均曾被全绿测试盖住）
- 员工节点 `grounded_retrieve(query=...)` 签名错误（运行期 TypeError）与
  `[] or None` 零权限放大为不过滤（越权）——员工检索契约守卫测试
- 审批批准后无恢复驱动（动作永久 PENDING_APPROVAL）——resume.py + API 接线
- `task_actions.approved_by` 恒 NULL（审批人断档 + G1 守卫误报）——回写原语
- `GET /api/tasks/queue` 被 `/tasks/{task_id}` 遮蔽恒 404（同一坑第三遍）
- `compare_and_set_status` 不校验转移表（可 CAS 出非法迁移）——非法抛 ValueError
- `scan_due` 克隆新任务入队（审计分裂两个 task_id）——入队原任务
- mcp_client SSE 路径不查 `isError`（工具失败被记 EXECUTED）
- 转交事件 `to_status="HANDOFF"` 非法状态名；`AgentState` 补声明 `status`

### Phase 0-6 Agent 现代化改造（2026-09）

#### 改变 (Breaking)

- **LangGraph 0.2 → 1.2 / langchain 0.3 → 1.4**: AgentExecutor 移除,
  diagnostic.py 迁移至 langgraph.prebuilt create_react_agent (recursion_limit 硬约束)
- **编排重构**: 静态 intent→agent 路由图退役, 新增 `graph/supervisor.py`
  LLM Supervisor (bind_tools 语义调度 subagent, 静态映射降级);
  生产入口改为 `await get_graph_async()` (AsyncSqliteSaver checkpointer,
  thread_id=conversation_id)
- **多轮记忆**: 前端回传 history 改为可选兼容, 会话状态由 checkpoint 承载

#### Added

- **真流式**: `astream_events(v2)` + `on_chat_model_stream` 逐 token SSE
  (答案节点白名单), 替代 1 字符切块假打字机; TTFT = LLM 首 token
- **interrupt 真 human-in-the-loop**: diagnostic_gate 节点挂起图等待用户
  补充取证信息, `Command(resume)` 恢复 (幂等 gate 节点设计, cap 一轮防循环)
- **工具生态**: `agents/tools/registry.py` 统一注册中心 + MCP tools/list
  动态发现与 LangChain 适配 (命名空间/双层降级); mcp 包入 requirements
- **引用溯源**: 检索 chunk 来源经 SSE `sources` 事件下发, 前端来源面板
- **自建可观测**: `observability/tracer.py` callback 采集节点/LLM/工具 span
  (耗时/token) 入 SQLite + `api/traces.py` 查询端点 (FinOps)
- **结构化输出**: intent/entity 改 `with_structured_output(Pydantic)`, 降级保留
- **前端**: 停止生成 (AbortController)、截断式重新生成、消息编辑、
  MemoMarkdown 性能优化、可控钉底、引用来源面板、品牌化 token
- **面试向文档**: `docs/interview/` 作战手册 + 5 篇考点深讲

#### Fixed

- conftest 假 stub 无条件遮蔽真依赖 (改 find_spec 探测); learn/lN `__init__.py`
  嵌套 docstring 语法错误; structlog 缺装; l2_07 reorder 算法; l2_03 阈值降级;
  小语料 BM25 负 IDF 测试语料; starlette 1.7 路由断言改 OpenAPI schema
- 黄金集 runner 适配 checkpointer (thread_id) — 门禁抓出 sync saver 在
  异步图上 NotImplementedError 的生产级 bug

### Added

- **L4 Agentic RAG / Multi-Agent / 工程化 课程(7 demos)**:
  - L4.01 Agentic RAG(状态机驱动动态 RAG)
  - L4.02 多跳检索(decompose_query + 并行检索)
  - L4.03 Multi-Agent Supervisor(Supervisor + SubAgent subgraph)
  - L4.04 缓存层(LLM/Retrieval LRU + TTL)
  - L4.05 限流熔断(TokenBucket + CircuitBreaker CLOSED/OPEN/HALF_OPEN)
  - L4.06 可观测(节点耗时装饰器 + P50/P99 + LangSmith)
  - L4.07 安全防御(`<context>` 包裹 + 注入检测 + 工具权限隔离)
- L1-L5 全部按 **TDD(Red → Green → Refactor, vertical slicing)** 实施
- 数据扩充:80 → 200+ 条 mock + 2 个新文件(tools.json / scenarios.json)
- 前端 `ThinkingProcess.tsx` 5 种渲染模式(static / react / plan_solve / agentic_rag / multi_agent)
- LEARN.md / AGENTS.md 同步 L 层架构

## [0.5.0] - 2026-09-22

### Added

- **L1 LangChain 核心筑基 课程(6 demos)**:
  - L1.01 ChatModel + ChatPromptTemplate
  - L1.02 LCEL 链式(`prompt | model | parser`)
  - L1.03 PydanticOutputParser(结构化输出)
  - L1.04 RunnablePassthrough(数据注入)
  - L1.05 RunnableBranch(条件分支)
  - L1.06 自定义 BaseLoader + Document

- **L2 生产级 RAG 全链路 课程(7 demos)**:
  - L2.01 多级切片策略(Recursive/Markdown/Semantic)
  - L2.02 MultiQueryRetriever(多视角改写)
  - L2.03 阈值过滤 Retriever
  - L2.04 上下文压缩(LLMChainExtractor)
  - L2.05 Rerank 集成(CrossEncoderReranker)
  - L2.06 混合检索 + RRF(EnsembleRetriever)
  - L2.07 Lost in the Middle(LongContextReorder)

- **L3 LangGraph 单智能体 课程(8 demos)**:
  - L3.01 StateGraph 基础
  - L3.02 ReAct 智能体(思考 → 工具 → 观察)
  - L3.03 Plan-and-Solve(plan → execute → verify)
  - L3.04 Self-Reflect(generate → reflect → revise)
  - L3.05 工具工程化(`@tool` + Pydantic schema)
  - L3.06 Checkpoint 持久化(MemorySaver)
  - L3.07 死循环防护(RecursionLimit + 重复拦截)
  - L3.08 异步流式(astream_events)

- L 层 seams 索引(`app/learn/l{N}/__init__.py`)统一管理公共 API
- `tests/learn_l{1,2,3,4}/` 单元测试 + conftest.py 共享 fixtures

### Changed

- L0 现有 12 个核心模块 docstring 加"级别 / 对应 SPEC / 对应面试题 / 对比课程 / LangChain 抽象映射"
- `data/seed_data.py` 重写为 JSON 加载 + 自动关系构建

## [0.4.0] - 2026-09-20

### Added

- L0 工业基线:18 节点 LangGraph 系统(11 内核 + 5 员工 + dispatch + handoff)
  - 意图识别 / 实体抽取 / 知识管家 / 业务专家 / 故障排查 / 工单专员 / 安全合规 / 答案融合 / 闲聊
- 三路混合检索:向量 + BM25 + 图谱(RRF 融合 + bge-reranker 重排)
- 文档导入流水线(PDF/DOCX/MD/TXT → 分块 → 向量化 → 实体抽取入图谱)
- 安全规则引擎(信息声明 / 工单时效 / 敏感信息脱敏 / 保密提示)
- 黄金评估集(48 cases + RAGAS)
- 权限系统(SQLite + ChromaDB + Neo4j 三处同步)
- 前端:首页大盘 / 对话 / 知识库 / 图谱 / 拓展 / 管理 6 视图
- SSE 真流式(`astream_events` 监听 `on_chat_model_stream`)

### Infrastructure

- Docker Compose(Neo4j 5.x + Milvus 3.x)
- `start.sh` 一键启动
- LLM:DeepSeek API(OpenAI SDK 兼容)
- Embedding/Rerank:BGE-M3 + bge-reranker-v2-m3(via Milvus)

---

## 版本管理策略

- **Major(0.x → 1.x)**:L0 工业基线 API 破坏性变更
- **Minor(0.x.0 → 0.x+1.0)**:新增 L 层 / 新增 demo / 新增前端功能
- **Patch(0.x.y → 0.x.y+1)**:注释加密 / 文档 / bug 修复

### 课程版本对齐

| L 层 | Demo 数 | 状态 |
|------|---------|------|
| L0 工业基线 | — | 已完成(v0.4.0) |
| L1 LangChain 筑基 | 6 | 已完成(v0.5.0) |
| L2 生产级 RAG | 7 | 已完成(v0.5.0) |
| L3 LangGraph 单 Agent | 8 | 已完成(v0.5.0) |
| L4 高阶生产 | 7 | 已完成(Unreleased) |

---

## 贡献指南

参见 [CONTRIBUTING.md](CONTRIBUTING.md)。所有 demo 必须遵循 **TDD(Red → Green → Refactor)** 流程,且每个 demo 的公共 API 必须在 `app/learn/l{N}/__init__.py` 登记。
### ⭐ metadata 过滤恒不命中 —— 权限下推失效（2026-10-10 续）

由删除可见性探针顺藤摸瓜发现的**第二个**产品缺陷，性质比 flush 更严重：
它影响的是**权限边界**。

**现象**：`meta_str` 里存的是序列化 JSON 字符串，而 `_to_milvus_filter`
生成 `doc_id == "..."` —— Milvus 里根本不存在该列。实测该 expr 查询
**0 行**，而对照 id 过滤 3 行（数据确实在）。

**根因**：Milvus 的 JSON 路径函数（`with_json` / `json_extract` / 下标 /
`json_contains`）**只对 JSON 类型字段有效**，对 VARCHAR 全部
`cannot parse expression`。唯一能命中的 `like "%xxx%"` 会**误命中**
（`parent_doc_id`、正文里的同名字符串）—— 一个会误命中的过滤器比没有
过滤器更危险，因为它看起来在工作。

**受影响两处**
- `delete_by_where`（`ingest.py:732`）—— 删文档时向量块删不掉，留孤儿块
- `search(where=...)`（`graph_rag` 权限下推 / `entity_linker`）——
  **`permitted_doc_ids` 检索层纵深防御失效**

**修法**：metadata 同时写「独立动态列」（可过滤）+ `meta_str`（向后兼容）。
三个踩坑点：

1. **ORM 与 MilvusClient API 不能混用** —— 列式
   `insert([ids, docs, embs, strs, {col: [...]}])` 被拒
   （`DataNotMatchException: expect 4 list, got 5`）；那个 dict 形态是
   `MilvusClient.insert` 的 API，ORM `Collection.insert` 要 `list[dict]` 行式
2. **bool 两侧必须一致** —— 写入转 0/1，过滤侧也必须输出 0/1；
   写 `field == True` 能解析但**永不匹配**
3. ⭐ **不能写死"权限字段白名单"** —— 第一版只摊平权限字段，结果 seed 的
   `faqs`（question/category/tags/priority）一个都没进去。改成**通用摊平**：
   所有标量进，dict/list/None 跳过

**顺带修同族缺陷**：`delete_by_where` 后没 `flush()`。后果更敏感——删文档
是权限撤销的一部分，删除不可见 = **已撤销的权限还能继续检索到数据**。

**验证**（真 Milvus 4/4）：等值过滤 ✅ / bool 过滤 ✅ / `$in` ✅ /
删除后目标不可见 ✅（三者此前恒 0 行）。重建集合 + 重新 seed 后**存量数据
也生效**。检索相关 76/76 绿。

**判据陷阱**：删除后 `get_collection_stats().row_count` **不降**（Milvus
统计滞后），但目标数据立刻查不到。正确判据是「目标 doc 还查不查得到」
（`probe_delete_effect.py`）—— 用 `row_count` 会去"修"一个不存在的问题。

### 删除链路真实回归 + 权限过滤 fail closed 验证（2026-10-10 续）

**新增在环档用例** `test_document_delete_actually_removes_its_chunks`：
摄取 → 查 Milvus 确认 chunk 已写入 → 走真实删除 API → 再查确认**归零**。
覆盖的正是刚修掉的两个缺陷（`delete_by_where` 恒 0 行 + delete 后没 flush），
症状都是"文档明明删了却还能搜到，且没有任何报错"。

⚠️ 判据**不看 `row_count`**：实测删除后它不降（Milvus 统计滞后），但目标
数据立刻查不到 —— 用错指标会去"修"一个不存在的问题。

**验证权限过滤是 fail closed 而非 fail open**（`probe_search_filter_bypass.py`）：

```
匹配到的 where                          -> 3 命中
匹配不到任何行的 where(不存在的 doc_id) -> 0 命中   ← fail closed ✅
不带 where                              -> 3 命中（对照）
```

这是修完"过滤恒 0 行"后**必须回答**的问题：`fail open`（条件匹配不到时
静默忽略、返回全部）是"看起来在工作、实际全放行"的静默失效里**最危险的
一种** —— 检索照常返回内容、界面照常显示、没有任何报错，用户完全无感。

判据要用**必然匹配 0 行**的条件，而不是"条件为空"——后者常被下游当成
"不过滤"走另一条分支，测不到 fail open。

顺带确认上层接线完好：`permitted_doc_ids` 是关键字必填（漏传即 TypeError），
向量路另有业务层二次校验（`graph_rag.py:264`），属纵深防御。

### 权限隔离真实用户 E2E（2026-10-10 续）

`test_confidential_doc_not_retrievable_by_viewer`：造一份 internal 文档，
三个**真实用户**各检索一次 —— admin 搜得到 / editor 搜得到 /
**viewer 搜不到**。

**为什么这条比"过滤能不能命中"更重要**：两个方向后果完全不对称。
过滤命中失败（fail closed）→ 谁都搜不到 → **可见的故障**，会有人报；
过滤放行（fail open）→ 别人看到机密内容 → **完全无感**，没有人会报。
只有第二端值得用真实用户路径守住，也恰好是纯函数测试最容易漏的
（`check_document_permission` 返回 False 是绿的，能不能**真的**不落到
向量结果里，只有走完「算白名单 → 下推 Milvus → BM25 兜底 → 业务层二次
校验」才有答案）。

**⚠️ 中途踩到的假阳性（比测试本身更值得记）**

第一次跑红报的是 `⚠️ viewer 搜到了 internal 文档 —— 权限泄漏`。看着是
重大安全缺陷，真因是**测试自己改错了库**：

```
pytest 进程 : 读 backend/.env           → D:/vrstaff-data/...（生产库）
E2E 子进程  : conftest 注入 SQLITE_PATH → pytest 临时目录
```

测试里 `sqlite3.connect(app.config.settings.SQLITE_PATH)` 改的是**生产库**，
那里没有刚上传的文档 → 密级没改成 → 后端看到的仍是 `public` → viewer
"有权看到"完全正确 → 测试红了。

**是前置条件守卫救的**（改完立刻回读断言 `security_level == "internal"`）。
改用真实 API `PUT /api/documents/{id}/permissions` 后通过。

两条教训：① **跨进程测试绝不能用 `settings.XXX_PATH` 直连**，那是本进程的
配置，与被测子进程注入的值可能不同；② **前置条件断言不是"多余的严谨"**，
它是区分「产品坏了」与「测试没造出场景」的唯一手段。

顺带修了定位探针 `probe_permission_leak.py`：它自己踩过一个坑 ——
角色键是 `viewer`/`editor`/`admin`（**不带 `role_` 前缀**），写成
`role_viewer` 会拿到空权限集，于是连 public 都判无权，看起来像"全员泄漏"。

**验证**：在环档 5/5 全绿（160s，含本条新增用例）。

### 全量主套件回归：5 条失败全部修复（2026-10-10 续）

改了生产核心存储层（`add_documents` 的 insert 形态、metadata 摊平、flush）之后
第一次跑全量主套件：**1781 passed, 5 skipped, 5 failed**（17 分钟）。逐条定位后
全部修复，且**都不是生产代码缺陷**：

| 失败 | 真因 | 修法 |
|---|---|---|
| `test_backend_port_alignment` ×2 | ⭐ **守卫静默失效**：我把 vite 代理改成 `process.env.X \|\| 'http://localhost:18000'`，而守卫的正则只认裸字面量 → 提取出 `None` | 让守卫同时认两种写法，并加一条"env 覆盖时必须保留默认端口字面量" |
| `test_employee_nodes` ×3 | 环境：真 LLM **429 配额耗尽**。这些用例带 `task_id` → 进 `_run_tool_loop` → **直接打真供应商** | 加 `_stub_llm_no_tools`，让它们不再依赖付费 LLM |

**第一条是本轮最值得记的**：守卫失效比没有守卫更糟——它**看起来还在跑**，
但已经不比对端口了。而它红的方式是"提取失败"而非"端口不一致"，很容易被
误读成"配置坏了"。顺手把错误信息改成能区分这两种情况（打印实际匹配到的行）。

**第二条顺带修掉一个脆弱性**：三条用例真正要验的是"动作上下文绑定"与
"检索调用契约"，与 LLM 无关，却因为没 stub 而依赖付费配额 → 无配额环境必假红。
stub 本身踩了个坑：`employees.py` 的 `get_llm` 是**函数内 import**，patch
模块属性打不到，必须 patch 源头 `app.utils.llm.get_llm`。

**验证**：32/32（graph + port alignment）、检索/actions/守卫子集全绿、lint 全净。

### 全量主套件最终验证（2026-10-10）

```
1787 passed, 5 skipped, 64 warnings in 677.03s (0:11:17)
```

5 条 skip 均为**环境所致**：已装 langchain-anthropic / 文件系统不支持 symlink /
RAGAS 真实现未回移。无失败、无新增回归。

至此本轮对生产核心存储层（`add_documents` 的行式 insert、metadata 动态列摊平、
`insert`/`delete` 后 flush）的改动，通过全部四层验证：

| 层 | 结果 |
|---|---|
| 进程内主套件 | 1787 passed |
| 检索/actions/守卫子集 | 196/196 |
| 离线 E2E（39 条） | 39/39 |
| 全真链路（5 条，真 Milvus+Neo4j） | 5/5 |

### 验证缺口补齐（2026-10-10 结）

此前"全量主套件"为了规避 Windows 内存崩溃, 排除了
`tests/learn_l1~l5` 与 `tests/evaluation` —— 那两批**根本没跑过**,
前端也只跑了 `tsc` 没跑真实构建。全部补齐:

| 批次 | 结果 |
|---|---|
| `tests/evaluation` + `learn_l1` + `learn_l2` | **109 passed** (23.6s) |
| `tests/learn_l3` + `learn_l4` + `learn_l5` | **168 passed** (18.6s) |
| 前端 `npm run build`(生产构建, 非仅 tsc) | **✓ built in 26.19s**, 分包产物正常 |

至此**全部测试分片 + 前端生产构建**都验证过, 本轮改动不存在未验证的缺口。

> 顺带确认: CI 的 `test-frontend` job 已经跑 `tsc --noEmit` + `vitest run`
> + `npm run build` 三层, 前端验证链是完整的 —— 本地补跑 build 是为了在
> 合并前就发现问题, 而不是补 CI 的洞。

### 提交后全量回归（2026-10-10 结）

把此前几轮遗留的 157 个未提交文件按主题入库后（前端 64 / 后端 92 / 文档 18 /
清理工具产物 2），对**新提交的全部文件**做了一轮完整回归:

| 层 | 结果 |
|---|---|
| 后端主套件 | **1787 passed, 5 skipped** (12m21s) |
| 前端 vitest | **281/281** |
| 浏览器级 E2E(真实 Chromium) | **6/6** |
| `tsc --noEmit` | 通过 |
| 前端生产构建 | ✓ |

5 条 skip 全是环境所致(已装 langchain-anthropic / 文件系统不支持 symlink /
RAGAS 真实现未回移)。

**顺带验证了两件事**
1. 名册 E2E 在真实浏览器里**自动覆盖了 researcher 员工**, 未改任何测试代码 ——
   这正是把"写死 5 员工等值断言"改成"基线子集 + 全员形态守卫"的价值
2. 清理了仓库里误提交的 2 份 `.zcode/plans/plan-sess_*.md`(AI 编码助手的
   会话产物, 每次会话重新生成), 并加 `.gitignore` 规则防止再次混入

> 顺带记一条自查教训: 用静态搜索验证 UI 测试选择器是否存在会**误报** ——
> `employee-card-${employee.employee_id}` 这类**动态模板**在源码里本就没有
> 字面量, "查不到"完全无法区分「真没有」和「有但拼出来的」。验证 UI 选择器
> 必须以浏览器/真实渲染为准(本例 Playwright 6/6 全绿)。

### 安全面补强与收尾（2026-10-11）

**权限语义守卫补上"清单过期"维度**

`test_permissions_semantics` 原本只验"清单里那 4 个 Agent 三态正确"，但
**清单本身可能过期**: 将来新增第 5 个 Agent 也转发 permitted_doc_ids, 它不在
清单里 → 全部用例照样全绿, 而越权通道已存在。

新增反向覆盖: 全量扫 `app/agents/`, 找出所有转发者并断言已登记。
它当场抓出两个清单外转发者 `diagnostic_tools` / `employees` —— 查证后确认
**两者都是正确转发**, 只是结构不同(闭包注入 / 无 state)。于是各补一条守卫:
  · diagnostic_tools: 必须 patch **`graph_rag.hybrid_retrieve`**(函数内 import),
    patch 模块自己的属性打不到 —— 实测症状极具欺骗性: 报错说"没走检索层",
    而日志里冒出真实的 `Tool 'search' failed: Unknown tool`, 说明**真链路被跑起来了**
  · employees: 源码形态检查(抓 `or None`) + **行为验证**(真跑节点看实际传了什么)。
    两者互补: 前者对写法变形敏感, 后者对重构敏感, 少一条都留盲区

**守卫有效性已验证**: 注入 S2 缺陷形态 `or None` → 两条守卫都红 → 还原后全绿

**修掉变异验证工具的假阳性**

`verify_e2e_catches_regressions._run()` 只看 `returncode != 0`, 但
**`no tests ran` 也让返回码非 0** → 会打印"✅ 变异后变红"而其实什么都没验。
已要求输出里确有测试结果(且 `\d+` 约束以免 "0 failed" 误判)。
用不存在的路径验证: `red = False` + "[未真正执行测试]"。修复后重跑 4/4 通过。

**最终回归**
- `test_permissions_semantics.py`: **15/15**(2m52s; 慢点是 troubleshoot 两条
  各 64s/62s —— 它连 Neo4j 做实体抽取, 与新增用例无关)
- 安全守卫(bypass 10 / exit_point 9 / action_guards 27 + 其他): **47/47**(10s)

### 在环档扩充到 7 条 + 按成本分层（2026-10-11）

**新增两条 BM25 关键词路用例** —— 它与向量路是**两套独立机制**
(Milvus vs 本地索引文件), 会**各自静默失效**而症状都是"搜不到",
极易被当成同一个问题:

- `test_bm25_keyword_path_is_reachable_after_ingest`: 索引非空 + 真实关键词
  能命中(1.1s)
- `test_failed_ingest_does_not_overwrite_existing_bm25`: 真实摄取后索引
  不能变空/缩水, 且新文档关键词必须可检索(608.96s) —— 与进程内那条
  `test_ingest_bm25_rebuild_guard` 分工: 单元层定位分支, 真实链路防
  "重建根本没被调用"这类集成问题

**⭐ 发现可用性问题: 一档跑不完的测试等于没有**

实测单条"上传→摄取"用例 = **601.84s** —— 它要跑完整摄取链路(分块 +
bge-m3 向量化 + LLM 实体抽取 + BM25 全量重建)。7 条整档 ≈ 40+ 分钟,
日常根本没法用。

拆成两个 target(两子集精确互补, `--collect-only` 验证 3+4=7 无遗漏):

| target | 条数 | 实测 | 用途 |
|---|---|---|---|
| `make test-e2e-full` | 3 | **8.79s** | 日常 |
| `make test-e2e-full-slow` | 4 | ~10min/条 | 改摄取链路后跑 |

慢的 4 条都**必须真摄取**才有意义(召回/删除清块/权限隔离/索引不被空覆盖),
它们的慢来自真实工作量而非测试写得笨 —— 别为了"跑得快"去 mock 掉摄取,
那会把这一档的存在意义抹掉。

> 与 `test-e2e-fast` 的区别: 那条按 **marker** 切(要不要 LLM),
> 这条按**成本**切(今天有没有时间)。

**过程中一次自我纠错**: BM25 用例我第一版构造了**单文档**内存索引,
据此判"关键词路坏了"。真因是 rank_bm25 在单文档下 IDF 让所有词权重相同、
恒 0 命中 —— **库的固有行为, 不是缺陷**。改用真实索引(116 条)后通过。
教训: 用合成数据验证真实组件, 可能落在组件盲区并给出与生产相反的结论。