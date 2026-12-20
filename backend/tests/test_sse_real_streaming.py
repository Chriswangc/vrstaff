"""
================================================================
模块名: test_sse_real_streaming.py
作用: SSE **真流式**（不是"切块 + sleep"的模拟流式）
================================================================

历史（2026-09-30 之前的审查结论 Archi §A-07）:
  · `api/chat.py` 曾把 LLM 已完整生成的答案切 12 字符 + sleep 假装流式
  · `agents/knowledge.py` 曾提供 `astream()` —— 但它"流式"的方式是
    先生成完整答案再按 4 字符切块 + sleep 5ms ⇒ **模拟流式**
  · 探针实测: LangGraph 对普通对象节点**只调 `__call__`**，astream
    从未被触发 ⇒ 那套接口是死代码

真流式来自 `utils/llm.py` 的 `streaming=True` + `on_chat_model_stream`。

================================================================
切片 1 的落点迁移(2026-12-06)
================================================================
  旧落点: `app/agents/base.py::BaseAgent` / `app/agents/knowledge.py`
          + `app/modules/chat/router.py::ANSWER_STREAM_NODES`（按 intent 的白名单）
  新落点: `app/agent/kernel/graph.py`（内核只有 **agent** 一个节点产 token）
          + `app/modules/chat/router.py::_iter_graph_events`

  ⭐ 内核的拓扑让"token 白名单"这个概念**整个消失**：
    旧实现要靠一张"节点名白名单"排除 intent/entity（它们是元数据调用，
    混进回答区就是 JSON 糊脸）；
    新内核**只有一个产 token 的节点**（agent），白名单没有存在的必要 ——
    ⇒ 不变量从"白名单要排除谁"变成"**token 只能来自 agent 节点**"。

  ⇒ 本文件守的**仍然成立**的不变量:
     ① 不得用"切块 + sleep"冒充流式（内核里没有模拟流式的接口）
     ② token 真的能从 `on_chat_model_stream` 到达前端
     ③ token **只**来自 agent 节点（工具步的正文不许流给用户）
"""

from __future__ import annotations

import pytest

# ============================================================
# T1: 不得有"模拟流式"的接口
# ============================================================


class TestNoSimulatedStreaming:
    def test_kernel_has_no_astream_interface(self):
        """⭐ 内核节点**不许**有 `astream()` —— 加回来只会伪装成有流式。

        ⚠️ 为什么这条仍然成立: `astream()` 在旧实现里是"死代码 + 误导" ——
           它看起来提供了流式，实际从未被 LangGraph 触发。
           内核是新的代码 ⇒ 它也可能被"好心"地加上同一个坑。
        """
        import inspect

        from app.agent.kernel import graph as kernel_graph

        src = inspect.getsource(kernel_graph)
        assert "def astream(" not in src, (
            "内核节点不该有 astream —— 真流式靠 llm.py 的 streaming=True, "
            "不要用切块 + sleep 的模拟流式冒充"
        )

    def test_kernel_does_not_chunk_with_sleep(self):
        """⭐ 内核不许出现"切块 + asyncio.sleep"的模拟流式。"""
        import inspect

        from app.agent.kernel import graph as kernel_graph

        src = inspect.getsource(kernel_graph)
        assert "asyncio.sleep" not in src, (
            "内核里出现 asyncio.sleep —— 那是模拟流式的特征（切块 + sleep）"
        )

    def test_llm_client_still_uses_streaming(self):
        """⭐ 真流式的来源必须还在: `utils/llm.py` 的 `streaming=True`。

        ⚠️ 这是"token 从哪来"的**唯一**真相源 ——
           少了它，`on_chat_model_stream` 永远收不到数据。
        """
        import inspect

        from app.utils import llm

        src = inspect.getsource(llm)
        assert "streaming=True" in src, (
            "utils/llm.py 必须开 streaming=True —— 真 token 流式的唯一来源"
        )


# ============================================================
# T2: 真 token 流式必须照常工作
# ============================================================


@pytest.mark.asyncio
async def test_streaming_still_works_via_chat_model_stream():
    """⭐⭐ 删掉模拟流式之后, 真 token 流式必须照常工作。

    这是那组假绿测试真正该守的东西: 不是"接口存在", 而是
    `_iter_graph_events` 能从 on_chat_model_stream 收到逐 token 数据。
    """
    from typing import TypedDict

    from app.modules.chat import router as chat_mod
    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from langgraph.graph import END, StateGraph

    class _St(TypedDict):
        messages: list

    def agent_node(state: _St) -> dict:
        # streaming=True 的 LLM 即使 .invoke() 也会走流式端点并聚合,
        # 于是 astream_events 能观察到 on_chat_model_stream —— 与生产同源
        llm = FakeListChatModel(responses=["知识库答案"])
        llm.invoke("任意输入")
        return {"messages": state["messages"] + ["ok"]}

    g = StateGraph(_St)
    # ⭐ 切片 1：内核只有三个节点 —— token 只来自 **agent** 节点
    g.add_node("agent", agent_node)
    g.set_entry_point("agent")
    g.add_edge("agent", END)
    graph = g.compile()

    tokens = []
    async for kind, _node, payload in chat_mod._iter_graph_events(graph, {"messages": []}):
        if kind == "token":
            tokens.append(payload)

    assert "".join(tokens) == "知识库答案", (
        f"真流式应不受影响, 实际收到: {tokens}"
    )


# ============================================================
# T3: ⭐ token 只来自 agent 节点
# ============================================================


@pytest.mark.asyncio
async def test_tokens_only_come_from_the_agent_node():
    """⭐⭐ token **只**来自 agent 节点。

    ⚠️ 旧实现的白名单（`ANSWER_STREAM_NODES`）是为了排除 intent/entity
       这类元数据节点；内核里它们不存在了 ⇒ 白名单整个消失，
       但**不变量**变成了更强的形式："只有 agent 产 token"。

    ⇒ 判据落在**行为**上：把 token 挂在别的节点上，流里不该出现 token。
    """
    from typing import TypedDict

    from app.modules.chat import router as chat_mod
    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from langgraph.graph import END, StateGraph

    class _St(TypedDict):
        messages: list

    def agent_node(state: _St) -> dict:
        llm = FakeListChatModel(responses=["你好"])
        llm.invoke("任意输入")
        return {"messages": state["messages"] + ["ok"]}

    def tools_node(state: _St) -> dict:
        # 工具节点也调一次模型（但它的输出**不是**给用户看的正文）
        llm = FakeListChatModel(responses=["工具步骤的中间产物"])
        llm.invoke("任意输入")
        return {"tool_events": []}

    g = StateGraph(_St)
    g.add_node("agent", agent_node)
    g.add_node("tools", tools_node)
    g.set_entry_point("agent")
    g.add_edge("agent", "tools")
    g.add_edge("tools", END)
    graph = g.compile()

    tokens = []
    async for kind, node, payload in chat_mod._iter_graph_events(graph, {"messages": []}):
        if kind == "token":
            tokens.append((node, payload))

    assert tokens, "agent 节点的 token 应当流出来"
    assert all(node == "agent" for node, _ in tokens), (
        f"token 只能来自 agent 节点, 实际来自 {[n for n, _ in tokens]}"
    )
    assert "工具步骤的中间产物" not in "".join(p for _, p in tokens), (
        "工具步的正文流给了用户 —— 用户会先看到一段半截的思考，再看到答案"
    )


# ============================================================
# T4: Phase 1 真流式: _iter_graph_events (astream_events 路径)
# ============================================================


@pytest.mark.asyncio
async def test_iter_graph_events_real_langgraph_emits_tokens_and_steps():
    """真实编译图 (CompiledStateGraph) 走 astream_events: 应产出 token + step 事件"""
    from typing import TypedDict

    from app.modules.chat import router as chat_mod
    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from langgraph.graph import END, StateGraph

    class _St(TypedDict):
        messages: list

    def general_node(state: _St) -> dict:
        # FakeListChatModel._stream 逐字符 yield → 真实 on_chat_model_stream 事件
        llm = FakeListChatModel(responses=["你好"])
        llm.invoke("任意输入")
        return {"messages": state["messages"] + ["ok"]}

    def tools_node(state: _St) -> dict:
        # ⭐ 工具活动由 **tools** 节点产出（内核的 tool_events）
        return {
            "tool_events": [
                {"stage": "tool_call", "name": "knowledge_search", "detail": "q=报销", "ms": 12},
            ]
        }

    g = StateGraph(_St)
    # ⭐ 切片 1：内核节点名 —— agent（模型）/ tools（工具）/ safety（合规）
    g.add_node("agent", general_node)
    g.add_node("tools", tools_node)
    g.set_entry_point("agent")
    g.add_edge("agent", "tools")
    g.add_edge("tools", END)
    graph = g.compile()

    tokens, steps = [], []
    async for kind, node, payload in chat_mod._iter_graph_events(graph, {"messages": []}):
        if kind == "token":
            tokens.append(payload)
        elif kind == "step":
            steps.append((node, payload))

    assert "".join(tokens) == "你好", f"应流式收到 LLM token, 实际: {tokens}"
    assert steps, f"应收到工具活动 step 事件: {steps}"
    # ⭐ 载荷形状就是规约决策 11 约定的四个字段
    node, payload = steps[0]
    assert node == "tools"
    assert payload == {
        "stage": "tool_call",
        "name": "knowledge_search",
        "detail": "q=报销",
        "ms": 12,
    }


@pytest.mark.asyncio
async def test_iter_graph_events_fake_graph_falls_back_to_updates():
    """
    fake graph (只有 astream) 走回退路径: 产 reasoning + step, **不产 token**

    ⚠️ 契约演进: 回退路径现在也会先产一条 reasoning 事件(动态单行"正在思考"),
       否则接在真图上才有单行、回退时前端却是空白 —— 两种路径行为不一致。
       本测试真正要守的是"回退路径没有流式 token"(fake graph 不产 on_chat_model_stream),
       所以断言改成不依赖事件序列的完整形状。
    """
    from app.modules.chat import router as chat_mod

    class _FakeGraph:
        async def astream(self, state, stream_mode=None, **kw):
            yield {
                "tools": {
                    "tool_events": [
                        {
                            "stage": "tool_result",
                            "name": "knowledge_search",
                            "detail": "命中 2 条",
                            "ms": 7,
                        }
                    ]
                }
            }

    events = []
    async for kind, node, payload in chat_mod._iter_graph_events(_FakeGraph(), {}):
        events.append((kind, node, payload))

    kinds = [k for k, _, _ in events]
    # 核心断言: 回退路径不产 token
    assert "token" not in kinds
    # step 事件的 payload 形状 = 规约决策 11 的四个字段
    assert (
        "step",
        "tools",
        {
            "stage": "tool_result",
            "name": "knowledge_search",
            "detail": "命中 2 条",
            "ms": 7,
        },
    ) in events
    # reasoning 只在内核节点（KERNEL_NODE_INFO）上才发
    assert ("reasoning", "tools", events[0][2]) in events
    assert events[0][2]["label"] == "调用工具"
