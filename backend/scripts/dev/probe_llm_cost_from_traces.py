"""
================================================================
模块名: probe_llm_cost_from_traces.py
作用: 从 agent_traces 表读出**按节点聚合**的 LLM 账目 (调 /api/traces/cost 同一套聚合)
级别: 诊断探针 (probe_*)
运行方式:
  python -m scripts.dev.probe_llm_cost_from_traces --days 1
================================================================
为什么需要:
  ① **验证成本端点的聚合逻辑在真实库上跑得通**(不只是单测里的临时库);
  ② **量化回环 supervisor 的成本风险** —— 方案 D1 引入回环后,
     最坏情况是"supervisor + 业务 agent 各一次 LLM" = 成本翻倍。
     这个数字必须能从 trace 表里读出来, 否则"成本削减"只是口号。

⚠️ 只读: 本脚本**不写**任何数据。
================================================================
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=1)
    args = parser.parse_args()

    from app.config import settings
    from app.observability.tracer import aggregate_llm_cost, aggregate_traces

    # ⭐ 切片 5.5：SQLite 已退役 ⇒ 只回显**库名**（不回显 DSN 里的凭据）
    print(f"[probe] 数据库: {settings.PG_DSN.split('@')[-1]}")
    print(f"[probe] 窗口: 近 {args.days} 天\n")

    agg = aggregate_llm_cost(days=args.days)
    print(f"{'节点':28s} {'调用':>6s} {'精确':>6s} {'估算':>6s} {'in':>10s} {'out':>10s} {'耗时ms':>10s}")
    print("-" * 96)
    for r in agg["rows"]:
        print(
            f"{r['name']:28s} {r['calls']:6d} {r['calls_exact']:6d} "
            f"{r['calls_estimated']:6d} {r['tokens_in']:10d} {r['tokens_out']:10d} "
            f"{r['duration_ms']:10.1f}"
        )
    t = agg["totals"]
    print("-" * 96)
    print(
        f"{'合计':28s} {t['calls']:6d} {'':6s} {'':6s} {t['tokens_in']:10d} "
        f"{t['tokens_out']:10d} {t['duration_ms']:10.1f}"
    )

    summary = aggregate_traces(days=args.days)
    print("\n[probe] summary 聚合:")
    for k in (
        "runs", "avg_node_ms", "avg_llm_ms", "tokens_in", "tokens_out",
        "errors", "llm_calls", "llm_calls_exact", "llm_calls_estimated",
    ):
        print(f"  {k:24s} {summary.get(k)}")
    cost = summary.get("cost") or {}
    print(f"  {'cost.priced':24s} {cost.get('priced')}")
    print(f"  {'cost.estimated_total':24s} {cost.get('estimated_total')}")
    if not cost.get("priced"):
        print("  ⚠️ 未配置单价 —— 金额恒为 0, 前端会显示「未配置单价」而不是 ¥0.00")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
