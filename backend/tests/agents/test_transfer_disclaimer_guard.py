"""
================================================================
模块名: tests/agents/test_transfer_disclaimer_guard.py
作用: 转人工路径也必须带**合规声明**，且转人工文案必须带**受理组与热线**
================================================================

背景 (2026-10-21, 黄金集全量实跑发现):
    48 条黄金集实跑的 CI 门禁输出:

        合规声明覆盖率: 95.8%   ← 48 条里 2 条缺
        意图准确率:     77.1%

    缺的正是**转人工**用例。根因不在文案, 在**拓扑**:
    旧实现里 transfer 意图的 short_circuit 直接进融合节点 ——
    整层绕过了 safety_compliance。而 handoff_text 里**不含**合规关键词,
    所以这份对外文案一条声明都没有。

    ⚠️ 这与「所有业务路径强制收敛 safety_compliance（红线, 不可绕过）」
       矛盾 —— 短路路径恰好绕过了。

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/agents/fusion.py`（在**产出对外答案**的那一层补声明）
  新落点: 内核的 `safety` 节点是**唯一出口** ⇒ 转人工答案必然过合规层。
          合规声明由 `app/agent/kernel/safety.py::apply_compliance` 补；
          转人工的**受理组/热线**由 `app/modules/chat/router.py::_transfer_payload`
          从**领域包**下发（`pack.safety.transfer`）。

  ⭐ 因此本文件分成两段:
    ① 转人工答案必带合规声明（内核 safety 节点）
    ② 转人工载荷必带受理组与热线（api/chat.py + 包）

  ⚠️⚠️ **载荷里没有 `sla_text`**:
     领域包**没有声明响应时限**（`TransferSpec` 无该字段）⇒ 界面不许许诺
     包没承诺的东西（承诺链断 ⇒ 用户照着等一个不会来的时限）。
     ⇒ 本文件断言 **`sla_text` 不存在**，而不是"它等于某个值"。
"""

from __future__ import annotations

import pytest

# ============================================================
# 夹具
# ============================================================


def _pack():
    """带全部安规声明的包（纯数据）。"""
    from app.packs.models import (
        Notice,
        Pack,
        SafetySpec,
        TransferGroup,
        TransferSpec,
    )

    return Pack(
        id="demo_pack",
        name="示例包",
        persona="你是一个演示用的助手。",
        safety=SafetySpec(
            notices=(Notice(id="disclaimer", text="以上信息仅供参考。", always=True),),
            transfer=TransferSpec(
                keywords=("转人工",),
                unresolved_keywords=("未找到",),
                hotline="6000",
                hours="工作时间 9:00-18:00",
                groups=(
                    TransferGroup(id="helpdesk", name="IT 服务台（知识与权限支持）"),
                    TransferGroup(id="ops_support", name="IT 服务台（技术支持）"),
                ),
                handoff_text="正在为您转接 IT 服务台。内部热线 6000（工作时间 9:00-18:00）。",
            ),
        ),
    )


def _active_pack(monkeypatch):
    """把运行时激活包换成夹具包（内核的 safety 节点走 `get_active_pack()`）。"""
    from app.packs import runtime

    pack = _pack()
    monkeypatch.setattr(runtime, "get_active_pack", lambda: pack)
    return pack


# ============================================================
# ① 转人工答案必须带合规声明
# ============================================================


class TestTransferAnswerHasDisclaimer:
    def test_transfer_answer_contains_the_always_notice(self):
        """⭐ 转人工的对外答案必须带合规声明。

        新内核里这条是**拓扑保证**的：safety 是唯一出口 ⇒ 转人工答案
        必然过合规层。本守卫钉住"这条拓扑不许被绕开"。
        """
        from app.agent.kernel import safety

        out = safety.apply_compliance(
            "好的，我来帮您处理。",
            pack=_pack(),
            transfer_requested=True,
            transfer_group="helpdesk",
        )
        assert "以上信息仅供参考。" in out.answer, (
            f"转人工答案里没有合规声明: {out.answer!r}"
        )

    def test_transfer_answer_also_carries_the_handoff_text(self):
        """转人工答案必须带**受理文案**（否则用户不知道发生了什么）。"""
        from app.agent.kernel import safety

        out = safety.apply_compliance(
            "好的。", pack=_pack(), transfer_requested=True, transfer_group="helpdesk"
        )
        assert "正在为您转接 IT 服务台" in out.answer, (
            f"转人工答案里没有受理文案: {out.answer!r}"
        )
        assert out.should_transfer is True

    def test_not_added_twice_when_compliance_already_added(self):
        """⭐ 不重复叠加声明（过两次闸也不能出现两遍）。"""
        from app.agent.kernel import safety

        pack = _pack()
        first = safety.apply_compliance(
            "好的。", pack=pack, transfer_requested=True, transfer_group="helpdesk"
        )
        second = safety.apply_compliance(first.answer, pack=pack, transfer_requested=True)
        assert second.answer.count("以上信息仅供参考。") <= 1, (
            f"声明出现了 {second.answer.count('以上信息仅供参考。')} 次 —— 重复叠加"
        )

    def test_keyword_request_in_question_also_triggers_transfer(self):
        """用户明说"转人工" ⇒ 同样走转人工文案（关键词兜底）。"""
        from app.agent.kernel import safety

        out = safety.apply_compliance("好的。", pack=_pack(), question="我要转人工。")
        assert out.should_transfer is True, "明确的转人工请求没有被兜底"
        assert "以上信息仅供参考。" in out.answer


# ============================================================
# ② 转人工载荷：受理组 + 热线，**且不下发 sla_text**
# ============================================================


class TestTransferPayload:
    def test_payload_has_group_and_hotline(self, monkeypatch):
        """⭐ 转人工载荷必须带**受理组**与**热线** —— 缺一个用户就不知道找谁。"""
        from app.modules.chat.router import _transfer_payload

        _active_pack(monkeypatch)
        p = _transfer_payload(reason="系统无法直接解答该问题", group_id="helpdesk")
        assert p["type"] == "transfer"
        assert p["to_agent"], "转人工载荷里没有受理组"
        assert p["hotline"], "转人工载荷里没有热线"
        assert p["hours"], "转人工载荷里没有工时"
        assert p["reason"] == "系统无法直接解答该问题"

    def test_payload_does_not_promise_an_sla(self, monkeypatch):
        """⭐⭐ 载荷**不许**下发 `sla_text`。

        领域包没有声明响应时限（`TransferSpec` 无该字段）⇒ 界面不许许诺
        包没承诺的东西。旧实现按 intent 映射出一句写死的时限文案 ⇒
        那是"承诺链断了"（用户等一个不会来的时限）。

        ⇒ 这里断言**不存在**，而不是"等于某个值"。
        """
        from app.modules.chat.router import _transfer_payload

        _active_pack(monkeypatch)
        p = _transfer_payload(reason="系统无法直接解答该问题", group_id="helpdesk")
        assert "sla_text" not in p, (
            f"转人工载荷下发了 sla_text: {p!r} —— "
            "包没声明响应时限，界面不许许诺"
        )

    def test_group_id_resolves_to_the_pack_group_name(self, monkeypatch):
        """受理组名必须来自**包**（唯一真相源），不是按 intent 映射的写死表。"""
        from app.modules.chat.router import _transfer_payload

        pack = _active_pack(monkeypatch)
        p = _transfer_payload(reason="", group_id="ops_support")
        expected = next(g.name for g in pack.safety.transfer.groups if g.id == "ops_support")
        assert p["to_agent"] == expected, (
            f"受理组名与包不一致: {p['to_agent']!r} != {expected!r}"
        )

    def test_unknown_group_falls_back_to_the_first_declared_group(self, monkeypatch):
        """未知 group_id ⇒ 落到包里声明的第一个组（不许空）。"""
        from app.modules.chat.router import _transfer_payload

        pack = _active_pack(monkeypatch)
        p = _transfer_payload(reason="", group_id="不存在的组")
        assert p["to_agent"] == pack.safety.transfer.groups[0].name, (
            f"未知受理组没有兜底: {p!r}"
        )

    def test_explicit_target_wins(self, monkeypatch):
        """已解析出的受理组必须原样透传。"""
        from app.modules.chat.router import _transfer_payload

        _active_pack(monkeypatch)
        p = _transfer_payload(reason="", target="自定义受理组", group_id="helpdesk")
        assert p["to_agent"] == "自定义受理组"

    def test_from_role_is_stable(self, monkeypatch):
        """发信人恒为内核身份（决策 10: 意图与角色不再是概念）。"""
        from app.modules.chat.router import KERNEL_ROLE_NAME, _transfer_payload

        _active_pack(monkeypatch)
        p = _transfer_payload(reason="", group_id="helpdesk")
        assert p["from_role"] == KERNEL_ROLE_NAME


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
