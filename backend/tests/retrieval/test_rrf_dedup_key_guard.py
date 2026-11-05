"""
================================================================
守卫: RRF 去重键必须 id 优先 (P9, ai-system-optimization-2026-10-04 §遗留)
2026-11-06 批次 8-AH 实施
================================================================

历史缺陷: `rrf_fuse` 曾用 `content[:100]` 做去重键 ——
  · 不同事实只要**前 100 字符相同**就被当成同一条, RRF 分数灌进同一个桶,
    排名被挤压 (低概率但真实: 模板化 FAQ / 相同开头的问题对);
  · 数据更新后同 id 不同内容也各自成键, 同一来源出现两次双倍权重。

修复: 三级键 —— ① 有 id ⇒ id 是身份; ② 无 id ⇒ **全文摘要**(sha256)做键:
  同全文才算同一条 (跨路真重复仍被合并), 同前缀不同全文正确分开
  (状态看板 P9 判据 `_p9_fixed` 用的正是"无 id 同前缀"场景); ③ 空内容跳过。
  文档导入路径 id 带 uuid 永不撞; seed 的 faq-N 确定性 id 与"先清空再灌"自洽。

能红证明: 把 graph_rag.py 的 key 还原成 `content[:100]` ⇒ 本文件红
(登记于 scripts/dev/verify_e2e_catches_regressions.py)。
================================================================
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.retrieval.graph_rag import rrf_fuse  # noqa: E402


def test_same_id_different_content_fuses_to_one():
    """同 id 不同内容 ⇒ 同一条 (身份是 id, 不是内容)。"""
    fused = rrf_fuse([
        [{"id": "faq-7", "content": "新版本的报销流程说明"}],
        [{"id": "faq-7", "content": "旧版本的报销流程说明(已过时)"}],
    ])
    assert len(fused) == 1, f"同 id 必须合并, 实际 {len(fused)} 条"
    # 首次出现的 item 胜出 (历史语义保留)
    assert fused[0]["content"] == "新版本的报销流程说明"


def test_different_id_same_content_prefix_stays_separate():
    """不同 id + 前 100 字符相同 ⇒ **不合并** (历史缺陷的主场景)。"""
    shared = "报销流程如下, 请先在 OA 系统提交申请单, 然后上传发票扫描件, 等待直属主管审批。" * 3
    fused = rrf_fuse([
        [{"id": "faq-a", "content": shared + " 差旅版"}],
        [{"id": "faq-b", "content": shared + " 招待版"}],
    ])
    assert len(fused) == 2, (
        f"不同 id 的不同事实被 content 前缀合并成 {len(fused)} 条 —— "
        f"P9 回潮 (content[:100] 去重键)"
    )


def test_no_id_same_content_merges():
    """无 id + 全文相同 ⇒ 合并 (跨路真重复的既有语义保留)。"""
    fused = rrf_fuse([
        [{"content": "没有 id 的一条事实"}],
        [{"content": "没有 id 的一条事实"}],
    ])
    assert len(fused) == 1


def test_no_id_same_prefix_different_full_stays_separate():
    """无 id + 前 100 字符相同 + 全文不同 ⇒ 不合并。

    这条就是状态看板 P9 判据 (_p9_fixed) 的原文场景 —— 三级键的②级
    (全文摘要) 必须满足它, 否则看板守卫红。
    """
    head = "A" * 100
    fused = rrf_fuse([
        [{"content": head + "-x"}],
        [{"content": head + "-y"}],
    ])
    assert len(fused) == 2, "同前缀不同全文被合并 ⇒ P9 未修"


def test_id_none_same_content_merges():
    """id 显式为 None ⇒ 走全文摘要键 (get 的 None 分支)。"""
    fused = rrf_fuse([
        [{"id": None, "content": "内容甲"}],
        [{"id": None, "content": "内容甲"}],
    ])
    assert len(fused) == 1


def test_id_none_falls_back_to_content_key():
    """id 显式为 None ⇒ 回落 content 键 (get 的 None 分支)。"""
    fused = rrf_fuse([
        [{"id": None, "content": "内容甲"}],
        [{"id": None, "content": "内容甲"}],
    ])
    assert len(fused) == 1
