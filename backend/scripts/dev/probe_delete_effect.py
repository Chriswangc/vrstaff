"""
================================================================
脚本名: scripts/dev/probe_delete_effect.py — 删除到底生效没有
================================================================

现象: delete_by_where 返回"删了 2 块", 且我已补 flush, 但
      get_collection_stats().row_count 仍是 3 不降。

两种可能, 修法完全不同:
  A. 删除**真的没生效** → 删不掉 = 权限撤销失效(安全问题)
  B. 删除生效了, 但 **row_count 指标滞后** → 那不是缺陷, 只是观测口径问题

⚠️ 分不清这两者就会去"修"一个不存在的问题(本项目已经吃过一次亏:
   找到"看起来像泄漏的机制"就去改产品, 结果机制成立但不是原因)。
   所以这里**不用 row_count 当判据**, 而是直接 query 目标 doc_id 看还在不在 ——
   数据层面的真相只有一个: 那两条 chunk 还能不能查出来。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_delete_effect.py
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
    from app.retrieval.chroma_store import _to_milvus_filter, get_chroma_store
    from pymilvus import MilvusClient

    host = os.getenv("MILVUS_HOST", "localhost")
    client = MilvusClient(uri="http://" + host + ":19530")
    store = get_chroma_store()

    run_id = uuid.uuid4().hex[:8]
    col = "probe_delreal_" + run_id[:6]
    doc_a = "docA_" + run_id

    metas = [
        {"doc_id": doc_a, "doc_name": "a.md", "team_id": "t", "author_id": "u",
         "security_level": "public", "doc_status": "published", "is_public": True},
        {"doc_id": doc_a, "doc_name": "a.md", "team_id": "t", "author_id": "u",
         "security_level": "public", "doc_status": "published", "is_public": True},
        {"doc_id": "docB_" + run_id, "doc_name": "b.md", "team_id": "t", "author_id": "u",
         "security_level": "public", "doc_status": "published", "is_public": True},
    ]
    store.add_documents(
        collection_name=col,
        ids=[f"{doc_a}_chunk_0", f"{doc_a}_chunk_1", f"docB_{run_id}_chunk_0"],
        documents=["A1", "A2", "B1"],
        metadatas=metas,
    )

    expr = _to_milvus_filter({"doc_id": doc_a})

    def visible() -> int:
        """目标 doc 的 chunk 现在还能查到几行 —— 数据层面的唯一真相。"""
        try:
            return len(client.query(col, filter=expr, output_fields=["id"], limit=10))
        except Exception as e:  # noqa: BLE001
            print(f"[probe]   query 失败: {type(e).__name__}: {str(e)[:120]}")
            return -1

    def stat() -> int:
        try:
            return int(client.get_collection_stats(col).get("row_count", -1))
        except Exception:  # noqa: BLE001
            return -1

    print(f"[probe] 写入后: 目标可见 {visible()} 行, row_count={stat()}")

    removed = store.delete_by_where(col, {"doc_id": doc_a})
    print(f"[probe] delete_by_where 返回 {removed}")

    # 立刻查 / 等一会儿查 / 再等: Milvus 删除生效可能有延迟
    for wait in (0, 1, 3):
        if wait:
            time.sleep(wait)
        print(f"[probe] delete 后 {wait}s: 目标可见 {visible()} 行, row_count={stat()}")

    final_visible = visible()
    try:
        client.drop_collection(col)
    except Exception:  # noqa: BLE001
        pass

    print("\n[probe] ==== 结论 ====")
    if final_visible == 0:
        print("[probe] ✅ 删除**真的生效了**(目标 doc 查不到) —— row_count 只是指标滞后")
        print("[probe]    即: 之前 observe 到的 'row_count 没降' 是观测口径问题, 不是缺陷")
        print("[probe]    但 flush 仍要保留: 它是可见性推进的必要条件")
    else:
        print(f"[probe] ❌ 删除**未生效**: 目标还有 {final_visible} 行 —— 权限撤销失效")
    return 0 if final_visible == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
