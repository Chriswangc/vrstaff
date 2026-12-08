"""
=============================================================
守卫: harness 的**作用域与身份**（任务作用域 / 任务身份上下文）
=============================================================

⭐ 为什么这两件小事值得一条守卫：
  · **任务作用域**（`app/actions/task.py`）：领域工具在任务里跑时，动作的归属 id
    必须是**真任务 id**。若写成 `conversation:<id>`（会话作用域的写法），
    EXTERNAL 档动作会挂起一个**不存在的任务** ⇒ 审批中心里有单、任务却不动，
    而且**不报错**。
  · **任务身份上下文**（`app/tasks/task_context.py`）：角色 / 团队 / 检索范围
    是同一份口径；旧运行器与 harness 若各写一份 ⇒ 同一任务在两条路径上的
    检索范围会漂。

⚠️ 判据必须能**变红**才算有效守卫：
  探针 `scripts/dev/probe_harness_scope_red.py` 对产品代码做真实变异 ⇒ 必须红。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.actions.task import task_action_scope  # noqa: E402
from app.tasks.task_context import identity_for, short_roles, team_of  # noqa: E402


class TestTaskActionScope:
    def test_scope_binds_the_real_task_id(self):
        """归属 id = **真任务 id**（不是 `conversation:` 那种伪 id）。"""
        from app.actions.bus import require_action_context

        with task_action_scope("task_abc", step_index=3, requested_by="u1") as ctx:
            assert ctx.task_id == "task_abc"
            current = require_action_context()
            assert current.task_id == "task_abc"
            assert current.step_index == 3
            assert current.requested_by == "u1"
            assert current.task_status == "EXECUTING"

    def test_task_scope_is_not_the_conversation_scope(self):
        """⭐ 任务作用域与**会话作用域**必须能区分开。

        会话作用域的归属 id 带 `conversation:` 前缀（`app/actions/conversation.py`）
        ⇒ 任务作用域若也带这个前缀 ⇒ 审批单会挂到不存在的任务上。
        """
        with task_action_scope("task_abc") as ctx:
            assert not ctx.task_id.startswith("conversation:"), (
                f"任务作用域用了会话前缀: {ctx.task_id}"
            )

    def test_scope_is_restored_after_exit(self):
        """作用域退出后必须**复原**（否则后续动作会带上别人的归属）。"""
        from app.actions.bus import require_action_context

        with task_action_scope("task_abc"):
            pass
        try:
            require_action_context()
        except RuntimeError:
            return
        raise AssertionError("作用域退出后上下文还在 ⇒ 后续动作会串归属")


class TestTaskContext:
    def test_identity_for_has_the_four_fields(self):
        """身份上下文的**四个字段**齐全（缺一个 ⇒ 检索范围或审计会空）。"""
        identity = identity_for({"created_by": "u1"})
        for key in ("user_id", "user_roles", "team_id", "permitted_doc_ids"):
            assert key in identity, f"身份上下文缺字段 {key}: {identity.keys()}"

    def test_unknown_user_degrades_to_no_roles(self):
        """查不到用户 ⇒ 无角色、无团队（**不是**抛异常）。"""
        assert short_roles("") == []
        assert short_roles("不存在的用户") == []
        assert team_of("") == ""

    def test_permission_failure_degrades_instead_of_raising(self):
        """⚠️ 权限层挂了 ⇒ **降级**（绝不能变成"不过滤"，也不能炸掉整条链路）。"""
        from app.permissions import retrieval_filter
        from app.tasks.task_context import permitted_doc_ids_for

        original = retrieval_filter.compute_permitted_doc_ids

        def _boom(*args, **kwargs):
            raise RuntimeError("权限层炸了")

        retrieval_filter.compute_permitted_doc_ids = _boom  # type: ignore[assignment]
        try:
            docs = permitted_doc_ids_for("u1", ["viewer"], "team1")
        finally:
            retrieval_filter.compute_permitted_doc_ids = original  # type: ignore[assignment]
        assert isinstance(docs, list), f"权限层失败时返回的不是列表: {docs!r}"
        assert docs == [], f"权限层失败却放行了文档: {docs!r}"
