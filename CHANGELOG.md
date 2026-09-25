# Changelog

All notable changes to VRstaff will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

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
- L1-L4 全部按 **TDD(Red → Green → Refactor, vertical slicing)** 实施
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

- L0 工业基线:9-Agent LangGraph 系统
  - 意图识别 / 实体抽取 / 知识管家 / 业务专家 / 故障排查 / 工单专员 / 安全合规 / 答案融合 / 闲聊
- 三路混合检索:向量 + BM25 + 图谱(RRF 融合 + bge-reranker 重排)
- 文档导入流水线(PDF/DOCX/MD/TXT → 分块 → 向量化 → 实体抽取入图谱)
- 安全规则引擎(信息声明 / 工单时效 / 敏感信息脱敏 / 保密提示)
- 黄金评估集(48 cases + RAGAS)
- 权限系统(SQLite + ChromaDB + Neo4j 三处同步)
- 前端:首页大盘 / 对话 / 知识库 / 图谱 / 拓展 / 管理 6 视图
- SSE 真流式(`astream_events` 监听 `on_chat_model_stream`)

### Infrastructure

- Docker Compose(Neo4j + Infinity)
- `start.sh` 一键启动
- LLM:DeepSeek API(OpenAI SDK 兼容)
- Embedding/Rerank:BGE-M3 + bge-reranker-v2-m3(via Infinity)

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