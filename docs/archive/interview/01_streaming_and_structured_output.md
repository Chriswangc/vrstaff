# 流式与结构化输出（Phase 1 实战记录）

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> 面试定位：SSE/流式是 agent 产品的"门面考点"，结构化输出是"工程质量考点"。
> 两者都适合结合本项目真实代码讲，避免背书感。

## 1. 真流式 vs 假打字机（本项目最有说服力的故事）

**改造前的问题**（`app/api/chat.py` 旧版 249-262 行）：
graph 节点是同步 `llm.invoke()`——**整个节点跑完才返回**，此时答案已经完整存在
`final_answer` 里。所谓"流式"是把完整字符串按 1 字符切块 + `sleep(0.001)` 逐个推。
用户首字延迟 = LLM 全部生成时间（4-8s）+ 排队，一块都没省。

**改造后的架构**（`app/api/chat.py` → `_iter_graph_events`）：
```
graph.astream_events(version="v2")
  ├─ on_chat_model_stream  → 过滤 ANSWER_STREAM_NODES → 实时 yield token SSE
  └─ on_chain_end          → 节点输出 → step 事件（思考过程时间线，形状与旧版一致）
```
TTFT（Time-To-First-Token）从"整节点完成"提前到"LLM 吐出第一个 token"。

**采分点**：判断一个产品是不是真流式，看**首字延迟是随答案长度变化还是恒定**。
假打字机的"流式"只省了前端渲染节奏，没省后端等待。

## 2. 高频面试题

### Q1: SSE vs WebSocket，agent 对话怎么选？

| 维度 | SSE | WebSocket |
|---|---|---|
| 方向 | 服务端→客户端单向 | 全双工 |
| 协议 | 纯 HTTP（可过网关/CDN） | 独立协议（需 Upgrade，部分代理不支持） |
| 断线重连 | 浏览器 EventSource 自带 | 自己实现 |
| 认证 | 不能自定义 header（本项目 `?token=` fallback，`deps.py`） | 握手可带 header |

**采分点**：LLM 对话本质是"一次请求、流式响应"的单向场景，SSE 足够且更简单；
需要"服务端主动推多轮/打断推送"（如语音）才上 WebSocket。
加分：说明 `?token=` 的安全权衡——token 进 URL 可能进访问日志，生产可改
Cookie（HttpOnly）或短期一次性 ticket 换流。

### Q2: `llm.invoke()` 明明返回完整结果，你的 token 事件哪来的？

**采分点（这是 astream_events 的核心机制）**：
1. `ChatOpenAI(streaming=True)`（`app/utils/llm.py`）：`.invoke()` 内部改走
   流式 HTTP 端点，聚合 chunk 后返回——**返回值不变，但每个 chunk 触发
   `on_llm_new_token` 回调**。
2. LangGraph 节点内发起的 LLM 调用，回调被 graph 的 callback manager 捕获，
   `astream_events(v2)` 以 `on_chat_model_stream` 事件形式吐出，
   `event["metadata"]["langgraph_node"]` 标明事件发生在哪个节点。
3. 由此实现"节点代码零改动，流式事件直达 API 层"。

### Q3: 多个 Agent 都调 LLM，怎么防止意图识别的 JSON 混进回答区？

**采分点**：事件白名单 `ANSWER_STREAM_NODES`（`chat.py`）——只有 5 个业务节点
的 token 放行，intent/entity 的 LLM 输出是元数据（分类/实体），白名单外静默丢弃。
追问"为什么不用 tag 标记"：langgraph_node 元数据是框架自带的、零侵入；
tag 需要改每个 agent 的 invoke 调用，侵入大。Supervisor 重构后白名单改为
"当前活跃 subagent"即可平滑迁移。

### Q4: 流式输出 vs 后处理（安全层）冲突怎么办？（真实生产问题）

**场景**：LLM token 已经实时推给用户了，safety 合规层还要追加免责声明、
脱敏、甚至整体替换为转人工文案——**流式内容 ≠ 最终内容**。

**本项目方案**（`chat.py` 收尾逻辑）：
1. `final_answer.startswith(已推送文本)` → 只补发尾部增量（免责声明，秒级）
2. 中途被改写（脱敏改在中间/转人工整体替换）→ 发 `replace` 事件，前端整体换内容
（`stores/chat.ts` handleSSEEvent + `conversation.ts` replaceLastMessage）

**采分点**：这是"流式协议设计"里典型的**幂等性/一致性**问题——先推后改的
任何系统（含审核延迟、引用注入）都会遇到。讲出"前缀增量 + 全量替换兜底"
这个两级策略即可。

### Q5: with_structured_output vs json.loads，差在哪？

**对比**（`agents/intent.py` / `entity.py` 改造实录）：

| | json.loads + prompt 约定 | with_structured_output(Pydantic) |
|---|---|---|
| 约束位置 | prompt 里"求求你输出 JSON" | **function calling 协议层**（schema 强制） |
| 非法值处理 | 手工 try/except 降级 | Literal 枚举直接拒绝（重试/降级可控） |
| 字段类型 | 无校验（confidence 可能是字符串） | pydantic 类型系统 |
| 实现原理 | 靠模型自觉 | 模型被注入一个带 schema 的 tool，强制"调用"它 |

**关键深度**：with_structured_output 的机制是把 schema 注册为一个虚拟 tool，
LLM 的补全被约束为对该 tool 的结构化调用——**不是"解析它说了什么"，而是
"它只能按 schema 说"**。

**降级设计**：结构化调用失败（网络/模型不支持）→ 降级回 json.loads 路径
（`intent.py` 的 try/except 两级结构）——生产系统永远要留一条路。

### Q6: 前端怎么实现"停止生成"？

**本项目方案**（`stores/chat.ts` + `api/client.ts`）：
`AbortController` + `fetch(signal)` → 浏览器中断连接 → 服务端 StreamingResponse
感知断连，生成器被关闭（GC）。AbortError 单独捕获（用户主动行为≠错误），
气泡补 `_已停止生成_` 标记。
**追问"后端会继续烧 token 吗"**：会，直到下一次 LLM chunk 写入断开的 socket
抛错才中断——真正即时停止需要服务端协作（Phase 3 的 checkpointer + 状态查询
可实现服务端取消）。

## 3. 追问链演练

> Q: 你的 SSE 是真流式吗？ → A: 事件驱动真流式 + 白名单过滤
> → 追问: 怎么证明？ → A: TTFT 不随答案长度变化；token 事件与 on_chat_model_stream 一一对应
> → 追问: 断线了怎么办？ → A: SSE 自动重连会丢上下文 → 我们按 conversation_id 落库，重连后拉历史（Phase 3 checkpoint 后可断点续传）
> → 追问: 安全层改写和流式怎么共存？ → A: 前缀增量 + replace 兜底两级策略

## 4. 代码对照速查

| 概念 | 文件:位置 |
|---|---|
| streaming=True 的原因 | backend/app/utils/llm.py:41-52 |
| 事件迭代器（两路分发） | backend/app/api/chat.py:120-180 `_iter_graph_events` |
| token 白名单 | backend/app/api/chat.py:76-84 `ANSWER_STREAM_NODES` |
| 前缀增量 + replace | backend/app/api/chat.py:250-270 |
| 结构化输出 + 降级 | backend/app/agents/intent.py:__call__ / entity.py:__call__ |
| 前端停止生成 | frontend/src/stores/chat.ts:stopGeneration / api/client.ts:fetchStream |
