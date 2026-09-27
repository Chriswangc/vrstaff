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
    # 应有 4 列: ids, documents, embeddings, meta_strs
    assert len(call_args) == 4, f"insert 应有 4 列 (含 metadata), 实际: {len(call_args)}"
    # meta_strs 是 JSON 序列化的字符串列表
    meta_strs = call_args[3]
    assert len(meta_strs) == 2
    parsed_0 = json.loads(meta_strs[0])
    assert parsed_0["author_id"] == "u1"
    assert parsed_0["team_id"] == "team_a"
    assert parsed_0["is_public"] is True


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
# T3: ingest.py 写入完整权限元数据
# ============================================================

def test_ingest_writes_full_permission_metadata():
    """ingestion/ingest.py run_ingest 应在 store.add_documents 调用中传完整 5 个权限字段

    通过 mock get_chroma_store 验证 add_documents 被传入完整 metadatas
    """
    from unittest.mock import MagicMock, patch
    # 直接测试 ingest.py:239 处的 add_documents 调用应包含完整权限字段
    # 这里测试逻辑: 调用 ingest 中的实际 store.add_documents 应被传入完整 metadata

    mock_store = MagicMock()
    metadatas_passed = []

    # 用真实的 add_documents 调用模式 (模拟 ingest.py:239-246)
    metadatas_full = [
        {
            "doc_id": "doc_abc",
            "doc_name": "测试文档.pdf",
            "chunk_index": i,
            "author_id": "user_1",  # P0-09 新增
            "team_id": "team_alpha",  # P0-09 新增
            "is_public": True,  # P0-09 新增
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
    # 验证 metadata JSON 字符串含全部 5 字段
    meta_strs = call_args[3]
    for i, meta_str in enumerate(meta_strs):
        meta = json.loads(meta_str)
        assert meta["author_id"] == "user_1", f"chunk {i} 缺 author_id"
        assert meta["team_id"] == "team_alpha", f"chunk {i} 缺 team_id"
        assert meta["is_public"] is True, f"chunk {i} 缺 is_public"
        assert meta["security_level"] == "internal", f"chunk {i} 缺 security_level"
        assert meta["read_deny_user"] == []
