"""
================================================================
模块名: l3_06_checkpoint_memory.py
作用: L3.06 Checkpoint 持久化 — MemorySaver / SqliteSaver
级别: L3 LangGraph 单智能体工程
对应 SPEC: Q3.1 Checkpoint 持久化原理与生产用途
对应面试题: 断点续跑原理;State 序列化;thread_id 设计
对比课程: L0 conversation/SQLite(仅消息持久化,无 LangGraph Checkpoint)

设计思路:
  1. Checkpoint 机制:
     → 每个节点执行后,LangGraph 把 State 序列化保存到 Checkpoint
     → 失败/中断后可从最近 Checkpoint 恢复
     → 解决长任务中断丢失问题
  2. MemorySaver vs SqliteSaver:
     → MemorySaver: 进程内字典,适合 demo
     → SqliteSaver: 持久化到 SQLite,适合生产
     → PostgresSaver: 适合分布式部署
  3. thread_id 规范:
     → 一个用户会话 = 一个 thread_id
     → 同一 thread_id 多次 invoke 会自动串接 Checkpoint
     → 跨 thread_id 状态隔离
  4. 典型应用:
     → 长任务分多次执行(审批/异步回调)
     → 失败重试(从最近 checkpoint 重跑)
     → 多 Agent 协同共享状态

LangChain/LangGraph 抽象映射:
  - MemorySaver: LangGraph 内存 Checkpointer
  - SqliteSaver: LangGraph SQLite Checkpointer
  - compile(checkpointer=...): 图编译时注入 Checkpointer
  - graph.invoke(input, config={"configurable": {"thread_id": "..."}})
  - graph.get_state(config): 获取当前 State
================================================================

运行方式:
  python -m app.learn.l3_single_agent.l3_06_checkpoint_memory
"""

from collections.abc import Sequence
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage, HumanMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages

# ============================================================
# State 定义
# ============================================================

class ReactCheckpointState(TypedDict):
    """带 Checkpoint 的 ReAct 状态"""
    messages: Annotated[Sequence[BaseMessage], add_messages]
    iteration_count: int


# ============================================================
# 节点函数
# ============================================================

def think_simple(state: ReactCheckpointState) -> dict:
    """简单思考节点"""
    return {
        "messages": [HumanMessage(content=f"[Step {state.get('iteration_count', 0) + 1}] processed")],
        "iteration_count": state.get("iteration_count", 0) + 1,
    }


def should_continue(state: ReactCheckpointState) -> str:
    """条件边:iteration_count < 3 继续;否则 END"""
    if state.get("iteration_count", 0) < 3:
        return "think_simple"
    return END


# ============================================================
# Public API(Seam 1: build_react_graph_with_checkpoint)
# ============================================================

def build_react_graph_with_checkpoint() -> StateGraph:
    """
    构造带 MemorySaver 的图

    Returns:
        编译后的图,可通过 config={"configurable": {"thread_id": "..."}} 持久化状态
    """
    memory = MemorySaver()

    workflow = StateGraph(ReactCheckpointState)
    workflow.add_node("think_simple", think_simple)
    workflow.set_entry_point("think_simple")

    workflow.add_conditional_edges(
        "think_simple",
        should_continue,
        {"think_simple": "think_simple", END: END},
    )

    return workflow.compile(checkpointer=memory)


# ============================================================
# Public API(Seam 2: resume_thread)
# ============================================================

def resume_thread(thread_id: str, new_input: dict) -> dict:
    """
    从指定 thread_id 恢复 Checkpoint,继续执行

    Args:
        thread_id: 线程 ID(同一会话保持不变)
        new_input: 新输入(可携带 HumanMessage)

    Returns:
        最新 State 快照
    """
    graph = build_react_graph_with_checkpoint()
    config = {"configurable": {"thread_id": thread_id}}

    result = graph.invoke(new_input, config=config)
    state_snapshot = graph.get_state(config)

    return {
        "result": result,
        "state_snapshot": {
            "iteration_count": state_snapshot.values.get("iteration_count", 0),
            "next_node": state_snapshot.next,
        },
    }


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L3.06 Checkpoint 持久化 演示")
    print("=" * 60)

    print("\n[1] MemorySaver:")
    print("  - 进程内字典,重启后丢失")
    print("  - 适合 demo 和单元测试")

    print("\n[2] SqliteSaver(生产推荐):")
    print("  - 持久化到 SQLite")
    print("  - 跨进程/重启保持")

    print("\n[3] thread_id 使用:")
    print("  graph.invoke(input, config={'configurable': {'thread_id': 'user-123'}})")
    print("  graph.get_state(config) → 当前 State")

    print("\n[4] 面试采分点:")
    print("  - 断点续跑原理:State 序列化 + thread_id 索引")
    print("  - State 序列化:pickle/json,PostgresSaver 用 JSONB")
    print("  - 生产实践:SqliteSaver + thread_id 命名规范")

    result = resume_thread("demo-thread", {"messages": [HumanMessage(content="开始")]})
    print("\n[5] 演示运行结果:")
    print(f"  iteration_count = {result['state_snapshot']['iteration_count']}")
    print(f"  next_node = {result['state_snapshot']['next_node']}")
