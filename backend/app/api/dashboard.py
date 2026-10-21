"""
================================================================
模块名: dashboard.py
作用: 首页大盘统计聚合 API — 一次性返回 KPI / 趋势 / 热点 / 图谱 / 文档 / FAQ

设计思路:
  1. 为什么单端点聚合?
     → 前端首屏一次拉取, 避免 6 个并发请求.
     → 聚合后内部可做并行优化(线程池), demo 数据量级同步足够.
  2. 为什么 Neo4j / ChromaDB 失败不抛 500?
     → 单点异常不应让整个大盘空白. 优雅降级返回 0 / [].
     → 与 graph_rag 的多路降级策略保持一致.
  3. 为什么 jieba 热点用纯函数 + tokenize 注入?
     → 便于测试 (conftest 装的是字符级 stub); 生产用 jieba.lcut.
     → 业务代码不直接 import jieba, 而是延迟到函数体内,
       避免模块加载时拖入 jieba 初始化副作用.
  4. 为什么 mask_sensitive 二次过热点文本?
     → 入库时已脱敏, 二次保险; 展示前最后一道关.
================================================================
"""

import logging
import re
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends

from app.api.conversation import get_db
from app.api.deps import UserContext, get_current_user
from app.config import settings
from app.utils.security import mask_sensitive
from app.utils.watchdog import call_with_budget

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

logger = logging.getLogger(__name__)


# ============================================================
# 纯函数: 提问热点聚合 (可独立测试, 无外部副作用)
# ============================================================

# 业务停用词 (BM25 检索用了核心停用词; 大盘另加常见标点/语气词)
_EXTRA_STOPWORDS = frozenset({
    '的', '了', '呢', '吧', '啊', '哦', '嗯', '哈', '嘛', '呀', '吗',
    ',', '，', '.', '。', '!', '！', '?', '？', ';', '；', ':', '：',
    '"', ''', ''', '(', ')', '（', '）', '[', ']', '【', '】',
    '{', '}', '/', '\\', '|', '-', '_', '+', '=', '*', '&', '^',
    '%', '$', '#', '@', '~', '`', '<', '>',
})

# 纯标点/空白 token 过滤: \W 在 Python 3 re.UNICODE 下不包含中文
_PUNCT_PATTERN = re.compile(r'^[\s\W_]+$', re.UNICODE)


def _is_meaningful_token(tok: str) -> bool:
    """过滤: 长度>=2, 非纯数字/标点/空白, 不在业务停用词表."""
    if len(tok) < 2:
        return False
    if tok in _EXTRA_STOPWORDS:
        return False
    if _PUNCT_PATTERN.match(tok):
        return False
    # 纯数字或小数 (3.14 / 1,234 / 100%) 这类不算关键词
    if tok.isdigit():
        return False
    if re.fullmatch(r"\d+([.,]\d+)*%?", tok):
        return False
    return True


def aggregate_hot_keywords(
    contents: Iterable[str],
    top_n: int = 10,
    tokenizer: Callable[[str], list[str]] | None = None,
) -> list[dict]:
    """
    对用户提问文本集合做关键词聚合, 返回 Top N.

    参数:
        contents: 用户问题原文列表
        top_n: 返回前 N 个关键词
        tokenizer: 分词函数; 默认为 jieba.lcut (生产); 测试可注入

    返回:
        [{"keyword": str, "count": int}, ...] 按 count 降序
    """
    if tokenizer is None:
        import jieba
        tokenizer = jieba.lcut

    counter: Counter = Counter()
    for text in contents:
        if not text:
            continue
        tokens = tokenizer(text or "")
        for tok in tokens:
            tok = tok.strip()
            if _is_meaningful_token(tok):
                counter[tok] += 1
    return [{"keyword": k, "count": c} for k, c in counter.most_common(top_n)]


_WS_PATTERN = re.compile(r'\s+')


def normalize_question(text: str) -> str:
    """归一化提问文本用于高频问题去重: 去首尾空白 + 折叠内部空白."""
    if not text:
        return ""
    return _WS_PATTERN.sub(' ', text).strip()


def aggregate_hot_questions(
    contents: Iterable[str],
    top_n: int = 5,
) -> list[dict]:
    """
    对用户提问文本集合做归一化去重计数, 返回 Top N 高频问题.

    返回:
        [{"question": str, "count": int}, ...]
    """
    counter: Counter = Counter()
    for text in contents:
        norm = normalize_question(text or "")
        if norm:
            counter[norm] += 1
    return [
        {"question": q, "count": c}
        for q, c in counter.most_common(top_n)
    ]


def fill_trend_gaps(
    date_counts: dict,
    days: int = 30,
    end_date: datetime | None = None,
) -> list[dict]:
    """
    把日期计数字典补齐成连续 N 天, 缺失日补 0. 顺序: 早→晚.

    参数:
        date_counts: {"YYYY-MM-DD": count, ...}
        days: 总天数
        end_date: 终止日期; 默认今天
    """
    if end_date is None:
        end_date = datetime.now()
    out: list[dict] = []
    for i in range(days - 1, -1, -1):
        d = (end_date - timedelta(days=i)).strftime("%Y-%m-%d")
        out.append({"date": d, "count": int(date_counts.get(d, 0))})
    return out


# ============================================================
# 外部存储聚合 (含降级)
# ============================================================

def _neo4j_stats() -> dict:
    """获取图谱节点/关系总数 + 按 label 分组. 失败返回 0/[].

    Document 节点从 label 分组中排除(导入文档会撑大基数, 单独看 KPI 即可)。

    ⚠️ 三条查询都放进**看门狗预算**: 故障形态不是"连不上"(那个 except 已经能接住),
      而是"连上了、查询永不返回"。少了预算, 概览页就永久停在骨架屏。
    """
    def _collect() -> dict:
        from app.kg.queries import get_neo4j_driver

        driver = get_neo4j_driver()
        with driver.session() as session:
            total = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
            rels = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()["c"]
            # ⚠️⚠️ 必须用 **`.data()`**, 不能用 `.fetchall()`。
            #   `.fetchall()` 是 **sqlite3** 的 API —— neo4j 驱动的 `Result`
            #   根本没有这个方法(实测 neo4j 5.28.6: public methods = closed/
            #   consume/data/fetch/graph/keys/peek/single/to_df/to_eager_result/
            #   value/values)。
            #   写错的后果不是报错, 是**整块图谱统计恒为 0**:
            #   AttributeError → 被看门狗吞掉 → 降级成
            #   {"node_count": 0, "relation_count": 0, "graph_labels": []}
            #   → 概览页显示"图谱是空的", 而图谱里其实有节点。
            #   ⚠️ 既有测试 `tests/test_dashboard_watchdog.py` 的假 session
            #   **恰好实现了 fetchall()** —— 替身比生产宽容 = 假绿(第三次同款)。
            #   `.data()` 返回 list[dict], 下面 r["label"] / r["c"] 直接可用。
            label_rows = session.run(
                "MATCH (n) UNWIND labels(n) AS l "
                "WITH l, count(*) AS c "
                "WHERE l <> 'Document' "
                "RETURN l AS label, c "
                "ORDER BY c DESC"
            ).data()
            return {
                "node_count": int(total or 0),
                "relation_count": int(rels or 0),
                "graph_labels": [
                    {"label": r["label"], "count": int(r["c"])}
                    for r in label_rows
                ],
            }

    result = call_with_budget(
        _collect, settings.NEO4J_QUERY_BUDGET, "Neo4j 图谱统计", default=None
    )
    return result if isinstance(result, dict) else {
        "node_count": 0, "relation_count": 0, "graph_labels": [],
    }


def _faq_categories() -> list[dict]:
    """从 faqs ChromaDB collection 拉 metadata 统计 category. 失败返回 []."""
    try:
        from app.retrieval.chroma_store import get_chroma_store
        store = get_chroma_store()
        col = store.get_or_create_collection("faqs")
        data = col.get()
        metadatas = (data or {}).get("metadatas") or []
        counter: Counter = Counter()
        for m in metadatas:
            if m and m.get("category"):
                counter[m["category"]] += 1
        return [
            {"category": c, "count": n}
            for c, n in counter.most_common()
        ]
    except Exception:
        return []


# ============================================================
# 端点
# ============================================================

@router.get("/stats")
def get_dashboard_stats(_user: UserContext = Depends(get_current_user)):
    """首页大盘聚合数据 — 一次性返回 7 大模块数据.

    全员可访问, 不做权限过滤 (热点文本在展示前已脱敏).
    """
    # 1. SQLite: KPI / 趋势 / 文档概览 / 高频问题
    conn = get_db()
    try:
        doc_count_row = conn.execute(
            "SELECT COUNT(*) AS c, COALESCE(SUM(chunk_count),0) AS chunks FROM documents"
        ).fetchone()
        doc_count = int(doc_count_row["c"] or 0)
        total_chunks = int(doc_count_row["chunks"] or 0)

        conv_count = int(conn.execute(
            "SELECT COUNT(*) AS c FROM conversations"
        ).fetchone()["c"] or 0)
        question_count = int(conn.execute(
            "SELECT COUNT(*) AS c FROM messages WHERE role='user'"
        ).fetchone()["c"] or 0)

        cutoff = (datetime.now() - timedelta(days=29)).strftime("%Y-%m-%d")
        trend_rows = conn.execute(
            "SELECT substr(created_at, 1, 10) AS d, COUNT(*) AS c "
            "FROM messages "
            "WHERE role='user' AND substr(created_at, 1, 10) >= ? "
            "GROUP BY d",
            (cutoff,),
        ).fetchall()
        date_counts = {r["d"]: int(r["c"]) for r in trend_rows}
        trend = fill_trend_gaps(date_counts, days=30)

        # 取近 5000 条用户提问做热点聚合 (LIMIT 防全表扫描过慢)
        hot_q_rows = conn.execute(
            "SELECT content FROM messages WHERE role='user' "
            "ORDER BY created_at DESC LIMIT 5000"
        ).fetchall()
        user_contents = [r["content"] for r in hot_q_rows]

        hot_questions = aggregate_hot_questions(user_contents, top_n=5)
        # 展示前二次脱敏 (双保险)
        for item in hot_questions:
            masked, _ = mask_sensitive(item["question"])
            item["question"] = masked

        type_rows = conn.execute(
            "SELECT type, COUNT(*) AS c FROM documents GROUP BY type ORDER BY c DESC"
        ).fetchall()
        status_rows = conn.execute(
            "SELECT status, COUNT(*) AS c FROM documents GROUP BY status ORDER BY c DESC"
        ).fetchall()
        recent_rows = conn.execute(
            "SELECT id, name, type, chunk_count, status, created_at "
            "FROM documents ORDER BY created_at DESC LIMIT 5"
        ).fetchall()
    finally:
        conn.close()

    # 2. jieba 热点关键词 (jieba 在函数体内延迟 import, 避免模块加载副作用)
    hot_keywords = aggregate_hot_keywords(user_contents, top_n=10)

    # 3. Neo4j 聚合 (失败降级)
    neo = _neo4j_stats()

    # 4. ChromaDB FAQ 分类 (失败降级)
    faq_categories = _faq_categories()

    return {
        "kpi": {
            "doc_count": doc_count,
            "chunk_count": total_chunks,
            "node_count": neo["node_count"],
            "relation_count": neo["relation_count"],
            "conversation_count": conv_count,
            "question_count": question_count,
        },
        "trend": trend,
        "hot_keywords": hot_keywords,
        "hot_questions": hot_questions,
        "graph_labels": neo["graph_labels"],
        "doc_types": [{"type": r["type"], "count": int(r["c"])} for r in type_rows],
        "doc_status": [{"status": r["status"], "count": int(r["c"])} for r in status_rows],
        "recent_docs": [
            {
                "id": r["id"],
                "name": r["name"],
                "type": r["type"],
                "chunk_count": int(r["chunk_count"] or 0),
                "status": r["status"],
                "created_at": r["created_at"],
            }
            for r in recent_rows
        ],
        "faq_categories": faq_categories,
    }
