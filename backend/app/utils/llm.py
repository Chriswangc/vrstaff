"""
================================================================
模块名: llm.py
作用: DeepSeek LLM 调用封装 — 兼容 OpenAI SDK

设计思路:
  1. 为什么封装而不是直接调用？
     → 统一错误处理、日志记录、重试逻辑，避免各处重复代码
  2. 为什么用 ChatOpenAI 而不是 DeepSeek 专用 SDK？
     → DeepSeek 兼容 OpenAI API 格式，ChatOpenAI 可以直接用，
        未来切换其他 LLM Provider 只需改配置，无需改代码
================================================================
"""

from langchain_openai import ChatOpenAI
from app.config import settings


def get_llm(
    model: str = None,
    temperature: float = 0.1,
    max_tokens: int = 2048,
) -> ChatOpenAI:
    """
    获取 LLM 实例
    
    参数:
        model: 模型名称，默认使用配置中的 DEEPSEEK_MODEL
        temperature: 温度参数，越低越确定（0.0~1.0）
            - 意图识别用 0.0（要求确定性）
            - 闲聊用 0.7（增加多样性）
        max_tokens: 最大输出 token 数
    
    返回:
        ChatOpenAI 实例，兼容 LangChain 生态
    """
    return ChatOpenAI(
        model=model or settings.DEEPSEEK_MODEL,
        api_key=settings.DEEPSEEK_API_KEY,
        base_url=settings.DEEPSEEK_BASE_URL,
        temperature=temperature,
        max_tokens=max_tokens,
    )


def get_llm_streaming(
    model: str = None,
    temperature: float = 0.1,
    max_tokens: int = 2048,
) -> ChatOpenAI:
    """
    获取支持流式输出的 LLM 实例
    
    与 get_llm 的区别：开启 streaming=True，配合 FastAPI SSE 使用
    """
    return ChatOpenAI(
        model=model or settings.DEEPSEEK_MODEL,
        api_key=settings.DEEPSEEK_API_KEY,
        base_url=settings.DEEPSEEK_BASE_URL,
        temperature=temperature,
        max_tokens=max_tokens,
        streaming=True,  # 开启流式输出
    )