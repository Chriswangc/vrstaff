"""
================================================================
模块名: state.py
作用: LangGraph AgentState 定义 — 所有 Agent 节点共享的状态

设计思路:
  1. 为什么用 TypedDict 而不是 Pydantic？
     → LangGraph 原生支持 TypedDict，序列化开销更小
     → 但需要配合 Annotated + add_messages 实现消息自动追加
  2. State 中每个字段的含义：
     - messages: 完整的对话历史（HumanMessage + AIMessage）
     - intent: 意图识别结果，决定路由方向
     - entities: 实体抽取结果，用于 GraphRAG 检索
     - retrieval_results: 双路检索结果
     - agent_outputs: 各 Agent 的中间输出（用于答案融合）
     - safety_checks: 安全合规标记
     - turn_count: 当前对话轮次
     - unresolved_count: 连续未解决轮次（用于转人工判定）
================================================================
"""

from typing import TypedDict, Annotated, Sequence
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """
    LangGraph 共享状态
    
    所有 Agent 节点通过此 State 进行数据传递。
    messages 使用 add_messages reducer，自动合并新消息到历史中。
    """
    
    # ---- 消息历史 ----
    # add_messages: 自动追加新消息到列表，而不是覆盖
    messages: Annotated[Sequence[BaseMessage], add_messages]
    
    # ---- 意图识别 ----
    # product | troubleshoot | order | policy | transfer | general
    intent: str
    
    # ---- 实体抽取 ----
    # [{"type": "product", "value": "康宁终身重疾险", "canonical": "康宁终身重大疾病保险", "linked": true, "score": 0.92}]
    entities: list[dict]
    
    # ---- 检索结果 ----
    # {"vector_results": [...], "graph_results": [...], "merged": [...], "context_text": "..."}
    retrieval_results: dict
    
    # ---- 各 Agent 输出 ----
    # {"product": "康宁重疾险保障...", "safety": "已添加保险合同声明..."}
    agent_outputs: dict
    
    # ---- 安全合规 ----
    # {"disclaimer_added": false, "sensitive_masked": false, "should_transfer": false}
    safety_checks: dict
    
    # ---- 对话元信息 ----
    conversation_id: str
    turn_count: int
    unresolved_count: int


def create_initial_state(
    user_message: str,
    conversation_id: str = "",
    turn_count: int = 0,
    unresolved_count: int = 0,
) -> AgentState:
    """
    创建初始 State
    
    在每次对话开始时调用，初始化所有字段的默认值
    
    参数:
        user_message: 用户最新消息
        conversation_id: 对话 ID
        turn_count: 当前轮次
        unresolved_count: 连续未解决轮次
    """
    from langchain_core.messages import HumanMessage
    
    return AgentState(
        messages=[HumanMessage(content=user_message)],
        intent="",
        entities=[],
        retrieval_results={},
        agent_outputs={},
        safety_checks={
            "disclaimer_added": False,
            "sensitive_masked": False,
            "should_transfer": False,
        },
        conversation_id=conversation_id,
        turn_count=turn_count,
        unresolved_count=unresolved_count,
    )