"""
================================================================
模块名: l3_08_async_streaming.py
作用: L3.08 异步流式 — astream_events 真流式
级别: L3 LangGraph 单智能体工程
对应 SPEC: Q5.2 LangGraph 生产可观测 / SSE 流式协议
对应面试题: astream_events vs stream / on_chat_model_stream / TTFT 优化
对比课程: L0 agents/base.py(astream chunk yield) / L3.02 ReAct(同步)

设计思路:
  1. 流式协议价值:
     → 前端 TTFT (Time To First Token) < 1s(用户感知"立即响应")
     → 同步调用:用户等完整答案才能渲染
     → 流式调用:每个 token 立即推送给前端
  2. astream_events(v2) 事件类型:
     → on_chain_start / on_chain_end
     → on_chat_model_start / on_chat_model_stream / on_chat_model_end
     → on_tool_start / on_tool_end
     → on_retriever_start / on_retriever_end
  3. 关键技巧:
     → 用 version="v2" 监听事件流(不是 stream_mode="events")
     → 过滤 on_chat_model_stream → 提取 token → 推 SSE
     → on_tool_start 给前端展示"调用工具"
     → ⚠️ 白名单过滤不能省: on_chain_start/on_chain_end 是图内部结构,
       混进 SSE 会让前端思考面板出现"没有对应步骤"的幽灵事件
       (与 L0 ANSWER_STREAM_NODES 白名单同源问题)
  4. 生产实践:
     → FastAPI SSE → 监听 graph.astream_events
     → yield 每个 token 给前端(EventSource)
     → 单条事件 data 要截断, 否则整个 payload 灌进 SSE 撑爆前端渲染
  5. ⚠️ collaborator 必须在模块级绑定(见下方 import):
     → 函数体内延迟 import 会让 monkeypatch 失效, 单测打到真实 API
     → 与 L0 约定一致: 模块级名字 + 测试替身

LangChain/LangGraph 抽象映射:
  - graph.astream_events(input, version="v2"): 异步事件流
  - event["event"]: 事件类型
  - event["data"]: 事件数据(包含 chunk/output)
  - asyncio: Python 异步运行时
  - AsyncIterator: 惰性消费, 边跑边推(不能先物化成 list)

运行方式:
  python -m app.learn.l3_single_agent.l3_08_async_streaming
================================================================
"""

from collections.abc import AsyncIterator

from langchain_core.messages import HumanMessage

from app.learn.l3_single_agent.l3_02_react_agent import build_react_graph

# 放行给前端的事件白名单(其余图内部事件一律过滤)
STREAM_WHITELIST = ("on_chat_model_stream", "on_tool_start", "on_tool_end")

# 单条事件 data 上限, 防止整个 payload 推进 SSE
MAX_EVENT_DATA_CHARS = 200


# ============================================================
# Public API(Seam 1: stream_react)
# ============================================================

async def stream_react(query: str) -> AsyncIterator[dict]:
    """
    流式运行 ReAct 智能体,逐事件 yield

    Args:
        query: 用户查询

    Yields:
        {"event_type": ..., "name": ..., "data": ...}
    """
    graph = build_react_graph()

    async for event in graph.astream_events(
        {"messages": [HumanMessage(content=query)], "scratchpad": [], "iteration_count": 0},
        version="v2",
    ):
        event_type = event.get("event", "")
        # 只放行白名单事件(见 STREAM_WHITELIST 说明)
        if event_type in STREAM_WHITELIST:
            yield {
                "event_type": event_type,
                "name": event.get("name", ""),
                "data": str(event.get("data", ""))[:MAX_EVENT_DATA_CHARS],
            }


# ============================================================
# Public API(Seam 2: collect_events)
# ============================================================

async def collect_events(graph, input_dict: dict) -> list[dict]:
    """
    收集图执行的所有事件(用于测试)

    Args:
        graph: CompiledStateGraph
        input_dict: 输入状态

    Returns:
        事件列表
    """
    events = []
    async for event in graph.astream_events(input_dict, version="v2"):
        events.append({
            "event_type": event.get("event", ""),
            "name": event.get("name", ""),
        })
    return events


if __name__ == "__main__":
    print("=" * 60)
    print("L3.08 异步流式 演示")
    print("=" * 60)
    print("\n[1] astream_events(v2) 事件类型:")
    print("  - on_chain_start / on_chain_end")
    print("  - on_chat_model_stream(每 token)")
    print("  - on_tool_start / on_tool_end")
    print("  - on_retriever_start / on_retriever_end")

    print("\n[2] 前端集成:")
    print("  FastAPI SSE 监听 astream_events → yield token → EventSource")

    print("\n[3] 演示 stream_react(需 DEEPSEEK_API_KEY):")
    print("  async for event in stream_react('支付网关'):")
    print("      print(event)")

    print("\n[4] 测试见 tests/learn_l3/test_l3_08_streaming.py(离线替身, 无需 API Key)")
