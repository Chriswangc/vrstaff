"""
================================================================
模块名: app/api/workflows.py
作用: **自定义工作流**定义的 REST 面 —— 列 / 建 / 改 / 停启用 / 删
级别: 数字员工 · 自定义工作流模式
对应测试: tests/tasks/test_workflow_guard.py

设计思路:
  1. ⭐ 为什么单独一个 router 而不是塞进 api/tasks.py:
     工作流**定义**是一等资源（它有自己的生命周期与权限码 `workflow:manage`）,
     而任务只是**引用**它 ⇒ 两条生命周期分开, 权限也分开。
  2. ⭐ 权限三件套:
     · 读（列）⇒ `task:read`（与任务台同口径: 能看任务就能看可用的工作流）;
     · 写（建/改/停用/删）⇒ **新权限码** `workflow:manage`（admin + editor）;
     · 审批权不动（仍只归 admin）⇒ 执行/审批分离的安全属性不变。
  3. ⭐ **按包隔离**: 任务库是**全局单库**（切片 5 起是 PostgreSQL,
     连接串在 `settings.PG_DSN`）,
     所以工作流定义自带 `pack_id` ⇒ 列表只给当前激活包的, 跨包读写一律 404
     （不泄露"别的包有没有这个 id"）。
  4. ⭐ 删除保护: 被**任何任务引用过**的工作流只能停用, 不能硬删 ⇒
     审计链（"这个任务当时用了哪个工作流"）不断。
================================================================
"""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import UserContext, require_permission
from app.tasks import repo
from app.tasks.workflow import (
    MAX_WORKFLOW_DESCRIPTION_CHARS,
    MAX_WORKFLOW_NAME_CHARS,
    MAX_WORKFLOW_STEP_ACCEPTANCE_CHARS,
    MAX_WORKFLOW_STEP_INSTRUCTIONS_CHARS,
    MAX_WORKFLOW_STEP_TITLE_CHARS,
    WorkflowDef,
    defn_from_row,
    validate_workflow,
)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


# ============================================================
# 请求模型
# ============================================================


class WorkflowStepInput(BaseModel):
    index: int | None = Field(default=None, description="序号（缺省按位置编号）")
    title: str = Field(default="", max_length=MAX_WORKFLOW_STEP_TITLE_CHARS)
    acceptance: str = Field(default="", max_length=MAX_WORKFLOW_STEP_ACCEPTANCE_CHARS)
    instructions: str = Field(default="", max_length=MAX_WORKFLOW_STEP_INSTRUCTIONS_CHARS)


class WorkflowInput(BaseModel):
    name: str = Field(max_length=MAX_WORKFLOW_NAME_CHARS, description="工作流名称")
    description: str = Field(default="", max_length=MAX_WORKFLOW_DESCRIPTION_CHARS)
    default_employee_id: str = Field(default="", description="默认执行员工（可覆盖）")
    steps: list[WorkflowStepInput] = Field(default_factory=list)


class WorkflowActiveInput(BaseModel):
    active: bool = Field(description="True=启用 / False=停用")


# ============================================================
# 内部工具
# ============================================================


def _active_pack_id() -> str:
    from app.packs.runtime import active_pack_id

    return active_pack_id()


def _to_def(row: dict) -> WorkflowDef:
    """库行 → 定义对象（**唯一口径**在 `app/tasks/workflow.py::defn_from_row`）。"""
    return defn_from_row(row)


def _public(defn: WorkflowDef) -> dict:
    """对外形态（**不带** pack_id —— 界面不需要, 也不该推断别的包的事）。"""
    data = defn.to_dict()
    data.pop("pack_id", None)
    return data


def _load_for_write(workflow_id: str, *, pack_id: str) -> dict:
    """按 id 取一条**属于当前包**的工作流（不存在 / 跨包 ⇒ 404）。"""
    row = repo.get_workflow(workflow_id)
    if row is None or (row.get("pack_id") or "") != pack_id:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return row


# ============================================================
# 端点
# ============================================================


@router.get("")
def list_workflows(
    user: UserContext = Depends(require_permission("task:read")),
) -> dict:
    """列当前激活包的工作流定义（含已停用的 —— 管理页要显示"已停用"）。"""
    repo.ensure_schema()
    pack_id = _active_pack_id()
    rows = repo.list_workflows(pack_id)
    workflows = [_public(_to_def(r)) for r in rows]
    return {"workflows": workflows, "total": len(workflows)}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_workflow(
    body: WorkflowInput,
    user: UserContext = Depends(require_permission("workflow:manage")),
) -> dict:
    """建一条工作流定义（步骤必须是合法的线性步骤清单）。"""
    repo.ensure_schema()
    pack_id = _active_pack_id()
    workflow_id = f"wf_{uuid.uuid4().hex[:16]}"
    raw = {
        "name": body.name,
        "description": body.description,
        "default_employee_id": body.default_employee_id,
        "steps": [s.model_dump() for s in body.steps],
    }
    defn, problems = validate_workflow(raw, pack_id=pack_id, workflow_id=workflow_id)
    if defn is None:
        raise HTTPException(
            status_code=422,
            detail={"message": "工作流定义不合法", "problems": problems},
        )
    repo.create_workflow(
        workflow_id=workflow_id,
        pack_id=pack_id,
        name=defn.name,
        description=defn.description,
        steps_json=json.dumps(defn.to_dict()["steps"], ensure_ascii=False),
        default_employee_id=defn.default_employee_id,
        created_by=user.id,
    )
    return _public(defn)


@router.put("/{workflow_id}")
def update_workflow(
    workflow_id: str,
    body: WorkflowInput,
    user: UserContext = Depends(require_permission("workflow:manage")),
) -> dict:
    """编辑一条工作流定义（`version` +1）。

    ⭐ 已建任务**不受影响**: 任务持有的是建任务那一刻的**快照**。
    """
    repo.ensure_schema()
    pack_id = _active_pack_id()
    row = _load_for_write(workflow_id, pack_id=pack_id)
    raw = {
        "name": body.name,
        "description": body.description,
        "default_employee_id": body.default_employee_id,
        "steps": [s.model_dump() for s in body.steps],
    }
    defn, problems = validate_workflow(raw, pack_id=pack_id, version=int(row.get("version") or 1) + 1)
    if defn is None:
        raise HTTPException(
            status_code=422,
            detail={"message": "工作流定义不合法", "problems": problems},
        )
    repo.update_workflow(
        workflow_id,
        name=defn.name,
        description=defn.description,
        steps_json=json.dumps(defn.to_dict()["steps"], ensure_ascii=False),
        default_employee_id=defn.default_employee_id,
    )
    fresh = repo.get_workflow(workflow_id) or {}
    return _public(_to_def(fresh))


@router.patch("/{workflow_id}")
def set_workflow_active(
    workflow_id: str,
    body: WorkflowActiveInput,
    user: UserContext = Depends(require_permission("workflow:manage")),
) -> dict:
    """停用 / 启用。

    ⭐ 停用只影响「新建任务时能不能选」; 已建/在跑的任务靠快照, 不受影响。
    """
    repo.ensure_schema()
    pack_id = _active_pack_id()
    row = _load_for_write(workflow_id, pack_id=pack_id)
    repo.set_workflow_active(workflow_id, body.active)
    fresh = repo.get_workflow(workflow_id) or row
    return _public(_to_def(fresh))


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workflow(
    workflow_id: str,
    user: UserContext = Depends(require_permission("workflow:manage")),
) -> None:
    """删一条工作流。

    ⚠️ **被任务引用过的不许硬删**（409）⇒ 只能停用。
    理由: 审计链"这个任务当时用了哪个工作流"不能断。
    """
    repo.ensure_schema()
    pack_id = _active_pack_id()
    _load_for_write(workflow_id, pack_id=pack_id)
    used = repo.count_tasks_using_workflow(workflow_id)
    if used:
        raise HTTPException(
            status_code=409,
            detail=f"该工作流已被 {used} 个任务引用, 只能停用不能删除",
        )
    repo.delete_workflow(workflow_id)
    return None


# ============================================================
# 自检（python -m app.api.workflows）
# ============================================================


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory(prefix="vrstaff_workflows_") as tmp:
        with repo.using_db(str(Path(tmp) / "workflows.db")):
            repo.ensure_schema()
            wid = repo.create_workflow(
                workflow_id="wf_selfcheck",
                # ⚠️ 这里**不能**写某个真实包名（领域字面量守卫会红：
                #   「换一个垂类不改产品代码」是产品代码的硬不变量）
                pack_id="demo_pack",
                name="自检工作流",
                steps_json=json.dumps(
                    [{"index": 1, "title": "第一步", "acceptance": "做完"}]
                ),
            )
            got = repo.get_workflow(wid)
            assert got and got["name"] == "自检工作流", got
            assert repo.count_tasks_using_workflow(wid) == 0
            print("OK", {"workflow_id": wid, "columns": len(got)})
