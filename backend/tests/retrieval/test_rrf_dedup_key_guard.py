"""
================================================================
守卫: RRF 去重键必须 id 优先 (P9, ai-system-optimization-2026-10-04 §遗留)
2026-11-06 批次 8-AH 实施
================================================================

历史缺陷: `rrf_fuse` 曾用 `content[:100]` 做去重键 ——
  · 不同事实只要**前 100 字符相同**就被当成同一条, RRF 分数灌进同一个桶,
    排名被挤压 (低概率但真实: 模板化 FAQ / 相同开头的问题对);
  · 数据更新后同 id 不同内容也各自成键, 同一来源出现两次双倍权重。

修复: 去重键 = **id**（身份的唯一定义）。文档导入路径 id 带 uuid 永不撞;
seed 的 faq-N 确定性 id 与"先清空再灌"自洽。

⚠️ 2026-12-10 (切片 5): 原用例打的是 `app/knowledge/retrieval/graph_rag.py::rrf_fuse`
   —— 那个模块随 Milvus 一起退役 ⇒ 改测**活路径**
   `app/agent/kernel/knowledge.py::_rrf_fuse`（同一套语义：id 优先、首次出现胜出、
   分数按 1/(k+rank) 叠加）。

   ⭐ 活路径的去重键**只有 id 一级**（旧实现还有"无 id ⇒ 全文摘要"那一级，
   现在没有）⇒ 本文件把"条目必须带 id"钉成契约：没有 id 的条目会**直接报错**
   （而不是悄悄回落到内容前缀 —— 那正是 P9 缺陷本身）。
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.agent.kernel.knowledge import _rrf_fuse  # noqa: E402

#: RRF 常数（标准取 60）—— 与 `knowledge._RRF_K` 同源。
_K = 60


def test_same_id_different_content_fuses_to_one():
    """同 id 不同内容 ⇒ 同一条 (身份是 id, 不是内容)。"""
    fused = _rrf_fuse([
        [{"id": "faq-7", "text": "新版本的报销流程说明"}],
        [{"id": "faq-7", "text": "旧版本的报销流程说明(已过时)"}],
    ])
    assert len(fused) == 1, f"同 id 必须合并, 实际 {len(fused)} 条"
    # 首次出现的 item 胜出 (历史语义保留)
    assert fused[0]["text"] == "新版本的报销流程说明"


def test_different_id_same_content_prefix_stays_separate():
    """不同 id + 前 100 字符相同 ⇒ **不合并** (历史缺陷的主场景)。"""
    shared = "报销流程如下, 请先在 OA 系统提交申请单, 然后上传发票扫描件, 等待直属主管审批。" * 3
    fused = _rrf_fuse([
        [{"id": "faq-a", "text": shared + " 差旅版"}],
        [{"id": "faq-b", "text": shared + " 招待版"}],
    ])
    assert len(fused) == 2, (
        f"不同 id 的不同事实被 content 前缀合并成 {len(fused)} 条 —— "
        f"P9 回潮 (content[:100] 去重键)"
    )


def test_no_id_same_prefix_different_full_stays_separate():
    """无 id + 前 100 字符相同 + 全文不同 ⇒ 不合并。

    这条就是状态看板 P9 判据 (_p9_fixed) 的原文场景 —— 全文摘要那一级
    必须满足它, 否则看板守卫红。
    """
    head = "A" * 100
    fused = _rrf_fuse([
        [{"id": "a", "text": head + "-x"}],
        [{"id": "b", "text": head + "-y"}],
    ])
    assert len(fused) == 2, "同前缀不同全文被合并 ⇒ P9 未修"


def test_cross_path_duplicate_scores_are_summed():
    """跨路同 id ⇒ 合并成一条, 且两路的 RRF 分数**叠加**。

    为什么重要: 同一份资料在向量路与 BM25 路都命中 ⇒ 它确实是更相关的
    ⇒ 分数叠加是"多路共识"的表达, 不是重复计数。
    """
    fused = _rrf_fuse([
        [{"id": "doc-1", "text": "同一份资料"}],
        [{"id": "doc-1", "text": "同一份资料"}],
        [{"id": "doc-2", "text": "只在一路出现的资料"}],
    ])
    by_id = {f["id"]: f for f in fused}
    assert len(fused) == 2, f"跨路同 id 必须合并, 实际 {len(fused)} 条"
    assert by_id["doc-1"]["score"] == pytest.approx(2.0 / (_K + 1)), (
        "跨路命中的分数必须是两路之和"
    )
    assert by_id["doc-2"]["score"] == pytest.approx(1.0 / (_K + 1))
    # 两路都命中的那条排前面（共识更强）
    assert fused[0]["id"] == "doc-1"


def test_rrf_formula_uses_rank_from_one():
    """⭐ 分数公式: 1/(k+rank)，**rank 从 1 起**（第 1 名拿 1/61）。

    ⭐ 为什么钉住起点: 写成 1/(k+rank-1) 会让首名的分数比标准 RRF 大一倍,
       融合结果整体偏斜 —— 而分数只用于**排序**，偏斜本身不报错，
       只会让"向量路第一条永远压过 BM25 第一条"。
    """
    fused = _rrf_fuse([[{"id": "a", "text": "x"}, {"id": "b", "text": "y"}]])
    assert fused[0]["score"] == pytest.approx(1.0 / (_K + 1))
    assert fused[1]["score"] == pytest.approx(1.0 / (_K + 2))


def test_empty_input_returns_empty():
    """空路列表 → 空结果。"""
    assert _rrf_fuse([]) == []
    assert _rrf_fuse([[]]) == []
    assert _rrf_fuse([[], []]) == []


def test_entry_without_id_is_a_hard_error():
    """⭐ 没有 id 的条目必须**报错**，不许悄悄回落到"内容前缀"键。

    为什么钉死: 回落到内容键就是 P9 缺陷本身（模板化 FAQ 被合并）。
    ⇒ 与其让它静默合并，不如当场炸出来（那一行代码会立刻被看见）。
    """
    with pytest.raises(KeyError):
        _rrf_fuse([[{"text": "没有 id 的一条事实"}]])
