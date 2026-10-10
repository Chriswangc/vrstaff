"""
================================================================
脚本名: scripts/dev/probe_flush_only.py — 只测 flush 耗时(不加载任何模型)
================================================================

为什么单独写这个:
  probe_ingest_timing.py 要先 embed 才能测 flush, 而本机 CPU 跑
  bge-m3 加载+推理极慢(实测 >4 分钟), 于是**测 flush 反而被 embed
  卡住** —— 拿不到答案。

  而要回答的问题其实只需要"flush 本身贵不贵": 用随机向量直接 insert,
  完全绕开 embed。几秒钟就能给出答案。

判定:
  flush 秒级  → 瓶颈在嵌入(本机 CPU), E2E 超时该放宽, 别动 flush
  flush 几十秒 → flush 才是瓶颈, 需要改 flush 策略

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_flush_only.py
================================================================
"""

import os
import sys
import time
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    import numpy as np
    from app.retrieval import chroma_store as cs
    from pymilvus import MilvusClient

    dim = cs._EMBED_DIM
    run_id = uuid.uuid4().hex[:8]
    col = f"probe_flushonly_{run_id}"
    n = 20

    client = MilvusClient(uri=f"http://{os.getenv('MILVUS_HOST', 'localhost')}:19530")
    store = cs.ChromaStore()
    collection = store._get_or_create_collection(col)

    ids = [f"{run_id}_{i}" for i in range(n)]
    docs = [f"探针文本 {i}" for i in range(n)]
    vecs = [np.random.rand(dim).tolist() for _ in range(n)]

    t0 = time.perf_counter()
    # ⚠️ 必须用**行式** list[dict](ORM Collection.insert 的形态), 且必须**带上
    #   每一列**: 集合是 store._get_or_create_collection 建的, schema 含
    #   meta_str 这一列且**非 nullable**, 漏写会被拒
    #   (Insert missed an field `meta_str` ...)。
    #   列式 [ids, docs, vecs] 曾经可用, 但只要加上动态列就会被拒
    #   (expect N list, got N+1) —— 同一个坑在 add_documents 里踩过一次。
    collection.insert([
        {
            "id": ids[i],
            "document": docs[i],
            "embedding": vecs[i],
            "meta_str": "{}",
        }
        for i in range(n)
    ])
    t_insert = time.perf_counter() - t0

    t0 = time.perf_counter()
    collection.flush()
    t_flush = time.perf_counter() - t0

    count = client.get_collection_stats(col).get("row_count", -1)
    print(f"[probe] insert({n} 块) = {t_insert:.2f}s")
    print(f"[probe] flush()      = {t_flush:.2f}s")
    print(f"[probe] flush 后 row_count = {count}")

    try:
        client.drop_collection(col)
    except Exception as e:  # noqa: BLE001
        print(f"[probe] 清理失败: {type(e).__name__}")

    print("\n[probe] ==== 结论 ====")
    if t_flush > 30:
        print("[probe] ⚠️ flush 确实是瓶颈 —— 需要改 flush 策略")
        return 1
    print(f"[probe] flush 只花 {t_flush:.2f}s —— 不是瓶颈; "
          f"E2E 摄取慢的原因是**嵌入**(本机 CPU 推理), 该放宽超时而非动 flush")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
