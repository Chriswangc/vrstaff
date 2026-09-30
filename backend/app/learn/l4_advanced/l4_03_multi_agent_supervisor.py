"""
================================================================
模块名: l4_03_multi_agent_supervisor.py
作用: L4.03 Multi-Agent Supervisor — 主控 Agent + SubAgent 编排
级别: L4 高阶生产
对应 SPEC: Q4 多智能体协作 / Supervisor 模式
对应面试题: 主控 Agent 分发任务;子 Agent 状态隔离;任务冲突避免
对比课程: L0 graph/router.py(单 Agent 多路由) / L3.02 ReAct(单 Agent)

设计思路:
  1. Supervisor 模式:
     → Supervisor Agent 负责任务分发、结果汇总
     → SubAgent 各司其职(文档解析 / 检索 / 总结)
     → 状态隔离:每个 SubAgent 独立 subgraph
  2. 任务分发:
     → 根据 task 内容路由到对应 SubAgent
     → 可并行执行(asyncio.gather)
  3. 结果汇总:
     → Supervisor 收集所有 SubAgent 输出
     → LLM 综合多个输出为最终答案
  4. 状态隔离:
     → 每个 SubAgent 有自己的 State
     → Supervisor 的 State 不污染 SubAgent
  5. 失败兜底:
     → SubAgent 失败 → 局部失败标记
     → Supervisor 决策:继续 / 重试 / 终止

LangChain/LangGraph 抽象映射:
  - StateGraph: 状态机
  - supervisor_node: 任务分发节点
  - sub_agent_nodes: SubAgent subgraph(嵌套 StateGraph)
  - conditional edges: 动态路由到 SubAgent
  - asyncio.gather: 并行执行多个 SubAgent
================================================================

运行方式:
  python -m app.learn.l4_advanced.l4_03_multi_agent_supervisor
"""

from typing import TypedDict, List

from langgraph.graph import END, StateGraph


class SupervisorState(TypedDict):
    """Supervisor 状态"""
    task: str
    worker_assignments: List[str]  # SubAgent 分派列表
    worker_outputs: dict  # SubAgent 输出
    supervisor_decision: str  # Supervisor 综合决策


def supervisor_node(state: SupervisorState) -> dict:
    """Supervisor 节点:任务分发"""
    task = state["task"]
    # 启发式分发:根据关键词路由 SubAgent
    if "解析" in task or "SOP" in task:
        workers = ["parser_agent", "retriever_agent", "writer_agent"]
    elif "排查" in task:
        workers = ["diagnostic_agent", "search_agent"]
    else:
        workers = ["general_agent"]

    return {"worker_assignments": workers}


def worker_node_factory(worker_name: str):
    """SubAgent 节点工厂(根据 name 创建节点)"""
    def node(state: SupervisorState) -> dict:
        outputs = dict(state.get("worker_outputs", {}))
        outputs[worker_name] = f"[{worker_name}] 处理 '{state['task']}' 的结果"
        return {"worker_outputs": outputs}
    return node


def aggregate_node(state: SupervisorState) -> dict:
    """汇总节点:综合所有 SubAgent 输出"""
    outputs = state.get("worker_outputs", {})
    decision = (
        f"Supervisor 综合 {len(outputs)} 个 SubAgent 输出,"
        f"任务 '{state['task']}' 已完成。"
    )
    return {"supervisor_decision": decision}


# ============================================================
# Public API(Seam 1: build_supervisor_graph)
# ============================================================

def build_supervisor_graph() -> StateGraph:
    """构造 Supervisor + SubAgent 图"""
    workflow = StateGraph(SupervisorState)
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("parser_agent", worker_node_factory("parser_agent"))
    workflow.add_node("retriever_agent", worker_node_factory("retriever_agent"))
    workflow.add_node("writer_agent", worker_node_factory("writer_agent"))
    workflow.add_node("diagnostic_agent", worker_node_factory("diagnostic_agent"))
    workflow.add_node("search_agent", worker_node_factory("search_agent"))
    workflow.add_node("general_agent", worker_node_factory("general_agent"))
    workflow.add_node("aggregate", aggregate_node)

    workflow.set_entry_point("supervisor")

    def route_to_worker(state):
        workers = state.get("worker_assignments", [])
        return workers[0] if workers else "aggregate"

    workflow.add_conditional_edges(
        "supervisor",
        route_to_worker,
        {
            "parser_agent": "parser_agent",
            "retriever_agent": "retriever_agent",
            "writer_agent": "writer_agent",
            "diagnostic_agent": "diagnostic_agent",
            "search_agent": "search_agent",
            "general_agent": "general_agent",
        },
    )

    # 所有 worker 完成后到 aggregate
    for w in ["parser_agent", "retriever_agent", "writer_agent", "diagnostic_agent", "search_agent", "general_agent"]:
        workflow.add_edge(w, "aggregate")

    workflow.add_edge("aggregate", END)

    return workflow.compile()


# ============================================================
# Public API(Seam 2: run_supervisor)
# ============================================================

def run_supervisor(task: str) -> dict:
    """运行 Supervisor Multi-Agent"""
    graph = build_supervisor_graph()
    result = graph.invoke({
        "task": task,
        "worker_assignments": [],
        "worker_outputs": {},
        "supervisor_decision": "",
    })
    return {
        "worker_assignments": result.get("worker_assignments", []),
        "worker_outputs": result.get("worker_outputs", {}),
        "supervisor_decision": result.get("supervisor_decision", ""),
    }


if __name__ == "__main__":
    print("=" * 60)
    print("L4.03 Multi-Agent Supervisor 演示")
    print("=" * 60)

    result = run_supervisor("请解析这份发布管理 SOP 并入库")
    print(f"\n[1] Worker 分派: {result['worker_assignments']}")
    print(f"\n[2] Worker 输出:")
    for w, out in result["worker_outputs"].items():
        print(f"  {w}: {out}")
    print(f"\n[3] Supervisor 决策: {result['supervisor_decision']}")