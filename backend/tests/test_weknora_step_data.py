"""
================================================================
测试: chat.py SSE step event data 含 weknora_count 字段
（前端 ThinkingProcess 显示"外部知识库 N 条"）
================================================================
"""

import os
import sys
import json
import asyncio
import pytest
from unittest.mock import patch, MagicMock, AsyncMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _run_sse_events(messages_iter):
    """同步驱动 async generator，返回所有 SSE data 字符串"""
    results = []
    async def collect():
        async for chunk in messages_iter:
            results.append(chunk)
    asyncio.run(collect())
    return results


def test_chat_step_event_data_includes_weknora_count():
    """chat.py 在 retrieval_results 含 weknora_results 时，SSE step event data 应有 weknora_count"""
    from app.api import chat
    from langchain_core.messages import HumanMessage, AIMessage

    # Mock graph.astream 流式输出
    async def fake_astream(*args, **kwargs):
        yield {
            "intent_recognition": {"intent": "troubleshoot"},
            "troubleshooting": {
                "agent_outputs": {"troubleshoot": "回答"},
                "retrieval_results": {
                    "vector_results": [],
                    "bm25_results": [],
                    "weknora_results": [
                        {"source": "weknora", "content": "kb1 内容", "score": 0.9},
                        {"source": "weknora", "content": "kb2 内容", "score": 0.7},
                        {"source": "weknora", "content": "kb3 内容", "score": 0.5},
                    ],
                    "merged": [],
                    "has_results": True,
                    "context_text": "...",
                },
            },
            "safety_compliance": {"safety_checks": {"disclaimer_added": True}},
            "answer_fusion": {"agent_outputs": {"final": "回答内容"}},
        }

    with patch.object(chat, "_get_graph_for_stream") as mock_get_graph:
        mock_graph = MagicMock()
        mock_graph.astream = fake_astream
        mock_get_graph.return_value = mock_graph

        events = _run_sse_events(chat._stream_response("网关超时", "conv_test"))

    # 找到 step event
    step_events = [
        json.loads(e.replace("data: ", "").strip())
        for e in events if e.startswith("data: ") and '"step"' in e
    ]

    # 至少有一个 step event（troubleshooting 或 answer_fusion）
    assert len(step_events) >= 1

    # 找含 retrieval 的那个 step
    retrieval_step = next(
        (e for e in step_events if "result_count" in e.get("data", {})),
        None,
    )
    assert retrieval_step is not None, f"未找到 retrieval step event: {step_events}"
    assert retrieval_step["data"]["weknora_count"] == 3, \
        f"weknora_count 应为 3，实际: {retrieval_step['data']}"


def test_chat_step_event_data_zero_when_weknora_empty():
    """weknora_results 为空时 weknora_count=0（不报错）"""
    from app.api import chat

    async def fake_astream(*args, **kwargs):
        yield {
            "troubleshooting": {
                "retrieval_results": {
                    "vector_results": [],
                    "bm25_results": [],
                    "weknora_results": [],
                    "merged": [],
                    "has_results": False,
                },
            },
        }

    with patch.object(chat, "_get_graph_for_stream") as mock_get_graph:
        mock_graph = MagicMock()
        mock_graph.astream = fake_astream
        mock_get_graph.return_value = mock_graph

        events = _run_sse_events(chat._stream_response("测试", "conv_test"))

    step_events = [
        json.loads(e.replace("data: ", "").strip())
        for e in events if e.startswith("data: ") and '"step"' in e
    ]
    retrieval_step = next(
        (e for e in step_events if "result_count" in e.get("data", {})),
        None,
    )
    assert retrieval_step is not None
    assert retrieval_step["data"]["weknora_count"] == 0
