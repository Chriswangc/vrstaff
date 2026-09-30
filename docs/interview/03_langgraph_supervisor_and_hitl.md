# LangGraph 编排与多智能体（Phase 3 实战记录 — 核心弹药库）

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

**架构级红线**（面试必须主动讲）：所有业务路径强制收敛 `safety_compliance`
——4 条合规规则（免责声明/工单时效/脱敏/保密）不依赖 LLM，**调度可以动态，
合规必须静态收敛**。LLM 选择 subagent 时可能出错，但不可能绕过安全层。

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

> Q: 你的多智能体是真协作还是假协作？ → A: dispatcher 模式单跳，主动讲 trade-off（95% 单 agent 场景 vs 多跳 LLM 成本）
> → 追问: 那 supervisor 比意图分类强在哪？ → A: 语义路由/开闭原则/组合调用，且意图分类保留做短路+降级
> → 追问: 状态持久化用什么？ → A: SqliteSaver 单文件 + thread_id 会话隔离；讲 sync/async checkpointer 的选择权衡
> → 追问: 用户中途贴日志怎么续？ → A: interrupt + Command(resume) 全链路，讲 gate 节点的幂等设计
> → 追问: 恢复时权限字段过期怎么办？ → A: checkpoint 里是上一轮的 permitted_doc_ids — 诚实承认当前按挂起时刻权限执行，生产应恢复时重算并合并

## 4. 代码对照速查

| 概念 | 文件:位置 |
|---|---|
| supervisor LLM 工具选择 + 降级 | backend/app/graph/supervisor.py:115-165 |
| 条件边 route_after_supervisor | backend/app/graph/supervisor.py:170-178 |
| DiagnosticGateAgent (interrupt) | backend/app/graph/supervisor.py:185-230 |
| 图拓扑 + safety 强制收敛 | backend/app/graph/supervisor.py:250-290 |
| SqliteSaver 单例 | backend/app/graph/router.py:44-63 |
| thread_id 会话隔离 | backend/app/api/chat.py:277-282 |
| 挂起检测 + interrupt 下发 | backend/app/api/chat.py:296-330 |
| Command(resume) 恢复 | backend/app/api/chat.py:255-262 |
| supervisor_decision schema 坑 | backend/app/graph/state.py:57-62 |
