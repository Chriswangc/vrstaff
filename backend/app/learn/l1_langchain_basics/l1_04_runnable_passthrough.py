"""
================================================================
模块名: l1_04_runnable_passthrough.py
作用: L1.04 RunnablePassthrough 数据注入
级别: L1 LangChain 核心筑基
对应 SPEC: Q2.3 Runnable 接口的核心作用 / 数据注入模式
对应面试题: RunnablePassthrough.assign / RunnableParallel 区别
对比课程: L1.02 LCEL 基础(本模块演示 LCEL 中"插入额外数据"的模式)

设计思路:
  1. RunnablePassthrough.assign(context=...): 在 LCEL 表达式中"插入额外字段"
     → 用法: chain = RunnablePassthrough.assign(context=retriever) | prompt | model
     → 类似于 dict.update({"context": retriever_value})
  2. 与 RunnableParallel 区别:
     → assign: 串行依赖,后续节点可以用前面的输出
     → parallel: 完全并行,各分支独立
  3. 典型场景: RAG 检索结果注入到 prompt
     → 输入: {"question": "..."}
     → assign(context=lambda x: retriever(x["question"]))
     → 中间结果: {"question": "...", "context": "检索片段..."}
     → 喂给 prompt 模板

LangChain/LangGraph 抽象映射:
  - RunnablePassthrough: 占位节点,透传输入
  - .assign(**kwargs): 注入额外字段到输入 dict
  - RunnableLambda: 把任意 Python 函数包装为 Runnable
  - LCEL 表达式: prompt | model | parser 可与 RunnablePassthrough 串联
================================================================

运行方式:
  python -m app.learn.l1_langchain_basics.l1_04_runnable_passthrough
"""

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable, RunnablePassthrough


# ============================================================
# 工厂函数
# ============================================================

def get_chat_model():
    """获取 LLM 实例(测试中可 monkeypatch 为 mock)"""
    from app.utils.llm import get_llm
    return get_llm(temperature=0.1)


# ============================================================
# Public API(Seam 1: build_passthrough_chain)
# ============================================================

def build_passthrough_chain() -> Runnable:
    """
    构造带数据注入的 LCEL 链

    链结构:
      输入 {"question": "..."}
        → RunnablePassthrough.assign(context=lambda x: x["context"])
        → {"question": "...", "context": "..."}
        → prompt 模板填充
        → LLM 调用
        → 字符串输出

    Returns:
        Runnable 实例,调用 .invoke({"question": "...", "context": "..."})
    """
    prompt = ChatPromptTemplate.from_messages([
        ("system", "你是企业内部知识库助手,基于上下文回答用户问题。\n上下文: {context}"),
        ("human", "{question}"),
    ])
    model = get_chat_model()
    parser = StrOutputParser()

    # RunnablePassthrough.assign 把 context 字段透传到下游 prompt
    chain = (
        RunnablePassthrough.assign(context=lambda x: x["context"])
        | prompt
        | model
        | parser
    )
    return chain


# ============================================================
# Public API(Seam 2: run_with_injected_context)
# ============================================================

def run_with_injected_context(query: str, context: str) -> dict:
    """
    用 RunnablePassthrough 注入 context 后调用 LLM

    Args:
        query: 用户问题
        context: 注入到 prompt 的上下文(如检索结果)

    Returns:
        {"question": ..., "context": ..., "answer": ...}
    """
    chain = build_passthrough_chain()
    answer = chain.invoke({"question": query, "context": context})
    return {
        "question": query,
        "context": context,
        "answer": answer,
    }


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L1.04 RunnablePassthrough 数据注入 演示")
    print("=" * 60)

    print("\n[1] 演示上下文注入(模拟 RAG 检索片段):")
    try:
        result = run_with_injected_context(
            query="支付网关是什么?",
            context="支付网关是公司核心支付通道,对接微信/支付宝/银联。",
        )
        print(f"  question: {result['question']}")
        print(f"  context: {result['context'][:60]}...")
        print(f"  answer: {result['answer'][:200]}")
    except Exception as e:
        print(f"  [跳过] 真实 API 失败: {type(e).__name__}")