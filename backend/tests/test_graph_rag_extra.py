"""
================================================================
测试: 检索融合与引用编号 —— 活路径 = app/agent/kernel/knowledge.py + app/knowledge/retrieval/context_index.py
================================================================

⚠️ 2026-12-10 (切片 5): 本文件原来测 `app/knowledge/retrieval/graph_rag.py` 的
   `rrf_fuse` / `_build_context_text` / `_normalize_query` / `grounded_retrieve`。
   那个模块随 Milvus 一起退役 ⇒ 逐条改写：

   · `rrf_fuse`           → `app/agent/kernel/knowledge.py::_rrf_fuse`（同一套语义）
   · `_build_context_text` → `app/knowledge/retrieval/context_index.py::numbered_entries`
       （**编号规则**仍在活路径上：`app/modules/chat/router.py::_build_sources_payload`
        用它给来源面板编号 ⇒ 编号规则仍只有一份）
   · `_normalize_query`   → 活路径**根本不改写 query** ⇒ 改由
       `tests/test_query_normalize_gating.py` 守（整条删除）
   · `grounded_retrieve`  → 随模块退役（高风险判定已不在检索层）⇒ 整条删除
"""

import pytest
from app.agent.kernel.knowledge import _rrf_fuse  # noqa: E402
from app.knowledge.retrieval.context_index import SOURCE_LABELS, numbered_entries  # noqa: E402

# ============================================================
# RRF 融合
# ============================================================

def test_rrf_fuse_basic():
    """rrf_fuse merges ranked lists by 1/(k+rank) score."""
    a = [{"id": "a", "text": "doc A"}, {"id": "b", "text": "doc B"}]
    b = [{"id": "b", "text": "doc B"}, {"id": "c", "text": "doc C"}]
    out = _rrf_fuse([a, b])
    # doc B appears in both lists → highest score
    keys = [r["text"] for r in out]
    assert "doc B" in keys
    assert "doc A" in keys
    assert "doc C" in keys
    # score should be present
    for r in out:
        assert "score" in r
    # doc B should rank highest (appears in 2 lists)
    assert keys[0] == "doc B"


def test_rrf_fuse_dedup_by_id_merges_cross_path_duplicates():
    """去重键是 **id** ⇒ 跨路真重复合并且分数叠加。

    ⚠️ 同前缀不同全文 ⇒ 不合并的主场景守卫见
       `tests/retrieval/test_rrf_dedup_key_guard.py`。
    """
    head = "long text " * 10
    a = [{"id": "doc-1", "text": head + "TAIL"}]
    b = [{"id": "doc-1", "text": head + "TAIL"}]
    out = _rrf_fuse([a, b])
    # 跨路同 id ⇒ 合并成一条, 两路的 RRF 分数叠加
    assert len(out) == 1
    assert out[0]["score"] > 0


def test_rrf_fuse_empty_input():
    """Empty ranked_lists returns empty result."""
    assert _rrf_fuse([]) == []
    assert _rrf_fuse([[]]) == []
    assert _rrf_fuse([[], []]) == []


# ============================================================
# 编号规则（活路径：来源面板的编号来源）
# ============================================================

def test_numbered_entries_numbers_by_position():
    """编号按**原始位置**给（i+1），与 content 是否为空无关。"""
    entries = numbered_entries([
        {"source": "vector", "content": "向量知识 A"},
        {"source": "bm25", "content": "关键词知识 B"},
    ])
    assert [i for i, _ in entries] == [1, 2]


def test_numbered_entries_skips_empty_content():
    """Items with empty content are not included（上下文里没出现过的编号不该出现）。"""
    results = [
        {"content": "real", "source": "vector"},
        {"content": "", "source": "vector"},
        {"content": "real2", "source": "vector"},
    ]
    out = numbered_entries(results)
    # enumerate uses original index, so positions are [1] and [3] (skipping [2])
    assert [i for i, _ in out] == [1, 3]


def test_numbered_entries_handles_empty_and_none():
    """空列表 / None 不得抛。"""
    assert numbered_entries([]) == []
    assert numbered_entries(None) == []


def test_numbered_entries_ignores_non_dict_items():
    """非 dict 条目跳过, 不得抛 AttributeError。"""
    assert [i for i, _ in numbered_entries([None, "x", {"content": "ok"}])] == [3]


def test_live_recall_paths_have_labels():
    """⭐ 当前的两条召回路（向量 / BM25）都必须有中文来源标签。

    为什么: 用户要能分辨"这条是语义搜出来的，还是关键词搜出来的"。
    """
    for path in ("vector", "bm25"):
        assert path in SOURCE_LABELS, f"召回路 {path} 没有来源标签"
        assert SOURCE_LABELS[path].strip(), f"召回路 {path} 的标签是空串"


def test_unknown_source_label_passes_through():
    """未知来源回落成原始值而不是空串（空串会让 `[n] ()` 看起来像格式坏了）。"""
    from app.knowledge.retrieval.context_index import source_label

    assert source_label("custom_source") == "custom_source"
    assert source_label("") == ""


@pytest.mark.parametrize("bad", [None, {}, "not-a-dict", []])
def test_numbered_entries_tolerates_garbage(bad):
    """元数据是外部数据 ⇒ 形状不对时不得抛。

    ⚠️ 只覆盖**可迭代**的坏形状：传一个 int 会在 `enumerate()` 处抛 TypeError
    （那是调用方的类型错误，不是"元数据脏"—— 两回事，不混在一起守）。
    """
    assert numbered_entries(bad) == []
