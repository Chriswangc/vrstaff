"""
================================================================
模块名: tests/agents/test_safety_empty_answer_degradation.py
作用: 上游空答案时, 合规层**不得**整层跳过
================================================================

背景 (方案 E9):
    旧 safety.py 里有一段"上游没给答案就直接 return"的短路。它的本意是
    "没有答案可改写就别改写了", 但实际后果是这条路径上:

      · 没有免责声明 (合规声明缺失)
      · 没有脱敏 / 保密提示
      · 没有降级标记 (用户以为拿到的是正常答案)

    随后 fusion 用自己的兜底文案把答案发给用户 —— 而那条兜底文案
    **同样没有免责声明**。于是"安全层是强制收敛红线, 不可绕过"这句话
    在这条路径上是**假的**: 用户确实收到了没经过合规处理的文本。

    处置: 产一个兜底答案 + 记 degradations, 然后**继续走 4 条规则**。
    免责声明于是落在兜底答案上, 合规声明不再缺失。

⭐ 另一个容易踩的坑: 兜底文案里通常有"转人工处理"这类词, 而它是
   safety 的转人工关键词之一。所以**判据必须用上游原文(空)**,
   不能用兜底后的文本 —— 否则"上游没答案"会自触发转人工。

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/agents/safety.py::SafetyComplianceAgent.__call__`
  新落点: `app/agent/kernel/graph.py::safety_node`（内核的**唯一出口**）
          + `app/agent/kernel/safety.py::apply_compliance`

  ⭐ 新内核里这条不变量**更强**了:
    旧实现需要"空答案时不要 return"（靠一个 if 撑着，忘了就漏）；
    新内核的 safety 节点是图的**唯一出口** ⇒ 空答案**必然**过合规层
    （靠拓扑保证，不靠 if）。

  ⇒ 判据从"调用方忘了 return 吗"改成:
       ① 空上游答案 ⇒ 产出**非空**兜底正文（用户看到的是空白 = 故障）
       ② 兜底正文**带常驻条款**（合规声明不缺失）
       ③ 空上游答案 ⇒ **不自触发转人工**（判据用上游原文，不是兜底文本）
       ④ 空上游答案 ⇒ **不结算**连续未解决计数
          （空答案是系统故障，不是"用户的问题解决了"）
"""

from __future__ import annotations

import pytest


def _pack():
    """带全部安规声明的包（纯数据）。"""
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
            notices=(Notice(id="disclaimer", text="以上信息仅供参考。", always=True),),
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
        ),
    )


@pytest.fixture
def empty_answer_out(monkeypatch):
    """跑一次内核的 safety 节点，模拟"上游给了空答案"。

    ⚠️ 用 pytest 的 `monkeypatch` 夹具（不是手搓 MonkeyPatch）——
       手搓的那个不会在用例结束时还原 ⇒ 会污染后续用例的激活包。
    """
    from app.agent.kernel import graph
    from app.agent.kernel.state import create_kernel_state
    from app.packs import runtime

    monkeypatch.setattr(runtime, "get_active_pack", lambda: _pack())

    def _run(*, unresolved_count: int = 0) -> dict:
        state = create_kernel_state("问题", unresolved_count=unresolved_count)
        # 上游给了**一条空答案**（不是没有消息 —— 那条路径由别的守卫守）
        state["messages"] = [_empty_ai_message()]
        return graph.safety_node(state)

    return _run


def _empty_ai_message():
    from langchain_core.messages import AIMessage

    return AIMessage(content="", id="m-empty")


def _answer_text(out: dict) -> str:
    msgs = out.get("messages") or []
    return "\n".join(str(getattr(m, "content", m)) for m in msgs)


# ============================================================
# ① 空答案 ⇒ 必须有兜底正文（不是空白）
# ============================================================


class TestEmptyUpstreamAnswer:
    def test_fallback_answer_is_produced(self, empty_answer_out):
        """必须产兜底答案 —— 否则用户看到的是空白。

        ⭐ 断言的是**兜底正文**(内核的 NO_RESULT_TEXT), 不是"某个值非空"。
          后者太弱: 摘掉兜底之后答案只剩免责声明, 照样"非空" ——
          守卫看不见这个变异。
        """
        from app.agent.kernel.graph import NO_RESULT_TEXT

        out = empty_answer_out()
        text = _answer_text(out)
        assert text.strip(), "空上游答案 ⇒ 用户收到空白"
        assert NO_RESULT_TEXT in text, (
            f"兜底正文不在答案里 —— 用户看到的是空白/只剩声明: {text!r}"
        )

    def test_disclaimer_is_still_added(self, empty_answer_out):
        """⭐⭐ 合规声明不得缺失 —— 这条路径以前整层跳过了安全层。"""
        out = empty_answer_out()
        text = _answer_text(out)
        assert "以上信息仅供参考。" in text, (
            f"空答案路径没有加合规声明 —— 合规声明在这条路径上缺失: {text!r}"
        )
        assert (out.get("safety_checks") or {}).get("notice_added") is True

    def test_redaction_still_runs_on_the_fallback(self):
        """⭐ 合规层的**脱敏**也不许被跳过（它是红线的一部分）。"""
        from app.agent.kernel import safety

        out = safety.apply_compliance("我的手机号是 13812345678", pack=_pack())
        assert "13812345678" not in out.answer, "脱敏被跳过了"
        assert out.checks["sensitive_masked"] is True


# ============================================================
# ② 空答案 ⇒ 不自触发转人工
# ============================================================


class TestFallbackDoesNotTriggerTransfer:
    def test_fallback_does_not_trigger_transfer(self, empty_answer_out):
        """⭐ 兜底文案含"转人工处理"等词, 不能让转人工自触发。

        ⚠️ 判据必须用**上游原文**(空) —— 用兜底后的文本判定就会自触发。
        """
        out = empty_answer_out()
        checks = out.get("safety_checks") or {}
        assert checks.get("should_transfer") is not True, (
            f"空答案触发了转人工 (兜底文案自触发关键词): {checks}"
        )

    def test_empty_answer_does_not_settle_the_unresolved_counter(self, empty_answer_out):
        """⭐ 空答案是**系统故障**(检索全空), 不是"用户的问题解决了"。

        ⇒ 连续未解决计数**不许**被清零 —— 否则计数永远攒不起来。
        """
        out = empty_answer_out(unresolved_count=2)
        assert "unresolved_count" not in out, (
            f"空答案时不该结算连续未解决计数: {out.get('unresolved_count')!r}"
        )


# ============================================================
# ③ ⭐ 结构保证：合规层是**唯一出口**（空答案也必然过）
# ============================================================


class TestComplianceIsTheOnlyExit:
    def test_safety_node_is_the_only_path_to_end(self):
        """⭐⭐ 拓扑保证：空答案**不可能**绕过合规层。

        ⚠️ 这条比"调用方记得写 if"强得多 ——
           旧实现的漏洞正是"那个 if 忘了写/被改掉"。
           内核里 safety 是唯一出口 ⇒ 空答案必然过合规层。
        """
        from app.agent.kernel import graph

        edges = graph.build_kernel_graph().get_graph().edges
        to_end = [e for e in edges if e[1] == "__end__"]
        assert len(to_end) == 1, f"到 END 的边应恰好一条, 实际 {to_end}"
        assert to_end[0][0] == "safety", (
            f"到 END 的边必须来自 safety, 实际来自 {to_end[0][0]} —— "
            "其它节点能直接结束就意味着答案可以绕过合规层"
        )

    def test_every_kernel_node_reaches_only_the_compliance_layer(self):
        """agent / tools 都不得自己直接结束。"""
        from app.agent.kernel import graph

        edges = graph.build_kernel_graph().get_graph().edges
        for node in ("agent", "tools"):
            targets = {e[1] for e in edges if e[0] == node}
            assert "__end__" not in targets, (
                f"{node} 能直接结束 ⇒ 它能绕过合规层: {targets}"
            )


# ============================================================
# ④ 兜底正文**不许**把"算不出来"说成"没有"
# ============================================================


class TestFallbackWording:
    def test_fallback_text_is_not_empty_and_says_what_happened(self):
        """兜底文案必须是一句**人话**（用户看得懂发生了什么）。"""
        from app.agent.kernel.graph import NO_RESULT_TEXT

        assert NO_RESULT_TEXT.strip(), "兜底文案是空的"
        assert len(NO_RESULT_TEXT) > 10, "兜底文案太短, 用户看不懂发生了什么"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
