# MCP 与工具工程（Phase 2 实战记录）

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> 面试定位：MCP 是 2025-2026 面试的**新贵考点**（能讲清楚协议细节的候选人极少），
> function calling 是 agent 岗位的**必考题**。本篇按"协议→工程→安全"三层组织。

## 1. MCP 协议三层考点

### Q1: MCP 是什么？解决什么问题？

**一句话**：Model Context Protocol 是 Anthropic 2024 年底开放的"模型↔工具/数据源"
标准化协议——**USB-C for AI**。之前每个应用接每个工具都要写一次胶水代码
（M×N 问题），MCP 把它变成 M+N：工具方实现一次 MCP server，所有 MCP host 都能用。

**协议核心概念（必须秒答）**：
- **三原语**：Tools（模型可调用）、Resources（可读取的上下文数据）、Prompts（模板）
- **传输层**：stdio（本地子进程，开发调试主流）/ Streamable HTTP（远程，取代旧 SSE 传输）
- **消息层**：JSON-RPC 2.0（`initialize` → `tools/list` → `tools/call`）

**本项目实证**（`app/retrieval/mcp_client.py`）：
- Phase 2 前：MCP 只被当成"第 5 路检索源"——写死 `tool_name: search`，
  本质是"披着 MCP 皮的一个 REST 调用"
- Phase 2 后：`list_mcp_tools()` 做 `tools/list` 动态发现，
  `call_mcp_tool()` 可调服务器上**任意**工具——这才用上了协议的能力

### Q2: stdio 和 SSE/HTTP 传输怎么选？

| | stdio | SSE / Streamable HTTP |
|---|---|---|
| 场景 | 本地工具（文件/数据库） | 远程共享服务 |
| 生命周期 | 每次调用 fork 子进程 | 常驻服务 |
| 安全面 | 子进程权限 = 宿主权限 | **需 SSRF 防护**（本项目 `_validate_url` 拦私网/云元数据） |
| 隔离 | 崩溃隔离 | 共享故障域 |

**采分点**：stdio 每调用一次起一个子进程 + initialize 握手，成本高——
生产上要做**连接复用/进程池**；本项目 Phase 2 保持"每次新建"是 demo 权衡，
面试可以主动指出这个 trade-off（诚实 > 吹嘘）。

### Q3: MCP 工具的 schema 怎么变成 LangChain 工具的？（工程核心）

**本项目数据流**（`mcp_client.py: _schema_to_args_model` + `mcp_tools_to_langchain`）：
```
MCP server tools/list
  → {name, description, inputSchema(JSON Schema)}
    → pydantic create_model() 动态建 args_schema
      → StructuredTool(name=mcp_{server}_{tool}, args_schema=...)
        → agent.bind_tools([tools])
          → LLM 看到的是 function calling schema
```

**采分点**：
1. **协议 schema 复用**：MCP inputSchema（JSON Schema）→ pydantic 模型 →
   function calling schema——三种"工具参数描述"互相转换，类型信息不丢失
2. **命名空间**：`mcp_{server_id}_{tool}` 前缀，多服务器同名工具共存
3. **双层降级**：服务器不可达 → 工具列表缺席（`mcp_tools_to_langchain` 返 []）；
   工具执行报错 → 返回 `[MCP 工具错误] xxx` 文本（LLM 能读、能换路，管线不炸）

## 2. Function Calling / 工具工程必考题

### Q4: function calling 的原理？LLM 真的"执行"了工具吗？

**标准答案**：没有。LLM 只输出**结构化的调用意图**（tool_name + JSON 参数），
真正的执行在应用层。完整循环：
```
messages + tools(schema) → LLM → AIMessage(tool_calls=[...])
  → 应用层执行真函数 → ToolMessage(result) → 回给 LLM → 直到无 tool_calls
```
**加分点**：这个循环本身就是 ReAct 的工业化形态——ReAct 论文里是
"Thought/Action/Observation"文本协议，function calling 把它升级成了
API 级结构化协议（不再靠正则解析 Action 行）。

### Q5: 工具的 description 有多重要？

**采分点**：LLM **只靠工具名+描述+参数描述来决定用不用、怎么用**——
description 是写给模型看的"检索索引"。
本项目例证（`registry.py: search_knowledge_tool`）：描述里写清
"三路混合检索/适用'查资料找文档'类问题/返回 top-5 片段"，
模型在多个工具间选择时靠的就是这段话的语义匹配。

**追问"工具太多怎么办"**：>20 个工具后选择准确率显著下降。
方案：RAG over tools（先检索相关工具再注入）、按 agent 角色分发工具子集
（本项目 Phase 3 supervisor 就是这么做的）、工具分组。

### Q6: 工具安全怎么做？（结合本项目四层防线）

1. **协议层**：MCP inputSchema 的 required/enum 约束参数空间
2. **代码层**：写操作拦截——`diagnostic_tools.py` 的 query_db 在代码里
   检查 DML 关键词（DROP/DELETE/UPDATE），**LLM 拒绝不了的事代码层兜住**
3. **网络层**：MCP SSE 远程 URL 的 SSRF 校验（`custom_api_client._validate_url`，
   拦 127.0.0.1/10.x/169.254.169.254 云元数据）
4. **爆炸半径**：工具错误返回文本而非抛异常——LLM 能看到错误并调整策略

## 3. 追问链演练

> Q: 你怎么接 MCP 的？ → A: 双身份——既是第 5 路检索源（dispatch_query），又是 agent 工具源（mcp_tools_to_langchain）
> → 追问: 工具怎么进 agent？ → A: registry 统一收集（builtin + MCP），bind_tools 注入
> → 追问: 两个服务器的同名工具？ → A: 命名空间前缀 mcp_{server}_{tool}，registry 层 builtin 优先去重
> → 追问: MCP 服务器挂了呢？ → A: 注册时降级为缺席 + 执行时错误文本化，管线不炸
> → 追问: stdio 每次调用都 fork 子进程，性能？ → A: 诚实承认 demo 未做连接池，生产应复用 session 或换 Streamable HTTP

## 4. 代码对照速查

| 概念 | 文件:位置 |
|---|---|
| tools/list 动态发现 | backend/app/retrieval/mcp_client.py:170-232 `list_mcp_tools` |
| 任意工具调用 | backend/app/retrieval/mcp_client.py:235-265 `call_mcp_tool` |
| JSON Schema → pydantic | backend/app/retrieval/mcp_client.py:272-297 |
| 命名空间 + 双层降级 | backend/app/retrieval/mcp_client.py:305-350 |
| 检索工具化 | backend/app/kernel/tools.py:194-272 `knowledge_search` |
| 统一注册中心 | backend/app/agents/tools/registry.py:110-128 `get_registry` |
| SQL 写操作拦截 | backend/app/agents/diagnostic_tools.py（_FORBIDDEN_DML_KEYWORDS） |
