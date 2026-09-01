"""
================================================================
模块名: troubleshoot.py
作用: IT工程师 Agent — 系统故障排查（错误码/服务异常/性能问题）

设计思路:
  1. 优先匹配错误码（ERR-XXXX），关联到对应 FAQ
  2. Grounded-ReAct: 强制检索 → 匹配解决方案 → 高风险拒答引导工单
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.graph_rag import grounded_retrieve


TROUBLESHOOT_SYSTEM_PROMPT = """你是企业 IT 工程师，负责帮团队排查内部系统故障。

## 回答原则
1. 严格基于上下文信息，不编造解决方案
2. 涉及错误码：先解释错误码含义和常见原因，再给出排查步骤
3. 排查步骤用编号列表（检查→验证→修复），标注涉及的系统/组件
4. 涉及性能问题：给出排查方向（CPU/内存/网络/DB）和监控工具
5. 服务不可用类问题：建议查看监控告警面板和值班群
6. 上下文信息不足时：诚实告知，建议提交工单或联系值班运维

## 上下文信息
{context}

## 用户问题
{question}

## 你的回答（技术排查，步骤清晰）"""


class TroubleshootingAgent(BaseAgent):
    """IT工程师 Agent"""

    name = "troubleshooting"
    description = "系统故障排查：错误码/服务异常/性能问题"

    def __call__(self, state: AgentState) -> dict:
        user_message = state["messages"][-1].content
        entities = state.get("entities", [])

        self.log(f"故障排查: {user_message[:50]}...")

        error_codes = [e for e in entities if e.get("type") == "error_code"]
        if error_codes:
            self.log(f"检测到错误码: {[e['canonical'] for e in error_codes]}")

        retrieval = grounded_retrieve(
            question=user_message,
            linked_entities=entities,
            top_k=5,
        )

        if retrieval["is_high_risk"]:
            self.log("检索无结果，建议提交工单")
            return {
                "agent_outputs": {
                    "troubleshoot": "抱歉，我没有找到对应的故障排查方案。建议提交 IT 工单，值班运维会尽快处理。如需转人工，请告诉我。",
                }
            }

        llm = get_llm(temperature=0.1)
        prompt = TROUBLESHOOT_SYSTEM_PROMPT.format(
            context=retrieval["context_text"],
            question=user_message,
        )

        response = llm.invoke([
            SystemMessage(content=prompt),
            HumanMessage(content=user_message),
        ])

        self.log(f"排查方案完成 ({len(response.content)} 字符)")

        return {
            "agent_outputs": {"troubleshoot": response.content},
            "retrieval_results": retrieval,
        }