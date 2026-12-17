"""
================================================================
守卫: 检索的**结果预算**与**引用编号**（规约决策 17 / 29）
================================================================
背景:
    · 决策 17：检索工具返回 top-5，每条限长 500 字，超出的折叠成标题清单，
      **条目编号稳定，折叠不改号**。
    · 决策 29：检索类结果统一为「来源编号 + 标题 + 正文」，来源编号用于引用。

为什么这条必须是守卫:
    ① 编号漂移 ⇒ 模型引用的 `[3]` 指向另一条内容。
       症状是"答案看着有引用，点进去对不上" —— 用户无法自查，也没有任何报错。
    ② 折叠时重新编号 ⇒ 同一个 bug 的另一种发作。
    ③ 预算失效 ⇒ 长文档把上下文撑爆 ⇒ 模型开始编造。

本守卫钉住:
    1. 编号从 1 连续递增，且折叠清单里的编号**与正文里的相同**。
    2. 单条正文被截到 500 字。
    3. 引用抽取能把 `[n]` 对回检索结果，并对不上的编号**如实标记**。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _api():
    from app.agent.kernel import knowledge

    return knowledge


def _result(count: int = 3, long_body: bool = False):
    k = _api()
    entries = []
    for i in range(1, count + 1):
        body = ("很长的一段正文。" * 200) if long_body and i == 1 else f"正文 {i}"
        entries.append(
            k.SearchEntry(
                index=i,
                source_id=f"pkg_demo_doc{i}_chunk_0",
                title=f"标题 {i}",
                content=body,
                doc_id=f"pkg_demo_doc{i}",
                truncated=long_body and i == 1,
            )
        )
    return k.SearchResult(entries=entries)


# ========== 性质 1: 编号 ==========


def test_entries_are_numbered_from_one():
    k = _api()
    text = k.format_entries(_result(3))
    assert "[1]" in text and "[2]" in text and "[3]" in text
    assert "[0]" not in text, "编号从 0 开始会让第一条引用变成第 0 条"


def test_folded_entries_keep_their_number():
    """折叠不改号 —— 折叠清单里的编号必须与正文里的**相同**。"""
    k = _api()
    result = _result(3, long_body=True)
    text = k.format_entries(result)
    assert "已折叠" in text, "超长正文没有被折叠"
    folded_line = [ln for ln in text.splitlines() if ln.startswith("[1] ") and "标题 1" in ln]
    assert folded_line, "折叠清单里没有 [1] 的标题"
    # 同一个编号在正文里出现一次、在折叠清单里出现一次
    assert text.count("[1]") >= 2, "折叠后编号被重排了"


def test_no_result_message_is_explicit():
    """空结果要**明确**说"没命中"，不能返回空串。"""
    k = _api()
    text = k.format_entries(k.SearchResult(entries=[]))
    assert "KB_EMPTY" in text, "空结果的提示丢了"


# ========== 性质 2: 预算 ==========


def test_entry_body_is_capped():
    k = _api()
    assert k.MAX_ENTRY_CHARS == 500, "单条正文上限应当是 500 字"


def test_format_mentions_document_read_for_folded_entries():
    """折叠时要告诉模型"可以读深" —— 否则它只能放弃这一条。"""
    k = _api()
    text = k.format_entries(_result(3, long_body=True))
    assert "document_read" in text


# ========== 性质 3: 引用抽取 ==========


def test_citations_map_back_to_retrieval_entries():
    k = _api()
    result = _result(3)
    payload = {"entries": [e.to_dict() for e in result.entries]}
    citations = k.extract_citations("如 [1] 与 [3] 所示。", payload)
    assert [c["index"] for c in citations] == [1, 3]
    assert all(c["known"] for c in citations), "能对上的引用不该标成未知"
    assert citations[0]["source"].startswith("pkg_demo_doc1")


def test_unknown_citation_is_reported_not_dropped():
    """模型引用了不存在的编号 ⇒ **如实标记**，不静默丢掉。"""
    k = _api()
    result = _result(2)
    payload = {"entries": [e.to_dict() for e in result.entries]}
    citations = k.extract_citations("见 [9]。", payload)
    assert len(citations) == 1
    assert citations[0]["known"] is False, "对不上的引用必须标成未知"


def test_answer_without_citations_yields_empty_list():
    k = _api()
    assert k.extract_citations("没有引用的答案。", {"entries": []}) == []
