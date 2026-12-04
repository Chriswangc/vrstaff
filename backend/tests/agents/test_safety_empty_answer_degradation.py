"""E9 守卫: 上游空答案时, 安全层**不得**整层跳过。

背景 (方案 E9):
    safety.py 里有一段"上游没给答案就直接 return"的短路。它的本意是
    "没有答案可改写就别改写了", 但实际后果是这条路径上:

      · 没有免责声明 (合规声明缺失)
      · 没有脱敏 / 保密提示
      · 没有降级标记 (用户以为拿到的是正常答案)

    随后 fusion 用自己的兜底文案把答案发给用户 —— 而那条兜底文案
    **同样没有免责声明**。于是"安全层是强制收敛红线, 不可绕过"这句话
    在这条路径上是**假的**: 用户确实收到了没经过合规处理的文本。

    处置: 产一个兜底答案 + 记 degradations, 然后**继续走 4 条规则**。
    免责声明于是落在兜底答案上, 合规声明不再缺失。

⭐ 另一个容易踩的坑: 兜底文案里通常有"联系运维"这类词, 而它是
   safety 的转人工关键词之一。所以**判据必须用上游原文(空)**,
   不能用兜底后的文本 —— 否则"上游没答案"会自触发转人工。
"""

from __future__ import annotations

import pytest


def _state(**over):
    """最小 state (safety 层用到的字段)"""
    base = {
        "agent_outputs": {},
        "safety_checks": {},
        "intent": "knowledge",
        "dispatch_log": [],
        "degradations": [],
        "retrieval_results": {},
        "unresolved_count": 0,
    }
    base.update(over)
    return base


def _reasons(degradations) -> set[str]:
    return {
        d.get("reason")
        for d in (degradations or [])
        if isinstance(d, dict)
    }


class TestEmptyUpstreamAnswer:
    def test_degradation_is_recorded(self):
        """降级必须可见 —— 否则用户以为拿到的是正常答案"""
        from app.agents.safety import SafetyComplianceAgent

        out = SafetyComplianceAgent()(_state())
        assert "empty_upstream_answer" in _reasons(out.get("degradations")), (
            f"空答案没记降级: {out.get('degradations')}"
        )

    def test_fallback_answer_is_produced(self):
        """必须产兜底答案 —— 否则用户看到的是空白

        ⭐ 断言的是**兜底正文**(profile 的 no_result_text), 不是"某个值非空"。
          后者太弱: 摘掉兜底之后答案只剩免责声明, 照样"非空" ——
          守卫看不见这个变异(实测: 变异脚本里"空答案不再产兜底答案"这条
          **没让本守卫变红**, 差点被当成"这条变异无害")。
        """
        from app.agents.answer_prompt import no_result_text
        from app.agents.safety import SafetyComplianceAgent

        out = SafetyComplianceAgent()(_state())
        outputs = out.get("agent_outputs") or {}
        merged = "\n".join(str(v) for v in outputs.values())
        assert no_result_text("knowledge") in merged, (
            f"兜底正文不在答案里 —— 用户看到的是空白/只剩声明: {outputs}"
        )

    def test_disclaimer_is_still_added(self):
        """⭐ 合规声明不得缺失 —— 这条路径以前整层跳过了安全层"""
        from app.agents.safety import DISCLAIMER, SafetyComplianceAgent

        out = SafetyComplianceAgent()(_state())
        outputs = out.get("agent_outputs") or {}
        merged = "\n".join(str(v) for v in outputs.values())
        assert DISCLAIMER in merged, (
            "空答案路径没有加免责声明 —— 合规声明在这条路径上缺失"
        )
        assert (out.get("safety_checks") or {}).get("disclaimer_added") is True

    def test_fallback_lands_on_a_fusion_readable_key(self):
        """⭐ 兜底答案必须落在 fusion **读得到**的键上

        fusion 按 profile.fusion_priority 选主答案。写进自造的键
        (比如 "safety_fallback") 就选不中 → 兜底答案与免责声明一起被丢掉。
        """
        from app.agents.safety import SafetyComplianceAgent
        from app.domain.loader import get_profile

        out = SafetyComplianceAgent()(_state())
        outputs = out.get("agent_outputs") or {}
        priority = set(get_profile().fusion_priority)
        hit = priority & set(outputs)
        assert hit, (
            f"兜底答案写在了 {set(outputs)}, fusion_priority={priority} —— 选不中"
        )

    def test_fallback_does_not_trigger_transfer(self):
        """⭐ 兜底文案含"联系运维"等词, 不能让转人工自触发"""
        from app.agents.safety import SafetyComplianceAgent

        out = SafetyComplianceAgent()(_state())
        checks = out.get("safety_checks") or {}
        assert checks.get("should_transfer") is not True, (
            f"空答案触发了转人工 (兜底文案自触发关键词): {checks}"
        )
        assert int(out.get("unresolved_count") or 0) == 0

    def test_escalation_does_not_fire_on_empty_answer(self):
        """空答案不构成升级理由 (升级也不会凭空变出答案)"""
        from app.agents.safety import SafetyComplianceAgent

        out = SafetyComplianceAgent()(_state())
        entries = out.get("dispatch_log") or []
        escalations = [e for e in entries if e.get("type") == "escalation"]
        assert escalations, "空答案路径也应留一条判定痕迹"
        assert escalations[-1].get("escalate") is False, (
            f"空答案触发了回环升级: {escalations[-1]}"
        )


class TestNormalAnswerUnaffected:
    def test_normal_answer_has_no_empty_degradation(self):
        from app.agents.safety import SafetyComplianceAgent

        out = SafetyComplianceAgent()(_state(
            agent_outputs={"knowledge": "支付网关支持限流配置[1]。"},
            retrieval_results={"context_text": "[1] (kb://docs/gw) 限流配置", "merged": []},
        ))
        assert "empty_upstream_answer" not in _reasons(out.get("degradations"))

    def test_normal_answer_keeps_its_key(self):
        """正常路径不能被改写成兜底键"""
        from app.agents.safety import SafetyComplianceAgent

        out = SafetyComplianceAgent()(_state(
            agent_outputs={"knowledge": "支付网关支持限流配置[1]。"},
            retrieval_results={"context_text": "[1] (kb://docs/gw) 限流配置"},
        ))
        outputs = out.get("agent_outputs") or {}
        assert "限流配置" in str(outputs.get("knowledge", "")), (
            f"正常答案被覆盖了: {outputs}"
        )

    def test_history_degradations_are_preserved(self):
        """⭐ 跨轮降级记录必须保留 (覆盖掉就看不出"这轮是补查救回来的")"""
        from app.agents.safety import SafetyComplianceAgent

        history = [{"stage": "retrieval", "reason": "path_failed", "round": 1}]
        out = SafetyComplianceAgent()(_state(
            agent_outputs={"knowledge": "答案[1]。"},
            degradations=list(history),
        ))
        reasons = _reasons(out.get("degradations"))
        assert "path_failed" in reasons, (
            f"历史降级被冲掉了: {out.get('degradations')}"
        )


class TestFallbackHelpers:
    def test_fallback_answer_key_is_in_fusion_priority(self):
        from app.agents.safety import _fallback_answer_key
        from app.domain.loader import get_profile

        key = _fallback_answer_key()
        assert key in get_profile().fusion_priority

    def test_fallback_answer_uses_profile_no_result_text(self):
        """⭐ 兜底正文来自 profile 的 no_result_text (唯一真相源)"""
        from app.agents.answer_prompt import no_result_text
        from app.agents.safety import _fallback_answer

        assert _fallback_answer("knowledge") == no_result_text("knowledge")

    def test_fallback_answer_survives_unknown_intent(self):
        """未知意图不能抛异常 —— 降级路径抛异常 = 把降级变成崩溃"""
        from app.agents.safety import _fallback_answer

        text = _fallback_answer("不存在的意图")
        assert isinstance(text, str) and text.strip()

    def test_fallback_answer_survives_empty_no_result_text(self):
        """话术为空时也要有兜底 (no_result_text 对空话术是故意抛的)"""
        from app.agents import safety as safety_mod

        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(
                safety_mod,
                "no_result_text",
                lambda _intent: (_ for _ in ()).throw(ValueError("话术为空")),
            )
            text = safety_mod._fallback_answer("knowledge")
        assert isinstance(text, str) and text.strip()
