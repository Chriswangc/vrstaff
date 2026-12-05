# ADR-0004：节点名与输出键是两套命名空间，必须分别声明

- **状态**：已采纳（2026-09-30）。**已被 [ADR-0005](0005-single-agent-kernel.md) 取代**（2026-12-05 规约落定，待实施）：
  本决策守的两套命名空间随多 agent 图一起消失；在重构切片 1 落地之前，本文描述的仍是运行中的事实。
- **影响范围**：`app/agents/base.py`、`app/agents/{knowledge,business,claim,troubleshoot,general}.py`、`app/graph/supervisor.py`、`app/agents/knowledge.py`
- **相关**：[ADR-0001](0001-retrieval-scope-must-be-explicit.md)、[ADR-0002](0002-diagnostic-tools-must-not-be-model-controlled.md)、`CONTEXT.md`

---

## 背景

架构巡查的候选 C 原写作"键名靠字符串手术推导"。深入核对后发现问题比报告说的更大 ——
**三套名字在流通，过去没有任何东西保证它们对得上**：

| 概念 | 取值 | 用途 |
|---|---|---|
| **图节点名** | `knowledge_agent` `business_agent` `troubleshooting` `claim_agent` `general_conversation` | `add_node()`、`ANSWER_STREAM_NODES`、`_AGENT_BY_NODE` |
| **`agent_outputs` 输出键** | `knowledge` `business` `troubleshoot` `claim` `general` `supervisor` `final` | agent 写入，`fusion_priority` 按序读取 |
| 两者之间的桥接 | `name.replace("_agent", "")` | 5 个里**错 2 个** |

推导错误的一对：

- `troubleshooting` → 推导得 `troubleshooting`，实写 `troubleshoot`（少个 `i`）
- `general_conversation` → 推导得 `general_conversation`，实写 `general`

## 三个缺陷，级别不同

### 1. 潜伏：桥接本身是错的

`BaseAgent.astream` 用上述推导取值。**但它从未被调用** —— 探针脚本
（真实 `StateGraph` + `astream_events`）证明 LangGraph 对普通对象节点
**只调 `__call__`**。所以键错配从未暴露。

它的兜底分支也永远不触发：`(result or {}).get("final_answer", "")`
里的 `final_answer` 键**全仓无人写入**（fusion 写的真键是 `"final"`）。

`knowledge.py` 的覆盖实现更误导：它"流式"的方式是先生成完整答案、
再按 4 字符切块 + `sleep(5ms)` —— 模拟流式。留着它会让人以为 TTFT 靠它，
进而想去删 `llm.py` 里真正撑起 `on_chat_model_stream` 的 `streaming=True`。

### 2. 活的：恢复轮把节点名当输出键

`DiagnosticGateAgent` 的恢复分支（`supervisor.py`）在重跑后**仍缺信息**时，
把追问写进 `agent_outputs[target_node]`，而 `target_node` 是**节点名**
`"troubleshooting"`。`fusion_priority` 里是 `"troubleshoot"` ——
**fusion 永远读不到**，用户在这条路径上只会拿到兜底文案。

这是活代码（HITL 恢复轮），不是潜伏问题。

### 3. 缺失的守卫

`fusion_priority` 与 `ANSWER_STREAM_NODES` 是两张独立的白名单，
分别用**输出键**和**节点名**，但**没有任何东西校验它们与 agent 的实际行为一致**。
将来新增一个 agent 只改一边，就会静默失效。

---

## 决定

### 1. 映射由 agent 自己声明

`BaseAgent.output_key: str = ""`，6 个会写 `agent_outputs` 的 agent 各自声明
（`knowledge` / `business` / `claim` / `troubleshoot` / `general` / `supervisor`）。
不写的（intent / entity / safety / fusion）留空。

**为什么放在 agent 旁边而不是集中注册表**：键是写它的那一方的责任。
把映射挪到集中表，正是当初 `replace()` 那个 bug 的成因 ——
知识离开使用点就会漂移。删除测试：如果 adapter 式的集中表被删，
复杂度不会消失（每个 agent 都要重新知道自己的键）。

### 2. 删掉 `astream`（两处）

`BaseAgent.astream` 与 `KnowledgeAgent.astream` 一并删除。
删除测试结论：**复杂度消失，生产字节级不变**。

同时把测试从"接口存在"翻转为"真 token 流式照常工作"
（`test_streaming_still_works_via_chat_model_stream`），并加反向断言防止它被加回来。

> 原来的 4 条测试是**假绿**的典型：`hasattr` + `inspect.getsource(...) 含 "yield"`
> 只能证明方法**存在**，不能证明它**被调用过**。

### 3. 恢复轮改用 `output_key`

新增 `_AGENT_CLASS_BY_NODE`（节点 → agent **类**）。`_AGENT_BY_NODE` 存的是
lambda，只给实例不给类，拿不到类属性 `output_key`。

### 4. 三条一致性守卫（`tests/test_agent_output_keys.py`）

- `fusion_priority` 里每个键都真的有 agent 写
- 反向：每个产答案的 agent，其 `output_key` 都在 `fusion_priority` 里
- `ANSWER_STREAM_NODES`（节点名）与已注册节点一一对应
- 节点名不得混进 `fusion_priority`

---

## 被否决的替代方案

- **把 `fusion_priority` 改成用节点名**：要改 6 个 agent 的输出键，
  并波及 `chat.py` 取 `final` 的逻辑，收益不抵风险。
- **把两套名字收敛成一套**：`ANSWER_STREAM_NODES` 回答"哪些节点产 token"，
  `fusion_priority` 回答"融合时按什么顺序取答案" —— 语义本就不同，
  强行统一会把图拓扑与数据键耦合。**保持两套 + 交叉校验**。
- **只修恢复轮的活 bug，保留 astream**：那是在给一条死路续命。

---

## 后果

- 死代码删除 25 行（`base.astream` 18 + `knowledge.astream` 13）。
- 恢复轮追问现在能被 fusion 读到 —— 修掉一个用户可见的 HITL 缺陷。
- 新增 agent 时若只改一边（漏声明 `output_key` / 漏进 `fusion_priority` / 漏进
  `ANSWER_STREAM_NODES`），三条守卫中至少有一条会红。
- `ANSWER_STREAM_NODES` 与 `fusion_priority` **仍是两套命名空间**，这是有意的；
  测试守的是它们的一致性，不是把它们合并。

## 尚未验证

- 恢复轮缺陷同样未端到端复现：证明它需要构造一个"恢复后仍缺信息"的真实
  会话。测试走的是 patch 后的 `DiagnosticGateAgent.__call__`，覆盖了键的写入，
  但**整条 SSE 链路**未跑通。
- WeKnora（ADR-0001）依旧未对真实 KB 复现。
