"""
================================================================
模块名: l1_01_chatmodel_and_prompt.py
作用: L1.01 ChatModel + ChatPromptTemplate 基础调用
级别: L1 LangChain 核心筑基
对应 SPEC: Q2.1 LangChain Chain 和原生 LLM 对话的区别
对应面试题: invoke/stream/batch 三种调用方式 / 模板变量 + partial 预填
对比课程: L1.02 LCEL 链式(本模块用传统 invoke,L1.02 升级到 LCEL)

设计思路:
  1. ChatPromptTemplate.from_messages: 构造多角色消息模板(system + human)
  2. ChatModel.invoke(): 同步单次调用,传入消息列表返回 AIMessage
  3. 模板变量 {question}: 动态填充用户输入
  4. 这是最基础的 LangChain 调用,作为 L1 的"Hello World"

LangChain/LangGraph 抽象映射:
  - ChatOpenAI / ChatModel: BaseChatModel 子类,DeepSeek 兼容
  - ChatPromptTemplate.from_messages(): 多角色模板构造
  - SystemMessage / HumanMessage: langchain_core.messages 标准消息类型
  - invoke(messages): 同步单次调用 → AIMessage
  - stream/ainvoke/abatch: 异步/批量/流式(本模块只演示 invoke,L1.02 升级)

为什么从 invoke 开始?
  → 最简单的同步接口,无异步/流式/批量的概念负担
  → 与 L0 工业代码风格保持一致,便于学习者对比 LCEL 升级前后差异
  → 真实生产中,简单场景用 invoke 即可,只有高并发/流式场景才需要 stream/ainvoke
================================================================

运行方式:
  python -m app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt
"""

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate


# ============================================================
# Public API(Seam 1: build_chat_prompt)
# ============================================================

def build_chat_prompt() -> ChatPromptTemplate:
    """
    构造一个 ChatPromptTemplate(system + human 双角色)

    Returns:
        ChatPromptTemplate 实例,可调用 format_messages(question=...) 填充变量
    """
    return ChatPromptTemplate.from_messages([
        ("system", "你是一个企业内部知识库助手,简洁专业地回答用户问题。"),
        ("human", "{question}"),
    ])


# ============================================================
# Public API(Seam 2: invoke_simple_chain)
# ============================================================

def get_llm(temperature: float = 0.1):
    """
    LLM 工厂(模块级, 测试可通过 module.get_llm = lambda: mock 替换)

    复用 L0 现有 LLM 工厂 (provider 无关, 见 app/utils/llm.py)
    """
    from app.utils.llm import get_llm as _get_llm
    return _get_llm(temperature=temperature)


def invoke_simple_chain(messages: list[str]) -> str:
    """
    同步调用 LLM,返回字符串回答

    Args:
        messages: 用户消息列表(单元素时仅用第一条;多元素可扩展为多轮)

    Returns:
        LLM 返回的字符串内容
    """
    llm = get_llm(temperature=0.1)
    prompt = build_chat_prompt()
    formatted = prompt.format_messages(question=messages[0])

    response = llm.invoke(formatted)
    return response.content


# ============================================================
# 独立运行入口(`python -m app.learn.l1_langchain_basics.l1_01_chatmodel_and_prompt`)
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L1.01 ChatModel + ChatPromptTemplate 演示")
    print("=" * 60)

    prompt = build_chat_prompt()
    print(f"\n[1] 模板类型: {type(prompt).__name__}")
    print(f"[2] 格式化消息(填充 question='支付网关有什么功能?'):")
    for msg in prompt.format_messages(question="支付网关有什么功能?"):
        print(f"  - {msg.type}: {msg.content[:80]}...")

    print("\n[3] 调用 LLM(需要 DEEPSEEK_API_KEY):")
    try:
        answer = invoke_simple_chain(["支付网关有什么功能?"])
        print(f"  回答: {answer[:200]}")
    except Exception as e:
        print(f"  [跳过] 真实 API 调用失败(预期行为,测试中用 mock): {type(e).__name__}: {e}")