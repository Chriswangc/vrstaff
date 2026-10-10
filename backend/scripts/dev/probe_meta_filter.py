"""
================================================================
脚本名: scripts/dev/probe_meta_filter.py — metadata 过滤为何匹配不上
================================================================

起因: probe_milvus_delete_visibility.py 发现 delete_by_where 返回 0、
补 flush 后数据仍在, 于是怀疑"删除未生效"。但在下结论之前必须先排除
**探针自己写错了 where 条件** 这种可能 —— 那会让一次正确的产品行为
被误报成缺陷(本项目已吃过好几次"测试自己错了"的亏)。

要查清两件事:
  1. metadata 到底以什么形态存在 Milvus 里(字段名/内容)
  2. _to_milvus_filter 生成的 expr 能不能命中它

已知的线索: describe_collection 显示字段叫 **meta_str**(VARCHAR),
而 query 时 output_fields=['meta'] 取回来是 None。
所以问题很可能在"字段名/形态", 而不是数据没写进去。

⚠️ 写成脚本文件而不是 python -c: PowerShell 的引号转义会先让命令
   崩掉一轮, 那条报错与真实问题毫无关系, 纯属浪费。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_meta_filter.py
================================================================
"""

import os
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    from app.retrieval.chroma_store import _to_milvus_filter
    from pymilvus import MilvusClient

    client = MilvusClient(uri=f"http://{os.getenv('MILVUS_HOST', 'localhost')}:19530")

    # ⭐ 不硬编码集合名: documents 可能刚被重建/seed 删过, 硬写会撞上
    #   "can't find collection"。自动挑一个**确实存在**的。
    existing = client.list_collections()
    target = next((c for c in ("faqs", "documents") if c in existing), None)
    if target is None:
        print(f"[probe] 找不到可测集合, 现有: {existing}")
        return 2
    print(f"[probe] 目标集合 = {target}")

    # ── 1. 字段清单 ──────────────────────────────────────────────
    desc = client.describe_collection(target)
    fields = [(f["name"], str(f["type"])) for f in desc["fields"]]
    print(f"[probe] {target} 字段: {fields}")

    # ── 2. metadata 的实际内容 ───────────────────────────────────
    rows = client.query(target, filter="", output_fields=["id", "meta_str"], limit=2)
    for r in rows:
        print(f"[probe] id={r.get('id')}")
        print(f"[probe]   meta_str = {str(r.get('meta_str'))[:220]}")

    # ── 3. _to_milvus_filter 生成的 expr 能否命中 ─────────────────
    if rows:
        import json

        sample = str(rows[0].get("meta_str") or "")
        try:
            meta = json.loads(sample)
            # ⭐ 优先挑 doc_id: 它是权限下推与删除**真正用到的**字段,
            #   用 meta 的第一个键(可能只是 doc_name)证明力不足。
            probe_key = "doc_id" if meta.get("doc_id") else next(iter(meta), None)
            probe_val = meta.get(probe_key) if probe_key else None
        except Exception as e:  # noqa: BLE001
            print(f"[probe] meta_str 不是 JSON: {type(e).__name__}: {sample[:80]}")
            probe_key = probe_val = None

        if probe_key is not None:
            where = {probe_key: probe_val}
            expr = _to_milvus_filter(where)
            print(f"\n[probe] where={where}")
            print(f"[probe] expr = {expr!r}")
            try:
                got = client.query(target, filter=expr, output_fields=["id"], limit=3)
                print(f"[probe] ⭐ 用该 expr 查询 -> {len(got)} 行 (命中则过滤可用)")
                for g in got[:3]:
                    print(f"[probe]    id={g.get('id')}")
            except Exception as e:  # noqa: BLE001
                print(f"[probe] ⭐ 查询失败: {type(e).__name__}: {str(e)[:200]}")

            # 对照: 直接按 id 前缀过滤(不依赖 meta), 证明数据确实在
            try:
                got2 = client.query(
                    target, filter='id like "%"',
                    output_fields=["id"], limit=3,
                )
                print(f"[probe] 对照(任意 id) -> {len(got2)} 行 (证明数据在)")
            except Exception as e:  # noqa: BLE001
                print(f"[probe] 对照查询失败: {type(e).__name__}: {str(e)[:150]}")

    print("\n[probe] ==== 结论 ====")
    print("[probe] 看上面「命中行数」即可判断: 0 = metadata 过滤不可用(产品缺陷);")
    print("[probe] >0 = 过滤本身能用, 那 delete 未生效另有原因。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
