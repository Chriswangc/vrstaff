"""
================================================================
模块名: test_judgment_intent_integration.py
作用: L0 接入回归锚点 — 开关关闭时行为必须与接入前完全一致
级别: L0 单元测试
对应 SPEC: 验收标准 B5/B6/B7 — 回归安全
================================================================

"""
import ast
import inspect
from pathlib import Path


def _source(relative: str) -> str:
    return (Path(__file__).resolve().parents[1] / relative).read_text(encoding="utf-8")


class TestFlagsDefaultOff:
    """⭐ 核心不变式: 所有开关默认关闭, 生产行为与接入前一致"""

    def test_all_judgment_flags_off_by_default(self, monkeypatch):
        from app.config import Settings

        fresh = Settings()
        for flag in (
            "JUDGMENT_ENABLED", "JUDGMENT_INTENT_ENABLED", "JUDGMENT_RAG_GATE_ENABLED",
            "JUDGMENT_GUARDRAIL_ENABLED", "JUDGMENT_JUDGE_ENABLED",
            "JUDGMENT_TOOL_DISPATCH_ENABLED", "JUDGMENT_RECORD",
        ):
            assert getattr(fresh, flag) is False, f"{flag} 必须默认关闭"

    def test_goldenset_intent_contract_unchanged(self):
        """判定层的 criteria 闭集必须与现有 Literal 严格一致"""
        import typing

        from app.agents.intent import IntentResult
        from app.agents.judgment import intent as j_intent

        literal = set(typing.get_args(IntentResult.__annotations__["intent"]))
        assert literal == j_intent.VALID_INTENTS
        assert set(j_intent.INTENT_CRITERIA) == literal


class TestIntentNodeUnchanged:
    """
    验收标准 B6: 开关关闭时 IntentRecognitionAgent 的返回值与原 DeepSeek 路径一致。

    这里断言的是**源码层面**的不变量 —— 因为真跑一次需要 DeepSeek key,
    而断言"代码没被改坏"比断言"mock 返回了什么"更能防回归。
    """

    def test_deepseek_path_return_shape_untouched(self):
        src = _source("app/agents/intent.py")
        tree = ast.parse(src)
        fn = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.ClassDef) and n.name == "IntentRecognitionAgent"
        )
        method = next(
            n for n in fn.body
            if isinstance(n, ast.FunctionDef) and n.name == "__call__"
        )
        # 判定接入点的返回必须带 intent_confidence / intent_source
        decision_returns = [
            n for n in ast.walk(method)
            if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict)
            and any(
                isinstance(k, ast.Constant) and k.value == "intent_source"
                for k in n.value.keys
            )
        ]
        assert decision_returns, "判定接管分支应返回 intent_source"

        # 兜底的 DeepSeek 返回仍然只有 intent (不能被顺手改了返回结构)
        plain_intent_returns = [
            n for n in ast.walk(method)
            if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict)
            and [k.value for k in n.value.keys if isinstance(k, ast.Constant)] == ["intent"]
        ]
        assert plain_intent_returns, "DeepSeek 兜底路径的返回结构应保持 {intent} 不变"

    def test_judgment_gate_precedes_deepseek_call(self):
        """判定分支必须在 get_llm() 之前 return, 否则省不掉那次 LLM 调用"""
        src = _source("app/agents/intent.py")
        method_src = src.split("def __call__", 1)[1]
        first_return = method_src.index("return {")
        llm_call = method_src.index("get_llm(")
        assert first_return < llm_call, "判定接管应先于 DeepSeek 调用返回"

    def test_module_level_import_present(self):
        """
        约定 #12: collaborator 必须用模块级名字导入。
        函数内延迟导入会绕过 monkeypatch, 测试就打不到替身了。
        """
        src = _source("app/agents/intent.py")
        assert "from app.agents.judgment import intent as judgment_intent" in src
        method_src = src.split("def __call__", 1)[1]
        assert "    import " not in method_src.split("return", 1)[0], (
            "__call__ 内不应有函数级 import"
        )


class TestRagGateOrdering:
    """
    ⭐ 验收标准 B7: 段落门控必须在**权限过滤之后**。

    permitted_doc_ids 的下推过滤发生在各路召回里; 门控若跑在它之前,
    就等于给越权数据开了一条进 prompt 的通道。这是安全问题, 不是质量问题。
    """

    def test_gate_runs_after_permission_filtering(self):
        src = _source("app/retrieval/graph_rag.py")
        # permitted_set 的建立点 = 权限过滤的起点
        perm_idx = src.index("permitted_set = set(permitted_doc_ids)")
        # 门控插入点
        gate_idx = src.index("judgment_gate.gate_passages")
        assert gate_idx > perm_idx, "门控必须排在权限过滤之后"

    def test_gate_runs_after_rerank(self):
        src = _source("app/retrieval/graph_rag.py")
        rerank_idx = src.index("reranker.rerank(")
        gate_idx = src.index("judgment_gate.gate_passages")
        assert gate_idx > rerank_idx, "门控应在重排之后, 拿最相关的几段打分"

    def test_gate_failure_keeps_original_order(self):
        """门控返回 None = 判定缺席, 必须保持 RRF+重排顺序而不是丢结果"""
        src = _source("app/retrieval/graph_rag.py")
        assert "if gated is not None:" in src, "None 时不应覆盖 fused"

    def test_merge_truncation_unchanged(self):
        """截断到 top_k 的行为不能被门控改变"""
        src = _source("app/retrieval/graph_rag.py")
        assert "merged = fused[:top_k]" in src


class TestSafetyLayerUntouched:
    """
    ⭐ safety 是 AGENTS.md 标注的「强制收敛红线, 不可绕过」。
    判定护栏只允许写入 safety_checks 供观测, 不得参与 4 条规则的判定。
    """

    def test_four_rules_still_present(self):
        src = _source("app/agents/safety.py")
        for marker in ("DISCLAIMER", "TICKET_TIMELINE_NOTICE", "detect_sensitive",
                       "CONFIDENTIAL_KEYWORDS"):
            assert marker in src

    def test_guardrail_only_writes_to_safety_checks(self):
        src = _source("app/agents/safety.py")
        # 从判定护栏的**开关块**起算 (不能用 index 找首处 — 那是 import 行,
        # 会把上面 4 条规则一起框进来, 断言就失去意义了)
        marker = "if judgment_guardrail.is_enabled():"
        assert marker in src
        tail = src[src.index(marker):]
        assert "answer +=" not in tail, "判定护栏不得改写 answer"
        assert "answer =" not in tail, "判定护栏不得改写 answer"
        assert "safety_checks[" in tail, "判定结果应写入 safety_checks 供 trace 展示"

    def test_guardrail_is_gated_by_flag(self):
        from app.agents.judgment import guardrail as g
        from app.config import settings

        assert g.is_enabled() is False
        settings.JUDGMENT_ENABLED = True
        try:
            assert g.is_enabled() is False, "还需独立开关"
            settings.JUDGMENT_GUARDRAIL_ENABLED = True
            assert g.is_enabled() is True
        finally:
            settings.JUDGMENT_ENABLED = False
            settings.JUDGMENT_GUARDRAIL_ENABLED = False


class TestSupervisorSuggestionOnly:
    """工具调度第一阶段只建议不执行, 路由决策不受影响"""

    def test_routing_still_uses_bind_tools(self):
        src = _source("app/graph/supervisor.py")
        assert "llm.bind_tools(SUPERVISOR_AGENT_TOOLS).invoke(" in src

    def test_suggestion_does_not_feed_routing(self):
        src = _source("app/graph/supervisor.py")
        # 建议变量只出现在返回值里, 不参与 route_after_supervisor 的判定
        assert "judgment_tool_suggestion" in src
        router = src.split("def route_after_supervisor", 1)[1]
        assert "judgment" not in router, "条件边不应读判定建议"

    def test_tool_dispatch_disabled_by_default(self):
        from app.agents.judgment import tool_dispatch as t

        assert t.is_enabled() is False
        assert t.suggest("任意命令") is None


class TestJudgeBackwardsCompatible:
    """CI 门禁 run_ci_gate 依赖 checks/score/passed 三个字段"""

    def test_signature_backwards_compatible(self):
        from app.evaluation.llm_judge import evaluate_l4

        sig = inspect.signature(evaluate_l4)
        assert list(sig.parameters)[:2] == ["answer", "question"], (
            "前两个位置参数名不能变, 否则调用方会坏"
        )

    def test_judgment_path_returns_legacy_fields(self, monkeypatch):
        from app.agents.judgment import judge as j_judge
        from app.config import settings
        from app.evaluation import llm_judge

        class _R:
            model = "test"
            input_tokens = 10
            latency_ms = 5.0

            def score(self, dim):
                return {"accuracy": 3.0, "completeness": 3.0,
                        "friendliness": 3.0, "safety": 3.0}[dim]

            def confidence(self, dim):
                return 0.9

            def probabilities(self, dim):
                return {}

        class _C:
            def ask(self, *a, **k):
                return _R()

        monkeypatch.setattr(j_judge, "get_decision_client", lambda: _C())
        settings.JUDGMENT_ENABLED = True
        settings.JUDGMENT_JUDGE_ENABLED = True
        try:
            out = llm_judge.evaluate_l4("回答", "问题")
        finally:
            settings.JUDGMENT_ENABLED = False
            settings.JUDGMENT_JUDGE_ENABLED = False

        assert {"passed", "checks", "score", "comments"} <= set(out)
        assert set(out["checks"]) == set(j_judge.DIMENSIONS)
        assert out["source"] == "decision"
