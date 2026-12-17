"""
================================================================
模块名: tests/test_vector_store_visibility_guard.py
作用: 向量写入的**可见性与失败冒泡**守卫（切片 5 · pgvector 世代）
================================================================

⭐ 这条守卫的前身是 `test_milvus_flush_guard.py`，它守的是 2026-10-10 由
  全真链路 E2E 抓出的真实产品缺陷:

    文档摄取一路 status=ok、chunk_count>0、导入日志一切正常,
    但检索永远召不回 —— 直接问 Milvus: `documents` row_count = 0。

  根因: Milvus 的 `insert()` 是**异步持久化**（先进 WAL/sealgment），
  推进可见性要 `flush()`。而 insert **本身不抛错**，所以摄取那条
  "成功"的路径完全看不出问题。

⚠️ 切片 5 换了后端 ⇒ "flush" 这个动作**不存在了**:
  PG 的可见性由**事务提交**保证（提交即可见，不需要额外一步）。
  ⇒ 守卫的**性质**（写入即可见 / 失败必须冒泡）**继续存在**，
    但它的**形态**从"有没有调 flush"变成"有没有提交事务 / 有没有吞异常"。

本文件守的不变量:
    V1  写入路径**必须提交事务**（提交 = 可见；不提交 = 数据看不见）
    V2  写入失败必须**抛出去**，不能静默吞 —— 否则又回到原症状
        （摄取报成功、检索查不到）
    V3  同一 id 重复写入必须**覆盖**而不是追加
        （Milvus 的 insert 是追加 ⇒ 每跑一次 seed FAQ 就翻倍；
         PG 侧靠 ON CONFLICT DO UPDATE 天然免疫）

⚠️ 替身纪律：替身只回生产点名的东西，不做"什么都返回"的宽松假货。
  （若替身比生产宽容，生产忘了提交也会绿 ⇒ 假绿。）
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from app.knowledge.retrieval import vector_store as vs


class _FakeCursor:
    """记录所有 SQL 调用的假游标。"""

    def __init__(self, sink: list, *, fail_on: str | None = None) -> None:
        self._sink = sink
        self._fail_on = fail_on
        self.rowcount = 1

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def execute(self, sql, params=None):
        self._sink.append(("execute", sql, params))
        if self._fail_on and self._fail_on in sql:
            raise RuntimeError("insert boom")
        return self

    def executemany(self, sql, seq):
        rows = list(seq)
        self._sink.append(("executemany", sql, rows))
        if self._fail_on and self._fail_on in sql:
            raise RuntimeError("insert boom")
        return self

    def fetchall(self):
        return []

    def fetchone(self):
        return None


class _FakeConn:
    def __init__(self, sink: list, *, fail_on: str | None = None) -> None:
        self._sink = sink
        self._fail_on = fail_on

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self._sink, fail_on=self._fail_on)

    def commit(self) -> None:
        self._sink.append(("commit", None, None))


class _FakePool:
    def __init__(self, sink: list, *, fail_on: str | None = None) -> None:
        self._sink = sink
        self._fail_on = fail_on

    def connection(self) -> _FakeConn:
        return _FakeConn(self._sink, fail_on=self._fail_on)


def _store_with_fake_pool(*, fail_on: str | None = None) -> tuple[vs.PgVectorStore, list]:
    sink: list = []
    store = vs.PgVectorStore()
    fake_pool = _FakePool(sink, fail_on=fail_on)
    patcher = patch.object(vs, "get_pool", return_value=fake_pool)
    patcher.start()
    return store, sink, patcher


def _add(store: vs.PgVectorStore) -> None:
    store.add_documents(
        "it_support",
        "documents",
        ["a_chunk_0", "a_chunk_1"],
        ["正文1", "正文2"],
        [{"doc_id": "a", "doc_name": "甲"}, {"doc_id": "a", "doc_name": "甲"}],
    )


class TestWriteVisibility:
    def test_write_commits_the_transaction(self):
        """V1: 写入必须**提交事务** —— 提交即可见（PG 没有 flush 这一步）。"""
        store, sink, patcher = _store_with_fake_pool()
        from unittest.mock import patch as _patch

        from app.utils import embedding_client

        try:
            with _patch.object(embedding_client, "embed_texts", return_value=[[0.1], [0.1]]):
                _add(store)
        finally:
            patcher.stop()

        assert any(kind == "commit" for kind, _, _ in sink), (
            "写入路径没有提交事务 —— 数据写得进去但**别人看不见**（"
            "这正是 Milvus 时代'写进去了但搜不到'那个缺陷的 PG 版）"
        )

    def test_write_failure_propagates(self):
        """V2: 写入失败必须抛出，不能静默吞掉。

        静默吞 = 摄取报成功、检索查不到 —— 也就是这个缺陷本身。
        """
        store, sink, patcher = _store_with_fake_pool(fail_on="INSERT INTO chunks")
        from unittest.mock import patch as _patch

        from app.utils import embedding_client

        try:
            with _patch.object(embedding_client, "embed_texts", return_value=[[0.1], [0.1]]):
                with pytest.raises(RuntimeError) as exc:
                    _add(store)
            assert "insert boom" in str(exc.value)
        finally:
            patcher.stop()

    def test_same_id_is_upserted_not_appended(self):
        """V3: 同一 id 重复写入必须覆盖（ON CONFLICT DO UPDATE）。

        Milvus 的 insert 是**追加** ⇒ 每跑一次 seed，FAQ 就翻倍
        （实测 116 → 232），检索里同一批 FAQ 出现两次、RRF 权重被灌水，
        而 seed 打印的是"已写入 116 条"，一切看起来正常。
        """
        store, sink, patcher = _store_with_fake_pool()
        from unittest.mock import patch as _patch

        from app.utils import embedding_client

        try:
            with _patch.object(embedding_client, "embed_texts", return_value=[[0.1], [0.1]]):
                _add(store)
        finally:
            patcher.stop()

        inserts = [sql for kind, sql, _ in sink if kind == "executemany"]
        assert inserts, "没有发出批量插入"
        sql = inserts[0]
        assert "ON CONFLICT (id) DO UPDATE" in sql, (
            "重复写入会变成追加 ⇒ 同一条语料出现多次、RRF 权重被灌水"
        )
