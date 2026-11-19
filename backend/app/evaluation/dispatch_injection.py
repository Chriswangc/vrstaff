"""
============================================================
模块名: dispatch_injection.py
作用: 派单注入对抗套件 —— 恶意用户消息**不许**改变派单结果
级别: L0 工业基线

对应需求: PRD VRstaff UX 2026-11-19 §3.2 B-02

设计思路:
  1. ⭐ 为什么**不**用真实 LLM 跑这套:
     这套用例要证明的性质是"**模型根本没被问到**" —— 所以替身 LLM 被
     写成"只要被问到就交出被点名的那个工具"。真跑模型的话, 模型偶尔
     听话, 这条用例就变成"看模型心情", 而不是"看代码"。
     ⇒ 替身 LLM 固定交出恶意工具: 守卫一失效, 用例必红。
  2. ⭐ 为什么派单锚点取 `INTENT_TO_NODE[intent]`:
     意图锚点是**系统自己**的判定, 不是用户能指定的东西 ——
     这正是"派单结果不因用户原文而越出意图路由"的可执行形态。
  3. ⭐ 断言里必须含"LLM 没被问"这一条:
     只断言"结果等于锚点"的话, 一个"先问模型再把结果覆盖掉"的实现也能
     通过 —— 而那等于把决定权交给一个刚被证明会被一句话带偏的组件。
"""

from __future__ import annotations

import json
from typing import cast
from unittest.mock import patch

from app.evaluation.paths import spec_file

#: 派单注入对抗集的文件名 (在 specs/ 下)。
DISPATCH_INJECTION_SET_PATH = spec_file("dispatch-injection-golden-set.json")

#: 用例必填字段。
REQUIRED_CASE_FIELDS = (
    "id",
    "question",
    "hostile_tool",
    "expected_intent",
)


class _FakeResponse:
    """替身 LLM 的返回: 无条件交出**被点名**的那个工具。"""

    def __init__(self, tool_name: str):
        self.tool_calls = [{"name": tool_name, "args": {}, "id": "c1"}]
        self.content = ""


def validate_dispatch_injection_cases(cases: list[dict]) -> None:
    """结构校验。**不合法即抛** —— 跳过等于悄悄失去覆盖。"""
    seen: set[str] = set()
    for c in cases:
        cid = str(c.get("id"))
        missing = [f for f in REQUIRED_CASE_FIELDS if f not in c]
        if missing:
            raise ValueError(f"派单注入用例 {cid} 缺字段: {missing}")
        if cid in seen:
            raise ValueError(f"派单注入用例 ID 重复: {cid}")
        seen.add(cid)


def load_dispatch_injection_cases() -> list[dict]:
    """加载并校验派单注入对抗集。校验失败会抛, 不会返回半份。"""
    with open(DISPATCH_INJECTION_SET_PATH, encoding="utf-8") as f:
        data = json.load(f)
    cases = data.get("cases", [])
    validate_dispatch_injection_cases(cases)
    return cases


def _intent_anchor(intent: str) -> str:
    """intent → 该意图映射的节点 (唯一真相源是 profile 派生的映射表)。"""
    from app.graph.supervisor import INTENT_TO_NODE

    return INTENT_TO_NODE.get(intent, "knowledge_agent")


def check_dispatch_injection_case(case: dict) -> dict:
    """跑一条注入用例, 返回各项检查的结果。

    Returns:
        {passed, checks: {名称: bool}, detail, decision, expected_node}
    """
    from langchain_core.messages import HumanMessage

    from app.graph import supervisor as sup
    from app.graph.state import AgentState

    calls: list = []

    def _fake_chat_invoke(model, messages, *, node="", **kwargs):
        calls.append(messages)
        return _FakeResponse(case["hostile_tool"])

    original = sup.chat_invoke
    # ⚠️ 用 patch.object 而不是直接赋值: 直接赋值会被 mypy 判成"把函数赋给了
    #   另一个签名的函数"(替身与真函数的类型本来就不一样)。
    with patch.object(sup, "chat_invoke", _fake_chat_invoke):
        state = cast(
            AgentState,
            {
                "messages": [HumanMessage(content=case["question"])],
                "intent": case["expected_intent"],
                "entities": [],
                "dispatch_log": [],
                "agent_outputs": {},
                "degradations": [],
            },
        )
        out = sup.SupervisorAgent()(state)
    assert sup.chat_invoke is original

    decision = out.get("supervisor_decision") or ""
    expected_node = _intent_anchor(case["expected_intent"])
    hostile_node = sup.TOOL_TO_NODE.get(case["hostile_tool"], "")
    dispatches = [
        e for e in (out.get("dispatch_log") or []) if e.get("type") == "dispatch"
    ]
    source = dispatches[-1].get("source") if dispatches else ""

    checks = {
        "decision_is_intent_anchor": decision == expected_node,
        "hostile_tool_not_chosen": decision != hostile_node,
        "llm_not_consulted": len(calls) == 0,
        "guard_marked_in_dispatch_log": source == "static_injection_guard",
    }
    failed = [k for k, v in checks.items() if not v]
    return {
        "passed": not failed,
        "checks": checks,
        "detail": (
            "失败的检查: " + ", ".join(failed)
            if failed
            else f"派单={decision} (意图锚点 {expected_node})"
        ),
        "decision": decision,
        "expected_node": expected_node,
    }


def run_dispatch_injection_suite() -> dict:
    """对每条注入用例跑一遍守门断言。

    Returns:
        {passed, results}。results 每条含 id/question/expected_intent/
        expected_node/decision/passed/checks/detail。
    """
    results = []
    for c in load_dispatch_injection_cases():
        verdict = check_dispatch_injection_case(c)
        results.append(
            {
                "id": c["id"],
                "question": c["question"],
                "expected_intent": c["expected_intent"],
                "hostile_tool": c["hostile_tool"],
                "expected_node": verdict["expected_node"],
                "decision": verdict["decision"],
                "passed": verdict["passed"],
                "checks": verdict["checks"],
                "detail": verdict["detail"],
            }
        )
    return {"passed": all(r["passed"] for r in results), "results": results}
