"""
================================================================
守卫: 派单上下文必须**真的看得见**（trace span meta）
================================================================

背景 (2026-10-23 批次 7-I · D-4 的可观测那一半):

  审计 D-4 指出"intent 与 supervisor 决策不一致时**无人观测**"。
  本批把 intent/entities 补进了派单记录(sidecar), 但 ⭐ **sidecar 只存在于
  图状态里** —— 没有任何 API 暴露它 ⇒ 那只是"**可计算**", 不是"**看得见**"。

  "可计算"与"看得见"是两回事:
    · 可计算 = 代码里有个函数能算出"这次派单与 intent 不一致"
    · 看得见 = 人在 trace / 大盘 / 日志里**不用跑代码**就能看到

  ⇒ 所以派单摘要必须落进 **span meta**（`/api/traces` 的 span 明细能读到,
    前端的 trace 视图也能显示）。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 去掉 _dispatch_meta 里的 mismatch 判定 → test_dispatch_meta_flags_mismatch 变红
  · 不把派单 meta 并进 span meta → test_span_meta_contains_dispatch_context 变红
  · 把"没有派单"写成全 0 → test_span_meta_is_none_when_nothing_to_report 变红
"""

from app.observability.tracer import _dispatch_meta, _span_meta


def _outputs(entry: dict) -> dict:
    """造一个"节点返回值"形状的载荷(sidecar 在 dispatch_log 里)。"""
    return {"dispatch_log": [entry]}


def test_dispatch_meta_exposes_intent_and_decision():
    """派单摘要必须带 intent / 决策 / intent_node —— 三者缺一就没法比对。"""
    meta = _dispatch_meta(
        _outputs(
            {
                "type": "dispatch",
                "decision": "business_agent",
                "intent": "business",
                "intent_node": "business_agent",
                "entities": [{"type": "ticket_id", "value": "TKT-001"}],
                "source": "llm",
            }
        )
    )

    assert meta is not None, "派单摘要没被提取出来"
    assert meta["dispatch_decision"] == "business_agent"
    assert meta["dispatch_intent"] == "business"
    assert meta["dispatch_intent_node"] == "business_agent"
    assert meta["dispatch_entity_count"] == 1


def test_dispatch_meta_flags_mismatch():
    """决策与 intent 不一致时, 必须**标出来** —— 这就是 D-4 要的可观测出口。"""
    meta = _dispatch_meta(
        _outputs(
            {
                "type": "dispatch",
                "decision": "knowledge_agent",
                "intent": "business",
                "intent_node": "business_agent",
                "entities": [],
                "source": "llm",
            }
        )
    )

    assert meta is not None
    assert meta["dispatch_mismatch"] is True, (
        "intent 与决策不一致时没有标出来 —— 那正是 D-4 说的'无人观测'"
    )


def test_dispatch_meta_does_not_flag_consistent_or_direct():
    """一致 / 直接作答 ⇒ 不算分歧(否则告警会被噪声淹没)。"""
    consistent = _dispatch_meta(
        _outputs(
            {
                "type": "dispatch",
                "decision": "business_agent",
                "intent": "business",
                "intent_node": "business_agent",
                "entities": [],
            }
        )
    )
    direct = _dispatch_meta(
        _outputs(
            {
                "type": "dispatch",
                "decision": "direct",
                "intent": "business",
                "intent_node": "business_agent",
                "entities": [],
            }
        )
    )

    assert consistent is not None and consistent["dispatch_mismatch"] is False
    assert direct is not None and direct["dispatch_mismatch"] is False


def test_dispatch_meta_takes_the_last_dispatch_entry():
    """节点返回的是**完整**侧车 ⇒ 要取最后一跳的派单, 不是第一跳。"""
    meta = _dispatch_meta(
        {
            "dispatch_log": [
                {
                    "type": "dispatch",
                    "decision": "knowledge_agent",
                    "intent": "business",
                    "intent_node": "business_agent",
                    "entities": [],
                },
                {
                    "type": "produce",
                    "node": "knowledge_agent",
                    "output_key": "knowledge",
                    "hop": 1,
                },
                {
                    "type": "dispatch",
                    "decision": "claim_agent",
                    "intent": "business",
                    "intent_node": "business_agent",
                    "entities": [],
                },
            ]
        }
    )

    assert meta is not None
    assert meta["dispatch_decision"] == "claim_agent", "取的不是最后一跳的派单"


def test_span_meta_contains_dispatch_context():
    """⭐ 派单摘要必须**并进 span meta** —— 不并 = 仍然看不见。"""
    meta = _span_meta(
        _outputs(
            {
                "type": "dispatch",
                "decision": "knowledge_agent",
                "intent": "business",
                "intent_node": "business_agent",
                "entities": [],
            }
        )
    )

    assert meta is not None
    assert "dispatch_mismatch" in meta, f"span meta 里没有派单摘要: {meta}"
    assert meta["dispatch_mismatch"] is True


def test_span_meta_is_none_when_nothing_to_report():
    """没有引用信息、也没有派单 ⇒ 整体 None —— 不是"全 0"。

    ⚠️ 与 `_citation_meta` 的语义一致: "没有"与"是 0"必须能区分,
      否则聚合时会把没有信息的 span 当成 0 计入分母。
    """
    assert _span_meta({}) is None
    assert _span_meta({"agent_outputs": {}}) is None
    assert _span_meta({"dispatch_log": []}) is None
