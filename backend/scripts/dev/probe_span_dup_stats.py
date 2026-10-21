"""
================================================================
脚本名: scripts/dev/probe_span_dup_stats.py
================================================================
作用: 量一量 agent_traces 里 node span 的**重复程度** (只读)。

为什么需要它:
  2026-10-22 审计发现 node span 按嵌套 chain 重复写 (生产库实测: 一次
  intent_recognition 写了 11 行, 其中 3 行 ~6.4 秒) → 大盘的 node_ms
  把同一个节点算了 3 遍。修完之后, 这个探针就是"到底修没修"的**独立**度量
  (不看测试、不看代码, 只看库里的真实数据)。

⚠️ 只读: 以 mode=ro 打开, 不会写库, 不会建表。
用法:
    python scripts/dev/probe_span_dup_stats.py [db_path]
================================================================
"""

import sqlite3
import sys
from pathlib import Path

DEFAULT_DB = Path("C:/vrstaff-data/sqlite/conversations.db")


def main() -> int:
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DB
    if not db.exists():
        print(f"[probe] 找不到库: {db}")
        return 1

    conn = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        cur = conn.cursor()
        total = cur.execute(
            "SELECT COUNT(*) FROM agent_traces WHERE kind='node'"
        ).fetchone()[0]
        runs = cur.execute(
            "SELECT COUNT(DISTINCT run_id) FROM agent_traces WHERE kind='node'"
        ).fetchone()[0]
        dup_groups = cur.execute(
            "SELECT COUNT(*) FROM ("
            "  SELECT run_id, name FROM agent_traces WHERE kind='node'"
            "  GROUP BY run_id, name HAVING COUNT(*) > 1)"
        ).fetchone()[0]
        v2 = cur.execute(
            "SELECT COUNT(*) FROM agent_traces WHERE kind='node'"
            " AND json_extract(meta, '$.span_version') = 2"
        ).fetchone()[0]
        print(f"[probe] node span 总行数      : {total}")
        print(f"[probe] 覆盖 run 数           : {runs}")
        print(f"[probe] 平均行数/run          : {round(total / max(runs, 1), 1)}")
        print(f"[probe] (run_id,name) 重复组  : {dup_groups}")
        print(f"[probe] 带 span_version=2 标记: {v2}  (去重后写入的行)")
        if v2:
            v2_runs = cur.execute(
                "SELECT COUNT(DISTINCT run_id) FROM agent_traces"
                " WHERE kind='node' AND json_extract(meta, '$.span_version') = 2"
            ).fetchone()[0]
            print(f"[probe] 去重后行数/run        : {round(v2 / max(v2_runs, 1), 1)}")
        print("[probe] 最重复的 5 个节点:")
        for row in cur.execute(
            "SELECT name, COUNT(*) AS n FROM agent_traces WHERE kind='node'"
            " GROUP BY name ORDER BY n DESC LIMIT 5"
        ):
            print(f"[probe]    · {row[0]}: {row[1]} 行")
        print("[probe] 最重复的 3 个 (run_id, node) 组:")
        # ⚠️ 必须先 fetchall: 内外共用一个 cursor 时, 内层查询会重置外层迭代
        #   (实测: 只打印出 1 组, 让人以为"只有一组重复")。
        top_groups = cur.execute(
            "SELECT run_id, name, COUNT(*) AS n FROM agent_traces WHERE kind='node'"
            " GROUP BY run_id, name ORDER BY n DESC LIMIT 3"
        ).fetchall()
        for run_id, name, n in top_groups:
            durations = [
                r[0]
                for r in cur.execute(
                    "SELECT duration_ms FROM agent_traces WHERE kind='node'"
                    " AND run_id=? AND name=? ORDER BY duration_ms DESC",
                    (run_id, name),
                ).fetchall()
            ]
            print(f"[probe]    · {run_id} / {name}: {n} 行, 耗时 {durations}")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
