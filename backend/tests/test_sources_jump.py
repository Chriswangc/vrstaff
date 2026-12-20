"""
================================================================
测试: api/chat.py 引用溯源负载 (sources 事件) + 检索层的 doc_id 透传
================================================================
锁定的契约 (每条都对应一个实测发现的真实缺陷):

  1. ⭐ sources 的 title 必须是**人类可读的文档名**, 不是 "bm25"/"doc" 这种
     技术标签。merged 里根本没有 title 字段, 原实现
     `item.get("title") or item.get("source")` 于是恒等于来源标签 ——
     引用溯源面板显示的一直是实现细节, 等于没有溯源。
  2. ⭐ doc_id 必须透传出来, 且要能从 "{doc_id}_chunk_{i}" 反解出来 ——
     前端点击来源要靠它跳转到知识库的对应行。
  3. FAQ (id 形如 "faq-45") 没有 "_chunk_" 后缀 → doc_id 必须为空串,
     不能把 "faq-45" 当成文档 id 塞给前端(会跳到一个不存在的行)。
  4. 回查不到名字时**不返回该 key** 而不是返回空串 —— 空串会被调用方的
     `or` 链当成有效值吞掉, 标题就永久退化成来源标签。

⚠️ 2026-12-10 (切片 5): 原来第 1 组守的是 `graph_rag` 的
   `_recall_vector` / `_recall_bm25` 源码里有没有透传 doc_id/doc_name ——
   那个模块随 Milvus 一起退役 ⇒ 改测**活路径**
   `app/agent/kernel/knowledge.py::_rows_to_entries` / `_recall_bm25`（**行为**判据，
   比源码 grep 更硬：源码里写了字段但没真传进去，行为判据照样红）。
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# 1. doc_id 反解规则（活路径：app/agent/kernel/knowledge.py）
# ============================================================

@pytest.mark.parametrize(
    "chunk_id, expected_doc_id",
    [
        ("doc_597e783485e0_chunk_9", "doc_597e783485e0"),
        ("doc_abc_chunk_0", "doc_abc"),
        ("faq-45", ""),          # FAQ: 不是文档库成员
        ("faq-100", ""),
        ("plain_id", ""),         # 无 _chunk_ 形态
    ],
)
def test_chunk_id_to_doc_id(chunk_id, expected_doc_id):
    """从 chunk id 反解归属 doc_id 的规则（判据打在**活路径**的实现上）。"""
    from app.agent.kernel.knowledge import _owner_doc_id

    assert _owner_doc_id(chunk_id) == expected_doc_id


def test_vector_path_carries_doc_id_and_doc_name():
    """⭐ 向量路必须**真的**把 doc_id / 展示名透传出来（否则下游无从跳转）。"""
    from app.agent.kernel.knowledge import _rows_to_entries

    entries = _rows_to_entries([
        {
            "id": "d1_chunk_0",
            "document": "报销流程正文",
            "distance": 0.1,
            "metadata": {"doc_id": "d1", "doc_name": "报销制度.pdf"},
        }
    ], None)

    assert len(entries) == 1
    assert entries[0]["doc_id"] == "d1", "向量路未透传 doc_id"
    assert entries[0]["title"] == "报销制度.pdf", "向量路未透传展示名"


def test_bm25_path_carries_doc_id():
    """⭐ BM25 路也按同口径透传 doc_id（否则命中导入文档时跳不动）。"""
    from app.agent.kernel.knowledge import _recall_bm25

    class _FakeBM25:
        def search(self, query, top_k=20):
            return [{"id": "d1_chunk_0", "text": "报销流程正文", "score": 1.0, "name": ""}]

    import app.knowledge.retrieval.bm25 as bm

    original = bm.get_bm25
    try:
        bm.get_bm25 = lambda: _FakeBM25()
        results, failed = _recall_bm25("报销流程", None)
    finally:
        bm.get_bm25 = original

    assert failed is False
    assert len(results) == 1
    assert results[0]["doc_id"] == "d1", "BM25 路未透传 doc_id"


# ============================================================
# 2. 文件名回查 (_resolve_doc_names)
# ============================================================

def test_resolve_doc_names_empty_input():
    from app.modules.chat.router import _resolve_doc_names
    assert _resolve_doc_names([]) == {}
    assert _resolve_doc_names(["", ""]) == {}


def test_resolve_doc_names_unknown_id_returns_empty_dict(monkeypatch):
    """
    ⭐ 查不到时返回**空 dict**, 而不是 {id: ""}。
    空串会被调用方的 `name or fallback` 链当成有效值, 于是标题
    永久退化成 "bm25" 而永远走不到 fallback。
    """
    import app.knowledge.ingestion.ingest as ingest_mod
    from app.modules.chat import router as chat_mod

    monkeypatch.setattr(
        ingest_mod, "list_documents",
        lambda: [{"id": "doc_real", "name": "真实.pdf"}],
    )
    chat_mod._DOC_NAME_CACHE.clear()

    got = chat_mod._resolve_doc_names(["doc_missing"])
    assert got == {}, "查不到时不应返回带空串的 entry"
    assert "doc_missing" not in got


def test_resolve_doc_names_finds_real_doc(monkeypatch):
    import app.knowledge.ingestion.ingest as ingest_mod
    from app.modules.chat import router as chat_mod

    monkeypatch.setattr(
        ingest_mod, "list_documents",
        lambda: [{"id": "doc_real", "name": "部署手册.pdf"}],
    )
    chat_mod._DOC_NAME_CACHE.clear()

    got = chat_mod._resolve_doc_names(["doc_real"])
    assert got.get("doc_real") == "部署手册.pdf"


def test_resolve_doc_names_degrades_on_error(monkeypatch):
    """
    ⚠️ list_documents 抛异常必须静默降级, 不能让整个 SSE 流挂掉
    (约定 #14: 文件名只是展示, 部分可用优于整体不可用)。
    """
    import app.knowledge.ingestion.ingest as ingest_mod
    from app.modules.chat import router as chat_mod

    def _boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(ingest_mod, "list_documents", _boom)
    chat_mod._DOC_NAME_CACHE.clear()

    assert chat_mod._resolve_doc_names(["doc_x"]) == {}


def test_resolve_doc_names_dedupes_queries(monkeypatch):
    """重复 id 只查一次 (来源面板 5 条常来自同一份文档)"""
    import app.knowledge.ingestion.ingest as ingest_mod
    from app.modules.chat import router as chat_mod

    calls = {"n": 0}

    def _list():
        calls["n"] += 1
        return [{"id": "doc_a", "name": "A.pdf"}]

    monkeypatch.setattr(ingest_mod, "list_documents", _list)
    chat_mod._DOC_NAME_CACHE.clear()

    chat_mod._resolve_doc_names(["doc_a", "doc_a", "doc_a"])
    assert calls["n"] == 1


# ============================================================
# 3. sources 负载构造 (标题回退顺序)
# ============================================================

def test_sources_title_prefers_doc_name_over_source_label():
    """
    ⭐ 标题回退顺序: 文档名 > 来源标签。
    这是引用溯源面板显示"文件名"而非"bm25"的关键。
    """
    def build(item, names):
        doc_id = item.get("doc_id") or ""
        doc_name = names.get(doc_id) or (item.get("doc_name") or "").strip()
        return (doc_name or item.get("title") or item.get("source") or "知识片段")[:80]

    # 命中导入文档 → 显示文件名
    assert build(
        {"source": "doc", "doc_id": "doc_a"}, {"doc_a": "部署手册.pdf"},
    ) == "部署手册.pdf"

    # 命中 FAQ (无 doc_id) → 回落到来源标签, 而不是空串或 "None"
    assert build({"source": "bm25", "doc_id": ""}, {}) == "bm25"


def test_sources_score_never_none():
    """
    ⚠️ 约定 #11.2: `item.get("score") or item.get("rerank_score") or 0`。
    键存在但值为 None 时, 若写成 get(k, default) 会把 None 传给 float() 抛错。
    """
    def build_score(item):
        return round(float(item.get("score") or item.get("rerank_score") or 0), 4)

    assert build_score({"score": None, "rerank_score": None}) == 0.0
    assert build_score({"score": 0.87}) == 0.87
    assert build_score({"score": None, "rerank_score": 0.5}) == 0.5


def test_sources_payload_includes_doc_id_key():
    """sources 事件必须带 doc_id 字段 (前端按它决定能否跳转)

    ⭐ 2026-10-22 (缺陷 A-4): 载荷构造搬进了模块级 `_build_sources_payload`
      (编号规则要有一份真相源, 不能内联在 SSE 循环里), 所以断言的**位置**
      跟着搬了 —— 但守的**意图**一字未变: doc_id 必须下发到前端。

    ⚠️ 两段断言缺一不可:
      · 只查 `_build_sources_payload` → 有人把 SSE 路径与它断开 (不再调用),
        守卫照样绿, 而前端拿不到 doc_id;
      · 只查 `_stream_response` → 载荷搬走了就误报 (本次就是)。
    """
    import inspect

    from app.modules.chat import router as chat_mod

    assert hasattr(chat_mod, "_build_sources_payload"), (
        "chat.py 找不到 _build_sources_payload —— sources 载荷的构建入口改名了?"
    )
    builder_src = inspect.getsource(chat_mod._build_sources_payload)
    assert '"doc_id"' in builder_src, "sources 负载缺少 doc_id, 前端无法判断能否跳转"

    stream_src = inspect.getsource(chat_mod._stream_response)
    assert "_build_sources_payload(" in stream_src, (
        "_stream_response 没有调用 _build_sources_payload —— "
        "SSE 路径与载荷构建脱节, 守卫会变成假绿"
    )
