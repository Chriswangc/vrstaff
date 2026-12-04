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

from app.agents.answer_prompt import build_answer_prompt, no_result_answer
from app.agents.base import BaseAgent, message_text
from app.agents.retrieval_args import retrieve_for_answer
from app.agents.retrieval_truth import append_unreliable_notice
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
        user_message = message_text(state["messages"][-1].content)

        self.log(f"业务咨询: {user_message[:50]}...")

        # ⭐ 检索装配只有一处 (app/agents/retrieval_args.py): 参数与三态权限语义
        #   都是单源。`retrieve=grounded_retrieve` 里的名字是**本模块的全局名**,
        #   测试靠 monkeypatch 本模块属性来替身它 ⇒ 必须在调用时解析。
        retrieval = retrieve_for_answer(
            state,
            question=user_message,
            retrieve=grounded_retrieve,
        )

        if retrieval["is_high_risk"]:
            self.log("检索无结果，引导联系业务负责人")
            return self.with_producer(state, {
                "agent_outputs": {
                    # ⭐ 话术来自 profile (RoleSpec.no_result_text), 不硬编码
                    # ⭐⭐ 带上降级说明 (2026-10-29 修): 检索全灭时要说
                    #   "暂时查不了", 而不是"业务流程文档里没有"。
                    "business": no_result_answer(
                        "business", retrieval.get("failed_paths")
                    ),
                },
                # ⭐ S3 · B1 (SPEC orchestration-review-fix-spec): 高风险早退
                #   分支同样要回传检索结果 —— safety 的 context_text 与
                #   citations 侧车都从它取; 漏回传 = 该路径引用侧车恒空。
                #   三处口径以 knowledge 为准, 守卫:
                #   tests/agents/test_highrisk_retrieval_return.py
                "retrieval_results": retrieval,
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
            # ⭐ 说真话（2026-11-23）：检索"半残"（语义路故障、只剩关键词命中）时
            #   仍然作答，但必须标注依据有多弱 —— 判据与文案在
            #   app/agents/retrieval_truth.py（唯一真相源）。
            "agent_outputs": {
                "business": append_unreliable_notice(response.content, retrieval)
            },
            "retrieval_results": retrieval,
        })
