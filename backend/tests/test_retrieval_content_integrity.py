"""
================================================================
模块名: test_retrieval_content_integrity.py
作用: 检索链路的"内容完整性"守卫 —— 召回到了 ≠ 拿到了正文
级别: L0 单元测试
================================================================

背景 (2026-10-20 浏览器级回归实测):

  向量路"存活", 却一条都没进最终结果 —— 因为向量库那次**只回了主键**,
  没有正文列 ⇒ 整条向量路的 content 全空 ⇒ 融合层把空 content 的条目
  **全部丢弃** ⇒ 检索判定"没查到相关文档" ⇒ 兜底文案 + 转人工。

  ⭐ 这条失效链上**每一层自检都是绿的**:
  · 向量路返回了 20 个 id (看起来活得好好的)
  · 降级汇总把 vector 列为"存活" —— 它只看**列表非空**, 不看 content
  · BM25 路正常
  · 连 LLM 都没被调用 (高风险分支直接给兜底文案)
  所以它只能由**守卫**钉住, 靠人看日志是抓不住的。

⚠️ 2026-12-10 (切片 5): 向量库从 Milvus 换成 pgvector ⇒ 契约从
   「双层列表 + output_fields 点名」改成「**行式**（每行
   {"id","document","distance","metadata"}）」⇒ 本文件按**新契约**重写：

  1. ⭐ 存储层必须把**正文列**取出来（活路径 = `PgVectorStore` 的 SELECT
     列清单）—— 不取正文，召回就只剩 id，等于"召回到了却没拿到正文"；
  2. ⭐ 行 → 条目 → 渲染文本这条链上，正文必须**一路不丢**；
  3. ⭐ 形状不对（还残留 Milvus 的双层列表）必须**报错**，而不是静默
     返回空结果（静默空 = 检索恒空且零信号）。

  ⛔ 本文件**不再**守两条旧性质（它们随 Milvus 一起退役，已登记为产品缺口，
     见交付报告；不是"忘了写"）：
  · 「正文全空 ⇒ 报故障」：活路径（`knowledge.search_documents`）没有这条判定
    —— 正文为空的条目仍会占一个结果位；
  · 「向量库调用超预算 ⇒ 降级抛错」：`app/knowledge/retrieval/vector_store.py` 里
    `QUERY_BUDGET_SECONDS` 常量在，但 `search()` **没有**用它做看门狗。
"""

import inspect

import pytest

from tests._retrieval_doubles import (
    bm25_hit,
    fake_reranker,
    install_reranker,
    make_row,
    wire_retrieval,
)

# ============================================================
# 不变量 1: 存储层必须显式取正文列
# ============================================================


class TestStoreSelectsTheContentColumn:
    """⭐ 回归: 漏掉正文列 ⇒ 召回只剩 id ⇒ "召回到了 ≠ 拿到了正文"。"""

    def test_select_columns_include_document(self):
        from app.knowledge.retrieval import vector_store

        assert "document" in vector_store._SELECT_COLUMNS, (
            "检索必须显式取正文列 —— 否则召回只剩主键, 整条向量路的正文全空"
        )

    def test_every_read_path_uses_the_shared_column_list(self):
        """search / get_by_ids 必须共用**同一份**列清单（不许各写各的）。"""
        from app.knowledge.retrieval import vector_store

        for fn in (vector_store.PgVectorStore.search, vector_store.PgVectorStore.get_by_ids):
            src = inspect.getsource(fn)
            assert "_SELECT_COLUMNS" in src, (
                f"{fn.__name__} 没有用共享的列清单 —— 列名会与建表 schema 漂移"
            )

    def test_row_shape_carries_the_document(self):
        """⭐ 行契约: 每行必须有 id / document / distance / metadata。

        ⚠️ 这条是"替身纪律"的锚点: 替身按这个形状写, 生产代码也按这个
        形状读 ⇒ 两边不会各说各话。
        """
        from app.knowledge.retrieval import vector_store

        row = vector_store._row_to_vector_row(
            (
                "d1_chunk_0",  # id
                "报销流程正文",  # document
                "d1",  # doc_id
                "报销制度.pdf",  # doc_name
                0,  # chunk_index
                "u1",  # author_id
                "t1",  # team_id
                True,  # is_public
                "published",  # doc_status
                "internal",  # security_level
                None,  # meta
                0.11,  # distance
            )
        )
        assert set(row) == {"id", "document", "distance", "metadata"}
        assert row["document"] == "报销流程正文"
        assert row["distance"] == pytest.approx(0.11)
        assert row["metadata"]["doc_id"] == "d1"
        assert row["metadata"]["doc_name"] == "报销制度.pdf"


# ============================================================
# 不变量 2: 正文在"行 → 条目 → 渲染文本"这条链上一路不丢
# ============================================================


class TestContentSurvivesTheWholeChain:
    def test_row_document_becomes_entry_text(self):
        """行里的正文必须进条目的 text（不许在映射时丢掉）。"""
        from app.agent.kernel.knowledge import _rows_to_entries

        rows = [make_row("d1_chunk_0", "报销流程正文")]
        entries = _rows_to_entries(rows, None)

        assert len(entries) == 1
        assert entries[0]["text"] == "报销流程正文"
        assert entries[0]["id"] == "d1_chunk_0"

    def test_distance_is_converted_to_score(self):
        """⭐ 距离是余弦距离（越小越近）⇒ 分数 = 1 - distance。

        写反了会让"最不相关的排第一"，而这种错**不报错**（只是排序反了）。
        """
        from app.agent.kernel.knowledge import _rows_to_entries

        near = _rows_to_entries([make_row("d1_chunk_0", "近", distance=0.1)], None)
        far = _rows_to_entries([make_row("d2_chunk_0", "远", distance=0.9)], None)

        assert near[0]["score"] == pytest.approx(0.9)
        assert far[0]["score"] == pytest.approx(0.1)
        assert near[0]["score"] > far[0]["score"]

    def test_body_reaches_the_rendered_context(self, monkeypatch):
        """⭐ 端到端: 召回 → 条目 → 渲染文本, 正文必须**看得见**。

        ⚠️ 这一条才是"用户看到什么"的落点: 正文没进渲染文本时,
        界面/模型看到的就是"召回到了，却什么也没拿到"。
        """
        from app.agent.kernel.knowledge import format_entries, search_documents

        wire_retrieval(
            monkeypatch,
            user_rows=[make_row("d1_chunk_0", "报销流程正文")],
            bm25_hits=[],
        )
        install_reranker(monkeypatch, fake_reranker([1.0]))

        result = search_documents("报销流程", permitted_doc_ids=None, top_k=5)
        text = format_entries(result)

        assert "报销流程正文" in text, (
            f"正文没进渲染文本 —— 检索层把内容丢了: {text!r}"
        )
        assert result.entries[0].content == "报销流程正文"


# ============================================================
# 不变量 3: 形状不对必须**报错**，不许静默空
# ============================================================


class TestWrongShapeFailsLoud:
    def test_legacy_milvus_shape_is_rejected(self):
        """⭐ 还残留 Milvus 的双层列表 ⇒ 必须报错, 不许"静默返回空"。

        为什么: 静默空 = 检索恒空 + 零信号（这一整族事故最难查）。
        报错 = 那一行代码立刻被看见。
        """
        from app.agent.kernel.knowledge import _rows_to_entries

        with pytest.raises((AttributeError, KeyError, TypeError)):
            _rows_to_entries({"ids": [["v1"]], "documents": [["正文"]]}, None)

    def test_row_without_id_yields_an_unnamed_entry(self):
        """⚠️ 没有 id 的行**不会**报错, 但会产出一个 id 为空的条目。

        ⭐ 之所以把它钉在这里（而不是当成"应该报错"）: 活路径的确是这个行为
           —— 形状没坏, 只是这一行没带 id ⇒ 它的引用编号无法定位到证据。
           钉住它是为了让"空 id 的条目"这个事实**可见**: 将来若决定改成
           报错或改成丢弃, 这条会红, 提醒同步改下游的引用校验。
        """
        from app.agent.kernel.knowledge import _rows_to_entries

        entries = _rows_to_entries([{"document": "正文", "distance": 0.1}], None)

        assert len(entries) == 1
        assert entries[0]["id"] == ""


def test_tool_reports_a_broken_store_instead_of_pretending_no_hits(monkeypatch):
    """⭐ 检索层出错时, 工具必须**明确报错**，不许装作"没查到"。

    装作没查到 = 把系统故障说成知识缺失 ⇒ 模型会据此编一个
    "知识库里没有相关资料"的答案，而真相是"检索挂了"。
    """
    from unittest.mock import MagicMock, patch

    from app.agent.tools.builtin import ToolContext, build_builtin_tools

    def _boom(*args, **kwargs):
        raise RuntimeError("向量库不可用（测试替身）")

    ctx = ToolContext(pack=MagicMock(), permitted_doc_ids=[])
    tools = {t.name: t for t in build_builtin_tools(ctx)}

    with patch("app.agent.kernel.knowledge.search_documents", _boom):
        out = tools["knowledge_search"].invoke({"query": "报销流程"})

    assert out.startswith("[检索错误]"), (
        f"检索层故障必须被明确报出, 实际返回: {out!r}"
    )
    assert "[KB_EMPTY]" not in out, (
        "故障不许说成'知识库未命中' —— 那是把系统故障说成知识缺失"
    )


# ============================================================
# 替身纪律: 替身必须按**新契约**返回行式结果
# ============================================================


def test_fake_store_returns_row_shaped_results():
    """⭐ 替身自身的形状守卫: 必须是行式（不是 Milvus 的双层列表）。

    替身比生产更宽容 = 假绿（这是本文件开头那段事故的直接教训）。
    """
    from tests._retrieval_doubles import FakeVectorStore

    store = FakeVectorStore(user_rows=[make_row("d1_chunk_0", "正文")])
    rows = store.search(pack_id="it_support", collection="user_documents", query="q")

    assert rows and isinstance(rows, list)
    assert isinstance(rows[0], dict)
    assert set(rows[0]) == {"id", "document", "distance", "metadata"}


def test_fake_bm25_hit_shape_matches_production():
    """BM25 替身的命中项形状必须与生产 `BM25Index.search` 一致。"""
    from app.knowledge.retrieval.bm25 import BM25Index

    hit = bm25_hit("faq-0", "报销流程说明", 0.5, "标题")
    assert set(hit) == {"id", "text", "score", "name"}

    # ⚠️ 语料必须 ≥3 篇：rank_bm25 的 IDF 在小语料下退化，
    #    单篇语料 search() 返回空（见 tests/test_source_names_citation.py 的实测数据）。
    index = BM25Index()
    index.build([
        {"id": "faq-0", "text": "报销流程说明", "name": "标题"},
        {"id": "faq-1", "text": "数据库连接池配置", "name": "连接池"},
        {"id": "faq-2", "text": "年假申请提前三个工作日", "name": "年假"},
    ])
    produced = index.search("报销流程", top_k=1)
    assert produced and set(produced[0]) == set(hit)
