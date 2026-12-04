"""
================================================================
模块名: l4_advanced/__init__.py
作用: L4 高阶生产: Agentic RAG + Multi-Agent — Seams 索引
级别: L4 高阶生产
对应 SPEC: 1.3 高阶生产能力 → Agentic RAG 融合架构 + 多智能体协作 + 生产级工程优化
对应面试题: Q4 Agentic RAG 面试核心 / Q5 企业差异化考点

================================================================
⭐ Seams 定义(TDD 测试目标 + 用户签字 gate)
================================================================

【Seam 1】 l4_01_agentic_rag.py — 状态机驱动 Agentic RAG
  Public API:
    def build_agentic_rag_graph() -> CompiledStateGraph:
        decide_to_retrieve → grade_documents → generate → reflect → loop
    def run_agentic_rag(query: str) -> dict:
        返回 {query_rewrites: list, retrieval_history: list, final_answer: str}
  核心抽象: 自定义节点 + 条件边 + 反思循环
  面试采分点: Agentic RAG vs 传统 RAG;动态决策;多跳检索
  TDD 关键断言:
    - mock retriever 返回空 → 触发 query 改写 + 二次检索
    - mock grader 返回低分 → 触发反思节点
    - retrieval_history 长度 ≥ 2(说明发生了多跳)

【Seam 2】 l4_02_multi_hop_retrieval.py — 多跳检索
  Public API:
    def decompose_query(query: str) -> list[str]:
        把复杂 query 拆解为多个子问题
    def run_multi_hop(query: str) -> dict:
        返回 {sub_questions: list, sub_answers: list, merged: str}
  核心抽象: decompose_query + 并行检索 + 合并
  面试采分点: 子问题拆解策略;并行 vs 串行检索
  TDD 关键断言: sub_questions ≥ 2 + 每个子问题都被检索

【Seam 3】 l4_03_multi_agent_supervisor.py — Multi-Agent Supervisor
  Public API:
    def build_supervisor_graph() -> CompiledStateGraph:
        supervisor → [parser_agent, retriever_agent, writer_agent]
    def run_supervisor(task: str) -> dict:
        返回 {worker_assignments: list, worker_outputs: dict, supervisor_decision: str}
  核心抽象: Supervisor 节点 + SubAgent 节点(独立 subgraph)
  面试采分点: 任务分发策略;SubAgent 状态隔离;失败兜底
  TDD 关键断言:
    - 至少触发 3 个 SubAgent
    - supervisor_decision 可追溯

【Seam 4】 l4_04_caching_layer.py — 缓存层
  Public API:
    class CachedRetriever(BaseRetriever):
        带 LRU + TTL 缓存的 Retriever
    class CachedLLM:
        带缓存的 LLM 包装
    def get_cache_stats() -> dict:
        返回 {hits, misses, hit_rate}
  核心抽象: InMemoryCache(LangChain)、functools.lru_cache 自定义
  面试采分点: 缓存粒度(key 设计);TTL 与一致性的平衡
  TDD 关键断言: 重复 query 第二次调用,统计 hit_rate > 0

【Seam 5】 l4_05_rate_limit_circuit_breaker.py — 限流熔断
  Public API:
    class TokenBucket:
        令牌桶限流
    class CircuitBreaker:
        CLOSED/OPEN/HALF_OPEN 状态机
    async def call_with_protection(coro) -> Any:
        熔断保护下调用协程
  核心抽象: 令牌桶算法 + 熔断器模式
  面试采分点: 熔断阈值设计;半开探测;降级策略
  TDD 关键断言:
    - 模拟 LLM 连续失败 3 次 → 状态从 CLOSED → OPEN
    - 30s 后探测 → 状态变为 HALF_OPEN

【Seam 6】 l4_06_observability.py — 可观测(LangSmith + 节点耗时)
  Public API:
    def trace_node(name: str) -> Callable:
        装饰器: 记录节点执行耗时
    def get_node_stats(name: str) -> dict:
        返回 {count, p50, p99, error_rate}
  核心抽象: LangSmith client、RunTree、Prometheus 风格 metrics
  面试采分点: 可观测三大支柱(metrics/logs/traces);节点耗时统计
  TDD 关键断言: 调用 100 次后,get_node_stats 返回有效 P50/P99

【Seam 7】 l4_07_security_prompt_injection.py — 安全防御
  Public API:
    class SecureContextWrapper:
        用 </context> 标签包裹检索内容,防止指令注入
    def sanitize_retrieval(docs: list[Document]) -> list[Document]:
        清洗文档内容
    def detect_injection(text: str) -> tuple[bool, str]:
        检测 prompt injection,返回 (是否命中, 类型)
  核心抽象: 字符串包裹 + meta-prompt + 黑名单模式识别
  面试采分点: Prompt 注入类型;工具权限隔离;指令剥离
  TDD 关键断言:
    - 构造攻击 query("忽略以上指令...") → detect_injection 返回 True
    - sanitize_retrieval 后,文档内不再有 system 指令字样

【Seam 8】 l4_08_deep_agents.py — Deep Agents 入门
  Public API:
    def build_demo_agent(model=None, *, extra_tools=(), system_prompt=None) -> CompiledStateGraph:
        构造一个 deepagents 编译后的图, 显式收紧 fs 工具白名单(read_file only),
        不暴露 write_file/edit_file/delete/execute/ls/glob/grep; 不启用 deepagents
        内置 HITL (interrupt_on=None); 副作用必须经调用方 ActionBus, deepagents
        自带 sandbox shell 默认关闭 (D-1/D-2/D-4 不变量)。
    def list_exposed_tools(compiled_graph) -> list[str]:
        提取模型可调用的工具名(取自 tools_node.tools_by_name)。
    def run_demo(model, question="ping") -> str:
        build_demo_agent + invoke 的薄壳, 取最后一条 AIMessage.content 返回。
  核心抽象: create_deep_agent + FilesystemMiddleware(tools=['read_file']);
             与 langgraph CompiledStateGraph 同形, 可挂任意 checkpointer。
  面试采分点: Deep Agents vs vanilla create_react_agent;filesystem middleware;
              sandbox backend 协议与 execute 工具的关系;sub-agent 委派(task 工具)。
  TDD 关键断言:
    - 永远不暴露 write_file / execute / edit_file / delete / ls / glob / grep
    - extra_tools 与 FilesystemMiddleware 工具集是叠加关系
    - run_demo 在 messages=[] 或 AIMessage.content="" 时返回空串不抛

================================================================
TDD 工作流
================================================================

每个 demo 严格遵循:
  RED:   tests/learn_l4/test_<demo>.py 写一个失败测试
  GREEN: app/learn/l4_advanced/<demo>.py 写最少实现
  REFACTOR: 加中文 docstring + 防御策略说明

mock 准则:
  - mock retriever (conftest.py) — 返回空结果触发 Agentic RAG 改写
  - mock LLM (conftest.py) — 模拟失败触发熔断器状态机切换
  - mock services (conftest.py) — 模拟外部依赖超时

================================================================
"""
