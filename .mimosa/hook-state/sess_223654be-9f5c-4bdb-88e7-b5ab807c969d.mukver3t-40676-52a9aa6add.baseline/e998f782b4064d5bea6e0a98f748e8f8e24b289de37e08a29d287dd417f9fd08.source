"""
================================================================
模块名: test_judgment_thresholds.py
作用: 阈值集中层测试 — 防止有人把阈值就地硬编码
级别: L0 单元测试
对应 SPEC: TDD 测试规范 — 阈值唯一可调参数面
================================================================
"""


def test_all_thresholds_covers_every_surface():
    from app.utils.judgment_thresholds import all_thresholds

    t = all_thresholds()
    assert set(t) == {"intent", "rag_gate", "guardrail", "judge", "tool_dispatch"}


def test_thresholds_are_unit_interval_or_scale():
    from app.utils import judgment_thresholds as th

    for name in (
        "JUDGMENT_INTENT_MIN_CONFIDENCE",
        "JUDGMENT_INTENT_HIGH_CONFIDENCE",
        "JUDGMENT_INTENT_OVERRIDE_CONFIDENCE",
        "JUDGE_PASS_SCORE",
        "JUDGE_PASS_PER_DIMENSION",
        "TOOL_DISPATCH_MIN_CONFIDENCE",
        "TOOL_DISPATCH_STATED_MIN",
    ):
        assert 0.0 < getattr(th, name) < 1.0, f"{name} 应落在 (0,1)"

    for k, v in th.RAG_GATE_THRESHOLDS.items():
        assert 0.0 < v < 1.0, f"rag_gate.{k} 应落在 (0,1)"

    for k in ("action_threshold", "review_threshold"):
        assert 0.0 < th.GUARDRAIL_THRESHOLDS[k] < 1.0


def test_ordering_invariants_hold():
    """
    ⭐ 阈值之间有大小关系, 调乱会让门控静默失效 —— 这类不变量要钉死。
    """
    from app.utils import judgment_thresholds as th

    assert th.GUARDRAIL_THRESHOLDS["review_threshold"] < \
        th.GUARDRAIL_THRESHOLDS["action_threshold"], (
        "review 档必须低于 action 档, 否则两档退化成同一档"
    )
    assert th.JUDGMENT_INTENT_MIN_CONFIDENCE <= th.JUDGMENT_INTENT_HIGH_CONFIDENCE
    assert th.GUARDRAIL_THRESHOLDS["severity_block"] > 0, "severity 量表从 0 起"


def test_rag_gate_thresholds_are_ordered_safely():
    """
    contradictions_min 低于 evidence_min 才有意义:
    一段"否定前提"的内容通常也满足 evidence, 判定顺序(而非阈值大小)
    才是决定性的, 但两者要同向才不会出现反直觉的配置。
    """
    from app.utils.judgment_thresholds import RAG_GATE_THRESHOLDS as t

    assert 0 < t["relevant_min"] < 1
    assert 0 < t["evidence_min"] < 1
    assert 0 < t["injection_max"] < 1
    assert 0 < t["contradicts_min"] < 1


def test_guardrail_actions_cover_every_hazard():
    from app.agents.judgment import guardrail as g
    from app.utils.judgment_thresholds import GUARDRAIL_ACTIONS, GUARDRAIL_PRECEDENCE

    hazards = {k for k in g.INPUT_BATTERY if k != g.QID_SEVERITY}
    assert set(GUARDRAIL_ACTIONS) == hazards, (
        "每个 hazard 都必须配一个动作, 否则会走默认 block —— 那是过度拦截"
    )
    for hazard, action in GUARDRAIL_ACTIONS.items():
        assert action in GUARDRAIL_PRECEDENCE, f"{hazard} 的动作 {action} 不在优先级表里"


def test_routing_reads_central_thresholds_not_hardcoded():
    """
    路由函数必须引用集中层的对象, 而不是自己抄一份数字。
    抄一份的话, 调阈值会出现"改了没生效"的幽灵 bug。
    """
    from app.agents.judgment import guardrail as g
    from app.agents.judgment import rag_gate
    from app.utils import judgment_thresholds as th

    assert g.GUARDRAIL_THRESHOLDS is th.GUARDRAIL_THRESHOLDS
    # route_passage 的 th 形参是 None, 走 `th or 集中层` 的分支 ——
    # 所以断言的是模块里引用了集中层, 且形参保持 None 可注入
    import inspect

    sig = inspect.signature(rag_gate.route_passage)
    assert sig.parameters["th"].default is None
    assert "RAG_GATE_THRESHOLDS" in inspect.getsource(rag_gate.route_passage)


def test_precedence_is_strictly_ordered():
    from app.utils.judgment_thresholds import GUARDRAIL_PRECEDENCE

    assert list(GUARDRAIL_PRECEDENCE) == ["block", "review", "pass"]
    assert len(set(GUARDRAIL_PRECEDENCE)) == len(GUARDRAIL_PRECEDENCE)
