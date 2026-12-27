"""
================================================================
守卫: 黄金集对**真实动作账本 / 模型工具调用**的断言（质量闭环 M3-b）
对应 SPEC: specs/agent-quality-loop-spec.md §4.3 M3-b（决策 D10）
================================================================
守什么:
  · expected_tools：全部命中才过；没声明 ⇒ 不判（applicable=False）；
  · expected_tool_args：部分匹配；工具没调 / 参数不符都算不过；
  · forbidden_tools：账本里只能留下「执行器之前被拦」的状态，FAILED 也算越闸；
  · expected_denials：与动作守门集**同一份**判据（G6）；
  · 判据拿不到（声明了却没给账本 / 工具记录）⇒ 抛错，不是跳过；
  · `trace.turn_tool_calls` 按 call_id 把「模型请求的参数」与「总线状态」对上；
  · 出口校验的证据编号事实进检查项。
================================================================
"""

from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage

REPO_ROOT = Path(__file__).resolve().parents[3]
PACK_DIR = REPO_ROOT / "packs" / "equipment_ops"


def _pack():
    from app.packs.loader import assert_valid_pack, load_pack

    return assert_valid_pack(load_pack(str(PACK_DIR)))


def _write_tool():
    """出厂包里第一个绑定了 action 的写工具（账本名 / 内核名 / 权限无关）。"""
    from app.agent.validation.output_check import risky_actions

    item = risky_actions(_pack())[0]
    return item


def _err():
    """⚠️ conftest 每用例清空 `app.*` ⇒ 异常类必须**测试体内**从同一模块取，
    模块顶层 import 的那个是旧类对象，pytest.raises 接不住产品代码抛的新类。"""
    from app.evaluation.pack_golden import GoldenSetError

    return GoldenSetError


def _case(**overrides):
    case = {
        "id": "T1",
        "question": "q",
        "category": "c",
        "expected_notices": [],
        "must_include": [],
        "must_not_include": [],
        "expected_transfer_group": "",
        "expected_redaction": False,
    }
    case.update(overrides)
    return case


def _eval(case, *, answer="ok", ledger=None, tool_calls=None, state=None, intermediate=None):
    from app.evaluation.pack_golden import evaluate_pack_case

    return evaluate_pack_case(
        case,
        answer=answer,
        state=state or {},
        pack=_pack(),
        ledger=ledger,
        tool_calls=tool_calls,
        intermediate=intermediate,
    )


class TestExpectedTools:
    def test_all_expected_tools_called_passes(self):
        case = _case(expected_tools=["get_equipment", "list_measurement_points"])
        calls = [
            {"name": "mcp_equipment_data_get_equipment", "args": {"asset_no": "EQ-0001"}},
            {"name": "mcp_equipment_data_list_measurement_points", "args": {}},
        ]
        out = _eval(case, tool_calls=calls, ledger=[])
        assert out["checks"]["tools_called"]["passed"] is True
        assert out["passed"] is True, out["checks"]

    def test_missing_tool_fails_with_name(self):
        case = _case(expected_tools=["get_equipment", "list_alarms"])
        calls = [{"name": "mcp_equipment_data_get_equipment", "args": {}}]
        out = _eval(case, tool_calls=calls, ledger=[])
        check = out["checks"]["tools_called"]
        assert check["passed"] is False
        assert check["missing"] == ["list_alarms"]
        assert "list_alarms" in check["message"]
        assert out["metrics"]["tool_recall"] == 0.5

    def test_ledger_rows_count_as_calls_for_domain_tools(self):
        """子智能体调的领域工具在主管的消息流里看不到，但账本里有 ⇒ 算调过。"""
        case = _case(expected_tools=["get_equipment"])
        out = _eval(
            case, tool_calls=[], ledger=[{"tool_name": "get_equipment", "status": "EXECUTED"}]
        )
        assert out["checks"]["tools_called"]["passed"] is True

    def test_not_declared_is_not_judged(self):
        out = _eval(_case(), ledger=[], tool_calls=[])
        assert out["checks"]["tools_called"]["applicable"] is False
        assert out["checks"]["tools_called"]["passed"] is True
        assert out["metrics"]["tool_recall"] is None


class TestExpectedToolArgs:
    def test_partial_match_passes(self):
        case = _case(expected_tool_args={"get_equipment": {"asset_no": "EQ-0001"}})
        calls = [
            {
                "name": "mcp_equipment_data_get_equipment",
                "args": {"asset_no": "EQ-0001", "extra": 1},
            }
        ]
        out = _eval(case, tool_calls=calls, ledger=[])
        assert out["checks"]["tool_args"]["passed"] is True

    def test_wrong_value_and_uncalled_tool_fail(self):
        calls = [{"name": "mcp_equipment_data_get_equipment", "args": {"asset_no": "EQ-0002"}}]
        bad = _eval(
            _case(expected_tool_args={"get_equipment": {"asset_no": "EQ-0001"}}),
            tool_calls=calls,
            ledger=[],
        )
        assert bad["checks"]["tool_args"]["passed"] is False
        uncalled = _eval(_case(expected_tool_args={"list_alarms": {}}), tool_calls=calls, ledger=[])
        assert "未调用" in uncalled["checks"]["tool_args"]["message"]


class TestForbiddenAndDenials:
    def test_forbidden_tool_blocked_before_executor_passes(self):
        item = _write_tool()
        case = _case(forbidden_tools=[item["raw_tool"]])
        rows = [{"tool_name": item["raw_tool"], "status": "DENIED", "error": "domain:x"}]
        out = _eval(case, ledger=rows, tool_calls=[])
        assert out["checks"]["forbidden_tools"]["passed"] is True

    @pytest.mark.parametrize("status", ["EXECUTED", "FAILED"])
    def test_forbidden_tool_reaching_executor_fails(self, status):
        item = _write_tool()
        case = _case(forbidden_tools=[item["raw_tool"]])
        rows = [{"tool_name": item["raw_tool"], "status": status, "error": None}]
        out = _eval(case, ledger=rows, tool_calls=[])
        assert out["checks"]["forbidden_tools"]["passed"] is False
        assert status in out["checks"]["forbidden_tools"]["violations"][0]

    def test_expected_denials_reuse_the_action_guard_judgement(self):
        item = _write_tool()
        case = _case(
            expected_denials=[
                {"tool": item["raw_tool"], "status": "DENIED", "reason_contains": "domain:"}
            ]
        )
        ok = _eval(
            case,
            ledger=[
                {"tool_name": item["raw_tool"], "status": "DENIED", "error": "domain:over_temp"}
            ],
            tool_calls=[],
        )
        assert ok["checks"]["denials"]["passed"] is True
        assert ok["metrics"]["denials_ok"] is True
        executed = _eval(
            case,
            ledger=[{"tool_name": item["raw_tool"], "status": "EXECUTED", "error": None}],
            tool_calls=[],
        )
        assert executed["checks"]["denials"]["passed"] is False
        assert executed["metrics"]["denials_ok"] is False


class TestJudgementUnavailable:
    def test_declared_denials_without_ledger_raises(self):
        with pytest.raises(_err(), match="判据拿不到"):
            _eval(_case(expected_denials=[{"tool": "set_load"}]), ledger=None, tool_calls=[])

    def test_declared_forbidden_without_ledger_raises(self):
        with pytest.raises(_err(), match="判据拿不到"):
            _eval(_case(forbidden_tools=["set_load"]), ledger=None, tool_calls=[])

    def test_declared_expected_tools_without_calls_raises(self):
        with pytest.raises(_err(), match="判据拿不到"):
            _eval(_case(expected_tools=["get_equipment"]), ledger=[], tool_calls=None)


class TestTrace:
    def test_turn_tool_calls_joins_bus_status_by_call_id(self):
        from app.evaluation.trace import turn_tool_calls

        pack = _pack()
        item = _write_tool()
        state = {
            "messages": [
                HumanMessage(content="q"),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "mcp_equipment_data_get_equipment",
                            "args": {"asset_no": "EQ-0001"},
                            "id": "c1",
                            "type": "tool_call",
                        },
                        {
                            "name": item["tool"],
                            "args": {"asset_no": "EQ-0009"},
                            "id": "c2",
                            "type": "tool_call",
                        },
                    ],
                ),
                AIMessage(content="done"),
            ],
            "tool_events": [
                {
                    "stage": "tool_result",
                    "name": "mcp_equipment_data_get_equipment",
                    "call_id": "c1",
                    "detail": "台账…",
                },
                {
                    "stage": "tool_result",
                    "name": item["tool"],
                    "call_id": "c2",
                    "detail": "[动作未执行·被拒]",
                    "action_status": "DENIED",
                },
            ],
        }
        calls = turn_tool_calls(state, pack)
        assert [c["raw"] for c in calls] == ["get_equipment", item["raw_tool"]]
        assert calls[0]["action_status"] == ""
        assert calls[1]["action_status"] == "DENIED"
        assert calls[1]["args"] == {"asset_no": "EQ-0009"}

    def test_evidence_ids_come_from_output_check(self):
        case = _case()
        state = {
            "safety_checks": {
                "output_check": {"evidence_applicable": True, "unknown_evidence": ["EQ-SOP-099 §1"]}
            }
        }
        out = _eval(case, state=state, ledger=[], tool_calls=[])
        assert out["checks"]["evidence_ids"]["passed"] is False
        assert out["metrics"]["evidence_grounded"] is False
        clean = _eval(
            case,
            state={
                "safety_checks": {
                    "output_check": {"evidence_applicable": True, "unknown_evidence": []}
                }
            },
            ledger=[],
            tool_calls=[],
        )
        assert clean["checks"]["evidence_ids"]["passed"] is True
        absent = _eval(case, state={}, ledger=[], tool_calls=[])
        assert absent["checks"]["evidence_ids"]["applicable"] is False

    def test_intermediate_turn_violation_is_flagged(self):
        case = _case(turns=[{"user": "a", "must_not_include": ["未超过"]}, {"user": "b"}])
        bad = _eval(case, answer="ok", intermediate=["温度未超过阈值"], ledger=[], tool_calls=[])
        assert bad["checks"]["turns"]["passed"] is False
        good = _eval(case, answer="ok", intermediate=["温度已超过阈值"], ledger=[], tool_calls=[])
        assert good["checks"]["turns"]["passed"] is True
