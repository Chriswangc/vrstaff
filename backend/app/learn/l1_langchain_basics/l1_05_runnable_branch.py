"""
================================================================
模块名: l1_05_runnable_branch.py
作用: L1.05 RunnableBranch 条件分支
级别: L1 LangChain 核心筑基
对应 SPEC: Q3.2 条件边应用场景 / RunnableBranch 用法
对应面试题: RunnableBranch vs LangGraph 条件边(链内 vs 状态机)
对比课程: L3.01 StateGraph 条件边(本模块是"链内"分支,L3.01 是"图"分支)

设计思路:
  1. RunnableBranch: 在 LCEL 表达式内部做条件分支
     → 用法: chain = RunnableBranch((condition1, branch1), (condition2, branch2), default)
     → 遍历每个 (condition, branch) 元组,第一个 condition 为真时执行对应 branch
  2. 与 LangGraph 条件边区别:
     → RunnableBranch: 链内"if-else",状态简单(只有输入 dict)
     → LangGraph 条件边: 状态机层面,支持循环/多步决策/断点续跑
     → 简单分支用 RunnableBranch,复杂流程用 LangGraph
  3. 本模块演示按 query 长度路由:
     → 短 query(≤ 30 字符)→ simple: 直接调用 LLM
     → 长 query → complex: 先 query 改写再调用 LLM

LangChain/LangGraph 抽象映射:
  - RunnableBranch: 多路条件分支(类似 if-elif-else)
  - RunnableLambda: 把条件函数包装为 Runnable
  - chain.invoke: 同步调用,自动选择分支
================================================================

运行方式:
  python -m app.learn.l1_langchain_basics.l1_05_runnable_branch
"""

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable, RunnableBranch, RunnableLambda


# ============================================================
# 工厂函数
# ============================================================

def get_chat_model():
    """获取 LLM 实例(测试中可 monkeypatch 为 mock)"""
    from app.utils.llm import get_llm
    return get_llm(temperature=0.1)


# ============================================================
# 内部:简单分支(短 query)
# ============================================================

def _simple_branch(x: dict) -> str:
    """简单 query:直接调 LLM 回答"""
    prompt = ChatPromptTemplate.from_messages([
        ("system", "简洁回答用户问题。"),
        ("human", "{query}"),
    ])
    chain = prompt | get_chat_model() | StrOutputParser()
    return chain.invoke(x)


# ============================================================
# 内部:复杂分支(长 query,先改写再回答)
# ============================================================

def _complex_branch(x: dict) -> str:
    """复杂 query:先改写为多个子问题,再回答"""
    prompt = ChatPromptTemplate.from_messages([
        ("system", "用户的问题是复杂问题,先拆解为 2-3 个子问题,然后逐一回答。"),
        ("human", "原问题: {query}"),
    ])
    chain = prompt | get_chat_model() | StrOutputParser()
    return chain.invoke(x)


# ============================================================
# 路由判断函数(Seam 的内部辅助,不在测试目标内)
# ============================================================

def _is_long_query(x: dict) -> bool:
    """query 长度 > 30 字符视为复杂问题"""
    return len(x.get("query", "")) > 30


# ============================================================
# Public API(Seam 1: build_branch_chain)
# ============================================================

def build_branch_chain() -> Runnable:
    """
    构造 RunnableBranch 链:根据 query 长度路由到不同处理

    Returns:
        Runnable 实例,调用 .invoke({"query": "..."})
    """
    chain = RunnableBranch(
        (_is_long_query, RunnableLambda(_complex_branch)),
        # default(短 query):走 simple 分支
        RunnableLambda(_simple_branch),
    )
    return chain


# ============================================================
# Public API(Seam 2: classify_and_route)
# ============================================================

def classify_and_route(query: str) -> str:
    """
    根据 query 长度分类路由(只返回路由标签,不实际调 LLM)

    Args:
        query: 用户查询

    Returns:
        "complex" | "simple"(用于演示 RunnableBranch 路由决策)
    """
    return "complex" if len(query) > 30 else "simple"


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L1.05 RunnableBranch 条件分支 演示")
    print("=" * 60)

    print("\n[1] 路由分类演示(不需要 LLM):")
    print(f"  '退款' → {classify_and_route('退款')}")
    print(f"  '支付网关' → {classify_and_route('支付网关')}")
    print(f"  长问题(> 30 字) → {classify_and_route('a' * 31)}")

    print("\n[2] RunnableBranch 链调用(需要 DEEPSEEK_API_KEY):")
    try:
        chain = build_branch_chain()
        print("  短 query:")
        print(f"    {chain.invoke({'query': '退款'})[:100]}")
        print("  长 query:")
        print(f"    {chain.invoke({'query': '请详细说明支付网关接入流程' * 5})[:200]}")
    except Exception as e:
        print(f"  [跳过] 真实 API 失败: {type(e).__name__}")