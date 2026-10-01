"""
================================================================
模块名: l3_single_agent/__init__.py
作用: L3 LangGraph 单智能体工程 — Seams 索引
级别: L3 LangGraph 单智能体工程
对应 SPEC: 1.2 企业进阶实战 → LangGraph 单智能体工程开发
对应面试题: Q3.1-Q3.2 LangGraph 核心概念 / Q4.2 ReAct 范式

================================================================
⭐ Seams 定义(TDD 测试目标 + 用户签字 gate)
================================================================

【Seam 1】 l3_01_state_graph_basics.py — StateGraph 最小示例
  Public API:
    def build_greeting_graph() -> CompiledStateGraph:
        最小图: greeting → respond → END
    def run_greeting(name: str) -> str:
        运行图,返回问候语
  核心抽象: StateGraph、add_node、add_edge、END
  面试采分点: 节点/边/状态基础;区别于 Chain 线性

【Seam 2】 l3_02_react_agent.py — ReAct 完整实现
  Public API:
    def build_react_graph() -> CompiledStateGraph:
        ReAct 图: think → (tool? | respond) → loop
    def run_react(query: str, thread_id: str | None = None) -> dict:
        运行 ReAct,返回 {trace: [...], final_answer: str}
  核心抽象: 思考节点 + 工具节点 + 条件路由
  面试采分点: ReAct 循环机制;何时调用工具 vs 直接回答
  TDD 关键断言: mock tool 被调用 + final_answer 非空

【Seam 3】 l3_03_plan_and_solve.py — Plan-and-Solve 范式
  Public API:
    def build_plan_solve_graph() -> CompiledStateGraph:
        plan → execute → verify 三阶段图
    def run_plan_solve(task: str) -> dict:
        返回 {plan: list[str], step_results: list, verify_status: bool}
  核心抽象: Plan 节点 + Execute 节点 + Verify 节点
  面试采分点: 与 ReAct 区别(预先规划 vs 边走边想)
  TDD 关键断言: plan 步骤数 ≥ 3 + verify_status 被设置

【Seam 4】 l3_04_self_reflect.py — Self-Reflect 范式
  Public API:
    def build_self_reflect_graph() -> CompiledStateGraph:
        generate → reflect → revise 循环图
    def run_self_reflect(question: str, max_revisions: int = 3) -> dict:
        返回 {draft: list[v1/v2/v3], reflections: list, final: str}
  核心抽象: Generate 节点 + Reflect 节点 + Revise 节点
  面试采分点: 反思依据怎么写;何时达到 max_revisions
  TDD 关键断言: draft 长度 ≥ 2(反思重写 1+ 次)

【Seam 5】 l3_05_tool_engineering.py — 工具工程化(@tool + Pydantic schema)
  Public API:
    @tool(name="search_kb")
    def search_kb(query: str) -> str:
        搜索知识库
    @tool(name="get_ticket", args_schema=TicketArgs)
    def get_ticket(ticket_id: str) -> dict:
        查询工单状态
    def build_tool_registry() -> list[Tool]:
        返回所有工具列表
  核心抽象: @tool、StructuredTool、args_schema=Pydantic BaseModel
  面试采分点: 参数校验/权限控制/执行日志
  TDD 关键断言: tool.name 正确 + args_schema 校验失败抛 ValidationError

【Seam 6】 l3_06_checkpoint_memory.py — Checkpoint 持久化
  Public API:
    def build_react_graph_with_checkpoint() -> CompiledStateGraph:
        带 MemorySaver 的 ReAct 图
    def resume_thread(thread_id: str, new_input: dict) -> dict:
        从 checkpoint 恢复,继续执行
  核心抽象: MemorySaver、SqliteSaver、thread_id
  面试采分点: 断点续跑原理;State 序列化
  TDD 关键断言: 同 thread_id 第二次调用,iteration_count 不从 0 开始

【Seam 7】 l3_07_loop_protection.py — 死循环防护
  Public API:
    def build_protected_graph(max_iter: int = 5) -> CompiledStateGraph:
        带 RecursionLimit 的图
    def run_protected(query: str) -> dict:
        返回 {iterations: int, terminated_reason: str}
  核心抽象: RecursionLimit、iteration_count 终止条件、重复请求拦截
  面试采分点: 死循环治理;should_continue 函数设计
  TDD 关键断言: 故意构造循环 → 验证被拦截,terminated_reason="max_iter"

【Seam 8】 l3_08_async_streaming.py — 真流式 astream_events
  Public API:
    async def stream_react(query: str) -> AsyncIterator[dict]:
        逐事件 yield {event_type, data}
    async def collect_events(graph, input) -> list[dict]:
        收集所有事件用于测试
  核心抽象: astream_events(version="v2")、on_chat_model_stream 监听
  面试采分点: 流式 vs 批量;前端 TTFT 优化
  TDD 关键断言: 至少收到 on_chat_model_stream 事件

================================================================
TDD 工作流
================================================================

每个 demo 严格遵循:
  RED:   tests/learn_l3/test_<demo>.py 写一个失败测试
  GREEN: app/learn/l3_single_agent/<demo>.py 写最少实现
  REFACTOR: 加中文 docstring + State 设计说明

mock 准则:
  - mock tools (conftest.py) — search_kb/get_ticket 返回固定结果
  - mock checkpointer (conftest.py) — MemorySaver 简化版
  - 用 spy 检查 mock tool 是否被调用(L3.02)
  - 用 thread_id 验证 Checkpoint 继承(L3.06)

================================================================
"""
