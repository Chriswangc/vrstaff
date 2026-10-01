"""
================================================================
测试: intent+entity 合并为一次 LLM 调用 (性能深度包 TDD)
================================================================
背景:
  intent 与 entity 是两次独立的结构化 LLM 调用, 输入完全相同 (最后一条
  HumanMessage), 输出互不依赖 → 可合并为一次调用, 省 1-2s TTFT。

设计约束:
  1. **拓扑不变**: intent_recognition / entity_extraction 两个节点都保留,
     SSE 步骤、前端展示、baseline fixture 全部不受影响
  2. intent 节点的结构化调用同时产出 {intent, confidence, entities};
     成功时以 entities_from_intent=True 标记, 并把**原始形态** {type, value}
     实体写进 state
  3. entity 节点: entities_from_intent=True 时**零 LLM 调用**, 但归一化+
     链接照常 (下游消费的是链接后的实体), 并复位标记
  4. 合并调用失败/未置标记时, entity 节点回退自身 LLM 路径
  5. 判定层 (JUDGMENT_*) 开关关闭时行为与现在一致 — 默认关闭, 本文件
     不触碰判定路径
================================================================
"""

import os
import sys
from unittest.mock import MagicMock

from langchain_core.messages import HumanMessage

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _state(msg="VPN 连不上怎么办", **extra):
    return {"messages": [HumanMessage(content=msg)], **extra}


def _intent_agent_with_mock(monkeypatch, result):
    """mock get_llm().with_structured_output → 固定返回 result; 返回调用计数器"""
    import app.agents.intent as intent_mod

    calls = {"n": 0}

    def _fake_get_llm(**kwargs):
        calls["n"] += 1
        structured = MagicMock()
        structured.with_structured_output.return_value = MagicMock(invoke=MagicMock(return_value=result))
        return structured

    monkeypatch.setattr(intent_mod, "get_llm", _fake_get_llm)
    return calls


def test_intent_node_returns_entities_in_one_call(monkeypatch):
    """合并 schema: intent 节点一次结构化调用同时产出 intent + 原始实体"""
    from app.agents.intent import IntentRecognitionAgent, IntentResult

    merged = IntentResult(intent="troubleshoot", confidence=0.9,
                          entities=[{"type": "system", "value": "支付网关"}])

    calls = _intent_agent_with_mock(monkeypatch, merged)
    out = IntentRecognitionAgent()(_state())

    assert out["intent"] == "troubleshoot"
    assert out.get("entities") == [{"type": "system", "value": "支付网关"}], (
        f"intent 节点必须顺带产出原始实体 (合并调用), 实际: {out!r}"
    )
    assert out.get("entities_from_intent") is True
    assert calls["n"] == 1, f"合并后只应 1 次 LLM 调用, 实际 {calls['n']} 次"


def test_intent_node_zero_entities_still_marks_merged(monkeypatch):
    """合并调用成功但没抽到实体 → 也要标记 (entity 节点据此跳过, 不白烧一次 LLM)"""
    from app.agents.intent import IntentRecognitionAgent, IntentResult

    merged = IntentResult(intent="general", confidence=0.95, entities=[])
    _intent_agent_with_mock(monkeypatch, merged)
    out = IntentRecognitionAgent()(_state("你好"))

    assert out.get("entities") == []
    assert out.get("entities_from_intent") is True


def test_entity_node_skips_llm_but_still_links(monkeypatch):
    """entities_from_intent=True → 零 LLM 调用, 但归一化+链接照常 + 复位标记"""
    import app.agents.entity as entity_mod
    from app.agents.entity import EntityExtractionAgent

    calls = {"n": 0}

    def _no_llm(**kwargs):
        calls["n"] += 1
        raise AssertionError("透传路径不应调用 get_llm")

    monkeypatch.setattr(entity_mod, "get_llm", _no_llm)
    linked_fake = [{"type": "system", "value": "支付网关",
                    "canonical": "支付网关", "linked": True, "score": 0.99}]
    seen = {}
    monkeypatch.setattr(entity_mod, "link_entities_batch",
                        lambda raw, threshold=0.85: seen.update(raw=raw) or linked_fake)

    out = EntityExtractionAgent()(_state(
        entities=[{"type": "system", "value": "支付网关"}],
        entities_from_intent=True,
    ))

    assert calls["n"] == 0, "合并路径必须跳过 LLM 抽取"
    assert seen["raw"] == [{"type": "system", "value": "支付网关"}], "原始实体应进入链接"
    assert out["entities"] == linked_fake, "下游拿到的是链接后的实体"
    assert out.get("entities_from_intent") is False, "标记必须复位"


def test_entity_node_falls_back_to_own_llm_when_not_merged(monkeypatch):
    """无合并标记 → entity 节点走自身 LLM 路径 (合并失败的兜底不得丢)"""
    import app.agents.entity as entity_mod
    from app.agents.entity import EntityExtractionAgent, ExtractedEntities

    calls = {"n": 0}

    def _fake_get_llm(**kwargs):
        calls["n"] += 1
        structured = MagicMock()
        structured.with_structured_output.return_value = MagicMock(
            invoke=MagicMock(return_value=ExtractedEntities(
                entities=[{"type": "error_code", "value": "ERR-5001"}]))
        )
        return structured

    monkeypatch.setattr(entity_mod, "get_llm", _fake_get_llm)
    monkeypatch.setattr(entity_mod, "link_entities_batch", lambda raw, threshold=0.85: raw)

    out = EntityExtractionAgent()(_state(entities=[], entities_from_intent=False))

    assert calls["n"] == 1, "兜底路径必须自己调 LLM"
    assert out["entities"] == [{"type": "error_code", "value": "ERR-5001"}]
    assert out.get("entities_from_intent") is False


def test_intent_structured_failure_leaves_no_merged_marker(monkeypatch):
    """合并调用失败 (None) → 不得设置 entities_from_intent (entity 节点才会兜底)"""
    import app.agents.intent as intent_mod
    from app.agents.intent import IntentRecognitionAgent

    calls = {"n": 0}

    def _fake_get_llm(**kwargs):
        """第一次: with_structured_output 返回 None (模型没发 tool_call);
        第二次 (json.loads 降级): 返回非 JSON 正文 → 解析失败 → general 兜底"""
        calls["n"] += 1
        llm = MagicMock()
        structured = MagicMock()
        structured.invoke = MagicMock(return_value=None)
        llm.with_structured_output = MagicMock(return_value=structured)
        llm.invoke = MagicMock(return_value=MagicMock(content="这不是 JSON"))
        return llm

    monkeypatch.setattr(intent_mod, "get_llm", _fake_get_llm)

    out = IntentRecognitionAgent()(_state())

    assert out.get("entities_from_intent") is not True, (
        f"合并失败时不得标记 (否则 entity 节点会跳过抽取): {out!r}"
    )
    assert out["intent"] == "general"
