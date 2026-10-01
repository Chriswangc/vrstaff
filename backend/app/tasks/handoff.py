"""
================================================================
模块名: app/tasks/handoff.py
作用: 运行时转交决策 —— 合法性 + 跳数上限 + 审计记录
级别: 数字员工重构 P0-C2（决策内核）
对应 SPEC: 重构计划 §2.4 多员工与 handoff
对应测试: tests/tasks/test_handoff.py

设计思路:
  1. ⭐ 为什么加载期防环之外还要运行时跳数上限?
     → 两者看的**不是同一件事**。加载期(employees.build_registry)看的是配置里
       声明的静态边, 能拒掉配置成环; 而运行时的转交目标是**模型根据对话
       动态选出的**, 它未必等于配置里声明过的那条边 —— 那一条会被 H1 拒掉,
       但"反复在同一组合间来回"仍然可能发生。
       更实际的理由: 模型连跳三轮就已经烧掉三轮 LLM 调用的钱与时间, 而
       用户什么都没得到。**上限是最后一道网, 也是唯一的"成本刹车"。**
  2. 为什么判定复用 employees.can_handoff 而不是自己再写一遍?
     → 两处各判一次就会漂移: 一处说行、另一处说不行, 于是出现"看起来能转
       却转不了"的怪现象, 而且极难排查。tests 里有一条断言专门钉住两者一致。
  3. 为什么拒绝时 `to_employee` 保持**当前员工**?
     → 决策对象的语义是"转交**之后**由谁负责"。拒绝时它必须等于转交之前的
       那个 —— 否则调用方拿到一个"没转交但员工变了"的结果, 状态就脏了。
  4. 为什么拒绝**不**产生 record?
     → record 的含义是"这次转交发生了"。给一次没发生的转交写记录, 等于
       在审计里造一段不存在的历史 —— 而审计一旦掺假就再也不可信了。

LangChain/LangGraph 抽象映射:
  - 本模块是纯函数, 供图里的 handoff 节点调用; 不感知 LangGraph
  - record 会被调用方写进 task_events, 成为任务审计的一部分

运行方式:
  python -m app.tasks.handoff
================================================================
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.domain.employees import EmployeeSpec, can_handoff

#: 单个任务最多转交几次。低于 2 就等于不许转交, 而 handoff 正是 Q5 的核心叙事。
DEFAULT_MAX_HOPS = 3


@dataclass(frozen=True)
class HandoffDecision:
    """一次转交决策的结果。

    `to_employee` 始终是**转交之后**该由谁负责: 被拒时它等于当前员工。
    `record` 只在**真的转交了**时存在, 见设计思路 4。
    """

    allowed: bool
    from_employee: str
    to_employee: str
    new_hops: int
    reason: str
    record: dict | None = None


def plan_handoff(
    registry: Mapping[str, EmployeeSpec],
    *,
    current_employee: str,
    requested_employee: str,
    hops: int = 0,
    max_hops: int | None = None,
    task_id: str = "",
) -> HandoffDecision:
    """决定一次转交能不能发生。**纯函数**, 无 I/O, 永不抛。

    判定顺序刻意是"先便宜后昂贵": 目标存在性(纯查表) → 跳数(纯比较) →
    合法性(查表)。先查跳数是因为它在热路径上最容易被模型刷爆。
    """
    limit = DEFAULT_MAX_HOPS if max_hops is None else int(max_hops)
    cur = current_employee or ""

    def _reject(reason: str) -> HandoffDecision:
        return HandoffDecision(
            allowed=False,
            from_employee=cur,
            to_employee=cur,  # 语义: 转交之后该由谁负责 —— 没转交就是原来那个
            new_hops=hops,
            reason=reason,
            record=None,
        )

    if current_employee == requested_employee:
        return _reject(f"转交给自己({cur}), 忽略")

    if not can_handoff(registry, current_employee, requested_employee):
        if requested_employee not in registry:
            return _reject(f"目标员工 {requested_employee!r} 不存在")
        return _reject(
            f"{cur} 未声明可转交给 {requested_employee} —— "
            "转交必须走已登记的边, 否则等于绕过注册表"
        )

    if hops >= limit:
        return _reject(
            f"已转交 {hops} 次, 达到上限 {limit} —— "
            "继续转交只是烧 token 而不会更接近目标"
        )

    new_hops = hops + 1
    return HandoffDecision(
        allowed=True,
        from_employee=cur,
        to_employee=requested_employee,
        new_hops=new_hops,
        reason=f"{cur} 转交给 {requested_employee}(第 {new_hops}/{limit} 次)",
        record={
            "task_id": task_id,
            "from_employee": cur,
            "to_employee": requested_employee,
            "hop": new_hops,
            "reason": f"转交给 {requested_employee}",
        },
    )


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys

    from app.domain.employees import EmployeeSpec, build_registry

    reg = build_registry(
        [
            EmployeeSpec("a", "A", node="a_node", handoff_targets=("b",)),
            EmployeeSpec("b", "B", node="b_node"),
        ]
    )
    problems = []

    ok = plan_handoff(reg, current_employee="a", requested_employee="b", task_id="t1")
    if not ok.allowed or ok.to_employee != "b" or ok.new_hops != 1:
        problems.append(f"合法转交被拒: {ok}")

    bad_edge = plan_handoff(reg, current_employee="b", requested_employee="a")
    if bad_edge.allowed or bad_edge.to_employee != "b" or bad_edge.record is not None:
        problems.append(f"未声明的边竟被放行: {bad_edge}")

    self_h = plan_handoff(reg, current_employee="a", requested_employee="a")
    if self_h.allowed or self_h.record is not None:
        problems.append("自转交竟被放行")

    capped = plan_handoff(reg, current_employee="a", requested_employee="b", hops=DEFAULT_MAX_HOPS)
    if capped.allowed or capped.record is not None:
        problems.append(f"超上限竟被放行: {capped}")

    if problems:
        for p in problems:
            print(f"FAIL: {p}", file=sys.stderr)
        raise SystemExit(1)
    print(f"OK: 合法转交 / 边校验 / 自转交拦截 / 跳数上限(默认 {DEFAULT_MAX_HOPS}) 全部符合预期")
