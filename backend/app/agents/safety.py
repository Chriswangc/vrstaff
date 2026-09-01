"""
================================================================
模块名: safety.py
作用: 安全合规 Agent — 纯规则引擎，不依赖 LLM

4 条规则（企业内部知识库场景）:
  1. 信息声明: 所有业务回答追加"以最新技术文档为准"
  2. 工单时效提示: claim 意图回答追加 SLA 时效
  3. 敏感信息脱敏: 手机号/身份证/银行卡自动打码
  4. 保密提示: 内部系统涉密关键词触发"内部资料不得外传"
================================================================
"""

from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.security import mask_sensitive, detect_sensitive


# ============================================================
# 声明模板（企业内部知识库场景）
# ============================================================

# 规则 1: 信息声明
DISCLAIMER = "\n\n---\n以上信息仅供参考，具体以最新技术文档和系统实际配置为准。如有疑问，请联系运维或对应系统负责人。"

# 规则 2: 工单时效提示
TICKET_TIMELINE_NOTICE = "\n\n> 工单时效：P1 紧急 4 小时内响应，P2 优先 8 小时内响应，普通工单 2 个工作日内处理。"

# 规则 3: 转人工提示
TRANSFER_HINT = "\n\n> 如需进一步帮助，请联系 IT 服务台（内部热线 6000），我们将为您安排专人支持。"

# 规则 4: 保密提示（内部系统涉密内容）
CONFIDENTIAL_NOTICE = "\n\n> 保密提醒：以上内容涉及公司内部系统信息，仅限内部团队使用，不得外传。"

# 隐私保护提示
PRIVACY_NOTICE = "\n\n> 已自动隐藏您的敏感信息。"

# 保密关键词（用于规则 4 触发判断）
CONFIDENTIAL_KEYWORDS = ["内部系统", "架构设计", "部署拓扑", "IP 地址", "数据库配置", "密钥", "生产环境", "内网"]


class SafetyComplianceAgent(BaseAgent):
    """
    安全合规 Agent — 强制收敛点

    纯规则引擎，不调用 LLM，所有逻辑确定性可预测。
    """

    name = "safety_compliance"
    description = "纯规则引擎：信息声明 + 工单时效 + 脱敏 + 保密提示"

    def __call__(self, state: AgentState) -> dict:
        agent_outputs = dict(state.get("agent_outputs", {}))
        intent = state.get("intent", "")

        # 获取上游 Agent 的回答
        answer = (
            agent_outputs.get("business")
            or agent_outputs.get("knowledge")
            or agent_outputs.get("troubleshoot")
            or agent_outputs.get("claim")
            or ""
        )

        if not answer:
            return {"safety_checks": state.get("safety_checks", {})}

        safety_checks = dict(state.get("safety_checks", {}))
        modified = False

        # ============================================================
        # 规则 1: 信息声明
        # ============================================================
        if not safety_checks.get("disclaimer_added"):
            answer += DISCLAIMER
            safety_checks["disclaimer_added"] = True
            modified = True
            self.log("已追加信息声明")

        # ============================================================
        # 规则 2: 工单时效提示（claim 意图）
        # ============================================================
        if intent == "claim" and not safety_checks.get("ticket_timeline_added"):
            answer += TICKET_TIMELINE_NOTICE
            safety_checks["ticket_timeline_added"] = True
            modified = True
            self.log("已追加工单时效提示")

        # ============================================================
        # 规则 3: 敏感信息脱敏
        # ============================================================
        has_sensitive, detected_types = detect_sensitive(answer)
        if has_sensitive:
            answer, was_masked = mask_sensitive(answer)
            if was_masked:
                answer += PRIVACY_NOTICE
                safety_checks["sensitive_masked"] = True
                modified = True
                self.log(f"已脱敏敏感信息: {detected_types}")

        # ============================================================
        # 规则 4: 保密提示（关键词匹配，不依赖 LLM）
        # ============================================================
        if not safety_checks.get("confidential_notice_added"):
            is_confidential = any(kw in answer for kw in CONFIDENTIAL_KEYWORDS)
            if is_confidential:
                answer += CONFIDENTIAL_NOTICE
                safety_checks["confidential_notice_added"] = True
                modified = True
                self.log("已追加保密提示")

        # ============================================================
        # 转人工判定
        # ============================================================
        unresolved_count = state.get("unresolved_count", 0)
        if unresolved_count >= 3:
            answer += TRANSFER_HINT
            safety_checks["should_transfer"] = True
            modified = True
            self.log(f"连续 {unresolved_count} 轮未解决，建议转人工")

        transfer_keywords = ["联系运维", "联系IT服务台", "建议联系", "无法解决", "未找到"]
        if any(kw in answer for kw in transfer_keywords):
            if not safety_checks.get("should_transfer"):
                answer += TRANSFER_HINT
                safety_checks["should_transfer"] = True
                modified = True
                self.log("高风险拒答，建议转人工")

        # 更新 agent_outputs（构建新字典，不修改原 state）
        if modified:
            for key in ["business", "knowledge", "troubleshoot", "claim"]:
                if key in agent_outputs:
                    agent_outputs[key] = answer
                    break

        return {
            "agent_outputs": agent_outputs,
            "safety_checks": safety_checks,
        }