"""
================================================================
模块名: safety.py
作用: 安全合规 Agent — 纯规则引擎，不依赖 LLM

设计思路:
  1. 为什么是纯规则引擎？
     → LLM 不能自己监督自己——如果让 LLM 做安全检查，
        它可能"忘记"追加免责声明或"偷懒"跳过脱敏
     → 规则引擎是确定性的，100% 可预测，不会出现随机遗漏
  2. 保险行业 4 条强制规则:
     (1) 保险合同声明: 产品类回答强制追加"具体保障以保险合同条款为准"
     (2) 理赔时效提示: 理赔类回答追加"简单案件3-5天，30日内核定"的监管标准
     (3) 敏感信息脱敏: 手机号/身份证/银行卡自动打码（保险场景高频需要）
     (4) 投资风险提示: 投资型产品（年金/万能/分红）回答追加"不保证收益"风险提示
  3. 为什么是强制收敛点？
     → 所有业务分支必须经过此节点，架构级别保证安全
================================================================
"""

from app.agents.base import BaseAgent
from app.graph.state import AgentState
from app.utils.security import mask_sensitive, detect_sensitive


# ============================================================
# 保险专用合规声明模板
# ============================================================

# 规则 1: 保险合同声明（产品/条款类回答）
DISCLAIMER_INSURANCE = "\n\n---\n以上信息仅供参考，具体保障内容、责任免除及理赔条件以保险合同条款为准。如有疑问，请联系您的保险顾问或拨打客服热线确认。"

# 规则 2: 理赔时效提示（理赔类回答）
CLAIM_TIMELINE_NOTICE = "\n\n> 理赔时效提示：简单案件 3-5 个工作日，常规 5-15 个工作日，复杂案件 30 日内核定。达成协议后 10 日内赔款到账。"

# 规则 3: 转人工提示
TRANSFER_HINT = "\n\n> 如需进一步帮助，请联系理赔专员或拨打客服热线，我们将为您安排专人服务。"

# 规则 4: 投资型产品风险提示
INVESTMENT_RISK_WARNING = "\n\n> 风险提示：保险产品中的分红、万能账户结算利率及投连单位价值均为非保证。过往业绩不代表未来表现。购买前请充分了解风险，根据自身风险承受能力谨慎投保。"

# 隐私保护提示
PRIVACY_NOTICE = "\n\n> 已自动隐藏您的敏感信息，保障您的隐私安全。"

# 投资型产品关键词（用于规则 4 触发判断）
INVESTMENT_KEYWORDS = ["年金", "万能", "分红", "投连", "投资", "收益", "结算利率", "保底利率"]


class SafetyComplianceAgent(BaseAgent):
    """
    安全合规 Agent — 强制收敛点

    纯规则引擎，不调用 LLM。所有逻辑确定性可预测。
    """

    name = "safety_compliance"
    description = "纯规则引擎：保险合同声明 + 理赔时效 + 脱敏 + 投资风险提示"

    def __call__(self, state: AgentState) -> dict:
        agent_outputs = dict(state.get("agent_outputs", {}))
        intent = state.get("intent", "")

        # 获取上游 Agent 的回答
        answer = (
            agent_outputs.get("claim")
            or agent_outputs.get("product")
            or agent_outputs.get("troubleshoot")
            or agent_outputs.get("order_account")
            or agent_outputs.get("policy")
            or ""
        )

        if not answer:
            return {"safety_checks": state.get("safety_checks", {})}

        safety_checks = dict(state.get("safety_checks", {}))
        modified = False

        # ============================================================
        # 规则 1: 保险合同声明（产品/条款类回答）
        # ============================================================
        if not safety_checks.get("disclaimer_added"):
            answer += DISCLAIMER_INSURANCE
            safety_checks["disclaimer_added"] = True
            modified = True
            self.log("已追加保险合同声明")

        # ============================================================
        # 规则 2: 理赔时效提示（理赔类回答）
        # ============================================================
        if intent == "claim" and not safety_checks.get("claim_timeline_added"):
            answer += CLAIM_TIMELINE_NOTICE
            safety_checks["claim_timeline_added"] = True
            modified = True
            self.log("已追加理赔时效提示")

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
        # 规则 4: 投资型产品风险提示
        # ============================================================
        # 判断回答是否涉及投资型产品（用关键词匹配，不依赖 LLM）
        if not safety_checks.get("risk_warning_added"):
            is_investment = any(kw in answer for kw in INVESTMENT_KEYWORDS)
            if is_investment:
                answer += INVESTMENT_RISK_WARNING
                safety_checks["risk_warning_added"] = True
                modified = True
                self.log("已追加投资型产品风险提示")

        # ============================================================
        # 转人工判定
        # ============================================================
        unresolved_count = state.get("unresolved_count", 0)
        if unresolved_count >= 3:
            answer += TRANSFER_HINT
            safety_checks["should_transfer"] = True
            modified = True
            self.log(f"连续 {unresolved_count} 轮未解决，建议转人工")

        # 高风险拒答关键词
        transfer_keywords = ["联系理赔部", "联系理赔专员", "建议联系", "无法解决", "未找到"]
        if any(kw in answer for kw in transfer_keywords):
            if not safety_checks.get("should_transfer"):
                answer += TRANSFER_HINT
                safety_checks["should_transfer"] = True
                modified = True
                self.log("高风险拒答，建议转人工")

        # 更新 agent_outputs（构建新字典，不修改原 state）
        if modified:
            for key in ["claim", "product", "troubleshoot", "order_account", "policy"]:
                if key in agent_outputs:
                    agent_outputs[key] = answer
                    break

        return {
            "agent_outputs": agent_outputs,
            "safety_checks": safety_checks,
        }