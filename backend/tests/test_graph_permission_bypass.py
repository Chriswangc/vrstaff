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
  2. kg/queries.get_graph_for_visualization 空 list 时**不得泄露用户文档**
     (2026-10-20 修正: 此前是"直接返回空图" —— 那让零权限用户连**种子图谱**
      都看不见, 与 docstring 承诺的"内置种子始终可见"矛盾; 现在改为
      "只隐藏用户文档, 种子图谱照常显示", 安全不变量本身不变)
  3. get_node_detail 同源修复
  4. 已有行为 (None = 不过滤/admin) 不能被破坏
  5. (2026-12-05 评审修复 P0) 文档抽出的**实体**同样不得泄露 —— 旧可见性子句对
     所有非 Document 节点恒真, 而来源属性 (source_doc_ids) 从来没有写入方;
     节点抽屉里另有一份内联判定, 对空列表放行。
================================================================
"""

import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: kg/queries.get_graph_for_visualization —— 零权限不得看到用户文档
# ============================================================


def test_get_graph_empty_permitted_never_exposes_document_nodes():
    """零权限用户: **一个用户文档都不能看到** (种子节点仍然可见)。

    ⭐ 2026-10-20 之前, 这条是"空 permitted → 短路返回空图, 连 Neo4j 都不连"。
    现在短路被删掉了 —— 因为那与同函数 docstring 承诺的"内置种子数据始终可见"
    自相矛盾: 零权限用户的图谱页彻底空白, 而真实 Neo4j 里有 193 个非 Document
    节点躺着(企业知识库是全员共享底座)。

    但 **P0-05 的安全不变量必须原样成立**: 用户的文档一个都不能泄露。
    可见性由 Cypher 谓词裁决, 所以这条守卫钉的是**谓词在不在**与
    **参数传没传对**:
      · 谓词在 → Document 节点必须 doc_id IN $permitted_doc_ids
      · 参数是 [] → `doc_id IN []` 在 Cypher 里恒为 false → 全部被挡掉
    """
    from app.knowledge.kg import queries

    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    sess.run.return_value = []
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_graph_for_visualization(permitted_doc_ids=[], user_id="u1")

    # 不再是"空图"了 —— 种子图谱要看得见
    assert "nodes" in out and "edges" in out, "返回结构必须完整"

    # ⚠️ 关键安全断言: 权限谓词必须在 Cypher 里, 且空列表原样传下去
    cypher = sess.run.call_args.args[0]
    assert "doc_id IN $permitted_doc_ids" in cypher, (
        f"零权限也必须走权限谓词, 否则 Document 节点会泄露。实际 Cypher: {cypher!r}"
    )
    kwargs = sess.run.call_args.kwargs
    assert kwargs.get("permitted_doc_ids") == [], (
        f"空 permitted 必须原样传给 Cypher(IN [] 恒 false), 实际: {kwargs!r}"
    )


def test_get_graph_dst_query_uses_the_same_visibility_predicate():
    """⭐ dst(边的另一端) 必须走**同一份**谓词, 不能"trust src"。

    原实现对 dst 只做存在性查询("简化: 直接 trust src 已过滤")。那是个洞:
    src 是种子节点、dst 是用户文档的 Document 节点时, 无权文档的名字会
    从边的另一端挂出来。谓词现在由 `_visibility_clause()` 一处生成, src/dst
    共用 —— 这条守卫钉住"两端不会漂移"。
    """
    from app.knowledge.kg import queries

    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess

    rec = {
        "src_id": "n1",
        "src_name": "支付网关",
        "src_labels": ["Product"],
        "dst_id": "n2",
        "rel_type": "RELATED_TO",
    }
    main_run = MagicMock()
    main_run.__iter__.side_effect = lambda: iter([rec])
    dst_run = MagicMock()
    dst_run.single.return_value = None
    # ⭐ 2026-10-30 批次 8-N (G-19): 多一次"全图真实总数"的 COUNT 查询。
    count_run = MagicMock()
    count_run.single.return_value = {"total": 5}
    sess.run.side_effect = [main_run, dst_run, count_run]

    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        queries.get_graph_for_visualization(permitted_doc_ids=[], user_id="u1")

    # ⚠ 次数从 2 变 3 —— 多出来的那次是"全图总数", 与权限谓词无关,
    #   但**必须用同一份谓词**(否则就是两个口径互相顶替)。
    assert sess.run.call_count == 3, "应当有主查询 + dst 查询 + 全图总数查询三次"
    dst_cypher = sess.run.call_args_list[1].args[0]
    assert "doc_id IN $permitted_doc_ids" in dst_cypher, (
        f"dst 查询也必须带权限谓词, 实际: {dst_cypher!r}"
    )
    assert "labels(m)" in dst_cypher, "dst 谓词必须作用在 m 上"

    count_cypher = sess.run.call_args_list[2].args[0]
    assert "doc_id IN $permitted_doc_ids" in count_cypher, (
        f"全图总数查询必须用**与主查询同一份**可见性谓词, 实际: {count_cypher!r}"
    )


def test_get_node_detail_empty_permitted_returns_none():
    """get_node_detail(permitted=[]) 对 Document 节点应返回 None"""
    from app.knowledge.kg import queries

    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    # Document 节点
    record = {
        "labels": ["Document"],
        "n": {"name": "secret-doc", "doc_id": "d1"},
        "doc_id": "d1",
        "source_doc_ids": None,
        "read_deny_user": None,
    }
    main_run = MagicMock()
    main_run.single.return_value = record
    sess.run.side_effect = [main_run, iter([])]
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("abc", permitted_doc_ids=[], user_id="u1")
    # 无权访问任何文档 → 应返回 None
    assert out is None


class _EmptyResult(list):
    """session.run 的空结果: 可迭代 (零行), `.single()` 给全图/邻居总数 0。"""

    def single(self):
        return {"total": 0}


def _node_detail_driver(record):
    """get_node_detail 的替身驱动: 首查返回 record, 其余查询返回空。"""
    from app.knowledge.kg import queries

    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    main_run = MagicMock()
    main_run.single.return_value = record
    sess.run.side_effect = [main_run, _EmptyResult(), _EmptyResult()]
    return mock_driver, sess


def test_get_node_detail_ingest_made_entity_hidden_without_permitted_source():
    """⭐ 2026-12-05 评审修复 (P0): 文档抽出的实体, 来源不在 permitted → None。

    旧的内联判定是 `elif record.get("source_doc_ids")` —— 命中才检查。节点没有
    来源属性 (修复前导入的存量实体都是这样) 或来源是空列表时, 一个分支都不进,
    直接放行: 私密文档的实体描述从抽屉端点原样读出。
    """
    from app.knowledge.kg import queries

    record = {
        "labels": ["Product"],
        "n": {
            "name": "Project Falcon",
            "description": "classified roadmap",
            "ingest_created": True,
            "source_doc_ids": ["secret-doc"],
        },
    }
    mock_driver, sess = _node_detail_driver(record)
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("abc", permitted_doc_ids=[], user_id="u1")
    assert out is None
    assert sess.run.call_count == 1, "无权节点只许做那一次权限校验查询, 不许再去拉邻居"


def test_get_node_detail_emptied_sources_are_hidden_not_treated_as_seed():
    """来源是空列表 ≠ 内置种子: 对所有人隐藏。"""
    from app.knowledge.kg import queries

    record = {
        "labels": ["Product"],
        "n": {"name": "孤儿实体", "ingest_created": True, "source_doc_ids": []},
    }
    mock_driver, sess = _node_detail_driver(record)
    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        out = queries.get_node_detail("abc", permitted_doc_ids=["d1", "d2"], user_id="u1")
    assert out is None


def test_get_node_detail_delegates_to_entity_node_visible_with_labels():
    """接线: 判定只有 entity_node_visible 一份; 抽屉把 labels 一并交给它。"""
    from app.knowledge.kg import queries
    from app.permissions import retrieval_filter

    record = {"labels": ["Product"], "n": {"name": "支付网关", "status": "active"}}
    mock_driver, _sess = _node_detail_driver(record)
    seen: list[dict] = []
    real = retrieval_filter.entity_node_visible

    def _spy(node, permitted, user_id="", labels=None):
        seen.append({"node": node, "permitted": permitted, "user_id": user_id, "labels": labels})
        return real(node, permitted, user_id, labels=labels)

    with (
        patch.object(queries, "get_neo4j_driver", return_value=mock_driver),
        patch.object(queries, "entity_node_visible", _spy),
    ):
        out = queries.get_node_detail("abc", permitted_doc_ids=[], user_id="u7")

    assert out is not None and out["label"] == "Product"
    assert seen == [
        {
            "node": {"name": "支付网关", "status": "active"},
            "permitted": [],
            "user_id": "u7",
            "labels": ["Product"],
        }
    ], "必须把节点属性 + permitted + user_id + labels 原样交给唯一的判定函数"


def test_get_graph_missing_user_id_is_passed_as_empty_string():
    """`user_id=None` 必须落成 `""` 传给 Cypher。

    黑名单子句里有 `'\"' + $user_id + '\"'`: null 拼出来是 null, `CONTAINS null`
    是 null ⇒ 整个谓词为 null ⇒ WHERE 把带黑名单属性的文档**全部**滤掉。
    图谱页的调用方 (api/graph.py::get_graph) 就不传 user_id —— 漏了这一步,
    表现是"图谱页看不到任何设置过黑名单的文档", 而且不报错。
    """
    from app.knowledge.kg import queries

    queries._driver = None
    mock_driver = MagicMock()
    sess = MagicMock()
    mock_driver.session.return_value.__enter__.return_value = sess
    sess.run.side_effect = lambda *a, **k: _EmptyResult()

    with patch.object(queries, "get_neo4j_driver", return_value=mock_driver):
        queries.get_graph_for_visualization(permitted_doc_ids=["d1"], user_id=None)

    assert sess.run.call_count == 2, "主查询 + 全图总数 (主查询零行 ⇒ 不触发 dst 查询)"
    for call in sess.run.call_args_list:
        assert call.kwargs.get("user_id") == "", "user_id 为空时必须传空串, 不能传 None"
        assert call.kwargs.get("permitted_doc_ids") == ["d1"]


# ============================================================
# T2: api/graph.py 必须传 list 而非 None (当 permitted 为空)
# ============================================================
# 注: 这些测试绕过 conftest._reset_app_modules 的干扰 — 通过 mock 模块属性
# 直接覆盖 import 的函数引用


def test_graph_api_passes_empty_list_not_none(monkeypatch):
    """api/graph.py get_graph 路由: 当用户 permitted 为空集时, 必须传 [] 给下游 (不能传 None)"""
    mock_kv = MagicMock(
        return_value={"nodes": [], "edges": [], "stats": {"node_count": 0, "edge_count": 0}}
    )
    # 显式模块引用(monkeypatch 字符串路径依赖 app.modules.graph.legacy_router 的包属性绑定,
    # 在 conftest 每测试清理 app.* 模块缓存后不可靠)
    import app.modules.graph.legacy_router as graph_mod

    monkeypatch.setattr(graph_mod, "get_graph_for_visualization", mock_kv)
    monkeypatch.setattr(graph_mod, "_get_user_permitted_doc_ids", lambda u: set())

    from app.api.deps import UserContext
    from app.modules.graph.legacy_router import get_graph

    mock_user = UserContext(id="u1", username="evil", roles=[], team_id=None)
    get_graph(user=mock_user)

    # 关键断言: permitted_doc_ids 是空 list 不是 None
    call_kwargs = mock_kv.call_args.kwargs
    assert call_kwargs.get("permitted_doc_ids") == [], (
        f"空 permitted 应传 [] 而非 None, 实际: {call_kwargs!r}"
    )


def test_graph_node_api_passes_empty_list_not_none():
    """api/graph.py get_node 路由: 当 permitted 为空集时, 同样必须传 []"""
    mock_nd = MagicMock(return_value={"node": {"name": "x"}, "label": "Product", "neighbors": []})
    with (
        patch("app.modules.graph.legacy_router.get_node_detail", mock_nd),
        patch("app.modules.graph.legacy_router._get_user_permitted_doc_ids", lambda u: set()),
    ):
        from app.api.deps import UserContext
        from app.modules.graph.legacy_router import get_node

        mock_user = UserContext(id="u1", username="evil", roles=[], team_id=None)
        get_node(element_id="abc", user=mock_user)

    call_kwargs = mock_nd.call_args.kwargs
    assert call_kwargs.get("permitted_doc_ids") == [], (
        f"空 permitted 应传 [] 而非 None, 实际: {call_kwargs!r}"
    )


# ============================================================
# T3: 已有 None 行为 (admin/系统路径) 不能被破坏
# ============================================================


def test_graph_api_passes_none_when_permitted_none():
    """api/graph.py get_graph 路由: 当 permitted is None (admin), 传 None 给下游"""
    mock_kv = MagicMock(
        return_value={"nodes": [], "edges": [], "stats": {"node_count": 0, "edge_count": 0}}
    )
    with (
        patch("app.modules.graph.legacy_router.get_graph_for_visualization", mock_kv),
        patch("app.modules.graph.legacy_router._get_user_permitted_doc_ids", lambda u: None),
    ):
        from app.api.deps import UserContext
        from app.modules.graph.legacy_router import get_graph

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
    mock_kv = MagicMock(
        return_value={"nodes": [], "edges": [], "stats": {"node_count": 0, "edge_count": 0}}
    )
    monkeypatch.setattr("app.modules.graph.legacy_router.get_graph_for_visualization", mock_kv)
    monkeypatch.setattr(
        "app.modules.graph.legacy_router._get_user_permitted_doc_ids", lambda u: set()
    )

    from app.api.deps import UserContext
    from app.modules.graph.legacy_router import get_graph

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
    import app.modules.graph.legacy_router as graph_mod
    from app.api.deps import UserContext

    monkeypatch.setattr("app.knowledge.ingestion.ingest.list_documents", lambda: [])

    mock_user = UserContext(id="u1", username="u1", roles=[], team_id=None)
    out = graph_mod._get_user_permitted_doc_ids(mock_user)

    # 空文档表 → 无任何可判定文档 → permitted 为空集 (而非异常)
    assert out == set(), f"空文档表应得空集, 实际: {out!r}"


def test_get_user_permitted_doc_ids_real_body_with_docs(monkeypatch):
    """有文档时同样必须走通: 公开已发布文档对普通用户可见"""
    import app.modules.graph.legacy_router as graph_mod
    from app.api.deps import UserContext

    fake_docs = [
        {
            "id": "d1",
            "doc_status": "published",
            "is_public": True,
            "security_level": "public",
            "author_id": "someone",
            "team_id": "team_default",
            "read_deny_user": "[]",
        },
    ]
    monkeypatch.setattr("app.knowledge.ingestion.ingest.list_documents", lambda: fake_docs)

    # viewer 角色含 doc:read:public —— 无角色用户连公开密级都无权(密级链第 2 级)
    mock_user = UserContext(id="u2", username="u2", roles=["viewer"], team_id="team_default")
    out = graph_mod._get_user_permitted_doc_ids(mock_user)

    assert "d1" in out, f"公开文档应进入 permitted 集, 实际: {out!r}"
