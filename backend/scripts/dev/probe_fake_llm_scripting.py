"""
probe_fake_llm_scripting.py
================================================================
脚本名: scripts/dev/probe_fake_llm_scripting.py
作用: **核实**假 LLM 能不能表达切片 1 需要的剧本形态 ——
      「一次 knowledge_search → 收尾作答」（同工具被调过 ⇒ 第二轮回纯文本）。

为什么要有这个探针（切片 0 · 步骤 0.10）:
  切片 1 的离线 E2E 档全靠假 LLM 驱动。如果假 LLM 表达不了这个形态，
  那么切片 1 的验收要么跑不了、要么得先改测试基础设施 ——
  **这属于切片 0 必须先查清的事实**，不能等到切片 1 才发现。

怎么用:
  cd backend && python scripts/dev/probe_fake_llm_scripting.py

判定口径（**先定后测**，避免"看着像通过"）:
  ✅ 形态可表达 = 三条同时成立:
     1. 第一轮（tools 含 knowledge_search）→ 返回 knowledge_search 的 tool_call
     2. 第二轮（历史里已有该 tool_call）→ **不再**返回 tool_call
     3. 第二轮返回的正文**非空**（有内容可断言，不只是状态码 200）
  ❌ 形态不可表达 = 任一条不成立。

⚠️ 本探针**只读**：不启动服务、不改任何产品文件。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts.dev.fake_llm_server import (  # noqa: E402
    DEFAULT_SCRIPTS,
    ScriptedToolCall,
    _derive_reply,
    _script_or_none,
)


def _tools_block(names: list[str]) -> list[dict[str, Any]]:
    """构造 OpenAI 兼容的 tools 载荷（只要 function.name 被假 LLM 读到即可）。"""
    return [
        {
            "type": "function",
            "function": {"name": n, "description": n, "parameters": {"type": "object"}},
        }
        for n in names
    ]


def _user_msg(text: str) -> dict[str, Any]:
    return {"role": "user", "content": text}


def _assistant_tool_call_msg(call_id: str, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """构造"上一轮 assistant 发出了 tool_call"的消息（= 工具调用的历史证据）。"""
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
        ],
    }


def _tool_result_msg(call_id: str, content: str) -> dict[str, Any]:
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def _probe_knowledge_search_then_finish() -> dict[str, Any]:
    """核心形态：一次 knowledge_search → 收尾作答。"""
    scripts = [
        ScriptedToolCall(tool_name="knowledge_search", args={"query": "报销流程"}),
    ]
    tools = _tools_block(["knowledge_search", "document_read", "graph_query"])

    # ---- 第一轮 ----
    body1 = {
        "messages": [_user_msg("报销流程是什么？")],
        "tools": tools,
    }
    s1 = _script_or_none(body1, scripts)
    r1: dict[str, Any] = {
        "round": 1,
        "tool_call_returned": s1.tool_name if s1 else None,
        "passed": s1 is not None and s1.tool_name == "knowledge_search",
    }

    # ---- 第二轮：历史里已有该 tool_call + 结果 ----
    body2 = {
        "messages": [
            _user_msg("报销流程是什么？"),
            _assistant_tool_call_msg("call_1", "knowledge_search", {"query": "报销流程"}),
            _tool_result_msg("call_1", "报销流程：提交至财务系统，15 分钟内响应。"),
            _user_msg("报销流程是什么？"),
        ],
        "tools": tools,
    }
    s2 = _script_or_none(body2, scripts)
    text2 = _derive_reply(body2)
    r2 = {
        "round": 2,
        "tool_call_returned": s2.tool_name if s2 else None,
        "final_text_nonempty": bool(text2.strip()),
        "final_text": text2[:120],
        "passed": s2 is None and bool(text2.strip()),
    }

    return {
        "case": "knowledge_search_then_finish",
        "rounds": [r1, r2],
        #: 顶层聚合口径：两轮**都**过才算这个形态可表达
        "passed": r1["passed"] and r2["passed"],
    }


def _probe_two_tools_in_sequence() -> dict[str, Any]:
    """进阶形态：knowledge_search → graph_query（需要 advance_when_called=True）。"""
    scripts = [
        ScriptedToolCall(
            tool_name="knowledge_search",
            args={"query": "支付网关"},
            advance_when_called=True,
        ),
        ScriptedToolCall(tool_name="graph_query", args={"cypher": "MATCH (n) RETURN n LIMIT 3"}),
    ]
    tools = _tools_block(["knowledge_search", "graph_query"])
    body = {
        "messages": [
            _user_msg("支付网关有哪些核心功能？"),
            _assistant_tool_call_msg("call_1", "knowledge_search", {"query": "支付网关"}),
            _tool_result_msg("call_1", "若干片段"),
        ],
        "tools": tools,
    }
    s = _script_or_none(body, scripts)
    return {
        "case": "two_tools_in_sequence",
        "tool_call_returned": s.tool_name if s else None,
        "passed": s is not None and s.tool_name == "graph_query",
    }


def _probe_default_scripts_have_no_kernel_tool() -> dict[str, Any]:
    """默认剧本里**没有**切片 1 的新工具名 ⇒ 切片 1 必须补剧本，否则会静默回落纯文本。

    ⚠️ 这一条不是"失败"，是"切片 1 的待办证据"——
      假 LLM 匹配不到就回纯文本，症状是"派单没发生"，与产品缺陷难以区分。
    """
    tool_names = {s.tool_name for s in DEFAULT_SCRIPTS}
    kernel_tools = {"knowledge_search", "document_read", "graph_query", "ask_user", "transfer_to_human"}
    missing = sorted(kernel_tools - tool_names)
    return {
        "case": "default_scripts_cover_kernel_tools",
        "default_tool_names": sorted(tool_names),
        "missing_for_slice1": missing,
        "passed": not missing,  # 现在必然 False —— 这是**待办清单**，不是回归
        "expectation": "切片 1 开始前必须把 missing 补进 DEFAULT_SCRIPTS",
    }


def main() -> int:
    cases = [
        _probe_knowledge_search_then_finish(),
        _probe_two_tools_in_sequence(),
        _probe_default_scripts_have_no_kernel_tool(),
    ]
    for c in cases:
        print(f"--- {c['case']} ---")
        for k, v in c.items():
            if k == "case":
                continue
            print(f"  {k}: {v}")
        print()

    core = [c for c in cases if c["case"] in ("knowledge_search_then_finish", "two_tools_in_sequence")]
    core_ok = all(c["passed"] for c in core)
    todo = [c for c in cases if c["case"] == "default_scripts_cover_kernel_tools"][0]

    print("=" * 60)
    print(f"核心形态可表达: {'YES' if core_ok else 'NO'}")
    print(f"切片 1 剧本待补: {todo['missing_for_slice1']}")
    return 0 if core_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
