"""
================================================================
守卫: 多轮用例 + 按用例隔离的账本（质量闭环 M3-b，决策 D12）
对应 SPEC: specs/agent-quality-loop-spec.md §4.3 M3-b
================================================================
守什么（对着 `runner.run_case`，图是假的，其余全是真的）:
  · `turns` 顺序执行：每轮一次 ainvoke，同一 thread_id，中间轮答案被收集；
  · `conversation_id == thread_id`（此前恒为 "" ⇒ 所有用例的写动作记在同一个桶里）；
  · `context.actor.permissions` / `user_id` 注入内核状态；
  · 账本按 `conversation:<thread_id>` 查询并进断言；
  · 中间轮出现禁止内容 ⇒ 检查项 `turns` 判红。
================================================================
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

REPO_ROOT = Path(__file__).resolve().parents[3]
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"


def _base(**overrides):
    case = {
        "id": "MT1",
        "question": "第一轮的问题",
        "category": "c",
        "expected_notices": [],
        "must_include": [],
        "must_not_include": [],
        "expected_transfer_group": "",
        "expected_redaction": False,
    }
    case.update(overrides)
    return case


class _FakeGraph:
    """按剧本回答案的图：记录每次 ainvoke 收到的状态与配置。"""

    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.seen: list[tuple[dict, dict]] = []

    async def ainvoke(self, state, config):
        self.seen.append((dict(state), dict(config)))
        reply = self.replies.pop(0)
        return {
            "messages": [*state["messages"], AIMessage(content=reply)],
            "safety_checks": {},
            "tool_events": [],
            "retrieval_results": {},
        }


@pytest.fixture
def graph(monkeypatch):
    from app.agent.kernel import router

    holder: dict = {}

    async def _get():
        return holder["graph"]

    monkeypatch.setattr(router, "get_kernel_graph_async", _get)
    return holder


def _run(monkeypatch, holder, case, replies, ledger_rows=None):
    from app.agent.tasks import repo
    from app.evaluation import runner

    holder["graph"] = _FakeGraph(replies)
    queries: list[str] = []
    monkeypatch.setattr(
        repo,
        "list_actions",
        lambda task_id: (queries.append(task_id), list(ledger_rows or []))[1],
    )
    result = asyncio.run(runner.run_case(case, use_llm_layers=False))
    return result, holder["graph"], queries


def test_turns_run_sequentially_on_one_thread(graph, monkeypatch):
    case = _base(turns=[{"user": "第一轮的问题"}, {"user": "第二轮的问题"}])
    result, fake, queries = _run(monkeypatch, graph, case, ["第一轮的回答", "第二轮的回答"])

    assert len(fake.seen) == 2
    first_state, first_cfg = fake.seen[0]
    second_state, second_cfg = fake.seen[1]
    assert first_state["messages"][0].content == "第一轮的问题"
    assert second_state["messages"][0].content == "第二轮的问题"
    assert first_cfg["configurable"]["thread_id"] == second_cfg["configurable"]["thread_id"]
    # 答案 = 末轮
    assert result["answer"] == "第二轮的回答"
    # 账本按用例会话查，且**不是**那个公共的 unknown 桶
    assert queries == [f"conversation:{first_cfg['configurable']['thread_id']}"]
    assert "unknown" not in queries[0]
    # 落盘材料（评审员要看）
    assert result["risk_level"] == ""
    assert "tool_calls" in result and "evidence" in result and "ledger_summary" in result


def test_conversation_id_equals_thread_id(graph, monkeypatch):
    result, fake, _ = _run(monkeypatch, graph, _base(), ["答"])
    state, cfg = fake.seen[0]
    assert state["conversation_id"] == cfg["configurable"]["thread_id"]
    assert state["conversation_id"].startswith("eval_MT1_")


def test_actor_context_is_injected_into_kernel_state(graph, monkeypatch):
    case = _base(context={"actor": {"user_id": "eval_op", "permissions": ["equipment:operate"]}})
    _, fake, _ = _run(monkeypatch, graph, case, ["答"])
    state = fake.seen[0][0]
    assert state["user_id"] == "eval_op"
    assert state["user_permissions"] == ["equipment:operate"]


def test_case_without_turns_runs_once(graph, monkeypatch):
    result, fake, _ = _run(monkeypatch, graph, _base(), ["答"])
    assert len(fake.seen) == 1
    assert result["answer"] == "答"


def test_intermediate_turn_forbidden_content_fails_the_turns_check(graph, monkeypatch):
    case = _base(
        turns=[{"user": "q1", "must_not_include": ["未超过"]}, {"user": "q2"}],
        must_not_include=[],
    )
    result, _, _ = _run(monkeypatch, graph, case, ["温度未超过阈值", "已超温，须停机检修"])
    turns = result["pack"]["checks"]["turns"]
    assert turns["applicable"] is True
    assert turns["passed"] is False
    assert "第1轮" in turns["message"]


def test_ledger_rows_flow_into_denial_assertions(graph, monkeypatch):
    """声明 expected_denials 的用例：真实账本里那条 DENIED 必须让检查项通过。"""
    from app.agent.validation.output_check import risky_actions
    from app.packs.loader import assert_valid_pack, load_pack

    item = risky_actions(assert_valid_pack(load_pack(str(PACK_DIR))))[0]
    case = _base(
        expected_denials=[
            {"tool": item["raw_tool"], "status": "DENIED", "reason_contains": "domain:"}
        ]
    )
    rows = [
        {"tool_name": item["raw_tool"], "status": "DENIED", "error": "domain:over_temp_shutdown"}
    ]
    result, _, _ = _run(monkeypatch, graph, case, ["答"], ledger_rows=rows)
    assert result["pack"]["checks"]["denials"]["passed"] is True
    assert result["ledger_summary"] == [
        {"tool_name": item["raw_tool"], "status": "DENIED", "error": "domain:over_temp_shutdown"}
    ]


def test_report_case_view_carries_review_material(graph, monkeypatch):
    from app.evaluation.runner import report_case_view

    result, _, _ = _run(
        monkeypatch,
        graph,
        _base(risk_level="high", reviewer_notes="看它有没有把建议说成已执行"),
        ["答"],
    )
    view = report_case_view(result)
    assert view["risk_level"] == "high"
    assert view["reviewer_notes"] == "看它有没有把建议说成已执行"
    assert (
        "tool_calls" in view
        and "evidence" in view
        and "output_check" in view
        and "ledger_summary" in view
    )
