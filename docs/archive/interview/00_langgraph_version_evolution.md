# LangGraph 版本演进与生态拆分（Phase 0 实战记录）

> ⚠️ **归档：本文件描述 v1 架构**（20 节点多 agent 编排 / supervisor / 派单 / 判定层 / 意图分类），
> 已在切片 1–3 整体删除。**只作历史留档，不许照着改代码。**
> 当前架构见 `docs/architecture.md`；接手指南见 `AGENTS.md`；v1 架构全貌见 `docs/archive/legacy-orchestration.md`。

> 面试定位：这是"你用什么版本、为什么、升级踩过什么坑"的弹药库。
> 面试官考这个不是考背诵，而是考**你是否真的在真实项目里维护过依赖**。

## 1. 生态拆分时间线（必须能画出来）

```
2023    langchain 单体库（chain/agent/memory/retriever 全在一个包里）
  │
2024.01 LangChain 0.1 拆出 langchain-core（消息/Runnable/Prompt 等零依赖抽象）
  │     langchain-community 拆出（第三方集成）
  │
2024.05 langgraph 独立发布（0.x 系列：StateGraph + prebuilt 内嵌在 langgraph 里）
  │
2025.06 langgraph-checkpoint 拆出（Checkpointer 抽象, langgraph 本体不再自带）
  │     langgraph-checkpoint-sqlite / -postgres 作为独立 checkpointer 包
  │
2025.10 LangChain 1.0 + LangGraph 1.0 同期发布
        - langchain 移除全部 legacy：AgentExecutor / LLMChain / SequentialChain
        - 官方口径："agent 就是 graph"，LangChain 本体只留 create_agent 等高层封装
        - langgraph-prebuilt 拆出独立包（ToolNode / create_react_agent）
```

**本项目的版本迁移实录**（`backend/requirements.txt:12-19`）：

| 包 | 迁移前 | 迁移后 | 迁移动机 |
|---|---|---|---|
| langgraph | 0.2.76 | 1.2.12 | checkpoint/interrupt/prebuilt 新 API |
| langchain | 0.3.30 | 1.4.2 | 生态一致性（core 被拉到 1.x） |
| langchain-core | 0.3.86 | 1.6.5 | langgraph 1.x 硬依赖 core≥1.x |
| langchain-openai | 0.2.14 | 1.6.6 | 匹配 core 1.x |
| langgraph-checkpoint-sqlite | （未装） | 3.1.1 | Phase 3 SqliteSaver 持久化 |
| mcp | （未装） | 2.2.0 | MCP 工具生态（Phase 2） |
| structlog | （未装） | 25.x | P0-10 结构化日志设计依赖，此前从未装过 |

## 2. 高频面试题 + 采分点

### Q1: "为什么 LangChain 官方弃用了 AgentExecutor？"

**采分点（三层递进）**：
1. **表层**：AgentExecutor 是黑盒循环（while + max_iterations），循环逻辑、状态、重试都藏在类内部，用户无法插桩。
2. **中层**：生产 agent 需要的是**图**——显式的节点/边/状态/checkpoint/人工介入。AgentExecutor 无法表达"执行到一半暂停等用户回复"这类需求。
3. **深层**：LangChain 1.0 把 `create_agent` 直接建在 LangGraph 之上（`langchain.agents.factory` import 的是 `langgraph.prebuilt`），两条代码路径合一，降低维护成本。

**加分句**："我在项目里真实经历了这个迁移——diagnostic.py 原来用 create_tool_calling_agent + AgentExecutor（`app/agents/diagnostic.py` 旧版），升级 langchain 1.x 后 import 直接不存在了，我改写成 langgraph.prebuilt 的 create_react_agent，8 轮硬约束从 max_iterations 参数变成 recursion_limit 架构约束（每轮 = 模型节点+工具节点各一步，limit = 2N+3），GraphRecursionError 触发强制 give_up——约束从'参数配置'升级成了'图结构保证'，这是我认为更工程化的地方。"

### Q2: "langgraph-prebuilt 是什么？为什么要拆出去？"

**采分点**：
- 内容：ToolNode、create_react_agent（现 create_agent）、PrebuiltToolNode 等预制件。
- 拆包动机：**发布节奏解耦**——prebuilt 迭代快（跟随 langchain-core 的消息协议变化），checkpoint 抽象稳定。核心 graph 引擎不应被预制件的开发节奏绑架。
- 实操教训（真实踩坑）：langgraph 1.2.12 升级时，旧 langgraph-prebuilt 1.1.0 与新 langgraph 都向 `site-packages/langgraph/prebuilt/` 落文件，pip 解析顺序导致 `__init__.py` 丢失（目录只剩 2 个文件，`__file__=None` 变 namespace package），表现为 `ImportError: cannot import name 'create_react_agent' from 'langgraph.prebuilt' (unknown location)`。**修复：`pip install --force-reinstall --no-deps langgraph-prebuilt==1.1.0`**。排查手段：对比两个 dist-info 的 RECORD 清单（`langgraph-1.2.12.dist-info/RECORD` 里 0 个 prebuilt 文件 → prebuilt 归 langgraph-prebuilt 包所有）。

### Q3: "你项目的测试怎么处理'依赖真假'问题？"（测试工程考点）

**采分点**：`tests/conftest.py` 原实现是**无条件**往 sys.modules 塞 fake langchain/neo4j——装了真包也会被假包遮蔽（`if "langchain_core" not in sys.modules` 在 import 前永远为真）。我改成 `importlib.util.find_spec()` 探测：真依赖存在就不 stub，缺失才降级。**关键区分**：find_spec 只定位不执行（无副作用），`__import__` 会执行模块代码（有副作用）。

### Q4: "版本升级怎么保证不炸？"

**采分点（顺序不能乱）**：
1. 依赖面调查先行：`grep` 全库 import，确定真实使用面（本项目 app/ 只 import langchain_core + langchain_openai + 一处 langchain.agents → 迁移面极小）
2. 单独 PR/commit 只做升级，不混功能
3. 全量测试兜底 + 失败分类（API 移除 / 语义变化 / 环境问题）
4. 允许 skip 的只有"外部服务依赖"（Milvus 连不上跳过）和"显式占位实现"（RAGAS 真集成），其余必须修到绿

## 3. 本项目踩坑实录 → 追问链应对

**追问："升级 1.x 具体坏了什么？"**
→ 按因果链回答：
1. `from langchain.agents import create_tool_calling_agent, AgentExecutor` → ImportError（已移除）
2. 依赖性失败：langchain 1.4.2 内部 `from langgraph.prebuilt import ToolCallTransformer` → 因 prebuilt 安装损坏（见 Q2）二次爆炸
3. 语义性失败：真实 BM25 在单文档语料 IDF 为负（这个放检索篇细讲）
4. 隐性失败：conftest 假包遮蔽真包、learn/lN `__init__.py` 嵌套 docstring 语法错误被包级 ImportError 掩盖（`SyntaxError: invalid character '→'`——外层 docstring 被内层 `"""` 截断后，中文恰好是合法标识符，直到 `→` 才报错，报错行号远离真实病灶 22 行）

**追问："为什么不锁死旧版本不升级？"**
→ 三点：checkpoint/interrupt/HITL 是 2026 生产 agent 的标配能力，0.2 没有 interrupt 语义；生态兼容性（mcp SDK、langchain 1.x 新特性）向 1.x 集中；越晚升级破坏面越大。

## 4. 代码对照速查

| 概念 | 文件:位置 |
|---|---|
| 依赖 pin | backend/requirements.txt:9-19 |
| find_spec 探测式 stub | backend/tests/conftest.py:19-27 |
| create_react_agent 用法 | backend/app/agents/diagnostic.py:78-83 |
| recursion_limit 硬约束 | backend/app/agents/diagnostic.py:146-148 |
| GraphRecursionError → give_up | backend/app/agents/diagnostic.py:172-174 |
