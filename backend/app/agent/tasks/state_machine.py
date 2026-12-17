"""
================================================================
模块名: app/agent/tasks/state_machine.py
作用: 任务状态机的**纯逻辑**层 —— 转移表合法性与"该状态下能否执行动作"
级别: 数字员工重构 Slice 4
对应 SPEC: 重构计划 §2.2 任务状态机
对应测试: tests/tasks/test_state_machine.py

设计思路:
  1. 为什么把合法性判定与落库拆开?
     → 落库必须交给 repo.compare_and_set_status 的乐观并发仲裁(数据库说了算),
       而"这一步合不合法"必须能在**没有 DB** 的环境下被完整覆盖。
       混在一起, 就只能靠集成测试覆盖, 而集成测试慢且脆。
  2. 为什么转移表要穷尽, 而不是"默认允许"?
     → "默认允许"意味着新加一条路径时忘记判断也能跑, 失败方向站在宽松那一侧。
       穷尽表 + 未登记即非法, 让漏判立刻变成启动/测试失败。
  3. 为什么"能否执行动作"的规则归状态机, 而不是归 Agent 或动作总线?
     → 这是审批二字的全部含义。计划 §2.2 写明"由动作总线强制, 非由 Agent
       自律", 但**规则的所有者**是状态机: 动作总线只是调用方。规则散在
       三条路径(审批/执行/验收)里各写一遍必然漂移, 而漂移方向是危险的 ——
       WAITING_APPROVAL 下漏判一次, 审批就只剩个界面。
  4. 为什么 may_execute 也要认 has_approval?
     → 因为"审批通过后恢复执行"这条路径上, 任务状态仍可能停在 EXECUTING,
       靠的是动作行上的审批记录而不是任务状态。把审批绑定在任务状态上
       会让"已批准待重放"这个中间态无处安放。

LangChain/LangGraph 抽象映射:
  - 与 LangGraph 无耦合: 本模块是纯函数, 图节点只调用不判断
  - TaskStatus(StrEnum): 值即 tasks.status 列的取值, 与 DB 直接对齐

运行方式:
  python -m app.agent.tasks.state_machine
================================================================
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.agent.actions.risk import normalize_risk, requires_approval


class TaskStatus(StrEnum):
    """任务状态。与 tasks.status 列的取值逐字一致。"""

    PENDING = "PENDING"
    PLANNING = "PLANNING"
    PLANNED = "PLANNED"
    EXECUTING = "EXECUTING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    VERIFYING = "VERIFYING"
    DONE = "DONE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


#: 转移表(计划 §2.2)。**穷尽**: 不在表里的 (from, to) 一律非法。
#: 键是 TaskStatus, 便于遍历时不会漏登记新状态。
TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset({TaskStatus.PLANNING, TaskStatus.CANCELLED}),
    TaskStatus.PLANNING: frozenset({TaskStatus.PLANNED, TaskStatus.FAILED, TaskStatus.CANCELLED}),
    TaskStatus.PLANNED: frozenset({TaskStatus.EXECUTING, TaskStatus.CANCELLED}),
    TaskStatus.EXECUTING: frozenset(
        {TaskStatus.WAITING_APPROVAL, TaskStatus.VERIFYING, TaskStatus.FAILED}
    ),
    TaskStatus.WAITING_APPROVAL: frozenset(
        {TaskStatus.EXECUTING, TaskStatus.CANCELLED, TaskStatus.FAILED}
    ),
    TaskStatus.VERIFYING: frozenset({TaskStatus.DONE, TaskStatus.FAILED}),
    TaskStatus.DONE: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}

#: 终态: 不可迁出, 也不再执行任何动作。
TERMINAL_STATES: frozenset[TaskStatus] = frozenset(
    {TaskStatus.DONE, TaskStatus.FAILED, TaskStatus.CANCELLED}
)


def normalize_status(value: object) -> TaskStatus | None:
    """任意值 → TaskStatus。**认不出来返回 None**, 绝不抛。

    脏状态名(旧库残留 / 人工改库)会让调用方拿到 KeyError, 而那正是最需要
    明确拒绝的场合 —— 返回 None 后 can_transition 判非法、may_execute 拒绝。
    """
    if isinstance(value, TaskStatus):
        return value
    if not isinstance(value, str):
        return None
    try:
        return TaskStatus(value.strip().upper())
    except ValueError:
        return None


def can_transition(src: object, dst: object) -> bool:
    """这一步迁移是否合法。纯函数, 无 I/O, 永不抛。"""
    s = normalize_status(src)
    d = normalize_status(dst)
    if s is None or d is None:
        return False
    return d in TRANSITIONS[s]


@dataclass(frozen=True)
class ActionVerdict:
    """某状态下执行某风险档动作的判定结果。

    必须带回 level(生效档位): 审计表要落**实际生效的**档位。判定与落库
    分家就会出现"库里记 DESTRUCTIVE、闸门按 READ 放行"。
    """

    allowed: bool
    reason: str
    level: object


def may_execute(status: object, risk_level: object, *, has_approval: bool = False) -> ActionVerdict:
    """任务处于 status 时, 执行 risk_level 档动作是否被允许。纯函数。

    Args:
        status: 当前任务状态。
        risk_level: 声明的风险档(任意类型, 走 risk.normalize_risk 归一)。
        has_approval: 该动作是否已有通过的审批记录。

    Returns:
        ActionVerdict。拒绝时 reason 必非空 —— 审批中心要显示给人看。
    """
    level = normalize_risk(risk_level)
    st = normalize_status(status)

    if st is None:
        return ActionVerdict(False, f"未知任务状态 {status!r}, 拒绝执行任何动作", level)

    if st in TERMINAL_STATES:
        return ActionVerdict(False, f"任务已 {st.value}(终态), 不再执行任何动作", level)

    if requires_approval(level):
        if st is TaskStatus.WAITING_APPROVAL:
            return ActionVerdict(
                False,
                f"任务处于 WAITING_APPROVAL 等待审批, {level.value} 动作此刻不得执行",
                level,
            )
        if not has_approval:
            return ActionVerdict(
                False,
                f"{level.value} 动作需要审批记录; 任务当前为 {st.value}, "
                "请先推进到 WAITING_APPROVAL 并获得批准",
                level,
            )

    return ActionVerdict(True, f"{st.value} 下可执行 {level.value} 动作", level)


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys

    failures: list[str] = []
    for src, dsts in TRANSITIONS.items():
        if dsts and src in TERMINAL_STATES:
            failures.append(f"{src.value} 是终态却有后继")
        for dst in dsts:
            if not can_transition(src, dst):
                failures.append(f"{src.value}->{dst.value} 在表里却被拒")
    for src, dsts in TRANSITIONS.items():
        for bad in TaskStatus:
            if bad not in dsts and can_transition(src, bad):
                failures.append(f"{src.value}->{bad.value} 不在表里却被接受")
    for terminal in TERMINAL_STATES:
        for lvl in ("READ", "WRITE", "EXTERNAL", "DESTRUCTIVE"):
            if may_execute(terminal, lvl, has_approval=True).allowed:
                failures.append(f"终态 {terminal.value} 竟可执行 {lvl}")

    if failures:
        for f in failures:
            print(f"FAIL: {f}", file=sys.stderr)
        raise SystemExit(1)
    print(
        f"OK: {len(TRANSITIONS)} 个状态 / {sum(len(v) for v in TRANSITIONS.values())} 条转移 全部自洽"
    )
