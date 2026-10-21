"""
守卫: 分层融合的"补充要点合并" (方案 D5)。

================================================================
守的是什么
================================================================
    方案 D5 要求 `answer_fusion` 做**分层**融合:
      · 单 agent 产出 → 与改造前**逐字相同**(零 LLM、零延迟)
      · ≥2 个 agent 产出 → 主答案按 fusion_priority 零 LLM 选中,
        其余产出作为"补充要点" → **一次小 LLM 合并**(temperature=0.1)
      · LLM 不可用/失败 → **降级为结构化拼接**并标注降级

    ⭐ 为什么这条能力是**回环的前提**而不是锦上添花:
      回环(方案 D1)的第二跳由另一个 agent 产出答案, 而 fusion 只取
      fusion_priority 里最靠前的那一条 —— 于是**第二跳的贡献会被整个丢掉**,
      这一跳白跑(还多花一次 LLM)。
      实测: 黄金集的 claim 类用例第 1 跳走 business、第 2 跳走 claim,
      于是最终答案永远是第 1 跳那条 —— 第二跳的答案从未出现在用户面前。
      "补充要点"就是让第二跳的贡献**进得来**。

    ⭐ 合并里最危险的一环: **合规声明会被 LLM 改掉**。
      合并是改写 —— 它不知道哪几段是"合规声明/工单时效/转人工提示",
      只会当成普通正文重写。症状极具误导性: safety_checks 里
      disclaimer_added 仍然是 True, 但最终答案里一个合规关键词都没有。
      处置: 提示段在合并**前**原样摘出、合并**后**逐字贴回。
"""

from __future__ import annotations

import pytest
from app.agents.fusion import (
    DEGRADATION_MERGE_FAILED,
    MERGE_TEMPERATURE,
    AnswerFusionAgent,
    merge_answers,
    output_key_label,
    split_notices,
    structured_merge,
    supplementary_items,
)


def _state(outputs: dict, intent: str = "business", **extra) -> dict:
    st = {
        "messages": [],
        "intent": intent,
        "agent_outputs": dict(outputs),
        "safety_checks": {},
        "degradations": [],
        "dispatch_log": [],
    }
    st.update(extra)
    return st


@pytest.fixture
def fake_llm(monkeypatch):
    """把合并用的 LLM 换成可控替身。

    ⚠️ 返回**两个独立通道**: `calls` (调用记录) 与 `set_reply` (设置回复)。
       把两者塞进同一个列表会让"第 0 条"既可能是预设回复、也可能是调用记录,
       断言会指向错误的对象 —— 而症状只是"数量不对", 很难一眼看出真因。
    """
    import app.utils.llm as llm_mod

    class _Resp:
        def __init__(self, content):
            self.content = content

    class _FakeModel:
        def __init__(self, temperature=None, **kwargs):
            self.temperature = temperature

    calls: list[dict] = []
    reply = {"text": ""}

    def _fake_chat_invoke(model, messages, *, node="", **kwargs):
        calls.append({"messages": messages, "node": node, "model": model})
        return _Resp(reply["text"])

    monkeypatch.setattr(llm_mod, "chat_invoke", _fake_chat_invoke)
    monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: _FakeModel(**k))

    class _Handle:
        pass

    handle = _Handle()
    handle.calls = calls
    handle.set_reply = lambda text: reply.__setitem__("text", text)
    return handle


# ============================================================
# ① 单 agent 产出: 逐字不变
# ============================================================

class TestSingleAgentIsVerbatim:
    def test_single_output_is_unchanged(self, fake_llm):
        """⭐ 单 agent 产出时**不调 LLM、不改一个字符**。"""
        answer = "限流阈值默认 1000 QPS[1]。"
        out = AnswerFusionAgent()(_state({"knowledge": answer}))

        assert out["agent_outputs"]["final"] == answer
        assert not fake_llm.calls, "单 agent 产出时不该调用 LLM"

    def test_single_output_with_notice_keeps_notice(self, fake_llm):
        """已带声明的答案原样保留。"""
        from app.domain.loader import get_profile

        disclaimer = get_profile().safety.disclaimer
        answer = f"限流阈值默认 1000 QPS[1]。{disclaimer}"
        out = AnswerFusionAgent()(_state({"knowledge": answer}))

        assert out["agent_outputs"]["final"] == answer
        assert not fake_llm.calls


# ============================================================
# ② ≥2 个 agent 产出: 一次小 LLM 合并
# ============================================================

class TestMergeWithMultipleAgents:
    def test_merge_calls_llm_exactly_once(self, fake_llm):
        fake_llm.set_reply("合并后的答案")
        out = AnswerFusionAgent()(_state({
            "business": "主答案内容[1]。",
            "knowledge": "补充答案内容[2]。",
        }))

        assert len(fake_llm.calls) == 1, f"合并应只调一次 LLM, 实际 {len(fake_llm.calls)} 次"
        assert fake_llm.calls[0]["node"] == "answer_fusion"
        assert out["agent_outputs"]["final"] == "合并后的答案"

    def test_merge_uses_low_temperature(self, fake_llm):
        """⭐ 合并是"整理"不是"创作" → 低温度 (方案 D5 指定 0.1)。"""
        fake_llm.set_reply("合并后的答案")
        AnswerFusionAgent()(_state({
            "business": "主答案内容[1]。",
            "knowledge": "补充答案内容[2]。",
        }))

        assert MERGE_TEMPERATURE == 0.1
        assert fake_llm.calls[0]["model"].temperature == 0.1

    def test_primary_is_chosen_by_fusion_priority(self, fake_llm):
        """⭐ 主答案按 fusion_priority 零 LLM 选中 (business > knowledge)。"""
        fake_llm.set_reply("合并后的答案")
        AnswerFusionAgent()(_state({
            "knowledge": "知识管家的答案[2]。",
            "business": "业务专家的答案[1]。",
        }))

        prompt = "\n".join(
            str(getattr(m, "content", m)) for m in fake_llm.calls[0]["messages"]
        )
        assert "业务专家的答案" in prompt, "主答案必须是 fusion_priority 里最靠前的那条"
        assert "知识管家的答案" in prompt, "其余产出必须作为补充要点进合并"

    def test_supplementary_order_follows_fusion_priority(self):
        items = supplementary_items(
            {"claim": "C", "business": "B", "knowledge": "K"}, "business"
        )
        assert [k for k, _ in items] == ["knowledge", "claim"], (
            f"补充要点顺序必须确定 (按 fusion_priority), 实际 {[k for k, _ in items]}"
        )


# ============================================================
# ③ 合并失败: 降级为结构化拼接 + 标注降级
# ============================================================

class TestMergeFailureDegrades:
    def test_llm_failure_falls_back_to_structured(self, monkeypatch):
        import app.utils.llm as llm_mod

        def _boom(*a, **k):
            raise RuntimeError("LLM 不可用")

        monkeypatch.setattr(llm_mod, "chat_invoke", _boom)
        monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: object())

        out = AnswerFusionAgent()(_state({
            "business": "主答案内容[1]。",
            "knowledge": "补充答案内容[2]。",
        }))
        final = out["agent_outputs"]["final"]

        assert "主答案内容" in final, "降级不许丢主答案"
        assert "补充答案内容" in final, "降级不许丢补充要点"

    def test_failure_is_marked_as_degradation(self, monkeypatch):
        """⭐ 降级必须**可见** —— 否则用户以为拿到的是正常合并结果。"""
        import app.utils.llm as llm_mod

        def _boom(*a, **k):
            raise RuntimeError("LLM 不可用")

        monkeypatch.setattr(llm_mod, "chat_invoke", _boom)
        monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: object())

        out = AnswerFusionAgent()(_state({
            "business": "主答案内容[1]。",
            "knowledge": "补充答案内容[2]。",
        }))
        degradations = out.get("degradations") or []
        reasons = [d.get("reason") for d in degradations]
        assert DEGRADATION_MERGE_FAILED in reasons, (
            f"合并失败没有标注降级: {degradations}"
        )

    def test_degradation_does_not_drop_existing_records(self, monkeypatch):
        """⚠️ 降级记录必须**回传完整列表** —— 只回传增量会把上游的清空。"""
        import app.utils.llm as llm_mod

        def _boom(*a, **k):
            raise RuntimeError("LLM 不可用")

        monkeypatch.setattr(llm_mod, "chat_invoke", _boom)
        monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: object())

        out = AnswerFusionAgent()(_state(
            {
                "business": "主答案内容[1]。",
                "knowledge": "补充答案内容[2]。",
            },
            degradations=[{"stage": "retrieval", "reason": "no_evidence"}],
        ))
        stages = [d.get("stage") for d in (out.get("degradations") or [])]
        assert "retrieval" in stages, (
            f"上游写的降级记录被清空了: {out.get('degradations')}"
        )


# ============================================================
# ④ ⭐ 合规声明必须逐字保留 (最危险的一环)
# ============================================================

class TestNoticesSurviveMerge:
    def test_split_notices_extracts_and_restores(self):
        from app.domain.loader import get_profile

        disclaimer = get_profile().safety.disclaimer
        body, notices = split_notices(f"正文内容[1]。{disclaimer}", "business")

        assert body.strip() == "正文内容[1]。", f"正文拆错: {body!r}"
        assert disclaimer in notices

    def test_merged_answer_still_carries_disclaimer(self, fake_llm):
        """⭐⭐ LLM 把正文改写了, 合规声明必须**原样**还在。

        症状 (没有这条守卫时的真实表现):
          safety_checks.disclaimer_added == True (标志说加了),
          而最终答案里一个合规关键词都没有 (文本上没了)。
        """
        from app.domain.loader import get_profile

        disclaimer = get_profile().safety.disclaimer
        # ⭐ 模拟"LLM 顺手把声明改掉了"这个最坏情况
        fake_llm.set_reply("合并后的答案，完全没有声明。")
        out = AnswerFusionAgent()(_state({
            "business": f"主答案内容[1]。{disclaimer}",
            "knowledge": "补充答案内容[2]。",
        }))
        final = out["agent_outputs"]["final"]

        assert disclaimer in final, (
            "合并之后合规声明丢了 —— 这是'安全层加了声明'在文本上消失"
        )

    def test_ticket_notice_survives_merge(self, fake_llm):
        from app.domain.loader import get_profile

        notice = get_profile().safety.ticket_timeline_notice
        fake_llm.set_reply("合并后的答案。")
        out = AnswerFusionAgent()(_state(
            {
                "business": f"工单说明{notice}",
                "knowledge": "补充内容[2]。",
            },
            intent="claim",
        ))
        assert notice in out["agent_outputs"]["final"]


# ============================================================
# ⑤ 纯函数层
# ============================================================

class TestPureFunctions:
    def test_structured_merge_keeps_everything(self):
        out = structured_merge("主答案[1]。", [("knowledge", "补充[2]。")])
        assert "主答案[1]。" in out
        assert "补充[2]。" in out

    def test_merge_answers_returns_degraded_flag(self, monkeypatch):
        import app.utils.llm as llm_mod

        class _Resp:
            content = "合并结果"

        monkeypatch.setattr(llm_mod, "chat_invoke", lambda *a, **k: _Resp())
        monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: object())

        text, degraded = merge_answers("主答案", [("knowledge", "补充")])
        assert text == "合并结果"
        assert degraded is False

    def test_output_key_label_comes_from_profile(self):
        from app.domain.loader import get_profile

        p = get_profile()
        expected = next(
            s.role.agent_label or s.role.name for s in p.intents if s.id == "knowledge"
        )
        assert output_key_label("knowledge") == expected
