"""
================================================================
模块名: test_context_index_numbering_guard.py
作用: 引用编号契约的**唯一真相源** —— 写侧与读侧必须同源
级别: L0 守卫 (审计整改 A-4)
================================================================

缺陷 (2026-10-22, 缺陷 A-4):

    答案里的 [7] 在来源面板上永远找不到 —— 面板只显示 [1]..[5]。

    根因不是某一处写错, 而是**编号规则有两份**:

      · 写侧 app/retrieval/graph_rag.py::_build_context_text
        按 merged 全表序号 i+1 编号, **空 content 占号但不渲染**(跳号)
      · 读侧 app/api/chat.py 的 sources 事件
        先 [:5] 再滤空 content, 然后拿**数组下标**当编号

    两套规则各算各的, 于是答案与面板对不上号 —— 用户点不到依据,
    看起来像"编的"。

⭐ 本守卫锁三件事:
    1. 编号规则**只有一份**: graph_rag 的封装必须与 context_index 逐字一致,
       且必须**委托**给它 (不是抄一份);
    2. 编号按**原始位置**给, 空 content **占号但不渲染** —— 跳号是刻意的,
       编号必须与 merged 下标对得上, 侧车/评估才能反查来源;
    3. 写侧产出的文本与读侧解析出的编号**必须对得上**
       (context_index ↔ app/agents/citation.py)。

⚠️ 为什么要第 1 条(逐字一致 + 委托):
    只断言"编号集合相等"不够 —— 两份实现只要在**当前这批数据**上碰巧一致,
    守卫就绿; 而下一次有人只改一边, 数据一变就露馅, 那时守卫已经失去
    预警价值。逐字一致 + 委托断言把"两份实现"这件事本身变成不可能。
"""

import inspect
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agents.citation import context_citation_ids, context_citation_sources
from app.retrieval import graph_rag
from app.retrieval.context_index import (
    build_context_text,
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

    为什么必须跳号: 编号要与 merged 的**下标**对得上 —— 侧车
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
# 2. 唯一真相源: graph_rag 必须**委托**给 context_index
# ============================================================

def test_graph_rag_delegates_to_context_index():
    """
    ⭐ graph_rag._build_context_text 必须**委托**, 不是自己抄一份。

    只断言"输出相等"不够: 两份实现可以在当前数据上碰巧一致, 等有人
    只改一边、下次数据一变才露馅 —— 那时守卫已失去预警价值。
    断言"函数体里出现了 build_context_text(...)"把"两份实现"变成不可能。
    """
    src = inspect.getsource(graph_rag._build_context_text)
    assert "build_context_text(" in src, (
        "graph_rag._build_context_text 没有委托给 context_index.build_context_text —— "
        "编号规则又出现了第二份实现"
    )
    # 且不得再出现本地的编号逻辑 (enumerate + i+1 拼字符串)
    assert "i+1" not in src, (
        "graph_rag._build_context_text 里又出现了 i+1 编号 —— "
        "编号规则必须只在 context_index 一处"
    )


def test_graph_rag_output_equals_context_index():
    """两条路径的输出必须逐字相同 (委托的直接后果)。"""
    merged = _demo_merged()
    assert graph_rag._build_context_text(merged) == build_context_text(merged)
    assert graph_rag._build_context_text([]) == build_context_text([])


# ============================================================
# 3. 写侧 ↔ 读侧: 上下文文本里的编号必须能被 citation.py 解析回来
# ============================================================

def test_context_text_numbers_match_numbered_entries():
    """
    ⭐ 写侧产出与读侧解析必须对得上。

    这是整个契约的**闭合点**: safety 层用 citation.py 从 context_text
    解析编号去做引用校验, 前端面板用同一套编号渲染来源。
    两边对不上 = 校验的对象与用户看到的东西不是一回事。
    """
    merged = _demo_merged()
    text = build_context_text(merged)
    parsed = context_citation_ids(text)
    expected = [i for i, _ in numbered_entries(merged)]
    assert parsed == expected, (
        f"写侧编号 {expected} 与读侧解析 {parsed} 不一致 —— "
        "引用校验与来源面板会指向不同的证据"
    )


def test_context_source_labels_match_source_label():
    """来源标签写侧与读侧也要一致 (标签变了会导致校验/展示口径分叉)。"""
    merged = _demo_merged()
    text = build_context_text(merged)
    parsed = context_citation_sources(text)
    for idx, item in numbered_entries(merged):
        assert parsed.get(idx) == source_label(item.get("source", "")), (
            f"编号 {idx} 的来源标签写读不一致: 写侧 {source_label(item.get('source', ''))!r}, "
            f"读侧 {parsed.get(idx)!r}"
        )


def test_build_context_text_empty_result_is_readable():
    """
    ⚠️ 空结果返回**可读的中文兜底**而不是空串。

    这段文本会直接进 prompt: 空串会让模型以为"没有上下文", 于是自由发挥。
    """
    assert build_context_text([]) == "未找到相关上下文信息。"
    assert build_context_text(None) == "未找到相关上下文信息。"


def test_unknown_source_label_falls_back_to_raw():
    """未知来源回落成原始值而不是空串 (空串会让 [n] () 看起来像格式坏了)。"""
    assert source_label("mcp_custom") == "mcp_custom"
    assert source_label("") == ""
