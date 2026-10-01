"""
================================================================
测试: api/graph.py + kg/queries.py — 修复图谱权限完全绕过 (P0-05)
================================================================
对应审查报告 Cody §C-05:
  - backend/app/api/graph.py:80-83 把空 permitted 集转 None 传给
    get_graph_for_visualization
  - 下游 kg/queries.py:254-260 中 `if permitted_doc_ids is not None:` 跳过过滤
  - 结果: 无权用户看到全部 Document 节点及元数据
目标:
  1. api/graph.py 传空 permitted 时不能传 None, 必须传 []
  2. kg/queries.get_graph_for_visualization 空 list 时返回空图 (而非跳过过滤)
  3. get_node_detail 同源修复
  4. 已有行为 (None = 不过滤/admin) 不能被破坏
================================================================
"""

import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: kg/queries.get_graph_for_visualization 空 list 应返回空图
# ============================================================

def test_get_graph_empty_permitted_returns_empty():
    """get_graph_for_visualization(permitted_doc_ids=[]) 必须返回空图 (而非跳过过滤)"""
    from app.kg import queries
    queries._driver = None
    with patch.object(queries, "get_neo4j_driver") as mock_gd:
        out = queries.get_graph_for_visualization(permitted_doc_ids=[], user_id="u1")
    # 必须返回空图, 而不是去 Neo4j 查全图
    assert out == {"nodes": [], "edges": [], "stats": {"node_count": 0, "edge_count": 0}}
    # 不应调用 Neo4j (空 list 提前 return)
    mock_gd.assert_not_called()


def test_get_node_detail_empty_permitted_returns_none():
    """get_node_detail(permitted=[]) 对 Document 节点应返回 None"""
    from app.kg import queries
    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    # Document 节点
    record = {
        "labels": ["Document"],
        "n": {"name": "secret-doc", "doc_id": "d1"},
        "doc_id": "d1", "source_doc_ids": None, "read_deny_user": None,
    }
    main_run = MagicMock()
    main_run.single.return_value = record
    sess.run.side_effect = [main_run, iter([])]
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("abc", permitted_doc_ids=[], user_id="u1")
    # 无权访问任何文档 → 应返回 None
    assert out is None


# ============================================================
# T2: api/graph.py 必须传 list 而非 None (当 permitted 为空)
# ============================================================
# 注: 这些测试绕过 conftest._reset_app_modules 的干扰 — 通过 mock 模块属性
# 直接覆盖 import 的函数引用

def test_graph_api_passes_empty_list_not_none(monkeypatch):
    """api/graph.py get_graph 路由: 当用户 permitted 为空集时, 必须传 [] 给下游 (不能传 None)"""
    mock_kv = MagicMock(return_value={"nodes": [], "edges": [], "stats": {"node_count": 0, "edge_count": 0}})
    # 显式模块引用(monkeypatch 字符串路径依赖 app.api.graph 的包属性绑定,
    # 在 conftest 每测试清理 app.* 模块缓存后不可靠)
    import app.api.graph as graph_mod
    monkeypatch.setattr(graph_mod, "get_graph_for_visualization", mock_kv)
    monkeypatch.setattr(graph_mod, "_get_user_permitted_doc_ids", lambda u: set())

    from app.api.deps import UserContext
    from app.api.graph import get_graph

    mock_user = UserContext(id="u1", username="evil", roles=[], team_id=None)
    get_graph(user=mock_user)

    # 关键断言: permitted_doc_ids 是空 list 不是 None
    call_kwargs = mock_kv.call_args.kwargs
    assert call_kwargs.get("permitted_doc_ids") == [], \
        f"空 permitted 应传 [] 而非 None, 实际: {call_kwargs!r}"


def test_graph_node_api_passes_empty_list_not_none():
    """api/graph.py get_node 路由: 当 permitted 为空集时, 同样必须传 []"""
    mock_nd = MagicMock(return_value={"node": {"name": "x"}, "label": "Product", "neighbors": []})
    with patch("app.api.graph.get_node_detail", mock_nd), \
         patch("app.api.graph._get_user_permitted_doc_ids", lambda u: set()):
        from app.api.deps import UserContext
        from app.api.graph import get_node

        mock_user = UserContext(id="u1", username="evil", roles=[], team_id=None)
        get_node(element_id="abc", user=mock_user)

    call_kwargs = mock_nd.call_args.kwargs
    assert call_kwargs.get("permitted_doc_ids") == [], \
        f"空 permitted 应传 [] 而非 None, 实际: {call_kwargs!r}"


# ============================================================
# T3: 已有 None 行为 (admin/系统路径) 不能被破坏
# ============================================================

def test_graph_api_passes_none_when_permitted_none():
    """api/graph.py get_graph 路由: 当 permitted is None (admin), 传 None 给下游"""
    mock_kv = MagicMock(return_value={"nodes": [], "edges": [], "stats": {"node_count": 0, "edge_count": 0}})
    with patch("app.api.graph.get_graph_for_visualization", mock_kv), \
         patch("app.api.graph._get_user_permitted_doc_ids", lambda u: None):
        from app.api.deps import UserContext
        from app.api.graph import get_graph

        mock_user = UserContext(id="admin", username="admin", roles=["admin"], team_id=None)
        get_graph(user=mock_user)

    call_kwargs = mock_kv.call_args.kwargs
    # admin 路径 (permitted=None) 仍传 None — 不过滤
    assert call_kwargs.get("permitted_doc_ids") is None


# ============================================================
# T4: 集成测试 — 无权用户调 API 返回空图
# ============================================================

def test_no_permission_user_gets_empty_graph(monkeypatch):
    """端到端: 无权用户调 get_graph, 返回空图 (不能拿到任何节点)"""
    mock_kv = MagicMock(return_value={"nodes": [], "edges": [], "stats": {"node_count": 0, "edge_count": 0}})
    monkeypatch.setattr("app.api.graph.get_graph_for_visualization", mock_kv)
    monkeypatch.setattr("app.api.graph._get_user_permitted_doc_ids", lambda u: set())

    from app.api.deps import UserContext
    from app.api.graph import get_graph

    mock_user = UserContext(id="u1", username="hacker", roles=[], team_id=None)
    out = get_graph(user=mock_user)
    assert out["stats"]["node_count"] == 0
    assert out["nodes"] == []
    assert out["edges"] == []


# ============================================================
# T5: 真实 _get_user_permitted_doc_ids 不得因缺导入而 NameError
# ============================================================
# 事故背景 (2026-10-01): 函数体用了 to_checkable_doc 但导入区没有该名字
# → 每次调用必抛 NameError → /api/graph 全图接口被 try 捕获后整体降级 502,
#   /api/graph/node/{id} (无 try) 直接 500 —— 图谱权限路径整体瘫痪。
# 既有 T1-T4 全部 monkeypatch 掉了 _get_user_permitted_doc_ids 本身,
# 所以这个 bug 在 "763 passed 全绿" 下存活。本测试走真实函数体。

def test_get_user_permitted_doc_ids_real_body_runs(monkeypatch):
    """不 mock 被测函数本身: mock list_documents 返回空表, 走真实投影+判定路径"""
    import app.api.graph as graph_mod
    from app.api.deps import UserContext

    monkeypatch.setattr("app.ingestion.ingest.list_documents", lambda: [])

    mock_user = UserContext(id="u1", username="u1", roles=[], team_id=None)
    out = graph_mod._get_user_permitted_doc_ids(mock_user)

    # 空文档表 → 无任何可判定文档 → permitted 为空集 (而非异常)
    assert out == set(), f"空文档表应得空集, 实际: {out!r}"


def test_get_user_permitted_doc_ids_real_body_with_docs(monkeypatch):
    """有文档时同样必须走通: 公开已发布文档对普通用户可见"""
    import app.api.graph as graph_mod
    from app.api.deps import UserContext

    fake_docs = [
        {
            "id": "d1", "doc_status": "published", "is_public": True,
            "security_level": "public", "author_id": "someone",
            "team_id": "team_default", "read_deny_user": "[]",
        },
    ]
    monkeypatch.setattr("app.ingestion.ingest.list_documents", lambda: fake_docs)

    # viewer 角色含 doc:read:public —— 无角色用户连公开密级都无权(密级链第 2 级)
    mock_user = UserContext(id="u2", username="u2", roles=["viewer"], team_id="team_default")
    out = graph_mod._get_user_permitted_doc_ids(mock_user)

    assert "d1" in out, f"公开文档应进入 permitted 集, 实际: {out!r}"
