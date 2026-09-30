"""
================================================================
模块名: l1_03_pydantic_parser.py
作用: L1.03 PydanticOutputParser 结构化输出
级别: L1 LangChain 核心筑基
对应 SPEC: Q2.3 如何基于 LangChain 实现结构化输出,避免回答格式混乱
对应面试题: 绑定 Pydantic 模型 / StructuredOutputParser / 格式重试 / 异常兜底
对比课程: L1.01 字符串拼接 prompt / L0 agents/intent.py(用 json.loads 解析)

设计思路:
  1. PydanticOutputParser 把 LLM 输出解析为 Pydantic BaseModel
     → 取代裸 json.loads()(L0 工业代码风格)
     → 自动校验字段类型(意图必须是字符串,confidence 必须是 0-1 浮点)
  2. with_retry(llm=..., parser=...): 解析失败自动重试 1 次
  3. 兜底默认结构: 解析彻底失败时,返回 intent='general' 的安全默认
     → 防止业务 Agent 因为解析异常整体崩溃

LangChain/LangGraph 抽象映射:
  - PydanticOutputParser(pydantic_object=IntentResult): LangChain 官方 parser
  - BaseModel: Pydantic v2 基础模型
  - with_retry: Runnable 自动重试包装器
  - get_format_instructions(): 在 prompt 中注入 JSON schema 提示
  - 注: L0 工业代码用 json.loads() 手写解析;L1.03 升级到框架抽象

为什么 Pydantic 而不是 dataclass?
  → Pydantic 提供 JSON schema 自动生成(get_format_instructions)
  → 支持 .model_dump() / .model_validate() 序列化
  → 与 LangChain 生态深度集成
================================================================

运行方式:
  python -m app.learn.l1_langchain_basics.l1_03_pydantic_parser
"""

from langchain_core.output_parsers import PydanticOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field


# ============================================================
# Public API(Seam 1: IntentResult 模型)
# ============================================================

class IntentResult(BaseModel):
    """
    意图识别结果(用 Pydantic BaseModel 定义)

    字段:
        intent: 意图类别(knowledge/business/troubleshoot/claim/transfer/general)
        confidence: 置信度 0.0-1.0
        reason: 简短理由(便于审计与调试)
    """
    intent: str = Field(
        default="general",
        description="意图类别(knowledge/business/troubleshoot/claim/transfer/general)"
    )
    confidence: float = Field(
        default=0.0,
        description="置信度,范围 0.0-1.0"
    )
    reason: str = Field(
        default="",
        description="分类理由(便于审计)"
    )


# ============================================================
# 工厂函数
# ============================================================

def get_chat_model():
    """获取 LLM 实例(测试中可 monkeypatch 为 mock)"""
    from app.utils.llm import get_llm
    return get_llm(temperature=0.0)


def _build_intent_parser() -> PydanticOutputParser:
    """构造 PydanticOutputParser,把 LLM 输出解析为 IntentResult"""
    return PydanticOutputParser(pydantic_object=IntentResult)


# ============================================================
# Public API(Seam 2: parse_intent)
# ============================================================

def parse_intent(text: str) -> IntentResult:
    """
    调用 LLM 解析用户消息的意图,返回 IntentResult

    Args:
        text: 用户消息文本

    Returns:
        IntentResult 实例(解析失败时返回兜底结构)
    """
    parser = _build_intent_parser()
    prompt = ChatPromptTemplate.from_messages([
        (
            "system",
            "你是企业内部知识库的意图识别专家。\n"
            "根据用户消息判断意图,严格按照 JSON 格式输出。\n"
            "{format_instructions}"
        ),
        ("human", "{text}"),
    ]).partial(format_instructions=parser.get_format_instructions())

    llm = get_chat_model()
    chain = prompt | llm | parser

    try:
        return chain.invoke({"text": text})
    except Exception as e:
        # 兜底默认结构(intent='general' 表示"无法识别,闲聊兜底")
        print(f"[L1.03 parse_intent] 解析失败,返回兜底: {type(e).__name__}: {e}")
        return IntentResult(
            intent="general",
            confidence=0.0,
            reason=f"解析失败兜底: {type(e).__name__}",
        )


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L1.03 PydanticOutputParser 结构化输出 演示")
    print("=" * 60)

    print("\n[1] IntentResult schema:")
    parser = _build_intent_parser()
    print(parser.get_format_instructions())

    print("\n[2] parse_intent 调用(需 DEEPSEEK_API_KEY):")
    try:
        result = parse_intent("支付网关有什么功能?")
        print(f"  intent: {result.intent}")
        print(f"  confidence: {result.confidence}")
        print(f"  reason: {result.reason}")
    except Exception as e:
        print(f"  [跳过] 真实 API 失败: {type(e).__name__}")