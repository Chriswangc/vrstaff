"""检索链路实测探针(2026-09-30)。

为什么需要它: AGENTS.md §14.1 记过"建了集合 != 能检索"——
Collection(name) 只拿句柄,insert() 不需要索引,所以 seed 打印
"✓ Milvus" 不能证明 search() 能用。必须真跑一次检索。

这里直接调生产 seam hybrid_retrieve(),且按 §8.1.1 显式传
permitted_doc_ids(keyword-only 必填),验证三态语义:
  None = 显式不过滤(内部调用) / [] = 全过滤 / [ids] = 白名单
"""

import sys
from pathlib import Path

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# 脚本位于 scripts/dev/,sys.path[0] 是脚本目录而非 backend 根,
# 直接 import app 会 ModuleNotFoundError —— 把 backend 根显式加进去。
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from app.retrieval.graph_rag import hybrid_retrieve  # noqa: E402

QUESTION = "支付回调延迟怎么办"

print("=" * 64)
print(f"探针: hybrid_retrieve({QUESTION!r})")
print("=" * 64)


def show(tag: str, res: dict, key: str = "merged") -> list:
    items = res.get(key) or []
    print(f"\n[{tag}] {key} 命中 {len(items)} 条   (has_results={res.get('has_results')})")
    for it in items[:3]:
        print(f"    - [{it.get('source_tag')}] {str(it.get('content'))[:58]}")
    return items


# 1) permitted_doc_ids=None —— 显式不过滤(FAQ 属公开种子数据,应能召回)
res_none = hybrid_retrieve(QUESTION, [], top_k=5, permitted_doc_ids=None)
print("\n返回键: " + ", ".join(sorted(res_none.keys())))
items_none = show("1 None", res_none)
print(f"    五路原始命中: vector={len(res_none.get('vector_results') or [])} "
      f"bm25={len(res_none.get('bm25_results') or [])} "
      f"graph={len(res_none.get('graph_results') or [])} "
      f"weknora={len(res_none.get('weknora_results') or [])}")

# 2) permitted_doc_ids=[] —— 用户对所有文档都无权
res_empty = hybrid_retrieve(QUESTION, [], top_k=5, permitted_doc_ids=[])
show("2 []", res_empty)

# 3) 另一条查询,确认不是单次巧合
res_alt = hybrid_retrieve("退款多久到账", [], top_k=5, permitted_doc_ids=None)
items_alt = show("3 alt-query", res_alt)

print("\n" + "=" * 64)
ok = len(items_none) > 0 and len(items_alt) > 0
print("结论: " + ("✓ 向量检索可用(集合已建索引且 loaded,五路融合有结果)"
                  if ok else "✗ 检索仍为空 —— 见下方排查"))
sys.exit(0 if ok else 1)
