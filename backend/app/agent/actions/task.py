"""
================================================================
模块名: app/agent/actions/task.py
作用: **任务作用域**的动作上下文（任务里跑领域工具时用）
级别: 数字员工重构 · 切片 3（规约决策 27/33/36）
对应 SPEC: specs/anthropic-alignment-refactor-spec.md · 决策 27 / 33 / 36
对应测试: tests/tasks/test_harness_scope_guard.py（任务作用域 ≠ 会话作用域）

设计思路
--------
  1. ⭐ 为什么任务与对话要**两个不同的作用域**：
     对话里的领域工具走 `conversation:<会话 id>`（`app/agent/actions/conversation.py`），
     任务里的领域工具必须走**真任务 id** —— 因为
     · 审批单要挂在**任务**上（`create_approval_and_suspend_task` 按 task_id 挂起任务），
     · 动作账本要按 `task_id + step_index` 归集（决策 33 的跨步记忆靠它），
     · 幂等键要按任务算（重入时同参动作不能重复跑）。
     ⇒ 用会话 id 当 task_id 的话，任务跑到 EXTERNAL 动作时会**挂起一个不存在的任务**，
       审批单建出来却找不到任务 —— 症状是「审批中心里有单，任务却不动了」。
  2. ⭐ 归属 id 就是真任务 id ⇒ 审计表里「谁在哪个任务的第几步做了什么」可查。
  3. ⚠️ `step_index` 必须传对：它是幂等键的一部分，也是决策 36
     「批准后重入当前步骤」的落点依据。
================================================================
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def task_action_scope(
    task_id: str,
    *,
    step_index: int = 0,
    requested_by: str = "",
    task_status: str = "EXECUTING",
    permissions: tuple[str, ...] = (),
) -> Iterator[object]:
    """开一个**任务作用域**的动作上下文。

    :param task_id: 真任务 id（**不是** `conversation:` 那种伪 id）。
    :param step_index: 当前步骤序号（幂等键的一部分 + 重入落点）。
    :param requested_by: 谁触发的（用户 id；审计用）。
    :param task_status: 任务当前状态（状态闸读它）。
    """
    from app.agent.actions.bus import ActionContext, action_scope

    ctx = ActionContext(
        task_id=task_id,
        step_index=step_index,
        requested_by=requested_by,
        task_status=task_status,
        permissions=tuple(permissions),
    )
    with action_scope(ctx):
        yield ctx
