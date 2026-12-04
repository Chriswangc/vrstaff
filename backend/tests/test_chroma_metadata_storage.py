"""
================================================================
测试: chroma_store.py + ingestion — 修复 metadata 不持久化 (P0-09)
================================================================
对应审查报告 Cody §C-09 + Archi §A-09:
  - backend/app/retrieval/chroma_store.py:106-122 add_documents 注释自承
    "不持久化 metadata" — where 过滤形同虚设, 权限双保险失效
  - backend/app/ingestion/ingest.py:243-246 写入 metadatas 仅 doc_id/doc_name/chunk_index,
    缺 author_id/team_id/is_public/security_level/read_deny_user
目标:
  1. add_documents 接受 metadatas 并持久化到 Milvus 动态字段
  2. ingest.py 写入完整权限元数据 (5 个字段)
  3. Milvus schema 启用 enable_dynamic_field
================================================================
"""

import json
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: add_documents 写入 metadata
# ============================================================

def test_add_documents_accepts_metadata():
    """add_documents 必须接受 metadatas 参数并传递给 coll.insert"""
    from app.retrieval.chroma_store import ChromaStore
    from app.utils import embedding_client as local_embedder

    store = ChromaStore.__new__(ChromaStore)  # 跳过 __init__
    store._collection_cache = {}

    mock_coll = MagicMock()
    store._collection_cache["test"] = mock_coll

    # mock 嵌入避免 sentence_transformers 依赖
    with patch.object(local_embedder, "embed_texts", return_value=[[0.1, 0.2]] * 2):
        store.add_documents(
            collection_name="test",
            ids=["id1", "id2"],
            documents=["doc1", "doc2"],
            metadatas=[
                {"author_id": "u1", "team_id": "team_a", "is_public": True},
                {"author_id": "u2", "team_id": "team_b", "is_public": False},
            ],
        )

    # 验证 insert 被调用
    mock_coll.insert.assert_called_once()
    call_args = mock_coll.insert.call_args.args[0]
    # ⭐ 2026-10-10 契约变更: 参数从**列式 4 列**改为**行式 list[dict]**。
    #   原因见 tests/test_metadata_filterable_guard.py:
    #   meta_str 里的 JSON 串**无法被 Milvus 过滤**(JSON 路径函数只对 JSON
    #   类型字段有效, 对 VARCHAR 全部 cannot parse expression), 于是
    #   delete_by_where 与 permitted_doc_ids 权限下推恒不命中(实测 0 行)。
    #   行式 dict 让权限字段借 enable_dynamic_field 成为**可过滤的真实列**。
    #   (列式末位塞 {col: [...]} 会被拒: "expect 4 list, got 5")
    assert isinstance(call_args, list) and len(call_args) == 2, (
        f"insert 应是 2 行的行式 list[dict], 实际 {type(call_args).__name__}"
    )
    for row in call_args:
        assert isinstance(row, dict)
        # meta_str 保留(向后兼容既有读取方)
        parsed = json.loads(row["meta_str"])
        assert isinstance(parsed, dict)
        # 权限字段是**顶层键**, 于是可被 where 过滤
        assert row["team_id"] == parsed["team_id"]
        assert row["author_id"] == parsed["author_id"]
        # bool 必须转 0/1(与 _to_milvus_filter 侧生成 0/1 保持一致)
        assert isinstance(row["is_public"], int) and not isinstance(
            row["is_public"], bool
        ), f"is_public 应为 int 0/1, 实际 {row['is_public']!r}"

    rows = call_args
    parsed_0 = json.loads(rows[0]["meta_str"])
    assert parsed_0["author_id"] == "u1"
    assert parsed_0["team_id"] == "team_a"
    assert parsed_0["is_public"] is True
    assert rows[1]["team_id"] == "team_b"


def test_add_documents_without_metadata_backward_compatible():
    """add_documents(metadatas=None) 应仍可工作 (向后兼容)"""
    from app.retrieval.chroma_store import ChromaStore
    from app.utils import embedding_client as local_embedder

    store = ChromaStore.__new__(ChromaStore)
    store._collection_cache = {}

    mock_coll = MagicMock()
    store._collection_cache["test"] = mock_coll

    with patch.object(local_embedder, "embed_texts", return_value=[[0.1, 0.2]]):
        store.add_documents(
            collection_name="test",
            ids=["id1"],
            documents=["doc1"],
            # metadatas 缺省 (None)
        )

    # insert 应被调用, 但只有 3 列 (无 meta)
    mock_coll.insert.assert_called_once()
    call_args = mock_coll.insert.call_args.args[0]
    assert len(call_args) == 3, f"无 metadata 时应只插入 3 列, 实际: {len(call_args)}"


def test_add_documents_metadata_length_mismatch_raises_safely():
    """metadatas 长度不匹配 ids 时降级 (不抛错, 仅写入核心字段)"""
    from app.retrieval.chroma_store import ChromaStore
    from app.utils import embedding_client as local_embedder

    store = ChromaStore.__new__(ChromaStore)
    store._collection_cache = {}

    mock_coll = MagicMock()
    store._collection_cache["test"] = mock_coll

    with patch.object(local_embedder, "embed_texts", return_value=[[0.1, 0.2]] * 2):
        store.add_documents(
            collection_name="test",
            ids=["id1", "id2"],
            documents=["doc1", "doc2"],
            metadatas=[{"author_id": "u1"}],  # 长度不匹配
        )

    # 降级: 仅写核心字段 (3 列), 不抛错
    mock_coll.insert.assert_called_once()
    call_args = mock_coll.insert.call_args.args[0]
    assert len(call_args) == 3, "长度不匹配应降级而非抛错"


# ============================================================
# T2: Milvus schema 启用动态字段
# ============================================================

def test_schema_uses_dynamic_field():
    """新建 collection 时 schema 必须启用 enable_dynamic_field=True"""
    from app.retrieval.chroma_store import ChromaStore

    store = ChromaStore.__new__(ChromaStore)
    store._collection_cache = {}
    store._utility = MagicMock()
    # 预置"已连接"短路 _ensure_connection, 否则它走真实 pymilvus connect,
    # 测试只在 Milvus 运行时才绿 (与 test_chroma_store.py 的 fake 同款修正)
    store._connections = {"default": True}

    # patch pymilvus.Collection (在 chroma_store._get_or_create_collection 内部 import)
    with patch("pymilvus.Collection") as mock_Collection:
        store._utility.has_collection.return_value = False
        mock_coll_inst = MagicMock()
        mock_Collection.return_value = mock_coll_inst

        store._get_or_create_collection("test_dyn")

        # 检查 schema 参数 (传给了 pymilvus.Collection(name, schema=...))
        call_kwargs = mock_Collection.call_args.kwargs
        schema = call_kwargs["schema"]
        assert schema.enable_dynamic_field is True, \
            f"Milvus schema 必须启用 enable_dynamic_field=True, 实际: {schema.enable_dynamic_field}"


# ============================================================
# T3: ChromaStore 存储层接受并保留 metadata
# ============================================================
#
# ⚠️ 范围更正（本用例曾经名不副实）:
#   原名 test_ingest_writes_full_permission_metadata + docstring 声称验证
#   run_ingest, 实际在测试体里**手搓** metadatas 直接喂 store.add_documents,
#   run_ingest 一次都没调用。它证明的只是"ChromaStore 收到 metadata 不丢",
#   **不证明生产路径会传** —— 而生产路径曾一个权限字段都不传（S1 缺陷）。
#   这正是 AGENTS.md 约定 #14「替身比生产更宽容 = 假绿」的典型。
#
#   现拆成两个测试，各守各的 seam:
#     · 本用例 → 存储层：metadata → meta_str JSON 的序列化正确（仍有价值）
#     · tests/test_ingest_permission_metadata.py → 生产路径：真的调 run_ingest
#       并断言它转发出去的 metadatas


def test_chroma_store_preserves_metadata_on_write():
    """存储层: ChromaStore 收到完整 metadata 时应原样序列化进 meta_str"""
    from unittest.mock import MagicMock, patch

    metadatas_full = [
        {
            "doc_id": "doc_abc",
            "doc_name": "测试文档.pdf",
            "chunk_index": i,
            "author_id": "user_1",  # P0-09 新增
            "team_id": "team_alpha",  # P0-09 新增
            "is_public": True,  # P0-09 新增
            "doc_status": "published",
            "security_level": "internal",  # P0-09 新增
            "read_deny_user": [],  # P0-09 新增
        }
        for i in range(2)
    ]

    # 直接调用 add_documents 验证 ChromaStore 接受并写入
    from app.retrieval.chroma_store import ChromaStore
    from app.utils import embedding_client as local_embedder

    store = ChromaStore.__new__(ChromaStore)
    store._collection_cache = {"documents": MagicMock()}

    with patch.object(local_embedder, "embed_texts", return_value=[[0.1, 0.2]] * 2):
        store.add_documents(
            collection_name="documents",
            ids=["doc_abc_chunk_0", "doc_abc_chunk_1"],
            documents=["chunk 1", "chunk 2"],
            metadatas=metadatas_full,
        )

    mock_coll = store._collection_cache["documents"]
    call_args = mock_coll.insert.call_args.args[0]
    # ⭐ 2026-10-10: insert 改为**行式 list[dict]**(见上面
    #   test_add_documents_accepts_metadata 的注释), 所以 meta_str 从
    #   `call_args[3]`(列式的第 4 列)改成**每行的 meta_str 键**。
    #   这里验证的意图不变: metadata 的**全部权限字段**必须完整持久化。
    for i, row in enumerate(call_args):
        meta = json.loads(row["meta_str"])
        assert meta["author_id"] == "user_1", f"chunk {i} 缺 author_id"
        assert meta["team_id"] == "team_alpha", f"chunk {i} 缺 team_id"
        assert meta["is_public"] is True, f"chunk {i} 缺 is_public"
        assert meta["doc_status"] == "published", f"chunk {i} 缺 doc_status"
        assert meta["security_level"] == "internal", f"chunk {i} 缺 security_level"
        assert meta["read_deny_user"] == []
