"""
守卫: "第二跳必须换人"在**直连路径**上同样成立。

================================================================
背景 (2026-10-21, 黄金集第三轮实跑)
================================================================
    回环 supervisor (方案 D1) 的硬性要求: 第二跳不许再派同一个 agent。
    实现方式: supervisor 把 `used_agents(state)` 里的节点从工具表里摘掉。

    ⭐ 但有一条路径**根本不经过 supervisor**:
       方案 D2 的 `route_after_entity` 直连路由 ——
       意图落点唯一 + 置信度够高 → **直接进业务节点**, 省掉 supervisor
       的 LLM 往返 (成本优化, 方向正确)。

       那条路径上**没有任何 `type="dispatch"` 记录**,
       只有业务 agent 自己写的 `type="produce"` 记录。

    于是 `used_agents` 返回空列表 → 工具表**摘不掉任何东西** →
    LLM 重新挑了**同一个** agent → 同一个输出键被**新答案覆盖** →
    而安全层的声明标志是整轮次的 → **新答案跳过了免责声明** →
    对外答案一条合规声明都没有。

    实测: 黄金集 48 条里 5 条对外答案缺合规声明 (CI 门禁一票否决)。

================================================================
守的是什么
================================================================
    `used_agents` 的口径必须是"**谁承接过问题**",
    而不是"谁被 supervisor 派过" —— 后者漏掉直连路径,
    而它正是回环判据"还有没有人能接"的依据。
"""

from __future__ import annotations


class _State(dict):
    """够用的 state 替身 (dispatch_log 侧车)。"""


def _state(entries: list[dict]) -> _State:
    return _State({"dispatch_log": entries})


class TestUsedAgentsCountsProducers:
    def test_dispatch_entry_is_counted(self):
        from app.graph.dispatch_log import used_agents

        st = _state([
            {"hop": 1, "type": "dispatch", "decision": "knowledge_agent",
             "source": "llm"},
        ])
        assert used_agents(st) == ["knowledge_agent"]

    def test_produce_entry_is_counted(self):
        """⭐ 生产记录也要算 —— 直连路径只有它。"""
        from app.graph.dispatch_log import used_agents

        st = _state([
            {"type": "produce", "node": "claim_agent", "output_key": "claim",
             "hop": 1},
        ])
        assert used_agents(st) == ["claim_agent"], (
            "业务 agent 自己写的生产记录没有被计入 used_agents —— "
            "于是直连路径之后, 第二跳的'必须换人'过滤摘不掉任何工具"
        )

    def test_direct_route_then_second_hop_must_change_agent(self):
        """⭐ 端到端语义: 直连路径跑完第一跳后, 第二跳不许再派同一个。

        这是本次缺陷的**直接后果**: 同一个 agent 产出的新答案覆盖了
        同一个输出键, 而安全层的声明标志是整轮次的 → 新答案没有声明。
        """
        from app.graph.dispatch_log import used_agents

        # 直连路径: 只有 produce, 没有 dispatch
        st = _state([
            {"type": "produce", "node": "claim_agent", "output_key": "claim",
             "hop": 1},
        ])
        assert "claim_agent" in used_agents(st), (
            "直连路径的第一跳没被记进 used_agents → 第二跳会重派同一个 agent"
        )

    def test_escalation_entry_is_not_counted(self):
        """升级判定记录里的 decision 装的是"要不要再跳", 不是节点名。

        混进来会让"已派过谁"变成一个永远匹配不上的垃圾值。
        """
        from app.graph.dispatch_log import used_agents

        st = _state([
            {"hop": 1, "type": "escalation", "escalate": True,
             "reason": "no_citation_with_evidence", "signals": {}},
        ])
        assert used_agents(st) == []

    def test_duplicates_are_collapsed(self):
        """同一节点既 dispatch 又 produce 时只算一次 (日志别刷屏)。"""
        from app.graph.dispatch_log import used_agents

        st = _state([
            {"hop": 1, "type": "dispatch", "decision": "knowledge_agent"},
            {"type": "produce", "node": "knowledge_agent",
             "output_key": "knowledge", "hop": 1},
        ])
        assert used_agents(st) == ["knowledge_agent"]


class TestSecondHopReallyChangesAgent:
    """⭐ 行为守卫: supervisor 在第二跳必须把用过的节点从工具表里摘掉。"""

    def test_producer_only_state_still_filters_tool_table(self, monkeypatch):
        """直连路径的状态 (只有 produce 记录) 也必须过滤掉已用节点。"""
        from app.graph import supervisor as sup

        class _FakeResponse:
            def __init__(self, tool_name):
                self.tool_calls = [{"name": tool_name, "args": {}, "id": "c1"}]
                self.content = ""

        class _FakeLLM:
            def __init__(self):
                self.bound_tool_names: list[str] = []

            def bind_tools(self, tools):
                self.bound_tool_names = [t.name for t in tools]
                return self

        fake = _FakeLLM()
        monkeypatch.setattr(sup, "get_llm", lambda *a, **k: fake)

        target_tool = ""
        for name, node in sup.TOOL_TO_NODE.items():
            if node == "business_agent":
                target_tool = name
                break
        assert target_tool, "profile 里必须有 business_agent 的派单工具"

        monkeypatch.setattr(
            sup, "chat_invoke", lambda *a, **k: _FakeResponse(target_tool)
        )

        # ⭐ 只有 produce 记录 —— 这正是直连路径留下的状态形状
        state = {
            "messages": [],
            "intent": "claim",
            "dispatch_log": [
                {"type": "produce", "node": "claim_agent", "output_key": "claim",
                 "hop": 1},
                {"hop": 1, "type": "escalation", "escalate": True,
                 "reason": "no_citation_with_evidence", "signals": {}},
            ],
            "agent_outputs": {},
            "degradations": [],
        }
        out = sup.SupervisorAgent()(state)

        used_tool = ""
        for name, node in sup.TOOL_TO_NODE.items():
            if node == "claim_agent":
                used_tool = name
                break
        assert used_tool, "profile 里必须有 claim_agent 的派单工具"
        assert used_tool not in fake.bound_tool_names, (
            "直连路径之后, 第二跳的工具表里还挂着 claim_agent —— "
            "LLM 会再挑它, 于是第二跳只是重跑第一跳"
        )
        assert out.get("supervisor_decision") == "business_agent", (
            f"第二跳选了 {out.get('supervisor_decision')!r}, 预期换人"
        )
