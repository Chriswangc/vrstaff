"""
================================================================
脚本名: scripts/dev/probe_search_filter_bypass.py — 过滤条件失效时 search 是"关"还是"开"
================================================================

起因: 2026-10-10 修好了 metadata 过滤(metadata 存 JSON 串 → Milvus 里
根本没有 doc_id 列, 于是 `doc_id == "..."` 恒 0 行)。修好后有个**必须
回答的安全问题**:

    权限下推传的是一个 where 条件。如果这个条件在 Milvus 侧**匹配不到
    任何行**, 那么 `collection.search(expr=...)` 是

      A. **fail closed** —— 返回空结果(安全: 无权者看不到任何东西)
      B. **fail open**  —— 静默忽略该条件, 返回**全部**结果(危险:
         权限下推形同虚设, 任何登录用户都能搜到别人的文档)

    B 是"看起来在工作、实际全放行"的静默失效里最危险的一种, 因为
    检索照常返回内容、界面照常显示, 没有任何报错。

所以这个探针要实测: **构造一个必然匹配 0 行的 where 条件**, 看 search
到底返回什么。

⚠️ 注意与前一个探针区分: probe_meta_filter 验的是 `query` 的过滤(能否命中),
    这个验的是 `search` 在**匹配不到**时的行为 —— 两个问题不同源。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_search_filter_bypass.py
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
    col = "probe_bypass_" + run_id[:6]
    doc_a = "docA_" + run_id
    dim = 1024

    # ── 造 3 条数据 ────────────────────────────────────────────────
    store.add_documents(
        collection_name=col,
        ids=[f"{doc_a}_chunk_{i}" for i in range(3)],
        documents=[f"探针文档 第{i}块 内容" for i in range(3)],
        metadatas=[
            {"doc_id": doc_a, "team_id": "team_a", "author_id": "u1",
             "security_level": "public", "doc_status": "published", "is_public": True}
            for _ in range(3)
        ],
    )
    collection = store._get_or_create_collection(col)
    total = client.get_collection_stats(col).get("row_count", -1)
    print(f"[probe] 已写入 {total} 行 (doc_id={doc_a})")

    query_vec = [0.0] * dim
    query_vec[0] = 1.0

    # ── 对照 1: 匹配得到过滤(正常路径) ──────────────────────────────
    expr_hit = _to_milvus_filter({"doc_id": doc_a})
    hits = collection.search(
        data=[query_vec], anns_field="embedding",
        param={"metric_type": "COSINE", "params": {"nprobe": 16}},
        limit=10, expr=expr_hit,
    )
    n_hit = len(hits[0]) if hits else 0
    print(f"[probe] 1) 匹配到的 where ({expr_hit}) -> {n_hit} 命中")

    # ── 关键: 必然匹配 0 行的 where ───────────────────────────────
    impossible = _to_milvus_filter({"doc_id": "不存在的doc_" + run_id})
    try:
        hits2 = collection.search(
            data=[query_vec], anns_field="embedding",
            param={"metric_type": "COSINE", "params": {"nprobe": 16}},
            limit=10, expr=impossible,
        )
        n_impossible = len(hits2[0]) if hits2 else 0
    except Exception as e:  # noqa: BLE001
        n_impossible = -1
        print(f"[probe] 2) 不可能的 where 抛错: {type(e).__name__}: {str(e)[:180]}")

    print(f"[probe] 2) 匹配不到任何行的 where ({impossible}) -> {n_impossible} 命中")

    # ── 对照 3: 完全不带过滤 ───────────────────────────────────────
    hits3 = collection.search(
        data=[query_vec], anns_field="embedding",
        param={"metric_type": "COSINE", "params": {"nprobe": 16}},
        limit=10,
    )
    n_nofilter = len(hits3[0]) if hits3 else 0
    print(f"[probe] 3) 不带 where -> {n_nofilter} 命中 (数据真实条数参考)")

    try:
        client.drop_collection(col)
    except Exception:  # noqa: BLE001
        pass

    print("\n[probe] ==== 结论 ====")
    if n_impossible == 0:
        print("[probe] ✅ **fail closed**: 匹配不到时返回空 —— 权限下推是安全的")
        print("[probe]    越权条件拿不到数据, 符合预期。")
        return 0
    if n_impossible < 0:
        print("[probe] ✅ **报错而非放行**: 条件无效时 Milvus 抛异常 ——")
        print("[probe]    上层会看到错误而不是'悄悄给出全部结果', 也是可接受的。")
        return 0
    print(f"[probe] ❌❌ **fail open**: 匹配不到时仍返回 {n_impossible} 条 ——")
    print("[probe]    where 条件被**静默忽略**, 任何登录用户都能检索到全部文档。")
    print("[probe]    这是权限下推形同虚设(静默失效里最危险的一种: 界面照常显示内容, 无报错)。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
