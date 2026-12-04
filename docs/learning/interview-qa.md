# VRstaff 面试采分点速查表

> 按 LangChain / LangGraph 面试高频考点分类,每条标注对应 demo。

---

## 一、LangChain 核心原理(Q2.1-Q2.4)

### Q2.1 LangChain Chain 和原生 LLM 对话的区别?企业为什么不用裸 LLM?
**采分点**:
- Chain 组件化解耦、可复用可组合
- 支持检索/工具/解析联动
- 支持日志监控
- 适配复杂业务流程
- 裸 LLM 无法落地生产

**对应 demo**:[L1.01 ChatModel + Prompt](../../backend/app/learn/l1_langchain_basics/l1_01_chatmodel_and_prompt.py)

### Q2.1 LCEL 相比传统 SequentialChain 的生产优势?
**采分点**:
- 支持异步(ainvoke)
- 支持流式输出(stream)
- 中间结果可观测(LangSmith trace)
- 组件自由拼接(不写死顺序)
- 性能更高(官方主推)
- 适配高并发生产场景

**对应 demo**:[L1.02 LCEL 链式](../../backend/app/learn/l1_langchain_basics/l1_02_lcel_basics.py)

### Q2.3 Runnable 接口的核心作用?
**采分点**:
- 统一所有组件调用规范(invoke/stream/abatch)
- 组件无缝组合
- 统一异常处理
- 同步/异步/流式同一接口

**对应 demo**:[L1.02 LCEL 链式](../../backend/app/learn/l1_langchain_basics/l1_02_lcel_basics.py) / [L1.04 RunnablePassthrough](../../backend/app/learn/l1_langchain_basics/l1_04_runnable_passthrough.py)

### Q2.4 Document 对象的设计意义?
**采分点**:
- 标准化文档结构(page_content + metadata)
- 统一加载、切片、向量化流程
- 支持自定义元数据(author/team/tags)
- 适配多源文档接入

**对应 demo**:[L1.06 自定义 Document Loader](../../backend/app/learn/l1_langchain_basics/l1_06_custom_document_loader.py)

---

## 二、LangChain RAG 工程落地(Q2.2)

### Q LangChain RAG 如何解决 Lost in the Middle?
**采分点**:
- 上下文压缩
- 关键片段提取
- 动态 TopK
- 分层检索
- Rerank 精准排序
- 长文档摘要前置
- `LongContextReorder`(关键片段放首尾)

**对应 demo**:[L2.07 LongContextReorder](../../backend/app/learn/l2_rag_pipeline/l2_07_lost_in_middle_fix.py)

### Q LangChain 中 Retriever 有哪些优化方式?
**采分点**:
- 阈值过滤(similarity_score_threshold)
- 混合检索(MultiQueryRetriever)
- 多路召回 + RRF(EnsembleRetriever)
- 上下文检索(ContextualCompression)
- 问题改写(MultiQuery)
- 检索结果去重过滤

**对应 demo**:[L2.02 MultiQueryRetriever](../../backend/app/learn/l2_rag_pipeline/l2_02_multi_query_retriever.py) / [L2.03 阈值过滤](../../backend/app/learn/l2_rag_pipeline/l2_03_threshold_retriever.py) / [L2.04 上下文压缩](../../backend/app/learn/l2_rag_pipeline/l2_04_contextual_compression.py) / [L2.05 Rerank 集成](../../backend/app/learn/l2_rag_pipeline/l2_05_rerank_integration.py) / [L2.06 混合检索 + RRF](../../backend/app/learn/l2_rag_pipeline/l2_06_ensemble_hybrid.py)

### Q 如何基于 LangChain 实现结构化输出?
**采分点**:
- 绑定 Pydantic 模型(PydanticOutputParser)
- 使用 StructuredOutputParser
- 开启格式重试(with_retry)
- 异常兜底默认结构

**对应 demo**:[L1.03 Pydantic Parser](../../backend/app/learn/l1_langchain_basics/l1_03_pydantic_parser.py)

### Q LangChain RAG 生产环境常见报错与兜底?
**采分点**:
- 向量库连接超时 → 重试 + 降级到 BM25
- 检索为空 → 触发查询改写
- LLM 输出异常 → 兜底默认结构 + 日志
- Token 溢出 → 上下文压缩 / 截断

**对应 demo**:[L2.04 上下文压缩](../../backend/app/learn/l2_rag_pipeline/l2_04_contextual_compression.py) / [L4.04 缓存层](../../backend/app/learn/l4_advanced/l4_04_caching_layer.py) / [L4.05 限流熔断](../../backend/app/learn/l4_advanced/l4_05_rate_limit_circuit_breaker.py)

---

## 三、LangGraph 核心概念(Q3.1-Q3.2)

### Q3.1 LangGraph 和 LangChain Chain 的本质区别?
**采分点**:
- Chain:线性单向,无法循环、无法回溯、无法条件分支
- LangGraph:状态图模型,支持循环迭代、反思重试、多分支决策、断点续跑
- 适配所有复杂智能体场景

**对应 demo**:[L3.01 StateGraph 基础](../../backend/app/learn/l3_single_agent/l3_01_state_graph_basics.py)

### Q3.1 LangGraph 中 State 状态的作用?
**采分点**:
- 统一全局数据流转(messages / scratchpad / iteration_count)
- 存储对话历史、工具结果、中间推理过程
- 自定义状态精准控制数据流转
- 适配业务定制需求

**对应 demo**:[L3.02 ReAct Agent](../../backend/app/learn/l3_single_agent/l3_02_react_agent.py) / [L3.03 Plan-and-Solve](../../backend/app/learn/l3_single_agent/l3_03_plan_and_solve.py)

### Q3.1 Checkpoint 持久化原理与生产用途?
**采分点**:
- 保存每一步节点执行状态(State 序列化)
- 任务暂停 / 续跑 / 重试 / 故障恢复
- MemorySaver(进程内)/ SqliteSaver(持久化)/ PostgresSaver(分布式)
- thread_id 隔离不同会话
- 解决长任务中断丢失问题

**对应 demo**:[L3.06 Checkpoint 持久化](../../backend/app/learn/l3_single_agent/l3_06_checkpoint_memory.py)

### Q3.2 条件边、普通边的区别?
**采分点**:
- 普通边:固定跳转节点
- 条件边:根据状态动态判断下一步
- 用于工具调用判断、是否继续迭代、是否终止任务
- `should_continue` 路由函数设计

**对应 demo**:[L3.02 ReAct(should_continue 路由)](../../backend/app/learn/l3_single_agent/l3_02_react_agent.py) / [L3.07 死循环防护](../../backend/app/learn/l3_single_agent/l3_07_loop_protection.py)

---

## 四、LangGraph Agent 工程(Q3.2)

### Q LangGraph Agent 如何避免死循环、无限调用工具?
**采分点**:
- 设置最大迭代次数(RecursionLimit + iteration_count)
- 状态标记终止条件(verify_status)
- 工具结果有效性校验
- 重复请求拦截(query hash)
- 异常状态强制退出(give_up 节点)

**对应 demo**:[L3.07 死循环防护](../../backend/app/learn/l3_single_agent/l3_07_loop_protection.py)

### Q 如何用 LangGraph 实现 ReAct 智能体?
**采分点**:
- 思考节点:LLM 决定下一步动作(可能产生 tool_calls)
- 工具节点:ToolNode 执行工具调用
- 条件路由:should_continue 判断继续 / 结束
- 循环迭代直至任务完成
- 状态字段:messages / scratchpad / iteration_count

**对应 demo**:[L3.02 ReAct 智能体](../../backend/app/learn/l3_single_agent/l3_02_react_agent.py)

### Q LangGraph 多 Agent 协作怎么实现?
**采分点**:
- Supervisor 节点分发任务
- SubAgent 独立执行(独立 subgraph)
- 任务队列管控
- 状态局部隔离
- 执行结果汇总校验
- 失败兜底标记

**对应 demo**:[L4.03 Multi-Agent Supervisor](../../backend/app/learn/l4_advanced/l4_03_multi_agent_supervisor.py)

### Q LangGraph 生产环境如何做可观测?
**采分点**:
- 节点日志埋点(trace_node 装饰器)
- 状态快照记录(State snapshot)
- 每步耗时统计(P50/P99)
- 工具调用日志(成功率统计)
- 异常节点捕获上报
- LangSmith 集成(LangChain 官方 trace)

**对应 demo**:[L4.06 可观测性](../../backend/app/learn/l4_advanced/l4_06_observability.py)

---

## 五、Agentic RAG(Q4)

### Q 传统 RAG 和 LangGraph Agentic RAG 的核心差异?
**采分点**:
- 传统 RAG:一次性检索、静态链路、无思考决策
- Agentic RAG:动态决策检索,可判断是否需要检索 / 是否需要多跳 / 是否需要改写 / 是否需要二次检索
- 适配复杂业务问答

**对应 demo**:[L4.01 Agentic RAG](../../backend/app/learn/l4_advanced/l4_01_agentic_rag.py) / [L4.02 多跳检索](../../backend/app/learn/l4_advanced/l4_02_multi_hop_retrieval.py)

### Q Agentic RAG 完整执行链路?
**采分点**:
1. 用户问题输入,Agent 分析问题复杂度与信息缺失
2. 动态改写查询、生成多维度检索词
3. 多路检索 + Rerank 筛选有效信息
4. 判断信息是否充足,不足则再次检索
5. 整合信息、结构化生成答案
6. 自我反思校验答案真实性、完整性

**对应 demo**:[L4.01 Agentic RAG](../../backend/app/learn/l4_advanced/l4_01_agentic_rag.py)

### Q Agentic RAG 相比传统 RAG 的企业落地价值?
**采分点**:
- 大幅提升复杂问题准确率(经验 +20-40%)
- 减少人工干预
- 适配企业复杂知识库
- 支持推理类业务场景
- 可迭代优化效果

---

## 六、企业面试核心差异化(Q5)

| 技术栈 | 面试考察核心 | 高频追问点 | 对应 demo |
|--------|------------|----------|---------|
| LangChain | RAG 链路工程化、组件解耦、LCEL 规范、检索优化、结构化输出、异常兜底 | 如何提升召回率 / 如何解决幻觉 / 如何适配长文本 / 高并发优化 | L1.02 / L2.* / L4.04 |
| LangGraph | 状态流转、循环决策、工具容错、记忆持久化、多 Agent 编排、流程可控性 | 死循环治理 / 断点续跑 / 状态冲突 / 任务终止条件 / 多节点协同 | L3.* / L4.03 |
| Agentic RAG | Agentic RAG 动态检索、多跳推理、反思校验、全链路工程落地 | 效果指标提升 / 场景适配 / 性能开销 / 生产稳定性 | L4.01 / L4.02 |

---

## 七、2026 面试趋势

1. **去低代码化**:Coze / 百炼 / Dify 搭建已不是核心考点
2. **重状态 / 重流程**:LangGraph 状态机、循环逻辑、容错重试、断点续跑
3. **融合架构必考**:Agentic RAG 必须能讲清 LangGraph 驱动 RAG 的完整逻辑
4. **工程化优先**:不背概念,问排查 / 性能 / 异常 / 安全
5. **可量化落地**:优化前后指标差异(召回率 / 准确率 / 失败率)

---

## 速记口诀

- **LCEL** = `prompt | model | parser`(链式、统一接口)
- **RAG 三件套** = Embedding + Retrieval + Generation
- **多路融合** = RRF(k=60 平滑)
- **ReAct** = Thought → Action → Observation → loop
- **Plan-Solve** = 规划 → 执行 → 验证(预先规划)
- **Self-Reflect** = 生成 → 反思 → 修订(自检)
- **Agentic RAG** = 动态决策检索 + 多跳 + 反思校验
- **Supervisor** = 主控 Agent + SubAgent(独立 subgraph)