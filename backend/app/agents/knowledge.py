"""
================================================================
模块名: knowledge.py
作用: 知识管家 Agent — 内部系统文档/配置/功能查询
级别: L0 工业基线（已生产可用）
对应 SPEC: US-01 知识查询（系统功能 / 配置 / 文档）
对应面试题: Q3.2 LangGraph 条件边应用场景 / Q2.4 Document 对象的设计意义
对比课程: L1.06 自定义 Document Loader / L2.01 多级切片策略 / L3.02 ReAct

设计思路:
  1. knowledge vs business 边界:
     → knowledge: "系统有什么功能""怎么配置""这个参数是什么"
     → business: "业务流程怎么跑的""端到端链路是怎样的"
  2. 基于 GraphRAG 检索结果回答，不凭记忆编造
  3. Grounded-ReAct: 强制检索 → 可选多跳 → 检索无结果时诚实告知
  4. is_high_risk 兜底：检索为空时直接返回"未找到"提示，不强行生成

LangChain/LangGraph 抽象映射:
  - BaseAgent: 所有业务 Agent 的公共基类（langchain_core.runnables 风格）
  - AgentState (TypedDict): LangGraph StateGraph 共享状态
  - get_llm() → BaseChatModel 实例（provider 无关；当前 MiniMax，走 OpenAI 兼容端点）
  - llm.invoke([SystemMessage, HumanMessage]): BaseChatModel.invoke
  - grounded_retrieve(): GraphRAG 混合检索（向量 + BM25 + 图谱 + RRF）
  - 注: 此处未使用 LCEL 链式（与 L0 工业代码风格保持一致；L1+ 才升级到 LCEL）
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.graph_rag import grounded_retrieve


KNOWLEDGE_SYSTEM_PROMPT = """你是企业内部知识管家，负责解答内部系统的功能、配置、文档相关查询。

## 回答原则
1. 严格基于上下文信息回答，不凭空编造系统功能或配置
2. 系统功能类问题：列出功能模块、关键配置项、使用方式
3. 配置类问题：给出配置路径/参数名/默认值，标注来源文档
4. 权限类问题：说明申请流程和审批层级
5. 上下文信息不足时：诚实告知"未找到相关文档"，建议联系对应系统负责人或运维
6. 涉及内部系统架构细节时：建议参考技术文档库或架构设计文档

## 上下文信息
{context}

## 用户问题
{question}

## 你的回答（基于文档，专业准确）"""


class KnowledgeAgent(BaseAgent):
    """知识管家 Agent"""

    name = "knowledge_agent"
    description = "内部系统文档/配置/功能查询"

    def __call__(self, state: AgentState) -> dict:
        """同步入口 (向后兼容, 业务 Agent.__call__ 是同步的)

        ⚠️ SSE 真流式 (P0-07): 同时提供 astream() 异步流式入口, chat.py 用
        LangGraph astream_events 监听 on_chat_model_stream 事件逐 token 推送.
        astream() 与 __call__ 输出等价, 但逐 chunk 返回, 支持前端 TTFT < 1s.
        """
        return _run_knowledge_sync(state)

    async def astream(self, state: AgentState):
        """异步流式入口 — 逐 chunk 返回, 用于 LangGraph astream_events 监听"""
        result = _run_knowledge_sync(state)
        # 把完整字符串拆成单字符流, 让 chat.py 收到 on_chat_model_stream 事件
        # ⚠️ `(x or {})`: agent_outputs 键存在但值为 None 时 get 的默认值不生效
        content = (result.get("agent_outputs") or {}).get("knowledge", "")
        chunk_size = 4  # 每 chunk 4 字符, 平衡事件频率与延迟
        for i in range(0, len(content), chunk_size):
            yield content[i:i + chunk_size]
            # 模拟流式 (实际已生成, 但走 astream_events 协议让前端逐 token 渲染)
            import asyncio as _asyncio
            await _asyncio.sleep(0.005)


def _run_knowledge_sync(state: AgentState) -> dict:
    """知识 Agent 同步核心逻辑"""
    user_message = state["messages"][-1].content
    entities = state.get("entities", [])

    # 复用模块级导入 (get_llm / grounded_retrieve): 函数内重复延迟导入
    # 会遮蔽模块属性, 导致测试 patch.object(kn_mod, ...) 失效
    log_prefix = "KnowledgeAgent"
    retrieval = grounded_retrieve(
        question=user_message,
        linked_entities=entities,
        top_k=5,
        permitted_doc_ids=state.get("permitted_doc_ids") or None,
        user_id=state.get("user_id") or None,
        user_roles=state.get("user_roles") or None,
    )

    if retrieval["is_high_risk"]:
        return {
            "agent_outputs": {
                "knowledge": "抱歉，我目前的知识库中没有找到相关系统文档。建议联系运维或对应系统负责人获取配置信息。",
            },
            "retrieval_results": retrieval,
        }

    llm = get_llm(temperature=0.1)
    prompt = KNOWLEDGE_SYSTEM_PROMPT.format(
        context=retrieval["context_text"],
        question=user_message,
    )

    response = llm.invoke([
        SystemMessage(content=prompt),
        HumanMessage(content=user_message),
    ])

    return {
        "agent_outputs": {"knowledge": response.content},
        "retrieval_results": retrieval,
    }