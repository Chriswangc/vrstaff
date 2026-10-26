"""守卫: fusion 的"本跳产出优先"必须在与真实执行**同时序**的条件下成立。

================================================================
背景 (2026-10-25, 审计实测的 off-by-one)
================================================================
    select_primary_for_state 的承诺 (2026-10-21, D5/E2 人工决策):
      回环第二跳的新答案是主答案, 上一跳的答案降为"补充要点"。

    但它的判据原先是 current_hop(state), 而 pass_count 数的是
    escalation 记录, safety 节点在返回时**无条件**追加本跳的
    escalation 记录 (escalate=False 也记) → fusion 在 safety 之后
    执行, 此刻 current_hop 已经 +1, 与产出记录的 hop 永远错开一位
    → hop 过滤恒空 → **恒退回静态 fusion_priority**。

    后果: 第二跳的新答案被静态优先级压成"补充要点", 且合并提示词
    写着"冲突时以主答案为准" → **新信息被丢弃**, 第二跳白跑。

    ⭐ 教训: 夹具若不复现"safety 先追加 escalation 再到 fusion"的
      真实时序, 这类缺陷全绿通过 —— 所以本文件的第一条用例就是把
      真实时序摆进 state。

================================================================
守的是什么
================================================================
    1. 真实时序 (escalation 已追加): 第二跳产出被选为主答案;
    2. safety 时序 (escalation 未追加): 本跳产出同样被选中
       (两个调用点语义一致);
    3. 没有任何产出记录时退回静态优先级 (原兜底语义不丢)。
"""

from __future__ import annotations


class _State(dict):
    """够用的 state 替身 (dispatch_log 侧车 + agent_outputs)。"""


def _two_hop_state() -> _State:
    """真实时序的两跳 state。

    hop1: business 产出 "旧答案"; hop2: knowledge 产出 "新答案"。
    safety 已跑完两跳 → dispatch_log 里有两跳的 escalation 记录
    (safety.py 返回前无条件追加, escalate=False 也记)。
    静态优先级 business > knowledge ⇒ 旧实现会错选 "business"。
    """
    return _State({
        "agent_outputs": {"business": "旧答案", "knowledge": "新答案"},
        "dispatch_log": [
            {"hop": 1, "type": "dispatch", "decision": "business_agent",
             "source": "llm"},
            {"hop": 1, "type": "produce", "node": "business_agent",
             "output_key": "business"},
            {"hop": 1, "type": "escalation", "escalate": True,
             "reason": "unknown_citation", "signals": {}},
            {"hop": 2, "type": "dispatch", "decision": "knowledge_agent",
             "source": "llm"},
            {"hop": 2, "type": "produce", "node": "knowledge_agent",
             "output_key": "knowledge"},
            {"hop": 2, "type": "escalation", "escalate": False,
             "reason": "", "signals": {}},
        ],
    })


class TestFusionHopAlignment:
    def test_two_hop_real_sequence_picks_latest_produce(self):
        """⭐ 核心: escalation 已追加的真实时序下, 第二跳产出是主答案。"""
        from app.agents.fusion import select_primary_for_state

        key, value = select_primary_for_state(_two_hop_state())
        assert (key, value) == ("knowledge", "新答案"), (
            "第二跳的新答案必须被选为主答案; 若这里拿到 business, 说明"
            "hop 过滤又退回了静态优先级 (off-by-one 回归)"
        )

    def test_safety_timing_same_semantics(self):
        """safety 调用点 (escalation 还没追加) 语义一致: 本跳产出优先。"""
        from app.agents.fusion import select_primary_for_state

        st = _State({
            "agent_outputs": {"business": "旧答案", "knowledge": "新答案"},
            "dispatch_log": [
                {"hop": 2, "type": "produce", "node": "knowledge_agent",
                 "output_key": "knowledge"},
            ],
        })
        assert select_primary_for_state(st) == ("knowledge", "新答案")

    def test_no_produce_falls_back_to_static_priority(self):
        """没有任何产出记录时退回静态优先级 (原兜底语义)。"""
        from app.agents.fusion import select_primary_for_state

        st = _State({
            "agent_outputs": {"business": "b", "knowledge": "k"},
            "dispatch_log": [],
        })
        assert select_primary_for_state(st) == ("business", "b")

    def test_latest_produce_hop_is_max_of_produce_entries(self):
        from app.graph.dispatch_log import latest_produce_hop

        st = _two_hop_state()
        assert latest_produce_hop(st) == 2

    def test_latest_produce_hop_empty_state_is_zero(self):
        from app.graph.dispatch_log import latest_produce_hop

        assert latest_produce_hop(_State({"dispatch_log": []})) == 0
        assert latest_produce_hop(_State({})) == 0
