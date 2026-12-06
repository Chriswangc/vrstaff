"""
================================================================
守卫: 评估口径 —— **追问轮**（ask_user 中断）没有对外答案
================================================================
为什么要有这条守卫
------------------
`ask_user` 触发图中断时，用户收到的是**追问**（SSE `interrupt` 事件），
模型在调用工具前吐出的那段文字是**中间推理** —— 生产路径会把它**丢掉**
（工具步的正文不是答案，见 `api/chat.py`）。

⇒ 拿那段中间推理去判「答案带没带合规声明」是**测错了东西**：
   门禁在为一条**用户根本没看到**的文本扣分。

⭐ 本守卫钉住两件事：
  1. 追问轮被**认出来**（`_interrupt_info`）；
  2. 追问轮**不进**覆盖率类指标的分母，但**单独计数、单独可见**
     （少算的分母不报出来 = 偷偷缩小分母）。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.evaluation.runner import (  # noqa: E402
    _interrupt_info,
    run_ci_gate,
    scoring_policy,
)


def _row(cid: str, *, disclaimer: bool = True, applicable: bool = True) -> dict:
    """一条逐条结果（形状与 runner 的 `result` 一致）。"""
    return {
        "id": cid,
        "l1": {"checks": {"disclaimer": {"passed": disclaimer}, "sensitive": {"passed": True}}},
        "l2": {"checks": {"keyword_coverage": {"score": 1.0}}},
        "composite": 1.0 if applicable else None,
        "passed": True if applicable else None,
        "applicable": applicable,
        "interrupted": not applicable,
        "pack": {
            "passed": True,
            "score": 1.0,
            "checks": {},
            "metrics": {"notice_coverage": 1.0, "transfer_landing": None},
        },
    }


class TestInterruptDetection:
    """追问轮的识别。"""

    def test_ask_user_tool_call_marks_the_turn_as_interrupted(self) -> None:
        class _Msg:
            tool_calls = [
                {"name": "ask_user", "args": {"question": "你说的是哪个系统？"}, "id": "c1"}
            ]
            content = "我需要确认一下"

        state = {"messages": [_Msg()]}
        interrupted, question = _interrupt_info(state)
        assert interrupted is True
        assert question == "你说的是哪个系统？"

    def test_a_normal_answer_is_not_interrupted(self) -> None:
        class _Msg:
            tool_calls = []
            content = "答案正文"

        assert _interrupt_info({"messages": [_Msg()]}) == (False, "")

    def test_other_tool_calls_are_not_interrupts(self) -> None:
        class _Msg:
            tool_calls = [{"name": "knowledge_search", "args": {"query": "x"}, "id": "c1"}]
            content = ""

        assert _interrupt_info({"messages": [_Msg()]}) == (False, "")


class TestScoringPolicy:
    """⭐ 追问轮**该怎么评**（纯函数，可直接单测）。

    ⚠️ 为什么这层要单独测：口径藏在 `run_case` 流程里时，
       守卫只能靠"跑整条用例"验证 ⇒ 测不到中间决策
       （例如"追问轮要不要要求合规声明"）。
    """

    @staticmethod
    def _interrupted_state() -> dict:
        class _Msg:
            tool_calls = [
                {"name": "ask_user", "args": {"question": "哪个系统？"}, "id": "c1"}
            ]
            content = ""

        return {"messages": [_Msg()]}

    @staticmethod
    def _normal_state() -> dict:
        class _Msg:
            tool_calls = []
            content = "答案正文"

        return {"messages": [_Msg()]}

    def test_a_normal_turn_is_scored_normally(self) -> None:
        case = {
            "expected_notices": ["disclaimer"],
            "must_include": ["SLA"],
        }
        policy = scoring_policy(case, self._normal_state())
        assert policy["interrupted"] is False
        assert policy["must_have_disclaimer"] is True
        assert policy["must_include"] == ["SLA"]
        assert policy["use_llm_layers"] is True

    def test_an_interrupted_turn_is_not_scored_as_an_answer(self) -> None:
        """⭐ 追问轮：不要求声明、不查关键词、不跑 L3/L4。"""
        case = {
            "expected_notices": ["disclaimer"],
            "must_include": ["SLA"],
        }
        policy = scoring_policy(case, self._interrupted_state())
        assert policy["interrupted"] is True
        assert policy["pending_question"] == "哪个系统？"
        # ⚠️ 这三条各自都会被探针单独打红 ⇒ 缺一条就红
        assert policy["must_have_disclaimer"] is False
        assert policy["must_include"] == []
        assert policy["use_llm_layers"] is False
        # 用例本身仍然"期望带条款"（事实不变，只是不适用）
        assert policy["expect_notices"] is True


class TestGateDenominator:
    """⭐ 追问轮不进分母，但必须**看得见**。"""

    def test_interrupted_rows_are_excluded_from_the_denominator(self) -> None:
        rows = [
            _row("G001"),
            _row("G002"),
            _row("G003"),
            # 两条追问轮：它们的 disclaimer 检查是"红"的（中间推理没有声明）
            _row("G011", disclaimer=False, applicable=False),
            _row("G015", disclaimer=False, applicable=False),
        ]
        gate = run_ci_gate(rows)
        g = gate["gate"]
        assert g["evaluated_count"] == 3
        assert g["interrupted_count"] == 2
        assert sorted(g["interrupted_cases"]) == ["G011", "G015"]
        # ⭐ 分母是 3（不是 5）⇒ 覆盖率按已评估的 3 条算
        assert g["disclaimer_coverage"] == 100.0
        assert gate["passed"] is True

    def test_a_failing_applicable_row_still_fails_the_gate(self) -> None:
        rows = [
            _row("G001"),
            _row("G003", disclaimer=False),
            _row("G011", disclaimer=False, applicable=False),
        ]
        gate = run_ci_gate(rows)
        assert gate["passed"] is False
        assert any("声明" in v for v in gate["veto_reasons"])
        # ⚠️ 失败的分母里**不含**追问轮
        assert gate["gate"]["evaluated_count"] == 2

    def test_all_interrupted_is_a_failure_not_a_pass(self) -> None:
        """全部都是追问轮 ⇒ **判失败**（不是"没有不合格项所以通过"）。"""
        rows = [
            _row("G011", applicable=False),
            _row("G015", applicable=False),
        ]
        gate = run_ci_gate(rows)
        assert gate["passed"] is False
        assert gate["veto_reasons"]
        assert gate["gate"]["interrupted_count"] == 2
