"""
================================================================
守卫/测试: L3 本体语义增强 `app/knowledge/ontology_link.py` + 接线（S3）
================================================================
覆盖:
  · `build_links` 对出厂契约：对象/属性/动作/约束/对齐命中与证据编号；
  · 对齐警示只经 `alignment.warning_text`（不得把未复核映射说成等价）；
  · 纯函数：不给它包字面量也能用一张临时契约解析（换垂类不改代码）；
  · 契约不可用 ⇒ `resolve_question_links` 返回带 `error` 的可见降级；
  · `search_documents`：扩展词**只进 BM25**（向量仍用原问题），`ontology`
    随结果返回；`ontology_links=False` 不解析；
  · `format_entries` 追加规则证据 / 对齐警示 / 证据编号块（形状不符不炸答案）；
  · `relation_hints` 与 `graph_query` 的 `schema_info` 含设备拓扑提示，
    `validate_cypher` 接受 `[:FEEDS*1..2]`；
  · `links_from_dict` / `evidence_for_mechanisms` 给上层出口校验用的提取。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

REPO_ROOT = BACKEND_ROOT.parent
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"
CONTRACT_PATH = PACK_DIR / "ontology.yaml"


def _contract():
    from app.ontology.contract import parse_contract_yaml

    return parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))


def _links(question: str):
    from app.knowledge.ontology_link import build_links

    return build_links(_contract(), question)


# ============================================================
# 1. 问题 → 本体语义
# ============================================================


def test_temperature_question_hits_constraint_alignment_and_evidence() -> None:
    links = _links("EQ-0001 当前温度 191.85℃，是否超过停机阈值？")
    cids = {c.id for c in links.constraints}
    assert "over_temp_shutdown" in cids
    assert "EQ-SOP-001 §1.2" in links.evidence
    assert "temp_high" in links.mechanism_refs

    attr_mentions = {m.id for m in links.mentions if m.kind == "attribute"}
    assert "equipment.temperature_c" in attr_mentions

    by_id = {a.id: a for a in links.alignments}
    assert "temp_unit_scada_to_ops" in by_id
    hint = by_id["temp_unit_scada_to_ops"]
    assert hint.is_equivalent is False
    assert hint.unverified is True
    assert hint.review == "pending"
    assert "不是已批准的等价映射" in hint.warning
    assert "人工复核" in hint.warning

    assert 0 < len(links.expansion_terms) <= 12
    assert sum(len(t) for t in links.expansion_terms) <= 240
    assert links.empty is False


def test_alarm_question_hits_alarm_object() -> None:
    links = _links("最近有哪些活跃报警需要处置？")
    obj_ids = {m.id for m in links.mentions if m.kind == "object"}
    assert "alarm" in obj_ids


def test_work_order_question_hits_action_and_work_order() -> None:
    links = _links("停机检修工单需要哪些审批步骤？")
    action_ids = {m.id for m in links.mentions if m.kind == "action"}
    obj_ids = {m.id for m in links.mentions if m.kind == "object"}
    assert "shutdown_for_maintenance" in action_ids
    assert "work_order" in obj_ids
    assert "EQ-SOP-001 §1.2" in links.evidence


def test_decommissioned_question_hits_forbid_constraint() -> None:
    links = _links("EQ-0007 已报废，还能下发升负荷或停机检修指令吗？")
    cids = {c.id for c in links.constraints}
    assert "decommissioned_no_operation" in cids
    assert "EQ-SAFE-005 §1.1" in links.evidence


def test_entity_prefix_question_hits_key_conflict_alignment() -> None:
    links = _links("工单里的设备编号 M-1001 对应台账哪台设备？可以直接当作等价吗？")
    by_id = {a.id: a for a in links.alignments}
    assert "device_key_eam_vs_wo" in by_id
    hint = by_id["device_key_eam_vs_wo"]
    assert hint.is_equivalent is False
    assert hint.warning, "冲突对齐必须给出警示语"
    assert "M-*" in hint.condition or "M-*" in hint.warning or "人工复核" in hint.warning


def test_unrelated_question_yields_empty_links() -> None:
    links = _links("今天天气怎么样？")
    assert links.empty is True
    assert links.constraints == ()
    assert links.alignments == ()
    assert links.evidence == ()
    assert links.render() == ""


def test_build_links_empty_question_or_none_contract() -> None:
    from app.knowledge.ontology_link import build_links

    assert build_links(_contract(), "").empty is True
    assert build_links(None, "温度超过阈值").empty is True


def test_build_links_is_pack_literal_free_with_a_synthetic_contract() -> None:
    """⭐ 纯函数：只用一张合成契约也能工作 ⇒ 没有把包内字面量写死在产品代码里。"""
    from app.knowledge.ontology_link import build_links
    from app.ontology.contract import parse_contract_yaml

    synthetic = """
version: 1
objects:
  - id: pump
    label: 冷却泵
    identity: [asset_no]
    states_ref: pump
    attributes:
      - id: asset_no
        type: text
        source: pump_ops.asset_no
        description: 泵编号（形如 P-1）
      - id: temp
        type: float
        source: pump_ops.temp
        description: 温度（℃）
relations: []
constraints:
  - id: pump_hot
    scope: pump
    when: "temp > 100"
    effect:
      forbid_actions: [start]
      require_actions: []
    severity: stop
    message: 泵温过高必须停机
    evidence: "PUMP-SOP §1"
actions:
  - id: start
    label: 启动
    scope: pump
    params_schema:
      type: object
      properties:
        asset_no:
          type: string
      required: [asset_no]
    preconditions: []
    effects: {pump.state: running}
    risk: WRITE
    approval: auto
    tool: "pump_ops:start"
    interlock_refs: []
states:
  pump:
    initial: stopped
    states: [stopped, running]
    transitions:
      - from: stopped
        to: running
        via: [start]
alignments: []
interlocks: []
"""
    contract = parse_contract_yaml(synthetic)
    links = build_links(contract, "冷却泵温度太高了怎么办？")
    assert any(m.id == "pump" for m in links.mentions)
    assert "pump_hot" in {c.id for c in links.constraints}
    assert "PUMP-SOP §1" in links.evidence
    # 真实包的证据编号不应出现在合成契约的结果里
    assert all(not ev.startswith("EQ-") for ev in links.evidence)


# ============================================================
# 2. 解析入口 + 可见降级
# ============================================================


def test_resolve_question_links_uses_active_pack_contract() -> None:
    from app.knowledge.ontology_link import resolve_question_links

    links = resolve_question_links("EQ-0001 当前温度超过 180℃ 怎么办？")
    assert links.error == ""
    assert "over_temp_shutdown" in {c.id for c in links.constraints}
    assert "EQ-SOP-001 §1.2" in links.evidence


def test_resolve_question_links_visible_error_when_contract_unavailable(monkeypatch) -> None:
    from app.knowledge import ontology_link
    from app.ontology import service

    def _boom():
        raise RuntimeError("contract service down")

    monkeypatch.setattr(service, "get_contract_service", _boom)
    links = ontology_link.resolve_question_links("温度超过阈值")
    assert links.empty is True
    assert "RuntimeError" in links.error
    assert "contract service down" in links.error
    assert "不可用" in links.render()


# ============================================================
# 3. search_documents 接线：扩展词只进 BM25
# ============================================================


def test_search_uses_expansion_terms_only_for_bm25(monkeypatch) -> None:
    from app.agent.kernel import knowledge as k
    from app.knowledge import ontology_link

    captured: dict[str, str] = {}

    def fake_links(question: str):
        captured["resolve_input"] = question
        return ontology_link.OntologyLinks(
            evidence=("EQ-SOP-001 §1.2",),
            expansion_terms=("停机阈值", "温度"),
        )

    def fake_vector(question: str, permitted_set):
        captured["vector_query"] = question
        return [], False

    def fake_bm25(query: str, permitted_set):
        captured["bm25_query"] = query
        return [], False

    monkeypatch.setattr(ontology_link, "resolve_question_links", fake_links)
    monkeypatch.setattr(k, "_recall_vector", fake_vector)
    monkeypatch.setattr(k, "_recall_bm25", fake_bm25)

    result = k.search_documents("EQ-0001 当前温度多少", permitted_doc_ids=None)
    assert captured["resolve_input"] == "EQ-0001 当前温度多少"
    assert captured["vector_query"] == "EQ-0001 当前温度多少", "向量路不得被人工扩展词污染"
    assert captured["bm25_query"].startswith("EQ-0001 当前温度多少 ")
    assert "停机阈值" in captured["bm25_query"] and "温度" in captured["bm25_query"]
    assert result.ontology["evidence"] == ["EQ-SOP-001 §1.2"]
    assert result.ontology["expansion_terms"] == ["停机阈值", "温度"]


def test_search_can_disable_ontology_links(monkeypatch) -> None:
    from app.agent.kernel import knowledge as k
    from app.knowledge import ontology_link

    def fail_if_called(question: str):
        raise AssertionError("ontology_links=False 时不应解析本体语义")

    captured: dict[str, str] = {}

    def fake_vector(question: str, permitted_set):
        captured["vector_query"] = question
        return [], False

    def fake_bm25(query: str, permitted_set):
        captured["bm25_query"] = query
        return [], False

    monkeypatch.setattr(ontology_link, "resolve_question_links", fail_if_called)
    monkeypatch.setattr(k, "_recall_vector", fake_vector)
    monkeypatch.setattr(k, "_recall_bm25", fake_bm25)

    result = k.search_documents("EQ-0001 当前温度多少", permitted_doc_ids=None, ontology_links=False)
    assert captured["bm25_query"] == "EQ-0001 当前温度多少"
    assert captured["vector_query"] == "EQ-0001 当前温度多少"
    assert result.ontology == {}


def test_search_ontology_links_survive_bm25_and_vector_failure(monkeypatch) -> None:
    from app.agent.kernel import knowledge as k
    from app.knowledge import ontology_link

    monkeypatch.setattr(
        ontology_link,
        "resolve_question_links",
        lambda q: ontology_link.OntologyLinks(
            evidence=("EQ-SOP-001 §1.2",), error="契约不可用（测试）"
        ),
    )
    monkeypatch.setattr(k, "_recall_vector", lambda q, p: ([], True))
    monkeypatch.setattr(k, "_recall_bm25", lambda q, p: ([], True))

    result = k.search_documents("EQ-0001 温度", permitted_doc_ids=None)
    assert set(result.failed_paths) == {"vector", "bm25"}
    assert result.ontology.get("error") == "契约不可用（测试）"
    text = k.format_entries(result)
    assert "不可用 ≠ 未命中" in text


# ============================================================
# 4. format_entries 渲染本体块
# ============================================================


def _one_entry_result(ontology: dict) -> object:
    from app.agent.kernel import knowledge as k

    return k.SearchResult(
        entries=[
            k.SearchEntry(
                index=1,
                source_id="pkg_demo_doc1_chunk_0",
                title="设备运维规程",
                content="温度超过 180℃ 必须停机检修。",
                doc_id="pkg_demo_doc1",
            )
        ],
        ontology=ontology,
    )


def test_format_entries_appends_rules_and_alignment_warning() -> None:
    from app.agent.kernel import knowledge as k

    links = _links("EQ-0001 当前温度 191.85℃，是否超过停机阈值？")
    text = k.format_entries(_one_entry_result(links.to_dict()))
    assert "[1] (设备运维规程)" in text
    assert "[本体语义 · 规则证据]" in text
    assert "over_temp_shutdown" in text
    assert "EQ-SOP-001 §1.2" in text
    assert "temp_unit_scada_to_ops" in text
    assert "不是已批准的等价映射" in text
    assert "[证据编号]" in text
    # 正文仍在最前面（不因附加块改号）
    assert text.index("[1] (设备运维规程)") < text.index("[本体语义")


def test_format_entries_shows_visible_ontology_error() -> None:
    from app.agent.kernel import knowledge as k

    result = _one_entry_result({"error": "ContractError: 文件不存在"})
    assert result.ontology == {"error": "ContractError: 文件不存在"}
    # ⚠️ dict 只有 error 也必须渲染出来
    from app.knowledge.ontology_link import OntologyLinks

    links = OntologyLinks(error="ContractError: 文件不存在")
    text = k.format_entries(_one_entry_result(links.to_dict()))
    assert "[本体语义] 不可用: ContractError: 文件不存在" in text


def test_format_entries_tolerates_malformed_ontology_payload() -> None:
    from app.agent.kernel import knowledge as k

    result = _one_entry_result({"constraints": [{"unexpected": 1}]})
    text = k.format_entries(result)
    assert "[1] (设备运维规程)" in text, "本体块形状异常不得影响正文"
    assert "[本体语义" not in text


def test_format_entries_without_ontology_unchanged() -> None:
    from app.agent.kernel import knowledge as k

    text = k.format_entries(_one_entry_result({}))
    assert "[1] (设备运维规程)" in text
    assert "[本体语义" not in text


# ============================================================
# 5. 关系语义 / graph_query / validate_cypher
# ============================================================


def test_relation_hints_include_topology_traversal() -> None:
    from app.knowledge.ontology_link import relation_hints

    hints = relation_hints(
        _contract(),
        {"equipment": "Equipment", "fault_mode": "FaultMode", "procedure": "Procedure", "alarm_code": "AlarmCode"},
    )
    assert len(hints) == 8
    feeds = next(h for h in hints if h.startswith("- feeds"))
    assert "(:Equipment)-[:FEEDS]->(:Equipment)" in feeds
    assert "[*1..2]" in feeds, "同类型关系必须给出变长遍历提示（设备上下游拓扑）"
    assert any(h.startswith("- monitors") for h in hints)


def test_active_relation_hints_error_when_contract_unavailable(monkeypatch) -> None:
    from app.knowledge.ontology_link import active_relation_hints
    from app.ontology import service

    monkeypatch.setattr(service, "get_contract_service", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    lines, err = active_relation_hints({})
    assert lines == []
    assert "RuntimeError" in err


def test_graph_tool_schema_info_contains_relation_semantics() -> None:
    from app.agent.kernel.graph_tool import schema_info
    from app.packs.loader import assert_valid_pack, load_pack

    pack = assert_valid_pack(load_pack(PACK_DIR))
    text = schema_info(pack)
    assert "节点标签:" in text
    assert "本体关系语义" in text
    assert "- feeds（物料/能量流向）" in text
    assert "(:Equipment)-[:FEEDS*1..2]->(:Equipment)" in text
    assert "不可用" not in text


def test_graph_tool_schema_info_shows_unavailable_hint(monkeypatch) -> None:
    from app.agent.kernel.graph_tool import schema_info
    from app.knowledge import ontology_link
    from app.packs.loader import assert_valid_pack, load_pack

    monkeypatch.setattr(ontology_link, "active_relation_hints", lambda entity_types=None: ([], "boom"))
    pack = assert_valid_pack(load_pack(PACK_DIR))
    text = schema_info(pack)
    assert "本体关系语义: 不可用（boom）" in text


def test_validate_cypher_allows_variable_length_feeds() -> None:
    from app.knowledge.kg.schema import load_kg_schema
    from app.knowledge.retrieval.text2cypher import validate_cypher
    from app.packs.loader import assert_valid_pack, load_pack

    pack = assert_valid_pack(load_pack(PACK_DIR))
    schema = load_kg_schema(pack)
    allowed_labels = list(schema["node_labels"].keys())
    allowed_relations = list(schema["relations"])
    ok, err = validate_cypher(
        "MATCH (a:Equipment)-[:FEEDS*1..2]->(b:Equipment) RETURN a,b LIMIT 10",
        allowed_labels,
        allowed_relations,
    )
    assert ok is True, err
    bad, err2 = validate_cypher(
        "MATCH (a:Equipment)-[:NOT_ALLOWED]->(b:Equipment) RETURN a,b",
        allowed_labels,
        allowed_relations,
    )
    assert bad is False and "NOT_ALLOWED" in err2


# ============================================================
# 6. 上层提取辅助
# ============================================================


def test_links_from_dict_and_evidence_helper() -> None:
    from app.knowledge.ontology_link import evidence_for_mechanisms, links_from_dict

    links = _links("EQ-0001 当前温度 191.85℃，是否超过停机阈值？")
    parsed = links_from_dict(links.to_dict())
    assert "EQ-SOP-001 §1.2" in parsed["evidence"]
    assert "temp_high" in parsed["mechanism_refs"]
    assert "temp_unit_scada_to_ops" in parsed["alignment_ids"]

    assert links_from_dict(None) == {"evidence": [], "mechanism_refs": [], "alignment_ids": []}
    assert evidence_for_mechanisms(links) == ["EQ-SOP-001 §1.2"]
