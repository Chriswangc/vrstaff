# LangChain / LangGraph 术语表

> 学习 VRstaff L1-L5 课程必备的术语速查。

---

## LangChain 核心术语

| 术语 | 解释 | 对应代码 / Demo |
|------|------|----------------|
| **Chain** | 链式调用,多个组件串联(`prompt \| llm \| parser`) | L1.02 |
| **LCEL** | LangChain Expression Language,用 `\|` 运算符组合组件 | L1.02 |
| **Runnable** | 统一接口协议,所有 LCEL 组件都实现 invoke/stream/ainvoke | L1.02 / L1.04 |
| **PromptTemplate** | 提示词模板,支持变量填充 | L1.01 |
| **ChatPromptTemplate** | 多角色消息模板(system/human/ai) | L1.01 |
| **OutputParser** | 把 LLM 输出解析为结构化数据 | L1.03 |
| **PydanticOutputParser** | 用 Pydantic BaseModel 解析 LLM 输出 | L1.03 |
| **with_retry** | Runnable 自动重试装饰器 | L1.03 |
| **RunnablePassthrough** | 占位节点,透传输入;`.assign()` 用于插入数据 | L1.04 |
| **RunnableParallel** | 并行执行多个 Runnable,合并结果 | L1.04 |
| **RunnableBranch** | 链内条件分支(类似 if-else) | L1.05 |
| **RunnableLambda** | 把任意 Python 函数包装为 Runnable | L1.05 |
| **Document** | LangChain 文档数据结构(page_content + metadata) | L1.06 |
| **BaseLoader** | 文档加载器抽象基类,子类实现 lazy_load | L1.06 |
| **Retriever** | 检索器抽象,返回 list[Document] | L2.* |
| **VectorStore** | 向量库抽象(LangChain `VectorStore`;本项目实现 = pgvector) | L2.02 / L2.06 |
| **RecursiveCharacterTextSplitter** | 递归切片器(按段落/句末/字符优先级) | L2.01 |
| **MarkdownHeaderTextSplitter** | 按 Markdown 标题切分 | L2.01 |
| **SemanticChunker** | 基于 embedding 相似度的语义切片 | L2.01 |
| **MultiQueryRetriever** | LLM 生成多 query 改写 | L2.02 |
| **ContextualCompressionRetriever** | 检索后压缩(LLMChainExtractor / EmbeddingsFilter) | L2.04 / L2.05 |
| **CrossEncoderReranker** | 跨编码器重排器(bge-reranker) | L2.05 |
| **EnsembleRetriever** | 多路融合检索器(支持 RRF) | L2.06 |
| **LongContextReorder** | 关键片段前置/后置,治 Lost in the Middle | L2.07 |
| **RRF** | Reciprocal Rank Fusion,多路排名融合算法 | L2.06 |
| **@tool** | LangChain 工具装饰器 | L3.05 |
| **StructuredTool** | 带 Pydantic schema 的工具 | L3.05 |
| **args_schema** | Pydantic BaseModel,定义工具参数结构 | L3.05 |
| **ToolNode** | LangGraph 预制节点,执行工具调用 | L3.02 |
| **AIMessage / HumanMessage / SystemMessage / ToolMessage** | LangChain 消息类型 | L1.01 / L3.02 |
| **tool_calls** | AIMessage 中的工具调用决策字段 | L3.02 |

---

## LangGraph 核心术语

| 术语 | 解释 | 对应代码 / Demo |
|------|------|----------------|
| **StateGraph** | 状态图,LangGraph 核心类 | L3.01 |
| **State** | TypedDict 定义的共享状态 | L3.01 |
| **Node** | 处理函数,接受 State 返回部分 State | L3.01 |
| **Edge** | 普通边:固定跳转 | L3.01 |
| **Conditional Edge** | 条件边:动态判断下一步 | L3.02 / L3.03 |
| **END** | 图终止节点常量 | L3.01 |
| **add_node / add_edge / add_conditional_edges** | 图构建 API | L3.01 |
| **set_entry_point** | 设置图入口节点 | L3.01 |
| **compile()** | 编译为可执行的 CompiledStateGraph | L3.01 |
| **graph.invoke(state)** | 同步执行图 | L3.01 |
| **graph.stream(state)** | 同步流式执行 | L3.08 |
| **graph.astream_events(v2)** | 异步事件流(监听 on_chat_model_stream) | L3.08 |
| **RecursionLimit** | LangGraph 最大递归次数限制 | L3.07 |
| **Checkpointer** | Checkpoint 持久化器 | L3.06 |
| **MemorySaver** | 进程内 Checkpointer | L3.06 |
| **SqliteSaver** | 持久化 Checkpointer(课程 demo 用它;**本项目生产用 `AsyncPostgresSaver`**) | L3.06 |
| **thread_id** | 会话 ID,Checkpoint 按此隔离 | L3.06 |
| **get_state(config)** | 获取当前 State 快照 | L3.06 |
| **ReAct** | Reasoning + Acting,思考 → 工具 → 观察循环 | L3.02 |
| **Plan-and-Solve** | 预先规划完整路径再逐步执行 | L3.03 |
| **Self-Reflect** | 生成 → 反思 → 修订循环 | L3.04 |
| **Agentic RAG** | LangGraph 状态机驱动动态 RAG | L4.01 |
| **Multi-Hop Retrieval** | 多跳检索,子问题拆解 + 并行检索 + 合并 | L4.02 |
| **Supervisor** | Multi-Agent 主控节点,分发任务 + 汇总结果 | L4.03 |
| **SubAgent** | Supervisor 下的子智能体(独立 subgraph) | L4.03 |

---

## L0 工业基线术语(VRstaff 特有)

| 术语 | 解释 | 对应模块 |
|------|------|----------|
| **领域包** | 一个垂类的全部声明：人设 / 知识 / 岗位 / 安规 / 工具 / 评测（换垂类 = 换包） | `packs/<id>/pack.yaml` |
| **3 节点图 流水线** | agent ⇄ tools → safety（合规层是唯一出口） | `kernel/graph.py` |
| **2 路混合检索** | 向量 + BM25 → RRF 融合 → bge-reranker 重排（图谱是**独立工具**，不参与融合） | `kernel/knowledge.py` |
| **合规层** | 随包声明的常驻条款 / 条件条款 / 脱敏 / 保密 / 转人工（**逐条对外答案**强制） | `kernel/safety.py` |
| **文档导入流水线** | parser → chunker → 向量化 → LLM 实体抽取入图谱 | `ingestion/ingest.py` |
| **权限三处同步** | PostgreSQL + pgvector 向量元数据 + Neo4j 三处权限元数据同步 | `permissions/` |
| **SSE 真流式** | `astream_events` 监听 `on_chat_model_stream` 事件 | `api/chat.py` |

---

## 工程化术语(L4)

| 术语 | 解释 | 对应代码 |
|------|------|----------|
| **TokenBucket** | 令牌桶限流算法 | L4.05 |
| **CircuitBreaker** | 熔断器模式(CLOSED / OPEN / HALF_OPEN) | L4.05 |
| **LRU Cache** | 最近最少使用缓存淘汰策略 | L4.04 |
| **TTL** | Time To Live,缓存过期时间 | L4.04 |
| **Prompt Injection** | 通过输入覆盖 LLM 指令的攻击 | L4.07 |
| **context escape** | 注入攻击尝试"逃出" context 边界 | L4.07 |
| **instruction_override** | 注入攻击尝试覆盖系统指令 | L4.07 |
| **LangSmith** | LangChain 官方 trace 服务 | L4.06 |
| **@traceable** | LangChain 自动 trace 装饰器 | L4.06 |
| **P50 / P99** | 50% / 99% 分位响应时间 | L4.06 |

---

## 速查对照

- **找 Runnable 例子** → L1.02 / L1.04 / L1.05
- **找 Retriever 例子** → L2.02 / L2.03 / L2.05 / L2.06
- **找 StateGraph 例子** → L3.01-L3.08
- **找 Multi-Agent 例子** → L4.03
- **找工程化例子** → L4.04 / L4.05 / L4.06 / L4.07

---

## 缩略词

- **RAG**:Retrieval-Augmented Generation(检索增强生成)
- **LCEL**:LangChain Expression Language
- **RRF**:Reciprocal Rank Fusion
- **P50/P99**:50th / 99th Percentile
- **TTL**:Time To Live
- **LLM**:Large Language Model
- **KB**:Knowledge Base
- **API**:Application Programming Interface
- **SSE**:Server-Sent Events
- **TDD**:Test-Driven Development
- **SSO**:Single Sign-On
- **RBAC**:Role-Based Access Control
- **ABAC**:Attribute-Based Access Control