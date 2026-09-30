"""
================================================================
模块名: test_unresolved_counter.py
作用: 连续未解决轮次计数 —— 跨轮累加 / 解决后清零 / 达标转人工
级别: L0 单元测试
================================================================

背景: `unresolved_count` 在这个项目里曾经是**纯粹的装饰品**。

全项目搜索只有两处提到它:
  · state.py 声明字段 + 默认值 0
  · safety.py 读它判 `>= 3`
**没有任何节点或 API 增加过它。** 于是 create_initial_state 每次都造出
unresolved_count=0, `>= 3` 永远为假 —— AGENTS.md 规则 5 写着的
"连续 3 轮未解决 → 转人工" 实际并不存在。

而守护它的单测 `test_unresolved_count_triggers_transfer` 手工构造
`unresolved_count=3` 的 state 去调 safety, 于是这条死分支被测得绿绿的:
**测试守着一个生产里永远到不了的状态。**

现在改成真实链路:
  safety 结算本轮 → 写回 state → checkpointer 持久化
  → chat.py 下一轮回读注入 → safety 继续累加
连续是"连续", 所以答上来一次必须清零。
"""

from app.agents.safety import SafetyComplianceAgent


def _state(answer: str, *, unresolved_count: int = 0, turn_count: int = 1):
    return {
        "messages": [],
        "agent_outputs": {"knowledge": answer},
        "intent": "knowledge",
        "unresolved_count": unresolved_count,
        "turn_count": turn_count,
    }


# 一句"明确表示没答上来"的话 —— 与转人工关键词同源
UNRESOLVED_ANSWER = "抱歉，我未找到相关的配置文档。"
# 一句正常回答 —— 不含任何转人工关键词
RESOLVED_ANSWER = "支付网关限流默认 1000 QPS，可在网关控制台调整。"


class TestUnresolvedSettlement:
    def test_resolved_answer_resets_counter(self):
        """答上来了 → 计数归零(哪怕上一轮已经 2 轮没解决)"""
        out = SafetyComplianceAgent()(_state(RESOLVED_ANSWER, unresolved_count=2))
        assert out["unresolved_count"] == 0

    def test_unresolved_answer_increments(self):
        out = SafetyComplianceAgent()(_state(UNRESOLVED_ANSWER, unresolved_count=1))
        assert out["unresolved_count"] == 2

    def test_first_unresolved_turn_starts_at_one(self):
        out = SafetyComplianceAgent()(_state(UNRESOLVED_ANSWER))
        assert out["unresolved_count"] == 1

    def test_resets_are_consecutive_not_cumulative(self):
        """
        ⭐ "连续"的语义: 1→2→(答上来)→0→1, 而不是 1→2→3。
        累计语义会让"中间成功过一次"的老问题也把用户推给人工。
        """
        agent = SafetyComplianceAgent()
        state = _state(UNRESOLVED_ANSWER)
        assert agent(state)["unresolved_count"] == 1
        state = _state(UNRESOLVED_ANSWER, unresolved_count=1)
        assert agent(state)["unresolved_count"] == 2
        state = _state(RESOLVED_ANSWER, unresolved_count=2)
        assert agent(state)["unresolved_count"] == 0
        state = _state(UNRESOLVED_ANSWER)
        assert agent(state)["unresolved_count"] == 1


class TestTransferAfterThreeUnresolved:
    def test_third_consecutive_unresolved_triggers_transfer(self):
        """⭐ 这条才是 AGENTS.md 承诺的行为 —— 现在它真的会发生"""
        out = SafetyComplianceAgent()(
            _state(UNRESOLVED_ANSWER, unresolved_count=2)
        )
        checks = out["safety_checks"]
        assert checks.get("should_transfer") is True
        assert "3" in checks.get("transfer_reason", "")

    def test_second_unresolved_does_not_transfer(self):
        """不到阈值不能转 —— 否则一两次没答上来就推给人工, 过度打扰"""
        out = SafetyComplianceAgent()(
            _state(UNRESOLVED_ANSWER, unresolved_count=1)
        )
        # 关键词规则仍会触发单轮转人工, 但原因必须是"本轮没答上来"而非"连续 3 轮"
        assert out["safety_checks"].get("transfer_reason") == "系统无法直接解答该问题"

    def test_reset_prevents_stale_transfer(self):
        """上一轮攒到 2, 本轮答上来了 → 不得转人工"""
        out = SafetyComplianceAgent()(
            _state(RESOLVED_ANSWER, unresolved_count=2)
        )
        assert out["unresolved_count"] == 0
        assert not out["safety_checks"].get("should_transfer")


class TestCounterIsWiredThroughState:
    """
    ⚠️ LangGraph 会**静默丢弃**未在 AgentState 声明的返回 key。
    safety 若不把 unresolved_count 放进返回值, 计数就传不到下一轮。
    """

    def test_safety_returns_the_counter(self):
        out = SafetyComplianceAgent()(_state(UNRESOLVED_ANSWER))
        assert "unresolved_count" in out, \
            "safety 必须回传 unresolved_count, 否则 LangGraph 收不到这个字段"

    def test_state_declares_the_field(self):
        from app.graph.state import AgentState

        assert "unresolved_count" in AgentState.__annotations__

    def test_chat_reads_counter_from_checkpoint(self):
        """
        跨轮记忆靠 checkpointer: 每轮 create_initial_state 造全新 state,
        不回读就等于每轮清零 —— 那正是这个 bug 的形态。
        """
        import inspect

        from app.api import chat

        src = inspect.getsource(chat)
        assert 'unresolved_count=_prev_unresolved' in src, \
            "chat.py 必须把上一轮计数注入新 state, 否则计数永远停在 0"
        assert 'turn_count=_prev_turn + 1' in src, \
            "turn_count 也不该恒为 1"


class TestEmptyAnswerShortCircuitDoesNotCorruptCounter:
    def test_no_answer_preserves_previous_value(self):
        """
        answer 为空时 safety 提前返回(没有可合规化的内容)。
        此时**不能**把计数清零 —— 否则"检索全空"这种系统故障
        会被记成"用户的问题解决了", 连续未解决永远攒不起来。
        """
        out = SafetyComplianceAgent()(_state("", unresolved_count=2))
        assert "unresolved_count" not in out, \
            "提前返回时不应回传计数(保持上一轮值), 更不能归零"
