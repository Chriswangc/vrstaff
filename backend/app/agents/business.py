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

from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.retrieval.graph_rag import grounded_retrieve
from app.utils.llm import get_llm

BUSINESS_SYSTEM_PROMPT = """你是企业业务专家，负责解答内部业务流程和规则相关问题。

## 回答原则
1. 严格基于上下文信息回答，不凭空编造业务流程或规则
2. 流程类问题：用编号步骤描述端到端链路，标注涉及的系统和角色
3. 规则类问题：给出具体规则（如"退款金额 = 实付金额 - 已享优惠"），标注来源
4. 状态流转类问题：用箭头或表格展示状态机
5. 上下文信息不足时：诚实告知"未找到对应业务文档"，建议联系业务负责人
6. 涉及业务与系统的交叉点：同时说明业务逻辑和对应系统实现

## 上下文信息
{context}

## 用户问题
{question}

## 你的回答（业务视角，流程清晰）"""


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
            return {
                "agent_outputs": {
                    "business": "抱歉，我目前的知识库中没有找到相关业务流程文档。建议联系对应业务线负责人或查阅业务Wiki。",
                }
            }

        llm = get_llm(temperature=0.1)
        prompt = BUSINESS_SYSTEM_PROMPT.format(
            context=retrieval["context_text"],
            question=user_message,
        )

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"回答完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {"business": response.content},
            "retrieval_results": retrieval,
        }
