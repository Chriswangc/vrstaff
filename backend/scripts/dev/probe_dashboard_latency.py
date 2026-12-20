"""
================================================================
probe_dashboard_latency.py — 概览大盘接口到底慢在哪一段
================================================================

为什么要有这个探针:
  浏览器级烟测切到「概览」视图后 20 秒仍在骨架屏, 页面没有任何内容。
  DashboardView 本身有骨架屏分支(不是白屏), 所以要么是接口慢, 要么是它卡住。
  而"慢"和"卡住"的下一步完全不同, 必须分别计时:
    · 每一段单独计时 → 看出是 Neo4j 统计慢, 还是 Milvus 拉 category 慢,
      还是 SQLite 聚合慢
    · 任何一段永不返回 → 那才是真故障

用法:
  cd backend && .venv/Scripts/python.exe -u scripts/dev/probe_dashboard_latency.py
================================================================
"""

import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

# 日志走 stderr 会污染计时输出, 这里只留自己的 print
logging.disable(logging.CRITICAL)


def timed(label, fn):
    t0 = time.perf_counter()
    try:
        value = fn()
    except Exception as exc:  # noqa: BLE001 —— 探针要原样暴露失败
        print(f"[{label}] 失败于 {time.perf_counter() - t0:6.2f}s  {type(exc).__name__}: {exc}")
        return None
    print(f"[{label}] {time.perf_counter() - t0:6.2f}s  -> {value}")
    return value


def main() -> int:
    from app.modules.dashboard import router as d

    stats = timed("Neo4j 图谱统计", lambda: d._neo4j_stats().get("node_count"))
    # ⚠️ 2026-10-31 批次 8-T: _faq_categories 现在返回 (列表, 是否取到)。
    cats = timed("Milvus FAQ 分类统计", lambda: len(d._faq_categories()[0]))
    timed("关键词聚合(jieba)", lambda: len(d.aggregate_hot_keywords(["报销流程怎么走"] * 20)))
    timed("高频问题聚合", lambda: len(d.aggregate_hot_questions(["报销流程怎么走"] * 20)))
    timed("趋势补洞", lambda: len(d.fill_trend_gaps({"2026-10-01": 3})))

    print(f"\n小结: neo4j_nodes={stats} faq_categories={cats}")
    print("判读: 概览页 7 个模块串行等这几段; 任意一段到几十秒量级, 页面就会一直停在骨架屏。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
