"""
================================================================
模块名: app/agent/actions/conversation.py
作用: **会话作用域**的动作上下文（对话里跑领域工具时用）
================================================================
为什么需要它（切片 2 · 规约决策 27 + 用户故事 9）
--------------------------------------------------
  ⭐ 领域工具**全部经 ActionBus**（承重守卫 `tests/actions/test_bypass_guard.py`
    要求 app/ 内零绕过 ⇒ 只读工具也不能直连 MCP）。
  但 ActionBus 要求动作**有归属**：`require_action_context()` 在没有
  `action_scope()` 的情况下**直接抛错** ⇒ 而对话**没有任务上下文**
  ⇒ 照字面实现的后果是「包里带了工具，但它在对话里永远调不通」
  （用户故事 9 在最典型的场景里落空）。

  ⇒ 本模块提供「会话作用域」：归属 id = `conversation:<会话 id>`
    · 动作在审计表里**有归属**（事后查得到是谁、在哪次会话里做的）
    · READ 档不需要审批 ⇒ 状态闸 / 风险闸都放行
    · ⚠️ **写操作**（WRITE / EXTERNAL / DESTRUCTIVE）在对话里会被风险闸拦下
      （对话没有审批记录）⇒ 工具返回失败原因 ⇒ 模型据此转人工 / 说明。
      这是**期望行为**：副作用必须走任务流程。

⭐ 为什么这一层放在 `app/agent/actions/` 而不是内核
---------------------------------------------
  1. **归属、风险闸、审计**都是动作层的事 ⇒ 作用域绑定归动作层最合适；
     内核只是「在跑这个领域工具时，请给它一个会话作用域」。
  2. 保留守卫 `tests/actions/test_exit_point_guard.py::test_the_kernel_never_binds_action_scope`
     明确要求：**内核里不许有 action_scope 绑定** ——
     理由是「内核的 5 个内置工具全是只读的，绑了没有意义」。
     ⇒ 这条理由**仍然成立**：内置的检索 / 读文档 / 查图谱 / 追问 / 转人工
     **不进入**本作用域；**只有领域工具**（包自带、可能发副作用）才进。
     ⇒ 作用域绑定放在动作层，内核侧只剩一次函数调用。
================================================================
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def conversation_action_scope(
    conversation_id: str,
    *,
    requested_by: str = "",
    step_index: int = 0,
    permissions: tuple[str, ...] = (),
) -> Iterator[object]:
    """开一个**会话作用域**的动作上下文。

    :param conversation_id: 会话 id（归属 id 的一部分）
    :param requested_by: 谁触发的（用户 id；审计用）
    :param step_index: 步骤号（对话里恒为 0）
    """
    from app.agent.actions.bus import ActionContext, action_scope

    ctx = ActionContext(
        task_id=f"conversation:{conversation_id or 'unknown'}",
        step_index=step_index,
        requested_by=requested_by,
        task_status="EXECUTING",
        permissions=tuple(permissions),
    )
    with action_scope(ctx):
        yield ctx
