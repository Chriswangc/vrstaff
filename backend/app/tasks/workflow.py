"""
================================================================
模块名: app/tasks/workflow.py
作用: **自定义工作流**的纯函数内核 —— 定义校验、定义→计划、快照↔计划
级别: 数字员工 · 自定义工作流模式
设计思路:
  1. ⭐ 为什么单独一个模块、且**不 import repo / LLM**:
     与 `harness.py` 同族纪律 —— 「工作流定义合不合法」「快照能不能物化成
     计划」是**规则**, 规则必须是纯数据进纯数据出 ⇒ 可以脱离数据库与模型
     穷举证明。落库与路由在 `repo.py` / `api/workflows.py`。
  2. ⭐ 为什么**复用** `harness.validate_plan` 而不是另立一套校验:
     运行期计划有四条硬判据（每步非空验收标准 / 序号唯一且递增 / 状态在
     四值白名单 / 步数 ≤ MAX_STEPS）⇒ 工作流步骤若另立一套校验, 就会
     出现「工作流能存进去、但跑起来被判非法」的错位。
     ⇒ 定义先拼成 plan_raw 交给 `validate_plan`, 再把 instructions 挂回去。
  3. ⭐ 为什么有「快照」这层:
     建任务那一刻把步骤**冻结**进任务行 ⇒ 之后编辑/停用工作流都不会
     让在跑任务或已建任务的步骤漂移（与「每步落库可续跑」同一条纪律）。
  4. ⚠️ 步数上限**共用** `harness.MAX_STEPS`（决策 32 的 10 步）——
     人工编排与 LLM 出计划**同一把尺子**, 不搞第二套预算语义。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from app.tasks.harness import MAX_STEPS, STEP_PENDING, Plan, Step, validate_plan

# ============================================================
# 长度上限（入口收敛，不截断 —— 超了直接报错，不悄悄改语义）
# ============================================================

MAX_WORKFLOW_NAME_CHARS = 120
MAX_WORKFLOW_DESCRIPTION_CHARS = 1000
MAX_WORKFLOW_STEP_TITLE_CHARS = 200
MAX_WORKFLOW_STEP_ACCEPTANCE_CHARS = 2000
MAX_WORKFLOW_STEP_INSTRUCTIONS_CHARS = 2000


@dataclass(frozen=True)
class WorkflowDef:
    """一份**工作流定义**（用户自己编的步骤清单）。

    ⭐ 与 `harness.Plan` 的关系:
      · 定义 = **模板**（步骤全 pending、还没有执行痕迹）;
      · 计划 = 一次执行里的步骤（含状态 / 摘要 / 笔记 / 产物）。
      ⇒ 两者**共用** `Step` 结构（定义多一个 `instructions` 字段），
        差别只在「有没有执行痕迹」。
    """

    workflow_id: str
    pack_id: str
    name: str
    description: str = ""
    steps: tuple[Step, ...] = ()
    default_employee_id: str = ""
    version: int = 1
    active: bool = True

    def to_dict(self) -> dict:
        """落库形态（`workflows.steps_json` 里的一段 / API 响应）。"""
        return {
            "workflow_id": self.workflow_id,
            "pack_id": self.pack_id,
            "name": self.name,
            "description": self.description,
            "steps": [
                {
                    "index": s.index,
                    "title": s.title,
                    "acceptance": s.acceptance,
                    "instructions": s.instructions,
                }
                for s in self.steps
            ],
            "default_employee_id": self.default_employee_id,
            "version": self.version,
            "active": self.active,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> WorkflowDef:
        """从落库形态还原（字段缺失 ⇒ 空值，不抛 —— 坏数据不该把列表页带崩）。"""
        steps_raw = raw.get("steps")
        steps: list[Step] = []
        if isinstance(steps_raw, Sequence) and not isinstance(steps_raw, (str, bytes)):
            for i, s in enumerate(steps_raw):
                if not isinstance(s, Mapping):
                    continue
                steps.append(
                    Step(
                        index=int(s.get("index") or (i + 1)),
                        title=str(s.get("title") or ""),
                        acceptance=str(s.get("acceptance") or ""),
                        instructions=str(s.get("instructions") or ""),
                    )
                )
        return cls(
            workflow_id=str(raw.get("workflow_id") or ""),
            pack_id=str(raw.get("pack_id") or ""),
            name=str(raw.get("name") or ""),
            description=str(raw.get("description") or ""),
            steps=tuple(steps),
            default_employee_id=str(raw.get("default_employee_id") or ""),
            version=int(raw.get("version") or 1),
            active=bool(raw.get("active", True)),
        )


# ============================================================
# 判据 1：定义校验（复用 validate_plan 的四条硬判据）
# ============================================================


def validate_workflow(
    raw: Any,
    *,
    workflow_id: str = "",
    pack_id: str = "",
    version: int = 1,
    active: bool = True,
    max_steps: int = MAX_STEPS,
) -> tuple[WorkflowDef | None, list[str]]:
    """校验一份工作流定义。

    :returns: (合法定义 | None, 问题清单)
      ⭐ 问题清单**逐条**给 ⇒ API 层可以直接回给用户改哪一条。

    校验六件事:
      ① 结构: `steps` 必须是列表;
      ② 步数: 1..`max_steps`（与自动计划共用 `MAX_STEPS`）;
      ③ 每步: 标题 + **非空验收标准**（`validate_plan` 的硬判据）+ 长度上限;
      ④ 序号: 给了就用（重复 / 乱序 ⇒ 拒绝）；没给 ⇒ 按位置自动编号;
      ⑤ 名称: 非空 + 长度上限;
      ⑥ 归属: `pack_id` 非空（工作流按包隔离）。
    """
    problems: list[str] = []
    if not isinstance(raw, Mapping):
        return None, [f"工作流不是对象: {type(raw).__name__}"]

    name = str(raw.get("name") or "").strip()
    if not name:
        problems.append("工作流名称不能为空")
    elif len(name) > MAX_WORKFLOW_NAME_CHARS:
        problems.append(f"工作流名称超过上限 {MAX_WORKFLOW_NAME_CHARS} 字")

    description = str(raw.get("description") or "")
    if len(description) > MAX_WORKFLOW_DESCRIPTION_CHARS:
        problems.append(f"工作流描述超过上限 {MAX_WORKFLOW_DESCRIPTION_CHARS} 字")

    owner_pack = str(pack_id or raw.get("pack_id") or "").strip()
    if not owner_pack:
        problems.append("工作流必须归属一个领域包（pack_id）")

    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, Sequence) or isinstance(steps_raw, (str, bytes)):
        return None, problems + ["工作流里没有 steps 列表"]
    if not steps_raw:
        problems.append("工作流一步都没有")

    # ---- 拼成 plan_raw 交给 validate_plan（唯一硬判据口径）----
    plan_raw: dict[str, Any] = {"steps": []}
    instructions_by_index: dict[int, str] = {}
    for i, s in enumerate(steps_raw):
        if not isinstance(s, Mapping):
            problems.append(f"第 {i + 1} 步不是对象")
            continue
        title = str(s.get("title") or "").strip()
        acceptance = str(s.get("acceptance") or "").strip()
        instructions = str(s.get("instructions") or "")
        if len(title) > MAX_WORKFLOW_STEP_TITLE_CHARS:
            problems.append(f"第 {i + 1} 步标题超过上限 {MAX_WORKFLOW_STEP_TITLE_CHARS} 字")
        if len(acceptance) > MAX_WORKFLOW_STEP_ACCEPTANCE_CHARS:
            problems.append(
                f"第 {i + 1} 步验收标准超过上限 {MAX_WORKFLOW_STEP_ACCEPTANCE_CHARS} 字"
            )
        if len(instructions) > MAX_WORKFLOW_STEP_INSTRUCTIONS_CHARS:
            problems.append(
                f"第 {i + 1} 步执行说明超过上限 {MAX_WORKFLOW_STEP_INSTRUCTIONS_CHARS} 字"
            )
        raw_index = s.get("index")
        index = (
            int(raw_index)
            if isinstance(raw_index, int) and not isinstance(raw_index, bool)
            else i + 1
        )
        plan_raw["steps"].append(
            {"index": index, "title": title, "acceptance": acceptance}
        )
        instructions_by_index[index] = instructions

    plan, plan_problems = validate_plan(plan_raw, max_steps=max_steps)
    problems.extend(plan_problems)
    if problems or plan is None:
        return None, problems

    steps = tuple(
        replace(s, instructions=instructions_by_index.get(s.index, "")) for s in plan.steps
    )
    return (
        WorkflowDef(
            workflow_id=str(workflow_id or raw.get("workflow_id") or ""),
            pack_id=owner_pack,
            name=name,
            description=description,
            steps=steps,
            default_employee_id=str(raw.get("default_employee_id") or ""),
            version=int(version or 1),
            active=bool(active),
        ),
        [],
    )


# ============================================================
# 判据 2：定义 → 计划（唯一的物化点）
# ============================================================


def defn_from_row(row: Mapping[str, Any]) -> WorkflowDef:
    """库行（`workflows` 表）→ 定义对象。

    ⭐ `steps_json` 是**坏 JSON** ⇒ 步骤为空, **不抛** ——
      列表页不该被一行坏数据带崩（读侧的坏数据不该炸读侧）。
      ⚠️ 但「读出来是空的」与「本来就没步骤」在界面上必须**区分**
        ⇒ 界面层按 `steps` 为空 + `active` 等字段如实显示, 不编故事。
    """
    try:
        steps = json.loads(row.get("steps_json") or "[]")
    except (TypeError, ValueError):
        steps = []
    if not isinstance(steps, list):
        steps = []
    return WorkflowDef.from_dict(
        {
            "workflow_id": row.get("workflow_id"),
            "pack_id": row.get("pack_id"),
            "name": row.get("name"),
            "description": row.get("description"),
            "steps": steps,
            "default_employee_id": row.get("default_employee_id"),
            "version": row.get("version"),
            "active": bool(row.get("active", True)),
        }
    )


def plan_from_workflow(defn: WorkflowDef) -> Plan:
    """工作流定义 → 运行期计划（所有步骤 pending）。

    ⭐ 与 `harness.validate_plan` 产出的计划**同形** ⇒ 执行期（工作者 /
    验收 / 续跑 / 审批分叉）**一行都不用改**。
    """
    return Plan(
        steps=tuple(
            replace(s, status=STEP_PENDING, summary="", notes=(), artifacts=())
            for s in defn.steps
        )
    )


# ============================================================
# 判据 3：快照（建任务时冻结）
# ============================================================


def snapshot_of(defn: WorkflowDef) -> dict:
    """定义 → 任务快照（落在 `tasks.workflow_snapshot_json`）。

    ⭐ 快照里带 `workflow_id` + `version` ⇒ 事后能查「这个任务当时用的是
    哪个工作流的第几版」，即使那个工作流后来被改了或删了。
    """
    return {
        "workflow_id": defn.workflow_id,
        "workflow_version": defn.version,
        "workflow_name": defn.name,
        "pack_id": defn.pack_id,
        "steps": [
            {
                "index": s.index,
                "title": s.title,
                "acceptance": s.acceptance,
                "instructions": s.instructions,
            }
            for s in defn.steps
        ],
    }


def plan_from_snapshot(raw: Any) -> tuple[Plan | None, list[str]]:
    """快照 → 计划（执行期物化）。

    ⭐ 校验口径与定义**完全一致**（都走 `validate_plan`）⇒ 快照损坏时
    任务失败并写明原因，而不是「带着半个计划往下跑」。
    """
    if not isinstance(raw, Mapping):
        return None, [f"工作流快照不是对象: {type(raw).__name__}"]
    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, Sequence) or isinstance(steps_raw, (str, bytes)):
        return None, ["工作流快照里没有 steps 列表"]
    plan_raw: dict[str, Any] = {"steps": []}
    instructions_by_index: dict[int, str] = {}
    for i, s in enumerate(steps_raw):
        if not isinstance(s, Mapping):
            continue
        index = int(s.get("index") or (i + 1))
        plan_raw["steps"].append(
            {
                "index": index,
                "title": str(s.get("title") or ""),
                "acceptance": str(s.get("acceptance") or ""),
            }
        )
        instructions_by_index[index] = str(s.get("instructions") or "")
    plan, problems = validate_plan(plan_raw, max_steps=MAX_STEPS)
    if problems or plan is None:
        return None, problems
    steps = tuple(
        replace(s, instructions=instructions_by_index.get(s.index, "")) for s in plan.steps
    )
    return Plan(steps=steps), []
