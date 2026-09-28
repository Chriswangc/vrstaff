"""
================================================================
模块名: supervisor.py
作用: LLM Supervisor — 用 function calling 动态调度 subagent 的主控节点
级别: L0 工业基线 (Phase 3 从 l4_03 教学版回移并升级为真 LLM 决策)

对应 SPEC: 多智能体编排 (Supervisor 模式)
对应面试题: Supervisor vs Swarm / 为什么 agent 选择用 function calling
对比课程: l4_03_multi_agent_supervisor (启发式分发教学版)

设计思路:
  1. Supervisor 的本质: 把"选哪个 agent"从静态 if-else (route_after_entity
     的 intent→agent 硬映射) 升级为 LLM 的工具选择——每个 subagent 是一个
     tool, LLM 读工具 description 做语义路由。收益:
     → 描述即路由: 新增 agent 只写 description, 不改路由代码
     → 组合表达: "这个报错同时涉及配置和业务流程"可以被一次捕获
     → 划界模糊场景 (knowledge vs business) 由语义理解而非 few-shot 分类
  2. 单跳调度 (dispatcher 模式): supervisor 选中 subagent → subagent 执行
     → safety → fusion, 不回环。理由: 每跳一次 LLM 调用 = 一倍延迟/成本,
     而本场景 95% 的请求只需一个专业 agent; 需要多轮协作时由用户下一轮
     驱动 (checkpoint 已保上下文)。这是延迟与能力的工程折中, 不是偷懒。
  3. 失败降级: supervisor 的 LLM 调用失败 / 无 tool_calls 且无内容时,
     回退静态 intent→agent 映射 (route_after_entity 的逻辑) — LLM 调度
     是增强, 不是单点依赖。
  4. supervisor 也可以直接作答 (answer_directly tool): 处理"不需要
     查资料"的边界请求, 避免硬塞给知识管家产生幻觉式回答。

LangChain/LangGraph 抽象映射:
  - bind_tools(SUPERVISOR_AGENT_TOOLS): LLM 工具选择 (function calling)
  - AIMessage.tool_calls → 条件边 route_after_supervisor: 图级动态路由
  - 静态图 + 动态边: 编排结构确定, 决策点数据驱动
================================================================
"""

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.base import BaseCheckpointSaver

from langchain_core.tools import tool

from app.agents.base import BaseAgent
from app.agents.intent import IntentRecognitionAgent
from app.agents.entity import EntityExtractionAgent
from app.agents.knowledge import KnowledgeAgent
from app.agents.business import BusinessAgent
from app.agents.troubleshoot import TroubleshootingAgent
from app.agents.claim import ClaimAgent
from app.agents.safety import SafetyComplianceAgent
from app.agents.fusion import AnswerFusionAgent
from app.agents.general import GeneralConversationAgent
from app.agents.judgment import tool_dispatch as judgment_dispatch
from app.graph.state import AgentState
from app.utils.llm import get_llm


# ============================================================
# Subagent 工具定义 (description 即路由依据 — 写清楚"什么时候派给我")
# ============================================================

@tool
def ask_knowledge(question: str) -> str:
    """把问题转交给【知识管家】: 适合"系统是什么/怎么用/怎么配置"类问题。
    例如: 系统功能列表、参数怎么配、权限怎么申请、文档在哪、版本差异。"""
    return ""


@tool
def ask_business(question: str) -> str:
    """把问题转交给【业务专家】: 适合"业务怎么运作"类问题。
    例如: 支付/退款/审批流程怎么走、订单状态流转、业务规则、端到端链路。"""
    return ""


@tool
def ask_troubleshoot(question: str) -> str:
    """把问题转交给【IT工程师】: 适合故障与异常类问题。
    例如: 系统报错、错误码 (ERR-XXXX)、服务不可用、性能下降、登录失败。"""
    return ""


@tool
def ask_claim(question: str) -> str:
    """把问题转交给【工单专员】: 适合工单类诉求。
    例如: 提交工单、查询工单进度 (TKT-编号)、催办、工单升级。"""
    return ""


@tool
def answer_directly(answer: str) -> str:
    """不查资料、直接作答。仅限: 问候寒暄、与内部系统/业务完全无关、
    纯常识且不需要引用任何文档的问题。"""
    return ""


SUPERVISOR_AGENT_TOOLS = [ask_knowledge, ask_business, ask_troubleshoot, ask_claim]

# tool 名 → 图节点名
TOOL_TO_NODE = {
    "ask_knowledge": "knowledge_agent",
    "ask_business": "business_agent",
    "ask_troubleshoot": "troubleshooting",
    "ask_claim": "claim_agent",
}

# 静态降级映射 (与旧 route_after_entity 保持一致)
INTENT_TO_NODE = {
    "knowledge": "knowledge_agent",
    "business": "business_agent",
    "troubleshoot": "troubleshooting",
    "claim": "claim_agent",
}

SUPERVISOR_SYSTEM_PROMPT = """你是企业内部知识库智能客服的【总调度】。你的职责是把用户的问题派给最合适的专业 agent 处理。

## 派单规则
- 涉及"系统功能/配置/文档/权限申请" → ask_knowledge
- 涉及"业务流程/规则/状态流转" → ask_business
- 涉及"报错/错误码/服务异常/性能" → ask_troubleshoot
- 涉及"工单提交/进度/催办" → ask_claim
- 问候、寒暄、与内部系统无关的常识问题 → answer_directly

## 判断技巧
- 消息里有错误码 (ERR-XXXX) 或"报错/挂了/超时" → ask_troubleshoot
- 消息里有 TKT- 编号或"工单" → ask_claim
- "XX系统怎么配置"是知识问题, "退款多久到账"是业务问题
- 拿不准"知识"还是"业务"时, 依据主语: 主语是操作/系统 → ask_knowledge; 主语是业务对象 → ask_business

只调用一个工具。不要直接回答专业问题。"""


# ============================================================
# Supervisor 节点
# ============================================================

class SupervisorAgent(BaseAgent):
    """Supervisor 主控节点 — LLM 工具选择 + 静态降级"""

    name = "supervisor"
    description = "把用户问题动态调度给最合适的专业 subagent"

    def __call__(self, state: AgentState) -> dict:
        user_message = ""
        for msg in reversed(state["messages"]):
            if isinstance(msg, HumanMessage):
                user_message = msg.content
                break

        intent = state.get("intent", "") or "knowledge"
        self.log(f"调度问题: {user_message[:50]}...")

        # ============================================================
        # 判定式工具调度 (System One) — 只建议, 不执行
        # ⚠️ 刻意**不参与**下面的路由决策。理由有两个:
        #   1. 命名空间不同: supervisor 派的是 subagent (ask_knowledge 等),
        #      判定调度选的是 registry 里的诊断工具 (search_code_tool 等),
        #      两者不是同一套工具, 混用会出错。
        #   2. 第一阶段定位是观测: 先把"判定会选哪个工具、置信多少"记进
        #      state 供 /api/traces 对账, 拿到真实分布后再讨论是否采信。
        # 开关关闭时**完全不进入**, 行为与接入前一致。
        # ============================================================
        tool_suggestion: dict = {}
        if judgment_dispatch.is_enabled():
            call = judgment_dispatch.suggest(user_message)
            if call is not None:
                tool_suggestion = {
                    "tool": call.tool,
                    "arguments": call.arguments,
                    "omitted": call.omitted,
                    "confidence": call.confidence,
                    "trusted": call.trusted,
                }
                self.log(
                    f"判定工具建议(不执行): {call} trusted={call.trusted}"
                )

        # ---- LLM 工具选择 (失败降级到静态映射) ----
        try:
            llm = get_llm(temperature=0.0)
            response = llm.bind_tools(SUPERVISOR_AGENT_TOOLS).invoke([
                SystemMessage(content=SUPERVISOR_SYSTEM_PROMPT),
                HumanMessage(content=user_message),
            ])
        except Exception as e:
            self.log(f"supervisor LLM 失败, 静态降级: {type(e).__name__}: {e}")
            return {
                "supervisor_decision": INTENT_TO_NODE.get(intent, "knowledge_agent"),
                "judgment_tool_suggestion": tool_suggestion,
            }

        tool_calls = getattr(response, "tool_calls", None) or []
        if tool_calls:
            chosen = TOOL_TO_NODE.get(tool_calls[0].get("name", ""), "")
            if chosen:
                self.log(f"调度决策: {chosen} (via {tool_calls[0]['name']})")
                return {
                    "supervisor_decision": chosen,
                    "judgment_tool_suggestion": tool_suggestion,
                }
        else:
            # 无工具调用 → 直接作答 (answer_directly 未被调用时的兜底)
            content = (response.content or "").strip()
            if content:
                self.log("调度决策: 直接作答")
                return {
                    "supervisor_decision": "direct",
                    "agent_outputs": {
                        **(state.get("agent_outputs") or {}),
                        "supervisor": content,
                    },
                    "judgment_tool_suggestion": tool_suggestion,
                }

        # 形态异常 (空 tool_calls / 空内容) → 静态降级
        self.log("调度决策异常, 静态降级")
        return {
            "supervisor_decision": INTENT_TO_NODE.get(intent, "knowledge_agent"),
            "judgment_tool_suggestion": tool_suggestion,
        }


def route_after_supervisor(state: AgentState) -> str:
    """supervisor 的条件边: 决策 → subagent 节点 / 直接进入安全层"""
    decision = state.get("supervisor_decision", "")
    if decision == "direct":
        return "safety_compliance"
    if decision in INTENT_TO_NODE.values():
        return decision
    # 决策缺失 → 按意图兜底
    return INTENT_TO_NODE.get(state.get("intent", ""), "knowledge_agent")


# ============================================================
# Phase 3 HITL: 诊断暂停门 — interrupt() 真·人机协同
# ============================================================

class DiagnosticGateAgent(BaseAgent):
    """
    诊断暂停门节点

    直通: state.diagnostic_pending 为空 (非诊断路径 / 诊断已完成)
    暂停: 诊断等待用户执行查询/贴日志 → interrupt() 把图挂起,
          payload 经 SSE 下发; 用户回复后 Command(resume=...) 恢复,
          interrupt() 在重执行时返回回复值 → 带补充信息重诊断一轮
          (cap 一轮: 重诊断若仍缺信息, 直接把追问作为回答, 防无限循环)

    面试采分点: interrupt 必须放在"幂等门节点"里 — LangGraph 恢复时
    重执行整个节点, 把中断点从含副作用的业务节点里拆出来, 业务节点
    (troubleshooting) 的重跑成本就不会发生。
    """

    name = "diagnostic_gate"
    description = "诊断需要用户补充信息时暂停图, 恢复后带输入重诊断"

    def __call__(self, state: AgentState) -> dict:
        pending = state.get("diagnostic_pending") or {}
        if not pending:
            return {}

        from langgraph.types import interrupt

        reply = interrupt({
            "type": "diagnostic_waiting",
            "question": pending.get("question", ""),
        })

        # 恢复执行: 带用户补充重诊断一轮
        # ⚠️ 用模块级 TroubleshootingAgent 引用 (不函数内 import) —
        #    函数内延迟导入会绕过测试的 monkeypatch, 也让替换实现变难
        retried = TroubleshootingAgent()({
            **state,
            "diagnostic_resume_reply": str(reply) if reply else "",
            "diagnostic_resume_used": True,
            "diagnostic_pending": {},
        })

        if retried.get("diagnostic_pending"):
            # 仍缺信息: 不再二次暂停 (防循环), 把追问作为本轮回答
            return {
                "agent_outputs": {
                    "troubleshoot": retried["diagnostic_pending"].get("question", ""),
                },
                "diagnostic_pending": {},
            }
        return {**retried, "diagnostic_pending": {}}


def route_after_intent(state: AgentState) -> str:
    """意图识别后的路由: 闲聊/转人工短路, 其余 → 实体抽取 → supervisor"""
    intent = state.get("intent", "general")
    if intent == "general":
        return "general_conversation"
    if intent == "transfer":
        return "answer_fusion"
    return "entity_extraction"


# ============================================================
# Public API (Seam): 构建整图
# ============================================================

def build_supervisor_graph(checkpointer: BaseCheckpointSaver | None = None):
    """
    构建 Supervisor 编排图

    拓扑:
      intent_recognition →(条件)→ general_conversation / answer_fusion / entity_extraction
      entity_extraction → supervisor →(条件)→ 4 subagent / safety_compliance
      4 subagent + general_conversation → safety_compliance → answer_fusion → END

    checkpointer: 传入 SqliteSaver 等以启用跨请求状态持久化
    (thread_id = conversation_id, 多轮记忆由 checkpoint 承载)
    """
    workflow = StateGraph(AgentState)

    workflow.add_node("intent_recognition", IntentRecognitionAgent())
    workflow.add_node("entity_extraction", EntityExtractionAgent())
    workflow.add_node("supervisor", SupervisorAgent())
    workflow.add_node("knowledge_agent", KnowledgeAgent())
    workflow.add_node("business_agent", BusinessAgent())
    workflow.add_node("troubleshooting", TroubleshootingAgent())
    workflow.add_node("diagnostic_gate", DiagnosticGateAgent())
    workflow.add_node("claim_agent", ClaimAgent())
    workflow.add_node("general_conversation", GeneralConversationAgent())
    workflow.add_node("safety_compliance", SafetyComplianceAgent())
    workflow.add_node("answer_fusion", AnswerFusionAgent())

    workflow.set_entry_point("intent_recognition")

    workflow.add_conditional_edges(
        "intent_recognition",
        route_after_intent,
        {
            "entity_extraction": "entity_extraction",
            "general_conversation": "general_conversation",
            "answer_fusion": "answer_fusion",
        },
    )

    workflow.add_edge("entity_extraction", "supervisor")

    workflow.add_conditional_edges(
        "supervisor",
        route_after_supervisor,
        {
            "knowledge_agent": "knowledge_agent",
            "business_agent": "business_agent",
            "troubleshooting": "troubleshooting",
            "claim_agent": "claim_agent",
            "safety_compliance": "safety_compliance",
        },
    )

    # 红线: 所有业务路径强制收敛到安全合规层 (4 条规则, 不可绕过)
    # troubleshooting 先过 diagnostic_gate (HITL 暂停门) 再进安全层
    workflow.add_edge("troubleshooting", "diagnostic_gate")
    workflow.add_edge("diagnostic_gate", "safety_compliance")
    for node in ["knowledge_agent", "business_agent",
                 "claim_agent", "general_conversation"]:
        workflow.add_edge(node, "safety_compliance")

    workflow.add_edge("safety_compliance", "answer_fusion")
    workflow.add_edge("answer_fusion", END)

    if checkpointer is not None:
        return workflow.compile(checkpointer=checkpointer)
    return workflow.compile()
