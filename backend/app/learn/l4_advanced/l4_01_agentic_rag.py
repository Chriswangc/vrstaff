"""
================================================================
模块名: l4_01_agentic_rag.py
作用: L4.01 Agentic RAG — 状态机驱动动态 RAG
级别: L4 高阶生产
对应 SPEC: Q4 Agentic RAG 面试核心 / 动态决策 RAG
对应面试题: Agentic RAG vs 传统 RAG / 多跳查询 / 反思校验 / 动态改写
对比课程: L0 retrieval/graph_rag.py(静态 RAG) / L3.02 ReAct(工具循环)

设计思路:
  1. Agentic RAG 核心思想:
     → 传统 RAG: 一次检索一次生成
     → Agentic RAG: LLM 决定是否检索 / 是否多跳 / 是否改写
     → 关键差异: 检索是"动作"而非"流水线",由状态机驱动
  2. 状态机节点:
     → decide_to_retrieve: 是否需要检索(可能跳过,直接回答)
     → grade_documents: 评估检索结果相关性(低分触发反思)
     → generate: 基于检索结果生成答案
     → reflect: 反思答案是否充分(不充分 → 改写 query 再检索)
     → decide_to_finish: 是否结束
  3. 多跳查询:
     → 复杂问题拆解为多个子问题
     → 每个子问题独立检索
     → 合并多个检索结果
  4. 反思校验:
     → LLM 评估答案的真实性/完整性
     → 不合格 → 改写 query → 重新检索

LangChain/LangGraph 抽象映射:
  - StateGraph: 状态机
  - decide_to_retrieve: 条件路由节点
  - grade_documents: 相关性评估节点
  - reflection_node: 反思节点
  - query_rewriter: 查询改写节点
  - 最大迭代次数: RecursionLimit + 自定义 max_hops
================================================================

运行方式:
  python -m app.learn.l4_advanced.l4_01_agentic_rag
"""

from typing import TypedDict, Annotated, Sequence, List as ListType
from langchain_core.messages import BaseMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages


class AgenticRAGState(TypedDict):
    """Agentic RAG 状态"""
    messages: Annotated[Sequence[BaseMessage], add_messages]
    original_query: str
    query_rewrites: ListType[str]
    retrieval_history: ListType[dict]  # 每次检索的结果
    relevance_grades: ListType[float]  # 每次检索的相关性评分
    final_answer: str


def decide_to_retrieve_node(state: AgenticRAGState) -> dict:
    """判断是否需要检索(简化:总是需要)"""
    return {"query_rewrites": state.get("query_rewrites", []) + [state["original_query"]]}


def retrieve_node(state: AgenticRAGState) -> dict:
    """检索节点(简化:返回固定结果)"""
    retrieval_history = list(state.get("retrieval_history", []))
    retrieval_history.append({
        "query": state["query_rewrites"][-1] if state["query_rewrites"] else "",
        "results": ["支付回调延迟:检查 URL 配置", "联系商户核对签名"],
    })
    return {"retrieval_history": retrieval_history}


def grade_node(state: AgenticRAGState) -> dict:
    """评估检索相关性(简化:固定高分)"""
    grades = list(state.get("relevance_grades", []))
    grades.append(0.85)  # 模拟高分
    return {"relevance_grades": grades}


def generate_node(state: AgenticRAGState) -> dict:
    """生成节点"""
    answer = f"[Agentic RAG] 基于 {len(state.get('retrieval_history', []))} 次检索生成的答案。"
    return {"final_answer": answer}


def should_reflect_or_finish(state: AgenticRAGState) -> str:
    """条件边:反思 vs 结束"""
    if len(state.get("retrieval_history", [])) >= 2:
        return END
    return "retrieve"


# ============================================================
# Public API(Seam 1: build_agentic_rag_graph)
# ============================================================

def build_agentic_rag_graph() -> StateGraph:
    """构造 Agentic RAG 状态机"""
    workflow = StateGraph(AgenticRAGState)
    workflow.add_node("decide", decide_to_retrieve_node)
    workflow.add_node("retrieve", retrieve_node)
    workflow.add_node("grade", grade_node)
    workflow.add_node("generate", generate_node)

    workflow.set_entry_point("decide")
    workflow.add_edge("decide", "retrieve")
    workflow.add_edge("retrieve", "grade")
    workflow.add_edge("grade", "generate")
    workflow.add_conditional_edges(
        "generate",
        should_reflect_or_finish,
        {"retrieve": "retrieve", END: END},
    )
    return workflow.compile()


# ============================================================
# Public API(Seam 2: run_agentic_rag)
# ============================================================

def run_agentic_rag(query: str) -> dict:
    """运行 Agentic RAG 智能体"""
    graph = build_agentic_rag_graph()
    result = graph.invoke({
        "messages": [],
        "original_query": query,
        "query_rewrites": [],
        "retrieval_history": [],
        "relevance_grades": [],
        "final_answer": "",
    })
    return {
        "query_rewrites": result.get("query_rewrites", []),
        "retrieval_history": result.get("retrieval_history", []),
        "final_answer": result.get("final_answer", ""),
    }


if __name__ == "__main__":
    print("=" * 60)
    print("L4.01 Agentic RAG 演示")
    print("=" * 60)

    result = run_agentic_rag("支付回调延迟完整排查")
    print(f"\n[1] Query 改写链:")
    for q in result["query_rewrites"]:
        print(f"  - {q}")
    print(f"\n[2] 检索历史: {len(result['retrieval_history'])} 次")
    print(f"\n[3] Final answer: {result['final_answer']}")