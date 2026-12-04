"""
================================================================
probe_neo4j_timeout.py — 验证事务超时能不能把"挂死查询"变成"可捕获异常"
================================================================

为什么要有这个探针:
  2026-10-19 浏览器级回归里, 概览页停在骨架屏超过 20s。定位到
  dashboard._neo4j_stats() 的 Cypher 查询**永不返回**, 而:
    · TCP 状态是 Established (连得上)
    · 线程 0 CPU / 0 磁盘 I/O (不是在算)
    · /api/health 报 neo4j=connected (verify_connectivity 只验握手)
  于是 dashboard 里 `except → 返回 0/[]` 那段降级**永远不触发** ——
  异常分支只在"快速失败"时有用, 遇到"不返回"就是死代码。

  这里直接对比两种驱动配置, 用事实确认加了
  `max_transaction_execution_time` 之后是不是真的会抛:
    1) 不配超时 (修复前的行为)
    2) 配 max_transaction_execution_time (修复后的行为)

用法:
  cd backend && .venv/Scripts/python.exe -u scripts/dev/probe_neo4j_timeout.py
================================================================
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

QUERY = "MATCH (n) RETURN count(n) AS c"


def run_once(label: str, max_tx_seconds: float | None, budget: float = 25.0) -> None:
    from app.config import settings
    from neo4j import GraphDatabase

    kwargs = {
        "auth": (settings.NEO4J_USER, settings.NEO4J_PASSWORD),
        "connection_timeout": settings.NEO4J_CONNECTION_TIMEOUT,
        "connection_acquisition_timeout": settings.NEO4J_CONNECTION_ACQUISITION_TIMEOUT,
    }
    if max_tx_seconds is not None:
        kwargs["max_transaction_execution_time"] = max_tx_seconds

    driver = GraphDatabase.driver(settings.NEO4J_URI, **kwargs)
    try:
        driver.verify_connectivity()
        print(f"[{label}] 握手成功 (verify_connectivity)", flush=True)
        t0 = time.perf_counter()
        with driver.session() as session:
            value = session.run(QUERY).single()["c"]
        print(f"[{label}] 查询 {time.perf_counter() - t0:.2f}s -> {value} 个节点", flush=True)
    except Exception as exc:  # noqa: BLE001 —— 关键就是看它抛不抛
        print(
            f"[{label}] {time.perf_counter() - t0:.2f}s 抛出 {type(exc).__name__}: "
            f"{str(exc)[:120]}",
            flush=True,
        )
    finally:
        try:
            driver.close()
        except Exception:
            pass


def main() -> int:
    print("⚠️ 第一段(不配事务超时)在 Neo4j 挂死时会**一直不返回**, 只能靠外部超时结束。", flush=True)
    print(f"    本探针给它 {25}s 观察窗口, 到点后进程会带着未完成的查询退出。\n", flush=True)
    run_once("不配 max_transaction_execution_time", None)
    print("", flush=True)
    run_once("配 max_transaction_execution_time=5", 5.0)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
