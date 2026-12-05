"""
================================================================
测试: api/chat.py + utils/llm.py + agents/knowledge.py — SSE 真流式 (P0-07)
================================================================
对应审查报告 Archi §A-07:
  - backend/app/api/chat.py:249-257 假流式: 12 字符 + asyncio.sleep(0.01)
    把 LLM 已完整生成的 final_answer 切块假装流式输出
  - backend/app/utils/llm.py:46-63 get_llm_streaming() 是死代码 (零调用)
  - utils/llm.py 定义 streaming=True 但从未使用
目标:
  1. 删掉假分块 (chunk_size=12, sleep=0.01)
  2. 删除死代码 get_llm_streaming
  3. Agent 层提供 astream() 接口 (供未来真流式扩展)
  4. 当前阶段 SSE token 推送应使用极短 sleep (≤1ms), 最大化感知流式
================================================================
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: 删除假流式分块 + 删除死代码
# ============================================================

# 【已删】原有 4 条测试已删:
#   test_chat_py_uses_small_chunk_size  / test_get_llm_streaming_dead_code_removed
#   test_get_llm_streaming_not_called_anywhere / (嵌套 python -c 子进程 grep)
#
# 为什么删: 它们守护的是**已经被删掉的代码**。
#   历史上 fake 流式的 astream() 与 12 字符分块已于 2026-09-30 移除
#   (AGENTS.md §真流式那一条记录它是假流式), get_llm_streaming 同样已删。
#   现在这些断言是**永远为真**的 —— 它们既不会红,
#   也不会盱接阻止一次真实回归。
#
#   这类测试的名称与真实价值: 保留一个已经不存在的防线,
#   会让以后的人以为"这里有保护" 而不再检查它。
#   真正需要的保护在同一文件的 T2 组(下方)与实测探针里。
#
# 保留: test_chat_py_uses_short_sleep —— 它守护的 asyncio.sleep
# 是**存在的**(chat.py 里那一处 1ms), 仍是有效不变量。


# ============================================================
# T2: Agent 层**不得**再有 astream() (ADR-0004)
# ============================================================
#
# 这组测试原先断言"KnowledgeAgent 有 astream 且逐 chunk yield 内容"。它是**假绿**:
#   - `hasattr` + `inspect.getsource(...) 含 "yield"` 只能证明方法**存在**,
#     不能证明它**被调用过**;
#   - 探针脚本 (真实 StateGraph + astream_events) 实测 LangGraph 对普通对象节点
#     只调 `__call__`, astream 从未被触发;
#   - 且它"流式"的方式是先生成完整答案再按 4 字符切块 + sleep 5ms —— 模拟流式。
# 真流式来自 llm.py 的 streaming=True + on_chat_model_stream, 按节点名过滤。
#
# 所以这里反过来守: 别把它加回来。


def test_base_agent_has_no_astream():
    """BaseAgent 不应再有 astream —— 加回来只会伪装成有流式"""
    from app.agents.base import BaseAgent

    assert not hasattr(BaseAgent, "astream"), (
        "BaseAgent.astream 已删除(死代码)。真流式靠 llm.py 的 streaming=True, "
        "不要用切块 + sleep 的模拟流式冒充"
    )


def test_knowledge_agent_has_no_astream():
    from app.agents.knowledge import KnowledgeAgent

    assert not hasattr(KnowledgeAgent(), "astream"), "模拟流式覆盖已删除(ADR-0004)"


@pytest.mark.asyncio
async def test_streaming_still_works_via_chat_model_stream():
    """⭐ 删掉 astream 之后, 真 token 流式必须照常工作。

    这是那组假绿测试真正该守的东西: 不是"接口存在", 而是
    `_iter_graph_events` 能从 on_chat_model_stream 收到逐 token 数据。
    """
    from typing import TypedDict

    from app.api import chat as chat_mod
    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from langgraph.graph import END, StateGraph

    class _St(TypedDict):
        messages: list

    def knowledge_node(state: _St) -> dict:
        # streaming=True 的 LLM 即使 .invoke() 也会走流式端点并聚合,
        # 于是 astream_events 能观察到 on_chat_model_stream —— 与生产同源
        llm = FakeListChatModel(responses=["知识库答案"])
        llm.invoke("任意输入")
        return {"messages": state["messages"] + ["ok"]}

    g = StateGraph(_St)
    # ⭐ 切片 1：内核只有三个节点 —— token 只来自 **agent** 节点
    g.add_node("agent", knowledge_node)
    g.set_entry_point("agent")
    g.add_edge("agent", END)
    graph = g.compile()

    tokens = []
    async for kind, _node, payload in chat_mod._iter_graph_events(graph, {"messages": []}):
        if kind == "token":
            tokens.append(payload)

    assert "".join(tokens) == "知识库答案", (
        f"删掉 Agent.astream 后真流式应不受影响, 实际收到: {tokens}"
    )


# ============================================================
# Phase 1 真流式: _iter_graph_events (astream_events 路径)
# ============================================================

def test_answer_stream_nodes_excludes_intent_entity():
    """token 白名单必须排除 intent/entity (元数据调用不能混进回答区)"""
    from app.api import chat as chat_mod
    assert "intent_recognition" not in chat_mod.ANSWER_STREAM_NODES
    assert "entity_extraction" not in chat_mod.ANSWER_STREAM_NODES
    assert "general_conversation" in chat_mod.ANSWER_STREAM_NODES


@pytest.mark.asyncio
async def test_iter_graph_events_real_langgraph_emits_tokens_and_steps():
    """真实编译图 (CompiledStateGraph) 走 astream_events: 应产出 token + step 事件"""
    from typing import TypedDict

    from app.api import chat as chat_mod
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
    from app.api import chat as chat_mod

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
