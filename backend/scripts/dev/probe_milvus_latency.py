"""
================================================================
模块名: probe_milvus_latency.py (scripts/dev/)
作用: 量 Milvus 各条通路的真实往返延迟 —— 区分"元数据面正常"与"查询面停摆"
级别: 诊断探针 (probe_* = 定位问题的脚本, 不是测试)

⭐ 为什么需要它（2026-10-11 实测踩出来的）:
   `docker ps` 把 Milvus 显示成 **"Up 4 days (healthy)"**, 而它的查询
   channel 实际已停摆 **10 小时 50 分**。compose 里的 healthcheck 是
   `curl -f http://localhost:9091/healthz` —— 只证明 HTTP 有应答,
   **不验证任何真实操作**。于是:

     · 容器看起来健康
     · 元数据面(list/统计/query)一切正常, 毫秒级
     · 只有 search 卡 27 秒后抛 code=505
     · 上层表现为"摄取卡在向量化、error_msg 为空", 长得像产品缺陷

   真正的错误在这条:
     "fail to search on QueryNode 5: lag(10h50m12.92s) max(3s):
      channel tsafe stalled"

   ⚠️ compose 注释里已经记过 Milvus 在宿主内存吃紧时会卡住/无限重启,
     但 healthcheck 只认进程退出、不认 unhealthy, 于是这类故障会**静默**
     持续很久。这个探针就是用来在几秒内识破它的。

判读方式:
    元数据面快 + search 超时/505  ->  查询 channel 停摆(本文件的目标场景)
    全部都慢                        ->  容器整体没起来, 看 docker logs
    全部都快                        ->  Milvus 健康, 别再往这里查

用法:
    cd backend && .\\.venv\\Scripts\\python.exe scripts/dev/probe_milvus_latency.py
    （支持 MILVUS_HOST / MILVUS_PORT 覆盖, 默认 localhost:19530）
================================================================
"""

import os
import sys
import time

from pymilvus import MilvusClient

HOST = os.getenv("MILVUS_HOST", "localhost")
PORT = int(os.getenv("MILVUS_PORT", "19530"))
URI = f"http://{HOST}:{PORT}"

#: 判定"卡住"的阈值。一次正常的 Milvus 往返在毫秒~百毫秒级,
#: 超过这个数就是异常, 而不是"本机慢"。
STALL_S = 5.0


def _timed(label: str, fn):
    t0 = time.perf_counter()
    try:
        result = fn()
    except Exception as exc:  # noqa: BLE001 — 探针就是要看到异常本身
        dt = time.perf_counter() - t0
        flag = "STALL" if dt > STALL_S else "  ok "
        print(f"[{flag}] {label:<32} {dt:7.2f}s  !! {type(exc).__name__}: {exc}")
        return None
    dt = time.perf_counter() - t0
    flag = "STALL" if dt > STALL_S else "  ok "
    print(f"[{flag}] {label:<32} {dt:7.2f}s  -> {str(result)[:100]}")
    return result


def main() -> int:
    print(f"[probe] Milvus = {URI}")
    client = MilvusClient(uri=URI)

    print("\n--- 元数据面（正常应毫秒级）---")
    cols = _timed("list_collections", lambda: client.list_collections())
    stats = _timed("get_collection_stats(documents)", lambda: client.get_collection_stats("documents"))
    # filter 命中 0 行是**预期**的: 这里只想量往返时间, 不关心内容
    _timed(
        "query(filter 命中 0 行)",
        lambda: client.query("documents", filter='doc_id == "__probe_none__"',
                             output_fields=["id"], limit=1),
    )

    print("\n--- 查询面（本探针真正要找的）---")
    _timed(
        "search(dummy vector)",
        lambda: client.search("documents", data=[[0.0] * 1024], limit=1, output_fields=["id"]),
    )

    print("\n--- 结论 ---")
    if isinstance(stats, dict):
        print(f"[probe] documents row_count = {stats.get('row_count')}")
    if isinstance(cols, list):
        # probe_* 探针自己会留下集合, 看到这些名字说明之前跑过探针
        debris = [c for c in cols if c.startswith("probe_") or c == "diagnostic_memory"]
        if debris:
            print(f"[probe] ⚠️ 遗留的探针集合(可删): {debris}")

    print(
        "\n[probe] 若只有 search 是 STALL —— "
        "看错误里的 lag(...)/tsafe stalled, 那是 QueryNode 查询通道停摆,\n"
        "        重启 Milvus 容器即可(docker compose -f docker/docker-compose.yml "
        "up -d --force-recreate milvus)。\n"
        "[probe] ⚠️ 不要因为 docker ps 显示 healthy 就认为没问题 —— "
        "那个 healthcheck 只 curl /healthz。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
