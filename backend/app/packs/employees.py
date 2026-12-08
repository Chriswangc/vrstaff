"""
================================================================
模块名: app/packs/employees.py
作用: **当前领域包**里的岗位 → 名册视图（只读派生）
================================================================
设计思路:
  1. ⭐ 真相源只有一处: **领域包**（`packs/<id>/pack.yaml` 的 `employees:`）。
     旧实现有第二份（`app/domain/employees.py` + `app/domain/employees_profiles/`
     —— 6 个 Python 岗位档案），与包里的岗位声明**并存** ⇒ 同一件事两个真相源，
     改一边另一边静默过期（项目纪律：口径单一真相源）。

  2. 为什么放在 `app/packs/` 而不是 `app/domain/`:
     岗位是**领域声明**，不是代码结构。领域包已经在 `packs/models.py::Employee`
     里声明了岗位（id / name / title / description / duties / instructions /
     handoff_to）⇒ 这里只做「包 → 名册视图」的派生，不新增任何数据。

  3. ⚠️ `node` / `intent` 两个旧字段**已退役**:
     它们指向旧编排的「员工图节点」与「意图」—— 旧编排（app/graph/、app/agents/）
     删除后这两个概念不存在了（规约决策 10：意图与角色不再是概念）。
     ⇒ 字段保留为空串，只为不破坏名册接口的**载荷形状**（前端按固定字段读）。

  4. 失败即抛: 包加载失败 = 进程起不来（ADR-0006），本模块不吞异常。
================================================================
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.packs.runtime import get_active_pack


@dataclass(frozen=True)
class EmployeeView:
    """名册视图里的一个岗位（从包派生）。"""

    employee_id: str
    display_name: str
    title: str = ""
    description: str = ""
    #: 头像键（前端映射到手绘 SVG；认不出走 identicon 兜底）。
    avatar: str = ""
    #: 岗位职责（"这个人负责办什么"）。**不是** capabilities（那是绑了哪些 MCP server）。
    duties: tuple[str, ...] = ()
    #: 可转交的岗位 id。
    handoff_targets: tuple[str, ...] = ()
    #: ⭐ 旧编排的「员工图节点」—— 已退役（内核没有员工节点），恒为空串。
    node: str = ""
    #: ⭐ 旧编排的「员工确定性意图」—— 已退役（意图不再是概念），恒为空串。
    intent: str = ""
    #: 员工级风险覆盖（收紧）。包不声明 ⇒ 空（基线风险档由 extensions 决定）。
    risk_overrides: dict = field(default_factory=dict)


def load_employees() -> dict[str, EmployeeView]:
    """当前包声明的全部岗位 → `{employee_id: EmployeeView}`。

    ⭐ 顺序 = **包清单里的声明顺序**（不是模块发现序）⇒ 跨环境稳定
    （前端侧栏与名册卡都按这个顺序渲染，顺序漂了会让同一个人排在两处不同位置）。
    """
    pack = get_active_pack()
    out: dict[str, EmployeeView] = {}
    for emp in pack.employees:
        out[emp.id] = EmployeeView(
            employee_id=emp.id,
            display_name=emp.name or emp.id,
            title=emp.title,
            description=emp.description,
            avatar=emp.id,
            duties=tuple(emp.duties),
            handoff_targets=tuple(emp.handoff_to),
        )
    return out
