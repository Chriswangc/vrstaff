"""
================================================================
模块名: tests/test_vector_store_filterable_guard.py
作用: 向量元数据必须**可过滤**（权限维度落真列 + 过滤字段名与写入列名一致）
级别: 切片 5 · pgvector 世代
================================================================

⭐ 这条守卫的前身是 `test_metadata_filterable_guard.py`，它守的是
  2026-10-10 由全真链路 E2E 的删除可见性探针发现的产品缺陷:

    meta_str 字段里存的是**序列化后的 JSON 字符串**:
      {"doc_id": "doc_0926...", "doc_name": "x.md", "team_id": "...", ...}
    而过滤表达式生成的是 `doc_id == "doc_0926..."` ——
    Milvus 里根本**不存在名为 doc_id 的列**（它在 JSON 字符串内部）。
    实测: 该 expr 查询 0 行, 而对照的 id 过滤返回 3 行。

  受影响两处, 都不是小事:
    1. delete_by_where —— 删文档时向量块删不掉, 留孤儿块
    2. search(where=...) 权限下推 —— permitted_doc_ids 的**纵深防御失效**

为什么这不能用 `like` 糊过去:
  实测只有 `meta_str like "%xxx%"` 能命中, 但它会**误命中**
  （parent_doc_id、正文里恰好出现的同名字符串）。
  一个会误命中的过滤器比没有过滤器更危险 —— 因为它看起来在工作。

⚠️ 切片 5 换了后端 ⇒ 形态变了，**性质没变**:
  Milvus 用"动态列"承载权限字段；PG 侧权限字段是**真列**
  （chunks 表的 doc_id / team_id / author_id / security_level / doc_status …），
  非权限元数据（question/category/tags/priority）进 meta jsonb 兜底。

本文件守的不变量:
    V1  写入路径必须把权限维度放进**真列**（不是塞进 jsonb 兜底）
    V2  过滤表达式用的字段名，必须与 V1 写入的列名一致（两边各自合理、合起来不命中）
    V3  过滤**不得**退化成 like 子串匹配（会误命中）
    V4  非权限元数据必须进 meta 兜底（否则按 category 过滤永远筛不出来）
"""

from __future__ import annotations

from unittest.mock import patch

from app.knowledge.retrieval import vector_store as vs
from app.storage.ports import build_where_clause

#: 权限相关字段 —— 这些必须能被 where 过滤, 否则权限下推形同虚设。
PERMISSION_FIELDS = ("doc_id", "team_id", "author_id", "security_level", "doc_status")


class _SinkCursor:
    def __init__(self, sink: list) -> None:
        self._sink = sink

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def execute(self, sql, params=None):
        self._sink.append(("execute", sql, params))
        return self

    def executemany(self, sql, seq):
        self._sink.append(("executemany", sql, list(seq)))
        return self

    def fetchall(self):
        return []

    def fetchone(self):
        return None


class _SinkConn:
    def __init__(self, sink: list) -> None:
        self._sink = sink

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def cursor(self):
        return _SinkCursor(self._sink)

    def commit(self):
        self._sink.append(("commit", None, None))


class _SinkPool:
    def __init__(self, sink: list) -> None:
        self._sink = sink

    def connection(self):
        return _SinkConn(self._sink)


def _write_one_chunk(meta: dict) -> tuple[list, tuple]:
    """走一次真实写入路径，返回 (SQL, 参数元组)。"""
    sink: list = []
    store = vs.PgVectorStore()
    from app.utils import embedding_client

    with patch.object(vs, "get_pool", return_value=_SinkPool(sink)):
        with patch.object(embedding_client, "embed_texts", return_value=[[0.1]]):
            store.add_documents("it_support", "documents", ["d_chunk_0"], ["正文"], [meta])
    kind, sql, rows = next(item for item in sink if item[0] == "executemany")
    assert kind == "executemany"
    return sql, rows[0]


class TestMetadataIsFilterable:
    def test_permission_fields_are_written_into_real_columns(self):
        """V1: 权限维度必须进**真列**（可索引、可过滤），不是塞进 jsonb 兜底。"""
        meta = {
            "doc_id": "doc_x",
            "doc_name": "a.md",
            "team_id": "team_default",
            "author_id": "user_1",
            "security_level": "public",
            "doc_status": "published",
            "is_public": True,
        }
        sql, params = _write_one_chunk(meta)

        for field in PERMISSION_FIELDS + ("is_public", "doc_name"):
            assert field in sql, (
                f"权限字段 {field} 不在 INSERT 的列清单里 —— 它没落真列, "
                f"于是无法被 where 过滤（历史上就是'恒 0 行'那一族）。SQL: {sql}"
            )

        # 值必须出现在参数里（而不是被序列化进 jsonb）
        assert "doc_x" in params, "doc_id 的值没进参数元组"
        assert True in params, "is_public 的值没进参数元组（原生 boolean）"

        # ⭐ 反过来也成立：权限字段**不得**只躺在 jsonb 兜底里
        #   （历史缺陷形态: 值被序列化进 meta 串, 而过滤用的却是列名 ⇒ 恒 0 行）
        import json

        payload = json.loads(params[-1])
        for field in PERMISSION_FIELDS + ("is_public",):
            assert field not in payload, (
                f"权限字段 {field} 只出现在 jsonb 兜底里 —— 过滤按列名走, "
                f"值却藏在 jsonb 里 ⇒ 恒不命中（那正是 2026-10-10 的缺陷形态）"
            )

    def test_non_permission_metadata_goes_to_jsonb_fallback(self):
        """V4: 非权限元数据（question/category/tags/priority）进 meta 兜底。

        历史上只摊平"权限字段白名单"，结果 seed 的 faqs 一个字段都没进去
        ⇒ 按 category 过滤永远筛不出来。
        """
        meta = {"question": "支付回调延迟怎么办?", "category": "支付", "priority": 1}
        sql, params = _write_one_chunk(meta)
        assert "meta" in sql, "没有 meta 列"
        import json

        payload = json.loads(params[-1])
        assert payload.get("category") == "支付"
        assert payload.get("question") == "支付回调延迟怎么办?"
        assert payload.get("priority") == 1

    def test_filter_expr_uses_fields_that_are_actually_written(self):
        """V2: 过滤用的字段名，必须与写入的列名对得上。

        这是本缺陷的核心形态: 两边各自合理, 合起来永远不命中。
        """
        for field in PERMISSION_FIELDS:
            clause, params = build_where_clause({field: "x"})
            assert clause, f"字段 {field} 生成不了表达式 —— 该权限维度等于没过滤"
            assert field in clause, f"表达式没引用 {field}: {clause!r}"
            assert params == ["x"]

    def test_filter_never_degrades_to_like(self):
        """V3: 过滤**不得**退化成 like 子串匹配（会误命中）。"""
        clause, _ = build_where_clause({"doc_id": "doc_abc"})
        assert "like" not in clause.lower(), (
            f"过滤退化成 like 子串匹配: {clause!r} —— 会误命中 parent_doc_id "
            f"等含相同子串的字段, 或正文里恰好出现的字符串"
        )

    def test_in_list_filter_is_parameterized_and_never_like(self):
        """$in 列表（权限下推的实际用法）必须是 ANY(%s) 且参数化。"""
        clause, params = build_where_clause({"doc_id": {"$in": ["a", "b"]}})
        assert clause == "(doc_id = ANY(%s))"
        assert params == [["a", "b"]]
        assert "like" not in clause.lower()

    def test_permission_fields_are_all_expressible(self):
        """V2b: 每个权限字段都能生成非空表达式（否则等于没过滤）。"""
        for field in PERMISSION_FIELDS:
            clause, _ = build_where_clause({field: "x"})
            assert clause, f"字段 {field} 生成不了表达式 —— 该权限维度等于没过滤"
