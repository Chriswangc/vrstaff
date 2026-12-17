"""
================================================================
测试: kg/queries.py 安全加固 — 防止 Cypher label/rel_type 注入 (P0-02)
================================================================
对应审查报告 Cody §C-02:
  - backend/app/knowledge/kg/queries.py:72,103-107,116,149-151,261,276 多处用
    f-string 把 label/rel_types 直接拼入 Cypher，未走参数化
  - 攻击者构造恶意 label 可执行任意 Cypher (如 '} DETACH DELETE n //)
目标:
  1. 4 个 query 函数 (get_entity_by_name, get_entity_neighbors,
     search_entities, get_full_graph_context) 都拒绝非白名单 label
  2. get_entity_neighbors 拒绝非白名单 rel_types
  3. ALL_VISUAL_LABELS / ALL_RELATION_TYPES 白名单覆盖所有合法调用
================================================================
"""

import os
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: get_entity_by_name 拒绝恶意 label
# ============================================================

class TestGetEntityByNameLabelValidation:
    """get_entity_by_name 的 label 必须经白名单校验"""

    def test_rejects_cypher_injection_label(self):
        """恶意 label (含 Cypher 注释/闭合) 必须被拒"""
        from app.knowledge.kg.queries import get_entity_by_name
        driver = MagicMock()
        # label 尝试注释掉后续 Cypher + 执行 DETACH DELETE
        evil_label = 'Product} DETACH DELETE n //'
        with pytest.raises(ValueError, match="[Ii]nvalid label"):
            get_entity_by_name(driver, evil_label, "Anything")
        # 验证 driver.session() 从未被调用 (校验在前)
        driver.session.assert_not_called()

    def test_rejects_empty_label(self):
        """空 label 必须被拒"""
        from app.knowledge.kg.queries import get_entity_by_name
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid label"):
            get_entity_by_name(driver, "", "Anything")

    def test_rejects_unknown_label(self):
        """非白名单 label (如 'Person') 必须被拒"""
        from app.knowledge.kg.queries import get_entity_by_name
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid label"):
            get_entity_by_name(driver, "Person", "Bob")

    def test_accepts_whitelisted_label(self):
        """白名单内 label (如 'Product', 'FAQ') 正常工作"""
        from app.knowledge.kg.queries import get_entity_by_name
        driver = MagicMock()
        sess = MagicMock()
        driver.session.return_value.__enter__.return_value = sess
        sess.run.return_value.single.return_value = {"n": {"name": "iPhone"}}
        # Product 在 ALL_VISUAL_LABELS
        out = get_entity_by_name(driver, "Product", "iPhone")
        assert out == {"name": "iPhone"}

    def test_accepts_document_label(self):
        """Document 节点 label 在 ALL_VISUAL_LABELS 内，应被允许"""
        from app.knowledge.kg.queries import get_entity_by_name
        driver = MagicMock()
        sess = MagicMock()
        driver.session.return_value.__enter__.return_value = sess
        sess.run.return_value.single.return_value = {"n": {"name": "doc-1"}}
        out = get_entity_by_name(driver, "Document", "doc-1")
        assert out == {"name": "doc-1"}


# ============================================================
# T2: get_entity_neighbors 拒绝恶意 label + rel_types
# ============================================================

class TestGetEntityNeighborsValidation:
    """get_entity_neighbors 的 label 和 rel_types 都必须经白名单校验"""

    def test_rejects_cypher_injection_label(self):
        from app.knowledge.kg.queries import get_entity_neighbors
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid label"):
            get_entity_neighbors(driver, "Product} //", "iPhone")
        driver.session.assert_not_called()

    def test_rejects_unknown_label(self):
        from app.knowledge.kg.queries import get_entity_neighbors
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid label"):
            get_entity_neighbors(driver, "Foo", "iPhone")

    def test_rejects_cypher_injection_rel_type(self):
        from app.knowledge.kg.queries import get_entity_neighbors
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid relationship type"):
            get_entity_neighbors(
                driver, "Product", "iPhone",
                rel_types=["HAS_FEATURE'] OR 1=1 //"],
            )
        driver.session.assert_not_called()

    def test_rejects_unknown_rel_type(self):
        from app.knowledge.kg.queries import get_entity_neighbors
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid relationship type"):
            get_entity_neighbors(
                driver, "Product", "iPhone",
                rel_types=["UNKNOWN_REL"],
            )

    def test_accepts_whitelisted_label_and_rel_types(self):
        """白名单内 label + rel_types 正常工作"""
        from app.knowledge.kg.queries import get_entity_neighbors
        driver = MagicMock()
        sess = MagicMock()
        driver.session.return_value.__enter__.return_value = sess
        sess.run.return_value = [{"b": {"name": "X"}, "relationship": "HAS_FEATURE"}]
        out = get_entity_neighbors(
            driver, "Product", "iPhone",
            rel_types=["HAS_FEATURE", "HAS_FAQ"],
        )
        assert len(out) == 1

    def test_rel_types_none_allowed(self):
        """rel_types=None (不过滤) 应允许"""
        from app.knowledge.kg.queries import get_entity_neighbors
        driver = MagicMock()
        sess = MagicMock()
        driver.session.return_value.__enter__.return_value = sess
        sess.run.return_value = []
        out = get_entity_neighbors(driver, "Product", "iPhone", rel_types=None)
        assert out == []


# ============================================================
# T3: search_entities 拒绝恶意 labels 列表
# ============================================================

class TestSearchEntitiesLabelValidation:
    """search_entities 的 labels 列表中每个元素都必须经白名单校验"""

    def test_rejects_when_any_label_invalid(self):
        """labels 列表中任何一个非法，整个调用被拒"""
        from app.knowledge.kg.queries import search_entities
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid label"):
            search_entities(driver, ["Product", "Evil}] //", "FAQ"], "x")
        driver.session.assert_not_called()

    def test_accepts_all_whitelisted_labels(self):
        from app.knowledge.kg.queries import search_entities
        driver = MagicMock()
        sess = MagicMock()
        driver.session.return_value.__enter__.return_value = sess
        sess.run.return_value = []
        out = search_entities(driver, ["Product", "Feature"], "x")
        assert out == []


# ============================================================
# T4: get_full_graph_context 也应校验 label
# ============================================================

class TestGetFullGraphContextLabelValidation:
    def test_rejects_invalid_label(self):
        from app.knowledge.kg.queries import get_full_graph_context
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid label"):
            get_full_graph_context(driver, "A", "Evil} //")
        driver.session.assert_not_called()

    def test_rejects_invalid_max_depth(self):
        """max_depth 必须是正整数 (防止路径爆炸)"""
        from app.knowledge.kg.queries import get_full_graph_context
        driver = MagicMock()
        with pytest.raises(ValueError, match="[Ii]nvalid max_depth"):
            get_full_graph_context(driver, "A", "Product", max_depth=-1)
        with pytest.raises(ValueError, match="[Ii]nvalid max_depth"):
            get_full_graph_context(driver, "A", "Product", max_depth=10)
        driver.session.assert_not_called()

    def test_accepts_valid_label_and_depth(self):
        from app.knowledge.kg.queries import get_full_graph_context
        driver = MagicMock()
        sess = MagicMock()
        driver.session.return_value.__enter__.return_value = sess
        sess.run.return_value = []
        out = get_full_graph_context(driver, "A", "Product", max_depth=2)
        assert "entity" in out


# ============================================================
# T5: 防回归 — 白名单完整性
# ============================================================

def test_white_lists_cover_all_node_and_relation_types():
    """ALL_VISUAL_LABELS 应含所有节点类型 + Document;
       ALL_RELATION_TYPES 应含 schema.py 声明的所有关系类型"""
    from app.knowledge.kg.schema import ALL_RELATION_TYPES, ALL_VISUAL_LABELS, NodeLabel, RelationType

    # NodeLabel 的所有属性都应在 ALL_VISUAL_LABELS 里
    all_label_values = {getattr(NodeLabel, attr) for attr in dir(NodeLabel)
                        if not attr.startswith("_") and isinstance(getattr(NodeLabel, attr), str)}
    assert all_label_values.issubset(set(ALL_VISUAL_LABELS)), (
        f"以下 NodeLabel 未被 ALL_VISUAL_LABELS 覆盖: "
        f"{all_label_values - set(ALL_VISUAL_LABELS)}"
    )

    # RelationType 同理
    all_rel_values = {getattr(RelationType, attr) for attr in dir(RelationType)
                      if not attr.startswith("_") and isinstance(getattr(RelationType, attr), str)}
    assert all_rel_values.issubset(set(ALL_RELATION_TYPES)), (
        f"以下 RelationType 未被 ALL_RELATION_TYPES 覆盖: "
        f"{all_rel_values - set(ALL_RELATION_TYPES)}"
    )


def test_validate_label_helper_exists_and_enforces():
    """_validate_label 应作为公开 helper 存在 (供其他模块使用)"""
    from app.knowledge.kg import queries
    assert hasattr(queries, "_validate_label"), (
        "应导出 _validate_label helper"
    )
    # 接受白名单
    queries._validate_label("Product")
    queries._validate_label("Document")
    # 拒绝非白名单
    with pytest.raises(ValueError):
        queries._validate_label("Evil")
    with pytest.raises(ValueError):
        queries._validate_label("")


def test_validate_rel_types_helper_exists_and_enforces():
    """_validate_rel_types 应作为公开 helper 存在"""
    from app.knowledge.kg import queries
    assert hasattr(queries, "_validate_rel_types")
    queries._validate_rel_types(None)  # None 允许
    queries._validate_rel_types([])    # 空 list 允许
    queries._validate_rel_types(["HAS_FEATURE"])
    with pytest.raises(ValueError):
        queries._validate_rel_types(["EVIL"])
    with pytest.raises(ValueError):
        queries._validate_rel_types(["HAS_FEATURE", "Evil"])
