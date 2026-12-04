"""app/retrieval/chroma_store.py 单元测试 — _to_milvus_filter + ChromaStore helper methods"""
from unittest.mock import MagicMock, patch


def test_to_milvus_filter_none():
    from app.retrieval.chroma_store import _to_milvus_filter
    assert _to_milvus_filter(None) is None
    assert _to_milvus_filter({}) is None


def test_to_milvus_filter_simple_string():
    from app.retrieval.chroma_store import _to_milvus_filter
    out = _to_milvus_filter({"name": "alice"})
    assert out == 'name == "alice"'


def test_to_milvus_filter_simple_int():
    from app.retrieval.chroma_store import _to_milvus_filter
    out = _to_milvus_filter({"age": 30})
    assert out == "age == 30"


def test_to_milvus_filter_in_list_strings():
    from app.retrieval.chroma_store import _to_milvus_filter
    out = _to_milvus_filter({"id": {"$in": ["a", "b", "c"]}})
    assert 'id in ["a", "b", "c"]' == out


def test_to_milvus_filter_in_list_mixed():
    from app.retrieval.chroma_store import _to_milvus_filter
    out = _to_milvus_filter({"id": {"$in": ["a", 1]}})
    assert out == 'id in ["a", 1]'


def test_to_milvus_filter_unsupported_op_skipped():
    from app.retrieval.chroma_store import _to_milvus_filter
    out = _to_milvus_filter({"x": {"$gt": 5}})
    assert out is None


def test_to_milvus_filter_multi_conditions():
    from app.retrieval.chroma_store import _to_milvus_filter
    out = _to_milvus_filter({"a": "x", "b": "y"})
    assert " and " in out
    assert 'a == "x"' in out
    assert 'b == "y"' in out


def test_get_chroma_store_singleton():
    """get_chroma_store returns the same instance."""
    from app.retrieval import chroma_store as cs
    cs._store = None
    with patch.object(cs, "ChromaStore") as MockChroma:
        m_inst = MagicMock()
        MockChroma.return_value = m_inst
        s1 = cs.get_chroma_store()
        s2 = cs.get_chroma_store()
    assert s1 is s2
    assert s1 is m_inst


def test_chroma_store_health_check_ok():
    """health_check returns True on Milvus ping success."""
    from app.retrieval import chroma_store as cs
    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect,
    #   本测试由此只在 Milvus 运行时才绿 (环境依赖假失败)。
    #   预置 {"default": True} = 声明"已连接", 短路网络。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    with patch("pymilvus.utility") as mock_util:
        mock_util.get_server_version.return_value = "v2.3.0"
        assert fake.health_check() is True


def test_chroma_store_health_check_fail():
    """health_check returns False on exception."""
    from app.retrieval import chroma_store as cs
    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect,
    #   本测试由此只在 Milvus 运行时才绿 (环境依赖假失败)。
    #   预置 {"default": True} = 声明"已连接", 短路网络。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    with patch("pymilvus.utility") as mock_util:
        mock_util.get_server_version.side_effect = RuntimeError("down")
        assert fake.health_check() is False


def test_chroma_store_get_all_raises_on_error():
    """⚠️ 语义修订 (2026-12-05 评审修复, P1): get_all 查询失败时**抛出**, 不返回 []。

    旧断言是「查询失败返回 []」—— 那让「查询失败」与「集合本来就是空的」在调用方
    眼里一模一样: BM25 重建把「faqs 读失败」当成「faqs 是空的」, 拿残缺数据覆盖了
    完整索引。故障就该让调用方看见 (它知道该怎么降级: 中止并保留旧索引)。
    """
    import pytest
    from app.retrieval import chroma_store as cs
    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect,
    #   本测试由此只在 Milvus 运行时才绿 (环境依赖假失败)。
    #   预置 {"default": True} = 声明"已连接", 短路网络。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    mock_coll = MagicMock()
    mock_coll.query.side_effect = RuntimeError("boom")
    fake._get_or_create_collection = MagicMock(return_value=mock_coll)
    with pytest.raises(RuntimeError, match="boom"):
        fake.get_all("x")


def test_chroma_store_get_all_returns_zipped():
    """
    get_all 把 Milvus 行转成 [{"id","text","metadata"}]。

    ⚠️ fake 必须返回生产真实字段名 **`document`**。
    原 fake 返回 {"id","text"} —— 与 Milvus schema(id/document/embedding/
    meta_str)对不上, 于是这个"绿"的测试守着的是一段生产里根本走不到的
    形状: get_all 在真实 Milvus 上要么查询报错返回 [], 要么拿到空 text,
    调用方只见"0 条文档", BM25 索引从此永不更新, 而全部测试都是绿的。
    **替身比生产更宽容 = 假绿。**
    """
    from app.retrieval import chroma_store as cs
    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect,
    #   本测试由此只在 Milvus 运行时才绿 (环境依赖假失败)。
    #   预置 {"default": True} = 声明"已连接", 短路网络。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    mock_coll = MagicMock()
    mock_coll.query.return_value = [
        {"id": "1", "document": "hello", "meta_str": None},
        {"id": "2", "document": "world", "meta_str": '{"doc_id": "d2"}'},
    ]
    fake._get_or_create_collection = MagicMock(return_value=mock_coll)
    out = fake.get_all("x")
    assert len(out) == 2
    assert out[0] == {"id": "1", "text": "hello", "metadata": {}}
    assert out[1] == {"id": "2", "text": "world", "metadata": {"doc_id": "d2"}}


def test_chroma_store_get_all_requests_real_column_names():
    """
    ⚠️ 回归: output_fields 必须与建表 schema 同名。写成 "text" 时 Milvus
    会拒绝查询不存在的列 → get_all 恒返回 [] → BM25 重建永远拿到 0 条 →
    叠加下游"空则不覆盖"的守卫后, 索引从此再也不更新, 且只留下一句
    "读回 0 条", 与"向量库被清空"无法区分。
    """
    from app.retrieval import chroma_store as cs

    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect,
    #   本测试由此只在 Milvus 运行时才绿 (环境依赖假失败)。
    #   预置 {"default": True} = 声明"已连接", 短路网络。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    mock_coll = MagicMock()
    mock_coll.query.return_value = []
    fake._get_or_create_collection = MagicMock(return_value=mock_coll)

    fake.get_all("faqs")

    _args, kwargs = mock_coll.query.call_args
    requested = set(kwargs.get("output_fields") or [])
    expected = set(fake._expected_field_names())
    assert requested <= expected, (
        f"get_all 请求了不存在的列 {requested - expected}; "
        f"真实 schema 只有 {expected}"
    )
    assert "document" in requested, "正文列名必须是 document 而不是 text"


def test_chroma_store_delete_by_where_empty():
    """delete_by_where with empty filter expr returns 0."""
    from app.retrieval import chroma_store as cs
    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect,
    #   本测试由此只在 Milvus 运行时才绿 (环境依赖假失败)。
    #   预置 {"default": True} = 声明"已连接", 短路网络。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    mock_coll = MagicMock()
    fake._get_or_create_collection = MagicMock(return_value=mock_coll)
    # empty where → expr None → return 0
    assert fake.delete_by_where("x", {}) == 0
    mock_coll.delete.assert_not_called()


def test_chroma_store_delete_by_where_with_matches():
    """delete_by_where deletes when matches exist."""
    from app.retrieval import chroma_store as cs
    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect,
    #   本测试由此只在 Milvus 运行时才绿 (环境依赖假失败)。
    #   预置 {"default": True} = 声明"已连接", 短路网络。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    mock_coll = MagicMock()
    mock_coll.query.return_value = [{"id": "1"}, {"id": "2"}]
    fake._get_or_create_collection = MagicMock(return_value=mock_coll)
    n = fake.delete_by_where("x", {"k": "v"})
    assert n == 2
    mock_coll.delete.assert_called_once()


def test_chroma_store_delete_by_where_query_fail():
    """delete_by_where returns 0 if pre-delete query fails."""
    from app.retrieval import chroma_store as cs
    fake = cs.ChromaStore.__new__(cs.ChromaStore)
    # ⚠️ 必须是真实 dict 且预置已连接, 不能是 MagicMock:
    #   `_ensure_connection` 用 `alias not in conns` 判断是否需要 connect,
    #   MagicMock 的 __contains__ 恒 False → 会走**真实** pymilvus connect,
    #   本测试由此只在 Milvus 运行时才绿 (环境依赖假失败)。
    #   预置 {"default": True} = 声明"已连接", 短路网络。
    fake._connections = {"default": True}
    fake._utility = MagicMock()
    fake._collection_cache = {}
    mock_coll = MagicMock()
    mock_coll.query.side_effect = RuntimeError("q fail")
    fake._get_or_create_collection = MagicMock(return_value=mock_coll)
    assert fake.delete_by_where("x", {"k": "v"}) == 0
