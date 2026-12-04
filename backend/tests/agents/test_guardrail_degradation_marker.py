"""E6 守卫: 判定护栏**不可用**必须记成降级。

背景 (方案 E6):
    safety.py 里有一层"判定护栏"(System One 判定模型), 当前形态是
    **只观测、不阻断** —— 它把建议写进 safety_checks.judgment_guardrail,
    供 /api/traces 展示与后续阈值调优。

    但 `available=False` 与 `action="pass"` 是**两回事**:
      · action="pass"     = 护栏看了这遍, 认为没问题
      · available=False   = 护栏**没给出结果**(解析失败 / 上游超时 /
                            判定服务没配), 这一轮的输出**根本没经过筛查**

    此前两者在 safety_checks 里长得几乎一样(都只是几个字段), 而
    "护栏没生效"这件事在正常使用的视角下**完全不可见** ——
    用户看到的是一份正常答案, 系统日志也是绿的。

    处置: available=False 时写一条 degradations(stage="guardrail",
    reason="guardrail_unavailable"), 让"这一轮没被筛查过"成为可观测事实。
"""

from __future__ import annotations

import pytest


def _state(**over):
    base = {
        "agent_outputs": {"knowledge": "支付网关支持限流配置[1]。"},
        "safety_checks": {},
        "intent": "knowledge",
        "dispatch_log": [],
        "degradations": [],
        "retrieval_results": {"context_text": "[1] (kb://docs/gw) 限流配置"},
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


def _patch_guardrail(mp, *, enabled: bool, available: bool, action: str = "pass"):
    """把 safety 里的护栏替身装上"""
    from app.agents import safety as safety_mod

    mp.setattr(
        safety_mod.judgment_guardrail,
        "is_enabled",
        lambda: enabled,
    )
    mp.setattr(
        safety_mod.judgment_guardrail,
        "screen",
        lambda text, side="input": {
            "action": action,
            "nouls": {},
            "severity": 0.0,
            "available": available,
            "input_tokens": 0,
            "latency_ms": None,
        },
    )


class TestGuardrailUnavailable:
    def test_unavailable_is_recorded_as_degradation(self):
        from app.agents.safety import SafetyComplianceAgent

        with pytest.MonkeyPatch.context() as mp:
            _patch_guardrail(mp, enabled=True, available=False)
            out = SafetyComplianceAgent()(_state())

        assert "guardrail_unavailable" in _reasons(out.get("degradations")), (
            f"护栏不可用没记降级: {out.get('degradations')}"
        )

    def test_degradation_records_stage_and_round(self):
        from app.agents.safety import SafetyComplianceAgent

        with pytest.MonkeyPatch.context() as mp:
            _patch_guardrail(mp, enabled=True, available=False)
            out = SafetyComplianceAgent()(_state())

        hits = [
            d for d in (out.get("degradations") or [])
            if d.get("reason") == "guardrail_unavailable"
        ]
        assert hits
        assert hits[0].get("stage") == "guardrail"
        assert hits[0].get("round") == 1

    def test_unavailable_still_records_safety_checks(self):
        """safety_checks 里那个 available=False 的记录**保留** (供 trace 展示)"""
        from app.agents.safety import SafetyComplianceAgent

        with pytest.MonkeyPatch.context() as mp:
            _patch_guardrail(mp, enabled=True, available=False)
            out = SafetyComplianceAgent()(_state())

        checks = out.get("safety_checks") or {}
        assert "judgment_guardrail" in checks
        assert checks["judgment_guardrail"]["available"] is False

    def test_available_pass_is_not_a_degradation(self):
        """⭐ 护栏正常工作**不是**降级 —— 否则每轮都会多一条噪声记录"""
        from app.agents.safety import SafetyComplianceAgent

        with pytest.MonkeyPatch.context() as mp:
            _patch_guardrail(mp, enabled=True, available=True, action="pass")
            out = SafetyComplianceAgent()(_state())

        assert "guardrail_unavailable" not in _reasons(out.get("degradations"))

    def test_available_with_flag_is_not_a_degradation(self):
        """护栏给了非 pass 建议(只记录不阻断)也不是降级"""
        from app.agents.safety import SafetyComplianceAgent

        with pytest.MonkeyPatch.context() as mp:
            _patch_guardrail(mp, enabled=True, available=True, action="escalate")
            out = SafetyComplianceAgent()(_state())

        assert "guardrail_unavailable" not in _reasons(out.get("degradations"))
        checks = out.get("safety_checks") or {}
        assert checks["judgment_guardrail"]["action"] == "escalate"

    def test_guardrail_disabled_is_not_a_degradation(self):
        """⭐ 护栏**没启用**不等于"不可用" —— 那是部署形态, 不是本次运行降级

        没启用时压根没有"筛查"这件事发生, 把它记成降级会让真实降级
        (判定服务临时挂掉)淹没在常态噪声里。
        """
        from app.agents.safety import SafetyComplianceAgent

        with pytest.MonkeyPatch.context() as mp:
            _patch_guardrail(mp, enabled=False, available=False)
            out = SafetyComplianceAgent()(_state())

        assert "guardrail_unavailable" not in _reasons(out.get("degradations"))
        checks = out.get("safety_checks") or {}
        assert "judgment_guardrail" not in checks
