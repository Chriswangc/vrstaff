"""
================================================================
模块名: tests/agents/test_safety_rules_per_answer.py
作用: 合规层的规则必须**按答案内容**生效, 而不是按"这一轮加过没有"
================================================================

================================================================
守的是什么(逐字继承 2026-10-21 黄金集第二轮实跑的缺陷)
================================================================
    旧实现里, 安全层的规则用**整轮次标志**判断"要不要追加":

        第 1 跳: knowledge 产出答案 A → 追加免责声明 → disclaimer_added=True
        第 2 跳: business 产出**新**答案 B → 标志已是 True → **跳过追加**
        ⇒ 最终对外答案是 B → **B 一条免责声明都没有**

    ⭐ 症状极具误导性:
      · 常规单跳路径**全绿** —— 缺陷只在多产出路径上出现
      · 合规声明覆盖率**偶发**掉到 89.6%(而不是稳定掉),
        看起来像"模型不稳定", 实际上取决于第二跳选了谁

    根因: **标志的作用域错了** —— 标志是"整轮次"的, 而答案是"按条"的。
    修法: 规则改成**内容幂等** —— 判断"这条答案里有没有这段文本",
          而不是"这一轮加过没有":
          · 同一条答案重复过合规层 → 不重复追加 (幂等, 原文的意图)
          · 换了一条答案           → 照常追加 (不漏, 这才是红线的要求)

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/agents/safety.py::SafetyComplianceAgent.__call__`
          （整轮次标志 disclaimer_added / ticket_timeline_added ...）
  新落点: `app/agent/kernel/safety.py::apply_compliance`（**随包的合规层**）

  ⭐ 内核的拓扑已经让"多跳"消失（只有 3 个节点、单条消息流），
     但**同一条不变量依然成立**，只是形态变了：
       · 旧形态：同一轮里两条答案，第二条漏声明
       · 新形态：**任何一条**进合规层的答案都必须带常驻条款；
         且"加没加过"必须由**内容**判定，不能由任何跨调用的标志判定。

  ⇒ 判据从"第 2 跳的答案带不带声明"改成:
       ① 每一条进合规层的答案都带常驻条款（内容判定）
       ② 同一段文本重复过闸不重复加（幂等）
       ③ **源码层面**：追加动作由内容判定把门，不许有"整轮次标志"
"""

from __future__ import annotations

import pytest

# ============================================================
# 夹具：造一个带全部安规声明的包（纯数据，不依赖磁盘上的包）
# ============================================================


def _pack():
    from app.packs.models import (
        Notice,
        Pack,
        RedactionRule,
        RedactionSpec,
        SafetySpec,
        TransferGroup,
        TransferSpec,
    )

    return Pack(
        id="demo_pack",
        name="示例包",
        persona="你是一个演示用的助手。",
        safety=SafetySpec(
            notices=(
                Notice(id="disclaimer", text="以上信息仅供参考。", always=True),
                Notice(
                    id="ticket",
                    text="工单在 4 小时内响应。",
                    always=False,
                    keywords=("工单", "SLA"),
                    when="用户询问工单时效时",
                ),
                Notice(id="privacy", text="已自动隐藏您的敏感信息。", always=False),
            ),
            redaction=RedactionSpec(
                rules=(
                    RedactionRule(
                        name="手机号",
                        pattern=r"(?<!\d)(?P<head>1[3-9]\d)\d{4}(?P<tail>\d{4})(?!\d)",
                        mask="{head}****{tail}",
                    ),
                ),
                must_mask=("我的手机号是 13812345678",),
                notice_id="privacy",
            ),
            transfer=TransferSpec(
                keywords=("转人工", "人工客服"),
                unresolved_keywords=("未找到",),
                hotline="6000",
                hours="工作时间 9:00-18:00",
                groups=(TransferGroup(id="helpdesk", name="服务台", when="系统使用类问题"),),
                handoff_text="正在为您转接服务台。热线 6000。",
            ),
            confidential=("内部系统",),
            confidential_notice="保密提醒：仅限内部使用。",
        ),
    )


def _compliance():
    from app.agent.kernel import safety

    return safety


# ============================================================
# ① 每一条答案都带常驻条款（内容判定，不是标志位）
# ============================================================


class TestEveryAnswerGetsTheAlwaysNotice:
    def test_first_answer_gets_the_notice(self):
        s = _compliance()
        out = s.apply_compliance("限流阈值默认 1000 QPS[1]。", pack=_pack())
        assert "以上信息仅供参考。" in out.answer, "常驻条款没有附上"
        assert out.added_notice_ids == ["disclaimer"]

    def test_a_different_answer_also_gets_the_notice(self):
        """⭐⭐ 核心: **换了一条答案**，声明照常附上。

        旧实现的缺陷正是这里 —— 第二条答案因为"标志已是 True"被跳过。
        新实现的等价风险是"合规层记住了上一条答案加过声明"。
        ⇒ 判据: 两条**互不相同**的答案，各自单独过闸，都必须带声明。
        """
        s = _compliance()
        pack = _pack()

        first = s.apply_compliance("限流阈值默认 1000 QPS[1]。", pack=pack)
        second = s.apply_compliance("订单支付流程为: 创建订单 → 下单 → 回调[3]。", pack=pack)

        assert "以上信息仅供参考。" in first.answer
        assert "以上信息仅供参考。" in second.answer, (
            "换了一条答案就没有常驻条款 —— "
            "说明合规层用'整轮次标志'把门，而答案是按条的"
        )
        assert second.added_notice_ids == ["disclaimer"], (
            f"第二条答案的补条款记录不对: {second.added_notice_ids}"
        )

    def test_a_fresh_compliance_call_does_not_inherit_the_previous_flag(self):
        """⭐ 合规层**无状态**: 两次调用之间不共享任何"已加过"的记忆。"""
        s = _compliance()
        pack = _pack()
        s.apply_compliance("答案一。", pack=pack)
        out = s.apply_compliance("答案二。", pack=pack)
        assert "以上信息仅供参考。" in out.answer, "第二次调用丢了常驻条款"
        assert out.added_notice_ids == ["disclaimer"]


# ============================================================
# ② 幂等：同一条答案重复过闸不重复加
# ============================================================


class TestIdempotency:
    def test_same_answer_is_not_duplicated(self):
        s = _compliance()
        out = s.apply_compliance("答案是 42。以上信息仅供参考。", pack=_pack())
        assert out.answer.count("以上信息仅供参考。") == 1, "条款被重复追加了"

    def test_repeated_passes_do_not_change_the_answer(self):
        s = _compliance()
        pack = _pack()
        first = s.apply_compliance("答案是 42。", pack=pack)
        second = s.apply_compliance(first.answer, pack=pack)
        assert second.answer == first.answer, "重复过闸改变了答案"
        assert second.added_notice_ids == [], "重复过闸又补了一遍条款"

    def test_transfer_handoff_text_is_not_duplicated(self):
        """⭐ 转人工文案同样按内容判定 —— 否则过两次闸就出现两段转接话。"""
        s = _compliance()
        pack = _pack()
        first = s.apply_compliance("好的。", pack=pack, transfer_requested=True)
        second = s.apply_compliance(first.answer, pack=pack, transfer_requested=True)
        assert second.answer.count("正在为您转接服务台。热线 6000。") == 1, (
            "转人工文案被重复追加了"
        )


# ============================================================
# ③ 其余三条规则同样是"按内容"判定
# ============================================================


class TestOtherRulesAreAlsoPerAnswer:
    def test_conditional_notice_reaches_a_later_answer(self):
        """规则 2（条件条款）: 关键词命中的是**本轮答案 + 本轮问题**，
        不是"这一轮加过没有"。"""
        s = _compliance()
        pack = _pack()

        first = s.apply_compliance("工单提交入口在内部工单系统。", pack=pack, question="工单怎么提")
        assert "工单在 4 小时内响应。" in first.answer, "条件条款没附上"

        second = s.apply_compliance("VPN 客户端的接入步骤见配置手册。", pack=pack, question="VPN 怎么接")
        assert "工单在 4 小时内响应。" not in second.answer, (
            "没命中关键词却附上了条件条款 —— 在所有答案上撒怀疑"
        )

    def test_confidential_notice_reaches_a_later_answer(self):
        """规则 4（保密提示）: 触发条件是**答案内容**。"""
        s = _compliance()
        pack = _pack()

        first = s.apply_compliance("这是内部系统的架构设计。", pack=pack)
        assert "保密提醒：仅限内部使用。" in first.answer, "含保密关键词却没附保密提示"

        second = s.apply_compliance("限流默认 1000 QPS。", pack=pack)
        assert "保密提醒：仅限内部使用。" not in second.answer, (
            "不含保密关键词却附上了保密提示"
        )

    def test_transfer_hint_reaches_a_later_answer(self):
        """转人工文案: 触发条件是"本轮请求转人工"或"问题里出现转人工关键词"。"""
        s = _compliance()
        pack = _pack()

        first = s.apply_compliance("好的。", pack=pack, transfer_requested=True)
        assert "正在为您转接服务台。热线 6000。" in first.answer, "转人工没带受理文案"

        second = s.apply_compliance("限流默认 1000 QPS。", pack=pack)
        assert "正在为您转接服务台。热线 6000。" not in second.answer, (
            "没请求转人工却附上了转人工文案"
        )


# ============================================================
# ④ 防回退: 结构守卫 —— 不许把判定改回"标志位"
# ============================================================


class TestNoFlagScopedSemantics:
    """⭐⭐ 防回退: 追加动作必须由**内容**判定把门。

    ⚠️ 为什么用源码断言: 行为测试能抓住"漏加", 但抓不住
       "有人把内容判定改回标志位判定" —— 那样行为测试会在**别的**用例上红,
       症状指向错误的文件。
       这里直接把内容判定表达式钉死。
    """

    def test_notice_append_is_guarded_by_content_check(self):
        """常驻条款的追加必须由"这段文本已在不在答案里"把门。"""
        import inspect

        from app.agent.kernel import safety

        src = inspect.getsource(safety.apply_compliance)
        assert "_contains(text, notice.text)" in src, (
            "常驻条款的追加没有按答案内容判定 —— "
            "标志是整轮次的, 答案是按条的, 用标志把门必然漏"
        )

    def test_transfer_append_is_guarded_by_content_check(self):
        """转人工文案同样按内容判定（它跨调用重复落地的风险一样存在）。"""
        import inspect

        from app.agent.kernel import safety

        src = inspect.getsource(safety.apply_compliance)
        assert "_contains(text, transfer.handoff_text)" in src, (
            "转人工文案的追加没有内容判定"
        )

    def test_no_run_scoped_notice_flag_short_circuits_the_append(self):
        """⭐ 不许出现"本轮已加过声明 ⇒ 跳过追加"的短路。

        ⚠️ 判据: 合规层**不得**有"已加过声明"的入参或跨调用记忆 ——
           那正是旧实现那个 bug 的形状。
        """
        import inspect

        from app.agent.kernel import safety

        sig = inspect.signature(safety.apply_compliance)
        forbidden = {"notice_added", "disclaimer_added", "added", "already_added"}
        assert not (set(sig.parameters) & forbidden), (
            f"合规层出现了'已加过'类入参 {set(sig.parameters) & forbidden} —— "
            "那是整轮次标志的入口，答案一旦换一条就会漏声明"
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
