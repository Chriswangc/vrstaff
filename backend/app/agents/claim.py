"""
================================================================
模块名: claim.py
作用: 工单专员 Agent — 工单提交/进度/升级

设计思路:
  1. 工单场景: 新建工单/查询进度/催办/升级
  2. Grounded-ReAct: 检索工单流程 FAQ + SLA 条款
  3. 检索无结果时引导用户走工单系统
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.retrieval.graph_rag import grounded_retrieve
from app.utils.llm import get_llm

CLAIM_SYSTEM_PROMPT = """你是企业工单服务专员，负责解答工单相关问题。

## 回答原则
1. 严格基于上下文信息回答，不编造工单流程
2. 提交工单类问题：说明工单系统的入口、必填字段、优先级选择建议
3. 进度查询类问题：告知查询渠道 + SLA 时效（P1 4h/P2 8h/标准 2 工作日）
4. 催办/升级类问题：说明升级流程和值班联系人
5. 工单编号格式 TKT-YYYYXXXX，查询时需要提供编号
6. 上下文不足时：诚实告知，引导用户使用工单系统或联系 IT 服务台

## 上下文信息
{context}

## 用户问题
{question}

## 你的回答（专业、准确、流程清晰）"""


class ClaimAgent(BaseAgent):
    """工单专员 Agent"""

    name = "claim_agent"
    output_key = "claim"
    description = "工单提交/进度/升级/催办"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content
        # ⚠️ AGENTS.md §11.2: (state.get(k) or default) —— 不是 state.get(k, default)
        #   守卫: tests/test_state_get_default_trap.py
        entities = state.get("entities") or []

        self.log(f"工单服务: {user_message[:50]}...")

        retrieval = grounded_retrieve(
            question=user_message,
            linked_entities=entities,
            top_k=5,
            # ⚠️ 不能 `or None`: [] = 零权限, None = 不过滤。
            # 改写后零权限用户会拿到全量语料（越权且无告警）。
            # 三态见 tests/test_permissions_semantics.py
            permitted_doc_ids=state.get("permitted_doc_ids"),
            user_id=state.get("user_id") or None,
            user_roles=state.get("user_roles") or None,
        )

        if retrieval["is_high_risk"]:
            self.log("检索无结果，引导联系 IT 服务台")
            return {
                "agent_outputs": {
                    "claim": "抱歉，我没有找到对应的工单流程信息。建议直接联系 IT 服务台（内部热线 6000）或登录工单系统提交。",
                }
            }

        llm = get_llm(temperature=0.1)
        prompt = CLAIM_SYSTEM_PROMPT.format(
            context=retrieval["context_text"],
            question=user_message,
        )

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"工单回答完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {"claim": response.content},
            "retrieval_results": retrieval,
        }
