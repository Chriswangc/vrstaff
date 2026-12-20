"""
================================================================
测试: chat.py 的 SSE step 事件载荷 = 规约决策 11 的四个字段
================================================================

⭐ 为什么重写（切片 1.7）

    原文件守的是「step 事件的 `data` 里带 `weknora_count`」
    —— 那是**旧检索节点**的载荷（内核的检索是「向量 + BM25」两路，
    WeKnora 那一路随旧检索链路一起下线）。

    切片 1 的 step 事件改成承载**工具活动**（规约决策 11）：

    | 字段 | 取值 |
    |---|---|
    | `stage` | `tool_call` / `tool_result` / `identity` / `notice` |
    | `name` | 工具名 / 岗位 id / 条款 id |
    | `detail` | 一行摘要 |
    | `ms` | 耗时毫秒 |

    ⇒ 旧节点字段（`weknora_count` / `intent` / `agent_outputs` …）
      **不再出现** —— 这不是「丢了个字段」，而是「那条链路整个换掉了」。
"""

import asyncio
import json
import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _run_sse_events(messages_iter):
    """同步驱动 async generator，返回所有 SSE data 字符串"""
    results = []

    async def collect():
        async for chunk in messages_iter:
            results.append(chunk)

    asyncio.run(collect())
    return results


def _kernel_shaped_events():
    """用**内核形状**的假图驱动整条流，返回解出来的事件字典。"""
    from app.modules.chat import router as chat
    from langchain_core.messages import AIMessage

    async def fake_astream(*args, **kwargs):
        yield {
            "tools": {
                "tool_events": [
                    {
                        "stage": "tool_call",
                        "name": "knowledge_search",
                        "detail": "q=网关超时",
                        "ms": 11,
                    },
                    {
                        "stage": "tool_result",
                        "name": "knowledge_search",
                        "detail": "命中 2 条",
                        "ms": 42,
                    },
                ],
                "retrieval_results": {
                    "entries": [
                        {
                            "index": 1,
                            "id": "doc1_chunk_0",
                            "title": "网关配置",
                            "content": "网关超时先看上游",
                            "score": 0.9,
                            "doc_id": "doc1",
                            "origin": "vector",
                        }
                    ],
                    "failed_paths": [],
                    "total_candidates": 1,
                },
            }
        }
        # ⭐ 合规层：最终答案在 **messages** 里（内核没有 agent_outputs）
        yield {
            "safety": {
                "messages": [AIMessage(content="网关超时先看上游 [1]")],
                "safety_checks": {"disclaimer_added": True},
            }
        }

    with patch.object(chat, "_get_graph_for_stream") as mock_get_graph:
        mock_graph = MagicMock()
        mock_graph.astream = fake_astream
        mock_get_graph.return_value = mock_graph

        raw = _run_sse_events(chat._stream_response("网关超时", "conv_test"))

    return [
        json.loads(e.replace("data: ", "").strip())
        for e in raw
        if e.startswith("data: ")
    ]


def test_step_event_payload_is_the_decision_11_shape():
    """⭐ step 事件的载荷就是 `{stage, name, detail, ms}`。"""
    events = _kernel_shaped_events()
    steps = [e for e in events if e.get("type") == "step"]
    assert steps, f"没有 step 事件, 实际: {sorted({e.get('type') for e in events})}"

    first = steps[0]
    assert first["stage"] == "tool_call"
    assert first["name"] == "knowledge_search"
    assert first["detail"] == "q=网关超时"
    assert first["ms"] == 11

    # 工具活动是**逐条**的（一次工具调用两条：发起 + 结果）
    assert [s["stage"] for s in steps] == ["tool_call", "tool_result"]
    assert steps[1]["ms"] == 42


def test_step_payload_has_no_legacy_node_fields():
    """⭐ 旧节点字段不再出现（意图与角色不再是概念）。"""
    events = _kernel_shaped_events()
    steps = [e for e in events if e.get("type") == "step"]
    assert steps
    forbidden = {"weknora_count", "intent", "agent_outputs", "judgement"}
    for step in steps:
        leaked = forbidden & set(step.keys())
        assert not leaked, f"step 载荷里还有旧节点字段: {sorted(leaked)}"
        # data 是**工具活动**本身，不是旧节点的整个输出
        assert set(step.get("data", {})) <= {"stage", "name", "detail", "ms"}


def test_sources_event_carries_the_kernel_retrieval_shape():
    """⭐ 内核检索结果的形状（`entries`）要能直接进来源面板。"""
    events = _kernel_shaped_events()
    sources = [e for e in events if e.get("type") == "sources"]
    assert sources, f"没有 sources 事件, 实际: {sorted({e.get('type') for e in events})}"
    src = sources[0]["sources"]
    assert src, "来源面板是空的"
    assert src[0]["title"] == "网关配置"
    assert src[0]["doc_id"] == "doc1"
