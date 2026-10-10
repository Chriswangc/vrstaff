"""
================================================================
脚本名: scripts/dev/verify_metadata_filter_fix.py — 在真 Milvus 上验证修复
================================================================

改完 add_documents(摊平动态列) 之后, 必须**在真 Milvus 上**确认:
  1. 写入不再被拒(动态列类型冲突是最容易翻车的地方)
  2. `doc_id == "..."` 真的能命中(此前恒 0 行)
  3. `delete_by_where` 真的删得掉(此前返回 0、补 flush 后数据仍在)
  4. 权限下推用的 `$in` 列表真的生效

⚠️ 为什么单测不够: 单测用 mock 验证"参数形状对", 而 Milvus 对动态字段的
   类型规则(同列必须同类型)、$in 语义、delete 行为有自己的实现, 只有真库
   跑才知道。这一步就是"单测绿 ≠ 线上通"的最后一道验证。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/verify_metadata_filter_fix.py
================================================================
"""

import os
import sys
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
    col = "verify_meta_" + run_id[:6]
    doc_a = "docA_" + run_id
    doc_b = "docB_" + run_id

    metas = [
        {"doc_id": doc_a, "doc_name": "a.md", "team_id": "team_a",
         "author_id": "u1", "security_level": "public", "doc_status": "published",
         "is_public": True},
        {"doc_id": doc_a, "doc_name": "a.md", "team_id": "team_a",
         "author_id": "u1", "security_level": "public", "doc_status": "published",
         "is_public": True},
        {"doc_id": doc_b, "doc_name": "b.md", "team_id": "team_b",
         "author_id": "u2", "security_level": "internal", "doc_status": "published",
         "is_public": False},
    ]

    print("[verify] 1) 写入带动态列的 metadata …")
    try:
        store.add_documents(
            collection_name=col,
            ids=[f"{doc_a}_chunk_0", f"{doc_a}_chunk_1", f"{doc_b}_chunk_0"],
            documents=["文档A第一块", "文档A第二块", "文档B第一块"],
            metadatas=metas,
        )
        print("[verify]    ✅ insert + flush 未抛错")
    except Exception as e:  # noqa: BLE001
        print(f"[verify]    ❌ 写入失败: {type(e).__name__}: {str(e)[:300]}")
        print("[verify]       (动态字段同列必须同类型 —— 检查 _flatten_metadata_columns)")
        try:
            client.drop_collection(col)
        except Exception:  # noqa: BLE001
            pass
        return 1

    count = client.get_collection_stats(col).get("row_count", -1)
    print(f"[verify]    row_count = {count}")

    checks = []

    # 2) 等值过滤
    expr = _to_milvus_filter({"doc_id": doc_a})
    got = client.query(col, filter=expr, output_fields=["id"], limit=10)
    ok = len(got) == 2
    checks.append(ok)
    print(f"[verify] 2) 等值过滤 {expr} -> {len(got)} 行 {'✅' if ok else '❌ (期望 2)'}")

    # 3) bool 列 (is_public=False → 0)
    expr_bool = _to_milvus_filter({"doc_id": doc_b, "is_public": False})
    got_bool = client.query(col, filter=expr_bool, output_fields=["id"], limit=10)
    ok_bool = len(got_bool) == 1
    checks.append(ok_bool)
    print(f"[verify] 3) bool 过滤 {expr_bool} -> {len(got_bool)} 行 "
          f"{'✅' if ok_bool else '❌ (期望 1)'}")

    # 4) $in 列表(权限下推的实际用法)
    expr_in = _to_milvus_filter({"doc_id": {"$in": [doc_b]}})
    got_in = client.query(col, filter=expr_in, output_fields=["id"], limit=10)
    ok_in = len(got_in) == 1
    checks.append(ok_in)
    print(f"[verify] 4) $in 过滤 -> {len(got_in)} 行 {'✅' if ok_in else '❌ (期望 1)'}")

    # 5) delete_by_where 真的删得掉
#    ⚠️ 判据是**目标 doc 还查不查得到**, 不是 row_count:
#       实测(probe_delete_effect.py)删除后目标立即查不到, 但
#       get_collection_stats().row_count **不降** —— 那是 Milvus 的统计滞后,
#       不是"删除没生效"。用 row_count 当判据会去"修"一个不存在的问题。
    removed = store.delete_by_where(col, {"doc_id": doc_a})
    expr_a = _to_milvus_filter({"doc_id": doc_a})
    left = client.query(col, filter=expr_a, output_fields=["id"], limit=10)
    ok_del = removed == 2 and len(left) == 0
    checks.append(ok_del)
    print(f"[verify] 5) delete_by_where -> 删 {removed} 块, "
          f"目标仍可见 {len(left)} 行 {'✅' if ok_del else '❌ (期望删2剩0)'}")

    try:
        client.drop_collection(col)
    except Exception:  # noqa: BLE001
        pass

    passed = sum(1 for c in checks if c)
    print(f"\n[verify] ==== 结论: {passed}/{len(checks)} 项通过 ====")
    if passed == len(checks):
        print("[verify] ✅ metadata 过滤在真 Milvus 上已完全可用")
        print("[verify]    下一步: 重建生产集合并重新 seed, 让存量数据也带上动态列")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
