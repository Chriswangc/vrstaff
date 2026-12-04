"""
================================================================
测试: 成本守卫 — 编排不许白发多余的 LLM 往返
================================================================

⭐ 守的是"编排省下来的 LLM 额度"这件事本身。具体两条:

  ① **员工路径不跑 intent 的 LLM**
     实测: 员工路径原本 2 次 LLM 调用, 第 1 次(intent)的结果 **100% 被丢弃**
     —— 而日志里两次调用都成功返回, 一切看起来正常。
     症状方向: 延迟白付一倍, 而"每次都付了"这件事没有任何指标能看出来。

  ② **直连路由跳过 supervisor**
     意图落点唯一时, supervisor 在做的是"再判一次已经判清楚的事"。
     省掉的那次 LLM 往返正是回环能力(第二跳)的预算来源 ——
     省下来的额度正好给回环用。

⚠️ 为什么这必须是**测试**而不是"设计文档里的一句" :
  这类优化最常见的失效方式是**静默回退** —— 有人为了"让某个用例过"
  在前面加了一次预判, 优化就没了, 而所有功能测试照样全绿。
  所以这里守的是"**LLM 一次都没被调用**", 而不只是"结果对不对"。
"""

import pytest

# ============================================================
# ① 员工路径: intent 节点必须零 LLM
# ============================================================

class _ExplodingLLM:
    """一被调用就炸的模型替身。

    ⚠️ 必须是**真会炸**的, 不能是"记录调用次数的哑巴" ——
    哑巴替身在某些路径上会静默返回, 于是"没被调用"和"被调用了但没炸"
    混成同一个结果, 守卫就退化成假绿。
    """

    def __init__(self):
        self.calls = 0

    def invoke(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("员工路径不允许调用 LLM —— 意图必须来自 EmployeeSpec.intent")

    def bind_tools(self, *args, **kwargs):
        return self

    def with_structured_output(self, *args, **kwargs):
        return self


def _employee_state(**overrides):
    from app.graph.state import create_initial_state

    state = create_initial_state(user_message="报销标准是多少？")
    state.update(overrides)
    return state


def test_employee_path_does_not_call_llm(monkeypatch):
    """带 current_employee 的 state → intent 节点一次 LLM 都不许调。"""
    from app.agents import intent as intent_mod

    boom = _ExplodingLLM()
    monkeypatch.setattr(intent_mod, "get_llm", lambda *a, **k: boom)
    monkeypatch.setattr(
        intent_mod, "get_decision_client", lambda *a, **k: _ExplodingLLM()
    )

    state = _employee_state(current_employee="finance")
    out = intent_mod.IntentRecognitionAgent()(state)

    assert boom.calls == 0, "员工路径调用了 LLM —— 优化已失效"
    assert out["intent"] == "business", (
        f"员工路径的 intent 应来自 EmployeeSpec.intent, 实际 {out['intent']!r}"
    )
    # ⚠️ 来源必须标成 employee_profile: 前端思考面板显示的是"来源",
    #   标成"模型判定"就是在撒谎。
    assert out["intent_source"] == "employee_profile"


def test_task_path_also_skips_intent_llm(monkeypatch):
    """只有 task_id(受理人还没定)也要跳过 LLM。

    ⚠️ 为什么这条重要: 任务派单路径是**数字员工的主入口** ——
    只在"用户正对着某位员工说话"时才省, 而真正的任务流不省, 就等于
    省了个偏门场景。
    """
    from app.agents import intent as intent_mod

    boom = _ExplodingLLM()
    monkeypatch.setattr(intent_mod, "get_llm", lambda *a, **k: boom)
    monkeypatch.setattr(
        intent_mod, "get_decision_client", lambda *a, **k: _ExplodingLLM()
    )

    state = _employee_state(task_id="TASK-1")
    out = intent_mod.IntentRecognitionAgent()(state)

    assert boom.calls == 0, "任务路径调用了 LLM —— 优化已失效"
    assert out["intent"], "任务路径必须给出非空 intent"


def test_normal_path_still_calls_llm(monkeypatch):
    """⭐ 对照组: 普通问答**必须**走 LLM。

    ⚠️ 没有这条, 上面两条就可能是因为"LLM 整体被短路"而变绿 ——
    那样的话普通问答就答不了了, 而守卫是绿的。
    """
    from app.agents import intent as intent_mod

    called = {"n": 0}

    class _CountingLLM(_ExplodingLLM):
        def invoke(self, *args, **kwargs):
            called["n"] += 1
            raise RuntimeError("故意失败, 只关心有没有被调用")

    monkeypatch.setattr(intent_mod, "get_llm", lambda *a, **k: _CountingLLM())
    monkeypatch.setattr(
        intent_mod, "get_decision_client", lambda *a, **k: _ExplodingLLM()
    )

    state = _employee_state()
    state.pop("task_id", None)
    state["current_employee"] = ""
    # ⚠️ 断言必须**具体**: 替身抛的是 RuntimeError, 而 `pytest.raises(Exception)`
    #   会把"任何异常都算通过"变成这条用例的常态 —— 连 AttributeError
    #   (替身接口对不上) 都会被当成"它确实调了 LLM"。
    with pytest.raises(RuntimeError):
        intent_mod.IntentRecognitionAgent()(state)

    assert called["n"] >= 1, "普通问答竟然没调 LLM —— 意图识别被整体短路了"


def test_employee_intent_is_declared_for_every_employee():
    """每个注册员工都必须声明 intent (加载期不变量, 这里再兜一层)。"""
    from app.domain.employees import load_employees

    for eid, spec in load_employees().items():
        assert spec.intent, f"员工 {eid!r} 没有声明 intent"


def test_employee_intent_is_a_declared_intent():
    """⭐ 员工的 intent 必须是**当前 profile 声明过的**意图。

    ⚠️ 不校验的后果: safety 层按 intent 分流转人工, 越界的 intent
    会静默落到 general 兜底 → 用户"转了还是找不到人", 且不报错。
    """
    from app.domain.employees import load_employees
    from app.domain.loader import get_profile

    valid = set(get_profile().intent_ids)
    for eid, spec in load_employees().items():
        assert spec.intent in valid, (
            f"员工 {eid!r} 的 intent={spec.intent!r} 不在 profile 声明的意图集内 "
            f"{sorted(valid)}"
        )


# ============================================================
# ② 直连路由: 该省的那次 LLM 要省掉
# ============================================================

def test_direct_route_skips_supervisor_for_high_confidence():
    from app.graph.supervisor import route_after_entity

    got = route_after_entity(
        {"intent": "troubleshoot", "intent_confidence": 0.95}
    )
    assert got == "troubleshooting", f"高置信 troubleshoot 应直连, 实际 {got!r}"


def test_low_confidence_still_goes_to_supervisor():
    """⭐ 低置信时 supervisor 的仲裁**才有价值** —— 那正是边界题。"""
    from app.graph.supervisor import route_after_entity

    got = route_after_entity({"intent": "troubleshoot", "intent_confidence": 0.5})
    assert got == "supervisor", f"低置信必须留给 supervisor, 实际 {got!r}"


def test_missing_confidence_is_treated_as_low():
    """缺置信度 = 不确定 = 交给 supervisor (缺省宽松在这里是错的)。"""
    from app.graph.supervisor import route_after_entity

    assert route_after_entity({"intent": "troubleshoot"}) == "supervisor"


def test_knowledge_and_business_never_direct_route():
    """⭐ knowledge/business 的边界永远重叠 → 永远不走直连。

    理由: 直连的前提是"落点唯一"。而这两个意图的边界正是本项目
    意图准确率的关键难点 (profile 的 intent_boundary_section 专门写它),
    拿它们做直连 = 把最难的那道题变成"必须一次判对"。
    """
    from app.domain.loader import get_profile

    for spec in get_profile().intents:
        if spec.id in ("knowledge", "business"):
            assert not spec.direct_route, (
                f"{spec.id} 不允许直连 —— 它的落点并不唯一"
            )


def test_direct_route_is_disabled_by_switch(monkeypatch):
    """总开关关掉 → 一律走 supervisor (回滚开关必须真的有效)。"""
    from app.graph import supervisor as sup_mod

    monkeypatch.setattr(
        sup_mod.settings, "SUPERVISOR_DIRECT_ROUTE_ENABLED", False
    )
    got = sup_mod.route_after_entity(
        {"intent": "troubleshoot", "intent_confidence": 0.99}
    )
    assert got == "supervisor", f"开关关掉后仍直连: {got!r}"


def test_direct_route_targets_are_registered_nodes():
    """直连的落点必须是**已注册**的图节点。

    ⚠️ 直连绕过 supervisor, 没有第二层白名单兜底 ——
    条件边返回未注册节点时, LangGraph 要到运行期才炸。
    """
    from app.domain.loader import GRAPH_NODES, get_profile

    for spec in get_profile().intents:
        if spec.direct_route:
            assert spec.node in GRAPH_NODES, (
                f"意图 {spec.id!r} 的 direct_route 落点 {spec.node!r} 不在图节点白名单内"
            )
