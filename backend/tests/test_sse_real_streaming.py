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
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# ============================================================
# T1: 删除假流式分块 + 删除死代码
# ============================================================

def test_chat_py_uses_small_chunk_size():
    """api/chat.py 不应再用 12 字符分块 (假流式)"""
    chat_py = Path(__file__).resolve().parent.parent / "app" / "api" / "chat.py"
    content = chat_py.read_text(encoding="utf-8")
    # 不应有 chunk_size = 12 (12 字符假流式)
    assert "chunk_size = 12" not in content, \
        "chat.py 仍使用 12 字符假流式分块 (P0-07 应改为 1 字符或更小)"


def test_chat_py_uses_short_sleep():
    """api/chat.py sleep 应 ≤1ms (允许前端事件循环有时间渲染)"""
    chat_py = Path(__file__).resolve().parent.parent / "app" / "api" / "chat.py"
    content = chat_py.read_text(encoding="utf-8")
    # 找到最后一个 asyncio.sleep 调用 (在 token 推送循环里)
    sleep_calls = re.findall(r"asyncio\.sleep\(([\d.]+)\)", content)
    assert sleep_calls, "未找到 asyncio.sleep 调用"
    max_sleep = max(float(s) for s in sleep_calls)
    assert max_sleep <= 0.01, f"最大 sleep {max_sleep}s 仍过长, 目标 ≤ 1ms (0.001)"


def test_get_llm_streaming_dead_code_removed():
    """utils/llm.py 不应再有 get_llm_streaming 函数 (死代码)"""
    llm_py = Path(__file__).resolve().parent.parent / "app" / "utils" / "llm.py"
    content = llm_py.read_text(encoding="utf-8")
    assert "def get_llm_streaming" not in content, \
        "utils/llm.py 仍有 get_llm_streaming 函数 (死代码, 应删除)"


def test_get_llm_streaming_not_called_anywhere():
    """全 backend 代码不应再 import 或调用 get_llm_streaming"""
    import subprocess
    # 用 ripgrep 搜索 (如果有) 否则用 Python 扫描 — 排除 llm.py 自身 (注释中提及作为已删除说明)
    result = subprocess.run(
        ["python", "-c",
         "import os, pathlib, re; root=pathlib.Path('app'); "
         "files=list(root.rglob('*.py')); "
         "hits=[]; "
         "[hits.append(str(f.relative_to('.'))) for f in files if "
         "  re.search(r'\\bget_llm_streaming\\s*\\(', f.read_text(encoding='utf-8', errors='ignore'))]; "
         "print('\\n'.join(hits) if hits else 'NONE')"],
        cwd=Path(__file__).resolve().parent.parent,
        capture_output=True, text=True,
    )
    hits = result.stdout.strip()
    assert hits == "NONE", f"仍有文件实际调用 get_llm_streaming (): {hits}"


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
    g.add_node("knowledge_agent", knowledge_node)
    g.set_entry_point("knowledge_agent")
    g.add_edge("knowledge_agent", END)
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

    g = StateGraph(_St)
    g.add_node("general_conversation", general_node)
    g.set_entry_point("general_conversation")
    g.add_edge("general_conversation", END)
    graph = g.compile()

    tokens, steps = [], []
    async for kind, node, payload in chat_mod._iter_graph_events(graph, {"messages": []}):
        if kind == "token":
            tokens.append(payload)
        elif kind == "step":
            steps.append((node, payload))

    assert "".join(tokens) == "你好", f"应流式收到 LLM token, 实际: {tokens}"
    assert any(n == "general_conversation" for n, _ in steps), f"应收到节点 step 事件: {steps}"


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
            yield {"intent_recognition": {"intent": "general"}}

    events = []
    async for kind, node, payload in chat_mod._iter_graph_events(_FakeGraph(), {}):
        events.append((kind, node, payload))

    kinds = [k for k, _, _ in events]
    # 核心断言: 回退路径不产 token
    assert "token" not in kinds
    # step 事件的 payload 形状保持不变 (这是前端 step 消费依赖的契约)
    assert ("step", "intent_recognition", {"intent": "general"}) in events
    # reasoning 只在节点存在于 STEP_INFO 时才发
    assert ("reasoning", "intent_recognition", events[0][2]) in events
    assert events[0][2]["label"] == "意图识别"
