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

from app.agents.answer_prompt import build_answer_prompt, no_result_text
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.retrieval.graph_rag import grounded_retrieve
from app.utils.llm import chat_invoke, get_llm

# ⭐ 答案 prompt 统一模板 (2026-10-21, 方案 D3): 契约与脚手架归
#   answer_prompt.build_answer_prompt, 这里只声明领域人格与领域原则。
CLAIM_PERSONA = "企业工单服务专员，负责解答工单相关问题"
CLAIM_PRINCIPLES = (
    "提交工单类问题：说明工单系统的入口、必填字段、优先级选择建议",
    "进度查询类问题：告知查询渠道 + SLA 时效（P1 4h/P2 8h/标准 2 工作日）",
    "催办/升级类问题：说明升级流程和值班联系人",
    "工单编号格式 TKT-YYYYXXXX，查询时需要提供编号",
)
CLAIM_OUTPUT_HINT = "专业、准确、流程清晰"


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
            return self.with_producer(state, {
                "agent_outputs": {
                    # ⭐ 话术来自 profile (RoleSpec.no_result_text), 不硬编码
                    "claim": no_result_text("claim"),
                }
            })

        llm = get_llm(temperature=0.1)
        prompt = build_answer_prompt(
            persona=CLAIM_PERSONA,
            principles=CLAIM_PRINCIPLES,
            context=retrieval["context_text"],
            question=user_message,
            output_hint=CLAIM_OUTPUT_HINT,
        )

        # ⚠️ 经 chat_invoke (唯一出口): 熔断 + 限流 + llm span。
        response = chat_invoke(
            llm,
            [
                SystemMessage(content=prompt),
                HumanMessage(content=user_message),
            ],
            node="claim_agent",
        )

        self.log(f"工单回答完成 ({len(response.content)} 字符)")

        return self.with_producer(state, {
            "agent_outputs": {"claim": response.content},
            "retrieval_results": retrieval,
        })
