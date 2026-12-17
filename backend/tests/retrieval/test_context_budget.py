"""
================================================================
测试: Inline & Spill 上下文长度预算（context_index.build_context_text）
================================================================
Super-agent 架构对齐 批次 5 的守卫（specs/super-agent-alignment-spec.md §6）。

守的不变量:
  C1  编号稳定性: 预算截断**不得改变**任何条目的 [n] 编号 —— 行首编号
      集合在截断前后完全一致(含跳号)。读侧契约不能断。
  C2  citation 自洽: 截断后的 context_text 过**读侧**引用解析
      (切片 1 后 = app/agent/kernel/knowledge.py::extract_citations),
      编号对得上(读侧真的认它)。
  C3  确定性截断: 按检索排序优先 Inline; 超线的那条起全部进 Spill;
      同输入两次调用结果逐字相同(不是 LLM 挑选)。
  C4  至少一条 Inline: 第一条整条超预算也 Inline —— 空上下文比超预算更糟。
  C5  Spill 形态: 一行 [n] (标签) 标题 + 末尾可展开标注; 标注里列出的
      编号与实际折叠条目一致。
  C6  逃生舱: 开关关闭 → 无预算(与升级前逐字一致); 开关开启 → 预算生效。
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _mk_entry(n: int, source: str = "vector", para: str = "字") -> dict:
    return {"source": source, "content": f"第{n}条：" + para * 60}


@pytest.fixture(autouse=True)
def _iso(tmp_db_path):
    from app import settings_store

    settings_store.reset_for_tests()
    yield
    settings_store.invalidate_switch_cache()


def _all_line_start_ids(text: str) -> set[int]:
    out = set()
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and "]" in s:
            try:
                out.add(int(s[1 : s.index("]")]))
            except ValueError:
                pass
    return out


# ---------------------------------------------------------------- C1 编号稳定
def test_budget_never_renumbers():
    from app.knowledge.retrieval.context_index import build_context_text

    results = [
        {"source": "vector", "content": ""},
        {"source": "vector", "content": "条目二内容 " * 30},
        {"source": "bm25", "content": "条目三内容 " * 30},
        {"source": "graph", "content": "条目四内容 " * 30},
    ]
    full = build_context_text(results, budget=None)
    tight = build_context_text(results, budget=100)
    assert _all_line_start_ids(full) == {2, 3, 4}, "基线: 跳号契约"
    assert _all_line_start_ids(tight) == {2, 3, 4}, "⭐ 截断不得改号"
    # 原文编号顺序在两个版本里一致
    ids = sorted(_all_line_start_ids(tight))
    assert ids == sorted(_all_line_start_ids(full))


# ---------------------------------------------------------------- C2 citation 自洽
def test_citation_reader_accepts_budgeted_text():
    """⭐ 截断后的文本过**读侧**校验, 编号对得上(读侧真的认它)。

    切片 1 迁移说明 (2026-12-06):
      旧读侧是 `app/agents/citation.py`（随旧编排删除）⇒ 读侧换成
      `app/agent/kernel/knowledge.py::extract_citations`（当前架构里唯一的
      引用编号解析口）。
      判据不变：**写侧渲染出来的 [n]，读侧必须原样解析回来**，
      且答案引用被折叠条目的编号时不得误报"引用不存在"。
    """
    from app.agent.kernel.knowledge import extract_citations
    from app.knowledge.retrieval.context_index import build_context_text, numbered_entries

    results = [_mk_entry(i) for i in range(1, 7)]
    text = build_context_text(results, budget=200)
    ids_in_text = _all_line_start_ids(text)
    assert ids_in_text == {1, 2, 3, 4, 5, 6}

    # 读侧的输入形状 = 写侧编号后的条目
    entries = [
        {
            "index": idx,
            "id": f"doc-{idx}",
            "title": "",
            "content": item.get("content", ""),
            "doc_id": f"doc-{idx}",
        }
        for idx, item in numbered_entries(results)
    ]

    # ⭐ 读侧真的认它: 写侧渲染的编号集合 == 读侧解析出的编号集合
    parsed = extract_citations(text, {"entries": entries})
    assert {c["index"] for c in parsed} == ids_in_text, (
        f"写侧编号 {sorted(ids_in_text)} 与读侧解析 "
        f"{sorted(c['index'] for c in parsed)} 不一致 —— "
        "引用校验与来源面板会指向不同的证据"
    )
    assert all(c["known"] is True for c in parsed), (
        "读侧把写侧自己的编号判成了未知 —— 引用校验会误报"
    )

    # 答案引用被折叠条目的编号, 不得误报"引用不存在"
    cited = extract_citations("根据[4]与[6]的说法……", {"entries": entries})
    unknown = [c for c in cited if not c["known"]]
    assert not unknown, f"引用了存在的编号却被判成未知: {unknown}"


# ---------------------------------------------------------------- C3 确定性
def test_deterministic_truncation_by_retrieval_order():
    from app.knowledge.retrieval.context_index import build_context_text

    results = [_mk_entry(i) for i in range(1, 6)]
    a = build_context_text(results, budget=260)
    b = build_context_text(results, budget=260)
    assert a == b, "同输入两次结果必须逐字相同"
    # 检索序优先: [1] 必须是全文 Inline, 最后的条目必须被折叠
    assert "第1条：" in a and a.count("第5条：") >= 1
    lines = [ln for ln in a.splitlines() if ln.startswith("[5]")]
    assert len(lines) == 1 and lines[0].endswith("…"), "[5] 应是单行折叠态"


# ---------------------------------------------------------------- C4 至少一条
def test_first_entry_always_inline_even_if_over_budget():
    from app.knowledge.retrieval.context_index import build_context_text

    results = [{"source": "vector", "content": "超大条目 " * 500}]
    text = build_context_text(results, budget=50)
    assert "超大条目" in text, "空上下文比超预算更糟: 第一条必须 Inline"


# ---------------------------------------------------------------- C5 Spill 形态
def test_spill_footer_lists_exact_ids():
    from app.knowledge.retrieval.context_index import build_context_text

    results = [_mk_entry(i) for i in range(1, 6)]
    text = build_context_text(results, budget=265)
    assert "已折叠" in text and "可要求展开" in text
    # footer 声明的编号与实际折叠的行首编号一致(不许 footer 说一套行另一套)
    footer = [ln for ln in text.splitlines() if "已折叠" in ln][0]
    import re

    declared = {int(x) for x in re.findall(r"\d+", footer.split("编号 [")[1].split("]")[0])}
    # 全文行首编号 = footer 声明 ∪ Inline 的编号; 折叠行数 = len(declared)
    folded_lines = [
        ln
        for ln in text.splitlines()
        if ln.startswith("[") and int(ln[1 : ln.index("]")]) in declared and "…" in ln
    ]
    assert len(folded_lines) == len(declared)


# ---------------------------------------------------------------- C6 逃生舱
def test_switch_off_means_verbatim_no_budget():
    from app import settings_store
    from app.knowledge.retrieval.context_index import build_context_text

    assert settings_store.is_switch_enabled("super_agent.context_budget") is False
    results = [_mk_entry(i) for i in range(1, 6)]
    assert build_context_text(results) == build_context_text(results, budget=None)
    # 开关关闭时, 即便 config 里预算很小也不截断: 与升级前逐字一致
    baseline = build_context_text(results, budget=10**9)
    assert build_context_text(results) == baseline


def test_switch_on_applies_config_budget(monkeypatch):
    from app import settings_store
    from app.config import settings as cfg
    from app.knowledge.retrieval.context_index import build_context_text

    settings_store.set_switch("super_agent.context_budget", True)
    results = [_mk_entry(i) for i in range(1, 6)]
    monkeypatch.setattr(cfg, "CONTEXT_CHAR_BUDGET", 260)
    switched = build_context_text(results)
    assert switched == build_context_text(results, budget=260), (
        "开关开启: 预算取 config, 与显式传同值一致"
    )
    assert "已折叠" in switched


def test_empty_results_verbatim():
    from app.knowledge.retrieval.context_index import build_context_text

    assert build_context_text([]) == "未找到相关上下文信息。"
    assert build_context_text(None) == "未找到相关上下文信息。"
