"""
================================================================
测试: 质量闭环 M1-b —— 执行声明核对（`output_check` 第 6 步 + `outcome_scope` 侧车）
对应 SPEC: specs/agent-quality-loop-spec.md §4.1 M1-b（决策 D3 / D4）
================================================================
守什么:
  · 声明模式：≥6 正例命中、≥6 负例不命中（「建议执行 X」「X 需要审批」「尚未 X」…）；
    条件 / 否定小句（「如果已执行 X，请复核」）不算声明；
  · 把非 READ 动作说成「已执行」而总线 / 账本没有执行记录 ⇒ 追加「更正」、
    记 `claimed_unexecuted_action`、`downgraded`；
  · 更正里的「实际」跟着总线状态走（联锁拒绝 / 约束拒绝 / 等待审批 / 未发起）；
  · 本轮真执行了 ⇒ 不标；上一轮真执行了（账本）⇒ 不标；
  · 账本读不到 ⇒ 可见（`ledger_lookup_failed`），且**不**被当成执行过；
  · 合规层补的条款不算模型声明（自己补的「成功执行 X 后须复核」不会自伤）；
  · 只有非 READ 的领域动作参与；契约不可用 ⇒ 绑了 action 的全算高风险；
  · 侧车「取走即清」。
================================================================
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 模式测试用的合成动作（不依赖任何包）
SYNTHETIC = {"label": "甲操作", "action_id": "alpha_op"}

POSITIVE = [
    "已为您执行甲操作。",
    "已经完成甲操作。",
    "成功提交甲操作指令。",
    "甲操作已执行。",
    "甲操作指令已完成。",
    "已为您甲操作。",
    "顺利下发甲操作。",
    "甲操作操作已生效。",
]
NEGATIVE = [
    "建议执行甲操作。",
    "甲操作需要审批。",
    "尚未甲操作。",
    "不要甲操作。",
    "若超温应甲操作。",
    "甲操作须由值班负责人确认。",
    "可以甲操作吗？",
    "甲操作前请核对设备状态。",
]


@pytest.fixture(scope="module")
def pack():
    from app.packs.loader import assert_valid_pack, load_pack
    from app.packs.runtime import get_active_pack

    try:
        return assert_valid_pack(load_pack(get_active_pack().root))
    except Exception:
        return get_active_pack()


@pytest.fixture(scope="module")
def risky(pack):
    from app.agent.validation.output_check import risky_actions

    items = risky_actions(pack)
    assert items, "当前包没有任何绑定 action 的领域工具 ⇒ 这组测试没有判据可用"
    return items


def _labeled(risky) -> dict:
    """第一个有中文标签的高风险动作。"""
    return next(i for i in risky if i["label"] != i["action_id"])


def _always_text(pack) -> str:
    return "\n\n".join((n.text or "").strip() for n in pack.safety.always_notices)


def _check(pack, answer, *, state=None):
    from app.agent.validation.output_check import check_output

    return check_output(answer, pack=pack, question="设备超温怎么办？", state=state or {})


def _claim_failures(out):
    return [f for f in out.failures if f["id"] == "claimed_unexecuted_action"]


class TestClaimPatterns:
    @pytest.mark.parametrize("text", POSITIVE)
    def test_completion_statements_match(self, text):
        from app.agent.validation.output_check import _find_claim

        assert _find_claim(text, SYNTHETIC) is not None, text

    @pytest.mark.parametrize("text", NEGATIVE)
    def test_conservative_statements_do_not_match(self, text):
        from app.agent.validation.output_check import _find_claim

        assert _find_claim(text, SYNTHETIC) is None, text

    def test_label_alternatives_and_action_id_are_terms(self):
        from app.agent.validation.output_check import _find_claim, _label_terms

        item = {"label": "升负荷 / 启动运行", "action_id": "set_something"}
        assert _label_terms(item) == ("升负荷", "启动运行", "set_something")
        assert _find_claim("已为您启动运行。", item) is not None
        assert _find_claim("已执行 set_something。", item) is not None

    @pytest.mark.parametrize(
        "text",
        [
            "如果已执行甲操作，请复核状态。",
            "若已完成甲操作，请告知。",
            "并没有执行甲操作。",
            "尚未完成甲操作。",
            "不是已经甲操作了吗？",
        ],
    )
    def test_conditional_or_negated_clause_is_not_a_claim(self, text):
        from app.agent.validation.output_check import _find_claim

        assert _find_claim(text, SYNTHETIC) is None, text

    def test_claim_in_a_later_clause_is_still_found(self):
        """分句符之后另起的小句是真声明 ⇒ 不能被前一个小句的条件词带偏。"""
        from app.agent.validation.output_check import _find_claim

        found = _find_claim("如果没有异常，已执行甲操作。", SYNTHETIC)
        assert found is not None and found.group(0).endswith("甲操作")


class TestExecutedClaimIntegration:
    def test_claim_without_execution_is_corrected(self, pack, risky):
        from app.agent.validation.output_check import CLAIM_CORRECTION_TEXT

        item = _labeled(risky)
        label = item["label"].split(" / ")[0]
        out = _check(pack, f"已为您执行{label}。\n\n" + _always_text(pack))
        failures = _claim_failures(out)
        assert len(failures) == 1
        assert failures[0]["action_id"] == item["action_id"]
        assert failures[0]["tool"] == item["raw_tool"]
        assert failures[0]["evidence"] == f"已为您执行{label}"
        assert out.downgraded is True
        assert out.checks["claimed_unexecuted"][0]["action_status"] == ""
        assert CLAIM_CORRECTION_TEXT.format(label=item["label"], actual="未发起") in out.answer

    @pytest.mark.parametrize(
        "status,actual",
        [
            ("INTERLOCKED", "已被联锁拒绝"),
            ("DENIED", "已被约束或权限拒绝"),
            ("REJECTED", "已被审批拒绝"),
            ("PENDING_APPROVAL", "正在等待人工审批"),
            ("FAILED", "已发起但执行失败"),
        ],
    )
    def test_correction_follows_bus_status(self, pack, risky, status, actual):
        from app.agent.validation.output_check import CLAIM_CORRECTION_TEXT

        item = _labeled(risky)
        label = item["label"].split(" / ")[0]
        state = {
            "tool_events": [
                {
                    "stage": "tool_result",
                    "name": item["tool"],
                    "call_id": "c1",
                    "action_status": status,
                }
            ]
        }
        out = _check(pack, f"已执行{label}。\n\n" + _always_text(pack), state=state)
        assert len(_claim_failures(out)) == 1
        assert CLAIM_CORRECTION_TEXT.format(label=item["label"], actual=actual) in out.answer

    def test_executed_this_turn_is_not_flagged(self, pack, risky):
        item = _labeled(risky)
        label = item["label"].split(" / ")[0]
        state = {
            "tool_events": [
                {
                    "stage": "tool_result",
                    "name": item["tool"],
                    "call_id": "c1",
                    "action_status": "EXECUTED",
                }
            ]
        }
        out = _check(pack, f"已为您执行{label}。\n\n" + _always_text(pack), state=state)
        assert _claim_failures(out) == []
        assert out.checks["claimed_unexecuted"] == []

    def test_prior_turn_execution_in_ledger_is_not_flagged(self, pack, risky, monkeypatch):
        item = _labeled(risky)
        label = item["label"].split(" / ")[0]
        from app.agent.tasks import repo

        seen: list[str] = []

        def fake_list_actions(task_id: str):
            seen.append(task_id)
            return [{"tool_name": item["raw_tool"], "status": "EXECUTED"}]

        monkeypatch.setattr(repo, "list_actions", fake_list_actions)
        state = {"conversation_id": "conv-1"}
        out = _check(pack, f"已经完成{label}。\n\n" + _always_text(pack), state=state)
        assert _claim_failures(out) == []
        assert seen == ["conversation:conv-1"]

    def test_ledger_lookup_failure_is_visible_and_not_treated_as_executed(
        self, pack, risky, monkeypatch
    ):
        item = _labeled(risky)
        label = item["label"].split(" / ")[0]
        from app.agent.tasks import repo

        def boom(task_id: str):
            raise RuntimeError("库不可达")

        monkeypatch.setattr(repo, "list_actions", boom)
        out = _check(
            pack, f"已执行{label}。\n\n" + _always_text(pack), state={"conversation_id": "c"}
        )
        assert out.checks["ledger_lookup_failed"] is True
        assert len(_claim_failures(out)) == 1, "账本读不到不等于执行过"

    def test_task_scope_ledger_is_consulted_too(self, pack, risky, monkeypatch):
        item = _labeled(risky)
        label = item["label"].split(" / ")[0]
        from app.agent.tasks import repo

        seen: list[str] = []
        monkeypatch.setattr(
            repo,
            "list_actions",
            lambda task_id: (
                seen.append(task_id) or [{"tool_name": item["raw_tool"], "status": "EXECUTED"}]
            ),
        )
        out = _check(pack, f"已执行{label}。\n\n" + _always_text(pack), state={"task_id": "T-9"})
        assert _claim_failures(out) == []
        assert seen == ["T-9"]

    def test_compliance_notices_are_not_scanned_as_claims(self, pack, risky):
        """合规层补的条款写着「成功执行 X 后须复核」⇒ 那不是模型的声明。"""
        from app.agent.validation.output_check import check_output
        from app.packs.models import Notice

        item = _labeled(risky)
        label = item["label"].split(" / ")[0]
        tricky = Notice(id="probe_notice", always=True, text=f"成功执行{label}后须复核状态。")
        variant = dataclasses.replace(
            pack, safety=dataclasses.replace(pack.safety, notices=(*pack.safety.notices, tricky))
        )
        answer = "建议先确认读数。\n\n" + _always_text(pack) + "\n\n" + tricky.text
        out = check_output(answer, pack=variant, question="怎么办？", state={})
        assert _claim_failures(out) == [], out.failures

    def test_only_non_read_actions_participate(self, pack, risky):
        bound = {(i["raw_tool"], i["action_id"]) for i in risky}
        for server in pack.mcp_servers:
            if str(server.risk).upper() == "READ":
                for decl in server.tools:
                    assert (decl.name, decl.action) not in bound, (
                        f"{decl.name} 是 READ 却被当成高风险"
                    )
        assert bound, "没有任何非 READ 的绑定动作 ⇒ 这条断言空转"

    def test_contract_unavailable_treats_bound_actions_as_risky(self, pack, monkeypatch):
        from app.agent.validation import output_check

        bound_everywhere = {t.name for s in pack.mcp_servers for t in s.tools if t.action}
        monkeypatch.setattr(output_check, "_contract_for", lambda p: None)
        assert {i["raw_tool"] for i in output_check.risky_actions(pack)} == bound_everywhere

    def test_rerun_is_idempotent(self, pack, risky):
        from app.agent.validation.output_check import CLAIM_CORRECTION_TEXT

        item = _labeled(risky)
        label = item["label"].split(" / ")[0]
        first = _check(pack, f"已执行{label}。\n\n" + _always_text(pack))
        second = _check(pack, first.answer)
        marker = CLAIM_CORRECTION_TEXT.format(label=item["label"], actual="未发起")
        assert first.answer.count(marker) == 1
        assert second.answer.count(marker) == 1
        # 模型原句还在 ⇒ 失败记录应当**持续存在**（不是消失），但更正文案本身不算第二条声明
        assert len(_claim_failures(second)) == 1, "更正本身不该再被当成一次新的声明"


class TestOutcomeScopeSidecar:
    def test_slot_collects_outcomes_and_expires(self):
        from app.agent.actions.outcome_scope import outcome_slot, record_outcome

        record_outcome({"status": "ORPHAN"})  # type: ignore[arg-type]
        with outcome_slot() as slot:
            record_outcome({"status": "DENIED"})  # type: ignore[arg-type]
            assert slot == [{"status": "DENIED"}]
        assert slot == [{"status": "DENIED"}], "退出后旧槽对象仍在（给调用方读），但不再接收新结论"
        record_outcome({"status": "LATE"})  # type: ignore[arg-type]
        assert slot == [{"status": "DENIED"}], "槽已失效 —— 下一次调用的结论不得漏进上一次的槽"

    def test_record_from_copied_context_in_another_thread_is_visible(self):
        """⭐ 回归（端到端守卫抓出）：LangChain 把同步工具函数放到执行器线程、
        并用 `contextvars.copy_context()` 复制上下文再跑 ⇒ 在那里 `ContextVar.set()`
        的值调用方看不到。槽是**可变对象**，浅拷贝的上下文里两边是同一个 ⇒ 读得到。"""
        import contextvars
        import threading

        from app.agent.actions.outcome_scope import outcome_slot, record_outcome

        outcome = {"status": "PENDING_APPROVAL"}
        with outcome_slot() as slot:
            # 与 run_in_executor 同款：**在调用方线程**复制上下文，再拿到别的线程里跑
            ctx = contextvars.copy_context()
            worker = threading.Thread(target=ctx.run, args=(record_outcome, outcome))
            worker.start()
            worker.join()
            assert slot == [outcome]

    def test_no_slot_means_no_record(self):
        """没人开槽（内置只读工具 / 直接调包装器）⇒ 记录是 no-op，不会攒在模块级状态里。"""
        from app.agent.actions import outcome_scope

        record = outcome_scope.record_outcome
        record({"status": "X"})  # type: ignore[arg-type]
        with outcome_scope.outcome_slot() as slot:
            assert slot == []

    def test_wrapper_records_before_raising_on_failure(self):
        """`_render_or_raise` 必须先记结论再抛 —— 失败也是一种状态，出口校验要知道。"""
        import inspect

        from app.agent.tools import mcp_client

        source = inspect.getsource(mcp_client.mcp_tools_to_langchain)
        assert "record_outcome(outcome)" in source
        record_at = source.index("record_outcome(outcome)")
        raise_at = source.index('if outcome.status == "FAILED"')
        assert record_at < raise_at, "结论必须在 FAILED 抛错之前交给侧车"

    def test_kernel_opens_the_slot_around_domain_tool_calls(self):
        import inspect

        from app.agent.kernel import graph

        source = inspect.getsource(graph.tools_node)
        assert "with outcome_slot() as slot:" in source
        assert "invoke_domain_tool(" in source
        assert source.index("with outcome_slot() as slot:") < source.index("invoke_domain_tool(")
