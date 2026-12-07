# LangGraph 编排与多智能体（Phase 3 实战记录 — 核心弹药库）

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> 面试定位：LangGraph 是 2026 agent 岗位**权重最高的考点**。本篇覆盖
> StateGraph/条件边/checkpoint/interrupt/Supervisor 全链路，每题都对应
> 本项目真实代码与真实踩坑。

## 1. 编排架构升级：静态路由 → LLM Supervisor

**改造前**（旧 `router.py: route_after_entity`）：
```python
agent_map = {"knowledge": "knowledge_agent", "business": "business_agent", ...}
return agent_map.get(intent, "knowledge_agent")   # 意图分类的硬映射
```
意图分类 Agent 的 6 路输出 → 静态 dict → 分支。**路由正确率 = 意图分类准确率**，
knowledge/business 边界靠 few-shot 硬抠。

**改造后**（`supervisor.py`）：每个 subagent 变成一个 **tool**，
`supervisor.bind_tools([ask_knowledge, ask_business, ask_troubleshoot, ask_claim])`，
LLM 读工具 description 做**语义路由**：
- 描述即路由：新 agent 只写 description，不改路由代码（开闭原则）
- 边界模糊场景（"这个报错同时涉及配置"）由语义理解兜住
- 无 tool_calls 时走**正文兜底**（`supervisor_decision="direct"`）处理无需查资料的边界请求，避免硬塞给知识管家。⚠️ 别答"有个 `answer_directly` 工具"——它曾被定义并写进派单 prompt，但**从未绑定进 `bind_tools`**，等于叫模型去调一个不存在的工具（指着一个不存在的工具喊话，比不喊更糟），已删除；边界闲聊实际由 `general_conversation` 节点经 `route_after_intent` 短路承接

**为什么保留 intent_recognition 节点**（追问必到）：
1. 闲聊/转人工短路省一次 supervisor LLM 调用（成本控制）
2. role 事件/大盘统计/黄金评估集都依赖 intent 字段（可观测兼容）
3. supervisor 的静态降级需要它（LLM 失败时回退 intent→agent 映射）

⚠️ 但**员工路径**不走这条路：`task_id` 或 `current_employee` 非空时，intent 节点
**零 LLM 短路**，意图直接取 `EmployeeSpec.intent`（岗位自己声明的意图）。
实测那条路径原本跑 2 次 LLM，第 1 次（intent）的结果 **100% 被下游丢弃** ——
日志里两次调用都成功返回，一切看起来正常，只有延迟与账单知道真相。
⚠️ `EmployeeSpec.intent` **强制非空**（加载期就炸）：兜底推导会把"输出键名字"
误当"业务意图"，错配的症状是静默转错受理组。

**架构级红线**（面试必须主动讲）：所有业务路径强制收敛 `safety_compliance`
——4 条合规规则（免责声明/工单时效/脱敏/保密）不依赖 LLM，**调度可以动态，
合规必须静态收敛**。LLM 选择 subagent 时可能出错，但不可能绕过安全层。

## 1.5 回环 Supervisor：要不要第二跳，由谁决定？

> 这是本项目编排深化的核心，也是最能拉开差距的一题。大部分候选人会答
> "让 LLM 自己判断够不够" —— **这个答案是错的**，而且错得有代表性。

**三段式分工**（`graph/escalation.py` + `graph/supervisor.py`）：

| 问题 | 谁来答 | 为什么 |
|---|---|---|
| **要不要第二跳** | 结构化判据（纯函数，不调 LLM） | 判据的成本必须是 0 |
| **第二跳叫谁** | supervisor 的 LLM | 语义路由是它的强项 |
| **能不能再跳** | 硬上限 `SUPERVISOR_MAX_HOPS` | 成本刹车 + 逃生舱 |

**为什么不交给 LLM 判断"够不够"**：模型无法知道自己是否已经答全 —— 它的"够了"
来自句子的流畅度，不是来自证据。后果是**每次都多跑一跳**，成本翻倍而收益随机。
真让它判，它会倾向于再查一轮。

**两条结构化信号**（都不需要额外调用模型）：
1. `unknown_citation` —— 答案引用了上下文里**不存在的编号** → 幻觉
2. `no_citation_with_evidence` —— 上下文有证据，答案**一个编号都没引** → 没落地

⚠️ `no_evidence`（压根没检索到）**不**作为升级理由：那是安全层转人工的职责，
不是"再查一轮"能解决的。

**⚠️ 判据必须读未经安全层改写的原文**（面试追问点）：
安全层追加的免责声明里含"联系运维"，而"联系运维"正是转人工关键词 ——
拿改写后的文本判定"未解决"，就会**自触发**：每次追加免责声明都变成
"需要再查一轮"。同一个坑在 `safety.py` 里已经踩过一次（那里是
"每次加免责声明都自我触发转人工"）。所以判定与改写必须分开留原文。

**第二跳必须换 agent**：supervisor 在第二跳把**已用过的** agent 从工具表里
摘掉。否则 LLM 很可能再挑同一个，"第二跳"只是把第一跳重跑一遍 ——
成本翻倍，答案一模一样，而 trace 里看着像"确实跑了两跳"。

**逃生舱**：`SUPERVISOR_MAX_HOPS=1` 时行为与本轮改造前**逐字一致**（单跳）。
出问题时改这一个变量即可回滚 —— 这也是"破坏性重构"敢做的前提。

**侧车三字段**（`AgentState` 只加这三个薄字段，不新增业务键）：
- `dispatch_log` —— 每一跳派了谁、为什么（跳数与已用 agent 都从它派生）
- `citations` —— 答案引用了哪几条检索证据（由 `agents/citation.py` 校验后回填）
- `degradations` —— 这次请求在哪些环节降级了

⚠️ LangGraph 会**静默丢弃**未在 `AgentState` 声明的 key —— 侧车漏声明 =
"回环判定整个消失"，而所有功能测试照样全绿。
⚠️ 节点返回 state 键时必须回传**完整列表**（更新是覆盖式的，只回传增量会清空历史）。

**⭐ 追问点：`agent_outputs` 是扁平 dict，输出键会被覆盖，答案还有归属吗？**

这是本项目一个真实存在的设计张力：`agent_outputs` 是**一个扁平 dict**，
而多个节点可以写**同一个键** —— 而且这不是意外，是**有意为之**：
五个数字员工（`it_support`/`hr_assistant`/`finance`/`sales`/`ops`/`researcher`）
复用 `fusion_priority` 里已有的 `knowledge`/`business` 键，因为 fusion
只认那几个键，员工写自己的新键就永远选不中。

代价是**覆盖是常态**：员工转交（handoff）时，接手人写的键与转交人**完全相同**
→ 覆盖 → 前一个答案静默消失。覆盖本身是对的（用户就该看到最终接手人的答案），
但"没人说得清答案是谁写的"是真的问题 —— 排查时看到 `agent_outputs["knowledge"]`，
分不清是知识管家写的、财务员工写的，还是转交后的 IT 员工写的。

**处置不是"禁止碰撞"**（那会推翻员工复用键的设计），而是**记录生产者**：
由**写答案的一方**自己记（`BaseAgent.with_producer`），而不是由派单方记 ——
派单方（supervisor）只覆盖"经它派出去"的路径，而**直连路由**与**员工路径**
都不经过它，派单方在那两条路上记不到，溯源就断在最需要溯源的地方。

于是 `dispatch_log` 里 `type="produce"` 的记录能回答"这个键被谁写过"，
`collisions()` 能回答"这个键被谁覆盖过"。
⚠️ 派单记录（`type="dispatch"`，装的是"派了谁"）与生产记录（`type="produce"`，
装的是"谁写的"）是**两次独立的事实** —— 只记一个，错位就永远看不见。
守卫：`tests/agents/test_output_key_producer_attribution.py`。

### 1.6 ⭐⭐ 回环带来的"作用域"陷阱：标志是整轮次的，答案是按跳的

**这是本项目踩过的一个真 bug，值得当作面试答法。**

**症状**：黄金集的"合规声明覆盖率"**偶发**掉到 89.6%（48 条里 5 条对外答案
一条声明都没有），而常规单跳路径**全绿**。覆盖率是"偶发"掉而不是稳定掉 ——
第一反应必然是"模型不稳定"。

**真因链**（四层，每层单独看都合理，所以很难一眼看出）：

1. 安全层的 4 条规则用**整轮次标志**判断"要不要追加声明"
   （`safety_checks["disclaimer_added"]`）—— 标志的作用域是**整轮次**；
2. 回环第二跳由**另一个 agent** 产出**新答案** —— 答案的作用域是**按跳**；
3. 新答案落在**优先级更高**的输出键上（`fusion_priority`：business > knowledge
   > troubleshoot > claim），于是融合层选中的正是这条**没声明**的新答案；
4. 而第二跳**根本没换人**：直连路由（省一次 LLM 往返的优化）**绕过**了
   supervisor，那条路径上没有"派单记录"，于是"已用过的 agent"算出来是**空集**，
   "第二跳必须换人"的过滤摘不掉任何工具 → LLM 重派同一个 agent →
   同一个输出键被新答案覆盖。

**修复要点（面试可讲的通用原则）**：

- **判定要挂在"被作用的对象"上，而不是"作用过几次"上**。
  把 `if not flag: answer += DISCLAIMER` 改成 `if DISCLAIMER not in answer` ——
  内容判定同时满足两个方向：同一条答案重复过不重复追加（幂等），
  换了答案照常追加（不漏）。标志**降级为观测字段**。
- **"已处理过谁"的口径要覆盖所有路径**。本项目里"已派过谁"只认 supervisor
  的派单记录，漏掉了直连路径 —— 而直连路径恰恰是**优化**引入的新路径。
  口径改成"**谁承接过问题**"（派单记录 + 生产记录）之后才闭合。
- **合并/改写类操作必须把提示段原样摘出再贴回**。LLM 改写正文时不知道
  哪几段是合规声明，只会当正文重写 —— 症状是 `safety_checks` 里
  `disclaimer_added` 还是 `True`，而最终答案里一个合规关键词都没有。

**为什么这类缺陷最难发现**：常规路径全绿、接口照常 200、界面上看不出异常，
只有把"覆盖率从 95.8% 掉到 89.6%"这种**逐条对照**做出来才看得见。
所以评估器必须**逐条落盘**（`backend/data/eval_reports/`），而不是只打印一个
汇总百分比 —— 只看汇总是排不出"是哪几条"的。

守卫：`tests/agents/test_safety_rules_per_answer.py`、
`tests/graph/test_used_agents_counts_producers.py`。

### 1.7 分层融合：主答案零 LLM，补充要点一次小 LLM

- **单 agent 产出** → 与改造前**逐字相同**（绝大多数请求走这条，零 LLM、零延迟）；
- **≥2 个 agent 产出** → 主答案按 `fusion_priority` 零 LLM 选中，
  其余产出作为**补充要点**并进去（一次小 LLM 合并，`temperature=0.1`）；
- **LLM 不可用/失败** → 降级为**结构化拼接**并标注 `degradations`。

⭐ 追问点："为什么不是每次都让 LLM 合并？"
→ 合并是**改写**，会丢事实、丢引用编号 `[n]`、丢合规声明；
所以合并前把提示段摘出、合并后逐字贴回，且失败必须降级而不是丢内容。

## 2. 高频面试题

### Q1: Supervisor vs Swarm vs 分层多智能体，怎么选？

| 模式 | 决策方式 | 适用 | 缺点 |
|---|---|---|---|
| **Supervisor** | 中心主控分发 | 职责边界清晰的领域分工 | 中心节点是瓶颈 |
| **Swarm/握手** | agent 间直接移交（handoff） | 客服转接类对话流 | 控制流分散，难审计 |
| **分层** | supervisor 树 | 大型复杂任务 | 层间通信成本 |

**本项目选择**：Supervisor（单跳 dispatcher 变体）。**主动讲 trade-off**：
supervisor 每多一跳 = 多一次 LLM 调用（延迟+成本翻倍），本场景 95% 请求
只需一个专业 agent，所以选**单跳**——选中即执行→安全→融合，多轮协作由
checkpoint 支撑的用户下一轮驱动。工程是折中，不是堆模式。

### Q2: checkpoint 是什么？短期记忆和长期记忆怎么分？

**三层记忆模型**（背下来）：
1. **线程内（短期）**：LangGraph checkpointer 按 thread_id 存图状态——
   本项目 `SqliteSaver`，thread_id = conversation_id（`router.py: get_checkpointer`）
2. **跨线程（长期）**：Store API（语义记忆/用户画像）——本项目诊断记忆
   写入向量库（`diagnostic_memory.py`），下次故障 `search_kb` 命中即复用
3. **模型外置**：SQLite conversations 表（产品层历史展示）与 checkpoint 并存

**改造实录**：多轮历史原来靠**前端每轮回传 history**（后端无状态，历史被
篡改/丢失的风险都在客户端）；现在 `compile(checkpointer=SqliteSaver)` +
`config={"configurable": {"thread_id": conversation_id}}`，输入只放本轮新消息，
`add_messages` reducer 自动追加。**前端 history 参数保留但只在无 checkpointer
时生效**（测试兼容路径）。

**追问"状态会不会跨轮污染"**：会，必须注意——`agent_outputs` 等非 reducer
字段是 last-value 语义，每轮节点重写即覆盖；但 `messages` 是 add_messages
只追加。**真实踩坑**：`supervisor_decision` 没在 AgentState schema 里声明时，
LangGraph **静默丢弃**节点返回的未知 key，条件边永远走 intent 兜底——
且不报错，只有路由结果不符合预期才暴露（`state.py:52-56` 注释即为此坑）。

### Q3: interrupt() 真 human-in-the-loop 怎么实现的？

**场景**：诊断 Agent 的人工工具（query_db/search_log）需要用户贴回执行结果。

**老实现的问题**：字符串标记 `[WAITING_FOR_USER_INPUT]` + 轮次推断——
"暂停"只存在于 agent 内存里，请求结束即失忆，用户贴回结果后上下文已断。

**新实现**（`supervisor.py: DiagnosticGateAgent` + `chat.py`）：
```
troubleshooting(诊断, 发现需要用户执行SQL)
  → diagnostic_gate: interrupt({"type": "diagnostic_waiting", "question": ...})
      → 图持久化挂起 (SqliteSaver), 进程崩溃也不丢
  → SSE 下发 interrupt 事件 (chat.py: get_state().tasks[].interrupts)
  → 用户回复 → chat.py 检测挂起态 → Command(resume=用户回复) 重新拉起图
  → interrupt() 在重执行时返回回复值 → 带补充重诊断 → 安全层 → END
```

**深度采分点（面试官最爱）**：
- **为什么 interrupt 放独立 gate 节点**：LangGraph 恢复时**重执行整个节点**。
  把中断点从含副作用的业务节点拆出来，重跑的只是轻量 gate——
  业务节点（troubleshooting 的检索/LLM 调用）不会重复执行
- **防循环**：恢复后重诊断若仍缺信息，直接把追问作为本轮回答（cap 一轮
  HITL），否则用户和 agent 会无限互相等待
- **成本**：挂起期间零 LLM 调用、零 API 连接——SSE 连接已断，状态在 DB 里

### Q4: 条件边和 reducer 各是什么？写一个例子

**reducer**（`state.py`）：`Annotated[Sequence[BaseMessage], add_messages]` —
节点返回的消息**追加**而非覆盖；未加 Annotated 的字段是 last-value 覆盖语义。
并行节点写同一 last-value 字段会冲突，用 reducer 才能合并。

**条件边**（`supervisor.py`）：节点返回的 state → 路由函数 → 节点名。
`route_after_supervisor` 读 `supervisor_decision` 决定下一个节点——
这就是"静态图 + 动态数据流"的精髓：**拓扑编译期确定，路由运行期决定**。

### Q5: 为什么 node 里的函数内 import 是坑？（真实踩坑两连）

1. **测试性**：`supervisor.py` 的 gate 恢复路径曾函数内 `import TroubleshootingAgent`
   → monkeypatch 模块属性无效 → 测试打到真实 LLM API（401）
2. **可替换性**：模块级引用让"替换实现"（fake/子类/配置化选择）成为
   setattr 一行事
3. **例外**：真正的循环依赖/重依赖惰性加载可以延迟导入，但要把 import
   本身做成模块级工厂函数（见 Phase 0 的 `get_llm` 间接层）

## 3. 追问链演练

> Q: 你的多智能体是真协作还是假协作？ → A: **可回环的 supervisor**（见 §1.5）——
> 单跳是默认，回环由结构化判据触发，硬上限 2 跳；主动讲 trade-off（95% 单 agent
> 场景 vs 多跳 LLM 成本）
> → 追问: 那 supervisor 比意图分类强在哪？ → A: 语义路由/开闭原则/组合调用，且意图分类保留做短路+降级
> → 追问: **那"要不要再查一轮"为什么不让 LLM 自己判断？** → A: 见 §1.5 ——
>   模型的"够了"来自句子流畅度不是证据，会导致每次都多跳一跳；
>   判据必须结构化、成本为 0，且**读原文**（安全层改写会自触发）
> → 追问: 出问题怎么回滚？ → A: `SUPERVISOR_MAX_HOPS=1` → 行为逐字退回单跳
> → 追问: 状态持久化用什么？ → A: SqliteSaver 单文件 + thread_id 会话隔离；讲 sync/async checkpointer 的选择权衡
> → 追问: 用户中途贴日志怎么续？ → A: interrupt + Command(resume) 全链路，讲 gate 节点的幂等设计
> → 追问: 恢复时权限字段过期怎么办？ → A: checkpoint 里是上一轮的 permitted_doc_ids — 诚实承认当前按挂起时刻权限执行，生产应恢复时重算并合并

## 4. 代码对照速查

| 概念 | 文件:位置 |
|---|---|
| 回环升级判据（纯函数，不调 LLM） | backend/app/graph/escalation.py |
| 侧车读写（跳数 / 已用 agent / 追加） | backend/app/graph/dispatch_log.py |
| supervisor LLM 工具选择 + 降级 | backend/app/graph/supervisor.py:SupervisorAgent.__call__ |
| 第二跳摘除已用 agent | backend/app/graph/supervisor.py:SupervisorAgent.__call__ |
| 条件边 route_after_supervisor | backend/app/graph/supervisor.py:route_after_supervisor |
| 条件边 route_after_safety（回环 vs 融合） | backend/app/graph/supervisor.py:route_after_safety |
| 直连路由 route_after_entity | backend/app/graph/supervisor.py:route_after_entity |
| 升级判定 + 引用校验 + 侧车回填 | backend/app/agents/safety.py:SafetyComplianceAgent.__call__ |
| 引用校验器（[n] 契约） | backend/app/agents/citation.py |
| 统一答案模板 + 无结果话术 | backend/app/agents/answer_prompt.py |
| DiagnosticGateAgent (interrupt) | backend/app/graph/supervisor.py:DiagnosticGateAgent |
| 图拓扑 + safety 强制收敛 | backend/app/graph/supervisor.py:build_supervisor_graph |
| 侧车字段声明 | backend/app/graph/state.py:AgentState |
| SqliteSaver 单例 | backend/app/graph/router.py |
| 多跳编排验收套件 | backend/app/evaluation/multihop.py |
| supervisor_decision schema 坑 | backend/app/graph/state.py:AgentState |
