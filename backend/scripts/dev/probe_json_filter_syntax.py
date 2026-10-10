"""
================================================================
脚本名: scripts/dev/probe_json_filter_syntax.py
================================================================

已确认的缺陷: metadata 被序列化成**一个 JSON 字符串**存在 VARCHAR 动态字段
meta_str 里, 而 _to_milvus_filter 生成的是 `doc_id == "xxx"` —— Milvus 里
并不存在名为 doc_id 的列, 所以该表达式恒不命中(实测 0 行, 对照 id 过滤 3 行)。

受影响的两处(都不是小事):
  · delete_by_where  → 删文档时向量块删不掉, 留下孤儿块
  · search(where=...) → 检索层权限下推失效(permitted_doc_ids 不生效)

修之前必须先确认**Milvus 对 JSON 字符串到底支持什么语法**, 不能凭记忆改
—— Milvus 2.3+ 支持 JSON 类型的 with-json / JSON 路径, 但本项目存的是
VARCHAR 而不是 JSON 类型, 能不能像 JSON 那样过滤取决于版本与函数支持。

本探针把候选语法逐个真跑一遍, 记录哪个真能命中。
================================================================
"""

import json
import os
import sys
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    from pymilvus import MilvusClient

    client = MilvusClient(uri=f"http://{os.getenv('MILVUS_HOST', 'localhost')}:19530")

    # 造一条带**罕见标记**的数据, 避免与既有数据混淆
    marker = f"ZZPROBE{uuid.uuid4().hex[:8]}"
    col = f"probe_jsonsyn_{uuid.uuid4().hex[:6]}"
    dim = 1024

    try:
        client.create_collection(
            collection_name=col,
            dimension=dim,
            primary_field_name="id",
            id_type="string",
            max_length=512,
            vector_field_name="embedding",
            enable_dynamic_field=True,
        )
    except Exception as e:  # noqa: BLE001
        print(f"[probe] 建集合失败: {type(e).__name__}: {e}")
        return 2

    meta = {"doc_id": marker, "owner": "alice", "level": 3}
    meta_str = json.dumps(meta, ensure_ascii=False)
    try:
        client.insert(
            collection_name=col,
            data=[{"id": f"{marker}_chunk_0", "document": "探针正文", "meta_str": meta_str,
                   "embedding": [0.0] * dim}],
        )
        client.flush(col)
    except Exception as e:  # noqa: BLE001
        print(f"[probe] 写入失败: {type(e).__name__}: {e}")
        return 2

    total = client.query(col, filter="", output_fields=["id"], limit=10)
    print(f"[probe] 集合 {col} 共 {len(total)} 行, marker={marker}")

    # ── 候选语法: 逐个真跑 ────────────────────────────────────────
    candidates = [
        ('meta_str == "%s"' % meta_str, "直接整串等值"),
        ('meta_str like "%%%s%%"' % marker, "VARCHAR like 子串"),
        ('json_contains(meta_str, "%s")' % marker, "json_contains(旧函数)"),
        ('with_json(meta_str, "$.doc_id") == "%s"' % marker, "with_json 路径取值"),
        ('meta_str["doc_id"] == "%s"' % marker, "下标取值"),
        ('json_extract(meta_str, "$.doc_id") == "%s"' % marker, "json_extract 路径"),
    ]

    winners = []
    for expr, desc in candidates:
        try:
            got = client.query(col, filter=expr, output_fields=["id"], limit=5)
            hit = len(got) > 0
            print(f"[probe] {'✅ 命中' if hit else '❌ 0 行'} | {desc}: {expr}")
            if hit:
                winners.append((expr, desc))
        except Exception as e:  # noqa: BLE001
            msg = str(e)[:110].replace("\n", " ")
            print(f"[probe] ⚠️ 报错 | {desc}: {type(e).__name__}: {msg}")

    try:
        client.drop_collection(col)
    except Exception:  # noqa: BLE001
        pass

    print("\n[probe] ==== 结论 ====")
    if winners:
        print("[probe] 可用的 JSON 字符串过滤语法:")
        for expr, desc in winners:
            print(f"[probe]   · {desc}: {expr}")
    else:
        print("[probe] 所有候选语法都不可用 —— 说明 VARCHAR 里存 JSON 字符串")
        print("[probe] 在本版 Milvus 上**无法按字段过滤**, 修法必须换存储形态:")
        print("[probe]   方案 A: 把权限字段拆成独立动态列(不序列化成 JSON)")
        print("[probe]   方案 B: 用 id 前缀约定(如 doc_id 在 id 里)做过滤")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
