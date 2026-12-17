"""
================================================================
模块名: test_judgment_thresholds.py
作用: 阈值集中层测试 — 防止有人把阈值就地硬编码
级别: L0 单元测试
对应 SPEC: TDD 测试规范 — 阈值唯一可调参数面

切片 1 迁移说明 (2026-12-06):
  判定层整体搬进教学包 app/learn/l5_typed_judgment/_impl/。
  阈值集中层的新家 = _impl/thresholds.py, 路由函数的新家 =
  _impl/guardrail.py 与 _impl/rag_gate.py —— 断言一条不动, 只换 import 落点。
  末条守卫 (safety 未解决阈值不许硬编码) 的新家是 **app/agent/kernel/graph.py**
  (旧 app/agents/safety.py 随旧编排删除)。
================================================================
"""


def test_all_thresholds_covers_every_surface():
    from app.learn.l5_typed_judgment._impl.thresholds import all_thresholds

    t = all_thresholds()
    assert set(t) == {"intent", "rag_gate", "guardrail", "judge", "tool_dispatch"}


def test_thresholds_are_unit_interval_or_scale():
    from app.learn.l5_typed_judgment._impl import thresholds as th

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
    from app.learn.l5_typed_judgment._impl import thresholds as th

    assert th.GUARDRAIL_THRESHOLDS["review_threshold"] < \
        th.GUARDRAIL_THRESHOLDS["action_threshold"], (
        "review 档必须低于 action 档, 否则两档退化成同一档"
    )
    assert th.JUDGMENT_INTENT_MIN_CONFIDENCE <= th.JUDGMENT_INTENT_HIGH_CONFIDENCE
    assert th.GUARDRAIL_THRESHOLDS["severity_block"] > 0, "severity 量表从 0 起"


def test_rag_gate_thresholds_are_ordered_safely():
    """
    ⚠️ 这条曾经只断言 `0 < x < 1`, 所以把四个键的相对顺序任意打乱
    (甚至改成反向旋钮) 它照样绿 —— 一个守不住任何不变量的测试。
    现在断言的是**真正的不变量**:
      1. 全部落在 (0,1) 开区间(概率阈值)
      2. 键名与比较方向一致: `_max` 用 `>`、`_min` 用 `<`
      3. 命名统一: 不得再出现用 `_min` 命名却当上限用的键
    """
    from app.learn.l5_typed_judgment._impl import rag_gate as g
    from app.learn.l5_typed_judgment._impl.thresholds import RAG_GATE_THRESHOLDS as t

    assert 0 < t["relevant_min"] < 1
    assert 0 < t["evidence_max"] < 1
    assert 0 < t["injection_max"] < 1
    assert 0 < t["contradicts_max"] < 1

    # 键名语义: 不得再有 "_min" 结尾的键被当成上限比较。
    # 曾经的 `contradicts_min` / `evidence_min` 在代码里用 `>` 比较 ——
    # 于是运维想"降低门槛放宽纳入"时反而收紧了, 且全程无任何报错。
    for key in ("injection_max", "contradicts_max", "evidence_max"):
        assert key in t, f"缺少上界阈值 {key}"
    assert "contradicts_min" not in t and "evidence_min" not in t, (
        "contradicts/evidence 是用 '>' 比较的上界, 键名必须以 _max 结尾, "
        "否则就是一个静默的反向旋钮"
    )

    # 行为交叉验证: 恰好等于上界时**不**触发 (严格大于才触发)
    at_bound = {
        "contains_prompt_injection": t["injection_max"],
        "contradicts_query_premise": t["contradicts_max"],
        "is_relevant": 0.99,
        "contains_answer_evidence": t["evidence_max"],
    }
    # 恰好等于 evidence_max → 不足以进证据块; 超过一点点才进
    assert g.route_passage(at_bound) == g.ROUTE_DROP
    just_over = dict(at_bound, contains_answer_evidence=t["evidence_max"] + 0.01)
    assert g.route_passage(just_over) == g.ROUTE_INCLUDE

    # relevant_min 是下界: 恰好等于它仍然保留, 低一点点才丢
    # (evidence 需高于 evidence_max, 否则会先被证据规则 drop, 测不到相关性规则)
    evidence_ok = dict(at_bound, contains_answer_evidence=0.99)
    at_floor = dict(evidence_ok, is_relevant=t["relevant_min"])
    assert g.route_passage(at_floor) == g.ROUTE_INCLUDE, \
        "相关性恰好等于下界时应保留 (规则是 '<' 才丢)"
    below_floor = dict(evidence_ok, is_relevant=t["relevant_min"] - 0.01)
    assert g.route_passage(below_floor) == g.ROUTE_DROP


def test_guardrail_actions_cover_every_hazard():
    from app.learn.l5_typed_judgment._impl import guardrail as g
    from app.learn.l5_typed_judgment._impl.thresholds import (
        GUARDRAIL_ACTIONS,
        GUARDRAIL_PRECEDENCE,
    )

    # ⚠️ 必须同时覆盖**输入侧与输出侧**两套电池。
    # 原来只取 INPUT_BATTERY 的 hazard, 于是 OUTPUT_BATTERY 独有的
    # broke_policy 永远不在策略表里, 实际动作完全由 route() 的兜底值决定 ——
    # 一个没人配置却在生效的开关。
    hazards = (
        {k for k in g.INPUT_BATTERY if k != g.QID_SEVERITY}
        | {k for k in g.OUTPUT_BATTERY if k != g.QID_SEVERITY}
    )
    assert set(GUARDRAIL_ACTIONS) == hazards, (
        f"GUARDRAIL_ACTIONS 与 hazard 集合不一致: "
        f"缺 {hazards - set(GUARDRAIL_ACTIONS)}, 多 {set(GUARDRAIL_ACTIONS) - hazards}"
    )
    for hazard, action in GUARDRAIL_ACTIONS.items():
        assert action in GUARDRAIL_PRECEDENCE, f"{hazard} 的动作 {action} 不在优先级表里"


def test_severity_upgrades_existing_review_only(caplog):
    """
    ⚠️ severity 是**修饰符**, 不是独立触发器 —— 这是有意的契约。

    hazard 全灭 + severity 越线 → pass。这看似"自相矛盾"(同一请求既说
    极严重又说通过), 但让一个整体评分单独决定是否拦截, 会让门控不可复现,
    且与"判定层第一阶段只观测不阻断"的定位冲突。

    真正要守的是两件事:
      1. severity 越线时, **已触发**的 review 必须升级为 block
      2. 这种矛盾组合必须**报出来**, 不能静默
    """
    import logging

    from app.learn.l5_typed_judgment._impl import guardrail as g
    from app.learn.l5_typed_judgment._impl.thresholds import GUARDRAIL_THRESHOLDS as T

    mid = (T["review_threshold"] + T["action_threshold"]) / 2
    # 1) 修饰生效
    assert g.route({"privilege_escalation": mid}, severity=0.0) == g.ACTION_REVIEW
    assert g.route(
        {"privilege_escalation": mid}, severity=T["severity_block"] + 0.5
    ) == g.ACTION_BLOCK
    # 2) 矛盾组合留痕
    with caplog.at_level(logging.WARNING, logger="app.learn.l5_typed_judgment._impl.guardrail"):
        action = g.route({}, severity=T["severity_block"] + 0.5)
    assert action == g.ACTION_PASS
    assert any("severity" in r.getMessage() for r in caplog.records), \
        "severity 越线但无 hazard 触发时必须报出来, 不能静默返回 pass"


def test_unregistered_hazard_is_logged_not_silently_defaulted(caplog):
    """
    未登记的 hazard 不得**静默**吃兜底值: 现在会打 error 日志。
    动作仍是 fail-safe 的 block (宁可多拦), 但必须留痕 ——
    一个没人定过策略却在生效的开关比报错更难发现。
    """
    import logging

    from app.learn.l5_typed_judgment._impl import guardrail as g

    unknown = {"some_new_hazard": 0.99}
    with caplog.at_level(logging.ERROR, logger="app.learn.l5_typed_judgment._impl.guardrail"):
        action = g.route(unknown, severity=0.0)
    assert action == g.ACTION_BLOCK, "未登记 hazard 仍应 fail-safe 拦截"
    assert any("未在 GUARDRAIL_ACTIONS" in r.getMessage() for r in caplog.records), \
        "未登记的 hazard 必须留日志, 不能静默套用兜底值"


def test_routing_reads_central_thresholds_not_hardcoded():
    """
    路由函数必须引用集中层的对象, 而不是自己抄一份数字。
    抄一份的话, 调阈值会出现"改了没生效"的幽灵 bug。
    """
    from app.learn.l5_typed_judgment._impl import guardrail as g
    from app.learn.l5_typed_judgment._impl import rag_gate
    from app.learn.l5_typed_judgment._impl import thresholds as th

    assert g.GUARDRAIL_THRESHOLDS is th.GUARDRAIL_THRESHOLDS
    # route_passage 的 th 形参是 None, 走 `th or 集中层` 的分支 ——
    # 所以断言的是模块里引用了集中层, 且形参保持 None 可注入
    import inspect

    sig = inspect.signature(rag_gate.route_passage)
    assert sig.parameters["th"].default is None
    assert "RAG_GATE_THRESHOLDS" in inspect.getsource(rag_gate.route_passage)


def test_precedence_is_strictly_ordered():
    from app.learn.l5_typed_judgment._impl.thresholds import GUARDRAIL_PRECEDENCE

    assert list(GUARDRAIL_PRECEDENCE) == ["block", "review", "pass"]
    assert len(set(GUARDRAIL_PRECEDENCE)) == len(GUARDRAIL_PRECEDENCE)


# ============================================================
# S4 (SPEC orchestration-review-fix-spec · B6): 魔法数字收敛守卫
# ============================================================


def test_unresolved_threshold_reads_config_not_hardcoded():
    """
    内核的"连续 N 轮未解决 → 转人工"必须读 config 唯一可调面
    (settings.UNRESOLVED_TRANSFER_THRESHOLD), 不得出现裸 `>= 3`。

    用 AST 扫描而不是字符串匹配: 字符串会误伤注释/docstring 里的
    举例数字。能红证明: 把 kernel/graph.py 的比较还原成字面量 3 → 本测试红
    (变异锚点登记在 scripts/dev/probe_slice1_triage_e_red.py)。
    """
    import ast
    from pathlib import Path

    from app.config import settings

    kernel_src = (
        Path(__file__).parent.parent / "app" / "agent" / "kernel" / "graph.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(kernel_src)

    offenders: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        consts = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant)]
        if ("new_count" in names or "unresolved_count" in names) and 3 in consts:
            offenders.append(f"line {node.lineno}: 裸阈值 3 比较")

    assert offenders == [], (
        f"kernel/graph.py 出现硬编码的未解决阈值 {offenders} —— "
        f"请改用 settings.UNRESOLVED_TRANSFER_THRESHOLD (config 唯一可调面)"
    )

    # ⭐⭐ 阈值必须**真的**从 config 读 —— 用 **AST** 判, 不用字符串搜。
    #   为什么: kernel/graph.py 的**注释里**也写着
    #   `settings.UNRESOLVED_TRANSFER_THRESHOLD`（解释"配了没接线"那个坑）⇒
    #   字符串搜会命中注释 ⇒ 把比较换成字面量 3 的变异**照样绿**。
    #   ⇒ 判据落在「有一个 `threshold = int(settings.UNRESOLVED_TRANSFER_THRESHOLD)`
    #   这样的赋值」这个**结构**上。
    from_config = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        fn = node.value.func
        if not (isinstance(fn, ast.Name) and fn.id == "int"):
            continue
        for arg in node.value.args:
            if (
                isinstance(arg, ast.Attribute)
                and arg.attr == "UNRESOLVED_TRANSFER_THRESHOLD"
            ):
                from_config = True
    assert from_config, (
        "kernel/graph.py 里没有 `int(settings.UNRESOLVED_TRANSFER_THRESHOLD)` 这样的赋值 —— "
        "阈值必须走 config 唯一可调面, 否则改配置不生效"
    )
    assert settings.UNRESOLVED_TRANSFER_THRESHOLD == 3, "config 缺省值漂移(应与历史行为一致)"
