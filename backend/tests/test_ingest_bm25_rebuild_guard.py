"""
================================================================
模块名: test_ingest_bm25_rebuild_guard.py
作用: 文档导入重建 BM25 索引时, 读不到数据不得覆盖已有索引
级别: L0 单元测试
================================================================

背景（切片 5 后的新契约）
----------------------------------------------------------------
本文件守的是**新向量契约**下的不变式: `_rebuild_bm25` 从向量库读回
**用户文档**与 **FAQ** 两类语料（`(pack_id, collection)` 两列定位）,
读失败 / 读空时**绝不覆盖**已有 BM25 索引。

旧契约退役的原因: 集合名是拼出来的（`<pack>__user_documents`）, 写读口径
不一致; 新契约统一成两列定位, 但"读回失败 ⇒ 覆盖成空索引"这个坑
**与后端无关**（PG 不可用、连接池断了、迁移没跑, 症状一样）⇒ 这条守卫
在 pgvector 下依然成立, 只需把替身换成新形状。

⚠️ 替身形状（不许比生产更宽容）:
    生产 `get_all(pack_id, collection)` 返回**行式** list[dict]:
    `{"id", "document", "distance", "metadata"}` —— 正文键是 **document**
    （旧 Chroma 的 `text` 已退役）。替身只回生产点名的字段。

真实 bug (端到端排查时发现):

本机向量库处于 "collection not loaded" 状态时导入文档,
`_rebuild_bm25` 里两个 `get_all` 都抛异常 → entries 为空,
但旧代码照样 `index.build([])` + `save()`,
把生产路径上的索引覆盖成 **42 字节的空索引**, 还打印 "重建完成: 0 条文档"。

后果极其反直觉: **用户导入一份文档, 反而把原本能用的关键词检索整条腿打断**。
错误码/工单号全召不回, 而且没有任何报错 —— BM25 只是"无结果",
降级链会把它当成"正常无命中"(见 graph_rag 的 failed_paths 设计)。

判别特征: 索引文件从 69978 字节 (有内容) 变成 42 字节 (空 pickle)。
"""

import logging

from app.knowledge.ingestion import ingest as ing
from app.knowledge.retrieval.bm25 import BM25Index
from app.storage.ports import COLLECTION_FAQS, COLLECTION_USER_DOCUMENTS


def _row(row_id: str, text: str, doc_name: str = "") -> dict:
    """构造一行**行式**向量结果（生产 `get_all` 的形状）。

    ⚠️ 正文键是 `document`（不是旧契约的 `text`）—— 生产
    `_rebuild_bm25` 读的就是 `doc.get("document")`。
    """
    return {
        "id": row_id,
        "document": text,
        "distance": 0.0,
        "metadata": {"doc_id": row_id, "doc_name": doc_name},
    }


class _StoreAllRaises:
    """两路都读失败（向量库不可达 / 迁移没跑）。"""

    def get_all(self, pack_id, collection):
        raise RuntimeError("collection not loaded")


class _StoreOK:
    """两路都读得到。"""

    def get_all(self, pack_id, collection):
        return [_row("faq-1", "支付网关限流默认 1000 QPS")]


class _StoreEmpty:
    """两路都读到 0 行（向量库被清空）。"""

    def get_all(self, pack_id, collection):
        return []


class _StorePartial:
    """faqs 正常、用户文档读失败 —— 「部分失败」的现场。"""

    def get_all(self, pack_id, collection):
        if collection == COLLECTION_FAQS:
            return [_row("faq-1", "支付网关限流 1000 QPS")]
        raise RuntimeError("user_documents collection not loaded")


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

        monkeypatch.setattr(ing, "get_vector_store", lambda: _StoreAllRaises())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        with caplog.at_level(logging.ERROR, logger="app.knowledge.ingestion.ingest"):
            ing._rebuild_bm25()

        assert path.stat().st_size == before, "索引被改动了 —— 读不到数据时不得覆盖"
        loaded = BM25Index.load(str(path))
        assert loaded.ids == ["faq-1"], "原有内容必须保留"

    def test_empty_read_keeps_existing_index(self, tmp_path, monkeypatch):
        """读到 0 条 (向量库被清空等) 同样不得覆盖"""
        path = _seed_existing_index(tmp_path)
        before = path.stat().st_size
        monkeypatch.setattr(ing, "get_vector_store", lambda: _StoreEmpty())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        ing._rebuild_bm25()
        assert path.stat().st_size == before

    def test_failure_is_logged_not_silent(self, tmp_path, monkeypatch, caplog):
        """中止必须留 ERROR 记录, 否则就成了无声的数据损坏"""
        path = _seed_existing_index(tmp_path)
        monkeypatch.setattr(ing, "get_vector_store", lambda: _StoreAllRaises())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        with caplog.at_level(logging.ERROR, logger="app.knowledge.ingestion.ingest"):
            ing._rebuild_bm25()
        assert any("BM25 重建中止" in r.getMessage() for r in caplog.records), \
            "中止必须报 ERROR, 不能只 print"


class TestRebuildStillWorksNormally:
    def test_successful_rebuild_replaces_index(self, tmp_path, monkeypatch):
        """正常路径不受影响: 有数据就真的重建并覆盖"""
        path = tmp_path / "bm25.pkl"
        path.write_bytes(b"x" * 9999)  # 故意写个大文件, 确保被替换
        monkeypatch.setattr(ing, "get_vector_store", lambda: _StoreOK())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        ing._rebuild_bm25()
        loaded = BM25Index.load(str(path))
        assert loaded.ids, "正常重建应写入内容"
        assert path.stat().st_size < 9999, "旧内容应被替换"

    def test_partial_failure_keeps_existing_index(self, tmp_path, monkeypatch, caplog):
        """
        ⚠️ 语义修订 (2026-12-05 评审修复, P1): 一路成功一路失败时**中止**, 保留原索引。

        这条守卫此前断言的是相反的行为 ——「仍要重建, 用已读到的部分; 只有一条都没
        读到才中止」。但缺了一整个集合同样是真正的数据缺失: faqs 读失败 ⇒ 116 条
        FAQ 从关键词检索里消失; documents 读失败 ⇒ 所有已导入文档都搜不到。
        触发重建的恰恰是「导入 / 删除文档」—— 用户导入一份文档, 反而让另一类内容
        整个从关键词检索里消失, 这正是本文件开头那个 bug 的翻版。
        保留旧索引的代价只是「新文档暂不支持关键词检索」, 下次重建成功即恢复。

        能红证明: 把 _rebuild_bm25 里的「failed ⇒ return」去掉 → 本测试红。
        """
        path = _seed_existing_index(tmp_path)
        before = path.stat().st_size
        with caplog.at_level(logging.ERROR, logger="app.knowledge.ingestion.ingest"):
            monkeypatch.setattr(ing, "get_vector_store", lambda: _StorePartial())
            monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
            ing._rebuild_bm25()

        assert path.stat().st_size == before, "读失败了一路却重建了 —— 索引被残缺数据覆盖"
        assert BM25Index.load(str(path)).ids == ["faq-1"], "原有内容必须保留"
        assert any("BM25 重建中止" in r.getMessage()
                   and COLLECTION_USER_DOCUMENTS in r.getMessage()
                   for r in caplog.records), "中止必须报 ERROR, 并点名是哪个集合读失败"

    def test_legitimately_empty_collection_is_not_a_failure(self, tmp_path, monkeypatch):
        """「集合本来就是空的」(0 行、无异常) 不是失败: 另一路的数据照常重建。

        正向对照 —— 防线 0 只认「读失败」, 不许把空集合也当成失败而永不更新。
        """
        path = _seed_existing_index(tmp_path)

        class _StoreOneEmpty:
            def get_all(self, pack_id, collection):
                if collection == COLLECTION_USER_DOCUMENTS:
                    return []  # 还没人导入过文档
                return [_row("faq-1", "支付网关限流 1000 QPS"),
                        _row("faq-2", "退款多久到账")]

        monkeypatch.setattr(ing, "get_vector_store", lambda: _StoreOneEmpty())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        ing._rebuild_bm25()

        assert BM25Index.load(str(path)).ids == ["faq-1", "faq-2"], "空集合不该阻止重建"


class TestRebuildInvalidatesProcessCache:
    """
    ⚠️ "写进磁盘" ≠ "本进程读得到"。

    get_bm25() 把索引缓存在模块级 `_bm25_index`, 导入流水线重建索引后
    若不失效, 本进程仍拿着重建前的旧对象 —— 用户刚导入的文档召不回,
    要重启后端才生效。表现为"导入成功了但检索不到", 且没有任何报错
    (BM25 只是"无结果", 会被降级链当成正常未命中)。
    """

    def test_rebuild_invalidates_cache(self, tmp_path, monkeypatch):
        from app.knowledge.retrieval import bm25 as bm25_mod

        path = _seed_existing_index(tmp_path)
        monkeypatch.setattr(ing, "get_vector_store", lambda: _StoreOK())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))
        monkeypatch.setattr(bm25_mod.settings, "BM25_INDEX_PATH", str(path))

        # 先让缓存里躺着一个"旧索引"
        bm25_mod.invalidate_bm25_cache()
        assert bm25_mod._bm25_index is None

        ing._rebuild_bm25()

        assert bm25_mod._bm25_index is None, (
            "重建后必须清掉进程内缓存, 否则新导入的文档在本次运行中召不回"
        )

    def test_invalidate_is_idempotent(self):
        from app.knowledge.retrieval import bm25 as bm25_mod

        bm25_mod.invalidate_bm25_cache()
        bm25_mod.invalidate_bm25_cache()
        assert bm25_mod._bm25_index is None


class TestRebuildVerifiesArtifact:
    """
    ⚠️ "save 没抛异常" ≠ "索引可读且非空"。磁盘满、路径不可写、序列化异常
    都可能留下一个能 load 但内容为空的文件 —— 而 BM25 无结果会被降级链
    当成"正常未命中", 于是又是一次无声的数据损坏。
    """

    def test_readback_failure_is_logged(self, tmp_path, monkeypatch, caplog):
        path = _seed_existing_index(tmp_path)
        monkeypatch.setattr(ing, "get_vector_store", lambda: _StoreOK())
        monkeypatch.setattr(ing.settings, "BM25_INDEX_PATH", str(path))

        # 让回读校验拿到空索引: save 之后 load 返回空的
        real_load = ing.BM25Index.load

        def _empty_load(p):
            idx = real_load(p)
            idx.ids = []
            return idx

        monkeypatch.setattr(ing.BM25Index, "load", staticmethod(_empty_load))

        with caplog.at_level(logging.ERROR, logger="app.knowledge.ingestion.ingest"):
            ing._rebuild_bm25()

        assert any("回读校验失败" in r.getMessage() for r in caplog.records), \
            "产物回读校验失败必须报 ERROR, 不能只写完就宣布成功"


class TestNoPrintInRebuild:
    def test_uses_logger(self, monkeypatch, tmp_path):
        """print 不受日志级别控制、无法被采集 —— 统一用 logger"""
        import inspect

        src = inspect.getsource(ing._rebuild_bm25)
        assert "print(" not in src, "重建路径应使用 logger 而非 print"
