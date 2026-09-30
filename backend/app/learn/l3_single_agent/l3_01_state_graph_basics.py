"""
================================================================
模块名: l3_01_state_graph_basics.py
作用: L3.01 LangGraph StateGraph 基础 — 最小 StateGraph 示例
级别: L3 LangGraph 单智能体工程
对应 SPEC: Q3.1 StateGraph 核心概念 / 节点/边/条件分支/END
对应面试题: StateGraph 节点/边/状态机;区别于 LangChain 线性 Chain
对比课程: L1.02 LCEL 链式(线性) / L3.02 ReAct(循环)

设计思路:
  1. StateGraph 三要素:
     → State (TypedDict): 状态数据结构,所有节点共享
     → Node: 处理函数,接受 State 返回部分 State
     → Edge: 节点之间的转移(普通边 + 条件边)
  2. 本模块最小示例:
     → greeting 节点: 根据 name 生成问候语
     → respond 节点: 加上结尾
     → 普通边: greeting → respond → END
  3. StateGraph vs Chain:
     → Chain: 线性单向,无法循环/回溯/条件分支
     → StateGraph: 状态机模型,支持循环、反思、多步决策
     → 复杂 Agent 必须用 StateGraph

LangChain/LangGraph 抽象映射:
  - StateGraph: LangGraph 核心类
  - TypedDict: Python 类型提示,用作 State schema
  - add_node / add_edge / add_conditional_edges: 图构建 API
  - END: 终止节点常量
  - workflow.compile(): 编译为可执行图
  - graph.invoke(state): 同步执行
================================================================

运行方式:
  python -m app.learn.l3_single_agent.l3_01_state_graph_basics
"""

from typing import TypedDict

from langgraph.graph import END, StateGraph


# ============================================================
# State 定义
# ============================================================

class GreetingState(TypedDict):
    """问候图的状态"""
    name: str
    greeting: str


# ============================================================
# 节点函数(纯函数:接受 State → 返回部分 State)
# ============================================================

def greeting_node(state: GreetingState) -> dict:
    """问候节点:根据 name 生成 greeting"""
    name = state["name"]
    return {"greeting": f"你好,{name}!"}


def respond_node(state: GreetingState) -> dict:
    """回答节点:补充结尾"""
    greeting = state.get("greeting", "")
    return {"greeting": f"{greeting} 欢迎使用企业知识库助手。"}


# ============================================================
# Public API(Seam 1: build_greeting_graph)
# ============================================================

def build_greeting_graph() -> StateGraph:
    """
    构造最小问候图: greeting → respond → END

    Returns:
        编译后的 CompiledStateGraph 实例
    """
    workflow = StateGraph(GreetingState)
    workflow.add_node("greeting", greeting_node)
    workflow.add_node("respond", respond_node)

    # 入口
    workflow.set_entry_point("greeting")
    # 普通边
    workflow.add_edge("greeting", "respond")
    workflow.add_edge("respond", END)

    return workflow.compile()


# ============================================================
# Public API(Seam 2: run_greeting)
# ============================================================

def run_greeting(name: str) -> str:
    """
    运行问候图,返回最终 greeting 字符串

    Args:
        name: 用户名

    Returns:
        完整问候语字符串
    """
    graph = build_greeting_graph()
    result = graph.invoke({"name": name, "greeting": ""})
    return result["greeting"]


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L3.01 StateGraph 最小示例 演示")
    print("=" * 60)

    print("\n[1] 图结构:")
    print("  greeting → respond → END")

    print("\n[2] 运行:")
    print(f"  run_greeting('张三') = {run_greeting('张三')}")
    print(f"  run_greeting('Alice') = {run_greeting('Alice')}")

    print("\n[3] LangGraph 核心抽象:")
    print("  - StateGraph(State) 构造图")
    print("  - add_node(name, fn) 注册节点")
    print("  - add_edge(from, to) 普通边")
    print("  - set_entry_point(name) 入口")
    print("  - workflow.compile() 编译")