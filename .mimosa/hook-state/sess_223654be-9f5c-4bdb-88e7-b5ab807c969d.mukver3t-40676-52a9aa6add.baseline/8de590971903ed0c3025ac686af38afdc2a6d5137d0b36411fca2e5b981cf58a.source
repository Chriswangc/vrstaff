"""
================================================================
模块名: l3_07_loop_protection.py
作用: L3.07 死循环防护 — RecursionLimit + 重复请求拦截
级别: L3 LangGraph 单智能体工程
对应 SPEC: Q3.2 死循环治理 / 任务终止条件
对应面试题: RecursionLimit;重复请求拦截;状态标记终止;异常强制退出
对比课程: L3.02 ReAct(无防护可能死循环) / L4.05 限流熔断(更广义的防护)

设计思路:
  1. 死循环场景:
     → 工具调用失败 → 重试 → 再次失败 → 无限重试
     → LLM 反复触发同一工具(参数错误但不知)
     → Agent 一直循环找不到答案
  2. 防护手段(多层):
     → LangGraph RecursionLimit(默认 25,可设 10)
     → 自定义 iteration_count 上限
     → 重复请求检测(同一 query hash 不超过 N 次)
     → 异常状态强制退出 give_up 节点
  3. 应该_continue 函数设计:
     → 判断 iteration_count < max_iter
     → 判断 last_tool_call 是否成功
     → 判断 query hash 是否重复
  4. 面试采分点:
     → 不要只依赖 RecursionLimit(过晚触发,浪费 token)
     → 主动防御:每次循环都校验状态
     → 异常兜底:任何节点异常 → give_up → END

LangChain/LangGraph 抽象映射:
  - graph.stream(input, config={"recursion_limit": 10}): 限制最大递归
  - should_continue 条件边:主动判断
  - give_up 节点:统一异常兜底
  - hashlib.md5:用于 query hash 去重
================================================================
"""

import hashlib
from typing import TypedDict, Annotated, Sequence
from langchain_core.messages import BaseMessage, HumanMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages


class LoopProtectState(TypedDict):
    """带循环防护的状态"""
    messages: Annotated[Sequence[BaseMessage], add_messages]
    iteration_count: int
    query_hash: str
    seen_hashes: list[str]
    terminated_reason: str


def think_loop_node(state: LoopProtectState) -> dict:
    """思考节点(测试用,每次增加 iteration_count)"""
    return {"iteration_count": state.get("iteration_count", 0) + 1}


def give_up_node(state: LoopProtectState) -> dict:
    """give_up 节点:终止循环,记录原因"""
    return {"terminated_reason": state.get("terminated_reason", "max_iter")}


def should_continue_or_give_up(state: LoopProtectState) -> str:
    """条件边:循环防护判断"""
    iteration = state.get("iteration_count", 0)
    max_iter = state.get("max_iter", 5)
    if iteration >= max_iter:
        return "give_up"
    return "think_loop"


def compute_query_hash(query: str) -> str:
    """计算 query 的 hash(用于重复检测)"""
    return hashlib.md5(query.encode("utf-8")).hexdigest()[:8]


def is_duplicate_query(query_hash: str, seen: list[str], max_dup: int = 2) -> bool:
    """检查 query 是否重复太多次"""
    count = seen.count(query_hash)
    return count >= max_dup


# ============================================================
# Public API(Seam 1: build_protected_graph)
# ============================================================

def build_protected_graph(max_iter: int = 5) -> StateGraph:
    """构造带循环防护的图"""
    workflow = StateGraph(LoopProtectState)
    workflow.add_node("think_loop", think_loop_node)
    workflow.add_node("give_up", give_up_node)
    workflow.set_entry_point("think_loop")

    # 把 max_iter 注入到 state(用 partial 实现)

    def should_with_max(state):
        iteration = state.get("iteration_count", 0)
        if iteration >= max_iter:
            return "give_up"
        return "think_loop"

    workflow.add_conditional_edges(
        "think_loop",
        should_with_max,
        {"think_loop": "think_loop", "give_up": "give_up"},
    )
    workflow.add_edge("give_up", END)

    return workflow.compile()


# ============================================================
# Public API(Seam 2: run_protected)
# ============================================================

def run_protected(query: str, max_iter: int = 5) -> dict:
    """
    运行带循环防护的图

    Args:
        query: 用户查询
        max_iter: 最大迭代次数

    Returns:
        {"iterations": int, "terminated_reason": str}
    """
    graph = build_protected_graph(max_iter=max_iter)
    result = graph.invoke({
        "messages": [HumanMessage(content=query)],
        "iteration_count": 0,
        "query_hash": compute_query_hash(query),
        "seen_hashes": [compute_query_hash(query)],
        "terminated_reason": "",
    })
    return {
        "iterations": result.get("iteration_count", 0),
        "terminated_reason": result.get("terminated_reason", "unknown"),
    }


if __name__ == "__main__":
    print("=" * 60)
    print("L3.07 死循环防护 演示")
    print("=" * 60)
    print("\n[1] 三层防护:")
    print("  - LangGraph RecursionLimit(默认 25,生产设 10)")
    print("  - 自定义 iteration_count 上限(本模块演示)")
    print("  - 重复 query hash 检测")

    print("\n[2] 演示:")
    result = run_protected("故意循环测试", max_iter=5)
    print(f"  iterations = {result['iterations']}")
    print(f"  terminated_reason = {result['terminated_reason']}")