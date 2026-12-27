"""
================================================================
模块名: app/agent/actions/outcome_scope.py
作用: 把 ActionBus 一次调用的结论（`ActionOutcome`）**带出工具包装器**，交给内核的工具节点
级别: L4 · 智能体层（动作层侧车；对应 SPEC: specs/agent-quality-loop-spec.md §4.1 M1-b，决策 D3）
================================================================

设计思路:
  1. ⭐ 为什么需要: 工具包装器（`mcp_client.mcp_tools_to_langchain`）手里有
     `ActionOutcome`（status / executed / action_id），但 LangChain 工具只能把**渲染后的
     文本**交给模型 ⇒ 内核的工具节点只知道「工具返回了什么」，不知道「动作到底处于什么状态」。
     出口校验要判「答案把建议说成了已执行」，就必须拿到那个状态。
  2. ⭐ 为什么不加 KernelState 键:
     · 状态键有「节点返回的键必须先声明」的承重墙，且键数受守卫约束；
     · 这个值是**一次工具调用内**的临时事实（包装器写、工具节点立刻读），不该进共享状态。
  3. ⭐⭐ 为什么槽是「ContextVar 里放一个**可变列表**」而不是直接 set 值:
     LangChain 在事件循环里调用**同步**工具函数时，会把它投到执行器线程，并且用
     `contextvars.copy_context()` 复制上下文再跑（`langchain_core.runnables.config.run_in_executor`）
     ⇒ 在那个线程里 `ContextVar.set()` 的值对调用方**不可见**（实测：端到端守卫里
     `action_status` 恒为 None，而单元测试直接塞状态根本走不到这条路）。
     ⇒ 上下文复制是**浅**的: 槽对象本身两边是同一个 ⇒ 包装器 `append`、工具节点读得到。
     槽由工具节点在调用**之前**开（`outcome_slot()`），没有槽时包装器的记录是 no-op
     ⇒ 不会串到别的请求 / 别的调用上。
  4. ⚠️ 异步执行器把协程投到独立线程跑，但 `bus.invoke` 与结论写入都发生在**调用方线程**，
     同样落在槽里。

运行方式:
    # 内核工具节点：调领域工具前开槽
    with outcome_slot() as slot:
        tool_result = invoke_domain_tool(tool, call)
    outcome = slot[-1] if slot else None
    # 工具包装器：总线返回后立刻记（失败 / 被拦的结论也要记 —— 那正是要判的）
    record_outcome(outcome)
================================================================
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.agent.actions.bus import ActionOutcome

_slot: ContextVar[list[ActionOutcome] | None] = ContextVar(
    "vrstaff_action_outcome_slot", default=None
)


@contextmanager
def outcome_slot() -> Iterator[list[ActionOutcome]]:
    """开一个「本次工具调用」的结论槽；退出即失效（下一次调用拿到的是新槽）。"""
    slot: list[ActionOutcome] = []
    token = _slot.set(slot)
    try:
        yield slot
    finally:
        _slot.reset(token)


def record_outcome(outcome: ActionOutcome) -> None:
    """工具包装器：把本次总线调用的结论记进当前槽。没有槽 ⇒ no-op（没人会读）。"""
    slot = _slot.get()
    if slot is not None:
        slot.append(outcome)
