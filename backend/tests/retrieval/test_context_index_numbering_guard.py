"""
================================================================
模块名: test_context_index_numbering_guard.py
作用: 引用编号契约 —— 写侧与读侧必须同源
级别: L0 守卫 (审计整改 A-4)
================================================================

缺陷 (2026-10-22, 缺陷 A-4):

    答案里的 [7] 在来源面板上永远找不到 —— 面板只显示 [1]..[5]。

    根因不是某一处写错, 而是**编号规则有两份**: 写侧与读侧各算各的,
    于是答案与面板对不上号 —— 用户点不到依据, 看起来像"编的"。

⭐ 本守卫锁三件事 (切片 5 之后的**活路径**):
    1. 编号按**原始位置**给, 空 content **占号但不渲染** ——
       编号必须与条目下标对得上, 侧车/评估才能反查来源;
    2. 写侧（`app/agent/kernel/knowledge.py::format_entries`）渲染出来的 `[n]`
       必须与 `entries[].index` 一致;
    3. 写侧 ↔ 读侧的**闭合回路**: 答案里的编号必须能原样解析回同一条证据,
       且前端来源面板（`app/modules/chat/router.py::_build_sources_payload` 用的
       `app/knowledge/retrieval/context_index.py::numbered_entries`）必须给出同一套编号。

⚠️ 2026-12-10 (切片 5): 原第 2 组断言守的是
   `app/knowledge/retrieval/graph_rag.py::_build_context_text` 必须**委托**给
   `context_index.build_context_text` —— 那个模块随 Milvus 一起退役了
   （全仓 app/ 已无 import）⇒ 被守的调用方不存在 ⇒ 整组删除。
   留下来的不变量（编号规则只有一份、编号↔证据对得上）由上面三组继续守，
   判据没变弱：写侧渲染的编号仍必须能被读侧原样解析回来。
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.knowledge.retrieval.context_index import (  # noqa: E402
    numbered_entries,
    source_label,
)

# ============================================================
# 1. 编号规则: 空 content 占号但不渲染
# ============================================================


def _demo_merged() -> list[dict]:
    """3 条里第 2 条 content 为空 → 编号必须是 1, 3 (跳号)。"""
    return [
        {"source": "vector", "content": "支付网关默认限流 1000 QPS。"},
        {"source": "bm25", "content": ""},
        {"source": "bm25", "content": "退款 7 个工作日到账。"},
    ]


def test_numbered_entries_keeps_original_positions():
    """
    ⭐ 核心不变量: 编号按**原始位置**给, 与 content 是否为空无关。

    为什么必须跳号: 编号要与条目的**下标**对得上 —— 侧车
    (build_citation_entries) 与评估器靠编号反查来源。若改成"只给
    可渲染的条目连续编号", 编号 2 会指向第 3 条, 反查就查错了人。
    """
    entries = numbered_entries(_demo_merged())
    assert [i for i, _ in entries] == [1, 3], (
        f"编号应为 [1, 3] (空 content 占号但不渲染), 实际 {[i for i, _ in entries]}"
    )
    # 内容对应关系也要对: 编号 3 指的是第 3 条, 不是第 2 条
    assert entries[1][1]["content"] == "退款 7 个工作日到账。"


def test_numbered_entries_skips_empty_content():
    """空 content 的条目不入选 —— 上下文里没出现过的编号不该出现在面板里。"""
    entries = numbered_entries(_demo_merged())
    assert all(item.get("content") for _, item in entries)
    assert len(entries) == 2


def test_numbered_entries_handles_empty_and_none():
    """空列表 / None 不得抛 (state 可能来自 checkpoint 反序列化)。"""
    assert numbered_entries([]) == []
    assert numbered_entries(None) == []


def test_numbered_entries_ignores_non_dict_items():
    """非 dict 条目跳过, 不得抛 AttributeError。"""
    entries = numbered_entries([None, "x", {"content": "ok"}])
    assert [i for i, _ in entries] == [3]


# ============================================================
# 2. 写侧: 内核渲染出来的 [n] 必须与 entries[].index 一致
# ============================================================


def _kernel_entries() -> dict:
    """内核形状的检索结果（`SearchResult.to_dict()` 的产物）。"""
    return {
        "entries": [
            {
                "index": 1,
                "id": "d1_chunk_0",
                "title": "支付网关",
                "content": "支付网关默认限流 1000 QPS。",
                "score": 0.9,
                "doc_id": "d1",
                "truncated": False,
                "origin": "vector",
            },
            {
                "index": 2,
                "id": "d2_chunk_0",
                "title": "退款口径",
                "content": "退款 7 个工作日到账。",
                "score": 0.8,
                "doc_id": "d2",
                "truncated": False,
                "origin": "bm25",
            },
        ],
        "failed_paths": [],
        "total_candidates": 2,
    }


def test_kernel_write_side_numbers_match_entry_index():
    """
    ⭐ 写侧（`format_entries`）渲染出来的 `[n]` 必须与 `entries[].index` 一致。

    模型在答案里写 `[2]` 时，读者必须能把它对回第 2 条证据。
    """
    from app.agent.kernel.knowledge import SearchEntry, SearchResult, format_entries

    raw = _kernel_entries()["entries"]
    result = SearchResult(
        entries=[
            SearchEntry(
                index=e["index"],
                source_id=e["id"],
                title=e["title"],
                content=e["content"],
                score=e["score"],
                doc_id=e["doc_id"],
                origin=e["origin"],
            )
            for e in raw
        ]
    )
    text = format_entries(result)

    for e in raw:
        assert f"[{e['index']}] ({e['title']}) {e['content']}" in text, (
            f"写侧没有渲染出 [{e['index']}] ({e['title']}) —— "
            "编号与 entries[].index 对不上"
        )


# ============================================================
# 3. 读侧: 写侧 ↔ 读侧的闭合回路
# ============================================================


def test_kernel_read_side_maps_answer_numbers_back_to_entries():
    """
    ⭐⭐ 写侧 ↔ 读侧的**闭合回路**: 答案里的编号必须原样解析回同一条证据。

    这是整个契约的闭合点: 合规层用 `extract_citations` 从答案解析编号
    去做引用校验, 前端面板用同一套编号渲染来源。
    两边对不上 = 校验的对象与用户看到的东西不是一回事。
    """
    from app.agent.kernel.knowledge import extract_citations

    retrieval = _kernel_entries()
    answer = "依据 [1] 与 [2] 可以确认限流与退款口径。"

    parsed = extract_citations(answer, retrieval)

    assert [c["index"] for c in parsed] == [1, 2], (
        f"读侧解析出的编号 {parsed} 与写侧渲染的 [1] [2] 对不上"
    )
    by_index = {c["index"]: c for c in parsed}
    assert by_index[1]["source"] == "d1_chunk_0", "编号 1 指向了别的证据"
    assert by_index[2]["source"] == "d2_chunk_0", "编号 2 指向了别的证据"
    assert by_index[1]["known"] is True and by_index[2]["known"] is True


def test_unknown_citation_number_is_reported_not_dropped():
    """
    ⭐ 模型引用了一个**不存在**的编号 ⇒ 必须**如实记下来**(known=False)。

    静默丢掉的话，"模型引用了一个不存在的来源"就永远查不出来。
    """
    from app.agent.kernel.knowledge import extract_citations

    parsed = extract_citations("依据 [9] 可以确认。", _kernel_entries())

    assert len(parsed) == 1, f"引用了不存在的编号却被静默丢掉: {parsed}"
    assert parsed[0]["index"] == 9
    assert parsed[0]["known"] is False, (
        "引用了不存在的来源编号却标成 known —— 溯源面板会说谎"
    )


def test_citation_extraction_tolerates_missing_retrieval():
    """检索结果缺失/形状不对时不得抛 (checkpoint 反序列化可能给出 None)。"""
    from app.agent.kernel.knowledge import extract_citations

    assert extract_citations("没有编号的答案", None) == []
    assert extract_citations("没有编号的答案", {}) == []
    # 有编号但检索结果为空 ⇒ 记成"引用了未知的来源", 而不是抛异常
    unknown = extract_citations("依据 [1]", {"entries": None})
    assert len(unknown) == 1 and unknown[0]["known"] is False


# ============================================================
# 4. 面板编号必须与内核编号同源（同一套规则、同一份结果）
# ============================================================


def test_panel_numbering_matches_the_kernel_numbering():
    """
    ⭐⭐ 同一份检索结果，**面板**与**内核**必须给出同一套编号。

    前端来源面板走的是 `app/modules/chat/router.py::_build_sources_payload` →
    `context_index.numbered_entries`；内核写侧走 `knowledge.format_entries`。
    两边若各算各的，答案里的 `[2]` 就可能指向面板上的第 3 条 ——
    这正是缺陷 A-4 的形态（编号规则有两份）。
    """
    from app.agent.kernel.knowledge import SearchEntry, SearchResult, format_entries

    raw = _kernel_entries()["entries"]
    result = SearchResult(
        entries=[
            SearchEntry(
                index=e["index"],
                source_id=e["id"],
                title=e["title"],
                content=e["content"],
                score=e["score"],
                doc_id=e["doc_id"],
                origin=e["origin"],
            )
            for e in raw
        ]
    )
    text = format_entries(result)
    panel = numbered_entries(raw)

    assert [i for i, _ in panel] == [e["index"] for e in raw], (
        "面板编号与 entries[].index 不一致 —— 编号规则又出现了第二份"
    )
    for index, _item in panel:
        assert f"[{index}]" in text, f"写侧文本里找不到面板的编号 [{index}]"


# ============================================================
# 5. 上下文文本的空结果与未知来源标签
# ============================================================


def test_unknown_source_label_falls_back_to_raw():
    """未知来源回落成原始值而不是空串 (空串会让 [n] () 看起来像格式坏了)。"""
    assert source_label("mcp_custom") == "mcp_custom"
    assert source_label("") == ""


def test_empty_result_fallback_is_readable_chinese():
    """⭐ 空结果时给的是**可读中文**兜底，不是空串 / 英文 / 技术术语。

    为什么必须守（2026-12-10 变异轮实测发现这条性质没人证明）:
      这句兜底文案会**原样进 prompt** ⇒
        · 空串 ⇒ 模型"无话可说"（或自由发挥）；
        · 英文 / 技术术语 ⇒ 用户在界面上看到 "No relevant context"。

    ⚠️ 判据刻意**不**钉死整句文案（钉死 ⇒ 改个措辞就得改守卫），
      只钉"**非空 + 至少一个汉字**"这条性质本身。
    """
    from app.knowledge.retrieval.context_index import build_context_text

    text = build_context_text([])
    assert text.strip(), f"空结果时上下文文本是空串 ⇒ 模型无话可说: {text!r}"
    assert any("\u4e00" <= ch <= "\u9fff" for ch in text), (
        f"空结果的兜底文案里没有汉字 ⇒ prompt 里不是可读中文: {text!r}"
    )
