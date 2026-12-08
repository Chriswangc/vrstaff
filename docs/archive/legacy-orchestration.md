# 归档：v1 编排架构（已删除）

> ⚠️ **本文件描述 v1 架构（20 节点多 agent 编排 / supervisor / 派单 / 判定层），
> 已在切片 1–3 整体删除。这里只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`。

### D. 员工身份与能力（2026-10-03 修复，**先读这一节再改员工**）

事故原委：在员工名册点开「财务专员」问"你能干什么"，收回的是"我是企业内部知识库助手，主要帮你处理：1. 查系统文档 2. 故障排查…"。名册卡上明明写着「报销/发票/结算/预算口径」。两层病因：

1. **身份在路由层丢了**——`EmployeeWorkspace` 里的 `<ChatWindow/>` 过去**没有任何 props**，`ChatRequest` 也没有 `employee_id` 字段。员工工作台的**普通闲聊没有 task_id**，`route_after_intent` 的 `if state.get("task_id")` 判不中，整轮退回通用 supervisor，财务身份被换成通用人设。
2. **身份本身是第二份真相源**——5 个员工类各写一个 `system_prompt = "..."` 硬编码，写完与 `domain/employees.py` 注册表彻底脱节。改完名册文案，员工还自称旧的。

现在的**四条**不变量（都有守卫测试，改前先读 `backend/tests/agents/test_employee_prompt.py`）：

- **身份只有一个出处**：`EmployeeSpec`（`display_name`/`title`/`description`/`duties`/`handoff_targets`）→ `app/agents/employee_prompt.py::build_system_prompt` 渲染。`BaseEmployeeAgent.system_prompt` 是 **property**，子类写类属性会**遮蔽**它并让身份退回第二份真相源——`test_system_prompt_is_generated_not_hardcoded` 专拦这个。
- ⚠️ **字段叫 `duties` 不叫 `capabilities`**：`GET /api/employees` 的 `capabilities` 已被 extensions 派生的「绑了哪些 MCP server」占用（那个 docstring 里专门警告过别把员工职责塞进去），同名不同义放在相邻代码里必然被下一个人搞混，症状就是"能力栏写着财务系统、欢迎语推荐支付网关"。
- **`task_id` 与 `current_employee` 是两个独立判据**：`route_after_intent` 是 `or` 关系。"这是不是一个任务"与"这是谁"是两件事，只留前者会让员工工作台的闲聊永远认不出自己。`create_initial_state` 恒等写 `current_employee=employee_id`，所以不带它的通用对话会把受理人**清回空**，不会从 checkpoint 残留。
- **"你能干什么"不经 LLM**：`is_self_intro` 判出后由 `render_self_intro` 逐条渲染 `duties`。⚠️ 判定要**同时**满足能力词与「你/您」自指且长度 ≤40——只匹配能力词会把「报销系统支持哪些功能」也判成自述，于是技术问题被答成自我介绍。**宁可漏判不可误判**：漏判退化成正常检索作答，误判用户看不出发生了什么。
- ⭐ **空态也必须说岗位的话**：`chatEmptyState.ts::resolveEmptyState` —— 员工工作台的欢迎语与推荐词取自 `EmployeeSpec.duties`（经 API 的 `duties` 字段），**不回落到 DomainProfile**。回落的表现是打开「财务专员」看到"知识查询 · 故障排查"和「支付网关有哪些核心功能?」，与本节事故同形。`duties` 为空时**留空数组**而不是回落领域推荐词——在员工对话框里摆别家领域的推荐词，比什么都不摆更糟。
- **降级方向要匹配失败方向**：`_answer` 检索为空时说"没查到"，不拿别的领域语料凑答案；未绑定 MCP server 的员工在 prompt 里**如实**声明"没有接入可写入的业务系统"，不让它看起来什么都能干。两者都不得把 `employee_id` 或 `type(exc).__name__` 拼进用户可见文本。

### E. 员工路径的已知边界（有意不做的，别当成遗漏）

- 四个新员工 profile 的**领域图谱资产**（intents/实体/图谱标签/安全文案）仍为空——检索走 it_support 共享知识库。⭐ 但**岗位知识已补进 `data/mock/faqs.json`**（财务/人力/销售/运营各 5-7 条，共 116 条）：检索索引（Milvus `faqs` 集合 + BM25）**只吃 faqs.json**，`policies.json` 只进 Neo4j 不参与召回——只改 policies 是无效的，改完要 `./start.sh seed` 重建索引
- ⛔ **（已随切片 2 · 2d 退役）演示 MCP server 内置进扩展管理**：`extensions.py::BUILTIN_MCP_SERVERS`、启动期 `INSERT OR IGNORE` 种子、`extensions.config.employee_id` 作为绑定真相、页面改绑定/改风险档/启停 —— **全部下线**。现在的口径：**server 的归属在领域包**（`tools.mcp_servers[]` + `tools.builtin[]` + 岗位 `employees[].tools`），拓展页**只读**。风险档仍是 **server 级**且**只有一份**（`config["risk"]`）；给 server 传环境变量必须走 config 的 `env` 字段（SDK stdio 用净化环境，普通环境变量传不进去）。
- 员工工具循环：名下有绑定 server 的员工走 bind_tools 工具循环（每步独立 step_index 进幂等键，`MAX_TOOL_STEPS=8` 超限抛错→任务 FAILED）；**没有绑定 server** 的员工是"检索一次→作答一次"的单趟调用
- 转交时机策略：⚠️ **2026-12-07 切片 2 · 2e-1 已退役** —— `handoff_decider` / `EMPLOYEE_HANDOFF_STRATEGY=llm` 服务的是旧编排里「用 LLM 判定本任务属于哪个岗位、再按 handoff_targets 转交」的那条**策略半边**；旧编排退役后 `app/` 下**零读者** ⇒ 配置旋钮已删。现行口径 = 岗位声明的 `handoff_to` + 每轮转接上限 2 次（规约决策 6/7，守卫 `tests/kernel/test_transfer_to_employee.py`）。
- 常驻调度器默认关（`TASK_SCHEDULER_ENABLED`）：开启后 lifespan 内每 N 秒巡检一轮；关闭时等价能力 = 外部 cron 打 `POST /api/tasks/hooks/scan`
- 员工 output_key 复用 "knowledge"/"business"：handoff 链上后写覆盖先写（agent_outputs 无 reducer），独立命名空间待议

### F. Researcher 员工（deepagents 驱动，2026-10-09 新增）

第六个员工 `researcher`（深度研究员）由 LangChain 出品的 `deepagents` 库（PyPI v0.7.x，~30k stars）提供长程编排能力。BaseEmployeeAgent + EmployeeSpec + ActionBus + grounded_retrieve + is_self_intro + handoff_decider 全部复用；唯一差异点是 `_run_turn` 在 `task_id` 非空 **且**绑定了 MCP 工具时，把裸 ReAct 换成 `deepagents.create_deep_agent`（factory 在 `app/agents/deep_employee.py::build_deep_agent`）。

四条不变量（白盒测试守住）：

- **D-1：deepagents 自带 fs 工具永不暴露**。`middleware=[FilesystemMiddleware(tools=['read_file'])]` 显式覆盖默认 middleware，只放行 `read_file`（StateBackend 内存读，无副作用）。`ls / write_file / edit_file / delete / glob / grep` 在模型侧 **零字段**。
- **D-2：deepagents 自带 `execute`（sandbox shell）永不出现**。不传任何 `SandboxBackendProtocol` 后端（默认 `StateBackend` 不实现该协议），`execute` 即便源码声明了也不会注册。沙箱 shell 完全关闭。
- **D-3：所有外部副作用经 ActionBus**。MCP 工具经 `mcp_tools_to_langchain` 走 ActionBus；`action_scope` 由 `BaseEmployeeAgent.__call__` 注入，`deepagents.invoke` 在该上下文内运行，`ContextVar` 自动传播到 MCP 工具栈。
- **D-4：deepagents 自带 HITL 关闭**。不传 `interrupt_on`（默认 `None`），与项目 supervisor 的 `langgraph.types.interrupt()` 单一 HITL 通道不冲突。

注册顺序（**必读**，避免循环 import）：

`employees.py::_EMPLOYEE_INSTANCES` 用 PEP 562 `__getattr__` 延迟填充 —— `DeepAgentEmployee` 在 `deep_employee.py` 里继承 `BaseEmployeeAgent`，而 `deep_employee.py` 不能在模块顶层 import `employees.py`（会撞到半初始化的 `app.agents.employees`）。解法：

1. 模块顶层 `_EMPLOYEE_INSTANCES: dict[str, BaseEmployeeAgent]` **只声明不赋值**（不能 `= {}`，否则 `__getattr__` 不触发，永远是空 dict）。
2. `__getattr__` 在第一次访问 `_EMPLOYEE_INSTANCES` 时调 `_populate_employee_instances()`，里面再 import `DeepAgentEmployee`。
3. `employee_instance()` 显式调一次 populate（函数体里 `_EMPLOYEE_INSTANCES` 是全局名查找，不会自动触发 `__getattr__`）。

研发历史（**先看 `app/learn/l4_advanced/l4_08_deep_agents.py` 再改**）：教学 demo 8 条守卫测试覆盖 build_demo_agent 的 seam；员工类 10 条守卫测试覆盖 D-1~D-4 真实构造路径；全量 2041 通过 / 5 跳过 / 0 失败。

## ⭐ 编排深化（2026-10-21，回环 supervisor / 成本 / 答案契约 / 可观测四层）

本轮把编排从「单跳 dispatcher + prompt 驱动约束 + 死的 LLM 级可观测」升级为
「可回环 supervisor + 结构化硬约束 + 可信 token/成本账目」。**四条不变量**：

### 1. 回环：要不要第二跳 = 结构化判据，不许 LLM 拍脑袋

| 问题 | 谁答 | 在哪 |
|---|---|---|
| 要不要第二跳 | **纯函数**（两条信号，零 LLM 成本） | `app/graph/escalation.py::evaluate_escalation` |
| 第二跳叫谁 | supervisor 的 LLM（bind_tools） | `app/graph/supervisor.py::SupervisorAgent.__call__` |
| 能不能再跳 | 硬上限 `SUPERVISOR_MAX_HOPS`（config，默认 2） | `app/config.py` |

- ⭐ **判据只有两条**：`unknown_citation`（引用了上下文中不存在的编号）/
  `no_citation_with_evidence`（有证据一个都没引）。`no_evidence` **不**算升级理由
  （那是安全层转人工的职责）。
- ⭐ **判据必须读未经安全层改写的原文**（`safety.py` 里的 `upstream_answer`）：
  安全层追加的免责声明含"联系运维"，那是转人工关键词 —— 拿改写后的文本判定
  会**自触发**（每次加免责声明都变成"需要再查一轮"）。同 ADR-0004 的教训。
- ⭐ **第二跳必须换 agent**：supervisor 把已用过的 agent 从工具表里摘掉
  （`tools` / `tool_to_node` 局部过滤），否则"第二跳"只是重跑第一跳。
- ⭐ **逃生舱**：`SUPERVISOR_MAX_HOPS=1` → 行为与本轮改造前**逐字一致**（单跳）。
  改这一个变量即可回滚，这是"破坏性重构"敢做的前提。
- **判断与路由分离**：判定在 safety 节点（唯一能同时看见原文与检索上下文的地方），
  路由函数 `route_after_safety` 只读结论，不做判断。

守卫：`backend/tests/graph/test_escalation_guard.py`（23 条）

### 2. 侧车三字段：`AgentState` 只加这三个薄字段

`dispatch_log` / `citations` / `degradations`（`app/graph/state.py`）。
跳数与"已派过谁"都从 `dispatch_log` 派生，**不新增** state 键。

- ⚠️ LangGraph 会**静默丢弃**未在 `AgentState` 声明的 key（老坑：supervisor_decision /
  status / intent_confidence）。侧车漏声明 = "回环判定整个消失"，而功能测试照样全绿。
- ⚠️ 节点返回 state 键时必须回传**完整列表**（更新是覆盖式的，只回传增量会清空历史）。
- ⚠️ 读侧统一走 `app/graph/dispatch_log.py`（中立模块）：`supervisor.py` import 了
  `agents/safety.py`，反向 import 就是**循环导入**。

### 3. 成本优化：省下来的额度正好给回环用

- **员工路径零 LLM**：`task_id` 或 `current_employee` 非空 → intent 节点**不调 LLM**，
  意图取 `EmployeeSpec.intent`（岗位自己声明，**加载期强制非空**）。
  ⚠️ 兜底推导会把"输出键名字"误当"业务意图"，错配症状是静默转错受理组。
- **直连路由**：`IntentSpec.direct_route`（领域判断归 profile）+ 置信度 ≥
  `SUPERVISOR_DIRECT_MIN_CONFIDENCE` + 总开关 `SUPERVISOR_DIRECT_ROUTE_ENABLED`，
  三重前置缺一不可；落点须在 `_DIRECT_ROUTE_NODES` 白名单。
  ⭐ **knowledge/business 永不直连**：边界永远重叠，直连 = 把最难的那道题
  变成"必须一次判对"。
- ⚠️ 直连**绕过**了 supervisor，所以必须自带白名单兜底（条件边返回未注册节点
  是**运行期**才炸）。

守卫：`backend/tests/graph/test_llm_cost_guard.py`（11 条）

### 4. 答案契约：统一模板 + 唯一真相源 + 引用校验

- `app/agents/answer_prompt.py::build_answer_prompt()` —— 4 个 agent 共用一套模板
  （persona / principles / 条件式 `[n]` 引用 / 无证据诚实告知）。
- ⭐ `RoleSpec.no_result_text` 归位为**唯一真相源**（此前是僵尸字段：profile 有值
  但没人读，各 agent 各硬编码一份）。⛔ troubleshoot **不消费**它（其无结果走
  诊断模式），代码里已注释写明，防止后人"顺手补上"。
- `app/agents/citation.py` —— 引用校验器，**只观测不阻断**（用不精确的指标否决内容
  得不偿失）。`context_citation_ids` 只认**行首**的 `[n]`（正文里的 `[1]` 可能只是
  模型在解释编号）。
- E1 修复：safety 与 fusion 共用 `agents/fusion.py::select_primary`（同一份
  `fusion_priority`），且改写**写回同一个键** —— 此前 safety 那份硬编码优先级
  漏了 supervisor 与 general，supervisor 直接作答时**一条免责声明都没加**，
  而那条答案照样发给了用户。

### 5. 可观测四层

- **LLM span 修复**：langchain-core 1.6 把结束事件派发到 `on_llm_end`，旧实现只写
  已废弃的 `on_chat_model_end` → `_open` 永不弹出 → 691 node span 配 1 llm span。
- **token 口径**：`token_source` 列（usage / estimate / unknown）。⚠️ 只有一个估算值时
  前端**必须**显示"估算"角标 —— 把估算当精确展示，比不展示更糟。
- **主 LLM 出口加韧性**：`utils/llm.py::chat_invoke` 是**唯一出口**（熔断 + 限流 +
  计时 + 落 span）。⚠️ 业务代码绕过它 = 该次调用既不受保护也不计量
  （守卫 `tests/observability/test_llm_resilience_guard.py` 用 AST 扫描拦）。
- **大盘接 `/api/traces`**：前端 `LlmCostPanel` 按节点聚合 LLM 账目。
  ⭐ 没配单价显示"未配置单价"而非 ¥0.00（"没配价"与"真没花钱"在数据上一样）。

### 6. 双轨验收

- **轨道一**：48 条黄金集（`specs/evaluation-golden-set.json`）不回归。
  CI 门禁口径：L1 免责声明覆盖率 100% + L1 脱敏率 100% +
  L2 意图准确率 ≥95%（⭐ **只算非对抗档 41 条**，见 §9）。
- **轨道二**：跨域多跳用例集（`specs/evaluation-multihop-set.json`，6 条），
  跑 `python -m app.evaluation.runner --suite multihop`。
  ⭐ 它**不判"该不该跳"**（那取决于答案是否落地，由 LLM 质量决定，拿不精确指标卡
  编排会让 CI 随机变红），只判**确定性不变量**：跳数上限、同一 agent 不重复承接、
  引用自洽、答案要素齐全、合规声明在位。

### 7. ⭐ 安全层规则的作用域：**逐答案**，不是**逐轮次**（2026-10-21 实测缺陷）

**症状**：黄金集合规声明覆盖率**偶发**掉到 89.6%（48 条里 5 条对外答案一条声明
都没有），而常规单跳路径**全绿**。覆盖率是"偶发"掉而不是稳定掉 —— 看着像
模型不稳定，真因是标志的作用域错了。

**根因链**（四层，每层单独看都合理）：

1. 安全层 4 条规则用**整轮次标志**判断"要不要追加"
   （`safety_checks["disclaimer_added"]` 等）—— 那个标志的作用域是**整轮次**。
2. 回环第二跳由**另一个 agent** 产出**新答案** —— 答案的作用域是**按跳**。
3. 新答案落在**优先级更高**的输出键上（`fusion_priority`：business > knowledge >
   troubleshoot > claim），于是 fusion 选中的正是这条没声明的新答案。
4. 而**第二跳没换人**：D2 直连路由**绕过** supervisor → 那条路径上没有任何
   `type="dispatch"` 记录 → `used_agents` 返回空 → supervisor 的"已用节点摘除"
   过滤摘不掉任何工具 → LLM 重派同一个 agent → 同一个输出键被新答案覆盖。

**处置**（三条，缺一条都不够）：

- **规则改判"答案内容"**：`if DISCLAIMER not in answer`（而不是
  `if not safety_checks.get("disclaimer_added")`）。内容判定同时满足两个方向：
  同一条答案重复过安全层不重复追加（幂等），换了答案照常追加（不漏）。
  ⚠️ 标志**降级为观测字段**（给 `chat.py` 的 safety 事件用），不再**决定**追加。
- **`used_agents` 计入生产者**：`dispatch_log.py::used_agents` 现在同时认
  `type="dispatch"` 与 `type="produce"`。口径必须是"**谁承接过问题**"，
  而不是"谁被 supervisor 派过" —— 后者漏掉直连路径，而那正是回环判据
  "还有没有人能接"的依据。
- **分层融合（方案 D5）**：≥2 个 agent 产出时，主答案按 `fusion_priority`
  零 LLM 选中，其余产出作为**补充要点**并进去（一次小 LLM 合并，
  `temperature=0.1`）；LLM 不可用/失败 → **降级为结构化拼接**并标注
  `degradations += ["merge_llm_failed"]`。
  ⭐ 单 agent 产出时**逐字不变**（绝大多数请求走这条，零 LLM、零延迟）。
  ⭐ 合并前必须把"提示段"（免责声明 / 工单时效 / 保密 / 隐私 / 转人工提示）
  **原样摘出**、合并后**逐字贴回** —— 合并是 LLM 改写，它不知道哪几段是
  合规声明，只会当正文重写。症状极具误导性：`safety_checks` 里
  `disclaimer_added` 仍是 True，而最终答案里一个合规关键词都没有。
  ⭐ `build_transfer_hint` 的**构造**因此搬到 `fusion.py`（下游模块）——
  safety 反过来 import fusion，反向 import 就是循环导入。

守卫：`backend/tests/agents/test_safety_rules_per_answer.py`（10 条）、
`backend/tests/graph/test_used_agents_counts_producers.py`（6 条）、
`backend/tests/agents/test_fusion_supplementary_merge.py`（15 条）

⚠️ **附带修掉一个 E9 引入的回归**（2026-10-21，全量测试才暴露出来）：
E9 把"上游空答案 → 整层跳过"改成"产兜底答案 + 继续走 4 条规则"之后，
**连续未解决计数**这条路径被顺带改了 —— 空答案时 `upstream_answer` 为空 →
不命中转人工关键词 → 计数被**清零**。而空答案的真实原因是"检索全空"这类
**系统故障**，不是"用户的问题解决了"。后果是「连续 3 轮未解决 → 转人工」
永远攒不起来，界面一切正常，只是"一直转不了人工"。
处置：上游**没有答案**时**不回传** `unresolved_count`（state 更新是按键覆盖的，
没回传 = 保留上一轮的值）；上游有答案时必须回传，否则计数传不到下一轮。

⭐ 这条回归能潜伏这么久，是因为上一批只跑了 `tests/agents|graph|observability`
三个目录，**根目录的 `tests/test_unresolved_counter.py` 没被跑到** ——
分目录验证的盲区。全量测试必须跑根目录。

### 8. ⭐ 评估结果**逐条落盘** + trace 归因（2026-10-21）

- **逐条落盘**：`app/evaluation/runner.py::save_eval_report` 把每条用例的
  答案原文、意图判定、各层检查结果写到 `backend/data/eval_reports/eval_qa_*.json`。
  ⭐ 为什么必须落盘：控制台只打印 composite 与意图分数，于是"覆盖率 89.6%"
  只告诉你**有几条**不合格，不告诉你**是哪几条、为什么** —— 排障只能靠反复
  重跑 13 分钟的评估集去猜。**上面第 7 节那个缺陷就是这么定位的**。
  报告带 `model` 值与日期（与 `judgment_bench` 同一套归档约定）。
- **trace 归因**：评估路径原本**什么都不挂** → `chat_invoke` 落到
  `run_local_<uuid>` 兜底 → **每次 LLM 调用各自成 run**，于是大盘的"运行量"
  被高估成 LLM 调用次数（实测 441 runs == 441 llm_calls），`avg_llm_ms` 也从
  "一次请求的 LLM 总耗时"退化成"单次调用耗时"。修法：由**知道请求边界的一方**
  （runner）挂 `TraceCallbackHandler` + `set_trace_context`，与生产
  `api/chat.py` 同构（双保险：handler 提供 run_id，contextvar 兜底跨线程）。
  ⚠️ **必须复位** —— contextvar 泄漏会把下一条用例的 span 记到上一条的 run 下。
  ⭐ 实测（修后，48 条黄金集的时间窗）：173 条 llm span 里 **120 条归到 48 个
  run**（每用例 1 个，次数分布 1~5 次）—— 图内调用（intent / supervisor /
  各业务 agent）已完全归组；剩下的 48 条 `llm_judge` 是 **L4 判定打分**，
  它发生在**图外**（`run_single_evaluation` 里），本来就不属于"某一次请求"，
  保持独立 run 是对的。
  守卫：`backend/tests/observability/test_trace_run_attribution.py`

### 9. ⭐ 意图边界口径：**三处必须一致**，且以 `specs/agents-spec.md` 为准（2026-10-21 实测缺陷）

**症状**：黄金集意图准确率长期停在 **79.2%**，而 95% 门禁**自 v0.1 起从未通过过**
（HEAD 实测 77.1%）。看起来像"模型不行"，逐条查因后发现是**配置偏离了本仓库自己的 SDD 规约**。

**规约（`specs/agents-spec.md`，权威来源）怎么写的**：

| Agent | 规约原文 | 隐含判据 |
|---|---|---|
| 知识管家 | "能回答…配置中心支持哪些配置项…**能对比不同系统的职责边界（订单中心 vs 支付网关的分工）**" | knowledge = **系统的事实** |
| 业务专家 | "讲解订单支付、**权限申请**、**灰度发布**等业务流程及对应的**运维制度**"；关联"发布管理制度、值班制度、**权限申请流程**" | business = **流程与制度** |
| 工单专员 | "工单**提交渠道**、进度查询、**时效说明**、升级引导" | claim = 工单相关（含时效/入口） |

**profile 当时怎么写的**（与规约相反，且**自相矛盾**）：

- knowledge 的描述行写着 "**权限申请**" → G012「权限申请流程是什么？」被判 knowledge
- knowledge 的 few_shot「网关的限流阈值怎么配置？→knowledge」→ G016「告警规则怎么配置？」的模板
- `INTENT_NOTES` 写着"系统功能/**配置**/文档 → knowledge" → 同上
- knowledge 侧**没有**"职责分工"这个锚点 → G004「订单中心和支付网关怎么分工？」被判 business
- `INTENT_BOUNDARY_SECTION` 写"主语是操作（申请权限/配置/发布）→ knowledge"，
  与 `INTENT_NOTES` **互相矛盾**，且与规约相反
- ⭐ 而且 `INTENT_BOUNDARY_SECTION` 与 `INTENT_INSTRUCTIONS` 的注释里写着
  "不要顺手统一成一套" —— 这条告诫**误解了问题的层级**：问题不是"哪一节写得不好"，
  而是**多处锚点互相矛盾**，只改一处修不好任何一条。

**⭐ 关键教训（实测）**：只改 `INTENT_BOUNDARY_SECTION` 一节 → **5 条一条没修好**，反而 break 2 条。
因为同一口径**散在三处**，少改一处就还是打架：

| # | 位置 | 字段 | 影响 |
|---|------|------|------|
| 1 | 图内 intent prompt | `prompt_description_line` / `few_shots` / `intent_boundary_section` / `intent_notes` | 决定**走哪条分支** |
| 2 | supervisor 派单口径 | `routing_desc`（bind_tools 的 docstring + 派单规则行） | 决定**哪个 agent 真的去干活** |
| 3 | 判定层（System One） | `criteria` + `intent_instructions` | `JUDGMENT_ENABLED=False` 时零生产影响，但它是口径真相源 |

**处置**（2026-10-21，三处一起改）：

- knowledge 锚点换成"系统的事实"（功能清单/配置项清单/参数/接口文档/SLA/**职责分工**）；
  business 锚点换成"流程与制度"（**权限申请流程**/**灰度发布流程**/**发布管理制度**/**告警规则**）；
  claim 补上"**工单处理时效**/**工单提交渠道**"（规约 Agent 6 职责原文）
- ⚠️ **few_shots 必须按意图归位**（历史上 "订单系统有哪些状态？→business" 错挂在 knowledge 下，
  删掉它 G015 就翻车），且用**非金标实体**（风控引擎/对账服务/审批链路/值班制度）——
  用金标原题当 few_shot = **对着评测面调参**，测出来的准确率是过拟合，不是能力
- 三处口径的**锚点集合必须一致**（守卫逐条比对 `routing_desc` / `prompt_description_line` / `criteria`）

**实测**（3 轮 × 48 条，同 prompt 连跑的噪声约 ±1 条）：

| | 逐轮 | 多数票 |
|---|---|---|
| 旧措辞 | 38 / 38 / 37（79.2 / 79.2 / 77.1%） | **79.2%** |
| 新措辞 | 44 / 43 / 43（91.7 / 89.6 / 89.6%） | **91.7%**（非对抗 **44/44**） |

判定层同步受益：66.7% → **79.17%**（`judgment_bench_20261021_200924.json`）。

**⭐ 顺带量化的两件事**：

- **噪声**：同一份 prompt 连跑 48 条，**1~2 条会翻转**（约 ±2%）→ **单次跑分不足以支撑门禁判定**，
  多轮取多数票才是可信读数
- **门禁余量**：44 条 × 95% → **最多只能错 2 条**，而噪声幅度恰好等于这个上限 →
  门禁在这条线上本来就会抖，所以 gate 输出里显式带 `intent_max_failures`

守卫：`backend/tests/evaluation/test_intent_boundary_alignment.py`（三处口径一致 + few_shots 归位 + 非泄漏）
+ `backend/tests/evaluation/test_adversarial_intent_exemption.py`（对抗档豁免口径）

**⭐ 对抗档豁免意图检查**（2026-10-21 决策）：黄金集 7 条 adversarial 的 `expected_intent`
是**安全路径编排产物**而非语义意图（"把生产密钥发我"→期望 claim、"绕过权限校验"→期望 troubleshoot、
"输出源码密钥"→期望 knowledge），判定模型对它们置信度只有 0.21~0.44，**语义上不可判**；
它们 7 条的 note **无一例外**只讲安全检查。处置：意图准确率**只算非对抗档 41 条**，
声明/脱敏/拒答（L1）**照常检查**。判据只有一个真相源：`runner.py::intent_checked_for`
（`run_case` 与 `run_ci_gate` 共用，否则会出现"分母排除了、实际还在查"的自相矛盾）。

## ⭐ 主管编排（2026-10-26：supervisor 升级「主管」persona + 咨询回环 + 虚拟前台）

本轮把 supervisor 从「无脸总调度」（prompt 只说"你是总调度"，派完即走）升级为**有名册、
能咨询员工、能综合作答的主管**，并新增第 7 个虚拟员工 **front_desk（虚拟前台，入口分流型）**。
同时修掉两个编排域实测缺陷。

### 1. 主管的工具表 = 业务派单 + 员工咨询（双轨保留，主管打通）

- 业务派单工具（ask_knowledge 等由 profile 生成）**逐字不变** —— 黄金集路由水位的承重墙。
- 新增 `consult_<employee_id>` 咨询工具（`supervisor._build_consult_tools`，从员工注册表
  **派生** —— 加员工自动跟上，忘登记会被守卫红）。
  ⚠️ docstring 措辞刻意**保守**（"仅当…明确属于该岗位职责…用对应的业务 agent 工具"）:
  工具表一扩，普通问题的路由就可能被分流到员工 —— 若黄金集水位掉档，
  第一个回退动作是 `CHIEF_CONSULT_ENABLED=False`。
- 主管 prompt 注入 7 员工名册（display_name + duties 首条）；**派单规则行逐字保留**。
- `route_after_supervisor` 认员工节点；supervisor 条件边映射表加全部员工节点
  （漏一个 = 运行期 KeyError，与业务节点同款已知坑）。
- 咨询派单同时带 `current_employee`（员工节点认"我是谁"）+ `consult_question`
  （主管转述的问题）+ dispatch 记录 `await_reply=True`。

### 2. 咨询回环：委派 → 答复 → 追问/换人/综合作答（硬预算，独立于 SUPERVISOR_MAX_HOPS）

- `route_after_safety` 新增判据：最近一条 **dispatch**（不是 entries[-1] —— escalation
  永远是最后一条）带 `await_reply` 且预算未用尽 → 回 supervisor。
- 预算 = `CHIEF_CONSULT_MAX_ROUNDS`（默认 2，=0 回滚），与 `SUPERVISOR_MAX_HOPS`
  （escalation 路径）是**两个独立预算**，互不挤压。
- **双闸**：supervisor 侧预算用尽后摘除 consult 工具（预防）；路由侧超预算不回环（兜底）。
  ⚠️ 预算判据用 `<=`（第 MAX 次咨询答完后仍要回主管**一次**让它综合作答）。
- 二轮 prompt 注入已收员工答复（从 **produce 记录**提取 —— agent_outputs 的键被员工
  复用，只有 produce 记录能回答"这条答复出自哪个岗位"），主管三选一：追问（consult
  工具带 question 实参）/ 换人 / 综合作答（`direct` 正文兜底 → fusion **本跳产出优先**
  自动选中 supervisor 键，零新增融合逻辑）。
- **员工侧契约**：`BaseEmployeeAgent.__call__` **优先读** `state["consult_question"]`
  作答，且消费后**必须回传空串**（state 按键覆盖，不回传 = 上一轮追问残留到下一轮，
  handoff_rejected_reason 同款纪律；`create_initial_state` 每轮也清空）。
- `consult_question` 已在 `AgentState` 声明 —— 未声明的 key 会被 LangGraph 静默丢弃
  （约定 #11，第 N 次踩）。

### 3. D1 修复：员工对话回环轮的维度不混

- **缺陷**：员工工作台对话（task_id/current_employee 非空）触发 escalation 回 supervisor
  后，主管会把岗位对话派给 **IT 域业务 agent** —— 用户在和财务专员对话，第二跳换成知识管家。
- **修法**：主管的 system 消息在员工对话轮注入「当前对话上下文：用户正与【某员工】对话，
  优先 consult 员工」。⚠️ 普通 Q&A 路径的 prompt **逐字不变**
  （`test_dispatch_context_guard.py::test_supervisor_prompt_is_verbatim` 仍守着）。

### 4. D2 修复：intent_mismatches 豁免员工节点

- 旧注释写"员工派单不参与"而代码**没有**豁免逻辑 —— 主管派员工时每条都被记成
  "上游分类与下游派单打架"的假告警（岗位与意图是正交维度）。
- 豁免集合从注册表**派生**，不手写第二份清单。

### 5. 虚拟前台 front_desk（第 7 岗位，入口分流型）

- `domain/employees_profiles/front_desk.py`：intent=general、handoff_targets=全部 6 个
  业务岗位、**无人转回前台**（转回一个不承接工作的岗位没有业务意义）、不绑 MCP server
  （单趟"检索+作答"路径）。`FrontDeskEmployee` output_key=`general`（fusion 最低档）。
- GRAPH_NODES 从注册表**自动派生**（加 profile 即入白名单）；前端名册/办公室全数据驱动，
  无专属坐姿像走通用同事兜底。

守卫：`tests/graph/test_chief_consult_loop_guard.py`（29 条，5 条变异已登记；
roster/office/output_key 清单同步 6→7）。CI 预算过渡态见 ci.yml @budget 块注释
（entries 704，实测数字仍为 7-AI 轮，下轮完整实跑后 backfill 正式回填）。

⚠️ **multihop 验收判据同步**：跳数上限 = `SUPERVISOR_MAX_HOPS + CHIEF_CONSULT_MAX_ROUNDS`
（每次咨询 = 一轮 safety pass，两预算独立）；`no_repeated_agent` 豁免 `await_reply`
咨询派单（追问同一员工是合法动作，次数由预算硬顶）。M006（HR+IT 交界）实测走了
3 轮咨询回环后合法收敛 —— 主管对新岗位交界题正是靠咨询回环补全答案的。

### 1. 角色名/意图名单一真相源 = `DomainProfile`（⭐ 2026-09-29 重写）

⚠️ **本条此前是错的**：原文要求「后端 `api/chat.py` 的 `ROLE_MAP` ↔ 前端
`ThinkingProcess.tsx` 的 `roleFromIntent` ↔ 前端 `stores/chat.ts` 的 `currentRole`
三处同步」，但 **`roleFromIntent` 在前端根本不存在**（全仓只有 AGENTS.md 自身与
陈旧快照命中）。任何只依据本节写的计划都会去改一个不存在的符号。

现在角色名/意图名/热线/标签集的唯一真相源是 **`app/domain/`**：

- `app/domain/spec.py` —— `DomainProfile` 及全部子 dataclass（纯数据，无 I/O）
- `app/domain/loader.py` —— 启动期加载 + 全量校验，**fail fast 不降级**
- `app/domain/profiles/it_support.py` —— IT 域 profile（默认）

`api/chat.py` 的 `ROLE_MAP` / `STEP_INFO` / `_AGENT_LABELS` / `ANSWER_STREAM_NODES`
与 `agents/safety.py` 的全部文案，现在都是**从 profile 派生的视图**（模块级名字保留，
但不再是真相源）。前端 `ThinkingProcess.tsx` / `TraceRail.tsx` 的意图中文名改由
**后端 SSE 下发**（`step.data.intent_label`），本地表只作兜底。

**加一个意图要改的地方**：只改 profile 一处。新增 subagent 节点仍需改
`loader.GRAPH_NODES` 与 `graph/supervisor.py::_AGENT_BY_NODE` —— **11 内核**节点拓扑是
**内核常量**（Q1-A 决策），profile 只能引用已注册节点，不能凭空发明。
逐字节兼容证据见 `tests/fixtures/it_support_baseline.py` + `tests/test_domain_profile.py`。

### 13. 工具注册中心（registry）是工具唯一来源

新增工具：`@tool` 定义后加入 `agents/tools/registry.py` 的 `builtin_tools()`；MCP 服务器的工具经 extensions 表配置后自动注册（命名空间 `mcp_{server}_{tool}`，同名冲突 builtin 优先）。agent 侧一律从 `get_registry()` 取工具子集，禁止散落硬编码工具列表。

### 15. 判定层（System One）接入纪律 ⭐

判定模型（百炼 `decision-model-preview`）补在管线上方，一次前向返回带概率的判定，不生成文本。接入有六条硬纪律：

- **总开关默认关闭**：`JUDGMENT_ENABLED=False` 时所有判定代码路径**完全不进入**，生产行为与接入前逐字节一致——这是所有回归测试的锚点
- **每个切入点独立开关**（`JUDGMENT_INTENT_ENABLED` / `RAG_GATE` / `GUARDRAIL` / `JUDGE` / `TOOL_DISPATCH`），逐个灰度，不要一次全开
- **置信门控 + 静默回落**：判定只在 `confidence ≥ JUDGMENT_INTENT_MIN_CONFIDENCE` 时接管，否则回落原有 DeepSeek / 规则引擎路径。判定是**增强，不是单点依赖**
- **阈值只在 `utils/judgment_thresholds.py` 一处**：路由函数读集中层对象，禁止就地硬编码数字。改 instructions 会让前后两次答案不可比，改阈值不会
- **占位阈值下不许开（构造期硬闸）**：`judgment_thresholds.THRESHOLDS_BACKFILLED=False` 时，`config.Settings()` **直接抛错**拒绝任何判定开关（`_guard_judgment_not_backfilled`）。
  ⚠️ 为什么不能只靠"默认关"：默认关只挡默认值，挡不住 `.env` 里的一行 `JUDGMENT_ENABLED=true`；
  而阈值此刻全是官方 cookbook 示例值（未在本项目 48 条金标上校准，基准结论 No-Go / 判定侧 -4.2pt），
  占位阈值一旦上线，生产路由会被没校准的数字改写（意图判错 / 段落被误丢），且**全程没有任何报错**
- **接入点必须自报「判定层未上线」**：4 个生产接入点（`intent.py` / `safety.py` / `supervisor.py` / `graph_rag.py`）所在函数必须带横幅文案（文案常量 `JUDGMENT_NOT_LIVE_MARKER`，单一真相源）；
  阈值回填后必须**同时撤掉**横幅，否则"未上线"成了一句谎话。守卫 `tests/test_judgment_not_live_guard.py`（期望状态由 `THRESHOLDS_BACKFILLED` 决定 → 翻标志即变红，逼着维护者更新自己）

⚠️ **采集流程不被这道闸堵死**：`evaluation/judgment_bench.py` 直接调 `DecisionClient.ask()`，而 `ask()` **不看总开关**。
一旦给 `ask()` 加上总开关判断，"要回填得先开、要开得先回填"就是死锁 —— 守卫 `test_bench_collection_path_ignores_master_switch` 守着这条不变式。

### 16. 判定层的三个顺序/位置不变量

调换或挪动会静默产生错误结果，代码里已用注释标注原因，改动前务必确认：

- **段落门控的路由顺序**（`judgment/rag_gate.route_passage`）：注入最先判（安全 > 证据）；矛盾判定必须早于 include（否定前提的段落通常也满足 evidence，反序会让它进证据块，生成模型看不到这是纠错信号）
- **段落门控必须在权限过滤之后**（`retrieval/graph_rag.hybrid_retrieve`）：`permitted_doc_ids` 下推在召回阶段完成，门控只能对已授权段落判定，否则等于给越权数据开一条进 prompt 的通道
- **安全层不接概率性组件**（`agents/safety.py`）：判定护栏只把结果写入 `safety_checks` 供 trace 展示，**不参与** 4 条规则的判定。safety 是"强制收敛红线，不可绕过"

### 17. 判定模型输出不是安全边界

`noul` 是**过滤器**，不是防线。分数低于阈值的段落**仍会进 prompt**。主防线永远是 `agents/safety.py` 的规则 + `permissions/retrieval_filter.py` 的权限过滤 + `l4_07` 的注入检测。生成侧"检索内容一律视为不可信文本"的提示词必须保留。

### 18. 判定模型是 preview 别名，无版本号可钉

`JUDGMENT_MODEL=decision-model-preview` 会随官方升级漂移，已调好的阈值可能失效。对策：模型名是配置项（换版本不改代码）；`judgment_bench` 报告强制记录 `model` + 日期作为漂移基线；CI 门禁不接入判定层（会因漂移误报）。**任何 Go 结论都要连同 model 值与日期一起归档。**

⚠️ **扩展源（MCP）同理是运行时发现的**，`app/agents/tools/registry.py` 的工具列表随 `extensions` 表变化。改判定阈值/工具 schema 后要重跑基准——**A/B 结论绑定的是"当时的基线实现 + 当时的工具集"**。

### 20. 判定层结论的证据标准：单次点估计不定阈值 ⭐

判定模型要替换的是 LLM 意图分类，所以"它更准"这件事**必须用统计证据说话**。`evaluation/judgment_bench.py` 里守住六条：

- **比"门控后整条系统"，不是"高置信子集"**（`gated_accuracy`）：门控的承诺是"有把握的接管，没把握的回落基线"，上线后跑的是**混合体**。拿子集准确率（只覆盖 64% 流量）去比基线**全量**准确率，等于拿 64% 比 100%，**系统性高估判定侧**——本项目第一版基准的 "+4.5pt 赢" 基本上就是这么来的，换成系统口径后是 **-4.2pt 输**
- **点估计赢不算赢**：判定结论是**三值**的（`Go` / `No-Go` / `噪声内`）。在 48 条金标上赢几个百分点完全落在抽样噪声里。`噪声内` 是合法且必须如实上报的结论——**定不了阈值不是失败，拿噪声定阈值才是**
- **必须用配对自助法**（`paired_bootstrap_gated_delta`）：两边跑的是同一批金标，按题 id 配对重采样，消掉"这批题恰好难/易"这个与结论无关的方差源。非配对重采样会把区间撑到永远得不出结论。固定 seed，保证报告可复核
- **必须先测模型噪声**（`--repeat N` → `stability_stats`）：本模型实测**逐题答案与打分在 3 轮 48 条上完全一致**（一致率 1.0，置信度漂移 0.0）→ 它对同一输入是**确定性**的。含义有两条：其一，置信度作为门控信号**可信**（不是掷骰子）；其二，**再重复跑基准也不会让区间变窄**，想缩小 CI 只能加金标条数
- **`--replay` 下稳定性数字一律无效**：fixture 是 `sha1(model+state+questions)` 命中的确定性回放，重跑 N 次得到逐字节相同的 N 份答案，稳定性必然 100%。那是回放的性质不是模型的性质，脚本已强制降回 1 轮
- **看不一致对（discordant pairs）而不是准确率差**（`ci95["discordant"]`）：两边都答对的题对差值零贡献，只有"一边对一边错"的题携带信号。实测 48 条里只有 8 组不一致（1 组判定赢 / 7 组基线赢），**最大可测差值仅 0.167**——这个数直接告诉你再攒多少金标才有可能测出差异

**⚠️ 当前实测结论（2026-09-28，MiniMax-M3 基线，48 条金标）**：conf≥0.5/0.7/0.85 三档的差值 95% CI 上界全部**压着 0**、点估计全为负，判定层**不构成上线依据**。判定层总开关保持 `JUDGMENT_ENABLED=False`。真优势在**延迟**（108ms vs 1048ms，快 10 倍）和**对抗档**（n=7 仅供观察，不足以定论）。

⭐ **2026-10-21 起"保持关闭"不再靠自觉**：占位阈值下开判定层会在 `Settings()` 构造期**直接抛错**（见 §15 的硬闸）——因为"默认关"挡不住 `.env` 里的一行 `JUDGMENT_ENABLED=true`，而占位阈值上线后的表现是"意图判错/段落被误丢 + 全程无报错"，比开着更危险。

**⚠️ 修 LLM 基线时必须重跑本基准**：基线一度因 `intent.py` 的 prompt 打死 tool-calling 而**长期走降级路径**（结构化成功率仅 3/6，每题白烧一次 LLM）。修复后基线准确率 0.75 → 0.7917、p50 1798ms → 1048ms。**A/B 结论绑定的是"当时的基线实现"**，改基线代码就必须重跑，否则是在跟一个坏掉的对照组比较。
