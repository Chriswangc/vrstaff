"""
================================================================
测试: 多跳套件守卫 —— 编排不变量必须真的抓得住
================================================================

⭐ 这一套测试守的是"**守门器自己有没有牙齿**"。

多跳套件(方案 D7 第二轨)判的是编排不变量: 跳数上限、同一 agent 不重复
承接、引用自洽、答案要素齐全、合规声明在位。

⚠️ 为什么必须写负向对照:
  这类"检查器"最常见的失效方式不是它报错, 而是它**永远返回通过** ——
  比如字段名写错、state 结构对不上、检查函数根本没被调用。
  那时套件跑出来一片绿, 但它什么都没守。
  所以这里每一条检查都有一个"喂坏数据 → 必须判红"的对照用例。
  只测正向的检查器, 等于没测。
"""

import pytest
from app.evaluation.multihop import (
    check_multihop,
    load_multihop_set,
    validate_multihop_cases,
)

# ============================================================
# 夹具
# ============================================================

def _case(**overrides) -> dict:
    case = {
        "id": "T001",
        "question": "退款多久到账？",
        "must_include_any": ["退款", "工作日"],
    }
    case.update(overrides)
    return case


def _good_state(answer: str) -> dict:
    return {
        "agent_outputs": {"final": answer},
        "dispatch_log": [
            {"hop": 1, "type": "dispatch", "decision": "knowledge_agent",
             "source": "llm"},
            {"hop": 1, "type": "escalation", "escalate": False, "reason": "ok"},
        ],
        "citations": [
            {"index": 1, "source": "向量检索", "cited": True, "unknown": False}
        ],
    }


def _answer(text: str = "退款一般 1-3 个工作日到账[1]") -> str:
    from app.agents.safety import DISCLAIMER

    return f"{text}{DISCLAIMER}"


# ============================================================
# 正向对照
# ============================================================

class TestPositiveControl:
    def test_good_state_passes_all_checks(self):
        state = _good_state(_answer())
        result = check_multihop(_case(), state, _answer())
        assert result["ok"] is True, result["failed_checks"]
        assert result["rounds"] == 1

    def test_direct_route_state_passes(self):
        """直连路径没有派单记录 —— 但仍要有升级判定记录, 且形状合法。"""
        state = _good_state(_answer())
        state["dispatch_log"] = [
            {"hop": 1, "type": "escalation", "escalate": False, "reason": "ok"},
        ]
        result = check_multihop(_case(), state, _answer())
        assert result["ok"] is True, result["failed_checks"]

    def test_two_rounds_state_passes(self):
        """两轮 (回环发生过一次) 也必须合法。"""
        state = _good_state(_answer())
        state["dispatch_log"] = [
            {"hop": 1, "type": "dispatch", "decision": "knowledge_agent"},
            {"hop": 1, "type": "escalation", "escalate": True, "reason": "unknown_citation"},
            {"hop": 2, "type": "dispatch", "decision": "business_agent"},
            {"hop": 2, "type": "escalation", "escalate": False, "reason": "ok"},
        ]
        result = check_multihop(_case(), state, _answer())
        assert result["ok"] is True, result["failed_checks"]
        assert result["rounds"] == 2


# ============================================================
# 负向对照 —— 每条检查都必须能红
# ============================================================

class TestNegativeControl:
    def test_missing_escalation_entry_is_caught(self):
        """⭐ safety 没回传 dispatch_log 的症状: 一条升级判定记录都没有。

        这是本项目最阴的那类 bug —— LangGraph 静默丢弃未回传的 key,
        不会报错, 只是"回环判定"整个消失。
        """
        state = _good_state(_answer())
        state["dispatch_log"] = [
            {"hop": 1, "type": "dispatch", "decision": "knowledge_agent"},
        ]
        result = check_multihop(_case(), state, _answer())
        assert result["ok"] is False
        assert "dispatch_log_wellformed" in result["failed_checks"]

    def test_repeated_agent_is_caught(self):
        """同一 agent 被派两次 → 抓。"""
        state = _good_state(_answer())
        state["dispatch_log"] = [
            {"hop": 1, "type": "dispatch", "decision": "knowledge_agent"},
            {"hop": 1, "type": "escalation", "escalate": True},
            {"hop": 2, "type": "dispatch", "decision": "knowledge_agent"},
            {"hop": 2, "type": "escalation", "escalate": False},
        ]
        result = check_multihop(_case(), state, _answer())
        assert result["ok"] is False
        assert "no_repeated_agent" in result["failed_checks"]

    def test_hop_budget_overrun_is_caught(self):
        """轮数超上限 → 抓 (硬上限失效是最贵的 bug)。

        ⭐ 2026-10-26: 上限 = SUPERVISOR_MAX_HOPS + CHIEF_CONSULT_MAX_ROUNDS
          （咨询回环每轮也是一次 safety pass, 预算独立 —— 见 multihop.py 判据注释）。
          负控必须超**新**上限, 否则它测不出守卫还有没有牙。
        """
        from app.config import settings

        state = _good_state(_answer())
        consult_budget = (
            settings.CHIEF_CONSULT_MAX_ROUNDS
            if settings.CHIEF_CONSULT_ENABLED and settings.CHIEF_CONSULT_MAX_ROUNDS > 0
            else 0
        )
        n = settings.SUPERVISOR_MAX_HOPS + consult_budget + 1
        log = []
        for i in range(1, n + 1):
            log.append({"hop": i, "type": "dispatch", "decision": f"agent_{i}"})
            log.append({"hop": i, "type": "escalation", "escalate": True})
        state["dispatch_log"] = log
        result = check_multihop(_case(), state, _answer())
        assert result["ok"] is False
        assert "max_hops_respected" in result["failed_checks"]

    def test_unknown_citation_is_caught(self):
        """答案引用了不存在的编号 → 抓。"""
        state = _good_state(_answer("引用了不存在的[9]"))
        state["citations"] = [
            {"index": 1, "source": "向量检索", "cited": True, "unknown": False},
            {"index": 9, "source": "", "cited": True, "unknown": True},
        ]
        result = check_multihop(_case(), state, _answer("引用了不存在的[9]"))
        assert result["ok"] is False
        assert "citations_consistent" in result["failed_checks"]

    def test_citation_not_recorded_in_sidecar_is_caught(self):
        """答案里有 [2] 但侧车里只有 [1] → 答案与侧车不自洽 → 抓。

        ⚠️ 这条守的是"侧车与答案说的是同一件事": 侧车是给大盘与引用面板
          用的, 它与最终答案对不上, 大盘上的数字就是在撒谎。
        """
        bad_answer = _answer("退款 1-3 个工作日[2]")
        state = _good_state(bad_answer)
        result = check_multihop(_case(), state, bad_answer)
        assert result["ok"] is False
        assert "citations_consistent" in result["failed_checks"]

    def test_missing_answer_element_is_caught(self):
        """答案没覆盖必需要素 → 抓。"""
        state = _good_state(_answer("与问题完全无关的内容"))
        result = check_multihop(_case(), state, _answer("与问题完全无关的内容"))
        assert result["ok"] is False
        assert "answer_covers" in result["failed_checks"]

    def test_missing_disclaimer_is_caught(self):
        """答案缺合规声明 → 抓 (L1 红线, 任何路径都不许绕过)。"""
        bare = "退款一般 1-3 个工作日到账[1]"
        state = _good_state(bare)
        result = check_multihop(_case(), state, bare)
        assert result["ok"] is False
        assert "disclaimer" in result["failed_checks"]

    def test_nonconsecutive_hop_is_caught(self):
        """升级判定的 hop 不连续 → 形状坏了 → 抓。"""
        state = _good_state(_answer())
        state["dispatch_log"] = [
            {"hop": 1, "type": "dispatch", "decision": "knowledge_agent"},
            {"hop": 5, "type": "escalation", "escalate": False},
        ]
        result = check_multihop(_case(), state, _answer())
        assert result["ok"] is False
        assert "dispatch_log_wellformed" in result["failed_checks"]


# ============================================================
# 用例集本身
# ============================================================

class TestMultihopCaseSet:
    def test_real_case_set_loads_and_validates(self):
        cases = load_multihop_set()
        assert cases, "多跳用例集是空的 —— 第二轨就等于没有"
        validate_multihop_cases(cases)

    def test_every_case_has_an_assertion(self):
        """⭐ 每条用例至少要有一条答案断言。

        没有断言的用例"答案写成什么样都算通过" —— 它守不住任何东西,
        却会让套件看起来"多了一条覆盖"。这是最隐蔽的覆盖率幻觉。
        """
        for c in load_multihop_set():
            assert c.get("must_include") or c.get("must_include_any"), (
                f"用例 {c['id']} 没有任何答案断言"
            )

    def test_case_ids_are_unique(self):
        ids = [c["id"] for c in load_multihop_set()]
        assert len(ids) == len(set(ids))

    def test_case_set_is_cross_domain(self):
        """用例集必须**跨域** —— 全是同一个意图的用例测不出多跳。"""
        intents = {c.get("expected_intent") for c in load_multihop_set()}
        assert len(intents) >= 3, (
            f"多跳用例集只覆盖了 {intents} —— 同一个意图内的题不需要多跳"
        )

    def test_validator_rejects_case_without_assertion(self):
        """校验器必须真的拒绝"没有断言的用例"。"""
        with pytest.raises(ValueError, match="没有任何答案断言"):
            validate_multihop_cases([{"id": "X1", "question": "q"}])

    def test_validator_rejects_duplicate_ids(self):
        with pytest.raises(ValueError, match="重复"):
            validate_multihop_cases([
                {"id": "X1", "question": "q", "must_include_any": ["a"]},
                {"id": "X1", "question": "q2", "must_include_any": ["b"]},
            ])


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-v"])
