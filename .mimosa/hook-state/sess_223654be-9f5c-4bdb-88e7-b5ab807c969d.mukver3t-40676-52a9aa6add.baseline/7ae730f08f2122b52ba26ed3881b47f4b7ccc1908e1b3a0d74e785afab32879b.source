"""
================================================================
模块名: test_ingest_bm25_rebuild_guard.py
作用: 文档导入重建 BM25 索引时, 读不到数据不得覆盖已有索引
级别: L0 单元测试
================================================================

真实 bug (端到端排查时发现):

本机 Milvus 处于 "collection not loaded" 状态时导入文档,
`_rebuild_bm25` 里两个 `get_all` 都抛异常 → entries 为空,
但旧代码照样 `index.build([])` + `save()`,
把生产路径上的索引覆盖成 **42 字节的空索引**, 还打印 "重建完成: 0 条文档"。

后果极其反直觉: **用户导入一份文档, 反而把原本能用的关键词检索整条腿打断**。
错误码/工单号全召不回, 而且没有任何报错 —— BM25 只是"无结果",
降级链会把它当成"正常无命中"(见 graph_rag 的 failed_paths 设计)。

判别特征: 索引文件从 69978 字节 (有内容) 变成 42 字节 (空 pickle)。
"""

import logging

import pytest
from app.ingestion import ingest as ing
from app.retrieval.bm25 import BM25Index


class _StoreAllRaises:
    def get_all(self, collection):
        raise RuntimeError("collection not loaded")


class _StoreOK:
    def get_all(self, collection):
        return [{"id": "faq-1", "text": "支付网关限流默认 1000 QPS"}]


class _StoreEmpty:
    def get_all(self, collection):
        return []


def _seed_existing_index(tmp_path):
    """在临时路径预置一个**有效**索引, 用来验证它有没有被覆盖"""
    path = tmp_path / "bm25.pkl"
    idx = BM25Index()
    idx.build([{"id": "faq-1", "text": "支付网关限流默认 1000 QPS"}])
    idx.save(str(path))
    return path


class TestRebuildNeverOverwritesWithEmpty:
    def test_store_failure_keeps_existing_index(self, tmp_path, monkeypatch, caplog):
        """
        ⭐ 核心断言: 读回失败时**原索引必须原封不动**。
        这条守的是"用户导入文档不会把检索弄坏"。
        """
        path = _seed_existing_index(tmp_path)
        before = path.stat().st_size
        assert before > 42, "前置索引应是有内容的"

        monkeypatch.setattr(ing, "get_chroma_store", lambda: _StoreAllRaises())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        with caplog.at_level(logging.ERROR, logger="app.ingestion.ingest"):
            ing._rebuild_bm25()

        assert path.stat().st_size == before, "索引被改动了 —— 读不到数据时不得覆盖"
        loaded = BM25Index.load(str(path))
        assert loaded.ids == ["faq-1"], "原有内容必须保留"

    def test_empty_read_keeps_existing_index(self, tmp_path, monkeypatch):
        """读到 0 条 (向量库被清空等) 同样不得覆盖"""
        path = _seed_existing_index(tmp_path)
        before = path.stat().st_size
        monkeypatch.setattr(ing, "get_chroma_store", lambda: _StoreEmpty())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        ing._rebuild_bm25()
        assert path.stat().st_size == before

    def test_failure_is_logged_not_silent(self, tmp_path, monkeypatch, caplog):
        """中止必须留 ERROR 记录, 否则就成了无声的数据损坏"""
        path = _seed_existing_index(tmp_path)
        monkeypatch.setattr(ing, "get_chroma_store", lambda: _StoreAllRaises())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        with caplog.at_level(logging.ERROR, logger="app.ingestion.ingest"):
            ing._rebuild_bm25()
        assert any("BM25 重建中止" in r.getMessage() for r in caplog.records), \
            "中止必须报 ERROR, 不能只 print"


class TestRebuildStillWorksNormally:
    def test_successful_rebuild_replaces_index(self, tmp_path, monkeypatch):
        """正常路径不受影响: 有数据就真的重建并覆盖"""
        path = tmp_path / "bm25.pkl"
        path.write_bytes(b"x" * 9999)  # 故意写个大文件, 确保被替换
        monkeypatch.setattr(ing, "get_chroma_store", lambda: _StoreOK())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        ing._rebuild_bm25()
        loaded = BM25Index.load(str(path))
        assert loaded.ids, "正常重建应写入内容"
        assert path.stat().st_size < 9999, "旧内容应被替换"

    def test_partial_failure_still_rebuilds_with_what_we_got(
        self, tmp_path, monkeypatch
    ):
        """
        ⭐ 一路成功一路失败时**仍要重建** —— 用已读到的部分。
        只有"一条都没读到"才中止: 那才是真正的数据缺失。
        """

        class _StorePartial:
            def get_all(self, collection):
                if collection == "faqs":
                    return [{"id": "faq-1", "text": "支付网关限流 1000 QPS"}]
                raise RuntimeError("documents collection not loaded")

        path = _seed_existing_index(tmp_path)
        monkeypatch.setattr(ing, "get_chroma_store", lambda: _StorePartial())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        ing._rebuild_bm25()
        loaded = BM25Index.load(str(path))
        assert loaded.ids, "读到部分数据时仍应写入"


class TestNoPrintInRebuild:
    def test_uses_logger(self, monkeypatch, tmp_path):
        """print 不受日志级别控制、无法被采集 —— 统一用 logger"""
        import inspect

        src = inspect.getsource(ing._rebuild_bm25)
        assert "print(" not in src, "重建路径应使用 logger 而非 print"
