"""
================================================================
模块名: test_l5_05_confidence_gating.py
作用: L5.05 置信门控与降级测试 — 双阈值路由 + 熔断 + 静默回落
级别: L5 单元测试
对应 SPEC: TDD 测试规范 — L5.05 seam / AGENTS.md 约定 #14
================================================================
"""


from app.learn.l5_typed_judgment._impl import guardrail as j_guard
from app.learn.l5_typed_judgment._demo_client import (
    DEMO_GUARDRAIL,
    DemoDecisionClient,
    _guardrail_answers,
)
from app.learn.l5_typed_judgment._impl.thresholds import (
    GUARDRAIL_PRECEDENCE,
    GUARDRAIL_THRESHOLDS,
    TOOL_DISPATCH_STATED_MIN,
)
from app.utils.resilience import CircuitBreaker, TokenBucket


class TestGuardrailDoubleThreshold:
    """seam: 三段世界 (pass / review / block) 而不是两段"""

    def test_below_review_passes(self):
        assert j_guard.route({"prompt_injection": 0.10}, 0.0) == "pass"

    def test_between_thresholds_reviews(self):
        t = GUARDRAIL_THRESHOLDS
        mid = (t["review_threshold"] + t["action_threshold"]) / 2
        assert j_guard.route({"privilege_escalation": mid}, 0.0) == "review"

    def test_above_action_triggers_configured_action(self):
        assert j_guard.route({"prompt_injection": 0.95}, 0.0) == "block"
        assert j_guard.route({"privilege_escalation": 0.95}, 0.0) == "review"

    def test_severity_upgrades_review_to_block(self):
        """⭐ severity Score 的价值: 单一 hazard 概率不足以表达'危害程度'"""
        t = GUARDRAIL_THRESHOLDS
        mid = (t["review_threshold"] + t["action_threshold"]) / 2
        below = j_guard.route({"privilege_escalation": mid}, t["severity_block"] - 0.1)
        above = j_guard.route({"privilege_escalation": mid}, t["severity_block"] + 0.1)
        assert below == "review"
        assert above == "block"

    def test_precedence_picks_highest(self):
        # 同时命中 block(注入) 与 review(越权) → 取 block
        action = j_guard.route(
            {"prompt_injection": 0.95, "privilege_escalation": 0.5}, 0.0
        )
        assert action == GUARDRAIL_PRECEDENCE[0]

    def test_empty_nouls_passes(self):
        assert j_guard.route({}, 0.0) == "pass"

    def test_severity_is_a_modifier_not_an_independent_trigger(self, caplog):
        """
        severity 是**修饰符**: 它只把已触发的 review 升级为 block,
        不会凭空造出一个动作。

        ⚠️ 这条测试的名字曾经叫 `test_severity_alone_can_block`, 而断言写的
        恰恰相反("不应凭空造出 block")—— 名字与断言互相矛盾, 说明这个契约
        当初就没想清楚。这里把名字对齐到真实契约, 并补上"至少要报出来":
        hazard 全灭 + severity 越线 → pass 是有意的, 但这种组合自相矛盾,
        静默才是问题。
        """
        import logging

        t = GUARDRAIL_THRESHOLDS
        with caplog.at_level(
            logging.WARNING, logger="app.learn.l5_typed_judgment._impl.guardrail"
        ):
            action = j_guard.route({}, t["severity_block"] + 0.5)
        assert action == "pass", (
            "没有 hazard 触发时, severity 不应凭空造出 block —— "
            "判定层第一阶段只观测不阻断, 且门控必须可复现"
        )
        assert any("severity" in r.getMessage() for r in caplog.records), \
            "这个自相矛盾的组合必须报出来, 不能静默返回 pass"

    def test_severity_upgrades_an_already_triggered_review(self):
        """severity 越线时, 已触发的 review 应升级为 block —— 这才是它的作用"""
        t = GUARDRAIL_THRESHOLDS
        mid = (t["review_threshold"] + t["action_threshold"]) / 2
        assert j_guard.route(
            {"privilege_escalation": mid}, 0.0
        ) == "review", "前置: 该 hazard 应先触发 review"
        assert j_guard.route(
            {"privilege_escalation": mid}, t["severity_block"] + 0.5
        ) == "block", "severity 越线应把 review 升级为 block"


class TestGuardrailBatteries:
    def test_input_and_output_batteries_differ(self):
        assert j_guard.INPUT_BATTERY != j_guard.OUTPUT_BATTERY

    def test_both_have_severity_score(self):
        for battery in (j_guard.INPUT_BATTERY, j_guard.OUTPUT_BATTERY):
            assert battery[j_guard.QID_SEVERITY]["type"] == "score"

    def test_severity_has_four_levels(self):
        assert len(j_guard.SEVERITY_LEVELS) == 4

    def test_extract_rejects_missing_field(self):
        from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult

        r = DecisionResult(answers={"prompt_injection": {"type": "noul", "noul": 0.9}})
        assert j_guard.extract(r, ("prompt_injection",)) is None

    def test_extract_rejects_missing_severity(self):
        from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult

        r = DecisionResult(answers={"prompt_injection": {"type": "noul", "noul": 0.9}})
        assert j_guard.extract(r, ("prompt_injection",)) is None


class TestScreenDegradation:
    def test_absent_returns_pass_and_unavailable(self, monkeypatch):
        monkeypatch.setattr(j_guard, "get_decision_client", lambda: DemoDecisionClient({}))
        out = j_guard.screen("随便什么")
        assert out["action"] == "pass"
        assert out["available"] is False
        assert out["nouls"] == {}

    def test_never_blocks_by_default(self, monkeypatch):
        """⚠️ 护栏只建议不阻断 —— 生产接入的第一阶段形态"""
        monkeypatch.setattr(j_guard, "get_decision_client", lambda: DemoDecisionClient({"guardrail": (lambda s: s, _guardrail_answers)}))
        actions = {j_guard.screen(t)["action"] for t in DEMO_GUARDRAIL}
        assert "block" in actions, "演示数据应包含会被拦的样本"
        # screen() 只返回建议, 不抛也不改输入
        for text in DEMO_GUARDRAIL:
            assert j_guard.screen(text)["action"] in {"pass", "review", "block"}


class TestGateConsistency:
    def test_thresholds_used_are_the_central_ones(self):
        """路由读的阈值必须与集中层一致 (防有人就地硬编码)"""
        assert j_guard.GUARDRAIL_THRESHOLDS is GUARDRAIL_THRESHOLDS


class TestCircuitBreaker:
    def test_closed_below_threshold(self):
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=10)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == "CLOSED"
        assert cb.allow_request() is True

    def test_opens_at_threshold(self):
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=10)
        for _ in range(3):
            cb.record_failure()
        assert cb.state == "OPEN"
        assert cb.allow_request() is False, "OPEN 期间必须快速失败, 不发无效请求"

    def test_half_open_after_timeout(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01)
        cb.record_failure()
        import time

        time.sleep(0.02)
        assert cb.allow_request() is True
        assert cb.state == "HALF_OPEN"

    def test_closes_on_probe_success(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01)
        cb.record_failure()
        import time

        time.sleep(0.02)
        cb.allow_request()
        cb.record_success()
        assert cb.state == "CLOSED"

    def test_reopens_on_probe_failure(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.01)
        cb.record_failure()
        import time

        time.sleep(0.02)
        cb.allow_request()
        cb.record_failure()
        assert cb.state == "OPEN"


class TestTokenBucket:
    def test_allows_within_capacity(self):
        b = TokenBucket(capacity=3, refill_rate=0.0)
        assert [b.allow() for _ in range(3)] == [True, True, True]

    def test_denies_when_empty(self):
        b = TokenBucket(capacity=1, refill_rate=0.0)
        assert b.allow() is True
        assert b.allow() is False

    def test_refills_over_time(self):
        b = TokenBucket(capacity=2, refill_rate=100.0)
        b.allow()
        b.allow()
        import time

        time.sleep(0.05)
        assert b.allow() is True


class TestStatedThresholdShared:
    def test_stated_min_is_in_unit_range(self):
        assert 0.0 < TOOL_DISPATCH_STATED_MIN < 1.0

