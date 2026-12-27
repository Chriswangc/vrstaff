"""
================================================================
模块名: app/evaluation/trace.py
作用: 从内核终态里取「模型到底调了哪些工具、参数是什么、总线怎么判的」
级别: 评估层（质量闭环 M3-b）
对应 SPEC: specs/agent-quality-loop-spec.md §4.3 M3-b
================================================================

设计思路:
  1. ⭐ 为什么需要: 黄金集要断言「该调的工具有没有调 / 参数对不对」，而内核的
     `messages` 里只有模型发出的 tool_calls（名字 + 参数），总线结论在 `tool_events`
     里（`action_status`）。两处要按 **call_id** 对上 —— 按名字对会在同名工具连调
     两次时错位。
  2. ⭐ 取「本次运行」的全部工具调用: 评估线程是干净的（`eval_<用例>_<随机>`），
     线程里的所有消息都属于这一条用例 ⇒ 多轮用例（`turns`）也能覆盖整段会话。
  3. ⚠️ 内核工具名是 `mcp_<server>_<tool>`，账本工具名是 `<tool>` —— 评估侧统一用
     `pack_golden.raw_tool_name` 归一化，这里保留原名并附 `raw`。
  4. ⚠️ 子智能体的领域工具调用经账本可见；**内置工具**（knowledge_search 等）的
     调用发生在子智能体自己的线程里，这里看不到 —— 已知边界，写在 docstring 里。

运行方式:
    from app.evaluation.trace import turn_tool_calls
    calls = turn_tool_calls(final_state, pack)
================================================================
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.packs.models import Pack


def turn_tool_calls(state: Mapping[str, Any] | None, pack: Pack | None = None) -> list[dict]:
    """本次运行里模型的全部工具调用：`[{name, raw, args, call_id, action_status, result}]`。

    `action_status` 来自 `tool_events`（tools_node 写入；内置工具为空串）。
    """
    from app.evaluation.pack_golden import raw_tool_name

    messages = list((state or {}).get("messages") or [])
    status_by_call: dict[str, dict] = {}
    for event in (state or {}).get("tool_events") or []:
        if (
            isinstance(event, Mapping)
            and event.get("stage") == "tool_result"
            and event.get("call_id")
        ):
            status_by_call[str(event["call_id"])] = dict(event)
    out: list[dict] = []
    for msg in messages:
        for call in getattr(msg, "tool_calls", None) or []:
            if isinstance(call, Mapping):
                name = str(call.get("name") or "")
                args = dict(call.get("args") or {})
                call_id = str(call.get("id") or "")
            else:  # pragma: no cover - 防御：非 dict 形态的工具调用
                name = str(getattr(call, "name", "") or "")
                args = dict(getattr(call, "args", {}) or {})
                call_id = str(getattr(call, "id", "") or "")
            event = status_by_call.get(call_id, {})
            out.append(
                {
                    "name": name,
                    "raw": raw_tool_name(pack, name) if pack is not None else name,
                    "args": args,
                    "call_id": call_id,
                    "action_status": str(event.get("action_status") or ""),
                    "result": str(event.get("detail") or "")[:200],
                }
            )
    return out


def ledger_summary(rows: list[dict] | None, *, limit: int = 50) -> list[dict]:
    """账本行的评估视图（落盘用）：`[{tool_name, status, error}]`，错误截断。"""
    out: list[dict] = []
    for row in (rows or [])[:limit]:
        out.append(
            {
                "tool_name": str(row.get("tool_name") or ""),
                "status": str(row.get("status") or ""),
                "error": str(row.get("error") or "")[:200],
            }
        )
    return out
