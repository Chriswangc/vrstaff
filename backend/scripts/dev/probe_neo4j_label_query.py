"""
================================================================
probe_neo4j_label_query.py — 定位是哪一段让概览查询挂住
================================================================

背景 (2026-10-19 浏览器级回归):
  概览页停在骨架屏 >20s。逐条计时后:
    · 建驱动 + verify_connectivity   0.03s
    · MATCH (n) RETURN count(n)      0.01s -> 210
    · MATCH ()-[r]->() RETURN count  0.01s -> 12
    · 按 label 分组的那条             **永不返回**(容器 CPU 0.84%, 客户端 0 CPU)
  所以不是"Neo4j 连不上", 也不是"图谱太大" —— 是这条查询的**形状**有问题。

这里把原查询拆成逐步递进的三段, 每段跑完立刻 flush, 于是
"最后打印到哪一段"就是挂住的确切位置:
    A. UNWIND labels(n) 不聚合
    B. UNWIND + 聚合(无 WHERE / 无 ORDER BY)
    C. 原查询全貌

⚠️ 判读纪律: 这台机器上卡住的查询**杀不掉**(见 probe_model_load_stages 的同类
  现象), 所以脚本刻意串行: 一旦某段挂住, 后续段不会执行, 进程会带着
  未完成的读卡住。靠"最后一行打印"定位, 不靠超时兜底。

用法:
  cd backend && PYTHONUTF8=1 .venv/Scripts/python.exe -u scripts/dev/probe_neo4j_label_query.py
================================================================
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

VARIANTS = [
    (
        "A. UNWIND labels(n) 不聚合",
        "MATCH (n) UNWIND labels(n) AS l RETURN l LIMIT 5",
    ),
    (
        "B. UNWIND + 聚合(无 WHERE / 无 ORDER BY)",
        "MATCH (n) UNWIND labels(n) AS l WITH l, count(*) AS c RETURN l, c",
    ),
    (
        "C. B + WHERE l <> 'Document'",
        "MATCH (n) UNWIND labels(n) AS l WITH l, count(*) AS c "
        "WHERE l <> 'Document' RETURN l AS label, c",
    ),
    (
        "D. 原查询全貌(带 ORDER BY)",
        "MATCH (n) UNWIND labels(n) AS l WITH l, count(*) AS c "
        "WHERE l <> 'Document' RETURN l AS label, c ORDER BY c DESC",
    ),
]


def main() -> int:
    from app.knowledge.kg.queries import get_neo4j_driver

    d = get_neo4j_driver()
    d.verify_connectivity()
    print("握手成功", flush=True)

    for label, query in VARIANTS:
        t0 = time.perf_counter()
        with d.session() as session:
            rows = session.run(query).fetchall()
        print(f"[{label}] {time.perf_counter() - t0:6.2f}s -> {len(rows)} 行", flush=True)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
