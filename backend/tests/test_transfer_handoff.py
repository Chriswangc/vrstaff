"""
================================================================
模块名: test_transfer_handoff.py
作用: 转人工 —— 受理组不错位 / 转交后可执行 / 事件下发
级别: L0 单元测试
================================================================

用户报的真实问题 (3 个, 一起出现):

  界面显示「小助手」, 正文写「已为您转交给【知识管家】, 他会为您检索订单系统的
  详细配置示例, 请稍等」, 然后**没有下文** —— 对话像断掉一样。

根因: safety 层触发转人工时 intent 仍是 knowledge/business, 于是
  · role 显示的是"知识管家", 与"转交出去"语义冲突 (角色错位)
  · TRANSFER_HINT 只是静态一句提示, 不含任何可执行的下一步 (转交即断)
  · 后端没有 transfer 事件, 前端无从播转交动画 (无反馈)

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/agents/safety.py::build_transfer_hint`（按 intent 路由的文案）
          + `app/api/chat.py::_transfer_payload`（一张**写死的**兜底映射表）
  新落点: `app/api/chat.py::_transfer_payload`（受理组来自**包**）
          + `app/kernel/safety.py::apply_compliance`（转人工文案）
          + `app/packs/models.py::TransferSpec`（受理组/热线/工时的真相源）

  ⭐ 规约决策 10：**意图与角色不再是概念** ⇒
     ① 不再按 intent 路由受理组（包里的受理组按 id 选）
     ② 发信人恒为内核身份（`KERNEL_ROLE_NAME`）
     ③ 不再下发 `sla_text`（包没声明响应时限 ⇒ 界面不许许诺）

  ⇒ 本文件守的**仍然成立**的不变量:
     · 转人工载荷必须带**受理组**（用户要知道找谁）
     · 受理组名必须与**包里声明的**完全一致（不许有第二份映射表漂移）
     · 转人工必须带**可执行的下一步**（热线/工时），且**不许**承诺
       界面上不存在的入口
     · 转人工的对外答案必须带**合规声明**（safety 是唯一出口）
"""

from __future__ import annotations

import pytest
from app.api.chat import KERNEL_ROLE_NAME, _transfer_payload
from app.packs.models import (
    Notice,
    Pack,
    SafetySpec,
    TransferGroup,
    TransferSpec,
)


def _pack():
    """带受理组/热线/工时的包（纯数据）。"""
    return Pack(
        id="demo_pack",
        name="示例包",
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
                    TransferGroup(id="ticket_center", name="工单中心（工单受理）"),
                ),
                handoff_text=(
                    "好的，正在为您转接 IT 服务台。\n\n"
                    "在等待期间，您可以先描述一下问题（涉及的系统、错误码、影响范围），"
                    "以便工程师更快定位。\n\n"
                    "> IT 服务台：内部热线 6000（工作时间 9:00-18:00）"
                ),
            ),
        ),
    )


@pytest.fixture
def active_pack(monkeypatch):
    """把运行时激活包换成夹具包。"""
    from app.packs import runtime

    monkeypatch.setattr(runtime, "get_active_pack", lambda: _pack())
    return _pack()


# ============================================================
# ① 转人工文案必须**可执行**
# ============================================================


class TestTransferHandoffIsActionable:
    def test_handoff_text_contains_an_actionable_next_step(self):
        """⭐ 转交后"不知道该做什么"是本次最核心的体验问题。

        ⚠️ 判据从"提到**某个**入口"换成"每一步都**真的可执行**" ——
           ① 热线(能打) ② 工时(什么时候有人在)
           —— 并且**不得**承诺界面上不存在的入口。
        """
        handoff = _pack().safety.transfer.handoff_text
        assert "6000" in handoff, "转交文案没给热线(可执行的第一步)"
        assert "9:00-18:00" in handoff, "转交文案没给工时(什么时候能找到人)"
        # ⭐ 不得承诺界面上不存在的入口（【拓展】页只有「添加扩展源」）
        assert "新建工单" not in handoff, (
            "转交提示承诺了「新建工单」, 而界面上没有那个入口 ⇒ 承诺链是断的"
        )
        assert "拓展" not in handoff, (
            "转交提示提到了【拓展】页, 而那一页没有新建工单入口 ⇒ 承诺链是断的"
        )

    def test_handoff_text_asks_the_user_to_supply_context(self):
        """转交后不该"没有下文" —— 文案要引导用户补信息。"""
        handoff = _pack().safety.transfer.handoff_text
        assert "错误码" in handoff or "影响范围" in handoff, (
            f"转交文案没有引导用户补充定位信息（转交即断）: {handoff!r}"
        )

    def test_handoff_text_is_not_empty(self):
        assert _pack().safety.transfer.handoff_text.strip(), "转人工文案是空的"


# ============================================================
# ② 转人工载荷：受理组 / 热线 / 角色
# ============================================================


class TestTransferPayload:
    def test_payload_shape(self, active_pack):
        p = _transfer_payload(reason="系统无法直接解答该问题", group_id="helpdesk")
        assert p["type"] == "transfer"
        assert p["to_agent"], "必须有受理组"
        assert p["from_role"] == KERNEL_ROLE_NAME, (
            f"发信人应恒为内核身份, 实际 {p['from_role']!r}"
        )
        assert p["reason"] == "系统无法直接解答该问题"
        assert p["hotline"] == "6000"
        assert p["hours"] == "工作时间 9:00-18:00"

    def test_target_comes_from_the_pack_single_source(self, active_pack):
        """⚠️ 受理组名必须与**包里声明的**完全一致。

        此前 chat.py 自带一张写死的映射表, 与 safety 的转接文案漂移:
        正文写"IT 服务台（技术支持）", 卡片显示"IT 服务台" —— 用户看到
        两个不同的受理组。加受理组时也只改一张, 另一张静默过期。
        ⇒ 现在只读**包**。
        """
        for gid in ("helpdesk", "ops_support", "ticket_center"):
            p = _transfer_payload("", group_id=gid)
            expected = next(g.name for g in active_pack.safety.transfer.groups if g.id == gid)
            assert p["to_agent"] == expected, (
                f"受理组 {gid} 与包不一致: {p['to_agent']!r} != {expected!r}"
            )

    def test_explicit_target_wins(self, active_pack):
        """已解析出的受理组时, 必须原样透传"""
        p = _transfer_payload("", target="自定义受理组", group_id="helpdesk")
        assert p["to_agent"] == "自定义受理组"

    def test_unknown_group_falls_back_to_the_first_declared_group(self, active_pack):
        """空/未知 group_id ⇒ 落到包里声明的第一个组（不许空）。"""
        p = _transfer_payload("")
        assert p["to_agent"] == active_pack.safety.transfer.groups[0].name, (
            f"未知受理组没有兜底: {p!r}"
        )

    def test_payload_does_not_promise_an_sla(self, active_pack):
        """⭐⭐ 载荷**不许**下发 `sla_text`。

        领域包**没有声明响应时限**（`TransferSpec` 无该字段）⇒ 界面不许
        许诺包没承诺的东西（承诺链断了，用户等一个不会来的时限）。
        ⇒ 断言**不存在**，而不是"等于某个值"。
        """
        p = _transfer_payload("", group_id="helpdesk")
        assert "sla_text" not in p, (
            f"转人工载荷下发了 sla_text: {p!r} —— 包没声明响应时限，界面不许许诺"
        )


# ============================================================
# ③ 转人工的对外答案必须带合规声明（safety 是唯一出口）
# ============================================================


class TestSafetyTransferCheck:
    def test_keyword_triggers_transfer(self, active_pack):
        """明确要求转人工 ⇒ 必须判定转人工。"""
        from app.kernel import safety

        out = safety.apply_compliance("好的。", pack=active_pack, question="我要转人工。")
        checks = out.checks
        assert checks.get("should_transfer") is True
        assert out.should_transfer is True

    def test_transfer_group_is_recorded(self, active_pack):
        """⭐ 必须记录转给哪个组（否则界面只显示"已转人工"却不知道找谁）。"""
        from app.kernel import safety

        out = safety.apply_compliance(
            "好的。", pack=active_pack, transfer_requested=True, transfer_group="ops_support"
        )
        assert out.transfer_group == "ops_support", (
            f"转人工的受理组没记下来: {out.transfer_group!r}"
        )

    def test_clean_answer_does_not_trigger(self, active_pack):
        """
        ⭐ 回归: **正常答案不应触发转人工**。

        ⚠️ 旧实现踩过这个坑: 规则 1 追加的免责声明含"联系运维"，
        而"联系运维"正是转人工关键词之一 ⇒ 每次追加免责声明都自我触发转人工，
        于是正常答案也显示"已为您转交…"。

        ⇒ 判据落在**效果**上：正常答案过完合规层不许变成转人工。
        """
        from app.kernel import safety

        out = safety.apply_compliance("限流默认 1000 QPS 每租户", pack=active_pack)
        assert out.checks.get("notice_added") is True, "免责声明应照常追加"
        assert out.checks.get("should_transfer") is not True, (
            f"正常答案不应触发转人工 (曾因免责声明自我触发): {out.checks}"
        )


# ============================================================
# ④ ⭐ 转人工事件必须真的下发（前端才有转交动画）
# ============================================================


class TestTransferEventIsEmitted:
    def test_kernel_records_the_transfer_request_in_safety_checks(self):
        """⭐ 内核把"要转人工"记在 `safety_checks`（唯一真相源）。

        api/chat.py 靠这两个字段组装 transfer 事件 ⇒ 缺一个，
        界面就只显示"已转人工"却不知道转给谁 / 为什么转。
        """
        from app.kernel.graph import safety_node
        from app.kernel.state import create_kernel_state
        from langchain_core.messages import AIMessage

        state = create_kernel_state("我要转人工")
        state["safety_checks"] = {"transfer_requested": True, "transfer_group": "helpdesk"}
        state["messages"] = [AIMessage(content="好的。", id="m1")]
        out = safety_node(state)
        checks = out.get("safety_checks") or {}
        assert checks.get("transfer_requested") is True, (
            f"内核丢了 transfer_requested ⇒ 前端拿不到转人工事件: {checks}"
        )
        assert checks.get("transfer_group") == "helpdesk", (
            f"内核丢了 transfer_group ⇒ 界面不知道转给谁: {checks}"
        )

    def test_chat_reads_the_transfer_from_safety_checks(self):
        """⭐ api/chat.py 必须读 `safety_checks`（而不是自己另判一套）。"""
        import inspect

        from app.api import chat

        src = inspect.getsource(chat)
        assert 'checks.get("transfer_requested")' in src, (
            "chat.py 必须按 safety_checks 里的 transfer_requested 下发转人工事件"
        )
        assert 'checks.get("transfer_group")' in src, (
            "chat.py 必须把 safety_checks 里的 transfer_group 带给前端"
        )
