"""
================================================================
模块名: app/agent/orchestration/budget.py
作用: 多智能体委派的**纯函数预算内核**（零 I/O，可穷举测试）
================================================================
设计思路:
  · 委派深度上限 **1**：只有主管（depth=0）能分派；子 agent（depth=1）不可再分派。
  · 每轮委派次数上限、单专家工具步上限、墙钟上限 —— 触顶即收敛（返回部分结果 + 说明），
    不报错、不静默截断。
  · 目标必须在主管的 `can_dispatch` 白名单里。
运行方式:
  from app.agent.orchestration.budget import check_dispatch
================================================================
"""

from __future__ import annotations

from dataclasses import dataclass

#: 委派深度上限（中心型一层：主管 → 专家）
MAX_DELEGATION_DEPTH = 1

#: 默认预算
DEFAULT_MAX_DELEGATIONS = 3
DEFAULT_MAX_SECONDS = 120.0


@dataclass(frozen=True)
class DelegationBudget:
    max_delegations: int = DEFAULT_MAX_DELEGATIONS
    max_seconds: float = DEFAULT_MAX_SECONDS

    def exhausted(self, *, used: int, elapsed_seconds: float = 0.0) -> bool:
        if used >= self.max_delegations:
            return True
        return elapsed_seconds >= self.max_seconds


@dataclass(frozen=True)
class DispatchDecision:
    allowed: bool
    reason: str


def check_dispatch(
    target_id: str,
    *,
    depth: int,
    used: int,
    elapsed_seconds: float = 0.0,
    whitelist: tuple[str, ...] | list[str] = (),
    budget: DelegationBudget | None = None,
) -> DispatchDecision:
    """判断一次委派是否被允许（纯函数，顺序 = 深度 → 白名单 → 预算）。"""
    b = budget or DelegationBudget()
    if depth >= MAX_DELEGATION_DEPTH:
        return DispatchDecision(False, "delegation_depth_exceeded")
    if not target_id:
        return DispatchDecision(False, "missing_target")
    if target_id not in tuple(whitelist):
        return DispatchDecision(False, "target_not_in_whitelist")
    if b.exhausted(used=used, elapsed_seconds=elapsed_seconds):
        return DispatchDecision(False, "delegation_budget_exhausted")
    return DispatchDecision(True, "ok")


def effective_max_steps(
    agent_max_steps: int, override: int | None = None, *, fallback: int
) -> tuple[int, str]:
    """返回 (生效的工具步上限, 来源说明)。override 优先（任务步/测试显式指定）。

    ⭐ 纯函数：所有输入都由调用方传入（`fallback` = 配置里的全局默认步数），
    本模块不读 settings / 环境变量，可穷举测试。
    """
    if override is not None and override > 0:
        return int(override), "override"
    if agent_max_steps and agent_max_steps > 0:
        return int(agent_max_steps), "agent"
    return int(fallback), "settings"
