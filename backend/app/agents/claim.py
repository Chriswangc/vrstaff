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

from app.agents.answer_prompt import build_answer_prompt, no_result_answer
from app.agents.base import BaseAgent, message_text
from app.agents.retrieval_args import retrieve_for_answer
from app.agents.retrieval_truth import append_unreliable_notice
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
        user_message = message_text(state["messages"][-1].content)

        self.log(f"工单服务: {user_message[:50]}...")

        # ⭐ 检索装配只有一处 (app/agents/retrieval_args.py): 参数与三态权限语义
        #   都是单源。`retrieve=grounded_retrieve` 里的名字是**本模块的全局名**,
        #   测试靠 monkeypatch 本模块属性来替身它 ⇒ 必须在调用时解析。
        retrieval = retrieve_for_answer(
            state,
            question=user_message,
            retrieve=grounded_retrieve,
        )

        if retrieval["is_high_risk"]:
            self.log("检索无结果，引导联系 IT 服务台")
            return self.with_producer(state, {
                "agent_outputs": {
                    # ⭐ 话术来自 profile (RoleSpec.no_result_text), 不硬编码
                    # ⭐⭐ 带上降级说明 (2026-10-29 修): 检索全灭时要说
                    #   "暂时查不了", 而不是"工单流程里没有"。
                    "claim": no_result_answer("claim", retrieval.get("failed_paths")),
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
            # ⭐ 说真话（2026-11-23）：检索"半残"（语义路故障、只剩关键词命中）时
            #   仍然作答，但必须标注依据有多弱 —— 判据与文案在
            #   app/agents/retrieval_truth.py（唯一真相源）。
            "agent_outputs": {
                "claim": append_unreliable_notice(response.content, retrieval)
            },
            "retrieval_results": retrieval,
        })
