"""
================================================================
模块名: app/agent/tasks/task_context.py
作用: 任务执行时的**身份上下文**（角色 / 团队 / 检索范围）
级别: 数字员工重构 · 切片 3（规约决策 33）
对应 SPEC: specs/anthropic-alignment-refactor-spec.md · 决策 33
对应测试: tests/tasks/test_harness_scope_guard.py（作用域与身份口径）

设计思路:
  1. ⭐ 为什么单独一个模块：
     「这个任务以谁的身份、能看哪些文档」是**任务执行**的输入，
     而旧的单步运行器（`app/agent/tasks/runner.py`）把它写成了两个私有函数。
     ⇒ 切片 3 的 harness 与旧运行器都要用同一份 ⇒ 抽到这里，
     免得两份真相漂移（旧运行器在切片 3 尾段删除时，这一份就是唯一真相）。
  2. ⭐ 为什么检索范围要**闭包注入**（与内核工具同一口径）：
     `permitted_doc_ids` 不进任何 args_schema ⇒ 模型既看不到也填不了。
     安全性来自结构，不来自"记得别填"。
  3. ⭐ 权限层失败 ⇒ **降级为仅公开文档并 logger.error**：
     静默降级会让"权限计算失败"表现为"检索变差"（AGENTS.md 约定 #14）。
================================================================
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def short_roles(user_id: str) -> list[str]:
    """user_id → RBAC 短角色名（admin/editor/viewer）。

    ⭐ 与 `deps.py::get_current_user` 用**同一张表** ——
      复制一份会在角色种子改名时静默分叉。
    """
    if not user_id:
        return []
    try:
        from app.auth.user_repo import get_user_roles
        from app.rbac import SYSTEM_ROLE_ID_TO_NAME

        return [SYSTEM_ROLE_ID_TO_NAME.get(r, r) for r in get_user_roles(user_id)]
    except Exception as exc:  # noqa: BLE001 - 角色查询失败按"无角色"降级
        logger.warning("[task_context] 查询用户角色失败 user_id=%s: %s", user_id, exc)
        return []


def team_of(user_id: str) -> str:
    """用户所属团队 id（读不到按无团队降级）。"""
    if not user_id:
        return ""
    try:
        from app.auth.user_repo import get_user_by_id

        return (get_user_by_id(user_id) or {}).get("team_id") or ""
    except Exception as exc:  # noqa: BLE001 - 用户表读不到按无团队降级
        logger.warning("[task_context] 读取用户失败 user_id=%s: %s", user_id, exc)
        return ""


def permitted_doc_ids_for(user_id: str, roles: list[str], team_id: str) -> list[str]:
    """这个用户能读哪些文档（无人值守任务用）。

    ⚠️ 权限层挂掉 ⇒ 降级为**仅公开文档**并 logger.error ——
      绝不能降级成"不过滤"（那等于把私有文档全放出去）。
    """
    if not user_id:
        return []
    try:
        from app.knowledge.ingestion.ingest import list_documents
        from app.permissions.retrieval_filter import compute_permitted_doc_ids
        from app.permissions.row_adapter import to_checkable_doc
        from app.rbac import resolve_user_permissions

        docs = [
            to_checkable_doc(d, context="tasks/task_context.py:permitted_doc_ids")
            for d in list_documents()
        ]
        return compute_permitted_doc_ids(
            docs,
            {
                "id": user_id,
                "roles": roles,
                "team_id": team_id,
                "permissions": resolve_user_permissions(roles),
            },
        )
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "[task_context] 计算 permitted_doc_ids 失败, 降级为仅公开文档: %s: %s",
            type(exc).__name__,
            exc,
        )
        try:
            from app.knowledge.ingestion.ingest import list_documents as _docs
            from app.permissions.retrieval_filter import public_fallback_doc_ids

            return public_fallback_doc_ids(_docs())
        except Exception:  # noqa: BLE001 - 连文档表都读不到: 零权限（严格侧）
            return []


def identity_for(task: dict) -> dict:
    """任务 ⇒ 身份上下文（角色 / 团队 / 检索范围）**一份**。

    ⭐ 三个下游（harness 的工作者、审批恢复、旧运行器）都从这里取 ⇒
      同一任务在任何路径上的检索范围都一致。
    """
    user_id = task.get("created_by") or ""
    roles = short_roles(user_id)
    team_id = team_of(user_id)
    # ⭐ S5 e2e 揪出的真缺陷：worker 的 RunScope 一直没带 `user_permissions`
    #   ⇒ ActionBus 的**权限闸**（`req.permission not in permissions`）把所有
    #   带权限码的领域写工具一律 DENIED（`equipment:operate` 被拒）⇒ 审批链
    #   永远不产生待批单、任务直接 DONE。这里把角色聚合出的权限码一并纳入
    #   身份上下文（与 `permitted_doc_ids_for` 同源：rbac.resolve_user_permissions）。
    try:
        from app.rbac import resolve_user_permissions

        user_permissions = sorted(resolve_user_permissions(roles))
    except Exception as exc:  # noqa: BLE001 - 权限层失败按"无权限"降级（fail-closed）
        logger.warning("[task_context] 解析用户权限失败 user_id=%s: %s", user_id, exc)
        user_permissions = []
    return {
        "user_id": user_id,
        "user_roles": roles,
        "team_id": team_id,
        "permitted_doc_ids": permitted_doc_ids_for(user_id, roles, team_id),
        "user_permissions": user_permissions,
    }
