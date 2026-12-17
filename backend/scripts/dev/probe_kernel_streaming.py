#!/usr/bin/env python
"""核实 1.7 切换要用到的 LangGraph 流式接口（**只读探针**，不启动服务）。

为什么要有这个探针
------------------
1.7 要把 SSE 的 token 流切到内核上，而内核的 `agent` 节点会调模型**两次**：
第一次要工具（正文不是答案），第二次收尾作答（正文才是答案）。
⇒ "只把最后一次的正文流给用户"这件事**怎么判**，决定了 1.7 的实现方式。

三个候选口径（探针逐个验证）：
  A. `astream(stream_mode="messages")` 的 `(chunk, metadata)` 里
     `metadata["langgraph_node"]` 能不能区分节点；
  B. 工具步的 chunk 能不能被识别（`chunk.tool_call_chunks` 非空 / `chunk.additional_kwargs`）；
  C. `stream_mode="updates"` 能不能拿到节点的**完整**返回值（state 更新）——
     这是 `step` 事件（工具时间线）与 `sources`（引用溯源）的数据来源。

用法：
    python backend/scripts/dev/probe_kernel_streaming.py
退出码：0 = 三个口径都验证通过。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND_ROOT))

from langchain_core.messages import AIMessage  # noqa: E402


class _FakeLLM:
    """按剧本返回的假模型（支持 bind_tools / invoke）。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        self.calls += 1
        return self.responses.pop(0)


def _tool_call_step() -> AIMessage:
    return AIMessage(
        content="",
        id="m1",
        tool_calls=[{
            "name": "knowledge_search",
            "args": {"query": "支付网关"},
            "id": "call-1",
            "type": "tool_call",
        }],
    )


def _patch_retrieval():
    """把检索换成假结果（不碰 Milvus）。"""
    import app.agent.kernel.knowledge as knowledge

    def _fake_search(question, *, permitted_doc_ids, top_k=5, max_chars=500):
        return knowledge.SearchResult(
            entries=[
                knowledge.SearchEntry(
                    index=1,
                    source_id="pkg_it_support_doc_abcdef12_chunk_0",
                    title="支付网关",
                    content="核心功能：下单、支付回调、对账。",
                    doc_id="pkg_it_support_doc_abcdef12",
                )
            ],
            total_candidates=1,
        )

    knowledge.search_documents = _fake_search


async def main() -> int:
    import app.utils.llm as llm_mod
    from app.agent.kernel.graph import build_kernel_graph
    from app.agent.kernel.state import create_kernel_state

    _patch_retrieval()

    fake = _FakeLLM([
        _tool_call_step(),
        AIMessage(content="核心功能：下单、支付回调、对账。[1]", id="m2"),
    ])
    llm_mod.get_llm = lambda *a, **k: fake  # type: ignore[assignment]

    graph = build_kernel_graph()
    state = create_kernel_state("支付网关有哪些核心功能？", conversation_id="probe-1")

    problems: list[str] = []

    # ---- 口径 A/B：messages 流 ----
    node_names: set[str] = set()
    tool_step_chunks = 0
    answer_step_chunks = 0
    tool_step_via_tool_calls = 0
    async for chunk, metadata in graph.astream(state, stream_mode="messages"):
        node = metadata.get("langgraph_node")
        if node:
            node_names.add(node)
        # 两个判据都要看：
        #   · tool_call_chunks —— 真实流式模型下工具步的增量标记
        #   · tool_calls       —— 整条消息形态（假模型 / 非流式后端）
        has_tool_call = bool(getattr(chunk, "tool_call_chunks", None))
        has_tool_calls = bool(getattr(chunk, "tool_calls", None))
        if has_tool_call:
            tool_step_chunks += 1
        if has_tool_calls:
            tool_step_via_tool_calls += 1
        elif node == "agent":
            answer_step_chunks += 1

    print(f"[A] messages 流里出现的节点: {sorted(node_names)}")
    print(f"[B] 带 tool_call_chunks 的 chunk 数: {tool_step_chunks}；"
          f"带 tool_calls 的 chunk 数: {tool_step_via_tool_calls}；"
          f"agent 节点的纯正文 chunk 数: {answer_step_chunks}")
    if "agent" not in node_names:
        problems.append("messages 流的 metadata 里没有 langgraph_node ⇒ 过滤不了节点")
    if tool_step_chunks == 0 and tool_step_via_tool_calls == 0:
        problems.append("识别不出工具步（两个判据都恒空）⇒ 工具步正文会漏给用户")

    # ---- 口径 C：updates 流 ----
    fake2 = _FakeLLM([
        _tool_call_step(),
        AIMessage(content="核心功能：下单、支付回调、对账。[1]", id="m2"),
    ])
    llm_mod.get_llm = lambda *a, **k: fake2  # type: ignore[assignment]

    graph2 = build_kernel_graph()
    updates: dict[str, dict] = {}
    async for update in graph2.astream(state, stream_mode="updates"):
        for node, payload in (update or {}).items():
            if isinstance(payload, dict):
                updates[node] = payload

    print(f"[C] updates 流拿到的节点: {sorted(updates)}")
    tools_payload = updates.get("tools") or {}
    events = tools_payload.get("tool_events") or []
    print(f"[C] tools 节点的 tool_events: {events}")
    if not events:
        problems.append("updates 流里拿不到 tool_events ⇒ step 事件没有数据来源")
    safety_payload = updates.get("safety") or {}
    if "safety_checks" not in safety_payload:
        problems.append("updates 流里拿不到 safety_checks ⇒ 合规结果观测不到")

    print()
    if problems:
        print("❌ 1.7 的三个口径有缺口：")
        for p in problems:
            print(f"   - {p}")
        return 1
    print("✅ 1.7 需要的三个流式口径都可用："
          "节点过滤 / 工具步识别 / 节点完整返回值")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
