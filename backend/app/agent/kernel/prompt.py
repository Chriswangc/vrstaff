"""
================================================================
模块名: app/agent/kernel/prompt.py
作用: 系统提示的**装配**（身份 → 条款 → 工具指引 → 摘要，四段固定顺序）
================================================================
设计思路:
  1. ⭐ 每个 agent（主管 / 专家）按自己的声明渲染身份段：主管用 persona +
     can_dispatch 白名单；专家用名称/头衔/职责/补充指令。
  2. ⭐ 每一步重建（不是只在第一轮拼一次）：条款的关键词兜底要看当前问题，
     委派预算触顶等额外段也按当前步注入。
  3. ⚠️ 本模块不许出现领域字面量：全部来自包（守卫 test_domain_literal_scan）。
================================================================
"""

from __future__ import annotations

from app.packs.models import AgentSpec, Pack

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

#: 主管的分派指引（只有主管且声明了可委派专家时才出现）。
DISPATCH_GUIDE = (
    "- 需要专家协助时，用 `dispatch_to_agent(agent_id, task)` 把子任务分派给"
    "可委派的专家（专家在独立上下文里执行并过自己的合规层），再把结果汇总到你的答案里。"
)


def render_domain_tools(pack: Pack, agent: AgentSpec | None) -> str:
    """第 1 段末：**可用的领域工具**（按智能体声明裁剪）。"""
    from app.agent.tools.pack_tools import build_domain_tools

    declared = bool(pack.mcp_servers or pack.builtin_tools)
    if not declared:
        return ""
    agent_id = agent.id if agent is not None else ""
    tools = build_domain_tools(pack, agent_id)
    if tools:
        names = "、".join(t.name for t in tools)
        return f"可用的领域工具：{names}"
    if agent is None:
        return ""
    return (
        "你没有绑定任何业务系统工具 —— 遇到需要操作系统、查内部数据或执行操作的请求时，"
        "如实说明你接不了，并把问题转交主管或转人工。"
    )


def render_identity(pack: Pack, agent: AgentSpec | None) -> str:
    """第 1 段：身份提示。"""
    lines: list[str] = []
    if agent is None:
        lines.append("## 身份\n" + (pack.persona.strip() or f"你是{pack.name}。"))
        return "\n\n".join(lines)

    persona = (agent.persona or "").strip()
    if not persona and agent.role == "supervisor":
        persona = pack.persona.strip()
    if persona:
        lines.append("## 身份\n" + persona)
    else:
        lines.append(
            "## 身份\n"
            + f"你现在是 **{agent.name}**（{agent.title or '专员'}）。"
        )
    if agent.description:
        lines.append(agent.description.strip())
    if agent.duties:
        duties = "\n".join(f"- {d}" for d in agent.duties)
        lines.append("职责：\n" + duties)
    if agent.instructions:
        lines.append(agent.instructions.strip())

    if agent.role == "supervisor" and agent.can_dispatch:
        rendered = []
        for target in agent.can_dispatch:
            found = pack.agent(target)
            if found is None:
                continue
            rendered.append(f"{target}（{found.name}）")
        if rendered:
            lines.append("可委派的专家：" + "、".join(rendered))
    domain = render_domain_tools(pack, agent)
    if domain:
        lines.append(domain)
    return "\n\n".join(lines)


def render_notices(pack: Pack, question: str = "") -> str:
    """第 2 段：提示条款（全文 + 条件）。

    question 命中某条条件条款的关键词时标注「（本轮命中）」，提示模型优先按该条
    处置；未命中也要保留条款全文（条件条款由合规层/出口校验按需追加）。
    """
    if not pack.safety.notices:
        return ""
    q = (question or "").strip()
    lines = ["## 提示条款"]
    for notice in pack.safety.notices:
        text = notice.text.strip()
        if notice.always:
            lines.append(f"- （每条回答都要带）{text}")
            continue
        keywords = [str(k) for k in (notice.keywords or ()) if str(k)]
        hit = bool(q and keywords and any(k in q for k in keywords))
        cond = notice.when.strip() or (
            "命中关键词：" + "、".join(keywords) if keywords else ""
        )
        lines.append(f"- （条件：{cond}）{text}" + ("（本轮命中）" if hit else ""))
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


def render_context(history_summary: str = "") -> str:
    """第 4 段：历史摘要。"""
    if history_summary.strip():
        return "## 之前对话的摘要\n" + history_summary.strip()
    return ""


def build_system_prompt(
    pack: Pack,
    *,
    agent: AgentSpec | None = None,
    question: str = "",
    history_summary: str = "",
    extra: str = "",
    ask_user_enabled: bool = True,
) -> str:
    """装配完整系统提示。"""
    blocks: list[str] = [render_identity(pack, agent)]
    notices = render_notices(pack, question)
    if notices:
        blocks.append(notices)
    tool_guide = TOOL_GUIDE
    if not ask_user_enabled:
        # 无人值守（任务工作者 / 专家子任务）：不绑定 ask_user ⇒ 指引里也不提它
        tool_guide = "\n".join(
            line for line in tool_guide.splitlines() if "`ask_user`" not in line
        )
    if agent is not None and agent.role == "supervisor" and agent.can_dispatch:
        tool_guide = tool_guide + "\n" + DISPATCH_GUIDE
    blocks.append(tool_guide)
    transfer = render_transfer(pack)
    if transfer:
        blocks.append(transfer)
    ctx = render_context(history_summary)
    if ctx:
        blocks.append(ctx)
    if extra.strip():
        blocks.append(extra.strip())
    return "\n\n".join(b for b in blocks if b.strip())


def find_agent(pack: Pack, agent_id: str) -> AgentSpec | None:
    """按 id 找智能体；空 id / 找不到 ⇒ 返回主管（找不到主管再取第一个）。"""
    if agent_id:
        found = pack.agent(agent_id)
        if found is not None:
            return found
    return pack.supervisor_agent


#: 旧名保留（只读别名，减少调用方改动面；语义等同 find_agent）
find_employee = find_agent
