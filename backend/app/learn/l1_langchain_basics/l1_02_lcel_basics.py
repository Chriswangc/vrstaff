"""
================================================================
模块名: l1_02_lcel_basics.py
作用: L1.02 LCEL 链式调用 — LangChain Expression Language
级别: L1 LangChain 核心筑基
对应 SPEC: Q2.1 LCEL 相比传统 SequentialChain 的生产优势 / Q2.3 Runnable 接口核心作用
对应面试题: Runnable 通用接口 / invoke/stream/abatch / 异步流式统一
对比课程: L1.01 ChatModel + Prompt(本模块升级到 LCEL)

设计思路:
  1. LCEL 表达式语法: prompt | model | parser
     → 用 | 运算符串联组件(类似 Unix pipeline)
     → 返回 Runnable 实例,统一 invoke/stream/ainvoke/batch 接口
  2. 三种调用方式:
     → invoke: 同步单次(简单场景)
     → stream: 同步流式(前端逐 token 渲染)
     → ainvoke: 异步单次(高并发)
     → abatch: 异步批量(批量处理)
  3. 为什么用 LCEL 而不是传统 SequentialChain?
     → 支持异步/流式,SequentialChain 不支持
     → 中间结果可观测(LangSmith trace)
     → 组件自由拼接,不是写死顺序
     → 性能更高,官方主推

LangChain/LangGraph 抽象映射:
  - ChatPromptTemplate: 提示模板
  - BaseChatModel: LLM 实例
  - StrOutputParser: 输出解析为字符串
  - Runnable: 通用协议,所有 LCEL 组件都实现
  - chain.invoke / chain.stream: 同步调用
  - chain.ainvoke / chain.astream: 异步调用
================================================================

运行方式:
  python -m app.learn.l1_langchain_basics.l1_02_lcel_basics
"""

from typing import Iterator, Union
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable


# ============================================================
# 工厂函数(在测试中可被 monkeypatch 替换为 mock_llm)
# ============================================================

def get_chat_model():
    """获取 LLM 实例(测试中可 monkeypatch 为 mock)"""
    from app.utils.llm import get_llm
    return get_llm(temperature=0.1)


# ============================================================
# Public API(Seam 1: build_lcel_chain)
# ============================================================

def build_lcel_chain() -> Runnable:
    """
    构造 LCEL 链: prompt | model | parser

    Returns:
        Runnable 实例,可调用 invoke({"question": "..."}) / stream({"question": "..."})
    """
    prompt = ChatPromptTemplate.from_messages([
        ("system", "你是一个企业内部知识库助手,简洁专业地回答用户问题。"),
        ("human", "{question}"),
    ])
    model = get_chat_model()
    parser = StrOutputParser()
    return prompt | model | parser


# ============================================================
# Public API(Seam 2: run_chain)
# ============================================================

def run_chain(
    input_dict: dict,
    *,
    mode: str = "sync",
) -> Union[str, Iterator[str]]:
    """
    用 LCEL 链处理输入,支持 sync/stream 两种模式

    Args:
        input_dict: 输入字典(LCEL 表达式会自动填充模板变量)
        mode:
            - "sync": 同步调用,返回完整字符串
            - "stream": 流式调用,返回字符串迭代器

    Returns:
        str 或 Iterator[str]

    Raises:
        ValueError: mode 不在支持列表
    """
    if mode not in ("sync", "stream"):
        raise ValueError(f"不支持的 mode: {mode}(支持: sync / stream)")

    chain = build_lcel_chain()

    if mode == "sync":
        return chain.invoke(input_dict)
    else:  # stream
        return chain.stream(input_dict)


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L1.02 LCEL 链式调用 演示")
    print("=" * 60)

    print("\n[1] 同步调用 invoke:")
    try:
        result = run_chain({"question": "支付网关是什么?"}, mode="sync")
        print(f"  结果: {result[:200]}")
    except Exception as e:
        print(f"  [跳过] 真实 API 失败: {type(e).__name__}")

    print("\n[2] 流式调用 stream(逐 chunk 输出):")
    try:
        for chunk in run_chain({"question": "什么对比特币?"}, mode="stream"):
            print(f"  chunk: {chunk[:50]}")
    except Exception as e:
        print(f"  [跳过] 真实 API 失败: {type(e).__name__}")