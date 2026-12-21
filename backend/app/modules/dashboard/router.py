"""
================================================================
模块名: dashboard.py
作用: 首页大盘统计聚合 API — 一次性返回 KPI / 趋势 / 热点 / 图谱 / 文档 / FAQ

设计思路:
  1. 为什么单端点聚合?
     → 前端首屏一次拉取, 避免 6 个并发请求.
     → 聚合后内部可做并行优化(线程池), demo 数据量级同步足够.
  2. 为什么 Neo4j / 向量库失败不抛 500?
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

from app.api.deps import UserContext, get_current_user
from app.config import settings
from app.modules.conversation.router import get_db
from app.utils.security import mask_sensitive
from app.utils.watchdog import call_with_budget

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

logger = logging.getLogger(__name__)


# ============================================================
# 纯函数: 提问热点聚合 (可独立测试, 无外部副作用)
# ============================================================

# 业务停用词 (BM25 检索用了核心停用词; 大盘另加常见标点/语气词)
_EXTRA_STOPWORDS = frozenset(
    {
        "的",
        "了",
        "呢",
        "吧",
        "啊",
        "哦",
        "嗯",
        "哈",
        "嘛",
        "呀",
        "吗",
        ",",
        "，",
        ".",
        "。",
        "!",
        "！",
        "?",
        "？",
        ";",
        "；",
        ":",
        "：",
        '"',
        """, """,
        "(",
        ")",
        "（",
        "）",
        "[",
        "]",
        "【",
        "】",
        "{",
        "}",
        "/",
        "\\",
        "|",
        "-",
        "_",
        "+",
        "=",
        "*",
        "&",
        "^",
        "%",
        "$",
        "#",
        "@",
        "~",
        "`",
        "<",
        ">",
    }
)

# 纯标点/空白 token 过滤: \W 在 Python 3 re.UNICODE 下不包含中文
_PUNCT_PATTERN = re.compile(r"^[\s\W_]+$", re.UNICODE)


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


_WS_PATTERN = re.compile(r"\s+")


def normalize_question(text: str) -> str:
    """归一化提问文本用于高频问题去重: 去首尾空白 + 折叠内部空白."""
    if not text:
        return ""
    return _WS_PATTERN.sub(" ", text).strip()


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
    return [{"question": q, "count": c} for q, c in counter.most_common(top_n)]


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
        from app.knowledge.kg.queries import get_neo4j_driver

        driver = get_neo4j_driver()
        with driver.session() as session:
            _t = session.run("MATCH (n) RETURN count(n) AS c").single()
            _r = session.run("MATCH ()-[r]->() RETURN count(r) AS c").single()
            assert _t is not None and _r is not None, "count 查询必有 single 行"
            total = _t["c"]
            rels = _r["c"]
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
                "degraded": False,
                "node_count": int(total or 0),
                "relation_count": int(rels or 0),
                "graph_labels": [{"label": r["label"], "count": int(r["c"])} for r in label_rows],
            }

    result = call_with_budget(_collect, settings.NEO4J_QUERY_BUDGET, "Neo4j 图谱统计", default=None)
    # ⭐ 降级标志 (2026-10-31 批次 8-T):
    #   Neo4j 不可用时返回 0 节点 0 关系 —— **"图谱是空的"与"图谱取不到"
    #   在界面上完全一样**。⇒ 显式带上 degraded, 由前端显示「取不到」。
    return (
        result
        if isinstance(result, dict)
        else {
            "degraded": True,
            "node_count": 0,
            "relation_count": 0,
            "graph_labels": [],
        }
    )


def _faq_categories() -> tuple[list[dict], bool]:
    """从 faqs 集合拉 metadata 统计 category.

    ⭐ 返回 (分类列表, 是否取到) —— 2026-10-31 批次 8-T:
      失败时返回 [] 与"真的没有 FAQ"**在界面上完全一样** ⇒ 前端显示
      「暂无 FAQ 数据」, 而真相是"取不到"。⇒ 把 ok 一起带出来。

    ⚠️ 切片 5：原来这里调的是 Milvus ORM 风格的 `get_or_create_collection`，
       那个方法在向量存储上**根本不存在** ⇒ 每次调用都抛异常并被 except
       吞成"取不到"（大盘的 FAQ 分类长期是空的）。
       现在按端口契约读 (pack_id, collection) 两列定位。
    """
    try:
        from app.knowledge.retrieval.vector_store import get_vector_store
        from app.packs.runtime import active_pack_id
        from app.storage.ports import COLLECTION_FAQS

        store = get_vector_store()
        rows = store.get_all(active_pack_id(), COLLECTION_FAQS)
        counter: Counter = Counter()
        for row in rows or []:
            meta = row.get("metadata") or {}
            if meta.get("category"):
                counter[meta["category"]] += 1
        return [{"category": c, "count": n} for c, n in counter.most_common()], True
    except Exception:
        return [], False


def _group_by(rows: list[dict], key: str, out_key: str) -> list[dict]:
    """按某个字段分组计数, 按条数降序。

    ⭐ 为什么不用 SQL 的 GROUP BY (2026-10-30 批次 8-L):
      大盘的文档类数字必须与 doc_count **同源** —— 同一个可见集合、
      同一套"只算可用文档"的过滤。SQL 直接查 documents 表就绕过了权限
      与可用性过滤, 于是"文档总数"与"按格式分布"对不上。
      在这里按**已经过滤好的列表**分组, 两个数天然同源。

    ⚠️ out_key 是**输出字段名**(type / status) —— 前端按这个字段读,
      别输出成通用的 "key"。
    """
    counter: Counter = Counter()
    for r in rows:
        v = r.get(key)
        if v:
            counter[v] += 1
    return [{out_key: k, "count": n} for k, n in counter.most_common()]


def _permitted_documents(user) -> list[dict]:
    """当前用户**可见**的文档行 (与 GET /api/documents 同一套权限判定)。

    ⭐ 为什么大盘也要过权限 (2026-10-30 批次 8-L):
      大盘的 doc_count 原本是 `SELECT COUNT(*) FROM documents` —— 无任何
      权限条件。而文档管理页的列表**有**权限过滤 ⇒ 同一个产品两个
      「文档总数」: 大盘 4 / 文档页 3 (探针实测)。
      ⇒ 用户在大盘看到 4, 去文档页只找到 3 —— 差的这一份去哪了?
      ⇒ 口径必须与文档页一致, 否则两个数不是同一个集合。

    ⚠️ 投影与判定走 permissions 模块的**唯一实现**
      (row_adapter.to_checkable_doc + retrieval_filter.compute_permitted_doc_ids),
      不在这里手写一遍 —— 那是 ADR-0003 立过的规矩(曾经手写 5 遍, 漏一处
      就"草稿静默变可见")。
    """
    from app.knowledge.ingestion.ingest import list_documents
    from app.permissions.retrieval_filter import compute_permitted_doc_ids
    from app.permissions.row_adapter import to_checkable_doc
    from app.permissions.user_dict import user_dict_for_permissions

    all_docs = list_documents()
    if not all_docs:
        return []
    user_dict = user_dict_for_permissions(user)
    doc_dicts = [
        to_checkable_doc(d, context="api/dashboard.py:_permitted_documents") for d in all_docs
    ]
    permitted = set(compute_permitted_doc_ids(doc_dicts, user_dict))
    return [d for d in all_docs if d["id"] in permitted]


# ============================================================
# 端点
# ============================================================


@router.get("/stats")
def get_dashboard_stats(_user: UserContext = Depends(get_current_user)):
    """首页大盘聚合数据 — 一次性返回 7 大模块数据.

    全员可访问, 不做权限过滤 (热点文本在展示前已脱敏).

    ⭐ 例外: **文档类** KPI 走权限过滤 (2026-10-30 批次 8-L)。
      热点文本全员可看 (已脱敏), 但"有多少份文档"在有文档权限边界的
      系统里必须与文档管理页一致 —— 否则同一产品两个「文档总数」。
    """
    # 1. SQLite: KPI / 趋势 / 文档概览 / 高频问题
    conn = get_db()
    try:
        # ⭐ 文档类 KPI 用**可见**文档 (与文档管理页同口径), 不是全库行数。
        visible_docs = _permitted_documents(_user)
        # ⚠️⚠️ 这里**不按 status 过滤** —— 曾经的实现只算 ok/partial, 理由是
        #   "失败文档没有可用分片"。但那个过滤让**两件事同时隐身**:
        #     ① 大盘写「文档总数 3」, 而文档管理页列着 4 份
        #        ⇒ 同一产品两个同名不同义的「文档总数」(8-L 要消灭的正是这个);
        #     ② doc_status 分布里**永远不可能出现"失败"**
        #        ⇒ 一次导入失败在大盘上变成了"这份文档不存在",
        #           用户既看不到它, 也不知道该去修。
        #   ⇒ 失败文档照样计入"文档总数"(它确实在知识库里, 带"失败"徽标),
        #     而它对"知识分片"的贡献**天然是 0** (失败路径不写 chunk_count,
        #     探针实测) —— 所以"文档数"与"分片数"本来就是两个集合, 这是事实。
        doc_count = len(visible_docs)
        total_chunks = sum(int(d.get("chunk_count") or 0) for d in visible_docs)

        conv_row = conn.execute("SELECT COUNT(*) AS c FROM conversations").fetchone()
        assert conv_row is not None
        conv_count = int(conv_row["c"] or 0)

        cutoff = (datetime.now() - timedelta(days=29)).strftime("%Y-%m-%d")
        # ⭐ 切片 5.3 之后 `messages.created_at` 是 **PG timestamptz**:
        #   SQLite 时代的 `substr(created_at, 1, 10)`(按字符串取前 10 位 = 日期)
        #   在 PG 上会报 "function substr(timestamp with time zone, integer, integer)
        #   does not exist" ⇒ 日期截取必须用 PG 的日期函数。
        #   · 窗口判定 → `created_at::date >= ?::date`（按**本地日**切窗, 语义不变）
        #   · 分组键   → `to_char(created_at, 'YYYY-MM-DD')`（与 fill_trend_gaps 的键形一致）
        # ⭐ KPI 的「提问」与趋势图/热点**同窗口** (近 30 天,
        #   2026-10-30 批次 8-L): 原来是全量 COUNT(*), 而顶栏副标题声称
        #   「每 30 天滚动窗口」, 同屏的趋势图也是 30 天 ——
        #   一个全量一个 30 天, 读者无从判断该信哪个。
        question_row = conn.execute(
            "SELECT COUNT(*) AS c FROM messages "
            "WHERE role='user' AND created_at::date >= ?::date",
            (cutoff,),
        ).fetchone()
        assert question_row is not None
        question_count = int(question_row["c"] or 0)
        trend_rows = conn.execute(
            "SELECT to_char(created_at, 'YYYY-MM-DD') AS d, COUNT(*) AS c "
            "FROM messages "
            "WHERE role='user' AND created_at::date >= ?::date "
            "GROUP BY 1",
            (cutoff,),
        ).fetchall()
        date_counts = {r["d"]: int(r["c"]) for r in trend_rows}
        trend = fill_trend_gaps(date_counts, days=30)

        # ⭐⭐ 热点统计与**趋势图同窗口** (近 30 天, 2026-10-30 批次 8-L):
        #   原来的写法是 "最近 5000 条提问" (按 created_at DESC 取 LIMIT 5000) ——
        #   那是**采样**, 既不是 30 天也不是全量, 而界面写的是「近 30 天提问热点」。
        #   ⇒ 同一屏三个"提问量"三个范围 (KPI 全量 / 趋势 30 天 / 热点采样),
        #     而顶栏副标题声称「每 30 天滚动窗口」—— 声称与真实不符。
        #   ⇒ 现在热点与趋势**同窗口**(近 30 天), LIMIT 5000 只作性能护栏,
        #     且**超出采样上限时如实告知**(见 hot_sampled / hot_truncated)。
        hot_q_rows = conn.execute(
            "SELECT content FROM messages "
            "WHERE role='user' AND created_at::date >= ?::date "
            "ORDER BY created_at DESC LIMIT 5000",
            (cutoff,),
        ).fetchall()
        user_contents = [r["content"] for r in hot_q_rows]

        # 窗口内提问总数 (与 KPI 的 question_count 同窗口 ⇒ 同屏两个数可对照)
        window_question_row = conn.execute(
            "SELECT COUNT(*) AS c FROM messages "
            "WHERE role='user' AND created_at::date >= ?::date",
            (cutoff,),
        ).fetchone()
        assert window_question_row is not None
        window_question_count = int(window_question_row["c"] or 0)
        # ⭐ 采样是否被 LIMIT 截断 —— 截断了就必须说清楚, 不能让读者以为
        #   "近 30 天所有提问"都被统计了。
        hot_truncated = window_question_count > len(user_contents)

        hot_questions = aggregate_hot_questions(user_contents, top_n=5)
        # 展示前二次脱敏 (双保险)
        for item in hot_questions:
            masked, _ = mask_sensitive(item["question"])
            item["question"] = masked
    finally:
        conn.close()

    # ⭐ 文档概览的三个分组也必须与 doc_count **同源** (同一可见集合,
    #   2026-10-30 批次 8-L): 否则同一屏里"文档总数 N"与"按格式分布"
    #   加起来对不上 —— 用户会以为有文档凭空消失。
    #   ⭐ 分组用**全部可见文档**(含失败/导入中) ⇒ 「按状态」那张图里
    #     能看到"失败 N 份" —— 那才是用户去修的抓手。
    doc_types = _group_by(visible_docs, "type", "type")
    doc_status = _group_by(visible_docs, "status", "status")
    recent_docs = [
        {
            "id": d["id"],
            "name": d["name"],
            "type": d["type"],
            "chunk_count": int(d.get("chunk_count") or 0),
            "status": d["status"],
            "created_at": d["created_at"],
        }
        for d in sorted(visible_docs, key=lambda x: x.get("created_at") or "", reverse=True)[:5]
    ]

    # 2. jieba 热点关键词 (jieba 在函数体内延迟 import, 避免模块加载副作用)
    hot_keywords = aggregate_hot_keywords(user_contents, top_n=10)

    # 3. Neo4j 聚合 (失败降级)
    neo = _neo4j_stats()

    # 4. FAQ 分类 (向量库失败降级)
    faq_categories, faq_ok = _faq_categories()

    return {
        "kpi": {
            "doc_count": doc_count,
            "chunk_count": total_chunks,
            "node_count": neo["node_count"],
            "relation_count": neo["relation_count"],
            "conversation_count": conv_count,
            "question_count": question_count,
        },
        # ⭐ 降级标志 (2026-10-31 批次 8-T):
        #   「0 节点 / 0 关系」与「Neo4j 取不到」在界面上完全一样 ——
        #   ⇒ 前端据此显示「取不到」, 而不是「知识图谱是空的」。
        "graph_degraded": bool(neo.get("degraded")),
        "faq_degraded": not faq_ok,
        # ⭐ 口径元信息 (2026-10-30 批次 8-L): 前端据此**说真话**,
        #   不许自己写死"30 天"或"N 条" —— 那都是第二份真相源。
        "window_days": 30,
        "window_question_count": window_question_count,
        "hot_sampled": len(user_contents),
        "hot_truncated": hot_truncated,
        "trend": trend,
        "hot_keywords": hot_keywords,
        "hot_questions": hot_questions,
        "graph_labels": neo["graph_labels"],
        "doc_types": doc_types,
        "doc_status": doc_status,
        "recent_docs": recent_docs,
        "faq_categories": faq_categories,
    }
