"""
================================================================
probe_dashboard_queries.py — 概览大盘每一段查询单独计时
================================================================

为什么要有这个探针 (2026-10-19 浏览器级回归):
  跨视图烟测切到「概览」后 20 秒仍停在骨架屏, 页面上没有任何统计。
  第一直觉是"Neo4j 挂了"(health 报 connected, 而探针进程确实卡在一条
  到 27687 的 Established 连接上)。但单独跑 `MATCH (n) RETURN count(n)`
  只要 0.01s —— **"有连接"不等于"卡在连接上"**, 池里的空闲连接本来就常驻。

  所以这里把 _neo4j_stats 的三条查询、以及 Milvus 的 category 统计
  逐条计时。定位到具体哪一条慢, 才谈得上修; 否则很容易把一个
  "某条查询慢" 误修成 "Neo4j 整体不可用"。

用法:
  cd backend && PYTHONUTF8=1 .venv/Scripts/python.exe -u scripts/dev/probe_dashboard_queries.py
================================================================
"""

import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
logging.disable(logging.CRITICAL)

# 与 dashboard._neo4j_stats 逐字对应的三条
Q_NODES = "MATCH (n) RETURN count(n) AS c"
Q_RELS = "MATCH ()-[r]->() RETURN count(r) AS c"
Q_LABELS = (
    "MATCH (n) UNWIND labels(n) AS l "
    "WITH l, count(*) AS c "
    "WHERE l <> 'Document' "
    "RETURN l AS label, c "
    "ORDER BY c DESC"
)


def timed(label, fn):
    t0 = time.perf_counter()
    try:
        value = fn()
    except Exception as exc:  # noqa: BLE001
        print(f"[{label}] 失败于 {time.perf_counter() - t0:6.2f}s  {type(exc).__name__}: {exc}", flush=True)
        return None
    print(f"[{label}] {time.perf_counter() - t0:6.2f}s  -> {value}", flush=True)
    return value


def main() -> int:
    # ⚠️ 用真实的单例 get_neo4j_driver(), 不自己 GraphDatabase.driver():
    #   自建那份绕过了应用实际使用的超时配置, 测出来的不是线上行为。
    from app.knowledge.kg.queries import get_neo4j_driver

    t0 = time.perf_counter()
    d = get_neo4j_driver()
    d.verify_connectivity()
    print(f"[建驱动+握手] {time.perf_counter() - t0:6.2f}s  -> 握手成功", flush=True)

    def q_nodes():
        with d.session() as s:
            return s.run(Q_NODES).single()["c"]

    def q_rels():
        with d.session() as s:
            return s.run(Q_RELS).single()["c"]

    def q_labels():
        with d.session() as s:
            return len(s.run(Q_LABELS).fetchall())

    timed("节点总数", q_nodes)
    timed("关系总数", q_rels)
    timed("按 label 分组", q_labels)

    from app.modules.dashboard import router as dash

    # ⚠️ 2026-10-31 批次 8-T: _faq_categories 现在返回 (列表, 是否取到) ——
    #   失败时返回 [] 与"真的没有 FAQ"在界面上一样, 必须能分开。
    timed("dashboard._faq_categories", lambda: len(dash._faq_categories()[0]))

    print("\n判读: 哪一条到几十秒量级, 概览页就会一直停在骨架屏。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
