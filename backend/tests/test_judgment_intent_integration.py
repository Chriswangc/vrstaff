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
        """意图闭集在**三层**严格一致: profile / 判定闭集 / 判定 criteria

        ⚠️ 这条断言的形态在 PR-3 变过。此前闭集的真相源是 intent.py 的
        ``Literal[...]``，判定层拿 ``typing.get_args`` 去比对它。
        泛化之后意图变成 DomainProfile 的运行时数据（Literal 降级为 str）,
        真相源换成了 profile —— 若继续比对 Literal，get_args(str) 返回空集,
        这条测试会**静默失去意义**（set() == set() 恒成立）。

        所以现在的契约是: 抽取 schema 接受任意 str，但**运行期**必须由
        profile 收敛；判定层认可的闭集与 profile 必须逐字相同。
        """

        from app.agents.intent import VALID_INTENTS, IntentResult
        from app.agents.judgment import intent as j_intent
        from app.domain.loader import get_profile

        # schema 不再钉死闭集（Literal → str）
        assert IntentResult.__annotations__["intent"] is str, (
            "意图字段应当是 str（领域配置移到 profile），"
            "若改回 Literal，profile 就不是唯一真相源了"
        )

        profile = get_profile()
        # 判定层闭集 / criteria 键 / 运行期白名单 三者必须与 profile 一致
        assert j_intent.VALID_INTENTS == frozenset(profile.intent_ids)
        assert set(j_intent.INTENT_CRITERIA) == set(profile.intent_ids)
        assert VALID_INTENTS == j_intent.VALID_INTENTS
        # 且每条 criteria 非空 —— 空 criteria 会让判定模型无从下手
        assert all(c for c in j_intent.INTENT_CRITERIA.values())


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

        # 兜底的 DeepSeek 返回必须**仍带** intent_confidence / intent_source /
        # intent_probabilities —— 丢 confidence 会让前端思考面板恒显示 0.0,
        # 看起来像"模型没把握", 而日志里明明是 0.95。
        #
        # ⚠️ 原来这条断言找的是"只返回 {intent} 的那条 return", 而全模块里
        # 唯一符合的是**空消息守卫**(intent.py 的 `return {"intent": "general"}`)——
        # 也就是说它守的其实是另一条路径, DeepSeek 分支被删掉它照样绿。
        # 现在改为按 intent_source 的取值精确定位 DeepSeek 分支。
        deepseek_returns = [
            n for n in ast.walk(method)
            if isinstance(n, ast.Return) and isinstance(n.value, ast.Dict)
            and any(
                isinstance(k, ast.Constant)
                and k.value == "intent_source"
                and isinstance(n.value.values[k_index], ast.Constant)
                and str(n.value.values[k_index].value).startswith("deepseek")
                for k_index, k in enumerate(n.value.keys)
            )
        ]
        assert deepseek_returns, (
            "DeepSeek 兜底分支应返回 intent_source (deepseek / deepseek_fallback)"
        )
        for ret in deepseek_returns:
            keys = {k.value for k in ret.value.keys if isinstance(k, ast.Constant)}
            assert "intent_confidence" in keys, (
                "DeepSeek 分支丢了 intent_confidence → 面板恒显示 0.0"
            )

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

    def test_gate_actually_runs_inside_a_running_event_loop(self):
        """
        ⚠️⚠️ 这是本次最隐蔽的一个: 门控在生产路径上**永远没生效过**。

        hybrid_retrieve 虽是同步函数, 但它经 KnowledgeAgent.astream 被调用 ——
        那条链运行在 LangGraph astream_events 的事件循环里。
        而 gate_passages 原先是无脑 `asyncio.run(...)`, 在 running loop 内
        直接抛 `RuntimeError: asyncio.run() cannot be called from a running
        loop`, 又被宽 except 吞掉返回 None。

        结果: 每次都记一句"判定段落门控不可用", 然后返回原始顺序 ——
        门控一次都没生效, 而日志把排障指向判定客户端/配额/API,
        真因(事件循环)无人能猜到。症状与"判定服务挂了"完全一样。

        这条测试**实际在 running loop 里调用一次** gate_passages,
        验证它不再抛 RuntimeError —— 源码 grep 守不住这个。
        """
        import asyncio

        from app.agents.judgment import rag_gate

        async def _fake_async(question, passages, top_n=None):
            return [{**p, "judgment_route": "include", "judgment_probs": {}}
                    for p in passages]

        original = rag_gate.gate_passages_async
        rag_gate.gate_passages_async = _fake_async
        try:
            async def _drive():
                return rag_gate.gate_passages("q", [{"content": "a"}, {"content": "b"}])

            out = asyncio.run(_drive())
        finally:
            rag_gate.gate_passages_async = original

        assert out is not None, (
            "在运行中的事件循环里调用 gate_passages 必须成功执行, "
            "不能因 asyncio.run() 抛 RuntimeError 而静默退化成 no-op"
        )
        assert len(out) == 2
        assert all(p.get("judgment_route") == "include" for p in out)

    def test_gate_works_without_running_loop_too(self):
        """同步上下文(单测/CLI/评估 runner)下也必须能跑, 不能只修好一条路径"""
        from app.agents.judgment import rag_gate

        async def _fake_async(question, passages, top_n=None):
            return [{**p, "judgment_route": "include", "judgment_probs": {}}
                    for p in passages]

        original = rag_gate.gate_passages_async
        rag_gate.gate_passages_async = _fake_async
        try:
            out = rag_gate.gate_passages("q", [{"content": "a"}])
        finally:
            rag_gate.gate_passages_async = original

        assert out is not None and len(out) == 1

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
        """路由必须仍然走 LLM 的 bind_tools 工具选择。

        ⚠️ 断言的是**语义**而不是某一行字面量: 2026-10-21 起 LLM 调用统一经
           `chat_invoke` (唯一出口: 熔断 + 限流 + llm span), 于是
           `llm.bind_tools(SUPERVISOR_AGENT_TOOLS).invoke(...)` 这行**字面量**
           变了。守的是"还在用 bind_tools 派单"这件事, 不是那串字符 ——
           否则每次给出口加一层保护, 这条守卫就变成一个只会误报的绊线。
        """
        src = _source("app/graph/supervisor.py")
        assert "bind_tools(" in src, "supervisor 必须仍然用 bind_tools 做工具选择"
        assert "SUPERVISOR_AGENT_TOOLS" in src, "工具表必须仍来自 profile 派生的全局表"
        # 硬映射不得直接决定路由(否则判定层就会真的参与决策)
        router = src.split("def route_after_supervisor", 1)[1]
        assert "INTENT_TO_NODE.get" in router, (
            "静态映射只能作为**兜底**, 不得取代 bind_tools 的主路径"
        )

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
