"""
================================================================
脚本名: scripts/dev/probe_ingest_timing.py — 摄取各阶段耗时分解
================================================================

起因: 全真链路 E2E 修复 Milvus flush 后, 摄取从"能到终态"变成
"180s 仍卡在 processing"。两种可能, 必须分开:
    A. flush 本身很慢(我的修复引入了性能回归)
    B. 这台机器 CPU 推理 bge-m3 本来就慢, 180s 本来就不够
    而两者的修法完全不同 —— A 要改 flush 策略, B 只要放宽 E2E 超时。

本探针把摄取拆成四个阶段分别计时:
    1. 嵌入模型加载 + 一次 encode (embedding_client)
    2. 分块 (chunker)
    3. Milvus insert
    4. ⭐ Milvus flush —— 与 3 对比, 直接回答"flush 是不是瓶颈"

⚠️ 必须**分别计时**而不是只测总耗时: 总耗时变长可能是 4 个阶段里
   任何一个变慢, 只看总数会去优化错的地方(这与"找到机制不等于找到
   原因"是同一个教训)。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_ingest_timing.py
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
    # ⭐ 2026-10-23(批次 7-I): 本探针要**测**模型加载这件事, 所以必须允许
    #   "请求路径按需加载" —— 加载的唯一合法入口已收敛成"启动期预加载",
    #   而探针既不是服务也没有预加载阶段 ⇒ 默认会被闸门挡住。
    #   ⚠️ 必须在 import app.* **之前**设: settings 是 import 期构造的单例,
    #   之后再改环境变量已经来不及。
    os.environ.setdefault("MODEL_LOAD_ON_REQUEST", "true")

    from app.retrieval import chroma_store as cs
    from app.utils import embedding_client

    text = ("故障处理手册 ZQ-PROBE-7731\n\n"
            "处理步骤:\n1. 确认状态\n2. 查值班表\n3. 升级二线\n\n" ) * 20
    chunks = [text[i:i + 400] for i in range(0, len(text), 400)]
    print(f"[probe] 分块数 = {len(chunks)}, 总字数 = {len(text)}")

    # ── 阶段 1: 模型加载 + encode ──────────────────────────────────
    t0 = time.perf_counter()
    embeddings = embedding_client.embed_texts(chunks)
    t_embed = time.perf_counter() - t0
    print(f"[probe] ① embed(加载+{len(chunks)} 块) = {t_embed:.1f}s, 维度={len(embeddings[0])}")

    store = cs.ChromaStore()
    run_id = uuid.uuid4().hex[:8]
    col = f"probe_timing_{run_id}"
    ids = [f"{run_id}_{i}" for i in range(len(chunks))]
    metas = [{"run_id": run_id} for _ in chunks]

    # ── 阶段 3+4: insert vs flush ─────────────────────────────────
    #    手工拆开计时, 因为 store.add_documents 内部两者连在一起,
    #    而我需要知道 flush 单独占多少(它可能是瓶颈也可能不是)。
    collection = store._get_or_create_collection(col)
    t0 = time.perf_counter()
    # ⚠️ 行式 list[dict](ORM Collection.insert 的形态)。列式 + 动态列会被拒:
    #   DataNotMatchException: expect N list, got N+1。
    collection.insert([
        {
            "id": ids[i],
            "document": chunks[i],
            "embedding": embeddings[i],
            "meta_str": str(metas[i]),
        }
        for i in range(len(ids))
    ])
    t_insert = time.perf_counter() - t0
    print(f"[probe] ③ Milvus insert({len(ids)} 块) = {t_insert:.2f}s")

    t0 = time.perf_counter()
    collection.flush()
    t_flush = time.perf_counter() - t0
    print(f"[probe] ④ Milvus flush            = {t_flush:.2f}s")

    # ── 可见性校验: flush 后应当立刻能查到 ──────────────────────────
    from pymilvus import MilvusClient

    client = MilvusClient(uri=f"http://{os.getenv('MILVUS_HOST', 'localhost')}:19530")
    count = client.get_collection_stats(col).get("row_count", -1)
    print(f"[probe] flush 后 row_count = {count}")

    print("\n[probe] ==== 结论 ====")
    if t_flush > 30:
        print(f"[probe] ⚠️ flush 耗时 {t_flush:.1f}s —— 它**就是**瓶颈, 需要改 flush 策略")
    elif t_embed > t_flush * 3:
        print(f"[probe] 瓶颈是**嵌入**({t_embed:.1f}s, 这台机器 CPU 推理慢), "
              f"不是 flush({t_flush:.2f}s)")
        print("[probe] → 修法: E2E 超时按机器能力放宽, 不要动 flush")
    else:
        print(f"[probe] flush({t_flush:.2f}s) 与 insert({t_insert:.2f}s) 同量级, 不是主要瓶颈")

    # 清理: 这些是探针集合, 留着会污染 Milvus 的 collection 列表
    for c in (col,):
        try:
            client.drop_collection(c)
            print(f"[probe] 已清理 {c}")
        except Exception as e:  # noqa: BLE001
            print(f"[probe] 清理 {c} 失败: {type(e).__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
