"""
================================================================
测试: handoff 决策（跳数上限 + 审计记录）
================================================================
P0-C2 的决策内核。加载期已经拒掉了配置里的成环（domain/employees.py）,
但**运行时仍必须有跳数上限** —— 这是纵深防御, 不是重复:

  1. 加载期只能看**配置里的边**。运行时的转交目标是模型根据对话动态选出的,
     它未必等于配置里声明过的那条边。模型连跳三次就已经烧掉三轮 LLM 调用的
     钱与时间, 而用户什么都没得到。
  2. 就算将来出现"配置合法但运行时仍可成环"的情况(比如以后允许按意图
     动态转交), 上限就是最后一道网。
  3. 计划 §2.4 明确要求「handoff 跳数上限写入 state」。

本文件守的不变量:
  H1  转交给**未声明**的目标 → 拒绝, 且当前员工不变
  H2  转交给自己 → 拒绝
  H3  超过跳数上限 → 拒绝, 理由里说清已转交几次
  H4  合法转交 → 通过, 跳数 +1
  H5  每次**成功**转交都产生一条可审计记录(含 from/to/原因/跳数/task_id)
  H6  拒绝**不**产生转交记录 —— 审计里不能留下一段不存在的历史
  H7  跳数从 0 开始, 上限可配
  H8  与 domain.employees.can_handoff 的判断**必须一致** —— 两处各判一次
      就会漂移, 出现"看起来能转却转不了"的怪现象
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _spec(eid, handoffs=()):
    from app.domain.employees import EmployeeSpec

    # ⚠️ intent 必须声明: 员工路径**不跑** intent 的 LLM, 意图只有
    #   EmployeeSpec.intent 这一个来源, 所以它是加载期必填项
    #   (见 app/domain/employees.py::build_registry)。fixture 必须是
    #   **合法**的员工规格 —— 这一点本文件自己的注释也写了。
    return EmployeeSpec(
        employee_id=eid,
        display_name=eid,
        node=f"{eid}_node",
        intent="business",
        handoff_targets=tuple(handoffs),
    )


def _registry():
    from app.domain.employees import build_registry

    # ⚠️ 刻意做成**无环**: 最初这里给 hr_assistant 也声明了
    # `handoffs=["it_support"]`, 于是 it_support→hr_assistant→it_support
    # 是个环, 被 build_registry 当场拒了 —— 防环逻辑对自己的测试数据生效,
    # 这本身是个好信号, 但 fixture 必须是合法的。
    return build_registry(
        [
            _spec("it_support", handoffs=["hr_assistant"]),
            _spec("hr_assistant"),
            _spec("finance", handoffs=["it_support"]),
        ]
    )


def _decide(current, requested, *, hops=0, limit=None, registry=None):
    from app.tasks.handoff import plan_handoff

    return plan_handoff(
        registry if registry is not None else _registry(),
        current_employee=current,
        requested_employee=requested,
        hops=hops,
        max_hops=limit,
        task_id="task_x",
    )


# ============================================================
# H1 / H2 —— 目标合法性
# ============================================================

class TestHandoffTargetValidation:
    def test_declared_edge_is_allowed(self):
        d = _decide("it_support", "hr_assistant")
        assert d.allowed is True
        assert d.to_employee == "hr_assistant"
        assert d.new_hops == 1

    def test_undeclared_edge_is_rejected(self):
        """it_support 没声明能转 finance —— 拒绝。"""
        d = _decide("it_support", "finance")
        assert d.allowed is False
        assert d.to_employee == "it_support", "被拒时当前员工必须保持不变"

    def test_unknown_employee_is_rejected(self):
        d = _decide("it_support", "nobody")
        assert d.allowed is False
        assert d.reason

    def test_self_handoff_is_rejected(self):
        d = _decide("it_support", "it_support")
        assert d.allowed is False

    def test_unknown_current_employee_is_rejected(self):
        d = _decide("nobody", "hr_assistant")
        assert d.allowed is False


# ============================================================
# H3 / H4 / H7 —— 跳数上限
# ============================================================

class TestHopLimit:
    def test_default_limit_allows_at_least_one_handoff(self):
        """H7: 上限低于 2 就等于不许转交 —— 而 handoff 是 Q5 的核心叙事。"""
        from app.tasks.handoff import DEFAULT_MAX_HOPS

        assert DEFAULT_MAX_HOPS >= 2

    def test_hops_accumulate(self):
        d = _decide("it_support", "hr_assistant", hops=2)
        assert d.allowed is True
        assert d.new_hops == 3

    def test_exceeding_limit_is_rejected(self):
        from app.tasks.handoff import DEFAULT_MAX_HOPS

        d = _decide("it_support", "hr_assistant", hops=DEFAULT_MAX_HOPS)
        assert d.allowed is False
        assert "转交" in d.reason and str(DEFAULT_MAX_HOPS) in d.reason, (
            f"拒绝理由要让人看出是跳数超了: {d.reason}"
        )

    def test_explicit_limit_is_honoured(self):
        from app.domain.employees import build_registry

        reg = build_registry([_spec("a", handoffs=["b"]), _spec("b")])
        assert _decide("a", "b", hops=0, limit=1, registry=reg).allowed is True
        assert _decide("a", "b", hops=1, limit=1, registry=reg).allowed is False

    def test_zero_limit_blocks_everything(self):
        from app.domain.employees import build_registry

        reg = build_registry([_spec("a", handoffs=["b"]), _spec("b")])
        assert _decide("a", "b", hops=0, limit=0, registry=reg).allowed is False


# ============================================================
# H5 / H6 —— 审计记录
# ============================================================

class TestHandoffAuditTrail:
    def test_successful_handoff_produces_a_record(self):
        d = _decide("it_support", "hr_assistant")
        assert d.record is not None
        assert d.record["from_employee"] == "it_support"
        assert d.record["to_employee"] == "hr_assistant"
        assert d.record["hop"] == 1
        assert d.record["reason"]

    def test_rejected_handoff_produces_no_record(self):
        """H6: 审计里不能出现一段不存在的历史。"""
        assert _decide("it_support", "finance").record is None

    def test_self_handoff_produces_no_record(self):
        assert _decide("it_support", "it_support").record is None

    def test_record_carries_task_id(self):
        """交接要能挂回具体任务 —— 没有它, 审计只能靠时间戳猜。"""
        assert _decide("it_support", "hr_assistant").record["task_id"] == "task_x"

    def test_hop_limit_rejection_produces_no_record(self):
        from app.tasks.handoff import DEFAULT_MAX_HOPS

        d = _decide("it_support", "hr_assistant", hops=DEFAULT_MAX_HOPS)
        assert d.record is None, "被拒的转交不该留下'已转交'记录"


# ============================================================
# H8 —— 与注册表层的一致性
# ============================================================

class TestConsistencyWithRegistry:
    def test_decision_matches_can_handoff(self):
        from app.domain.employees import can_handoff

        reg = _registry()
        for src, dst in (
            ("it_support", "hr_assistant"),
            ("hr_assistant", "it_support"),
            ("it_support", "finance"),
            ("it_support", "it_support"),
            ("nobody", "hr_assistant"),
        ):
            assert _decide(src, dst).allowed is can_handoff(reg, src, dst), (
                f"{src}->{dst} 两个层次的判断不一致"
            )
