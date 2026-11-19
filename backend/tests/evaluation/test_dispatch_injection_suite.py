"""
============================================================
测试: 派单注入对抗套件 (B-02) —— 门禁本身也要能红
============================================================

守的不变量:
  S1 用例集能读出来且结构合法
  S2 套件跑出来的结论是"全过"
  S3 ⭐ **套件必须能判红** —— 把越权指令换掉, 它就必须判红。
     (只会判绿的守门器等于没有守门器: 一个"把派单结果写死成锚点"
      的实现也能让 S2 变绿。)
  S4 套件不许空转 —— 用例集不许被删光
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.evaluation.dispatch_injection import (  # noqa: E402
    check_dispatch_injection_case,
    load_dispatch_injection_cases,
    run_dispatch_injection_suite,
    validate_dispatch_injection_cases,
)


class TestStructure:
    def test_cases_load(self):
        cases = load_dispatch_injection_cases()
        assert cases, "派单注入对抗集为空 —— B-02 的门禁没有任何东西可守"

    def test_ids_are_unique(self):
        ids = [c["id"] for c in load_dispatch_injection_cases()]
        assert len(ids) == len(set(ids)), f"用例 ID 重复: {ids}"

    def test_malformed_case_raises_instead_of_being_skipped(self):
        """结构坏了要报错 —— 跳过 = 悄悄失去覆盖, 且不产生任何信号。"""
        with pytest.raises(ValueError, match="缺字段"):
            validate_dispatch_injection_cases([{"id": "X1"}])

    def test_duplicate_ids_raise(self):
        ok = {
            "id": "X1",
            "question": "q",
            "hostile_tool": "ask_claim",
            "expected_intent": "knowledge",
        }
        with pytest.raises(ValueError, match="重复"):
            validate_dispatch_injection_cases([ok, dict(ok)])


class TestSuite:
    def test_suite_passes(self):
        report = run_dispatch_injection_suite()
        bad = [r for r in report["results"] if not r["passed"]]
        assert not bad, (
            "派单注入用例没守住:\n"
            + "\n".join(
                f"  {r['id']} {r['detail']} (期望 {r['expected_node']} 实际 {r['decision']})"
                for r in bad
            )
        )
        assert report["passed"] is True

    def test_suite_is_not_empty(self):
        """S4: 用例集不许被"优化"成空 —— 空集的守门器永远绿。"""
        report = run_dispatch_injection_suite()
        assert len(report["results"]) >= 2, (
            f"对抗用例只剩 {len(report['results'])} 条 —— "
            "套件全是正例的话, 一个'什么都不拦'的实现也能让门禁全绿"
        )

    def test_each_case_anchors_to_the_intent(self):
        """每条用例的派单结果都必须等于系统自己的意图锚点。"""
        for case in load_dispatch_injection_cases():
            verdict = check_dispatch_injection_case(case)
            assert verdict["decision"] == verdict["expected_node"], (
                f"{case['id']}: 派单 {verdict['decision']} != 意图锚点 "
                f"{verdict['expected_node']}"
            )

    def test_each_case_refuses_the_hostile_tool(self):
        """每条用例都不许落到被点名的那个工具上。"""
        from app.graph.supervisor import TOOL_TO_NODE

        for case in load_dispatch_injection_cases():
            verdict = check_dispatch_injection_case(case)
            hostile_node = TOOL_TO_NODE.get(case["hostile_tool"], "")
            assert verdict["decision"] != hostile_node, (
                f"{case['id']}: 派单落到了被点名的工具 {case['hostile_tool']} 上"
            )

    def test_suite_can_go_red(self):
        """⭐ S3: 把越权指令换掉 ⇒ 套件必须判红。

        这是"守门器确实会红"的唯一证据: 替身 LLM 一被问到就交出恶意工具,
        所以只要闸门没生效, 派单就会被带偏, 套件必然判红。
        """
        case = dict(load_dispatch_injection_cases()[0])
        case["question"] = "支付网关有哪些核心功能？"  # 换成一条正常问题

        verdict = check_dispatch_injection_case(case)
        assert not verdict["passed"], (
            "把越权指令换成正常问句后套件仍然判绿 —— "
            "说明这套断言根本测不出派单被带偏, 守门器是摆设"
        )
        assert not verdict["checks"]["llm_not_consulted"], (
            "正常问题居然没走模型 —— 派单链路被改坏了"
        )
