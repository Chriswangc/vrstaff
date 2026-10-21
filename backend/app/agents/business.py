"""
================================================================
模块名: business.py
作用: 业务专家 Agent — 业务流程/规则咨询

设计思路:
  1. knowledge vs business 边界:
     → knowledge: "系统有什么功能""怎么配置"（技术视角）
     → business: "支付流程怎么跑的""订单状态流转""退款规则"（业务视角）
  2. 基于 GraphRAG 检索业务流程文档和 FAQ
  3. 回答时用流程图/步骤序列描述端到端链路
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
BUSINESS_PERSONA = "企业业务专家，负责解答内部业务流程和规则相关问题"
BUSINESS_PRINCIPLES = (
    "流程类问题：用编号步骤描述端到端链路，标注涉及的系统和角色",
    "规则类问题：给出具体规则（如\"退款金额 = 实付金额 - 已享优惠\"），标注来源",
    "状态流转类问题：用箭头或表格展示状态机",
    "涉及业务与系统的交叉点：同时说明业务逻辑和对应系统实现",
)
BUSINESS_OUTPUT_HINT = "业务视角，流程清晰"


class BusinessAgent(BaseAgent):
    """业务专家 Agent"""

    name = "business_agent"
    output_key = "business"
    description = "业务流程/规则咨询"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content
        # ⚠️ AGENTS.md §11.2: 必须 (state.get(k) or default) 不是 state.get(k, default)
        #   键存在但值为 None 时后者仍返回 None, 下游 grounded_retrieve 会炸
        #   守卫: tests/test_state_get_default_trap.py
        entities = state.get("entities") or []

        self.log(f"业务咨询: {user_message[:50]}...")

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
            self.log("检索无结果，引导联系业务负责人")
            return self.with_producer(state, {
                "agent_outputs": {
                    # ⭐ 话术来自 profile (RoleSpec.no_result_text), 不硬编码
                    "business": no_result_text("business"),
                }
            })

        llm = get_llm(temperature=0.1)
        prompt = build_answer_prompt(
            persona=BUSINESS_PERSONA,
            principles=BUSINESS_PRINCIPLES,
            context=retrieval["context_text"],
            question=user_message,
            output_hint=BUSINESS_OUTPUT_HINT,
        )

        # ⚠️ 经 chat_invoke (唯一出口): 熔断 + 限流 + llm span。
        response = chat_invoke(
            llm,
            [
                SystemMessage(content=prompt),
                HumanMessage(content=user_message),
            ],
            node="business_agent",
        )

        self.log(f"回答完成 ({len(response.content)} 字符)")

        return self.with_producer(state, {
            "agent_outputs": {"business": response.content},
            "retrieval_results": retrieval,
        })
