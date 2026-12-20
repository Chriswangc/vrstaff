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

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/agents/safety.py::SafetyComplianceAgent.__call__`
          + `app/graph/state.py::AgentState`
  新落点: `app/agent/kernel/graph.py::safety_node`（结算）
          + `app/agent/kernel/safety.py::apply_compliance`（判定"本轮未解决"）
          + `app/agent/kernel/state.py::KernelState`（声明）
          + `app/modules/chat/router.py`（从 checkpoint 回读注入）

  ⚠️ 判定源从"旧画像的 TRANSFER_KEYWORDS"改成**包的**
     `pack.safety.transfer.unresolved_keywords`（规约决策 21）。
"""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage

#: 一句"明确表示没答上来"的话 —— 与包的 unresolved_keywords 同源。
UNRESOLVED_ANSWER = "抱歉，未找到相关的配置文档。"
#: 一句正常回答 —— 不含任何未解决信号词。
RESOLVED_ANSWER = "支付网关限流默认 1000 QPS，可在网关控制台调整。"


def _pack():
    """造一个包：声明文本**不含**未解决信号词（避免与条款文案互相污染）。

    ⭐ 为什么夹具包要"干净"：本文件守的是**计数语义**（累加/清零），
       不是"哪个词算信号"。信号词的判定由 `pack.safety.transfer`
       声明（唯一真相源），不在这里写死第二份。
    """
    from app.packs.models import Notice, Pack, SafetySpec, TransferSpec

    return Pack(
        id="demo_pack",
        name="示例包",
        safety=SafetySpec(
            notices=(Notice(id="disclaimer", text="以上信息仅供参考。", always=True),),
            transfer=TransferSpec(
                keywords=("转人工",),
                unresolved_keywords=("未找到",),
                hotline="6000",
            ),
        ),
    )


@pytest.fixture
def kernel_pack(monkeypatch):
    """把运行时激活包换成夹具包。"""
    from app.packs import runtime

    monkeypatch.setattr(runtime, "get_active_pack", lambda: _pack())
    return _pack()


def _settle(answer: str, *, unresolved_count: int = 0) -> dict:
    """跑一次内核的 safety 节点（等价于旧实现里的"结算本轮"）。"""
    from app.agent.kernel.graph import safety_node
    from app.agent.kernel.state import create_kernel_state

    state = create_kernel_state("问题", unresolved_count=unresolved_count)
    state["messages"] = [AIMessage(content=answer, id="m1")]
    return safety_node(state)


# ============================================================
# ① 结算语义：连续累加 / 解决后清零
# ============================================================


class TestUnresolvedSettlement:
    def test_resolved_answer_resets_counter(self, kernel_pack):
        """答上来了 → 计数归零(哪怕上一轮已经 2 轮没解决)"""
        out = _settle(RESOLVED_ANSWER, unresolved_count=2)
        assert out["unresolved_count"] == 0, (
            f"答上来了却没清零: {out.get('unresolved_count')!r}"
        )

    def test_unresolved_answer_increments(self, kernel_pack):
        out = _settle(UNRESOLVED_ANSWER, unresolved_count=1)
        assert out["unresolved_count"] == 2

    def test_first_unresolved_turn_starts_at_one(self, kernel_pack):
        out = _settle(UNRESOLVED_ANSWER)
        assert out["unresolved_count"] == 1

    def test_resets_are_consecutive_not_cumulative(self, kernel_pack):
        """
        ⭐ "连续"的语义: 1→2→(答上来)→0→1, 而不是 1→2→3。
        累计语义会让"中间成功过一次"的老问题也把用户推给人工。
        """
        assert _settle(UNRESOLVED_ANSWER)["unresolved_count"] == 1
        assert _settle(UNRESOLVED_ANSWER, unresolved_count=1)["unresolved_count"] == 2
        assert _settle(RESOLVED_ANSWER, unresolved_count=2)["unresolved_count"] == 0
        assert _settle(UNRESOLVED_ANSWER)["unresolved_count"] == 1


# ============================================================
# ② 状态键必须先声明（LangGraph 会静默丢弃未声明的键）
# ============================================================


class TestCounterIsWiredThroughState:
    def test_safety_returns_the_counter(self, kernel_pack):
        """⚠️ safety 节点若不把 unresolved_count 放进返回值, 计数就传不到下一轮。"""
        out = _settle(UNRESOLVED_ANSWER)
        assert "unresolved_count" in out, (
            "safety 必须回传 unresolved_count, 否则 LangGraph 收不到这个字段"
        )

    def test_state_declares_the_field(self):
        from app.agent.kernel.state import KernelState

        assert "unresolved_count" in KernelState.__annotations__

    def test_chat_reads_counter_from_checkpoint(self):
        """
        跨轮记忆靠 checkpointer: 每轮 create_kernel_state 造全新 state,
        不回读就等于每轮清零 —— 那正是这个 bug 的形态。
        """
        import inspect

        from app.modules.chat import router as chat

        src = inspect.getsource(chat)
        assert "unresolved_count=_prev_unresolved" in src, (
            "chat.py 必须把上一轮计数注入新 state, 否则计数永远停在 0"
        )
        assert "turn_count=_prev_turn + 1" in src, (
            "turn_count 也不该恒为 1"
        )


# ============================================================
# ③ 空答案不得破坏计数
# ============================================================


class TestEmptyAnswerDoesNotCorruptCounter:
    def test_no_answer_preserves_previous_value(self, kernel_pack):
        """
        上游没答案时**不能**把计数清零 —— 否则"检索全空"这种系统故障
        会被记成"用户的问题解决了", 连续未解决永远攒不起来。
        """
        out = _settle("", unresolved_count=2)
        assert "unresolved_count" not in out, (
            f"空答案时不该回传计数(保持上一轮值), 更不能归零: {out.get('unresolved_count')!r}"
        )


# ============================================================
# ④ ⭐ 两个产品缺口（主会话接手，见 docs/baseline/slice1-triage-D.md）
# ============================================================


class TestKnownProductGaps:
    def test_real_pack_normal_answer_is_not_counted_as_unresolved(self):
        """⭐⭐ 真实包下，一条**正常**答案不该被判成"未解决"。

        ⚠️ 这条守的是"声明文案与信号词不许互相污染"——
           判据是**效果**（正常答案不增加计数），不是"某个函数返回了什么"。
        """
        from app.agent.kernel.graph import safety_node
        from app.agent.kernel.state import create_kernel_state

        state = create_kernel_state("问题", unresolved_count=2)
        state["messages"] = [AIMessage(content=RESOLVED_ANSWER, id="m1")]
        out = safety_node(state)
        assert out.get("unresolved_count") == 0, (
            f"正常答案被记成了未解决（计数 {out.get('unresolved_count')!r}）—— "
            "包的声明文案与未解决信号词撞了"
        )

    def test_threshold_triggers_a_transfer_suggestion(self, kernel_pack):
        """⭐ 连续 3 轮未解决 ⇒ 必须**建议转人工**（AGENTS.md 规则 5）。

        ⚠️ 判据落在 `safety_checks` 上（内核把"要不要转人工"记在那里，
           由 api/chat.py 组装 transfer 事件下发）。
        """
        out = _settle(UNRESOLVED_ANSWER, unresolved_count=2)
        checks = out.get("safety_checks") or {}
        assert checks.get("should_transfer") is True, (
            f"连续第 3 轮未解决却没有建议转人工: {checks}"
        )
