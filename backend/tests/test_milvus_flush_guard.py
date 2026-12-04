"""
================================================================
测试: add_documents 必须在 insert 之后 flush（Milvus 可见性守卫）
================================================================

⭐ 这是 2026-10-10 由**全真链路 E2E** 抓出的真实产品缺陷:

    文档摄取一路 status=ok、chunk_count>0、导入日志一切正常,
    但检索永远召不回 —— 直接问 Milvus: `documents` row_count = 0。

    根因: Milvus 的 `insert()` 是**异步持久化**, 数据先进 WAL/sealgment,
    推进可见性要 `flush()`。而 insert **本身不抛错**, 所以摄取那条
    "成功"的路径完全看不出问题。

    定位证据: backend/scripts/dev/probe_milvus_flush.py 的对照实验 ——
    同一个 insert, 补 flush 的集合 row_count=1, 不补的恒为 0。

为什么这条守卫放**进程内**(而不是只靠 E2E):
    能抓它的 E2E 需要 Docker 里跑着 Milvus, CI 上大部分时候没有。
    而这条缺陷的本质是"**调用序列**漏了一步", 用 mock 就能断 ——
    比 E2E 更轻、更早, 且**每次 PR 都会跑**。

它守的不变量:
    V1  insert 之后必须有 flush (否则数据写了但查不到)
    V2  flush 失败必须**抛出去**, 不能静默吞 —— 否则又回到原症状
================================================================
"""

import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.retrieval import chroma_store as cs  # noqa: E402


def _store_with_mock_collection():
    """构造一个 ChromaStore, 把目标集合换成 MagicMock。"""
    store = cs.ChromaStore.__new__(cs.ChromaStore)
    store._collection_cache = {"documents": MagicMock()}
    return store, store._collection_cache["documents"]


class TestAddDocumentsFlush:
    def test_insert_is_followed_by_flush(self):
        """V1: insert 之后必须 flush —— 这是数据可见性的唯一保证。"""
        store, coll = _store_with_mock_collection()

        with patch.object(cs.embedding_client, "embed_texts", return_value=[[0.1]] * 2):
            store.add_documents(
                collection_name="documents",
                ids=["a_chunk_0", "a_chunk_1"],
                documents=["t1", "t2"],
                metadatas=[{"doc_id": "a"}, {"doc_id": "a"}],
            )

        coll.insert.assert_called_once()
        # ⚠️ 核心断言: flush 被调用了。
        #   删掉 chroma_store.py 里那句 flush, 这条立刻红。
        coll.flush.assert_called_once_with()

    def test_flush_failure_propagates(self):
        """V2: flush 失败必须抛出, 不能静默吞掉。

        静默吞 = 摄取报成功、检索查不到 —— 也就是这个缺陷本身。
        降级必须可观测(约定 #14), 而这里更进一步: 可观测还不够,
        它是**正确性问题**, 所以要冒泡给调用方(run_ingest 会记 error)。
        """
        store, coll = _store_with_mock_collection()
        coll.flush.side_effect = RuntimeError("flush boom")

        with patch.object(cs.embedding_client, "embed_texts", return_value=[[0.1]]):
            try:
                store.add_documents(
                    collection_name="documents",
                    ids=["a_chunk_0"],
                    documents=["t1"],
                    metadatas=[{"doc_id": "a"}],
                )
            except RuntimeError as e:
                assert "flush boom" in str(e)
            else:
                raise AssertionError(
                    "flush 失败被静默吞掉了 —— 摄取会报成功而检索查不到, "
                    "这正是 2026-10-10 定位到的那个缺陷"
                )

    def test_flush_also_called_without_metadata(self):
        """metadatas=None 的向后兼容分支同样要 flush。

        漏掉这一条 = "老格式文档能写进去但查不到", 而新格式正常 ——
        这种分叉极难在集成层面被发现。
        """
        store, coll = _store_with_mock_collection()

        with patch.object(cs.embedding_client, "embed_texts", return_value=[[0.1]]):
            store.add_documents(
                collection_name="documents",
                ids=["a_chunk_0"],
                documents=["t1"],
                metadatas=None,
            )

        coll.flush.assert_called_once_with()
