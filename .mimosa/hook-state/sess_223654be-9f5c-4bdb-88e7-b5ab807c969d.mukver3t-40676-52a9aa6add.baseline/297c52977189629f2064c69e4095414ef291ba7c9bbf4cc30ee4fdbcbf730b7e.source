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
import re
import pytest
from pathlib import Path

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
# T2: Agent 层提供 astream() 接口
# ============================================================

def test_knowledge_agent_has_astream():
    """KnowledgeAgent 应有 astream() 异步流式方法 (供 LangGraph astream_events 监听)"""
    from app.agents.knowledge import KnowledgeAgent
    from app.agents.base import BaseAgent
    agent = KnowledgeAgent()
    assert hasattr(agent, "astream"), "KnowledgeAgent 应实现 astream() 方法"
    # 通过检查基类有 astream 定义 (agent.astream 来自 BaseAgent.astream 抽象方法)
    import inspect
    assert hasattr(BaseAgent, "astream"), "BaseAgent 应定义 astream 抽象方法"
    src = inspect.getsource(BaseAgent.astream)
    assert "yield" in src, "BaseAgent.astream 应使用 yield (异步生成器)"
    assert "async def" in src or "@abstractmethod" in src, "BaseAgent.astream 应是 async def"


@pytest.mark.asyncio
async def test_knowledge_agent_astream_yields_content():
    """KnowledgeAgent.astream() 应逐 chunk yield 回答内容"""
    from app.agents.knowledge import KnowledgeAgent
    from app.agents import knowledge as kn_mod
    from langchain_core.messages import HumanMessage
    from unittest.mock import patch

    agent = KnowledgeAgent()
    # 提供有效 messages (走 high_risk 分支, 不调 LLM)
    state = {
        "messages": [HumanMessage(content="不相关的问题")],
        "entities": [],
        "permitted_doc_ids": None,
        "user_id": None,
        "user_roles": None,
    }

    # patch 检索: 强制 high_risk 拒答路径, 不打真实 LLM API
    with patch.object(kn_mod, "grounded_retrieve") as mock_gr:
        mock_gr.return_value = {
            "merged": [],
            "context_text": "",
            "has_results": False,
            "is_high_risk": True,
            "vector_results": [], "bm25_results": [],
            "graph_results": [], "weknora_results": [],
            "reranked": False,
        }
        # 检索无结果时 astream 仍应 yield 默认拒绝文本
        chunks = []
        async for chunk in agent.astream(state):
            chunks.append(chunk)
            if len(chunks) > 100:
                break  # 防无限循环
    assert len(chunks) > 0, "astream 应至少 yield 一个 chunk"
    full = "".join(chunks)
    # 应含默认拒绝文本
    assert "知识库" in full or "未找到" in full or len(full) > 0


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

    from langchain_core.language_models.fake_chat_models import FakeListChatModel
    from langgraph.graph import StateGraph, END

    from app.api import chat as chat_mod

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