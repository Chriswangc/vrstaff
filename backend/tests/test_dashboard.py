"""
================================================================
测试: 首页大盘聚合 - 纯函数
（端点本身依赖 SQLite/Neo4j/ChromaDB 真实连接, 仅在 Docker 环境跑;
  这里只测可独立运行的聚合纯函数, 与 conftest 装好的 jieba stub 配合）
================================================================
"""

import datetime

import pytest

from app.api.dashboard import (
    aggregate_hot_keywords,
    aggregate_hot_questions,
    fill_trend_gaps,
    normalize_question,
    _is_meaningful_token,
)


# ============================================================
# 1. _is_meaningful_token
# ============================================================

def test_is_meaningful_token_rejects_single_char():
    assert _is_meaningful_token("我") is False
    assert _is_meaningful_token("a") is False


def test_is_meaningful_token_rejects_pure_punct():
    assert _is_meaningful_token("...") is False
    assert _is_meaningful_token("!!!") is False
    assert _is_meaningful_token("（）") is False
    assert _is_meaningful_token("   ") is False


def test_is_meaningful_token_rejects_pure_digit():
    assert _is_meaningful_token("12345") is False
    assert _is_meaningful_token("3.14") is False


def test_is_meaningful_token_rejects_extra_stopwords():
    assert _is_meaningful_token("的") is False
    assert _is_meaningful_token("了") is False


def test_is_meaningful_token_accepts_chinese():
    assert _is_meaningful_token("支付") is True
    assert _is_meaningful_token("网关") is True


# ============================================================
# 2. aggregate_hot_keywords
# ============================================================

def test_aggregate_hot_keywords_with_injected_tokenizer():
    """注入中文分词风格的 tokenizer, 验证过滤 + 计数"""
    def cn_tokenize(text: str) -> list[str]:
        # 模拟 jieba 对业务短语 "支付网关"/"订单中心" 的切分
        mapping = {
            "支付网关": ["支付", "网关"],
            "订单中心": ["订单", "中心"],
        }
        for phrase, tokens in mapping.items():
            text = text.replace(phrase, " ".join(tokens))
        return text.split()
    contents = [
        "支付网关 怎么 配置",
        "支付网关 无法 连接",
        "订单中心 如何 登录",
    ]
    result = aggregate_hot_keywords(contents, top_n=10, tokenizer=cn_tokenize)
    # 计数: 支付(2) 网关(2) 订单(1) 中心(1) 配置(1) 无法(1) 连接(1) 如何(1) 登录(1)
    counts = {r["keyword"]: r["count"] for r in result}
    assert counts["支付"] == 2
    assert counts["网关"] == 2
    assert counts["订单"] == 1
    # 停用词不出现
    assert "的" not in counts
    assert "了" not in counts


def test_aggregate_hot_keywords_empty():
    assert aggregate_hot_keywords([], tokenizer=lambda t: t.split()) == []


def test_aggregate_hot_keywords_filters_extra_stopwords():
    """'的' '了' 等业务停用词不计入 Top N"""
    def cn_tokenize(text: str) -> list[str]:
        # 模拟分词: 助词独立, 业务词两两切
        mapping = {
            "的支付网关": ["的", "支付", "网关"],
            "了支付网关": ["了", "支付", "网关"],
            "支付网关": ["支付", "网关"],
        }
        return mapping.get(text, list(text))
    contents = ["的支付网关", "了支付网关", "支付网关"]
    result = aggregate_hot_keywords(contents, tokenizer=cn_tokenize, top_n=10)
    keywords = {r["keyword"] for r in result}
    assert "的" not in keywords
    assert "了" not in keywords
    # '支付' 是 2 字, 不在停用词表, 应出现
    assert "支付" in keywords
    # '网关' 同样
    assert "网关" in keywords


def test_aggregate_hot_keywords_top_n_limit():
    tokenizer = lambda t: t.split()
    contents = ["苹果 香蕉 葡萄 橙子 西瓜 桃子"] * 3
    result = aggregate_hot_keywords(contents, tokenizer=tokenizer, top_n=3)
    assert len(result) == 3
    counts = [r["count"] for r in result]
    assert counts == sorted(counts, reverse=True)


def test_aggregate_hot_keywords_uses_jieba_by_default():
    """未传 tokenizer 时, 应调用 jieba.lcut (conftest 装的 stub)"""
    from app.api.dashboard import aggregate_hot_keywords as fn
    # conftest 的 jieba stub: lcut = list(text) 即 char-level
    # 单字会被 _is_meaningful_token 过滤 → 全部 0 → 空列表
    # 这只是确认默认路径不报错 + 不引入未装依赖
    result = fn(["支付网关怎么配置"], top_n=10)
    # 字符级分词 → 全是单字 → 全被过滤
    assert result == []


# ============================================================
# 3. normalize_question
# ============================================================

def test_normalize_question_strips_and_collapses():
    assert normalize_question("  支付  网关  ") == "支付 网关"
    assert normalize_question("支付\n网关\t如何") == "支付 网关 如何"
    assert normalize_question("") == ""
    assert normalize_question(None) == ""


# ============================================================
# 4. aggregate_hot_questions
# ============================================================

def test_aggregate_hot_questions_dedupes_by_normalize():
    contents = [
        "支付网关怎么配置",
        "  支付网关怎么配置  ",   # 归一化后一样
        "订单中心如何登录",
        "支付网关怎么配置",       # 第三次问
    ]
    result = aggregate_hot_questions(contents, top_n=5)
    assert result[0]["question"] == "支付网关怎么配置"
    assert result[0]["count"] == 3
    assert result[1]["question"] == "订单中心如何登录"
    assert result[1]["count"] == 1


def test_aggregate_hot_questions_top_n_order():
    contents = [f"问题{i}" for i in range(10)] + ["问题3"]
    result = aggregate_hot_questions(contents, top_n=3)
    assert len(result) == 3
    # "问题3" 出现 2 次, 应排第一
    assert result[0]["question"] == "问题3"
    assert result[0]["count"] == 2
    # 其余 count 都为 1, 不必再校验顺序


def test_aggregate_hot_questions_empty():
    assert aggregate_hot_questions([]) == []


# ============================================================
# 5. fill_trend_gaps
# ============================================================

def test_fill_trend_gaps_30_days():
    data = {"2026-09-17": 5, "2026-09-18": 3}
    end = datetime.datetime(2026, 9, 18, 12, 0, 0)
    out = fill_trend_gaps(data, days=30, end_date=end)
    assert len(out) == 30
    assert out[-1]["date"] == "2026-09-18"
    assert out[-1]["count"] == 3
    assert out[-2]["date"] == "2026-09-17"
    assert out[-2]["count"] == 5
    zero_days = [x for x in out if x["count"] == 0]
    assert len(zero_days) == 28


def test_fill_trend_gaps_handles_empty():
    out = fill_trend_gaps({}, days=7, end_date=datetime.datetime(2026, 9, 18))
    assert len(out) == 7
    assert all(x["count"] == 0 for x in out)


def test_fill_trend_gaps_chronological_order():
    out = fill_trend_gaps({}, days=5, end_date=datetime.datetime(2026, 9, 18))
    dates = [x["date"] for x in out]
    assert dates == ["2026-09-14", "2026-09-15", "2026-09-16", "2026-09-17", "2026-09-18"]
