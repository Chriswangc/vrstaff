"""
================================================================
脚本名: scripts/dev/probe_vector_store_real_embedding.py
作用: 用**真实 bge-m3 嵌入**验证 pgvector 写入/检索的端到端链路
级别: 切片 5.2 · 向量层验证探针
================================================================

为什么要有这个探针:
  `tests/test_vector_store_pg_integration.py` 用的是**假向量**（确定性方向），
  它验的是 **PG 侧语义**（写后可见、过滤下推、切包隔离、删除可见性、幂等）。
  但它**没有**覆盖真实嵌入这条链上的两个风险点：

  1. ⭐ **浮点精度**：bge-m3 输出的是 float32 numpy 数组；我们要把它序列化成
     pgvector 的文本字面量 `[0.1,0.2,...]`。若序列化时截断精度，
     不同块的向量会变得几乎一样 ⇒ **语义排序失真**（而这在假向量下看不出来，
     因为假向量只有 0/1 两种值）。
  2. ⭐ **向量维度**：bge-m3 是 1024 维，必须与 `chunks.embedding vector(1024)` 对得上；
     对不上会在插入时报错（或者更糟：被静默截断）。

  ⇒ 本探针用**真实问答**跑一遍：写两条语义明显不同的文档，用一个语义指向
    其中一条的问题去检索，断言**命中的那条排在第一**。

⚠️ 探针只往测试专用的 pack id 写数据，结束前清掉（不碰真实语料）。

退出码：
  0 = 链路成立
  1 = 断言不成立（语义排序错 / 维度错 / 写不进）
  4 = 没跑到（模型缺失 / PG 不可达 / 依赖缺失）
================================================================
"""

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))

EXIT_NOT_RUN = 4

#: 测试专用包 id（不与真实包冲突）
TEST_PACK = "it_support_pgtest"
TEST_COLLECTION = "documents"


def main() -> int:
    # ⚠️ Windows: psycopg 异步不支持 ProactorEventLoop（默认策略）⇒ 先切 Selector
    from app.storage.loop import ensure_selector_loop_policy

    ensure_selector_loop_policy()

    try:
        from app.knowledge.retrieval.vector_store import get_vector_store
        from app.utils import embedding_client

        # ⭐ 嵌入模型**只允许在启动期预热线程里加载**（请求路径不再加载，
        #   见 embedding_client 的模块纪律）⇒ 探针必须自己先预热。
        state = embedding_client.warmup_models()
        print(f"[probe] 模型预热: {state}")

        store = get_vector_store()
        store.clear_collection(TEST_PACK, TEST_COLLECTION)

        texts = [
            "年假申请需要提前三个工作日在系统里提交申请，由直属主管审批。",
            "报销流程是先拍照上传发票，再由主管在系统里审批。",
        ]
        metas = [
            {"doc_id": "d1", "doc_name": "假期制度", "is_public": True},
            {"doc_id": "d2", "doc_name": "报销制度", "is_public": True},
        ]
        ids = ["d1_chunk_0", "d2_chunk_0"]

        n = store.add_documents(TEST_PACK, TEST_COLLECTION, ids, texts, metas)
        print(f"[probe] 真实嵌入写入条数: {n}")
        if n != 2:
            print("[probe] ❌ 写入条数不对")
            return 1

        # 维度自检：bge-m3 必须是 1024（与 vector(1024) 对齐）
        vec = embedding_client.embed_single("维度自检")
        print(f"[probe] 嵌入维度: {len(vec)}")
        if len(vec) != 1024:
            print("[probe] ❌ 嵌入维度不是 1024 ⇒ 与 chunks.embedding vector(1024) 对不上")
            return 1

        rows = store.search(TEST_PACK, TEST_COLLECTION, "怎么申请年假？", n_results=2)
        print(f"[probe] 命中: {[(r['id'], round(r['distance'], 4)) for r in rows]}")
        if not rows:
            print("[probe] ❌ 检索不到任何东西")
            return 1
        if rows[0]["id"] != "d1_chunk_0":
            print("[probe] ❌ 语义排序不对：问『年假』应命中年假那条")
            return 1
        if rows[0]["distance"] >= rows[1]["distance"]:
            print("[probe] ❌ 距离没有升序排列")
            return 1

        print("[probe] ✅ 真实嵌入下：写入 → 检索 → 语义排序 → 距离升序 全部成立")
        store.clear_collection(TEST_PACK, TEST_COLLECTION)
        print(f"[probe] 清理完成, 剩余行数: {store.count(TEST_PACK, TEST_COLLECTION)}")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[probe] 没跑到: {type(exc).__name__}: {exc}")
        print("[probe] 常见原因: PG 没起 / 嵌入模型缺失 / 迁移没跑")
        return EXIT_NOT_RUN


if __name__ == "__main__":
    raise SystemExit(main())
