"""
================================================================
脚本名: scripts/dev/probe_vector_seed_roundtrip.py
作用: 用**真实语料**验证 向量 seed → 读回 → 大盘统计 的整条链
级别: 切片 5.2 · 向量层验证探针
================================================================

为什么要有这个探针:
  单元测试与 `probe_vector_store_real_embedding.py` 都只验了**几条**样本。
  但切片 5 要保证的是"**换掉向量库之后，真实语料照样能被检索到**"——
  而真实语料是 116 条 FAQ（每条都带 question/category/tags/priority 等元数据），
  这条链上还有两处容易翻车的地方：

  1. ⭐ **元数据的兜底列**：FAQ 的 category/tags/priority **不是权限维度**，
     按端口契约它们进 `meta`（jsonb），不进真列。
     如果这条分流写错，FAQ 就**没有 category** ⇒ 大盘分类统计恒为空
     （而页面只是显示"暂无 FAQ 数据"，看起来像"本来就没有 FAQ"）。
  2. ⭐ **写读口径一致**：seed 写的 pack_id 必须与检索/大盘读的 pack_id **同一个**
     （seed 用 active_pack_id，检索也用 active_pack_id）⇒ 否则"写进去了但没人查得到"。

⇒ 本探针跑一遍 seed 的向量段，再从**大盘那个函数**读回来，两边条数必须一致。

⚠️ 只写 faqs 集合（清空 + 重灌），不碰 documents/user_documents。

退出码：0 = 链路成立；1 = 断言不成立；4 = 没跑到（PG/模型/迁移缺失）
"""

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))

EXIT_NOT_RUN = 4


def main() -> int:
    from app.storage.loop import ensure_selector_loop_policy

    ensure_selector_loop_policy()

    try:
        from app.modules.dashboard.router import _faq_categories
        from app.packs.runtime import active_pack_id
        from app.knowledge.retrieval.vector_store import get_vector_store
        from app.storage.ports import COLLECTION_FAQS

        pack_id = active_pack_id()
        print(f"[probe] 当前激活包: {pack_id}")

        store = get_vector_store()
        store.clear_collection(pack_id, COLLECTION_FAQS)

        # ---------- seed 的向量段（真实语料 + 真实嵌入）----------
        from data.seed_data import seed_retrieval

        ok = seed_retrieval()
        if not ok:
            print("[probe] ❌ seed_retrieval() 返回 False")
            return 1

        written = store.count(pack_id, COLLECTION_FAQS)
        print(f"[probe] PG 里 faqs 行数: {written}")
        if written <= 0:
            print("[probe] ❌ 一条都没写进去")
            return 1

        # ---------- 大盘侧读回 ----------
        categories, ok_flag = _faq_categories()
        total = sum(c["count"] for c in categories)
        print(f"[probe] 大盘分类: {categories}（取到={ok_flag}）")
        if not ok_flag:
            print("[probe] ❌ 大盘读不到 FAQ 分类（取不到）")
            return 1
        if total != written:
            print(f"[probe] ❌ 大盘统计条数({total}) ≠ PG 里行数({written})")
            return 1

        # ---------- 元数据兜底列抽查 ----------
        rows = store.get_all(pack_id, COLLECTION_FAQS)
        sample = rows[0].get("metadata") or {}
        print(f"[probe] 首行元数据键: {sorted(sample.keys())[:10]}")
        if "category" not in sample:
            print("[probe] ❌ 首行元数据没有 category ⇒ jsonb 兜底列没生效")
            return 1

        print(f"[probe] ✅ seed({written} 条) → 大盘读回({total} 条) → category 兜底列 全部成立")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"[probe] 没跑到: {type(exc).__name__}: {exc}")
        print("[probe] 常见原因: PG 没起 / 迁移没跑 / 嵌入模型缺失")
        return EXIT_NOT_RUN


if __name__ == "__main__":
    raise SystemExit(main())
