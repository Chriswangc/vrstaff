"""
================================================================
模块名: app/agent/orchestration/runtime.py
作用: 多智能体运行时 —— 每个 agent 复用 3 节点内核（独立线程 / 工具子集 / safety）
================================================================
设计思路:
  1. ⭐ 中心型编排：主管（supervisor）可经 `dispatch_to_agent` 委派给专家
     （diagnostician / maintenance_engineer / verifier）；深度上限 1。
  2. ⭐ 每个 agent = 同一个 3 节点内核图（agent → tools → safety）的一次运行，
     身份由 state.agent_id 指定；线程隔离 `{pack_id}:{conversation_id}:{agent_id}`
     （包前缀由 PackScopedSaver 统一加）。子 agent 不共享上下文，结果返回主管。
  3. ⭐ 子 agent 的输出必须过自己的 safety 节点（3 节点图的唯一出口）。
  4. ⭐ 委派预算 / 深度 / 白名单在 budget.py 纯函数 + 工具闸双保险；触顶收敛返回。
  5. trace 记 agent_id / parent_agent / delegation_depth（span meta），
     SSE 通过 contextvar 事件 sink 下发 `agent` 事件。
================================================================
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class RunScope:
    """一次 agent 运行的作用域（由调用方构造，不可来自模型参数）。"""

    conversation_id: str = ""
    user_id: str = ""
    user_roles: tuple[str, ...] = ()
    user_permissions: tuple[str, ...] = ()
    team_id: str = ""
    permitted_doc_ids: tuple[str, ...] = ()
    task_id: str = ""
    task_status: str = "EXECUTING"
    requested_by: str = ""
    #: True = 领域工具走任务作用域（真 task_id）；False = 会话作用域
    task_action_scope: bool = False
    step_index: int = 0


@dataclass
class RunOptions:
    """注入本次图运行的附加选项（由内核节点从 contextvar 读取）。"""

    extra_tools: tuple[Any, ...] = ()
    extra_system: str = ""
    max_tool_steps: int | None = None
    pause_check: Callable[[], bool] | None = None
    task_action_scope: bool = False
    step_index: int = 0
    requested_by: str = ""
    #: 本次运行的起始时刻（time.monotonic），委派墙钟预算用
    started_at: float = 0.0
    #: 是否绑定 ask_user（对话 True；无人值守任务 False）
    ask_user_enabled: bool = True
    #: 显式注入的模型（任务/验收/测试桩；None ⇒ 走 get_llm()）
    llm: Any = None


_RUN_OPTIONS: ContextVar[RunOptions | None] = ContextVar("vrstaff_agent_run_options", default=None)


def current_run_options() -> RunOptions:
    return _RUN_OPTIONS.get() or RunOptions()


@contextmanager
def run_options_context(options: RunOptions) -> Iterator[None]:
    token = _RUN_OPTIONS.set(options)
    try:
        yield
    finally:
        _RUN_OPTIONS.reset(token)


# ------------------------------------------------------------------
# SSE agent 事件 sink（按 asyncio 任务隔离，同 ActionBus 的 action_sink）
# ------------------------------------------------------------------

_AGENT_SINK: ContextVar[Callable[[dict], None] | None] = ContextVar(
    "vrstaff_agent_sink", default=None
)


@contextmanager
def agent_event_sink(fn: Callable[[dict], None] | None) -> Iterator[None]:
    token = _AGENT_SINK.set(fn)
    try:
        yield
    finally:
        _AGENT_SINK.reset(token)


def emit_agent_event(event: dict) -> None:
    sink = _AGENT_SINK.get()
    if sink is None:
        return
    try:
        sink(event)
    except Exception:  # noqa: BLE001 - 观察者异常不影响业务
        logger.debug("[orchestration] agent 事件 sink 异常，已忽略", exc_info=True)


@dataclass
class AgentRunResult:
    """一次 agent 运行的观测结果。"""

    agent_id: str
    answer: str
    tool_events: list[dict] = field(default_factory=list)
    delegations: list[dict] = field(default_factory=list)
    citations: list[dict] = field(default_factory=list)
    safety_checks: dict = field(default_factory=dict)
    added_notice_ids: list[str] = field(default_factory=list)
    degradations: list[dict] = field(default_factory=list)
    finish_result: dict = field(default_factory=dict)
    raw_state: dict = field(default_factory=dict)


def agent_thread_id(base: str, agent_id: str) -> str:
    """线程 id 的 agent 段：`{base}:{agent_id}`（包前缀由 saver 统一加）。"""
    return f"{base}:{agent_id}"


def _answer_of(final_state: dict) -> str:
    messages = list(final_state.get("messages") or [])
    for msg in reversed(messages):
        if getattr(msg, "type", "") == "ai":
            content = getattr(msg, "content", "")
            return content if isinstance(content, str) else str(content)
    return ""


async def run_agent(
    agent_id: str,
    input_text: str,
    *,
    pack: Any | None = None,
    scope: RunScope | None = None,
    thread_key: str | None = None,
    checkpointer: Any | None = None,
    extra_tools: tuple[Any, ...] = (),
    extra_system: str = "",
    max_tool_steps: int | None = None,
    pause_check: Callable[[], bool] | None = None,
    delegation_depth: int = 0,
    delegation_count: int = 0,
    callbacks: list[Any] | None = None,
    ask_user_enabled: bool = True,
    llm: Any = None,
) -> AgentRunResult:
    """运行一个 agent（3 节点内核图的一次 `ainvoke`）。"""
    from app.agent.kernel.router import get_kernel_graph_for
    from app.agent.kernel.state import create_kernel_state
    from app.packs.runtime import get_active_pack

    scope = scope or RunScope()
    active_pack = pack if pack is not None else get_active_pack()
    agent = active_pack.agent(agent_id) if agent_id else active_pack.supervisor_agent
    if agent is None:
        agent = active_pack.supervisor_agent
    resolved_id = agent.id if agent is not None else agent_id

    state = create_kernel_state(
        input_text,
        conversation_id=scope.conversation_id,
        user_id=scope.user_id,
        user_roles=list(scope.user_roles),
        team_id=scope.team_id,
        permitted_doc_ids=list(scope.permitted_doc_ids),
        task_id=scope.task_id,
        status=scope.task_status,
        agent_id=resolved_id,
        delegation_depth=delegation_depth,
        delegation_count=delegation_count,
        user_permissions=list(scope.user_permissions),
    )
    graph = await get_kernel_graph_for(checkpointer)
    config: dict[str, Any] = {}
    if checkpointer is not None:
        base = thread_key if thread_key is not None else (scope.conversation_id or scope.task_id or "default")
        # ⭐ A6: 线程 id 必须带 agent 段（主管统一用 `supervisor`，与 chat 入口同口径）
        thread_agent = (
            "supervisor" if getattr(agent, "role", "") == "supervisor" else resolved_id
        )
        config["configurable"] = {"thread_id": agent_thread_id(base, thread_agent)}
    if callbacks:
        config["callbacks"] = list(callbacks)

    options = RunOptions(
        extra_tools=tuple(extra_tools),
        extra_system=extra_system,
        max_tool_steps=max_tool_steps,
        pause_check=pause_check,
        task_action_scope=scope.task_action_scope,
        step_index=scope.step_index,
        requested_by=scope.requested_by,
        started_at=time.monotonic(),
        ask_user_enabled=ask_user_enabled,
        llm=llm,
    )
    with run_options_context(options):
        # ⭐ A1: 一次 agent 运行冻结契约版本（已有冻结则继承，主管→专家同一版本）。
        from app.ontology import loader

        with loader.frozen_bundle():
            final_state = await graph.ainvoke(state, config=config or None)

    result = AgentRunResult(
        agent_id=resolved_id,
        answer=_answer_of(final_state or {}),
        tool_events=list((final_state or {}).get("tool_events") or []),
        delegations=list((final_state or {}).get("delegations") or []),
        citations=list((final_state or {}).get("citations") or []),
        safety_checks=dict((final_state or {}).get("safety_checks") or {}),
        added_notice_ids=list((final_state or {}).get("added_notice_ids") or []),
        degradations=list((final_state or {}).get("degradations") or []),
        finish_result=dict((final_state or {}).get("finish_result") or {}),
        raw_state=dict(final_state or {}),
    )
    return result


async def run_subagent(
    parent_state: dict,
    *,
    target_agent_id: str,
    task: str,
    parent_agent_id: str,
) -> AgentRunResult:
    """主管委派专家：以独立上下文/线程/工具子集运行专家内核（深度=1）。"""
    from app.agent.kernel.router import get_checkpointer
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    parent_opts = current_run_options()
    scope = RunScope(
        conversation_id=str(parent_state.get("conversation_id") or ""),
        user_id=str(parent_state.get("user_id") or ""),
        user_roles=tuple(parent_state.get("user_roles") or ()),
        user_permissions=tuple(parent_state.get("user_permissions") or ()),
        team_id=str(parent_state.get("team_id") or ""),
        permitted_doc_ids=tuple(parent_state.get("permitted_doc_ids") or ()),
        task_id=str(parent_state.get("task_id") or ""),
        task_status=str(parent_state.get("status") or "EXECUTING"),
        requested_by=str(parent_state.get("user_id") or parent_opts.requested_by or ""),
        task_action_scope=parent_opts.task_action_scope,
        step_index=parent_opts.step_index,
    )
    checkpointer = None
    try:
        if scope.conversation_id or scope.task_id:
            checkpointer = await get_checkpointer()
    except Exception:  # noqa: BLE001 - 无 checkpointer 时退化为无记忆一次运行
        checkpointer = None

    callbacks: list[Any] = []
    try:
        from app.observability.tracer import TraceCallbackHandler, current_trace_context

        ctx = current_trace_context() or {}
        run_id = str(ctx.get("run_id") or "")
        if run_id:
            thread_base = scope.conversation_id or f"task:{scope.task_id}"
            callbacks.append(
                TraceCallbackHandler(
                    thread_id=agent_thread_id(thread_base, target_agent_id),
                    run_id=run_id,
                    span_meta={
                        "agent_id": target_agent_id,
                        "parent_agent": parent_agent_id,
                        "delegation_depth": 1,
                    },
                )
            )
    except Exception:  # noqa: BLE001
        callbacks = []

    return await run_agent(
        target_agent_id,
        task,
        pack=pack,
        scope=scope,
        checkpointer=checkpointer,
        callbacks=callbacks,
        delegation_depth=1,
        # J5: 继承父运行的选项（此前只传 depth ⇒ 父的模型/步数上限/暂停检查/
        # 额外提示与工具全部丢失）。
        extra_tools=tuple(parent_opts.extra_tools),
        extra_system=parent_opts.extra_system,
        max_tool_steps=parent_opts.max_tool_steps,
        pause_check=parent_opts.pause_check,
        ask_user_enabled=parent_opts.ask_user_enabled,
        llm=parent_opts.llm,
    )
