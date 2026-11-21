"""Milvus 内嵌 etcd 复现工具：把 WAL 撑大 + 量 WAL 重放耗时。

两个模式:
  load    -- 往内嵌 etcd 灌数据，让 WAL 变大（复现"无快照 ⇒ WAL 不截断"）
  measure -- 解析 docker logs，算出 WAL 重放耗时（对照 1s 选主超时）

用法:
  python milvus_etcd_repro.py load    --endpoint http://127.0.0.1:23791 --count 400 --value-size 1400000
  python milvus_etcd_repro.py measure <logfile>
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import re
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

TS = re.compile(r'"ts":"([^"]+)"')


# ---------------------------------------------------------------- load
def _put(endpoint: str, index: int, payload: bytes) -> int:
    body = json.dumps(
        {
            "key": base64.b64encode(f"probe/{index:010d}".encode()).decode(),
            "value": base64.b64encode(payload).decode(),
        }
    ).encode()
    req = urllib.request.Request(
        endpoint.rstrip("/") + "/v3/kv/put",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.status


def cmd_load(args: argparse.Namespace) -> int:
    payload = b"x" * args.value_size
    started = time.time()
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for fut in [pool.submit(_put, args.endpoint, i, payload) for i in range(args.count)]:
            fut.result()
            done += 1
            if done % 500 == 0:
                print(f"  {done}/{args.count} puts {done/(time.time()-started):.0f}/s", flush=True)
    print(f"DONE puts={done} value_size={args.value_size} "
          f"elapsed={time.time()-started:.1f}s", flush=True)
    return 0


# ------------------------------------------------------------- measure
def _parse(ts: str) -> dt.datetime:
    return dt.datetime.strptime(ts[:26], "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=dt.timezone.utc)


def cmd_measure(args: argparse.Namespace) -> int:
    text = open(args.logfile, encoding="utf-8", errors="replace").read()
    # 内嵌 etcd 的 zap 输出会把 msg 硬折行到 40 列再插 CRLF
    # (实测 "starting an etcd \r\nserver"), 所以先拼回一行再解析。
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    events = []
    for chunk in text.split('{"level"'):
        line = '{"level"' + chunk
        m = TS.search(line)
        if m:
            events.append((_parse(m.group(1)), line))

    recover = next((ts for ts, l in events if "Recovering WAL from scratch" in l), None)
    first_raft = next((ts for ts, l in events if recover and ts >= recover and "no leader at term" in l), None)
    ready = next((ts for ts, l in events if recover and ts >= recover and "ready to serve client requests" in l), None)
    panics = sum(1 for _, l in events if "panic: etcdserver: leader changed" in l)

    print(f"  WAL replay begins : {recover.isoformat() if recover else '-'}")
    if first_raft:
        print(f"  first raft line   : {first_raft.isoformat()} "
              f"(+{(first_raft-recover).total_seconds()*1000:.0f}ms)")
    if ready:
        print(f"  etcd ready        : {ready.isoformat()} "
              f"(+{(ready-recover).total_seconds()*1000:.0f}ms)")
    if first_raft:
        print(f"  >> 重放窗口        : {(first_raft-recover).total_seconds():.3f}s "
              f"(选主超时 election-timeout = 1.000s)")
    print(f"  panic: leader changed : {panics}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_load = sub.add_parser("load")
    p_load.add_argument("--endpoint", default="http://127.0.0.1:23791")
    p_load.add_argument("--count", type=int, default=400)
    p_load.add_argument("--value-size", type=int, default=1400000)
    p_load.add_argument("--workers", type=int, default=6)
    p_load.set_defaults(func=cmd_load)

    p_measure = sub.add_parser("measure")
    p_measure.add_argument("logfile")
    p_measure.set_defaults(func=cmd_measure)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
