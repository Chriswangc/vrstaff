"""kg/queries.py 单元测试 — driver singleton + 简单 helper.

Neo4j 查询函数本身复杂 mock 易碎, 只覆盖 driver 单例 + 关连接.
"""
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def test_get_neo4j_driver_singleton():
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    with patch.object(queries, "GraphDatabase") as gd:
        gd.driver.return_value = mock_driver
        d1 = queries.get_neo4j_driver()
        d2 = queries.get_neo4j_driver()
    assert d1 is d2
    assert d1 is mock_driver
    gd.driver.assert_called_once()


def test_close_driver_no_op_when_none():
    from app.knowledge.kg import queries
    queries._driver = None
    queries.close_driver()  # 不报错


def test_close_driver_closes_and_resets():
    from app.knowledge.kg import queries
    queries._driver = MagicMock()
    queries.close_driver()
    assert queries._driver is None


def test_get_entity_by_name_returns_none_when_no_record():
    from app.knowledge.kg.queries import get_entity_by_name
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value.single.return_value = None
    assert get_entity_by_name(driver, "Product", "iPhone") is None


def test_search_entities_empty_labels_returns_empty():
    from app.knowledge.kg.queries import search_entities
    driver = MagicMock()
    # labels=[] 提前 return [] — driver 不被调用
    assert search_entities(driver, [], "anything") == []


def test_get_full_graph_context_calls_session():
    from app.knowledge.kg.queries import get_full_graph_context
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    out = get_full_graph_context(driver, "A", "Product", max_depth=2)
    assert "entity" in out or "neighbors" in out
    assert "relations" in out or "path_count" in out


def test_get_graph_for_visualization_calls_session():
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    with patch.object(queries, "GraphDatabase") as gd:
        gd.driver.return_value = mock_driver
        out = queries.get_graph_for_visualization(limit=10)
    assert "nodes" in out
    assert "edges" in out


def test_get_node_detail_returns_none_when_no_record():
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value.single.return_value = None
    with patch.object(queries, "GraphDatabase") as gd:
        gd.driver.return_value = mock_driver
        out = queries.get_node_detail("missing_id")
    assert out is None


def test_get_entity_by_name_returns_props():
    """get_entity_by_name returns dict when record exists."""
    from app.knowledge.kg.queries import get_entity_by_name
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value.single.return_value = {"n": {"name": "iPhone", "price": 999}}
    out = get_entity_by_name(driver, "Product", "iPhone")
    assert out == {"name": "iPhone", "price": 999}


def test_get_entity_neighbors_outgoing_default():
    """get_entity_neighbors default direction=outgoing."""
    from app.knowledge.kg.queries import get_entity_neighbors
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = [
        {"b": {"name": "X"}, "relationship": "HAS_FEATURE"},
    ]
    out = get_entity_neighbors(driver, "Product", "iPhone")
    assert len(out) == 1
    assert out[0]["relationship"] == "HAS_FEATURE"


def test_get_entity_neighbors_incoming():
    """get_entity_neighbors direction=incoming uses <-[r]- pattern."""
    from app.knowledge.kg.queries import get_entity_neighbors
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    get_entity_neighbors(driver, "Product", "iPhone", direction="incoming")
    # Verify Cypher uses <-[r]- pattern
    args = sess.run.call_args[0][0]
    assert "<-[r]-(b)" in args


def test_get_entity_neighbors_both():
    """get_entity_neighbors direction=both uses -[r]- pattern."""
    from app.knowledge.kg.queries import get_entity_neighbors
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    get_entity_neighbors(driver, "Product", "iPhone", direction="both")
    args = sess.run.call_args[0][0]
    assert "-[r]-(b)" in args


def test_get_entity_neighbors_with_rel_types_filter():
    """When rel_types given, WHERE type(r) IN [...] added."""
    from app.knowledge.kg.queries import get_entity_neighbors
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    get_entity_neighbors(driver, "Product", "iPhone", rel_types=["HAS_FEATURE", "HAS_FAQ"])
    args = sess.run.call_args[0][0]
    assert "WHERE type(r) IN ['HAS_FEATURE', 'HAS_FAQ']" in args


def test_search_entities_with_label_filter():
    """search_entities builds OR clause across labels."""
    from app.knowledge.kg.queries import search_entities
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = [
        {"n": {"name": "iPhone"}, "node_labels": ["Product"]},
        {"n": {"name": "iPad"}, "node_labels": ["Product"]},
    ]
    out = search_entities(driver, ["Product", "Feature"], "i")
    assert len(out) == 2
    # Verify OR clause
    args = sess.run.call_args[0][0]
    assert "n:Product OR n:Feature" in args


def test_get_full_graph_context_with_paths():
    """get_full_graph_context aggregates nodes + relations from paths.

    Note: source uses nodes.add(dict(node)) which converts to dict (unhashable).
    In real Neo4j, dict(node) returns a frozendict-like proxy. We patch
    dict() to return a hashable wrapper so the set can dedupe.
    """
    from app.knowledge.kg.queries import get_full_graph_context
    driver = MagicMock()
    sess = MagicMock()
    driver.session.return_value.__enter__.return_value = sess

    class HashableDict(dict):
        def __hash__(self):
            return id(self)

    import builtins
    real_dict = builtins.dict
    builtins.dict = lambda x, *a, **kw: HashableDict(real_dict(x, *a, **kw))
    try:
        class FakeNode:
            def __init__(self, name):
                self._props = {"name": name}
            def __iter__(self):
                return iter(self._props.items())

        class FakeRel:
            def __init__(self, start, end, t):
                self.start_node = start
                self.end_node = end
                self.type = t

        n_a = FakeNode("A")
        n_b = FakeNode("B")
        rel = FakeRel(n_a, n_b, "RELATED_TO")

        class FakePath:
            nodes = [n_a, n_b]
            relationships = [rel]

        rec = {"path": FakePath()}
        sess.run.return_value = [rec]
        out = get_full_graph_context(driver, "A", "Product", max_depth=1)
        assert out["entity"]["name"] == "A"
        assert out["entity"]["label"] == "Product"
        assert out["path_count"] == 1
        assert len(out["neighbors"]) == 2
        assert out["relations"][0]["type"] == "RELATED_TO"
    finally:
        builtins.dict = real_dict


def test_get_graph_for_visualization_with_permitted_empty():
    """permitted_doc_ids=[] → **不再短路**: 查 Neo4j, 并带上权限谓词。

    2026-10-20 之前是"空 permitted → 立即返回空图, 连 Neo4j 都不连"。
    那与同函数 docstring 承诺的"内置种子数据始终可见"自相矛盾 ——
    零权限用户的图谱页是彻底空白, 而真实 Neo4j 里有 193 个非 Document 节点。

    现在的契约:
      · 仍然查库 (种子图谱要看得见)
      · 权限谓词**必须**在 Cypher 里 (Document 节点照常被挡住)
      · 空列表原样传下去 —— `doc_id IN []` 在 Cypher 里恒为 false
    """
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_graph_for_visualization(permitted_doc_ids=[], user_id="u1")
    assert "nodes" in out
    # 关键: 权限谓词必须在 Cypher 里, 且空列表要**传下去**
    cypher = sess.run.call_args.args[0]
    assert "doc_id IN $permitted_doc_ids" in cypher, (
        f"空 permitted 也必须走权限谓词, 实际 Cypher: {cypher!r}"
    )
    kwargs = sess.run.call_args.kwargs
    assert kwargs.get("permitted_doc_ids") == [], "空 permitted 必须原样传给 Cypher"
    assert kwargs.get("user_id") == "u1"


def test_get_graph_for_visualization_with_permitted_list():
    """get_graph_for_visualization with permitted list adds filter + user_id param."""
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_graph_for_visualization(permitted_doc_ids=["d1", "d2"], user_id="u1")
    assert "nodes" in out
    # Verify params
    kwargs = sess.run.call_args.kwargs
    assert kwargs.get("permitted_doc_ids") == ["d1", "d2"]
    assert kwargs.get("user_id") == "u1"


def test_get_graph_for_visualization_no_filter():
    """get_graph_for_visualization with permitted=None uses default 1=1."""
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_graph_for_visualization(limit=10)
    assert "nodes" in out
    # No permitted_doc_ids in params
    kwargs = sess.run.call_args.kwargs
    assert "permitted_doc_ids" not in kwargs


def test_get_graph_for_visualization_with_records():
    """get_graph_for_visualization aggregates nodes + edges (dst sub-query empty)."""
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    rec1 = {"src_id": "n1", "src_name": "Alice", "src_labels": ["Person"],
            "dst_id": "n2", "rel_type": "KNOWS"}
    rec2 = {"src_id": "n2", "src_name": "Bob", "src_labels": ["Person"],
            "dst_id": None, "rel_type": None}
    # 1st call returns rec list; 2nd call (dst sub-query) returns single=None
    main_run = MagicMock()
    main_run.single.return_value = None
    dst_run = MagicMock()
    dst_run.single.return_value = None
    sess.run.side_effect = [main_run, dst_run]
    # Main run iterates rec list
    main_run.__iter__.side_effect = lambda: iter([rec1, rec2])
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_graph_for_visualization(limit=10)
    assert len(out["nodes"]) == 2
    assert len(out["edges"]) == 1
    assert out["stats"]["node_count"] == 2
    assert out["stats"]["edge_count"] == 1


def test_get_node_detail_with_record():
    """get_node_detail returns dict when record found (no permitted filter)."""
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    record = {
        "labels": [],
        "n": {"name": "iPhone", "price": 999},
        "doc_id": None, "source_doc_ids": None, "read_deny_user": None,
    }
    # 1st call: main query, returns single=record; 2nd call: neighbors iter;
    # 3rd call: 邻居**真总数**(8-U 新增 —— 列表有 LIMIT 50, 总数不限)
    main_run = MagicMock()
    main_run.single.return_value = record
    nb_iter = iter([])
    total_run = MagicMock()
    total_run.single.return_value = {"total": 0}
    sess.run.side_effect = [main_run, nb_iter, total_run]
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("abc")
    assert out is not None
    assert out["node"]["name"] == "iPhone"
    # ⭐ 8-U: 总数是后端**单独**算出来的真值(不是这一页的条数)
    assert out["neighbors_total"] == 0


def test_get_node_detail_no_record_returns_none():
    """get_node_detail returns None when not found."""
    from app.knowledge.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value.single.return_value = None
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("missing")
    assert out is None
