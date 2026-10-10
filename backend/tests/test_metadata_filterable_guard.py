"""
================================================================
测试: metadata 必须能作为**可过滤字段**存在, 而不是 JSON 字符串 (Milvus)
================================================================

⭐ 2026-10-10 由全真链路 E2E 的删除可见性探针发现的产品缺陷:

    meta_str 字段里存的是**序列化后的 JSON 字符串**:
      {"doc_id": "doc_0926...", "doc_name": "x.md", "team_id": "...", ...}
    而 _to_milvus_filter 生成的是 `doc_id == "doc_0926..."` ——
    Milvus 里根本**不存在名为 doc_id 的列**(它在 JSON 字符串内部)。
    实测: 该 expr 查询 0 行, 而对照的 id 过滤返回 3 行。

    受影响两处, 都不是小事:
      1. delete_by_where(ingest.py:732) —— 删文档时向量块删不掉, 留孤儿块
      2. search(where=...)(graph_rag 权限下推 / entity_linker) ——
         permitted_doc_ids 检索层**纵深防御失效**

为什么这不能用 `like` 糊过去:
    实测只有 `meta_str like "%xxx%"` 能命中, 但它会**误命中**
    (parent_doc_id、正文里恰好出现的同名字符串)。一个会误命中的过滤器
    比没有过滤器更危险 —— 因为它看起来在工作。

本文件守的不变量(无需 Docker, 纯静态契约):
    V1  add_documents 必须把权限字段写成**独立键**(不序列化成 JSON 串)
    V2  _to_milvus_filter 生成的 expr 用的字段名, 必须与 V1 写入的键一致
    V3  过滤表达式**不得**退化成 like 子串(会误命中)

真正的"能不能过滤"由 scripts/dev/probe_dynamic_fields.py 在真 Milvus 上
验证(4/4 通过); 这里守的是**代码契约**, 让下次改动必然撞上它。
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.retrieval.chroma_store import _to_milvus_filter  # noqa: E402

#: 权限相关字段 —— 这些必须可被 where 过滤, 否则权限下推形同虚设。
PERMISSION_FIELDS = ("doc_id", "team_id", "author_id", "security_level", "doc_status")


class TestMetadataIsFilterable:
    def test_add_documents_writes_permission_fields_as_top_level_keys(self):
        """V1: 权限字段必须作为**独立键**写入, 而不是塞进一个 JSON 字符串。

        用源码静态检查而不是 mock: 关键在于"传给 Milvus 的 dict 的顶层
        有没有这些键", 而 mock 只能看到调用参数 —— 那正好够用, 且比
        起一个真 Milvus 快得多。
        """
        from unittest.mock import MagicMock, patch

        from app.retrieval import chroma_store as cs

        store = cs.ChromaStore.__new__(cs.ChromaStore)
        coll = MagicMock()
        store._collection_cache = {"documents": coll}

        metas = [{
            "doc_id": "doc_x",
            "doc_name": "a.md",
            "team_id": "team_default",
            "author_id": "user_1",
            "security_level": "public",
            "doc_status": "published",
            "is_public": True,
        }]
        doc_ids = ["doc_x_chunk_0"]
        with patch.object(cs.embedding_client, "embed_texts", return_value=[[0.1]]):
            store.add_documents(
                collection_name="documents",
                ids=doc_ids,
                documents=["正文"],
                metadatas=metas,
            )

        coll.insert.assert_called_once()
        args = coll.insert.call_args[0][0]
        # ⭐ 形状: **行式** list[dict] (ORM Collection.insert 的形态)。
        #   列式 [ids, docs, embs, strs, {col: [...]}] 会被 Milvus 拒收:
        #   DataNotMatchException "expect 4 list, got 5" —— 那个 dict 形态
        #   是 MilvusClient.insert 的 API, 与 ORM 混用必踩。
        assert isinstance(args, list) and args, "insert 参数应是行式 list[dict]"
        for row in args:
            assert isinstance(row, dict), f"行必须是 dict: {type(row).__name__}"
            assert "meta_str" in row, "meta_str 列被丢掉了 —— 既有读取方会断"
            for f in PERMISSION_FIELDS:
                assert f in row, (
                    f"权限字段 {f} 不在写入行里 —— 它只在 meta_str 的 JSON 串"
                    f"内部, 于是 Milvus 无法用它过滤(实测恒 0 行)。行内容: {row}"
                )
                v = row[f]
                assert v is None or isinstance(v, (str, int, float)), (
                    f"权限字段 {f} 出现非标量 {type(v).__name__} —— "
                    f"Milvus 动态字段不接受 dict/list, 会拒掉整批 insert"
                )
                assert not isinstance(v, bool), (
                    f"权限字段 {f} 是 Python bool —— Milvus 支持不稳, 应转 0/1"
                )

    def test_non_permission_scalar_fields_are_flattened_too(self):
        """⭐ 非权限的标量字段(question/category/tags/priority)也必须摊平。

        曾经的教训: 只摊平一张"权限字段白名单", 结果 seed 的 faqs 集合
        一个字段都没进去 —— 而那些字段(question/category)同样要能被
        where 用到。症状是"documents 修好了, faqs 仍然恒 0 行"。

        所以这里守的是**通用摊平**, 而不是某张名单: 任何标量都要进去。
        """
        from unittest.mock import MagicMock, patch

        from app.retrieval import chroma_store as cs

        store = cs.ChromaStore.__new__(cs.ChromaStore)
        coll = MagicMock()
        store._collection_cache = {"faqs": coll}

        # 故意用**非权限**字段(照抄 seed 的 faqs 结构)
        metas = [{
            "question": "支付回调延迟怎么办?",
            "category": "支付",
            "tags": "支付回调,故障",
            "priority": 1,
            "is_public": True,
        }]
        with patch.object(cs.embedding_client, "embed_texts", return_value=[[0.1]]):
            store.add_documents(
                collection_name="faqs",
                ids=["faq-0"],
                documents=["问题: ... 答案: ..."],
                metadatas=metas,
            )

        rows = coll.insert.call_args[0][0]
        row = rows[0]
        for f in ("question", "category", "tags", "priority"):
            assert f in row, (
                f"非权限标量字段 {f} 没被摊平成动态列 —— 该字段永远无法被 where "
                f"过滤。行内容: {row}"
            )
        # 非标量不该被摊平(存进去会被 Milvus 拒)
        row2_meta = {"a": [1, 2], "b": {"x": 1}}
        flat = cs._flatten_row_metadata(row2_meta)
        assert flat == {}, f"dict/list 不该被摊平(会被 Milvus 拒): {flat}"

    def test_flatten_converts_bool_and_skips_non_scalar(self):
        """摊平规则: bool → 0/1, 标量透传, dict/list/None 跳过。"""
        from app.retrieval.chroma_store import _flatten_row_metadata

        flat = _flatten_row_metadata({
            "flag": True,
            "off": False,
            "n": 42,
            "f": 1.5,
            "s": "x",
            "lst": [1],
            "dct": {"k": 1},
            "nul": None,
        })
        assert flat == {"flag": 1, "off": 0, "n": 42, "f": 1.5, "s": "x"}, flat
        for k in ("lst", "dct", "nul"):
            assert k not in flat, f"{k} 不是标量, 不该被摊平(会被 Milvus 拒)"

    def test_filter_expr_uses_fields_that_are_actually_written(self):
        """V2: where 条件用的字段名, 必须与写入时的键名对得上。

        这是本缺陷的核心形态: 两边各自合理, 合起来永远不命中。
        """
        expr = _to_milvus_filter({"doc_id": "doc_abc"})
        assert expr, "where 条件生成了空表达式"
        assert "doc_id" in expr, f"expr 未引用 doc_id: {expr!r}"
        # 不得退化成 like —— 子串匹配会误命中 parent_doc_id / 正文同名字符串
        assert " like " not in expr.lower(), (
            f"过滤退化成 like 子串匹配: {expr!r} —— 会误命中 parent_doc_id "
            f"等含相同子串的字段, 或正文里恰好出现的字符串"
        )
        assert "like" not in expr.lower(), f"不得使用 like: {expr!r}"

    def test_in_list_filter_also_avoids_like(self):
        """$in 列表(权限下推的实际用法)同样不得退化成 like。"""
        expr = _to_milvus_filter({"doc_id": {"$in": ["a", "b"]}})
        assert expr, "$in 生成了空表达式"
        assert "like" not in expr.lower(), f"$in 退化成 like: {expr!r}"
        assert '"a"' in expr and '"b"' in expr, f"$in 列表内容缺失: {expr!r}"

    def test_permission_fields_are_all_expressible(self):
        """V2b: 每个权限字段都能生成非空表达式(否则等于没过滤)。"""
        for f in PERMISSION_FIELDS:
            expr = _to_milvus_filter({f: "x"})
            assert expr, f"字段 {f} 生成不了表达式 —— 该权限维度等于没过滤"
            assert "like" not in expr.lower(), f"{f} 的表达式退化成 like: {expr!r}"
