"""
================================================================
模块名: tests/test_vector_store_pg_integration.py
作用: 向量层（pgvector）**真库集成测试** —— 守切片 5 的高风险语义
级别: 切片 5 · 存储层迁移
================================================================

为什么要有这一档:
  `test_vector_store_contract.py` 守的是**纯函数**语义（过滤编译、元数据拆分、
  字面量精度）。但切片 5 真正危险的语义**只在真库里才暴露**：

  · **写后立即可读** —— Milvus 时代要 `flush()`，不 flush 就是"写进去了但搜不到"
    （本项目为此踩过：每一层自检都绿，断的只有跨进程可见性）；
  · **权限下推不误命中** —— `doc_id = "d1"` 不能命中 `d11`（Milvus 侧曾想用
    `meta_str like '%doc_id%'` 糊，那个过滤器会误命中 parent_doc_id 与正文同名字符串）；
  · **切包不串味** —— 单库多租户下，pack A 的块不能被 pack B 检索到；
  · **写入幂等** —— 同 id 重灌不产生重复行（chunk id 是 `{doc_id}_chunk_{i}`）。

⚠️ 本档**不需要真的嵌入模型**：embedding 被替换成确定性向量
   （模型是 2GB 级本地推理，把它拖进单测会让这档从秒级变成分钟级）。
   嵌入本身由别处覆盖；这里要验的是 **PG 侧语义**。

⚠️ 本档需要 PostgreSQL 在环（默认 `localhost:15432`，见 backend/.env 的 PG_DSN）。
   连不上 ⇒ **skip 并写明原因**（不静默跳过、不假装通过）。
   CI 在切片 5.5 起会起 pg service container ⇒ 那时本档不再 skip。
"""

from __future__ import annotations

import os

import pytest

#: 本档专用包 id（不与真实包冲突 ⇒ 清理也只删自己的行）
TEST_PACK = "it_support_pgtest"
TEST_COLLECTION = "documents"

#: ⭐ 维度必须是 1024（chunks.embedding 是 vector(1024)）
DIM = 1024


def _pg_available() -> tuple[bool, str]:
    """PG 是否可用（不可用时给出**原因**，不静默跳过）。"""
    try:
        import psycopg

        dsn = os.getenv("PG_DSN", "postgresql://vrstaff:vrstaff@localhost:15432/vrstaff")
        with psycopg.connect(dsn, connect_timeout=3) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('public.chunks')")
                row = cur.fetchone()
        if not row or row[0] is None:
            return False, "chunks 表不存在 —— 迁移没跑（cd backend && python -m alembic upgrade head）"
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


_AVAILABLE, _REASON = _pg_available()

pytestmark = [
    pytest.mark.skipif(not _AVAILABLE, reason=f"PostgreSQL 不可用 —— {_REASON}"),
    pytest.mark.pg,
]


@pytest.fixture
def store():
    """向量存储实例 + 确定性 embedding + 事后清理。"""
    from app.knowledge.retrieval import vector_store as vs

    original_texts = vs.embedding_client.embed_texts if hasattr(vs, "embedding_client") else None
    # embedding_client 是**函数内 import** ⇒ 直接替换它模块上的方法
    from app.utils import embedding_client

    saved_texts = embedding_client.embed_texts
    saved_single = embedding_client.embed_single

    def _fake_texts(documents: list[str]) -> list[list[float]]:
        out = []
        for doc in documents:
            vec = [0.0] * DIM
            # 用正文里的关键词决定主方向 ⇒ 检索顺序可预期
            if "年假" in doc:
                vec[0] = 1.0
            elif "报销" in doc:
                vec[1] = 1.0
            else:
                vec[2] = 1.0
            out.append(vec)
        return out

    def _fake_single(text: str) -> list[float]:
        return _fake_texts([text])[0]

    embedding_client.embed_texts = _fake_texts
    embedding_client.embed_single = _fake_single

    st = vs.get_vector_store()
    st.clear_collection(TEST_PACK, TEST_COLLECTION)
    try:
        yield st
    finally:
        embedding_client.embed_texts = saved_texts
        embedding_client.embed_single = saved_single
        try:
            st.clear_collection(TEST_PACK, TEST_COLLECTION)
        except Exception:  # noqa: BLE001
            pass
        if original_texts is not None:  # pragma: no cover - 兼容旧结构
            pass


def test_add_then_search_returns_row_shape(store):
    """写后**立即**可读（替代 Milvus 的 flush 语义）+ 行式返回。"""
    ids = [f"doc1_chunk_{i}" for i in range(2)]
    docs = ["怎么申请年假？", "报销流程是什么？"]
    metas = [
        {"doc_id": "doc1", "doc_name": "假期制度", "chunk_index": 0, "is_public": True},
        {"doc_id": "doc1", "doc_name": "假期制度", "chunk_index": 1, "is_public": True},
    ]
    assert store.add_documents(TEST_PACK, TEST_COLLECTION, ids, docs, metas) == 2

    rows = store.search(TEST_PACK, TEST_COLLECTION, "年假怎么请", n_results=2)
    assert len(rows) == 2, "写完立刻查不到 ⇒ 这就是 Milvus 时代的'写进去了但搜不到'"
    assert set(rows[0]) == {"id", "document", "distance", "metadata"}
    # 余弦距离：年假块(方向0) 与查询同向 ⇒ 距离更小
    assert rows[0]["document"] == "怎么申请年假？"
    assert rows[0]["distance"] < rows[1]["distance"]
    assert rows[0]["metadata"]["doc_id"] == "doc1"


def test_permission_pushdown_does_not_over_match(store):
    """⭐ `doc_id = d1` 不能命中 `d11`（子串误命中那一族）。"""
    ids = ["a_chunk_0", "b_chunk_0"]
    docs = ["年假政策", "年假政策补充"]
    metas = [
        {"doc_id": "d1", "doc_name": "甲", "is_public": True},
        {"doc_id": "d11", "doc_name": "乙", "is_public": True},
    ]
    store.add_documents(TEST_PACK, TEST_COLLECTION, ids, docs, metas)

    rows = store.search(
        TEST_PACK, TEST_COLLECTION, "年假", n_results=10, where={"doc_id": {"$in": ["d1"]}}
    )
    got = sorted(r["metadata"]["doc_id"] for r in rows)
    assert got == ["d1"], f"权限下推误命中了: {got}"


def test_pack_isolation(store):
    """⭐ 切包不串味：另一个包的块检索不到。"""
    store.add_documents(
        TEST_PACK, TEST_COLLECTION, ["x_chunk_0"], ["年假政策"], [{"doc_id": "d1"}]
    )
    rows = store.search("another_pack_pgtest", TEST_COLLECTION, "年假", n_results=10)
    assert rows == [], "别的包能搜到本包的块 ⇒ 切包串味"

    rows = store.search(TEST_PACK, TEST_COLLECTION, "年假", n_results=10)
    assert len(rows) == 1


def test_delete_is_immediately_visible(store):
    """⭐ 撤权/删除后**立刻**检索不到（没有 flush 窗口）。"""
    store.add_documents(
        TEST_PACK, TEST_COLLECTION, ["c_chunk_0"], ["年假政策"], [{"doc_id": "d1"}]
    )
    assert len(store.search(TEST_PACK, TEST_COLLECTION, "年假", n_results=5)) == 1

    removed = store.delete_by_where(TEST_PACK, TEST_COLLECTION, {"doc_id": "d1"})
    assert removed == 1
    assert store.search(TEST_PACK, TEST_COLLECTION, "年假", n_results=5) == [], (
        "删除后仍能检索到 ⇒ 存在'写进去了但搜不到/删了但还在'的可见性窗口"
    )


def test_add_documents_is_idempotent(store):
    """同 id 重灌不产生重复行。"""
    ids = ["d_chunk_0"]
    docs = ["年假政策"]
    metas = [{"doc_id": "d1"}]
    store.add_documents(TEST_PACK, TEST_COLLECTION, ids, docs, metas)
    store.add_documents(TEST_PACK, TEST_COLLECTION, ids, docs, metas)
    assert store.count(TEST_PACK, TEST_COLLECTION) == 1


def test_get_by_ids_preserves_requested_order(store):
    ids = ["e_chunk_2", "e_chunk_0", "e_chunk_1"]
    docs = ["年假政策2", "年假政策0", "年假政策1"]
    store.add_documents(TEST_PACK, TEST_COLLECTION, ids, docs, [{"doc_id": "e"}] * 3)
    rows = store.get_by_ids(TEST_PACK, TEST_COLLECTION, ids)
    assert [r["id"] for r in rows] == ids


def test_unknown_collection_is_rejected(store):
    """collection 取值受约束 ⇒ 不会写到"第四个集合"里去。"""
    with pytest.raises(ValueError):
        store.add_documents(TEST_PACK, "not_a_collection", ["z"], ["x"], [{}])
