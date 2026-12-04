"""
================================================================
模块名: tests/learn_l3/test_l3_08_streaming.py
作用: L3.08 异步流式测试(astream_events v2)
级别: L3 单元测试
对应 SPEC: TDD 测试规范 — L3.08 seam

测试目标(red → green):
  - collect_events() 返回带 event_type / name 的事件列表
  - 图内 ChatModel 真流式: on_chat_model_stream 每 token 触发一次(TTFT 前提)
  - stream_react() 只放行白名单事件(on_chain_start 不得泄漏到前端)
  - stream_react() 是异步生成器(惰性消费, 不能先跑完再吐)
  - 单条事件 data 被截断, 防止把整个 payload 推进 SSE

离线说明: 用本地 _StreamingEchoModel 替身,不依赖任何 API Key / 网络。
================================================================
"""

from typing import Annotated, TypedDict

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages


class _StreamingEchoModel(BaseChatModel):
    """按字符逐个吐 token 的最小 ChatModel(用于验证 on_chat_model_stream 真流式)"""

    text: str = "支付网关"

    @property
    def _llm_type(self) -> str:
        return "streaming-echo"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        """批量路径(基类要求实现); 本 demo 只关心 _stream 的逐 token 行为"""
        return ChatResult(
            generations=[ChatGeneration(message=AIMessage(content=self.text))],
        )

    def _stream(self, messages, stop=None, run_manager=None, **kwargs):
        for ch in self.text:
            yield ChatGenerationChunk(message=AIMessageChunk(content=ch))


def _build_stream_graph(text: str = "支付网关"):
    """构造一个最小图: 节点内消费 model.stream(), 触发 on_chat_model_stream"""

    class StreamState(TypedDict):
        messages: Annotated[list, add_messages]
        answer: str

    model = _StreamingEchoModel(text=text)

    def answer_node(state: StreamState) -> dict:
        chunks = []
        for chunk in model.stream([HumanMessage(content="支付网关怎么配置")]):
            if chunk.content:
                chunks.append(chunk.content)
        return {"answer": "".join(chunks)}

    workflow = StateGraph(StreamState)
    workflow.add_node("answer", answer_node)
    workflow.set_entry_point("answer")
    workflow.add_edge("answer", END)
    return workflow.compile()


class TestCollectEvents:
    """Seam: collect_events(graph, input_dict) -> list[dict]"""

    @pytest.mark.asyncio
    async def test_returns_list_of_event_dicts(self):
        from app.learn.l3_single_agent.l3_08_async_streaming import collect_events

        graph = _build_stream_graph()
        events = await collect_events(graph, {"messages": [HumanMessage(content="hi")], "answer": ""})

        assert isinstance(events, list) and events
        assert all(set(e) == {"event_type", "name"} for e in events)

    @pytest.mark.asyncio
    async def test_emits_chat_model_stream_per_token(self):
        """
        真流式的判定标准: on_chat_model_stream 每 token 一次。
        若只有一条(或干脆没有), 前端 TTFT 就退化成"整节点跑完再打字机"。

        注: BaseChatModel.stream() 会在内容 chunk 之后补一个空的 metadata
        chunk(用于带出 usage), 所以事件数 ≥ 字符数, 不是严格相等。
        """
        from app.learn.l3_single_agent.l3_08_async_streaming import collect_events

        graph = _build_stream_graph(text="支付网关")  # 4 个字符
        events = await collect_events(graph, {"messages": [HumanMessage(content="hi")], "answer": ""})

        stream_events = [e for e in events if e["event_type"] == "on_chat_model_stream"]
        assert len(stream_events) >= 4

    @pytest.mark.asyncio
    async def test_chat_model_stream_carries_real_token_content(self):
        """事件里带出的必须是真 token 内容(逐 token 拼回原句), 不是空转"""
        graph = _build_stream_graph(text="支付网关")

        chunks = []
        async for event in graph.astream_events(
            {"messages": [HumanMessage(content="hi")], "answer": ""}, version="v2"
        ):
            if event.get("event") == "on_chat_model_stream":
                chunk = event["data"]["chunk"]
                if chunk.content:
                    chunks.append(chunk.content)

        assert "".join(chunks) == "支付网关"

    @pytest.mark.asyncio
    async def test_emits_chain_lifecycle_events(self):
        from app.learn.l3_single_agent.l3_08_async_streaming import collect_events

        graph = _build_stream_graph()
        events = await collect_events(graph, {"messages": [HumanMessage(content="hi")], "answer": ""})

        types = {e["event_type"] for e in events}
        assert "on_chain_start" in types
        assert "on_chain_end" in types


class TestStreamReact:
    """Seam: stream_react(query) -> AsyncIterator[dict]"""

    @pytest.mark.asyncio
    async def test_is_async_generator(self):
        """必须是异步生成器: 前端靠它边跑边推, 不能先物化成 list"""
        import inspect

        from app.learn.l3_single_agent.l3_08_async_streaming import stream_react

        assert inspect.isasyncgen(stream_react("支付网关"))

    @pytest.mark.asyncio
    async def test_filters_non_whitelisted_events(self, monkeypatch):
        """
        on_chain_start / on_chain_end 是图内部结构, 不该推给前端。
        L0 真流式同理: 答案节点白名单过滤。
        """
        from app.learn.l3_single_agent import l3_08_async_streaming as mod

        class _StubGraph:
            async def astream_events(self, input, version="v2"):
                yield {"event": "on_chain_start", "name": "think", "data": "x"}
                yield {"event": "on_chat_model_stream", "name": "llm", "data": "支"}
                yield {"event": "on_tool_start", "name": "search_kb", "data": "y"}
                yield {"event": "on_chain_end", "name": "think", "data": "z"}

        monkeypatch.setattr(mod, "build_react_graph", lambda *a, **k: _StubGraph())

        events = [e async for e in mod.stream_react("支付网关")]

        assert [e["event_type"] for e in events] == [
            "on_chat_model_stream",
            "on_tool_start",
        ]

    @pytest.mark.asyncio
    async def test_event_shape(self, monkeypatch):
        from app.learn.l3_single_agent import l3_08_async_streaming as mod

        class _StubGraph:
            async def astream_events(self, input, version="v2"):
                yield {"event": "on_chat_model_stream", "name": "llm", "data": "支付"}

        monkeypatch.setattr(mod, "build_react_graph", lambda *a, **k: _StubGraph())

        events = [e async for e in mod.stream_react("支付网关")]

        assert events == [{"event_type": "on_chat_model_stream", "name": "llm", "data": "支付"}]

    @pytest.mark.asyncio
    async def test_truncates_event_data(self, monkeypatch):
        """单条事件 data 截断到 200 字符 —— 否则整段 payload 会灌进 SSE"""
        from app.learn.l3_single_agent import l3_08_async_streaming as mod

        class _StubGraph:
            async def astream_events(self, input, version="v2"):
                yield {"event": "on_chat_model_stream", "name": "llm", "data": "A" * 5000}

        monkeypatch.setattr(mod, "build_react_graph", lambda *a, **k: _StubGraph())

        events = [e async for e in mod.stream_react("支付网关")]

        assert len(events[0]["data"]) == 200
