"""
================================================================
脚本名: scripts/dev/probe_milvus_delete_visibility.py
================================================================

起因: flush 修复暴露了一个**同族问题**。
  add_documents 的 insert 缺 flush → 写入不可见(已修)。
  那么 delete_by_where 的 delete 同样有"操作了但不可见"的风险,
  而且后果更敏感: 权限撤销走的是 delete, 不可见 = **刚撤销的权限
  还能继续读到数据**, 那是安全问题不是体验问题。

  本探针做对照实验, 与 flush 探针同款:
    写入(带 flush) → 确认可读 → delete → **不 flush** 就查 → 看还在不在
    再补一次 flush → 确认真的删掉了

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_milvus_delete_visibility.py
================================================================
"""

import os
import sys
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    from app.retrieval import chroma_store as cs
    from pymilvus import MilvusClient

    dim = cs._EMBED_DIM
    run_id = uuid.uuid4().hex[:8]
    col = f"probe_del_{run_id}"
    n = 5

    client = MilvusClient(uri=f"http://{os.getenv('MILVUS_HOST', 'localhost')}:19530")
    store = cs.ChromaStore()

    ids = [f"{run_id}_{i}" for i in range(n)]
    docs = [f"待删除文档 {i}" for i in range(n)]
    # 元数据里放 run_id, 便于按条件删
    metas = [{"run_id": run_id} for _ in range(n)]

    store.add_documents(collection_name=col, ids=ids, documents=docs, metadatas=metas)
    print(f"[probe] 已写入并 flush, row_count = {client.get_collection_stats(col).get('row_count')}")

    def count() -> int:
        return int(client.get_collection_stats(col).get("row_count", -1))

    before = count()
    print(f"[probe] 删除前 row_count = {before}")

    deleted = store.delete_by_where(col, {"run_id": run_id})
    print(f"[probe] delete_by_where 返回 = {deleted}")

    # ⭐ 关键: delete 之后**不 flush**, 立刻查 —— 这就是"操作了但不可见"
    immediate = count()
    print(f"[probe] delete 后(未 flush) row_count = {immediate}")

    client.flush(col)
    after = count()
    print(f"[probe] 补 flush 后 row_count = {after}")

    try:
        client.drop_collection(col)
    except Exception as e:  # noqa: BLE001
        print(f"[probe] 清理失败: {type(e).__name__}")

    print("\n[probe] ==== 结论 ====")
    if immediate == before and after == 0:
        print("[probe] ⚠️ 确认同族缺陷: delete 之后不 flush → 删除不可见")
        print("[probe]    影响: 权限撤销后仍能检索到已撤销的文档(安全问题)")
        print("[probe]    修法: delete_by_where / delete 之后补 flush()")
        return 1
    if after == 0:
        print("[probe] delete 本身已推进可见性 —— 无需修")
        return 0
    print(f"[probe] 删除未生效: before={before}, after={after}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
