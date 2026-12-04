"""
================================================================
模块名: learn/__init__.py
作用: L0-L5 学习路线顶层入口(包级 seams 索引 + 设计原则)
级别: ⭐ L0-L5 课程总览
对应 SPEC: 2026 企业级 Agent+RAG 学习路线(LangChain/LangGraph 技术栈专属)

设计思路:
  1. 分层课程架构(L0 → L1 → L2 → L3 → L4 → L5):
     → L0 工业基线(已有): 9-Agent LangGraph 系统 + 混合检索 + 安全规则
     → L1 LangChain 核心筑基: LCEL / Runnable / Pydantic Parser / Document Loader
     → L2 生产级 RAG 全链路: 多级切片 / Retriever 优化 / Rerank / Lost in the Middle
     → L3 LangGraph 单智能体: ReAct / Plan-and-Solve / Self-Reflect / Checkpoint
     → L4 高阶生产: Agentic RAG / Multi-Agent / 缓存 / 限流 / 可观测 / 安全
     → L5 结构化判定: Choice / Noul / Score 判定原语 + 置信门控(离线可跑)

  2. TDD 方法论(Red → Green → Refactor, vertical slicing):
     → 每个 demo 是一个 vertical slice,严格 RED → GREEN → REFACTOR
     → 测试只测 pre-agreed seam(public API),不测私有实现
     → 禁止"先写实现后补测试"(那是 TAD 不是 TDD)
     → 禁止横向切片(先写完所有测试再写实现)
     → ⚠️ 反向也成立: 已有实现也不能长期缺测试, 那等于 demo 没真正接入

  3. 注释规范(每个模块顶部 docstring):
     → 1. 模块名 + 作用 + 级别
     → 2. 对应 SPEC 章节(便于学习者对照)
     → 3. 设计思路 1/2/3(为什么这样设计)
     → 4. LangChain/LangGraph 抽象映射
     → 5. 运行方式(便于独立学习)

学习路径建议:
  Day 1-2:   L1.01-L1.03 (LCEL 基础 + Pydantic)
  Day 3-4:   L1.04-L1.06 (Runnable 数据流 + Document Loader)
  Day 5-7:   L2.01-L2.03 (切片 + Retriever)
  Day 8-10:  L2.04-L2.07 (压缩 + Rerank + 混合 + Reorder)
  Day 11-13: L3.01-L3.04 (StateGraph + 三大范式)
  Day 14-16: L3.05-L3.08 (工具工程化 + Checkpoint + 防护 + 流式)
  Day 17-19: L4.01-L4.04 (Agentic RAG + 多跳 + Multi-Agent + 缓存)
  Day 20-22: L4.05-L4.07 (限流熔断 + 可观测 + 安全)
  Day 23-24: L5.01-L5.05 (判定原语 + 段落门控 + 置信门控)
================================================================
"""

__version__ = "1.1.0"
__all__ = [
    "l1_langchain_basics",
    "l2_rag_pipeline",
    "l3_single_agent",
    "l4_advanced",
    "l5_typed_judgment",
]
