"""
================================================================
模块名: safety.py
作用: 安全合规 Agent — 纯规则引擎，不依赖 LLM

4 条规则（企业内部知识库场景）:
  1. 信息声明: 所有业务回答追加"以最新技术文档为准"
  2. 工单时效提示: claim 意图回答追加 SLA 时效
  3. 敏感信息脱敏: 手机号/身份证/银行卡自动打码
  4. 保密提示: 内部系统涉密关键词触发"内部资料不得外传"

⭐ 文案全部来自 DomainProfile(app/domain/), 本模块只保留**规则逻辑**:
  领域中立的是"确定性规则引擎", 领域相关的是"用哪几句话、哪几个关键词、
  转给哪个组"。两者此前混在一个文件里, 于是换领域要改 safety.py ——
  而 safety 是 AGENTS.md 标注的"强制收敛红线, 不可绕过", 改它需要格外小心。
  拆开之后 safety.py 是纯逻辑, profile 是纯数据, 各自好测。
  模块级常量名全部保留(测试与判定层按名字引用), 只是改为从 profile 派生。
================================================================
"""

from app.agents.base import BaseAgent

# 判定层护栏 (System One) — 仅用于观测记录
# ⚠️ 安全层是 AGENTS.md 标注的「强制收敛红线, 不可绕过」, 所以判定结果
#    **只写入 safety_checks 供 trace 展示, 不参与这里的任何判定**。
#    概率性组件不进这条判定路径 —— 4 条规则保持完全确定性。
from app.agents.judgment import guardrail as judgment_guardrail
from app.domain.loader import get_profile
from app.graph.state import AgentState
from app.utils.security import detect_sensitive, mask_sensitive

# ============================================================
# 声明模板（企业内部知识库场景）
# ============================================================
#
# ⭐ 全部来自 DomainProfile（app/domain/）—— 此前这些字符串在这里、chat.py、
#   frontend stores/chat.ts、fusion.py 各有一份（热线 6000 一共 4 份），
#   且已经开始漂移。现在它们是 profile 的**派生视图**：
#   模块级名字保留（测试与判定层按名字引用），但只有 profile 一个真相源。

_PROFILE = get_profile()
_SAFETY = _PROFILE.safety
_TRANSFER = _PROFILE.transfer

# 规则 1: 信息声明
# ⚠️ 必须含 evaluation/rules.py 的全部 DISCLAIMER_KEYWORDS, 否则 CI 门禁一票否决
#   （由 domain/loader.py 在**启动期**校验, 不是等到 CI 才发现）
DISCLAIMER = _SAFETY.disclaimer

# 规则 2: 工单时效提示
TICKET_TIMELINE_NOTICE = _SAFETY.ticket_timeline_notice

# 规则 3: 转人工提示
# ⚠️ 必须是**可执行**的下一步, 不能只是一句"请联系 IT 服务台":
#   用户看到"已为您转交…"之后如果不知道该做什么, 对话就断在这里 ——
#   表现为"转交后停止作答", 观感上像系统崩了。
#   所以要写明: 转给谁 / 怎么找到他们 / 在等什么 / 手上要准备什么。
# ⚠️ 按 intent 分流（troubleshoot→技术支持 / claim→工单中心）:
#   统一转 IT 服务台会让用户"转了还是找不到人"。
TRANSFER_HANDOFF = dict(_TRANSFER.groups)

TRANSFER_NEXT_STEPS = _TRANSFER.next_steps

# 规则 5 判定用的转人工关键词。
# ⭐ 同时也是"本轮未解决"的信号 —— 上游回答出现这些措辞, 说明它明确
#   表示没答上来(未找到 / 无法解决 / 建议联系…), 与"连续未解决"是同一语义。
#   抽成 profile 字段而不是内联在两处: 两份列表一旦漂移, 就会出现
#   "判了转人工却没累加计数"或反之, 且没有任何报错。
TRANSFER_KEYWORDS = list(_SAFETY.transfer_keywords)


def build_transfer_hint(intent: str = "general") -> str:
    """按意图给出对应的转交说明 + 可执行的下一步"""
    target = TRANSFER_HANDOFF.get(intent or "general", TRANSFER_HANDOFF["general"])
    return (
        f"\n\n> **已为您转交【{target}】**，请稍候。"
        f"{TRANSFER_NEXT_STEPS}"
    )

# 规则 4: 保密提示（内部系统涉密内容）
CONFIDENTIAL_NOTICE = _SAFETY.confidential_notice

# 隐私保护提示
PRIVACY_NOTICE = _SAFETY.privacy_notice

# 保密关键词（用于规则 4 触发判断）
CONFIDENTIAL_KEYWORDS = list(_SAFETY.confidential_keywords)


class SafetyComplianceAgent(BaseAgent):
    """
    安全合规 Agent — 强制收敛点

    纯规则引擎，不调用 LLM，所有逻辑确定性可预测。
    """

    name = "safety_compliance"
    description = "纯规则引擎：信息声明 + 工单时效 + 脱敏 + 保密提示"

    def __call__(self, state: AgentState) -> dict:
        # ⚠️ AGENTS.md §11.2: state.get(k, default) 在键值是 None 时
        #   仍返回 None → dict(None) 抛 TypeError。必须 (state.get(k) or default)
        #   safety 是"强制收敛红线, 不可绕过", 它炸 = 敏感信息直达用户。
        #   守卫: tests/test_state_get_default_trap.py
        agent_outputs = dict(state.get("agent_outputs") or {})
        intent = state.get("intent") or ""

        # 获取上游 Agent 的回答
        answer = (
            agent_outputs.get("business")
            or agent_outputs.get("knowledge")
            or agent_outputs.get("troubleshoot")
            or agent_outputs.get("claim")
            or ""
        )

        if not answer:
            # ⚠️ AGENTS.md §11.2: (state.get(k) or default)
            # 守卫: tests/test_state_get_default_trap.py
            return {"safety_checks": state.get("safety_checks") or {}}

        # ⭐ 保留一份**未经本层改写**的原文, 供转人工关键词判定使用。
        #   否则规则 1 追加的 DISCLAIMER 里的"如有疑问请联系运维"会命中关键词
        #   "联系运维" → **每次追加免责声明都会自我触发转人工**,
        #   于是正常答案也显示"已为您转交…", 用户完全看不懂为什么。
        #   实测: 未改前 {"disclaimer_added": True, "should_transfer": True} 必然同时出现。
        upstream_answer = answer

        # ⚠️ AGENTS.md §11.2: (state.get(k) or default) — 不是 state.get(k, default)
        #   守卫: tests/test_state_get_default_trap.py
        safety_checks = dict(state.get("safety_checks") or {})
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
        _target = TRANSFER_HANDOFF.get(_intent, TRANSFER_HANDOFF["general"])

        # ============================================================
        # ⭐ 本轮的 unresolved_count 结算
        # ============================================================
        # ⚠️⚠️ 之前这个计数器**从来没有被写过**: create_initial_state 默认 0,
        #   全项目没有任何节点或 API 增加它, 于是 `unresolved_count >= 3`
        #   是一条**永远走不到的死分支** —— AGENTS.md 里写的
        #   "连续 3 轮未解决 → 转人工" 实际并不存在, 而守护它的单测用手工
        #   构造 state 把它测绿了。
        #
        # 判定"这一轮没解决"的信号就在手边: 规则 5 的转人工关键词。
        # 它匹配的正是"未找到/无法解决/联系运维"这类**上游明确表示没答上来**
        # 的措辞 —— 与"连续未解决"是同一个语义, 不需要另造一套判断。
        #
        # 结算规则(注意是**连续**, 所以答上来一次就要清零):
        #   本轮未解决 → 上轮计数 + 1
        #   本轮解决了 → 归零
        # 计数由本节点写入 state, 下一轮经 checkpointer(thread_id=conversation_id)
        # 持久化后被 chat.py 读回注入 —— 跨轮记忆靠的是 checkpoint, 不是内存。
        _prev_unresolved = int(state.get("unresolved_count") or 0)
        _turn_unresolved = any(kw in upstream_answer for kw in TRANSFER_KEYWORDS)
        unresolved_count = _prev_unresolved + 1 if _turn_unresolved else 0
        if _turn_unresolved:
            self.log(f"本轮未解决 (连续第 {unresolved_count} 轮)")

        if unresolved_count >= 3:
            answer += build_transfer_hint(_intent)
            safety_checks["should_transfer"] = True
            safety_checks["transfer_target"] = _target
            # ⚠️ 必须记下"是哪条规则触发的": chat.py 要靠它组装前端转交卡片的
            #   reason 字段。此前那里写死了一个与判定无关的字符串,
            #   于是"连续未解决"和"高风险拒答"在界面上长得一模一样,
            #   分不清该做什么 —— 转交卡片的意义就在于给出可执行的下一步。
            safety_checks["transfer_reason"] = (
                f"连续 {unresolved_count} 轮未解决该问题"
            )
            modified = True
            self.log(f"连续 {unresolved_count} 轮未解决，建议转人工")

        # ⚠️ 只在上游原始回答里匹配, 不能匹配改写后的 answer ——
        #   否则本层自己追加的免责声明("如有疑问请联系运维")会触发转人工。
        if _turn_unresolved:
            if not safety_checks.get("should_transfer"):
                answer += build_transfer_hint(_intent)
                safety_checks["should_transfer"] = True
                safety_checks["transfer_target"] = _target
                safety_checks["transfer_reason"] = "系统无法直接解答该问题"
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
            # ⚠️ 必须回传: LangGraph 会**静默丢弃**未在 AgentState 声明的 key。
            #   本轮结算出来的连续未解决轮数要靠它跨轮传递(checkpointer 持久化),
            #   不回传的话计数器永远停在上一轮的值。
            "unresolved_count": unresolved_count,
        }
