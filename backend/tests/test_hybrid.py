"""
================================================================
测试: 检索融合 (RRF) + BM25 关键词检索
（纯 Python 逻辑测试，不依赖 Docker / PG / Neo4j 服务）
================================================================

⚠️ 2026-12-10 (切片 5): 原来本文件从 `app/knowledge/retrieval/graph_rag.py` 导入
   `rrf_fuse` —— 那个模块随 Milvus 一起退役 ⇒ 改测**活路径**
   `app/agent/kernel/knowledge.py::_rrf_fuse`（同一套语义：1/(k+rank) 融合、
   id 去重、首次出现胜出）。

   ⭐ 删掉一条用例: 「content 为空的项被跳过」。
   活路径的去重键是 **id**（不是内容），正文空不空与去重无关；
   「空正文不得进 prompt」这条性质改由
   `tests/test_retrieval_content_integrity.py` 在新契约下守。
"""

import os
import sys

import pytest

# 让 import 能找到 app 包（从 tests/ 上一级目录）
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.agent.kernel.knowledge import _rrf_fuse  # noqa: E402
from app.knowledge.retrieval.bm25 import BM25Index, _tokenize  # noqa: E402

# ============================================================
# RRF 融合测试
# ============================================================

def test_rrf_single_list():
    """单路 RRF = 原始排名（分数递减）"""
    items = [
        {"id": "a", "text": "支付网关 ERR-SYS5001"},
        {"id": "b", "text": "数据库连接池 ERR-DB3002"},
        {"id": "c", "text": "工单提交流程"},
    ]
    fused = _rrf_fuse([items])
    assert len(fused) == 3
    assert fused[0]["text"] == "支付网关 ERR-SYS5001"
    # 第一名 RRF 分数 = 1/(60+1) = 0.016393（rank 从 1 起）
    assert fused[0]["score"] == pytest.approx(1.0 / 61)


def test_rrf_two_lists_overlap():
    """两路有重叠: 重叠文档分数叠加，排名靠前"""
    list_a = [
        {"id": "a", "text": "文档A"},
        {"id": "b", "text": "文档B"},
        {"id": "c", "text": "文档C"},
    ]
    list_b = [
        {"id": "b", "text": "文档B"},
        {"id": "d", "text": "文档D"},
        {"id": "a", "text": "文档A"},
    ]
    fused = _rrf_fuse([list_a, list_b])
    # 文档A: 1/61 + 1/63, 文档B: 1/62 + 1/61 → 文档B 分数最高（两路都靠前）
    assert fused[0]["text"] == "文档B"
    assert fused[1]["text"] == "文档A"
    # 各分数应为两路之和
    assert fused[0]["score"] > fused[1]["score"]


def test_rrf_empty_lists():
    """空路列表 → 空结果"""
    assert _rrf_fuse([]) == []
    assert _rrf_fuse([[], []]) == []


# ============================================================
# BM25 测试（需要 jieba + rank_bm25，不需要 PG/Neo4j）
# ============================================================

def test_tokenize_chinese():
    """jieba 中文分词"""
    tokens = _tokenize("支付网关报错 ERR-SYS5001")
    assert isinstance(tokens, list)
    assert len(tokens) > 0
    # "ERR-SYS5001" 不会被 jieba 拆碎
    assert any("5001" in t for t in tokens)


def test_bm25_search_exact_keyword():
    """BM25 精确匹配错误码"""
    index = BM25Index()
    index.build([
        {"id": "faq_0", "text": "支付网关报 ERR-SYS5001 超时怎么处理？检查网关超时配置和健康检查。"},
        {"id": "faq_1", "text": "数据库连接池耗尽 ERR-DB3002 如何排查？查看慢查询和连接池上限。"},
        {"id": "faq_2", "text": "如何提交工单？在工单系统填写标题和优先级。"},
    ])
    results = index.search("ERR-SYS5001", top_k=2)
    assert len(results) >= 1
    assert results[0]["id"] == "faq_0"
    assert results[0]["score"] > 0


def test_bm25_search_no_match():
    """query 词不在语料中 → 全 0 分 → 返回空列表

    注意: 此测试依赖真实 BM25Okapi 返回 0 分给不匹配的 query.
    在 stub 环境 (无 rank_bm25 安装) 下 fake 总返回非 0 分, 需跳过.
    """
    try:
        import rank_bm25
        if not hasattr(rank_bm25, 'BM25Okapi') or rank_bm25.BM25Okapi.__module__ == '__fake__':
            pytest.skip("rank_bm25 is a stub (no real BM25Okapi)")
    except ImportError:
        pytest.skip("rank_bm25 not installed")
    # 检查是否是真实模块 (不是 conftest stub)
    if 'conftest' in str(rank_bm25.BM25Okapi):
        pytest.skip("rank_bm25 is a conftest stub")
    index = BM25Index()
    index.build([
        {"id": "faq_0", "text": "支付网关配置"},
        {"id": "faq_1", "text": "数据库连接"},
    ])
    results = index.search("火星探测器", top_k=5)
    assert results == []  # 过滤 score<=0


def test_bm25_save_load(tmp_path):
    """索引持久化与加载

    注: 语料需 ≥3 文档且 query 词只命中其中 1 篇 — 真实 BM25Okapi 在
    单文档语料下 IDF 为负 (ln(0.5/1.5) < 0), 会被 search 的 score>0
    过滤器裁掉; 生产语料 (数百条) 不存在此问题.
    """
    index_path = str(tmp_path / "bm25_test.pkl")
    index = BM25Index()
    index.build([
        {"id": "faq_0", "text": "灰度发布怎么做"},
        {"id": "faq_1", "text": "数据库连接池配置"},
        {"id": "faq_2", "text": "报销流程说明"},
    ])
    index.save(index_path)

    loaded = BM25Index.load(index_path)
    assert loaded.ids == ["faq_0", "faq_1", "faq_2"]
    results = loaded.search("灰度发布", top_k=1)
    assert len(results) == 1
    assert results[0]["id"] == "faq_0"


def test_bm25_empty_index():
    """空语料 → search 返回空"""
    index = BM25Index()
    # 不 build，直接 search
    assert index.search("anything", top_k=5) == []
