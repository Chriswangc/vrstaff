"""
================================================================
模块名: troubleshoot.py
作用: IT工程师 Agent — 系统故障排查（含诊断模式集成）
级别: L0 工业基线（已生产可用）
对应 SPEC: US-03 故障排查 / DiagnosticAgent ReAct 智能体
对应面试题: Q3.2 LangGraph 条件边应用场景 / Q3.2 ReAct 范式
对比课程: L3.02 ReAct 范式完整实现 / L3.07 死循环防护

设计思路:
  1. 二级路由：KB 命中 → 走 LLM 生成；KB 未命中 → 启动 DiagnosticAgent 诊断模式
  2. DiagnosticAgent 内部实现 ReAct 循环（自主工具 + 人工工具 + 元工具）
  3. 故障排查输出结构化：编号步骤 + 涉及系统组件 + 监控工具
  4. 错误码识别优先（entities 中的 error_code 类型直接走针对性排查）

LangChain/LangGraph 抽象映射:
  - BaseAgent: Agent 基类
  - DiagnosticAgent.run(): ReAct 循环入口（langgraph graph + 自定义节点）
  - grounded_retrieve(): GraphRAG 混合检索
  - 注: DiagnosticAgent 是 L0 内部对 ReAct 的工业实现；L3.02 会作为"教学版"重新写
================================================================
"""

import logging

from langchain_core.messages import HumanMessage

from app.agents.answer_prompt import build_answer_prompt
from app.agents.base import BaseAgent, message_text
from app.agents.evidence_injection import resolve_evidence_override
from app.agents.retrieval_args import retrieve_for_answer
from app.agents.retrieval_truth import (
    EVIDENCE_HEALTHY,
    EVIDENCE_NONE,
    EVIDENCE_UNRELIABLE,
    classify_retrieval_evidence,
    log_evidence_unreliable,
    retrieval_unreliable_notice,
)
from app.graph.state import AgentState
from app.retrieval.graph_rag import grounded_retrieve
from app.utils.llm import chat_invoke, get_llm

logger = logging.getLogger(__name__)

# ⭐ 答案 prompt 统一模板 (2026-10-21, 方案 D3): 契约与脚手架归
#   answer_prompt.build_answer_prompt, 这里只声明领域人格与领域原则。
#
# ⚠️ troubleshoot 的"无结果"路径**不走** no_result_text ——
#   KB 未命中时它进的是**诊断模式**(ReAct 取证 + HITL 追问),
#   那才是这个岗位该给用户的下一步, 而不是一句"没找到"。
#   所以 TROUBLESHOOT_ROLE.no_result_text 是 loader 要求的必填字段,
#   但在本 agent 里不消费 —— 这一点必须写清楚, 否则下一个人会以为
#   "原来这里漏了, 补上吧", 然后把诊断路径改坏。
TROUBLESHOOT_PERSONA = "保险 IT 工程师。基于提供的上下文信息帮助用户排查系统故障"
TROUBLESHOOT_PRINCIPLES = (
    "涉及错误码：先解释错误码含义和常见原因，再给出排查步骤",
    "排查步骤用编号列表，标注涉及的系统/组件",
    "涉及性能问题：给出排查方向（CPU/内存/网络/DB）和监控工具",
    "服务不可用类问题：建议查看监控告警面板和值班群",
)
TROUBLESHOOT_OUTPUT_HINT = "技术排查，步骤清晰"


class TroubleshootingAgent(BaseAgent):
    """IT工程师 Agent"""

    name = "troubleshooting"
    output_key = "troubleshoot"
    description = "系统故障排查：错误码/服务异常/性能问题"

    def __call__(self, state: AgentState) -> dict:
        user_message = message_text(state["messages"][-1].content)
        # ⚠️ AGENTS.md §11.2: (state.get(k) or default) —— 不是 state.get(k, default)
        #   本文件更敏感: 下面有 `for e in entities` 会立刻炸
        #   守卫: tests/test_state_get_default_trap.py
        entities = state.get("entities") or []

        self.log(f"故障排查: {user_message[:50]}...")

        error_codes = [e for e in entities if e.get("type") == "error_code"]
        if error_codes:
            self.log(f"检测到错误码: {[e['canonical'] for e in error_codes]}")

        # KB 检索（同时检索 faqs + documents 双集合，覆盖历史故障 + 1522 条诊断记忆）
        # ⭐ 检索装配只有一处 (app/agents/retrieval_args.py): 参数与三态权限语义
        #   都是单源。`retrieve=grounded_retrieve` 里的名字是**本模块的全局名**,
        #   测试靠 monkeypatch 本模块属性来替身它 ⇒ 必须在调用时解析。
        retrieval = retrieve_for_answer(
            state,
            question=user_message,
            retrieve=grounded_retrieve,
        )

        # ⭐⭐ 证据可信度（2026-11-23 · 浏览器级「180 秒无追问」的根因修复）
        #   「检索有命中」**不等于**「找到了答案」：
        #   语义向量路是五路召回里唯一判断**相关性**的那一路，
        #   它故障时剩下的只是 BM25 **词面**命中 —— 能命中"报错""500"这类词，
        #   却不判断命中的是不是用户问的那回事。
        #   ⇒ 证据不可信 ⇒ **不进直答分支**（宁可去取证，也不能拿弱证据冒充答案），
        #     并且把"检索半残"这件事**说给用户听**（约定 #14：降级不崩，但必须吭声）。
        #   ⚠️ 判据与文案都在 app/agents/retrieval_truth.py（唯一真相源），
        #     别在这里另写一份判据 —— 那样又会回到"两份真相源"。
        evidence = classify_retrieval_evidence(retrieval)
        degraded_notice = (
            retrieval_unreliable_notice(retrieval.get("failed_paths"))
            if evidence == EVIDENCE_UNRELIABLE
            else ""
        )

        # KB 命中 → 直接返回检索结果（省一次 LLM 调用）
        if evidence == EVIDENCE_HEALTHY:
            llm = get_llm(temperature=0.1)
            prompt = build_answer_prompt(
                persona=TROUBLESHOOT_PERSONA,
                principles=TROUBLESHOOT_PRINCIPLES,
                context=retrieval["context_text"],
                question=user_message,
                output_hint=TROUBLESHOOT_OUTPUT_HINT,
            )
            # ⚠️ 经 chat_invoke (唯一出口): 熔断 + 限流 + llm span。
            response = chat_invoke(
                llm,
                [
                    SystemMessage(content=prompt),
                    HumanMessage(content=user_message),
                ],
                node="troubleshooting",
            )
            self.log(f"KB 命中，检索结果生成完成 ({len(response.content)} 字符)")
            # ⭐ 键取 self.output_key (声明), 不再硬编码 "troubleshoot" ——
            #   硬编码的那份与 output_key 声明是**两份真相源**, 改一处不改
            #   另一处就是 fusion 读不到(ADR-0004 那类坑的复发)。
            return self.with_producer(state, {
                "agent_outputs": {self.output_key: response.content},
                "retrieval_results": retrieval,
            })

        # KB 未命中（无证据）**或** 证据不可信（弱证据）→ 进入诊断模式（new!）
        if evidence == EVIDENCE_NONE:
            self.log("KB 未命中，启动 DiagnosticAgent 诊断模式")
        else:
            self.log(
                "检索证据不可信（语义路故障，仅关键词命中）→ 启动 DiagnosticAgent 取证模式"
            )
            # ⭐ 可观测性（2026-11-23）：把「本次因证据不可信而**没直答**、
            #   改去取证」这件事记进生产日志 ——
            #   此前它只存在于返回值里 ⇒ 生产日志里**看不见**这次为什么没直答。
            #   ⚠️ 文案只有一份（在 app/agents/retrieval_truth.py），只许写
            #     证据类别与故障路径名（不许出现用户输入/答案正文/文档内容）。
            log_evidence_unreliable(logger, retrieval)
        diagnosis_report, waiting_for_user = self._diagnose_with_agent(state)

        # ⭐ 说真话: 降级说明必须落在**用户看得见的正文**上。
        #   追问(挂起)与报告(直答)两条出口都要带上 —— 只在一条上加，
        #   另一条出口就会继续"悄悄拿弱证据答"。
        if degraded_notice:
            diagnosis_report = f"{degraded_notice}\n\n{diagnosis_report}"

        # Phase 3 HITL: 诊断需要用户执行查询/贴日志 → 置 pending,
        # 由图中的 diagnostic_gate 节点 interrupt() 暂停等待用户回复。
        # 二次重入 (gate 恢复后的重诊断) 不再置 pending — 防无限循环。
        if waiting_for_user and not state.get("diagnostic_resume_used"):
            self.log("诊断需要用户补充信息 → 挂起等待输入")
            return {"diagnostic_pending": {"question": diagnosis_report}}

        return self.with_producer(state, {
            "agent_outputs": {self.output_key: diagnosis_report},
        })

    def _diagnose_with_agent(self, state: AgentState) -> tuple[str, bool]:
        """
        诊断模式入口（new!）

        调用 DiagnosticAgent.run() 进行 ReAct 取证循环：
          - 自主工具: search_code/read_file/search_kb（Agent 直接执行）
          - 人工工具: query_db/search_log（Agent 输出指令，用户执行后贴回）
          - 元工具: conclude/ask_user/give_up（控制流程）

        返回: (报告文本, 是否等待用户输入)

        异常处理: DiagnosticAgent 任何异常都不应导致整个 Agent 管线崩溃
        """
        from app.agents.diagnostic import DiagnosticAgent

        user_message = message_text(state["messages"][-1].content)
        if not isinstance(user_message, str):
            user_message = str(user_message)

        # gate 恢复后的重诊断: 把用户上一轮的补充信息并入问题上下文
        resume_reply = state.get("diagnostic_resume_reply")
        if resume_reply:
            user_message = f"{user_message}\n\n[用户补充] {resume_reply}"

        try:
            # ⚠️ 必须把本轮 state 的检索范围交给 DiagnosticAgent。
            #   工具层拿不到 state, 曾经因此干脆不传 permitted_doc_ids,
            #   等于让诊断路径**全量召回**并把结果逐字拼进用户可见答案。
            #   scope 在 DiagnosticAgent 构造期闭包注入工具, 模型不可见、不可改。
            #   注意这里**不能**写 `or None`: [] 是"对所有文档都无权"。
            diagnostic_agent = DiagnosticAgent(
                permitted_doc_ids=state.get("permitted_doc_ids"),
                # ⚠️ 证据态注入档位(E2E 用)同样传下去 —— 让诊断 KB 通道与主检索口
                #   看到**同一个**档位, 否则同一个请求里两边判定会打架。
                evidence_override=resolve_evidence_override(state),
            )
            report = diagnostic_agent.run(user_message)
            self.log(f"诊断完成 ({len(report)} 字符)")
            return report, diagnostic_agent.waiting_for_user
        except Exception as e:
            error_msg = (
                f"## 诊断模式启动失败\n\n"
                f"```\n{type(e).__name__}: {e}\n```\n\n"
                f"可能原因:\n"
                f"- LLM API 限流或超时\n"
                f"- 代码仓路径 {self._get_repo_path()} 不可访问\n\n"
                f"建议: 检查后端日志或联系运维"
            )
            self.log(f"诊断启动失败: {type(e).__name__}: {e}")
            return error_msg, False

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
