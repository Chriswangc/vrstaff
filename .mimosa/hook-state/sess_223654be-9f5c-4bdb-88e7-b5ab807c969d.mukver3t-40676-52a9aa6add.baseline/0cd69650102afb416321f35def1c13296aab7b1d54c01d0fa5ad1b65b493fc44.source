"""
================================================================
测试: 三路混合检索 — RRF 融合 + BM25 关键词检索
（纯 Python 逻辑测试，不依赖 Docker/Infinity 服务）
================================================================
"""

import pytest
import os
import sys

# 让 import 能找到 app 包（从 tests/ 上一级目录）
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.retrieval.graph_rag import rrf_fuse
from app.retrieval.bm25 import BM25Index, _tokenize


# ============================================================
# RRF 融合测试
# ============================================================

def test_rrf_single_list():
    """单路 RRF = 原始排名（分数递减）"""
    items = [
        {"content": "支付网关 ERR-SYS5001"},
        {"content": "数据库连接池 ERR-DB3002"},
        {"content": "工单提交流程"},
    ]
    fused = rrf_fuse([items], k=60)
    assert len(fused) == 3
    assert fused[0]["content"] == "支付网关 ERR-SYS5001"
    # 第一名 RRF 分数 = 1/(60+0) = 0.01667
    assert fused[0]["rrf_score"] == round(1.0 / 60, 6)


def test_rrf_two_lists_overlap():
    """两路有重叠: 重叠文档分数叠加，排名靠前"""
    list_a = [{"content": "文档A"}, {"content": "文档B"}, {"content": "文档C"}]
    list_b = [{"content": "文档B"}, {"content": "文档D"}, {"content": "文档A"}]
    fused = rrf_fuse([list_a, list_b], k=60)
    # 文档A: 1/60 + 1/62, 文档B: 1/61 + 1/60 → 文档B 分数最高（两路都靠前）
    assert fused[0]["content"] == "文档B"
    assert fused[1]["content"] == "文档A"
    # 各分数应为两路之和
    assert fused[0]["rrf_score"] > fused[1]["rrf_score"]


def test_rrf_empty_lists():
    """空路列表 → 空结果"""
    assert rrf_fuse([]) == []
    assert rrf_fuse([[], []]) == []


def test_rrf_empty_content_skipped():
    """content 为空的项被跳过"""
    items = [{"content": ""}, {"content": "有效文档"}]
    fused = rrf_fuse([items])
    assert len(fused) == 1
    assert fused[0]["content"] == "有效文档"


# ============================================================
# BM25 测试（需要 jieba + rank_bm25，不需要 Infinity/Neo4j）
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
    import inspect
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