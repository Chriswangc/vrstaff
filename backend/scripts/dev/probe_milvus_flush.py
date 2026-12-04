"""
================================================================
脚本名: scripts/dev/probe_milvus_flush.py — 验证"insert 后没 flush"假设
================================================================

probe_milvus_write.py 已经证实: store.add_documents() 调了
collection.insert(...) 之后, Milvus row_count 仍是 0, 而 insert
本身不抛错。

本探针做**对照实验**: 同样的 insert, 一条 flush 一条不 flush,
然后都去查 row_count。
  · 不 flush 的那条查不到 → 假设成立, 修法 = add_documents 里补 flush
  · 两条都查得到        → 假设不成立, 得往别处查(比如 insert 静默失败)

⚠️ 用 flush 前后的**两次独立查询**做对照, 而不是只看一次 ——
   一次查询无法区分"数据没到"和"查询方式不对"。
================================================================
"""

import os
import sys
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    from app.retrieval.chroma_store import get_chroma_store
    from pymilvus import MilvusClient

    store = get_chroma_store()
    client = MilvusClient(uri=f"http://{os.getenv('MILVUS_HOST', 'localhost')}:19530")

    run_id = uuid.uuid4().hex[:8]
    col_a = f"probe_noflush_{run_id}"
    col_b = f"probe_flush_{run_id}"

    # 经 store 各写一条(两条路径除了后端有没有 flush 完全一致)
    store.add_documents(
        collection_name=col_a, ids=[f"{run_id}_a"],
        documents=[f"无 flush 探针 {run_id}"], metadatas=[{"k": run_id}],
    )
    store.add_documents(
        collection_name=col_b, ids=[f"{run_id}_b"],
        documents=[f"有 flush 探针 {run_id}"], metadatas=[{"k": run_id}],
    )

    print(f"[probe] 写入完成: {col_a} / {col_b}")

    def count(col: str) -> int:
        try:
            return int(client.get_collection_stats(col).get("row_count", -1))
        except Exception as e:  # noqa: BLE001
            print(f"[probe]   count({col}) 失败: {type(e).__name__}: {e}")
            return -1

    a_before = count(col_a)
    b_before = count(col_b)
    print(f"[probe] flush 前: {col_a}={a_before}, {col_b}={b_before}")

    # 只对 col_b 补一次 flush —— 若 col_b 立刻可见而 col_a 仍为 0,
    # 假设就成立: 差别只在 flush
    client.flush(col_b)
    a_after = count(col_a)
    b_after = count(col_b)
    print(f"[probe] 对 {col_b} flush 后: {col_a}={a_after}, {col_b}={b_after}")

    print("\n[probe] ==== 结论 ====")
    if b_after > 0 and a_after <= 0:
        print("[probe] ✅ 假设成立: insert 后不 flush → 查询看不到数据")
        print("[probe]    修法: add_documents 里 insert 之后补 client.flush(collection)")
        print("[probe]    影响: 所有走 add_documents 的写入(摄取/seed/知识图谱实体)")
        return 1  # 返回 1 = 确认了缺陷, 需要修
    if a_after > 0 and b_after > 0:
        print("[probe] 假设不成立: 两条都能查到 —— flush 不是原因")
        return 0
    print(f"[probe] 两边都查不到 (a={a_after}, b={b_after}) —— insert 可能整体失败")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
