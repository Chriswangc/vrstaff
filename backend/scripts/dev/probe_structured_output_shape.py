"""
================================================================
模块名: probe_structured_output_shape.py
作用: 探针 — with_structured_output 在"模型没发 tool_call"时的实际返回形状
级别: 诊断探针 (scripts/dev/, 不参与生产链路)

背景 (2026-10-21):
  intent.py / entity.py 用 with_structured_output(...) 做结构化输出,
  并靠"返回 None"来识别"模型没发 tool_call"这个降级信号。
  但**本函数要改用 include_raw=True** —— 因为只有拿到 raw AIMessage 才拿得到
  token 用量 (结构化后的 Pydantic 对象上没有 usage)。

  改之前必须先确认两件事:
    1. include_raw=False 时, "没发 tool_call" 到底返回 None 还是抛异常?
       (现有代码按 None 处理, 若实际是抛异常, 那现有降级分支其实没被走到)
    2. include_raw=True 时返回的 dict 到底有哪些键?

  本探针用 FakeMessagesListChatModel 构造两种响应:
    A. 模型只写正文、没发 tool_call
    B. 模型发了 tool_call

运行方式:
  python -m scripts.dev.probe_structured_output_shape
================================================================
"""

import json

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field


class ProbeResult(BaseModel):
    """探针用的最小结构化 schema。"""

    intent: str = Field(default="", description="分类结果")
    entities: list[str] = Field(default_factory=list)


def _probe(label: str, response: AIMessage) -> dict:
    print(f"\n=== {label} ===")
    out: dict = {}

    # --- include_raw=False (现状) ---
    try:
        model = FakeMessagesListChatModel(responses=[response])
        structured = model.with_structured_output(
            ProbeResult, method="function_calling"
        )
        result = structured.invoke([{"role": "user", "content": "hi"}])
        out["no_include_raw"] = {
            "raised": None,
            "type": type(result).__name__,
            "value": repr(result)[:160],
            "is_none": result is None,
        }
    except Exception as exc:  # noqa: BLE001
        out["no_include_raw"] = {
            "raised": type(exc).__name__,
            "message": str(exc)[:160],
        }

    # --- include_raw=True (新方案) ---
    try:
        model2 = FakeMessagesListChatModel(responses=[response])
        structured2 = model2.with_structured_output(
            ProbeResult, method="function_calling", include_raw=True
        )
        result2 = structured2.invoke([{"role": "user", "content": "hi"}])
        out["include_raw"] = {
            "raised": None,
            "keys": sorted(result2.keys()) if isinstance(result2, dict) else None,
            "parsed_is_none": (
                result2.get("parsed") is None if isinstance(result2, dict) else None
            ),
            "parsing_error": (
                type(result2.get("parsing_error")).__name__
                if isinstance(result2, dict) and result2.get("parsing_error")
                else None
            ),
            "raw_has_usage_metadata": (
                hasattr(result2.get("raw"), "usage_metadata")
                if isinstance(result2, dict)
                else None
            ),
        }
    except Exception as exc:  # noqa: BLE001
        out["include_raw"] = {"raised": type(exc).__name__, "message": str(exc)[:160]}

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return out


def main() -> None:
    print("=" * 68)
    print("探针: with_structured_output 的返回形状")
    print("=" * 68)

    # A. 模型只写正文、没发 tool_call —— 这是当前的降级信号来源
    _probe("A: 模型只写正文(没发 tool_call)", AIMessage(content='{"intent":"knowledge"}'))

    # B. 模型发了 tool_call —— 正常路径
    _probe(
        "B: 模型发了 tool_call",
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "ProbeResult",
                    "args": {"intent": "knowledge", "entities": ["支付网关"]},
                    "id": "call_1",
                    "type": "tool_call",
                }
            ],
        ),
    )


if __name__ == "__main__":
    main()
