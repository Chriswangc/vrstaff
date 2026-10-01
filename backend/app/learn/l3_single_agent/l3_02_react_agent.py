"""
================================================================
模块名: l3_02_react_agent.py
作用: L3.02 ReAct 智能体 — 思考 → 工具调用 → 观察 → 循环
级别: L3 LangGraph 单智能体工程
对应 SPEC: Q3.2 ReAct 智能体 / Q4.2 ReAct vs 传统 Chain
对应面试题: LLM 思考节点 / 工具调用节点 / 条件分支 / 循环迭代
对比课程: L0 DiagnosticAgent(工业 ReAct 实现) / L3.03 Plan-and-Solve

设计思路:
  1. ReAct 范式(Reasoning + Acting):
     → 思考(Thought): LLM 决定下一步动作
     → 行动(Action): 调用工具或直接回答
     → 观察(Observation): 工具结果反馈给 LLM
     → 循环直到 LLM 决定结束
  2. LangGraph 实现:
     → think_node: LLM 思考(可能产生 tool_calls)
     → tool_node: 执行工具调用
     → should_continue: 条件边(继续 / 结束)
     → 循环结构(think → tool → think → ... → END)
  3. State 设计:
     → messages: 完整对话历史
     → scratchpad: 思考过程记录
     → tool_calls: 工具调用列表
     → iteration_count: 循环计数(防死循环)

LangChain/LangGraph 抽象映射:
  - StateGraph: 状态图
  - BaseTool / Tool: LangChain 工具抽象
  - ToolNode: LangGraph 官方 Tool 节点(预制)
  - AIMessage.tool_calls: LLM 输出中的工具调用决策
  - ToolMessage: 工具执行结果消息
================================================================

运行方式:
  python -m app.learn.l3_single_agent.l3_02_react_agent
"""

from collections.abc import Sequence
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.tools import Tool
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

# ============================================================
# State 定义
# ============================================================

class ReactState(TypedDict):
    """ReAct 图的状态"""
    messages: Annotated[Sequence[BaseMessage], add_messages]
    scratchpad: list[dict]  # 思考过程日志
    iteration_count: int  # 循环计数


# ============================================================
# 工厂函数
# ============================================================

def get_llm():
    """获取 LLM 实例(测试中可 monkeypatch 为 mock)"""
    from app.utils.llm import get_llm
    return get_llm(temperature=0.1)


# ============================================================
# 节点函数
# ============================================================

def think_node(state: ReactState, tools: list[Tool]) -> dict:
    """
    思考节点:LLM 决定下一步动作

    Args:
        state: 当前状态
        tools: 可用工具列表

    Returns:
        部分状态更新(包含 LLM 响应)
    """
    llm = get_llm()
    llm_with_tools = llm.bind_tools(tools)

    response = llm_with_tools.invoke(list(state["messages"]))

    scratchpad = list(state.get("scratchpad", []))
    scratchpad.append({
        "step": "think",
        "has_tool_calls": bool(response.tool_calls),
        "content_preview": response.content[:100] if response.content else "",
    })

    return {
        "messages": [response],
        "scratchpad": scratchpad,
        "iteration_count": state.get("iteration_count", 0) + 1,
    }


def should_continue(state: ReactState) -> str:
    """条件边:是否继续循环"""
    last_message = state["messages"][-1]
    if isinstance(last_message, AIMessage) and last_message.tool_calls:
        return "tool_node"
    return END


# ============================================================
# Public API(Seam 1: build_react_graph)
# ============================================================

def build_react_graph(tools: list[Tool] | None = None) -> StateGraph:
    """
    构造 ReAct 图

    Args:
        tools: 可用工具列表(测试中传入 mock tools)

    Returns:
        编译后的 CompiledStateGraph
    """
    if tools is None:
        # 默认无工具(用于演示)
        tools = []

    tool_node = ToolNode(tools)

    workflow = StateGraph(ReactState)
    workflow.add_node("think", lambda s: think_node(s, tools))
    workflow.add_node("tool_node", tool_node)
    workflow.set_entry_point("think")

    workflow.add_conditional_edges(
        "think",
        should_continue,
        {"tool_node": "tool_node", END: END},
    )
    workflow.add_edge("tool_node", "think")

    return workflow.compile()


# ============================================================
# Public API(Seam 2: run_react)
# ============================================================

def run_react(query: str, *, tools: list[Tool] | None = None, thread_id: str | None = None) -> dict:
    """
    运行 ReAct 智能体

    Args:
        query: 用户查询
        tools: 可用工具列表
        thread_id: 可选,用于 Checkpoint 持久化(本模块未实现)

    Returns:
        {"trace": [...], "final_answer": str, "iterations": int}
    """
    graph = build_react_graph(tools=tools)
    result = graph.invoke({
        "messages": [HumanMessage(content=query)],
        "scratchpad": [],
        "iteration_count": 0,
    })

    # 提取 final_answer
    final_answer = ""
    for msg in reversed(result["messages"]):
        if isinstance(msg, AIMessage) and msg.content:
            final_answer = msg.content
            break

    return {
        "trace": result.get("scratchpad", []),
        "final_answer": final_answer,
        "iterations": result.get("iteration_count", 0),
    }


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L3.02 ReAct 智能体 演示")
    print("=" * 60)

    print("\n[1] ReAct 范式:")
    print("  Thought → Action → Observation → Thought → ... → END")

    print("\n[2] LangGraph 实现:")
    print("  - think_node: LLM 思考(可能产生 tool_calls)")
    print("  - tool_node: ToolNode(预制)执行工具")
    print("  - should_continue: 条件边(有 tool_call → 工具 / 否则 → END)")
    print("  - 循环结构: think ↔ tool_node")

    print("\n[3] 测试见 tests/learn_l3/test_l3_02_react.py")
