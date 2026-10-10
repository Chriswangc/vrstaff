"""
================================================================
脚本名: scripts/dev/probe_dynamic_fields.py — 权限字段能否存成独立动态列
================================================================

上一个探针定案: meta_str 是 VARCHAR, Milvus 的 JSON 路径函数对它**全部不可用**
(with_json / json_extract / 下标 / json_contains 都试过, 只有 like 子串能用)。
而 `like "%doc_id%"` 太危险 —— 它会误命中任何含该子串的字段值
(比如 `parent_doc_id`、甚至 document 正文里恰好出现的字符串)。

所以候选修法是**权限字段存成独立动态列**(不序列化成 JSON):
  Milvus 的 enable_dynamic_field=True 允许写入未在 schema 里声明的键,
  于是这些键会变成真实列, 可以写 `doc_id == "xxx"` 正常过滤。

⚠️ 但这属于**改数据存储形态**(需要重建集合 + 重新 seed), 不是一行两行的
   小修。所以本探针先**证明这条路真的可行**, 再决定要不要动:
     1. 往集合写一个未声明的键
     2. 看它是否成为可过滤的列
     3. 用等值表达式验证能否命中
   证明不可行的话, 就得换别的路(比如过滤放到应用层: 先按 id 前缀取回再筛)。
================================================================
"""

import os
import sys
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    from pymilvus import MilvusClient

    client = MilvusClient(uri="http://" + os.getenv("MILVUS_HOST", "localhost") + ":19530")

    marker = f"ZZDYN{uuid.uuid4().hex[:8]}"
    col = f"probe_dyn_{uuid.uuid4().hex[:6]}"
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

    try:
        # doc_id **不进 schema** —— 靠 enable_dynamic_field 接受它
        client.insert(
            collection_name=col,
            data=[{
                "id": f"{marker}_chunk_0",
                "document": "探针正文",
                "embedding": [0.0] * dim,
                "doc_id": marker,          # 动态字段: 未声明的列
                "team_id": "team_default",  # 再加一个, 验证多个都能存
            }],
        )
        client.flush(col)
    except Exception as e:  # noqa: BLE001
        print(f"[probe] 写入动态字段失败: {type(e).__name__}: {str(e)[:200]}")
        client.drop_collection(col)
        return 2

    print(f"[probe] 已写入动态字段, marker={marker}")

    ok = 0
    # ── 验证 1: 等值过滤 ─────────────────────────────────────────
    try:
        got = client.query(col, filter=f'doc_id == "{marker}"', output_fields=["id"], limit=5)
        hit = len(got) > 0
        ok += hit
        print(f"[probe] {'✅' if hit else '❌'} 等值过滤 doc_id == \"...\": {len(got)} 行")
    except Exception as e:  # noqa: BLE001
        print(f"[probe] ⚠️ 等值过滤报错: {type(e).__name__}: {str(e)[:150]}")

    # ── 验证 2: 返回动态字段的值 ─────────────────────────────────
    try:
        got = client.query(col, filter="", output_fields=["id", "doc_id", "team_id"], limit=2)
        vals = [(r.get("id"), r.get("doc_id"), r.get("team_id")) for r in got]
        print(f"[probe] {'✅' if vals and vals[0][1] else '❌'} 动态字段可读回: {vals}")
    except Exception as e:  # noqa: BLE001
        print(f"[probe] ⚠️ 读回动态字段报错: {type(e).__name__}: {str(e)[:150]}")

    # ── 验证 3: 不会误命中(子串不该命中) ─────────────────────────
    try:
        got = client.query(col, filter='doc_id == "NO_SUCH_VALUE"', output_fields=["id"], limit=5)
        bad = len(got) == 0
        ok += bad
        print(f"[probe] {'✅' if bad else '❌'} 不存在的值不误命中: {len(got)} 行")
    except Exception as e:  # noqa: BLE001
        print(f"[probe] ⚠️ 负例查询报错: {type(e).__name__}: {str(e)[:120]}")

    # ── 验证 4: $in 列表(权限下推需要) ───────────────────────────
    try:
        got = client.query(
            col, filter=f'doc_id in ["{marker}", "other"]',
            output_fields=["id"], limit=5,
        )
        hit = len(got) > 0
        ok += hit
        print(f"[probe] {'✅' if hit else '❌'} $in 列表过滤: {len(got)} 行")
    except Exception as e:  # noqa: BLE001
        print(f"[probe] ⚠️ $in 报错: {type(e).__name__}: {str(e)[:150]}")

    try:
        client.drop_collection(col)
    except Exception:  # noqa: BLE001
        pass

    print("\n[probe] ==== 结论 ====")
    print(f"[probe] 4 项验证通过 {ok}/4")
    if ok == 4:
        print("[probe] ✅ 动态列方案可行: 权限字段可存成独立列, 等值/$in 过滤都正常,")
        print("[probe]    且**不会**像 like 子串那样误命中。")
        print("[probe]    代价: 存储形态变了 → 需要重建集合 + 重新 seed。")
    else:
        print("[probe] ⚠️ 动态列方案不完全可用, 需再评估应用层过滤方案。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
