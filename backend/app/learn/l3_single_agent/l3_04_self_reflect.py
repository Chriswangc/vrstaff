"""
================================================================
模块名: l3_04_self_reflect.py
作用: L3.04 Self-Reflect 范式 — 生成 → 反思 → 修订
级别: L3 LangGraph 单智能体工程
对应 SPEC: Q3.2 Self-Reflect 范式 / Agent 自我改进
对应面试题: Generate → Reflect → Revise 循环;反思依据设计;max_revisions 控制
对比课程: L3.02 ReAct(动态决策) / L3.03 Plan-and-Solve(预先规划)

设计思路:
  1. Self-Reflect 三阶段:
     → Generate: LLM 初始生成回答(draft v1)
     → Reflect: LLM 评估 v1 是否完整/准确,指出不足
     → Revise: 基于反思修订生成 v2,可选循环到 v3...
  2. 反思依据(Reflect prompt):
     → 信息完整性(是否答完所有要点)
     → 准确性(是否有事实错误)
     → 可读性(是否清晰)
  3. 何时停止:
     → max_revisions 达到上限
     → 反思评估"已足够好"
  4. 适用场景:
     → 长答案生成(报告/分析/解释)
     → 需要高质量输出的场景
     → 不适合:实时对话/短答案

LangChain/LangGraph 抽象映射:
  - StateGraph: 状态图
  - generate_node / reflect_node / revise_node: 三阶段节点
  - 循环结构:revise → reflect → revise (max_revisions 次)
================================================================

运行方式:
  python -m app.learn.l3_single_agent.l3_04_self_reflect
"""

from collections.abc import Sequence
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages


class ReflectState(TypedDict):
    """Self-Reflect 图的状态"""
    messages: Annotated[Sequence[BaseMessage], add_messages]
    question: str
    draft: list[str]
    reflections: list[str]
    revision_count: int
    final: str


def generate_node(state: ReflectState) -> dict:
    """Generate 节点:生成初始答案 v1"""
    question = state["question"]
    # 简化实现:基于问题的"v1 回答"
    v1 = f"[v1] 关于 '{question}' 的初步回答:基于知识库文档内容。"
    return {"draft": [v1], "revision_count": 0}


def reflect_node(state: ReflectState) -> dict:
    """Reflect 节点:评估上一版并给出改进意见"""
    draft = state.get("draft", [])
    reflections = list(state.get("reflections", []))
    if draft:
        reflections.append(
            f"[反思 v{len(draft)}] 信息完整性:部分;准确性:基本正确;建议补充更多细节。"
        )
    return {"reflections": reflections}


def revise_node(state: ReflectState) -> dict:
    """Revise 节点:基于反思修订"""
    draft = list(state.get("draft", []))
    revisions = state.get("revision_count", 0) + 1
    new_version = f"[v{revisions + 1}] 基于反思修订的更完整回答:补充了额外细节和示例。"
    draft.append(new_version)
    return {"draft": draft, "revision_count": revisions}


def should_revisit(state: ReflectState) -> str:
    """条件边:是否继续反思修订"""
    if state.get("revision_count", 0) < state.get("max_revisions", 3):
        return "reflect"
    return END


def _build_workflow(max_revisions: int = 3) -> StateGraph:
    workflow = StateGraph(ReflectState)
    workflow.add_node("generate", generate_node)
    workflow.add_node("reflect", reflect_node)
    workflow.add_node("revise", revise_node)
    workflow.set_entry_point("generate")
    workflow.add_edge("generate", "reflect")
    workflow.add_edge("reflect", "revise")
    workflow.add_conditional_edges(
        "revise",
        should_revisit,
        {"reflect": reflect_node.__name__, END: END},
    )
    # 把 max_revisions 注入到 state 供 should_revisit 用
    compiled = workflow.compile()
    return compiled


# ============================================================
# Public API(Seam 1: build_self_reflect_graph)
# ============================================================

def build_self_reflect_graph(max_revisions: int = 3) -> StateGraph:
    """构造 Self-Reflect 图"""
    workflow = StateGraph(ReflectState)
    workflow.add_node("generate", generate_node)
    workflow.add_node("reflect", reflect_node)
    workflow.add_node("revise", revise_node)
    workflow.set_entry_point("generate")
    workflow.add_edge("generate", "reflect")
    workflow.add_edge("reflect", "revise")

    def should_revisit_with_max(state):
        if state.get("revision_count", 0) < max_revisions:
            return "reflect"
        return END

    workflow.add_conditional_edges(
        "revise",
        should_revisit_with_max,
        {"reflect": "reflect", END: END},
    )
    return workflow.compile()


# ============================================================
# Public API(Seam 2: run_self_reflect)
# ============================================================

def run_self_reflect(question: str, max_revisions: int = 3) -> dict:
    """运行 Self-Reflect,返回多版本 draft + 反思依据 + 最终答案"""
    graph = build_self_reflect_graph(max_revisions=max_revisions)
    result = graph.invoke({
        "messages": [],
        "question": question,
        "draft": [],
        "reflections": [],
        "revision_count": 0,
        "final": "",
    })
    final = result["draft"][-1] if result["draft"] else ""
    return {
        "draft": result["draft"],
        "reflections": result["reflections"],
        "final": final,
    }


if __name__ == "__main__":
    print("=" * 60)
    print("L3.04 Self-Reflect 演示")
    print("=" * 60)
    result = run_self_reflect("复杂错误码 ERR-DB3002 排查", max_revisions=2)
    print("\n[1] Draft 多版本:")
    for d in result["draft"]:
        print(f"  {d}")
    print("\n[2] Reflections:")
    for r in result["reflections"]:
        print(f"  {r}")
    print(f"\n[3] Final: {result['final']}")
