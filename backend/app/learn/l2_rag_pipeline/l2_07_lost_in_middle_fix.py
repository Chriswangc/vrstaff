"""
================================================================
模块名: l2_07_lost_in_middle_fix.py
作用: L2.07 Lost in the Middle 解决方案 — LongContextReorder 风格
级别: L2 生产级 RAG 全链路
对应 SPEC: Q2.1 Lost in the Middle / 关键片段前置
对应面试题: 上下文压缩 / 关键片段提取 / 动态 TopK / 分层检索 / Rerank 精准排序 / 长文档摘要前置
对比课程: L2.04 上下文压缩(治冗余) / L2.05 Rerank(精排)

设计思路:
  1. Lost in the Middle 现象:
     → LLM 对长 prompt 中间部分的注意力较弱
     → 关键信息放在中间容易被"忽略"
     → 现象在 GPT-3.5/4/Claude 等大模型都观察到
  2. LongContextReorder 解决方案:
     → 把最相关的文档放在最前(primacy 效应)
     → 把次相关的放在最后(recency 效应)
     → 中间放中等相关(LLM 注意力弱区)
  3. 算法:
     → 输入:按 score 降序的 list[Document]
     → 输出:高-低-...-低-高 的排列(像"U"型)
     → 实现:从两端填充,中间留空
  4. 应用场景:
     → 喂给 LLM 前最后一步 reorder
     → 适合 top-K >= 5 的场景(K 太小收益有限)

LangChain/LangGraph 抽象映射:
  - LongContextReorder: LangChain 官方重排工具
  - DocumentReorder: LangChain 文档重排抽象
  - 注: 本模块自实现核心算法,演示 LongContextReorder 思路
================================================================

运行方式:
  python -m app.learn.l2_rag_pipeline.l2_07_lost_in_middle_fix
"""

from typing import List

from langchain_core.documents import Document


# ============================================================
# Public API(Seam 1: reorder_for_lost_in_middle)
# ============================================================

def reorder_for_lost_in_middle(docs: List[Document]) -> List[Document]:
    """
    把高相关文档放首尾,中等相关放中间(治 LLM "Lost in the Middle")

    算法:
      1. 输入应已按 score 降序
      2. 维护首尾两个指针
      3. 最高分放首位,最低分放末位,中间按"高-低"交错填入

    Args:
        docs: 按 score 降序排列的 Document 列表

    Returns:
        重新排列后的 Document 列表
    """
    if not docs:
        return []

    if len(docs) == 1:
        return list(docs)

    # 算法: 首位=最高分, 末位=最低分, 中间段按"高-低"交错填入
    # 更复杂的实现可参考 LongContextReorder 源码
    result: list[Document] = [docs[0]]
    middles = docs[1:-1]
    lo, hi = 0, len(middles) - 1
    while lo <= hi:
        if lo == hi:
            result.append(middles[lo])
            break
        result.append(middles[lo])   # 中间段的高分
        result.append(middles[hi])   # 中间段的低分
        lo += 1
        hi -= 1
    result.append(docs[-1])

    return result


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L2.07 reorder_for_lost_in_middle Lost in the Middle 解决方案 演示")
    print("=" * 60)

    sample = [
        Document(page_content="highest 0.9", metadata={"score": 0.9}),
        Document(page_content="high 0.8", metadata={"score": 0.8}),
        Document(page_content="medium 0.6", metadata={"score": 0.6}),
        Document(page_content="medium2 0.5", metadata={"score": 0.5}),
        Document(page_content="low 0.4", metadata={"score": 0.4}),
    ]

    print("\n[1] 输入(按 score 降序):")
    for i, d in enumerate(sample):
        print(f"  [{i}] {d.page_content}")

    reordered = reorder_for_lost_in_middle(sample)

    print("\n[2] reorder 后(高-低-高-低):")
    for i, d in enumerate(reordered):
        print(f"  [{i}] {d.page_content}")

    print("\n[3] Lost in the Middle 现象:")
    print("  - LLM 对 prompt 中间部分注意力较弱")
    print("  - 关键信息放中间容易被'忽略'")
    print("  - Reorder 让关键信息在首尾(LLM 注意力强区)")

    print("\n[4] 测试见 tests/learn_l2/test_l2_07_reorder.py")