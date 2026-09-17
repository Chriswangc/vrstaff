"""
================================================================
模块名: troubleshoot.py
作用: IT工程师 Agent — 系统故障排查（含诊断模式集成）

v2 升级：KB 检索未命中时调用 DiagnosticAgent 进入诊断模式
================================================================
"""

from langchain_core.messages import HumanMessage
from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.llm import get_llm
from app.retrieval.graph_rag import grounded_retrieve


TROUBLESHOOT_SYSTEM_PROMPT = """你是保险 IT 工程师。基于提供的上下文信息帮助用户排查系统故障。

## 回答原则
1. 严格基于上下文信息，不编造解决方案
2. 涉及错误码：先解释错误码含义和常见原因，再给出排查步骤
3. 排查步骤用编号列表，标注涉及的系统/组件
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

        # KB 检索（同时检索 faqs + documents 双集合，覆盖历史故障 + 1522 条诊断记忆）
        retrieval = grounded_retrieve(
            question=user_message,
            linked_entities=entities,
            top_k=5,
            permitted_doc_ids=state.get("permitted_doc_ids") or None,
            user_id=state.get("user_id") or None,
            user_roles=state.get("user_roles") or None,
        )

        # KB 命中 → 直接返回检索结果（22.9% 场景，省最多）
        if not retrieval["is_high_risk"]:
            llm = get_llm(temperature=0.1)
            prompt = TROUBLESHOOT_SYSTEM_PROMPT.format(
                context=retrieval["context_text"],
                question=user_message,
            )
            response = llm.invoke([
                SystemMessage(content=prompt),
                HumanMessage(content=user_message),
            ])
            self.log(f"KB 命中，检索结果生成完成 ({len(response.content)} 字符)")
            return {
                "agent_outputs": {"troubleshoot": response.content},
                "retrieval_results": retrieval,
            }

        # KB 未命中 → 进入诊断模式（new!）
        self.log("KB 未命中，启动 DiagnosticAgent 诊断模式")
        diagnosis_report = self._diagnose_with_agent(state)
        return {
            "agent_outputs": {"troubleshoot": diagnosis_report},
        }

    def _diagnose_with_agent(self, state: AgentState) -> str:
        """
        诊断模式入口（new!）

        调用 DiagnosticAgent.run() 进行 ReAct 取证循环：
          - 自主工具: search_code/read_file/search_kb（Agent 直接执行）
          - 人工工具: query_db/search_log（Agent 输出指令，用户执行后贴回）
          - 元工具: conclude/ask_user/give_up（控制流程）

        异常处理: DiagnosticAgent 任何异常都不应导致整个 Agent 管线崩溃
        """
        from app.agents.diagnostic import DiagnosticAgent

        user_message = state["messages"][-1].content
        if not isinstance(user_message, str):
            user_message = str(user_message)

        try:
            diagnostic_agent = DiagnosticAgent()
            report = diagnostic_agent.run(user_message)
            self.log(f"诊断完成 ({len(report)} 字符)")
            return report
        except Exception as e:
            error_msg = (
                f"## 诊断模式启动失败\n\n"
                f"```\n{type(e).__name__}: {e}\n```\n\n"
                f"可能原因:\n"
                f"- Infinity 服务未启动（向量化/重排不可用）\n"
                f"- DeepSeek API 限流或超时\n"
                f"- 代码仓路径 {self._get_repo_path()} 不可访问\n\n"
                f"建议: 检查后端日志或联系运维"
            )
            self.log(f"诊断启动失败: {type(e).__name__}: {e}")
            return error_msg

    def _get_repo_path(self) -> str:
        """获取代码仓路径（用于错误消息）"""
        try:
            from app.config import settings
            return settings.CODE_REPO_PATH
        except Exception:
            return "(未配置)"


# ============================================================
# 补全旧版本需要的 SystemMessage 引用（保持向后兼容）
# ============================================================
from langchain_core.messages import SystemMessage
