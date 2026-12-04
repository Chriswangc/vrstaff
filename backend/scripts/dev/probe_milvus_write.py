"""
================================================================
脚本名: scripts/dev/probe_milvus_write.py — 实测 Milvus 写入是否真的落库
================================================================

起因: 全真链路 E2E (test_e2e_fullstack.py) 出现一个矛盾现象:
    摄取 status=ok / chunk_count>0 (看起来成功), 但 Milvus 里
    documents 集合 row_count = 0 —— 检索当然召不回, 于是"无 sources"。
    两边必有一方在说谎。

本探针把写入路径单独拎出来跑一遍, 打印每一层:
    1. store 是什么实现 (ChromaStore 名下实际是 MilvusStore)
    2. add_documents 返回什么
    3. 写完立刻从 Milvus 读回 row_count
    4. 再用 store.get_all 读一次 —— 两边读数不一致就说明是**视图不一致**
       而不是"没写进去"

⚠️ 用脚本文件而不是 python -c: PowerShell 内联引号地狱会让人在
   排错时浪费一轮(命令行报错与真实问题完全无关)。

运行方式:
    cd backend && ./.venv/Scripts/python.exe scripts/dev/probe_milvus_write.py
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
    print(f"[probe] store 实现 = {type(store).__name__}")

    host = os.getenv("MILVUS_HOST", "localhost")
    client = MilvusClient(uri=f"http://{host}:19530")
    print(f"[probe] 现有 collections = {client.list_collections()}")

    run_id = uuid.uuid4().hex[:8]
    probe_col = "probe_write"
    ids = [f"{run_id}_a", f"{run_id}_b"]
    docs = [f"探针文档 {run_id} 第一块", f"探针文档 {run_id} 第二块"]
    metas = [{"run_id": run_id}, {"run_id": run_id}]

    print(f"\n[probe] 写入 collection={probe_col}, ids={ids}")
    try:
        ret = store.add_documents(
            collection_name=probe_col, ids=ids, documents=docs, metadatas=metas
        )
        print(f"[probe] add_documents 返回 = {ret!r}")
    except Exception as e:  # noqa: BLE001
        print(f"[probe] add_documents 抛错 = {type(e).__name__}: {e}")
        return 1

    # 直接问 Milvus
    try:
        stats = client.get_collection_stats(probe_col)
        print(f"[probe] Milvus 直读 row_count = {stats.get('row_count')}")
    except Exception as e:  # noqa: BLE001
        print(f"[probe] Milvus 直读失败 = {type(e).__name__}: {e}")

    # 经 store 读回
    try:
        got = store.get_all(probe_col)
        print(f"[probe] store.get_all 返回 {len(got)} 条")
        for item in got[:3]:
            text = item.get("text", "")
            print(f"[probe]    id={item.get('id')} text={str(text)[:40]!r}")
    except Exception as e:  # noqa: BLE001
        print(f"[probe] store.get_all 失败 = {type(e).__name__}: {e}")

    # 关键对照: 读数是否一致
    direct = client.get_collection_stats(probe_col).get("row_count", -1)
    try:
        via_store = len(store.get_all(probe_col))
    except Exception:  # noqa: BLE001
        via_store = -1

    print("\n[probe] ==== 结论 ====")
    if direct == 0 and via_store > 0:
        print("[probe] ⚠️ Milvus 直读为 0 但 store 能读到 —— 读视图不一致")
        print("[probe]    (store 可能读的是别处/有缓存, 而检索走的是另一条路)")
        return 1
    if direct == 0 and via_store <= 0:
        print("[probe] ❌ 写进去了但两处都读不到 —— 数据真没落库")
        return 1
    if direct > 0:
        print(f"[probe] ✅ 写入正常 (Milvus row_count={direct}, store={via_store})")
        print("[probe]    若 E2E 仍无 sources, 断点在别处(权限过滤/派单没进检索节点)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
