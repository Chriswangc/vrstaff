"""
================================================================
模块名: test_l5_04_tool_dispatch.py
作用: L5.04 工具调度测试 — 闭集提取 / stated 省略 / 最小置信
级别: L5 单元测试
对应 SPEC: TDD 测试规范 — L5.04 seam
================================================================
"""

import pytest
from app.learn.l5_typed_judgment._demo_client import (
    DEMO_TOOLS,
    DemoDecisionClient,
    _tool_args_answers,
    _tool_pick_answers,
)
from app.learn.l5_typed_judgment._impl import tool_dispatch as j_dispatch
from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult
from app.learn.l5_typed_judgment._impl.thresholds import (
    TOOL_DISPATCH_MIN_CONFIDENCE,
)


class TestReadOnlyWhitelist:
    """seam: 有状态 / 终止语义的工具绝不进判定调度"""

    def test_excludes_stateful_tools(self):
        for name in ("conclude_tool", "ask_user_tool", "give_up_tool"):
            assert name not in j_dispatch.READ_ONLY_TOOLS

    def test_includes_read_only_tools(self):
        for name in ("search_code_tool", "read_file_tool",
                     "search_kb_tool", "search_log_tool"):
            assert name in j_dispatch.READ_ONLY_TOOLS

    def test_dispatcher_only_exposes_whitelisted(self):
        d = j_dispatch.build_dispatcher()
        assert set(d.tools) <= j_dispatch.READ_ONLY_TOOLS
        assert d.tools, "白名单不应为空"


class TestClosedSetExtraction:
    """seam: 签名里的 Literal / list[Literal] / bool 自动纳管"""

    def test_literal_becomes_choice(self):
        from typing import Literal

        def f(mode: Literal["fast", "safe"]) -> str:
            return mode

        assert j_dispatch.extract_closed_sets(f) == {
            "mode": ("choice", ("fast", "safe"))
        }

    def test_list_literal_becomes_set(self):
        from typing import Literal

        def f(syms: list[Literal["A", "B", "C"]]) -> str:
            return "".join(syms)

        shape, values = j_dispatch.extract_closed_sets(f)["syms"]
        assert shape == "set" and tuple(values) == ("A", "B", "C")

    def test_bool_becomes_flag(self):
        def f(verbose: bool) -> str:
            return ""

        assert j_dispatch.extract_closed_sets(f)["verbose"][0] == "flag"

    def test_plain_types_are_ignored(self):
        """自由文本/数字不该生成问题 —— 留函数默认值即可"""
        def f(query: str, n: int = 10) -> str:
            return query * n

        assert j_dispatch.extract_closed_sets(f) == {}

    def test_current_project_tools_have_no_literal(self):
        """现有工具都是裸 str → 自动检测为空, 靠手写 ArgSpec 兜住"""
        from app.learn.l5_typed_judgment._impl.tool_catalog import get_registry

        for t in get_registry(include_mcp=False):
            fn = getattr(t, "func", None) or getattr(t, "_run", None)
            if callable(fn):
                assert j_dispatch.extract_closed_sets(fn) == {}, (
                    f"{t.name} 出现了自动检测, 需确认 ArgSpec 与 Literal 不冲突"
                )


class TestArgQuestions:
    def test_every_choice_has_a_stated_noul(self):
        """⭐ 没有 stated 问的闭集参数是 bug —— 模型只能瞎猜还猜得很自信"""
        d = j_dispatch.build_dispatcher()
        for tool in d.tools:
            qs = d.arg_questions(tool)
            for qid, q in qs.items():
                if q["type"] == "choice":
                    assert f"{qid}?" in qs, f"{tool}.{qid} 缺 stated 问"
                    assert qs[f"{qid}?"]["type"] == "noul"

    def test_options_are_function_acceptable_values(self):
        d = j_dispatch.build_dispatcher()
        for q in d.arg_questions("search_code_tool").values():
            if q["type"] == "choice":
                assert set(q["criteria"]) <= {"all", "current"}

    def test_questions_cached(self):
        d = j_dispatch.build_dispatcher()
        assert d.arg_questions("search_kb_tool") is d.arg_questions("search_kb_tool")


class TestStatedOmission:
    """⭐ stated 机制: 用户没提的参数必须省略, 而不是瞎挑一个"""

    def _two_phase(self):
        pick = DemoDecisionClient({"tool_dispatch": (lambda s: s, _tool_pick_answers)})
        args = DemoDecisionClient({"tool_dispatch": (lambda s: s, _tool_args_answers)})

        class _C:
            def ask(self, state, questions, *, purpose):
                if j_dispatch.QID_TOOL in questions:
                    return pick.ask(state, questions, purpose=purpose)
                return args.ask(state, questions, purpose=purpose)

        return _C()

    def test_omits_when_user_did_not_mention(self):
        d = j_dispatch.build_dispatcher()
        cmd = "帮我搜一下代码里哪里用了限流配置"
        call = d(cmd, client=self._two_phase())
        assert call.tool == "search_code_tool"
        assert call.arguments == {}, "用户没说范围 → 参数必须省略"
        assert "repo_scope" in call.omitted

    def test_fills_when_user_did_mention(self):
        d = j_dispatch.build_dispatcher()
        cmd = "在当前这个项目里找一下支付回调的实现"
        call = d(cmd, client=self._two_phase())
        assert call.arguments == {"repo_scope": "current"}
        assert call.omitted == []

    def test_demo_data_exercises_both_paths(self):
        omitted = any(r["args"].get("repo_scope", {}).get("stated", 1) < 0.5
                      for r in DEMO_TOOLS.values())
        stated = any(r["args"].get("repo_scope", {}).get("stated", 0) >= 0.5
                     for r in DEMO_TOOLS.values())
        assert omitted and stated, "演示数据必须同时覆盖省略与填充两条路径"


class TestConfidence:
    """seam: 取最弱一环, 不相乘"""

    def _two_phase(self):
        pick = DemoDecisionClient({"tool_dispatch": (lambda s: s, _tool_pick_answers)})
        args = DemoDecisionClient({"tool_dispatch": (lambda s: s, _tool_args_answers)})

        class _C:
            def ask(self, state, questions, *, purpose):
                if j_dispatch.QID_TOOL in questions:
                    return pick.ask(state, questions, purpose=purpose)
                return args.ask(state, questions, purpose=purpose)

        return _C()

    def test_is_min_not_product(self):
        d = j_dispatch.build_dispatcher()
        call = d("在当前这个项目里找一下支付回调的实现", client=self._two_phase())
        candidates = [call.tool_probability] + list(call.detail.values())
        assert call.confidence == pytest.approx(min(candidates))
        assert call.confidence > 0.0

    def test_trusted_flag_respects_threshold(self):
        call = j_dispatch.ToolCall(tool="search_kb_tool", confidence=TOOL_DISPATCH_MIN_CONFIDENCE)
        assert call.trusted is True
        call2 = j_dispatch.ToolCall(tool="search_kb_tool",
                                    confidence=TOOL_DISPATCH_MIN_CONFIDENCE - 0.01)
        assert call2.trusted is False

    def test_empty_tool_never_trusted(self):
        assert j_dispatch.ToolCall().trusted is False


class TestDegradation:
    """seam: 判定缺席 → 空 ToolCall, 从不抛异常"""

    def test_absent_client_returns_empty(self):
        d = j_dispatch.Dispatcher([{"name": "search_kb_tool", "description": "搜知识库"}])
        call = d("随便什么命令", client=DemoDecisionClient({}))
        assert call.tool == ""
        assert call.trusted is False

    def test_out_of_set_tool_rejected(self):
        r = DecisionResult(answers={"__tool__": {
            "type": "choice", "choice": "conclude_tool", "confidence": 0.99,
            "probabilities": {"conclude_tool": 0.99}}})

        class _C:
            def ask(self, *a, **k):
                return r

        d = j_dispatch.Dispatcher([{"name": "search_kb_tool", "description": "d"}])
        call = d("cmd", client=_C())
        assert call.tool == "", "白名单外的工具名必须拒绝"

    def test_disabled_returns_none(self, monkeypatch):
        monkeypatch.setattr(j_dispatch, "is_enabled", lambda: False)
        assert j_dispatch.suggest("cmd") is None
