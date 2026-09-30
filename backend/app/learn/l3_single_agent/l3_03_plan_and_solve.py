"""
================================================================
模块名: l3_03_plan_and_solve.py
作用: L3.03 Plan-and-Solve 范式 — 规划 → 执行 → 验证
级别: L3 LangGraph 单智能体工程
对应 SPEC: Q3.2 Plan-and-Solve 范式 / 高级 Agent 设计
对应面试题: 与 ReAct 区别(预先规划 vs 边走边想);Plan 节点/Execute 节点/Verify 节点
对比课程: L3.02 ReAct(边走边想) / L3.04 Self-Reflect(生成后反思)

设计思路:
  1. Plan-and-Solve 三阶段:
     → Plan: 把任务拆解为多个子步骤(LLM 一次性生成完整 plan)
     → Execute: 按 plan 逐步执行(每步可能调工具/查知识库)
     → Verify: 验证执行结果是否满足目标
  2. 与 ReAct 区别:
     → ReAct: 边走边想,每步都重新规划,适合动态场景
     → Plan-and-Solve: 一次性规划完整路径,适合可预测的流程化任务
  3. 适用场景:
     → 流程化任务(权限申请/订单处理/SOP 执行)
     → 需要稳定步骤的任务
     → 不适合:实时反应/搜索式任务(用 ReAct)

LangChain/LangGraph 抽象映射:
  - StateGraph: 状态图
  - plan_node: LLM 一次性生成 plan(list[str])
  - execute_node: 按 plan 逐步执行
  - verify_node: 验证结果(LLM 判断)
  - 条件边:验证通过 → END;不通过 → execute_node 继续
================================================================

运行方式:
  python -m app.learn.l3_single_agent.l3_03_plan_and_solve
"""

from typing import TypedDict, Annotated, Sequence
from langchain_core.messages import BaseMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages


# ============================================================
# State 定义
# ============================================================

class PlanSolveState(TypedDict):
    """Plan-and-Solve 图的状态"""
    messages: Annotated[Sequence[BaseMessage], add_messages]
    task: str
    plan: list[str]
    current_step: int
    step_results: list[str]
    verify_status: str  # "pending" | "passed" | "failed"


# ============================================================
# 节点函数
# ============================================================

def plan_node(state: PlanSolveState) -> dict:
    """Plan 节点:把任务拆解为多个子步骤"""
    # 简化实现:用规则生成 plan(避免真实 LLM 依赖)
    task = state["task"]
    plan = [
        f"步骤 1:理解任务 '{task}' 的目标",
        f"步骤 2:查询相关知识/工具调用",
        f"步骤 3:执行并收集结果",
        f"步骤 4:验证结果是否满足目标",
    ]
    return {
        "plan": plan,
        "current_step": 0,
        "verify_status": "pending",
    }


def execute_node(state: PlanSolveState) -> dict:
    """Execute 节点:执行当前步骤"""
    current = state.get("current_step", 0)
    plan = state.get("plan", [])
    step_results = list(state.get("step_results", []))

    if current < len(plan):
        step_results.append(f"已执行: {plan[current]}")
        current += 1

    return {
        "current_step": current,
        "step_results": step_results,
    }


def verify_node(state: PlanSolveState) -> dict:
    """Verify 节点:验证所有步骤是否完成"""
    plan = state.get("plan", [])
    step_results = state.get("step_results", [])
    if len(step_results) >= len(plan):
        return {"verify_status": "passed"}
    return {"verify_status": "failed"}


def should_continue_or_end(state: PlanSolveState) -> str:
    """条件边:验证通过 → END;未完成 → execute"""
    if state.get("verify_status") == "passed":
        return END
    return "execute"


# ============================================================
# Public API(Seam 1: build_plan_solve_graph)
# ============================================================

def build_plan_solve_graph() -> StateGraph:
    """构造 Plan-and-Solve 图: plan → execute → verify → (END | execute)"""
    workflow = StateGraph(PlanSolveState)
    workflow.add_node("plan", plan_node)
    workflow.add_node("execute", execute_node)
    workflow.add_node("verify", verify_node)

    workflow.set_entry_point("plan")
    workflow.add_edge("plan", "execute")
    workflow.add_edge("execute", "verify")
    workflow.add_conditional_edges(
        "verify",
        should_continue_or_end,
        {END: END, "execute": "execute"},
    )
    return workflow.compile()


# ============================================================
# Public API(Seam 2: run_plan_solve)
# ============================================================

def run_plan_solve(task: str) -> dict:
    """
    运行 Plan-and-Solve 智能体

    Args:
        task: 任务描述

    Returns:
        {"plan": list[str], "step_results": list[str], "verify_status": str}
    """
    graph = build_plan_solve_graph()
    result = graph.invoke({
        "messages": [],
        "task": task,
        "plan": [],
        "current_step": 0,
        "step_results": [],
        "verify_status": "pending",
    })
    return {
        "plan": result.get("plan", []),
        "step_results": result.get("step_results", []),
        "verify_status": result.get("verify_status", "unknown"),
    }


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L3.03 Plan-and-Solve 演示")
    print("=" * 60)

    result = run_plan_solve("申请生产数据库查询权限")
    print(f"\n[1] Plan:")
    for i, step in enumerate(result["plan"], 1):
        print(f"  {step}")

    print(f"\n[2] Step Results:")
    for i, sr in enumerate(result["step_results"], 1):
        print(f"  {sr}")

    print(f"\n[3] Verify Status: {result['verify_status']}")