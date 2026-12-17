"""
================================================================
模块名: app/agent/kernel/state.py
作用: 单 agent 内核的**共享状态**（TypedDict）
================================================================
设计思路:
  1. ⭐ 状态从旧图的 32 键收缩到 **22 键**（规约决策 77）。
     收缩的���法不是"随手删几个"，而是按职责分四类：

     | 类 | 键 |
     |---|---|
     | 对话骨架 | `messages` / `conversation_id` / `turn_count` / `unresolved_count` |
     | 权限与用户 | `user_id` / `user_roles` / `team_id` / `permitted_doc_ids` |
     | 身份与流转 | `current_employee` / `transfer_count` / `pending_question` / `task_id` / `status` |
     | 观测侧车 | `retrieval_results` / `citations` / `safety_checks` / `degradations` / `tool_events` |
     | 预算与上下文 | `tool_calls_count` / `history_summary` / `added_notice_ids` |

  2. ⭐ **`messages` 是唯一的事实来源**（旧图的 `agent_outputs` 字典没了）：
     旧图靠"答案写在 agent_outputs 的某个键里 + fusion 按优先级取"，
     那个约定要求每个 agent 都声明 `output_key`，漏一个就取到别人的答案。
     新内核只有一条消息流 ⇒ 不可能取错。

  3. ⚠️ 仍受"**节点返回的键必须先声明**"的承重墙约束
     （旧守卫：`tests/graph/test_state_declared_keys_guard.py`；
     新守卫：`tests/kernel/test_state_declared_keys_guard.py`）。
     LangGraph 会**静默丢弃**未声明的键 —— 返回了 `tool_events` 却没声明，
     症状是"工具时间线永远是空的"，没有任何报错。

  4. ⚠️ `permitted_doc_ids` **永远是 list，不存在 None**（沿用旧纪律）：
     `[]` = 对所有文档都无权；`None` = 不过滤，只允许出现在**无用户上下文**
     的内部调用边界上。业务层一旦 `or None`，零权限用户会被改写成"不过滤"
     ⇒ 越权。纪律说明见旧 `app/graph/state.py` 的同名注释。
================================================================
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class KernelState(TypedDict):
    """单 agent 内核的共享状态。"""

    # ---- 对话骨架 ----
    #: 唯一的对话事实来源（含工具消息）。
    #: `add_messages` reducer 按 `id` 合并 ⇒ 改写最后一条答案时**沿用同一个 id**
    #: 就能原地替换，而不是追加一条。
    messages: Annotated[Sequence[BaseMessage], add_messages]
    conversation_id: str
    turn_count: int
    #: 连续未解决轮数（合规层结算，超阈值建议转人工）。
    unresolved_count: int

    # ---- 权限与用户（检索范围的下推依据）----
    user_id: str
    user_roles: list[str]
    team_id: str
    #: 见文件头第 4 条：恒为 list，`[]` ≠ None。
    permitted_doc_ids: list[str]

    # ---- 身份与流转 ----
    #: 本图实例运行的智能体 id（空 = 激活包的主管 agent）。
    #: 每个 agent 一个独立 3 节点内核实例（独立线程 / 工具子集 / safety）。
    agent_id: str
    #: 委派深度（主管 0；子 agent 1 —— 深度上限 1，子 agent 不可再分派）。
    delegation_depth: int
    #: 本轮已发生的委派次数（上限 `max_delegations`，触顶收敛）。
    delegation_count: int
    #: 用户权限码（RBAC；工具声明的 permission 必须命中这里）。
    user_permissions: list[str]
    #: 通用的待回答追问（`ask_user` 触发中断时写入）：`{"question": ...}`。
    #: 空 dict = 没有挂起追问。
    pending_question: dict
    task_id: str
    #: 任务状态机状态的镜像（动作闸判据）。
    status: str

    # ---- 观测侧车 ----
    #: 本轮检索结果（`knowledge_search` 的产物），供引用溯源与调试。
    retrieval_results: dict
    #: 引用溯源报告（只观测，不阻断）。
    citations: list[dict]
    #: 合规层的检查结果（观测字段）。
    safety_checks: dict
    #: 降级侧车（只增不减，按 `stage/reason` 去重）。
    degradations: list[dict]
    #: 工具活动时间线（SSE `step` 事件的来源）。
    tool_events: list[dict]
    #: 子智能体委派记录（agent_start/agent_result 与 trace 父子关系的数据源）。
    delegations: list[dict]
    #: 任务工作者 `finish_step` 收尾结果（对话路径为空 dict）。
    finish_result: dict

    # ---- 预算与上下文 ----
    #: 本轮已发生的工具调用次数（上限 `AGENT_MAX_TOOL_STEPS`）。
    tool_calls_count: int
    #: 早期轮次的压缩摘要（注入系统提示）。
    history_summary: str
    #: 本轮由合规层**补上**的条款 id（模型自己没写、合规层兜底补的）。
    added_notice_ids: list[str]


def create_kernel_state(
    user_message: str,
    *,
    conversation_id: str = "",
    turn_count: int = 0,
    unresolved_count: int = 0,
    user_id: str = "",
    user_roles: list[str] | None = None,
    team_id: str = "",
    permitted_doc_ids: list[str] | None = None,
    task_id: str = "",
    status: str = "",
    agent_id: str = "",
    delegation_depth: int = 0,
    delegation_count: int = 0,
    user_permissions: list[str] | None = None,
) -> KernelState:
    """构造内核状态的初值。

    ⚠️ 每轮**整体覆盖**同名键 ⇒ 一次性事件（挂起追问、转接计数）
       必须在这里清空，否则上一轮的残留会漏进这一轮。
    """
    from langchain_core.messages import HumanMessage

    return KernelState(
        messages=[HumanMessage(content=user_message)],
        conversation_id=conversation_id,
        turn_count=turn_count,
        unresolved_count=unresolved_count,
        user_id=user_id,
        user_roles=list(user_roles) if user_roles else [],
        team_id=team_id,
        permitted_doc_ids=list(permitted_doc_ids) if permitted_doc_ids is not None else [],
        agent_id=agent_id,
        delegation_depth=delegation_depth,
        delegation_count=delegation_count,
        user_permissions=list(user_permissions) if user_permissions else [],
        pending_question={},
        task_id=task_id,
        status=status,
        retrieval_results={},
        citations=[],
        safety_checks={},
        degradations=[],
        tool_events=[],
        delegations=[],
        finish_result={},
        tool_calls_count=0,
        history_summary="",
        added_notice_ids=[],
    )


def append_degradation(state: KernelState | dict, entries: dict | list[dict]) -> list[dict]:
    """把降级记录并进侧车 `degradations`，返回**完整列表**。

    ⭐ 为什么必须返回**完整列表**而不是增量：
      LangGraph 的 state 更新是**按键覆盖**的 ⇒ 只回传增量会把上游（或上一轮）
      写的降级记录清空 —— 症状是"上一轮的降级不见了"，而那恰恰是排查降级时
      最需要看的那条。
    """
    prev = state.get("degradations") or []
    if isinstance(entries, dict):
        entries = [entries]
    return [*list(prev), *entries]
