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
  4. ⚠️ 上限必须放进 state,不能塞在闭包里(本模块踩过的坑):
     → 条件边函数只拿到 state;上限写在闭包/局部变量里,seam 就成了死代码
     → 单测直接调用 seam 时读不到真实上限,"看起来能测,实际测的是默认值"
     → 与 L0 一致:配置下沉到 state,节点/条件边只读 state
  5. ⚠️ 终止原因不能是空串(本模块踩过的坑):
     → state.get(k, default) 只在"键不存在"时给默认值;键存在但值为 "" 照样漏出空串
     → 快照字段(terminated_reason)由调用方预置成 "",于是"记录原因"演示成空输出
     → 统一写 (state.get(k) or default)
  6. 面试采分点:
     → 不要只依赖 RecursionLimit(过晚触发,浪费 token)
     → 主动防御:每次循环都校验状态
     → 异常兜底:任何节点异常 → give_up → END
     → 终止要"可解释":给出 max_iter / duplicate_query 而不是默默停

LangChain/LangGraph 抽象映射:
  - graph.stream(input, config={"recursion_limit": 10}): 限制最大递归
  - should_continue 条件边:主动判断(纯函数, 只读 state 不写 state)
  - give_up 节点:统一异常兜底(终止原因由 state 推导, 不由条件边回传)
  - hashlib.md5:用于 query hash 去重

运行方式:
  python -m app.learn.l3_single_agent.l3_07_loop_protection
================================================================
"""

import hashlib
from collections.abc import Sequence
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage, HumanMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph

# 默认阈值: 迭代上限 / 同一 query 允许出现次数
DEFAULT_MAX_ITER = 5
DEFAULT_MAX_DUP = 2


class LoopProtectState(TypedDict):
    """带循环防护的状态"""
    messages: Annotated[Sequence[BaseMessage], add_messages]
    iteration_count: int
    query_hash: str
    seen_hashes: list[str]
    # ↓ 阈值下沉到 state: 条件边才能读到真实配置(见设计思路 4)
    max_iter: int
    max_dup: int
    terminated_reason: str


# ============================================================
# 阈值判定(纯函数, 供条件边与 give_up 节点共用)
# ============================================================

def _hit_iteration_cap(state: LoopProtectState) -> bool:
    """是否触达迭代上限

    ⚠️ 一律用 (x or default): LangGraph 的 state 会"键已声明但值为 None",
    此时 .get(k, default) 返回 None 而非默认值, 后面比较直接 TypeError。
    """
    iteration = state.get("iteration_count") or 0
    max_iter = state.get("max_iter") or DEFAULT_MAX_ITER
    return iteration >= max_iter


def _hit_duplicate(state: LoopProtectState) -> bool:
    """同一 query 是否重复过多"""
    query_hash = state.get("query_hash") or ""
    seen = state.get("seen_hashes") or []
    max_dup = state.get("max_dup") or DEFAULT_MAX_DUP
    return is_duplicate_query(query_hash, seen, max_dup=max_dup)


# ============================================================
# 节点函数
# ============================================================

def think_loop_node(state: LoopProtectState) -> dict:
    """思考节点(测试用,每次增加 iteration_count 并登记 query hash)"""
    seen = list(state.get("seen_hashes") or [])
    query_hash = state.get("query_hash") or ""
    if query_hash:
        seen.append(query_hash)
    return {
        "iteration_count": (state.get("iteration_count") or 0) + 1,
        "seen_hashes": seen,
    }


def _termination_reason(state: LoopProtectState) -> str:
    """
    推导终止原因(优先级: 显式设置 > 迭代上限 > 重复 query)

    为什么在 give_up 节点里推导而不是条件边回传:
      条件边函数在 LangGraph 里是纯函数, 只返回值不改 state;
      终止原因属于状态, 必须由节点写入。
    """
    explicit = state.get("terminated_reason")
    if explicit:
        return explicit
    if _hit_iteration_cap(state):
        return "max_iter"
    if _hit_duplicate(state):
        return "duplicate_query"
    return "max_iter"


def give_up_node(state: LoopProtectState) -> dict:
    """give_up 节点:终止循环,记录原因"""
    return {"terminated_reason": _termination_reason(state)}


def should_continue_or_give_up(state: LoopProtectState) -> str:
    """条件边:循环防护判断(上限/重复都从 state 读)"""
    if _hit_iteration_cap(state) or _hit_duplicate(state):
        return "give_up"
    return "think_loop"


def compute_query_hash(query: str) -> str:
    """计算 query 的 hash(用于重复检测)"""
    return hashlib.md5(query.encode("utf-8")).hexdigest()[:8]


def is_duplicate_query(query_hash: str, seen: list[str], max_dup: int = DEFAULT_MAX_DUP) -> bool:
    """检查 query 是否重复太多次"""
    count = (seen or []).count(query_hash)
    return count >= max_dup


# ============================================================
# Public API(Seam 1: initial_state / build_protected_graph)
# ============================================================

def initial_state(
    query: str,
    max_iter: int = DEFAULT_MAX_ITER,
    max_dup: int | None = None,
) -> LoopProtectState:
    """构造初始状态(阈值在这里落进 state)

    max_dup 默认比 max_iter 宽松一档: 否则同一 query 的正常多次迭代
    会先被"重复"误判, 演示的主路径(迭代上限)就永远走不到。
    """
    query_hash = compute_query_hash(query)
    return {
        "messages": [HumanMessage(content=query)],
        "iteration_count": 0,
        "query_hash": query_hash,
        "seen_hashes": [query_hash],
        "max_iter": max_iter,
        "max_dup": max_dup if max_dup is not None else max_iter + 1,
        "terminated_reason": "",
    }


def build_protected_graph() -> CompiledStateGraph:
    """构造带循环防护的图(阈值来自输入 state, 不是闭包)"""
    workflow = StateGraph(LoopProtectState)
    workflow.add_node("think_loop", think_loop_node)
    workflow.add_node("give_up", give_up_node)
    workflow.set_entry_point("think_loop")

    # 直接复用公共 seam 作为条件边, 不再另写闭包影子实现
    workflow.add_conditional_edges(
        "think_loop",
        should_continue_or_give_up,
        {"think_loop": "think_loop", "give_up": "give_up"},
    )
    workflow.add_edge("give_up", END)

    return workflow.compile()


# ============================================================
# Public API(Seam 2: run_protected)
# ============================================================

def run_protected(query: str, max_iter: int = DEFAULT_MAX_ITER, max_dup: int | None = None) -> dict:
    """
    运行带循环防护的图

    Args:
        query: 用户查询
        max_iter: 最大迭代次数
        max_dup: 同一 query 允许出现次数(默认 max_iter + 1)

    Returns:
        {"iterations": int, "terminated_reason": str}
    """
    graph = build_protected_graph()
    result = graph.invoke(initial_state(query, max_iter=max_iter, max_dup=max_dup))
    return {
        "iterations": result.get("iteration_count") or 0,
        "terminated_reason": result.get("terminated_reason") or "max_iter",
    }


if __name__ == "__main__":
    print("=" * 60)
    print("L3.07 死循环防护 演示")
    print("=" * 60)
    print("\n[1] 三层防护:")
    print("  - LangGraph RecursionLimit(默认 25,生产设 10)")
    print("  - 自定义 iteration_count 上限(本模块演示)")
    print("  - 重复 query hash 检测")

    print("\n[2] 演示迭代上限:")
    result = run_protected("故意循环测试", max_iter=5)
    print(f"  iterations = {result['iterations']}")
    print(f"  terminated_reason = {result['terminated_reason']}")

    print("\n[3] 演示重复 query 提前终止:")
    dup = run_protected("支付网关", max_iter=5, max_dup=1)
    print(f"  iterations = {dup['iterations']}")
    print(f"  terminated_reason = {dup['terminated_reason']}")
