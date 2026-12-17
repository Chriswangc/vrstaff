"""
================================================================
模块名: app/agent/tools/builtin.py
作用: 内核内置工具（**领域无关**）与按需绑定
================================================================
设计思路:
  1. ⭐ 六个内置工具（切片 1 绑定其中五个；`transfer_to_employee` 属切片 2）：

        | 工具 | 用途 | 何时绑定 |
        |---|---|---|
        | `knowledge_search` | 检索文档 | 恒有 |
        | `document_read` | 分页读深 | 恒有 |
        | `graph_query` | 只读查图谱 | 包声明了图谱才有 |
        | `ask_user` | 向用户追问（触发中断） | 仅对话 |
        | `transfer_to_human` | 转人工 | 恒有 |
        | `dispatch_to_agent` | 委派给专家子智能体（主管专用） | **主管且声明了 can_dispatch** |

  2. ⭐ **检索范围在构造期闭包注入**（ADR-0001/ADR-0002）：
     `permitted_doc_ids` **不出现在 args_schema 里** ⇒ 模型既看不到也填不了。
     安全性来自结构，不来自"记得别填"。

  3. ⭐ 工具描述写清四件事（规约决策 29）：何时用、怎么用、返回什么格式、出错怎么办。
     描述是模型唯一的使用说明 ⇒ 描述含糊 = 模型乱调工具。

  4. ⚠️ 工具**不直接改 state**：工具只返回文本 + 副作用（转人工、追问），
     由 `tools` 节点把结果翻译成 state 更新。
     ⇒ 工具可以被单独测（不需要图），也可以被复用。
================================================================
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.packs.models import Pack

#: 构造后**不可改写**的字段（scope 快照的边界，见 `ToolContext`）。
#:
#: ⚠️ `last_search` **不在**这张表里 —— 工具要往它写检索结果，
#:   由 `tools` 节点读出并回填 state。
_FROZEN_SCOPE_FIELDS = frozenset(
    {
        "pack",
        "permitted_doc_ids",
        "user_id",
        "user_roles",
        "team_id",
        "ask_user_enabled",
        "graph_enabled",
        "transfer_count",
        "max_transfers",
        "agent_id",
        "delegation_depth",
        "delegation_count",
        "max_delegations",
        "permissions",
    }
)


@dataclass
class ToolContext:
    """构造工具所需的上下文（**闭包注入**，不是模型可填参数）。

    ⭐⭐ **scope 是构造期快照**（沿用旧诊断工具的契约）：
      构造之后，检索范围/用户身份这些字段**不可改写**，工具执行期间
      看到的范围，就是派发那一刻的范围。

      为什么必须冻结（而不是"大家小心别改"）：
      · 活引用的症状是**静默越权** —— 中途有一行代码把
        `ctx.permitted_doc_ids` 放宽了，检索照常返回、界面一切正常，
        而"谁在什么时候被授权看哪篇文档"这条链在日志里断了。
      · 旧实现靠**快照**保证这一点；切片 1 换成活引用后，契约不再由
        代码保证，只剩"目前没人改"这种运气。
      ⇒ 这里用**构造期拷贝 + 冻结**把契约找回来（守卫：
        `tests/kernel/test_tool_context_snapshot_guard.py`）。
    """

    pack: Pack
    #: 检索范围（`None` = 显式不过滤；`[]` = 全无权）
    permitted_doc_ids: Sequence[str] | None = None
    user_id: str = ""
    user_roles: Sequence[str] = ()
    team_id: str = ""
    #: 是否绑定 `ask_user`（无人值守任务不绑定）
    ask_user_enabled: bool = True
    #: 是否绑定 `graph_query`（包声明了图谱才有）
    graph_enabled: bool = False
    #: 本轮已转接次数（上限判定在工具里做）
    transfer_count: int = 0
    max_transfers: int = 2
    #: 本内核实例运行的智能体 id（空串 = 主管）
    agent_id: str = ""
    #: 委派深度（0 主管 / 1 专家 —— 深度上限 1，专家不可再分派）
    delegation_depth: int = 0
    #: 本轮已委派次数（上限 max_delegations）
    delegation_count: int = 0
    max_delegations: int = 3
    #: 调用者权限码（RBAC；工具声明的 permission 必须命中）
    permissions: Sequence[str] = ()
    #: ⭐ 最近一次 `knowledge_search` 的结构化结果（由工具写入，
    #:   由 `tools` 节点读出并回填 state 的 `retrieval_results`）。
    #:
    #:   为什么不让工具直接改 state：工具应当是**纯函数式的副作用边界**，
    #:   而 state 更新由节点统一翻译。工具与节点各写一半 ⇒ 两处口径迟早不一致。
    last_search: dict | None = None

    def __post_init__(self) -> None:
        """构造期**拷贝** scope 里的序列字段（列表 ⇒ 不可变元组）。

        ⭐ 只拷贝不够：调用方手里那份 list 之后被 `append`，
          工具照样看得见（活引用）⇒ 必须换成 tuple。
        """
        if self.permitted_doc_ids is not None:
            self.permitted_doc_ids = tuple(self.permitted_doc_ids)
        self.user_roles = tuple(self.user_roles)
        self.permissions = tuple(self.permissions)
        # 冻结开关：放在**最后**置位 ⇒ 构造期（__init__ 赋值）不受影响。
        self._scope_frozen = True

    def __setattr__(self, name: str, value: object) -> None:
        """scope 字段构造后**不可改写**（`last_search` 除外，它要写）。"""
        if name in _FROZEN_SCOPE_FIELDS and self.__dict__.get("_scope_frozen"):
            raise AttributeError(
                f"ToolContext.{name} 是构造期快照，构造后不可改写 —— "
                "scope 必须是派发那一刻的值（见 ToolContext 的 docstring）"
            )
        object.__setattr__(self, name, value)


# ============================================================
# 输入 schema（安全参数一律**不出现**在这里）
# ============================================================


class _KnowledgeSearchInput(BaseModel):
    query: str = Field(description="要检索的问题或关键词（用用户的原话，不要改写）")


class _DocumentReadInput(BaseModel):
    doc_id: str = Field(description="文档 id（来自 knowledge_search 结果里的来源编号或 doc_id）")
    chunk_offset: int = Field(default=0, ge=0, description="从第几块开始读（0 = 从头读）")
    limit: int = Field(default=3, ge=1, le=10, description="读几块（1~10）")


class _GraphQueryInput(BaseModel):
    question: str = Field(description="要查的实体关系问题（用自然语言）")


class _AskUserInput(BaseModel):
    question: str = Field(description="要问用户的问题（一次只问最关键的一个）")


class _TransferToHumanInput(BaseModel):
    group_id: str = Field(default="", description="受理组 id（从系统提示的受理组列表里选；留空取默认组）")
    reason: str = Field(default="", description="转接原因（一句话）")


class _DispatchToAgentInput(BaseModel):
    agent_id: str = Field(
        description="目标专家 id（从系统提示的可委派专家列表里选）"
    )
    task: str = Field(description="交给专家的子任务（写清范围、设备编号与期望产出）")
    reason: str = Field(default="", description="分派原因（一句话）")


# ============================================================
# 工具实现
# ============================================================


def _dispatch_to_agent(
    ctx: ToolContext, agent_id: str, task: str, reason: str = ""
) -> str:
    """委派给专家子智能体（**返回标记**，由 tools 节点执行子内核）。

    白名单 / 深度 / 预算是三道确定性闸：
      · 只有 supervisor 绑定此工具（专家实例根本看不到它）；
      · 目标必须在 supervisor 的 `can_dispatch` 白名单里；
      · 委派深度上限 1；每轮委派次数上限 `max_delegations`。
    """
    from app.agent.kernel.prompt import find_agent

    if ctx.delegation_depth >= 1:
        return "[TOOL_ERROR] 委派深度上限为 1：子智能体不能再分派。"
    if ctx.delegation_count >= ctx.max_delegations:
        return (
            f"[TOOL_ERROR] 本轮委派次数已用尽（上限 {ctx.max_delegations}）—— "
            "请基于已有信息作答。"
        )
    supervisor = find_agent(ctx.pack, ctx.agent_id)
    allowed = list(getattr(supervisor, "can_dispatch", ()) or ())
    target_id = (agent_id or "").strip()
    if not target_id:
        return (
            "[TOOL_ERROR] 缺少目标专家 id —— "
            f"可从: {allowed} 中选择。"
        )
    if getattr(supervisor, "role", "") != "supervisor" or not allowed:
        return "[TOOL_ERROR] 当前智能体未被允许分派子任务。"
    if target_id not in allowed:
        return (
            f"[TOOL_ERROR] 不能分派给 {target_id!r}（可委派: {sorted(allowed)}）—— "
            "请选择一个白名单内的专家，或自行作答。"
        )
    if ctx.pack.agent(target_id) is None:
        return f"[TOOL_ERROR] 专家 {target_id!r} 不存在。"
    payload = json.dumps(
        {"agent_id": target_id, "task": task or "", "reason": reason or ""},
        ensure_ascii=False,
    )
    return f"[DISPATCH] {payload}"


def _knowledge_search(ctx: ToolContext, query: str) -> str:
    from app.agent.kernel.knowledge import format_entries, search_documents

    try:
        result = search_documents(
            query,
            permitted_doc_ids=ctx.permitted_doc_ids,
            top_k=5,
        )
    except Exception as e:  # noqa: BLE001 - 检索失败不能炸掉整轮对话
        return f"[检索错误] {type(e).__name__}: {e} —— 请基于已有信息作答并说明资料不足。"
    # ⭐ 把结构化结果挂到上下文上，由 `tools` 节点回填 state
    ctx.last_search = result.to_dict()
    return format_entries(result)


def _document_read(
    ctx: ToolContext,
    doc_id: str,
    chunk_offset: int = 0,
    limit: int = 3,
) -> str:
    from app.agent.kernel.knowledge import read_document_chunks

    try:
        chunks = read_document_chunks(
            doc_id,
            chunk_offset=chunk_offset,
            limit=limit,
            permitted_doc_ids=ctx.permitted_doc_ids,
        )
    except Exception as e:  # noqa: BLE001
        return f"[读取错误] {type(e).__name__}: {e} —— 请基于已有信息作答并说明资料不足。"
    if not chunks:
        return f"[DOC_EMPTY] 文档 {doc_id!r} 在 offset={chunk_offset} 处没有可读内容。"
    return "\n\n".join(f"[{c['index']}] ({c['title']}) {c['text']}" for c in chunks)


def _graph_query(ctx: ToolContext, question: str) -> str:
    from app.agent.kernel.graph_tool import run_graph_query

    try:
        return run_graph_query(question, pack=ctx.pack)
    except Exception as e:  # noqa: BLE001
        return f"[图谱错误] {type(e).__name__}: {e} —— 请基于已有信息作答。"


def _ask_user(ctx: ToolContext, question: str) -> str:
    """向用户追问（触发图中断）。

    ⚠️ `interrupt()` 只能在**图的节点上下文里**调用 ⇒ 这个工具必须
       由 `tools` 节点执行（不能被单独 invoke）。
    """
    from langgraph.types import interrupt

    answer = interrupt({"question": question})
    if answer is None:
        return "[NO_ANSWER] 用户没有回复，请基于已有信息作答并说明假设。"
    if isinstance(answer, str):
        return answer
    return json.dumps(answer, ensure_ascii=False)


def _transfer_to_human(
    ctx: ToolContext,
    group_id: str = "",
    reason: str = "",
) -> str:
    """转人工（受理组/热线/工时来自包）。"""
    if ctx.transfer_count >= ctx.max_transfers:
        return (
            f"[TOOL_ERROR] 本轮转接次数已用尽（上限 {ctx.max_transfers}）—— "
            "请直接作答并说明还需要人工处理什么。"
        )
    groups = ctx.pack.safety.transfer.groups
    if group_id:
        known = [g.id for g in groups]
        if known and group_id not in known:
            return (
                f"[TOOL_ERROR] 未知受理组 {group_id!r}（可用: {known}）—— "
                "请改用其中一个，或留空取默认组。"
            )
    else:
        group_id = groups[0].id if groups else ""
    return (
        f"[TRANSFER] group={group_id or 'default'} reason={reason or ''}\n"
        "已转人工：请按系统提示里的受理组、热线与工作时间告知用户下一步。"
    )


# ============================================================
# 构造
# ============================================================


def build_builtin_tools(ctx: ToolContext) -> list[BaseTool]:
    """按上下文构造本轮可用的内置工具。

    ⭐ 每个工具都是**闭包**：安全参数（检索范围、用户上下文）不进 args_schema。
    """
    tools: list[BaseTool] = []

    def _make(name: str, description: str, args_schema, fn) -> BaseTool:
        def _call(**kwargs):
            return fn(ctx, **kwargs)

        return StructuredTool(name=name, description=description, args_schema=args_schema, func=_call)

    tools.append(
        _make(
            "knowledge_search",
            "检索本领域的知识文档。**何时用**：任何需要事实依据的问题都要先检索，"
            "不要凭印象作答。**怎么用**：传用户的原话作为 query。"
            "**返回什么**：按相关度排序的 top-5 片段，每条形如 `[1] (标题) 正文`，"
            "`[n]` 是可用于引用的来源编号；正文过长时会折叠并提示可用 document_read 读深。"
            "**出错怎么办**：返回 `[检索错误] ...` 时，基于已知信息作答并说明资料不足。",
            _KnowledgeSearchInput,
            _knowledge_search,
        )
    )

    tools.append(
        _make(
            "document_read",
            "分页读取某个文档的完整上下文。**何时用**：knowledge_search 的片段被截断、"
            "或需要看同一文档里相邻的段落时。**怎么用**：传 doc_id 与起始块号 chunk_offset。"
            "**返回什么**：若干块正文，形如 `[1] (标题) 正文`。"
            "**出错怎么办**：返回 `[DOC_EMPTY]` 时说明该文档在 offset 处没有内容，换 offset 或改用检索。",
            _DocumentReadInput,
            _document_read,
        )
    )

    if ctx.graph_enabled:
        tools.append(
            _make(
                "graph_query",
                "查询本领域的知识图谱（实体与关系）。**何时用**：问题问的是"
                "「谁依赖谁 / 某系统有哪些功能 / 某现象由什么引起」这类**关系事实**。"
                "**怎么用**：传自然语言问题。**返回什么**：命中的实体与关系列表。"
                "**出错怎么办**：返回 `[图谱错误] ...` 时改用 knowledge_search 查文本资料。",
                _GraphQueryInput,
                _graph_query,
            )
        )

    if ctx.ask_user_enabled:
        tools.append(
            _make(
                "ask_user",
                "向用户追问（会中断当前回答，等用户回复后继续）。"
                "**何时用**：问题表述含糊、缺少关键信息、存在多种合理解释时——"
                "追问一次比基于猜测作答好。**怎么用**：一次只问最关键的一个问题。"
                "**返回什么**：用户的回复原文。**出错怎么办**：用户没回复时返回 `[NO_ANSWER]`，"
                "请基于已有信息作答并写明你的假设。",
                _AskUserInput,
                _ask_user,
            )
        )

    tools.append(
        _make(
            "transfer_to_human",
            "转人工处理。**何时用**：用户明确要求人工、问题超出你的能力、"
            "或涉及需要人工审批与现场操作的场景。**怎么用**：传受理组 id（从系统提示的受理组列表里选，"
            "留空取默认组）与一句原因。**返回什么**：`[TRANSFER] group=... reason=...`。"
            "**出错怎么办**：返回 `[TOOL_ERROR]` 时（转接次数用尽或组 id 不存在）"
            "请直接作答并说明还需要人工处理什么。",
            _TransferToHumanInput,
            _transfer_to_human,
        )
    )

    # ⭐ `dispatch_to_agent`：**只有主管 + 声明了可委派专家时才绑**
    #   （专家实例看不到它 ⇒ 委派深度上限 1 由工具可见性 + 工具内闸双重保证）。
    from app.agent.kernel.prompt import find_agent

    agent = find_agent(ctx.pack, ctx.agent_id)
    if (
        agent is not None
        and getattr(agent, "role", "") == "supervisor"
        and getattr(agent, "can_dispatch", ())
        and ctx.delegation_depth < 1
    ):
        tools.append(
            _make(
                "dispatch_to_agent",
                "把子任务分派给专家子智能体（独立上下文执行并过自己的合规层，结果返回给你）。"
                "**何时用**：诊断、检修方案、验收等需要专门专家处理时。**怎么用**：传专家 id"
                "（从系统提示的可委派专家列表里选）与写清范围的子任务。**返回什么**："
                "专家的结论摘要。**出错怎么办**：返回 [TOOL_ERROR] 时（不在白名单、预算用尽）"
                "请自行基于已有信息作答。",
                _DispatchToAgentInput,
                _dispatch_to_agent,
            )
        )

    return tools


def tool_names(tools: list[BaseTool]) -> list[str]:
    """工具名清单（trace 与守卫用）。"""
    return [t.name for t in tools]
