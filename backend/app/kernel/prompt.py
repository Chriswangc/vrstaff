"""
================================================================
模块名: app/kernel/prompt.py
作用: 系统提示的**装配**（规约决策 6 的四段固定顺序）
================================================================
设计思路:
  1. ⭐ 装配顺序是**规定**的，不是"随便拼一段"：

        1. 身份提示   —— 主管取包级人设；员工按岗位渲染
        2. 提示条款   —— 每条条款的全文与它的条件
        3. 工具指引   —— 先检索后作答 / 引用来源编号 / 何时追问 / 何时转接
        4. 历史摘要   —— 早期轮次的压缩摘要 + 组织事实

     顺序有意义：身份决定"我是谁"，条款决定"必须遵守什么"，
     工具指引决定"怎么做"，摘要是"已经知道什么"。
     ⇒ 前一段是后一段的前提。

  2. ⭐ **每一步重建**（不是只在第一轮拼一次）：
     身份会在同一轮内切换（`transfer_to_employee`），
     条款的关键词兜底要看当前问题 ⇒ 提示必须是"当前这一步"的快照。

  3. ⚠️ 本模块**不许出现领域字面量**：全部来自包
     （守卫 `tests/kernel/test_no_domain_literals.py`）。
     连"先检索后作答"这种**方法论**提示也集中在这里，便于统一口径。
================================================================
"""

from __future__ import annotations

from app.packs.models import Employee, Pack

#: 工具使用指引（领域无关的方法论部分）。
TOOL_GUIDE = """\
## 工具使用指引
- 回答需要事实依据的问题前，先调用 `knowledge_search` 检索；不要凭印象作答。
- 检索结果里的 `[n]` 是**来源编号**：在答案里用 `[n]` 标注你引用了哪几条。
- 检索片段被截断或不足以回答时，用 `document_read` 读深同一文档的上下文。
- 需要看实体关系时用 `graph_query`（只读）。
- 问题表述含糊、缺少关键信息时，用 `ask_user` 追问一次，不要猜。
- 明确需要人工处理时，用 `transfer_to_human` 转接，并说明受理组与下一步。
- 工具调用有次数上限，触顶后请直接作答。"""

#: 转接岗位的指引（**只有包里声明了岗位时才出现** ——
#: 提示里提到一个不存在的工具，模型就会去调一个必然失败的工具）。
TRANSFER_EMPLOYEE_GUIDE = (
    "- 问题属于别的岗位的职责时，用 `transfer_to_employee` 转接"
    "（同一轮内切换身份，用户不需要重新提问）。"
)


def render_domain_tools(pack: Pack, employee: Employee | None) -> str:
    """第 1 段末：**可用的领域工具**（按身份裁剪，切片 2）。

    ⭐ 用户故事 28：「我想让**没绑定业务系统的岗位**如实说明它接不了哪类操作，
    而不是看起来什么都能做。」⇒ 没绑定时**明确写出来**，别让模型瞎猜。

    ⚠️ 三种情形要分清（混起来就会说错话）：
      · 包里**根本没有** server ⇒ 什么都不写（没东西可接，谈不上"接不了"）
      · 包里有 server、但这个岗位**没绑** ⇒ 写明"你接不了"（+ 转接建议）
      · 岗位**绑了** ⇒ 列出工具名
    """
    from app.kernel.pack_tools import build_domain_tools

    declared = bool(pack.mcp_servers or pack.builtin_tools)
    if not declared:
        return ""
    employee_id = employee.id if employee is not None else ""
    tools = build_domain_tools(pack, employee_id)
    if tools:
        names = "、".join(t.name for t in tools)
        return f"可用的领域工具：{names}"
    if employee is None:
        return ""
    return (
        "你没有绑定任何业务系统工具 —— 遇到需要操作系统、查内部数据或执行操作的请求时，"
        "如实说明你接不了，并把问题转接给能处理的岗位。"
    )


def render_identity(pack: Pack, employee: Employee | None) -> str:
    """第 1 段：身份提示。

    ⭐ 主管（`employee is None`）取**包级人设**；员工按岗位的
    名称/头衔/简介/职责/补充指令渲染 —— 岗位声明来自包，不来自 Python 代码。
    ⭐ 段末附「**可转接的岗位**」：模型要转接时必须知道转给谁
    （规约决策 7：转接目标来自岗位声明的 `handoff_to`，`chief` = 转回主管）。
    """
    lines: list[str] = []
    if employee is None:
        lines.append("## 身份\n" + (pack.persona.strip() or f"你是{pack.name}。"))
        targets = [e.id for e in pack.employees]
        if targets:
            lines.append(
                "可转接的岗位（转接后由该岗位继续回答）："
                + "、".join(f"{e.id}（{e.name}）" for e in pack.employees)
            )
        domain = render_domain_tools(pack, None)
        if domain:
            lines.append(domain)
        return "\n\n".join(lines)

    lines.append("## 身份\n" + f"你现在是 **{employee.name}**（{employee.title or '专员'}）。")
    if employee.description:
        lines.append(employee.description.strip())
    if employee.duties:
        duties = "\n".join(f"- {d}" for d in employee.duties)
        lines.append("职责：\n" + duties)
    if employee.instructions:
        lines.append(employee.instructions.strip())
    allowed = list(employee.handoff_to)
    if allowed:
        rendered = []
        for target in allowed:
            if target == "chief":
                rendered.append("chief（主管）")
                continue
            found = next((e for e in pack.employees if e.id == target), None)
            if found is None:
                # ⚠️ 包内不存在的 id **不列进提示** —— 列了模型就会去调一个
                #   必然被拒的目标（工具会以 `[TOOL_ERROR]` 拒掉）。
                continue
            rendered.append(f"{target}（{found.name}）")
        if rendered:
            lines.append("可转接的岗位：" + "、".join(rendered))
    domain = render_domain_tools(pack, employee)
    if domain:
        lines.append(domain)
    return "\n\n".join(lines)


def render_notices(pack: Pack, question: str = "") -> str:
    """第 2 段：提示条款（全文 + 条件）。

    ⭐ 条件条款在这里写的是**自然语言条件**（期望模型自己附上），
    合规层还有一层关键词兜底（`app/kernel/safety.py`）——
    两层保证是规约决策 19 的要求。
    """
    if not pack.safety.notices:
        return ""
    lines = ["## 提示条款"]
    for notice in pack.safety.notices:
        text = notice.text.strip()
        if notice.always:
            lines.append(f"- （每条回答都要带）{text}")
        else:
            cond = notice.when.strip() or (
                "命中关键词：" + "、".join(notice.keywords) if notice.keywords else ""
            )
            lines.append(f"- （条件：{cond}）{text}")
    return "\n".join(lines)


def render_transfer(pack: Pack) -> str:
    """转人工受理组（来自包）。"""
    transfer = pack.safety.transfer
    if not transfer.groups and not transfer.hotline:
        return ""
    lines = ["## 转人工受理"]
    for group in transfer.groups:
        lines.append(f"- {group.id}：{group.name}" + (f"（{group.when}）" if group.when else ""))
    if transfer.hotline:
        lines.append(f"- 热线：{transfer.hotline}")
    if transfer.hours:
        lines.append(f"- 工作时间：{transfer.hours}")
    return "\n".join(lines)


def render_context(history_summary: str = "", org_facts: str = "") -> str:
    """第 4 段：历史摘要与组织事实。"""
    parts: list[str] = []
    if history_summary.strip():
        parts.append("## 之前对话的摘要\n" + history_summary.strip())
    if org_facts.strip():
        parts.append("## 已沉淀的组织事实\n" + org_facts.strip())
    return "\n\n".join(parts)


def build_system_prompt(
    pack: Pack,
    *,
    employee: Employee | None = None,
    question: str = "",
    history_summary: str = "",
    org_facts: str = "",
    extra: str = "",
) -> str:
    """装配完整系统提示。

    :param pack: 当前激活的领域包
    :param employee: 当前身份（None = 主管）
    :param question: 本轮用户问题（写进提示，便于模型判断条款条件）
    :param history_summary: 早期轮次的压缩摘要
    :param org_facts: 组织级事实记忆
    :param extra: 额外追加段（如预算触顶提示）
    """
    blocks: list[str] = [render_identity(pack, employee)]
    notices = render_notices(pack, question)
    if notices:
        blocks.append(notices)
    tool_guide = TOOL_GUIDE
    if pack.employees:
        tool_guide = tool_guide + "\n" + TRANSFER_EMPLOYEE_GUIDE
    blocks.append(tool_guide)
    transfer = render_transfer(pack)
    if transfer:
        blocks.append(transfer)
    ctx = render_context(history_summary, org_facts)
    if ctx:
        blocks.append(ctx)
    if extra.strip():
        blocks.append(extra.strip())
    return "\n\n".join(b for b in blocks if b.strip())


def find_employee(pack: Pack, employee_id: str) -> Employee | None:
    """按 id 找包里的岗位（找不到返回 None ⇒ 按主管处理）。

    ⚠️ 找不到**不报错**：身份档是运行期状态，可能指向一个已下线的岗位；
       那时按主管作答比崩掉整轮对话好。
    """
    if not employee_id:
        return None
    for emp in pack.employees:
        if emp.id == employee_id:
            return emp
    return None
