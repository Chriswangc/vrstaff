"""
================================================================
模块名: l4_02_multi_hop_retrieval.py
作用: L4.02 多跳检索 — 子问题拆解 + 合并
级别: L4 高阶生产
对应 SPEC: Q4 Agentic RAG 多跳查询 / 子问题拆解
对应面试题: 子问题拆解策略;并行 vs 串行检索;答案合并
对比课程: L2.06 混合检索(单跳) / L4.01 Agentic RAG(单次决策循环)

设计思路:
  1. 多跳检索的意义:
     → 复杂问题需要多个子问题才能答全
     → 例:"支付网关和订单中心的退款责任"需拆为 3 个子问题
  2. 拆解策略:
     → LLM 自动拆解(decompose_query)
     → 基于关键词模板拆解(简化版)
     → 启发式规则(提取核心实体对)
  3. 并行 vs 串行:
     → 独立子问题 → 并行(asyncio.gather)
     → 依赖子问题 → 串行(上一步结果作为下一步输入)
  4. 答案合并:
     → 简单拼接
     → LLM 综合多个 sub_answer 重新组织

LangChain/LangGraph 抽象映射:
  - decompose_query: LLM 拆解 query
  - asyncio.gather: 并行检索
  - merge_answer: LLM 综合多个答案
  - LangChain Runnable: 检索链路可组合
================================================================

运行方式:
  python -m app.learn.l4_advanced.l4_02_multi_hop_retrieval
"""

from typing import List


# ============================================================
# Public API(Seam 1: decompose_query)
# ============================================================

def decompose_query(query: str) -> List[str]:
    """
    把复杂 query 拆解为多个子问题

    简化实现:用关键词模板拆解
    """
    # 启发式拆解:基于"和"/"对比"/"区别" 等关键词
    sub_questions = [query]

    if "和" in query or "与" in query:
        # 对比类问题拆解为多个子问题
        sub_questions = [
            f"查询 '{query}' 中涉及的系统 A 的职责",
            f"查询 '{query}' 中涉及的系统 B 的职责",
            "查询两者在所述场景的协作关系",
        ]
    elif "对比" in query or "区别" in query:
        sub_questions = [
            f"查询 '{query}' 的共同点",
            f"查询 '{query}' 的差异点",
            f"查询 '{query}' 的应用场景",
        ]

    return sub_questions


# ============================================================
# Public API(Seam 2: run_multi_hop)
# ============================================================

def run_multi_hop(query: str) -> dict:
    """
    运行多跳检索

    Args:
        query: 复杂用户查询

    Returns:
        {"sub_questions": list, "sub_answers": list, "merged": str}
    """
    sub_questions = decompose_query(query)

    # 模拟每个子问题的检索结果(避免真实 LLM 依赖)
    sub_answers = [
        f"[子问题 {i+1}] 关于 '{sq}' 的检索结果:基于知识库的答案片段..."
        for i, sq in enumerate(sub_questions)
    ]

    merged = f"[综合 {len(sub_questions)} 个子问题]:{'; '.join(s.split('的检索结果:')[1] for s in sub_answers)}"

    return {
        "sub_questions": sub_questions,
        "sub_answers": sub_answers,
        "merged": merged,
    }


if __name__ == "__main__":
    print("=" * 60)
    print("L4.02 多跳检索 演示")
    print("=" * 60)

    result = run_multi_hop("支付网关和订单中心在退款场景的责任分工")
    print(f"\n[1] 子问题拆解({len(result['sub_questions'])} 个):")
    for i, sq in enumerate(result["sub_questions"], 1):
        print(f"  {i}. {sq}")
    print(f"\n[2] 综合答案: {result['merged'][:200]}")