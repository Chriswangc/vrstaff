"""
================================================================
守卫: 切包不串味 —— 换领域包后检索不到上一个包的文档
================================================================
目标（规约决策 47 / ADR-0006 决定 5）：向量集合、BM25 索引、图谱节点、
文档行都按包 id 划命名空间；切换包之后上一个包的数据**惰性留存**，
但**不会被检索到**。

⚠️ 这条守卫的结构性前提：它需要**包加载器**与**按包存储**，
   两者都是切片 1 的产物 ⇒ 切片 0 阶段它只能标 xfail。
   标 xfail 而不是"裸红"：裸红会让 CI 长期红、失去信号意义；
   strict=True 保证切片 1 落地后它**转绿即失败** ——
   逼着人摘掉标记，而不是让"预期失败"悄悄变成"永远绿"。

⭐ 断言的是**外部行为**（切包后检索结果里没有上一个包的文档），
   不碰内部实现（集合名怎么拼、索引文件放哪）。
================================================================
"""

from __future__ import annotations

import pytest


@pytest.mark.xfail(
    strict=True,
    reason="切片 1：需要 app/packs/loader.py 与按包存储（组件尚不存在）",
)
def test_switching_pack_does_not_leak_previous_pack_documents() -> None:
    """切包后，检索结果里不得出现上一个包的文档。"""
    # ① 两个最小包（HR = 最小包，IT = 全功能参考包）
    from app.packs.loader import load_pack  # noqa: F401  ← 切片 1 之前不存在

    it_pack = load_pack("packs/it_support")
    hr_pack = load_pack("packs/hr")

    # ② 切到 IT 包检索一次，记住命中的 doc_id
    from app.retrieval import knowledge_search

    it_hits = knowledge_search.search("支付网关", pack=it_pack)
    assert it_hits, "IT 包检索应有命中 —— 否则这条守卫是空转"

    # ③ 切到 HR 包再检索同样的问题
    hr_hits = knowledge_search.search("支付网关", pack=hr_pack)

    it_doc_ids = {hit.doc_id for hit in it_hits}
    hr_doc_ids = {hit.doc_id for hit in hr_hits}
    assert not (it_doc_ids & hr_doc_ids), (
        f"切包后检索到了上一个包的文档: {it_doc_ids & hr_doc_ids} —— "
        "存储没有按包 id 隔离"
    )
