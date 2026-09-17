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
    # knowledge | business | troubleshoot | claim | transfer | general
    intent: str
    
    # ---- 实体抽取 ----
    # [{"type": "system", "value": "支付网关", "canonical": "支付网关", "linked": true, "score": 0.92}]
    entities: list[dict]
    
    # ---- 检索结果 ----
    # {"vector_results": [...], "graph_results": [...], "merged": [...], "context_text": "..."}
    retrieval_results: dict
    
    # ---- 各 Agent 输出 ----
    # {"knowledge": "支付网关的主要功能...", "safety": "已添加信息声明..."}
    agent_outputs: dict
    
    # ---- 安全合规 ----
    # {"disclaimer_added": false, "sensitive_masked": false, "should_transfer": false}
    safety_checks: dict
    
    # ---- 对话元信息 ----
    conversation_id: str
    turn_count: int
    unresolved_count: int

    # ---- 用户上下文 (⭐ SPEC 2.3 节 — 注入检索权限) ----
    # 注入后检索 Agent 读取 permitted_doc_ids 下推到 ChromaDB where / Neo4j Cypher.
    # 业务层二次兜底校验在 hybrid_retrieve 内完成.
    # user_id: 用于黑名单 JSON 排除 (read_deny_user)
    # user_roles: 当前用户角色 (admin bypass 可见性检查)
    # team_id: 同团队可见性
    # permitted_doc_ids: 业务层预算的 doc_id 白名单 (None=不过滤)
    user_id: str
    user_roles: list[str]
    team_id: str
    permitted_doc_ids: list[str]


def create_initial_state(
    user_message: str,
    conversation_id: str = "",
    turn_count: int = 0,
    unresolved_count: int = 0,
    user_id: str = "",
    user_roles: list[str] | None = None,
    team_id: str = "",
    permitted_doc_ids: list[str] | None = None,
) -> AgentState:
    """
    创建初始 State

    在每次对话开始时调用，初始化所有字段的默认值

    参数:
        user_message: 用户最新消息
        conversation_id: 对话 ID
        turn_count: 当前轮次
        unresolved_count: 连续未解决轮次
        user_id: 当前用户 ID (用于权限判定)
        user_roles: 当前用户角色列表 (用于 RBAC bypass)
        team_id: 当前用户所属团队 (同团队可见性)
        permitted_doc_ids: 业务层预算的 doc_id 白名单 (注入检索 Agent)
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
        user_id=user_id,
        user_roles=list(user_roles) if user_roles else [],
        team_id=team_id,
        permitted_doc_ids=list(permitted_doc_ids) if permitted_doc_ids is not None else [],
    )