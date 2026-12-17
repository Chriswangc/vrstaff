"""
================================================================
测试: kg/queries.get_entity_neighbors_batch — 图谱路批量邻居查询 (性能深度包 TDD)
================================================================
背景:
  图谱召回对 linked_entities 逐个调 get_entity_neighbors (每实体一次
  Neo4j 往返)。实体多时 N×查询延迟全部计入检索路。

设计:
  Neo4j 的 label 不能参数化 (P0-02 白名单校验后内插), 所以按 label 分组,
  每个 label 一条 UNWIND 查询 —— N 实体通常集中在 1-2 个 label 上,
  查询次数从 N 降到 label 数。

不变量:
  1. 每个 label 恰好一条 UNWIND 查询 (不是每实体一条)
  2. 返回形状与逐个调 get_entity_neighbors 一致:
     {canonical: [{"node": {...}, "relationship": ...}, ...]}
  3. 未链接实体/空列表 → 不发查询
  4. label 白名单校验仍然生效 (P0-02 不得回退)
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class _FakeRecord(dict):
    """dict 形态的 Neo4j record: record["b"] / record["relationship"]"""


class _FakeSession:
    def __init__(self, picker):
        self.picker = picker
        self.calls = []

    def run(self, query, **params):
        self.calls.append({"query": query, "params": params})
        return list(self.picker(query, params))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class _FakeDriver:
    """
    替身驱动: records 给"每次查询都返回同一批"(单 label 场景),
    records_by_label 按 Cypher 里的 :Label 路由 (模拟真实 Neo4j 的
    按 label 匹配 —— 不然两个 label 的查询会拿到同一批邻居)。
    """

    def __init__(self, records=None, records_by_label=None):
        self.records = records or []
        self.records_by_label = records_by_label or {}
        self.session_obj = _FakeSession(self._pick)

    def _pick(self, query, params):
        for label, recs in self.records_by_label.items():
            if f":{label}" in query:
                return recs
        return self.records

    def session(self):
        return self.session_obj


def _records_for(entity_name, neighbor_names, rel="HAS_FAQ"):
    """
    构造 batch 查询的假 record。
    ⭐ UNWIND 变量 name = **起始实体名** (record["name"]), b 才是邻居节点 ——
    两者语义不同, fake 不能混用 (曾把邻居名当 entity 名导致 KeyError)。
    """
    return [
        _FakeRecord(name=entity_name, b={"name": n, "description": f"desc-{n}"}, relationship=rel)
        for n in neighbor_names
    ]


def test_batch_one_query_per_label():
    """同 label 的多实体合并成一条 UNWIND 查询; 不同 label 各一条"""
    from app.knowledge.kg import queries

    driver = _FakeDriver(records_by_label={
        "Product": _records_for("VPN网关", ["邻居A"]) + _records_for("OA系统", ["邻居B"]),
        "ErrorCode": _records_for("ERR-5001", ["邻居C"]),
    })
    entities = [
        {"label": "Product", "canonical": "VPN网关", "linked": True},
        {"label": "Product", "canonical": "OA系统", "linked": True},
        {"label": "ErrorCode", "canonical": "ERR-5001", "linked": True},
    ]

    out = queries.get_entity_neighbors_batch(driver, entities, limit=10)

    assert len(driver.session_obj.calls) == 2, (
        f"两个 label 应只发 2 条查询 (UNWIND 批量), 实际 {len(driver.session_obj.calls)} 条: "
        f"{[c['query'][:60] for c in driver.session_obj.calls]}"
    )
    assert all("UNWIND" in c["query"] for c in driver.session_obj.calls)
    assert set(out.keys()) == {"VPN网关", "OA系统", "ERR-5001"}


def test_batch_result_shape_matches_single_query():
    """批量版返回形状必须与逐个调 get_entity_neighbors 一致 (graph_rag 消费方零改动)"""
    from app.knowledge.kg import queries

    records = _records_for("VPN网关", ["邻居A", "邻居B"])
    entities = [{"label": "Product", "canonical": "VPN网关", "linked": True}]

    single = queries.get_entity_neighbors(_FakeDriver(records), label="Product", name="VPN网关", limit=10)
    batch = queries.get_entity_neighbors_batch(_FakeDriver(records), entities, limit=10)

    assert batch["VPN网关"] == single, (
        f"批量版形状与单实体版不一致:\n batch={batch['VPN网关']!r}\n single={single!r}"
    )


def test_batch_skips_unlinked_and_empty():
    """linked=False / 空列表 → 不发查询, 不进结果"""
    from app.knowledge.kg import queries

    driver = _FakeDriver([])
    entities = [
        {"label": "Product", "canonical": "没链接的", "linked": False},
        {"label": "Product", "canonical": "", "linked": True},
    ]

    out = queries.get_entity_neighbors_batch(driver, entities, limit=10)

    assert out == {}
    assert driver.session_obj.calls == []


def test_batch_empty_entities_zero_queries():
    from app.knowledge.kg import queries

    driver = _FakeDriver([])
    assert queries.get_entity_neighbors_batch(driver, [], limit=10) == {}
    assert driver.session_obj.calls == []


def test_batch_still_validates_labels():
    """P0-02 白名单校验不得因批量而回退 (注入式 label 必须被拒)"""
    from app.knowledge.kg import queries

    driver = _FakeDriver([])
    entities = [{"label": "Product) DETACH DELETE (n //", "canonical": "x", "linked": True}]

    with pytest.raises(ValueError):
        queries.get_entity_neighbors_batch(driver, entities, limit=10)
    assert driver.session_obj.calls == []
