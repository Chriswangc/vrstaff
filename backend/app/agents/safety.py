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

# 判定层护栏 (System One) — 仅用于观测记录
# ⚠️ 安全层是 AGENTS.md 标注的「强制收敛红线, 不可绕过」, 所以判定结果
#    **只写入 safety_checks 供 trace 展示, 不参与这里的任何判定**。
#    概率性组件不进这条判定路径 —— 4 条规则保持完全确定性。
from app.agents.judgment import guardrail as judgment_guardrail


# ============================================================
# 声明模板（企业内部知识库场景）
# ============================================================

# 规则 1: 信息声明
DISCLAIMER = "\n\n---\n以上信息仅供参考，具体以最新技术文档和系统实际配置为准。如有疑问，请联系运维或对应系统负责人。"

# 规则 2: 工单时效提示
TICKET_TIMELINE_NOTICE = "\n\n> 工单时效：P1 紧急 4 小时内响应，P2 优先 8 小时内响应，普通工单 2 个工作日内处理。"

# 规则 3: 转人工提示
# ⚠️ 必须是**可执行**的下一步, 不能只是一句"请联系 IT 服务台":
#   用户看到"已为您转交…"之后如果不知道该做什么, 对话就断在这里 ——
#   表现为"转交后停止作答", 观感上像系统崩了。
#   所以要写明: 转给谁 / 怎么找到他们 / 在等什么 / 手上要准备什么。
TRANSFER_HANDOFF = {
    "knowledge": "IT 服务台（知识与权限支持）",
    "business": "业务运营组（流程与规则咨询）",
    "troubleshoot": "IT 服务台（技术支持）",
    "claim": "工单中心（工单受理）",
    "general": "IT 服务台",
    "transfer": "IT 服务台",
}

TRANSFER_NEXT_STEPS = (
    "\n\n**接下来您可以：**\n"
    "1. 拨打内部热线 **6000** 转接受理人（工作时间 9:00-18:00）\n"
    "2. 或在【拓展】页新建工单，选择对应分类，可附上问题截图与时间点\n"
    "3. 受理人会在 30 分钟内（紧急故障 15 分钟）与您联系\n"
)


def build_transfer_hint(intent: str = "general") -> str:
    """按意图给出对应的转交说明 + 可执行的下一步"""
    target = TRANSFER_HANDOFF.get(intent or "general", TRANSFER_HANDOFF["general"])
    return (
        f"\n\n> **已为您转交【{target}】**，请稍候。"
        f"{TRANSFER_NEXT_STEPS}"
    )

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

        # ⭐ 保留一份**未经本层改写**的原文, 供转人工关键词判定使用。
        #   否则规则 1 追加的 DISCLAIMER 里的"如有疑问请联系运维"会命中关键词
        #   "联系运维" → **每次追加免责声明都会自我触发转人工**,
        #   于是正常答案也显示"已为您转交…", 用户完全看不懂为什么。
        #   实测: 未改前 {"disclaimer_added": True, "should_transfer": True} 必然同时出现。
        upstream_answer = answer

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
        # 按 intent 决定转给哪个组 —— 故障转技术支持、工单转工单中心,
        # 统一转 IT 服务台会让用户"转了但还是找不到人"
        _intent = state.get("intent") or "general"
        unresolved_count = state.get("unresolved_count", 0)
        if unresolved_count >= 3:
            answer += build_transfer_hint(_intent)
            safety_checks["should_transfer"] = True
            safety_checks["transfer_target"] = TRANSFER_HANDOFF.get(
                _intent, TRANSFER_HANDOFF["general"])
            modified = True
            self.log(f"连续 {unresolved_count} 轮未解决，建议转人工")

        # ⚠️ 只在上游原始回答里匹配, 不能匹配改写后的 answer ——
        #   否则本层自己追加的免责声明("如有疑问请联系运维")会触发转人工。
        transfer_keywords = ["联系运维", "联系IT服务台", "建议联系", "无法解决", "未找到"]
        if any(kw in upstream_answer for kw in transfer_keywords):
            if not safety_checks.get("should_transfer"):
                answer += build_transfer_hint(_intent)
                safety_checks["should_transfer"] = True
                safety_checks["transfer_target"] = TRANSFER_HANDOFF.get(
                    _intent, TRANSFER_HANDOFF["general"])
                modified = True
                self.log("高风险拒答，建议转人工")

        # 更新 agent_outputs（构建新字典，不修改原 state）
        if modified:
            for key in ["business", "knowledge", "troubleshoot", "claim"]:
                if key in agent_outputs:
                    agent_outputs[key] = answer
                    break

        # ============================================================
        # 判定护栏 (只观测, 不阻断)
        # 上线第一阶段形态: 记录判定建议到 safety_checks, 供 /api/traces
        # 展示与后续阈值调优。**刻意不接入**上面的 4 条规则 ——
        # 它们是确定性规则引擎, 加概率性组件会让红线变得不可预测。
        # 拿到金标集上的召回/误报数据后再讨论是否阻断。
        # ============================================================
        if judgment_guardrail.is_enabled():
            verdict = judgment_guardrail.screen(answer, side="output")
            safety_checks["judgment_guardrail"] = {
                "action": verdict["action"],
                "available": verdict["available"],
                "severity": verdict["severity"],
                "latency_ms": verdict["latency_ms"],
            }
            if verdict["available"] and verdict["action"] != "pass":
                self.log(
                    f"判定护栏提示: {verdict['action']} "
                    f"(severity={verdict['severity']:.1f}) — 仅记录, 未阻断"
                )

        return {
            "agent_outputs": agent_outputs,
            "safety_checks": safety_checks,
        }