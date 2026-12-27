"""
================================================================
模块名: app/agent/kernel/graph.py
作用: **单 agent 内核**的图（3 个节点：agent / tools / safety）
================================================================
设计思路:
  1. ⭐ 拓扑（规约决策 5 / S4 多智能体复用）：

        agent ──(有 tool_calls)──▶ tools ──▶ agent
          │                                        │
          └────────(没有 tool_calls)──▶ safety ◀───┘
                                                │
                                                ▼
                                               END

     每个智能体（主管 / 专家）都是**同一个 3 节点内核**的一次运行；
     身份由 `state.agent_id` 指定，工具子集按包声明裁剪。
     中心型委派：主管调 `dispatch_to_agent` → tools 节点解析 `[DISPATCH]`
     标记并运行子智能体（`orchestration.runtime.run_subagent`，深度上限 1）。

  2. ⭐ **合规层是唯一的出口**：
     agent 只有一条出路 —— safety。没有"绕过合规直接结束"的边。
     `safety` 内再做**出口确定性校验**（`validation.output_check`）。

  3. ⭐ **系统提示每一步重建**：条款关键词、工具预算、暂停收敛按当前步注入。

  4. ⭐ 工具预算是**软刹车**：触顶时不再给模型绑工具，并在提示里说
     "预算用尽，请立即作答" —— 不报错、不静默截断。
================================================================
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Hashable
from typing import Any
from uuid import uuid4

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable
from langgraph.errors import GraphInterrupt
from langgraph.graph import END, StateGraph

from app.agent.kernel.history import plan_history, summarize_history
from app.agent.kernel.knowledge import extract_citations, search_degradations
from app.agent.kernel.prompt import build_system_prompt, find_agent
from app.agent.kernel.safety import apply_compliance
from app.agent.kernel.state import KernelState, append_degradation
from app.agent.orchestration.budget import (
    DEFAULT_MAX_DELEGATIONS,
    DelegationBudget,
    check_dispatch,
    effective_max_steps,
)
from app.agent.orchestration.runtime import (
    current_run_options,
    emit_agent_event,
    run_subagent,
)
from app.agent.tools.builtin import ToolContext, build_builtin_tools
from app.agent.tools.pack_tools import build_domain_tools, invoke_domain_tool
from app.agent.tools.tool_guard import inspect_tool_result, mark_untrusted
from app.agent.validation.output_check import check_output
from app.config import settings

logger = logging.getLogger(__name__)

#: 图节点名（**唯一真相源**：守卫按这三个名字断言节点数 ≤ 3）。
NODE_AGENT = "agent"
NODE_TOOLS = "tools"
NODE_SAFETY = "safety"

#: 路由目标（**唯一真相源**：条件边与守卫共用这一份）。
ROUTE_TARGETS: dict[Hashable, str] = {NODE_TOOLS: NODE_TOOLS, NODE_SAFETY: NODE_SAFETY}

#: 上游没给答案时的兜底文案（**领域无关**的通用句）。
NO_RESULT_TEXT = (
    "抱歉，知识库里没有找到能回答这个问题的资料。"
    "你可以换个说法再问一次，或者转人工处理。"
)

#: 脱敏规则的编译缓存（启动期编译一次，避免每轮重编译）。
_COMPILED_RULES: dict[str, Any] = {}


def _compiled_rules(pack):
    # ⚠️ 缓存键必须含**规则内容**：只按 pack.id 缓存时，同 id 的包被修订/
    #   热重载（契约或脱敏规则变更）后仍会命中旧编译结果（J12）。
    rules = tuple(pack.safety.redaction.rules)
    key = (pack.id, rules)
    if key not in _COMPILED_RULES:
        from app.packs.redaction import compile_rules

        _COMPILED_RULES[key] = compile_rules(rules)
    return _COMPILED_RULES[key]


# ============================================================
# agent 节点
# ============================================================


def _tool_context(state: KernelState, pack) -> ToolContext:
    """按当前状态构造工具上下文（**闭包注入**安全参数）。"""
    agent_id = state.get("agent_id") or ""
    if not agent_id:
        supervisor = pack.supervisor_agent
        agent_id = supervisor.id if supervisor is not None else ""
    events = list(state.get("tool_events") or [])
    transfer_attempts = sum(
        1
        for e in events
        if isinstance(e, dict) and e.get("stage") == "tool_call" and e.get("name") == "transfer_to_human"
    )
    opts = current_run_options()
    return ToolContext(
        pack=pack,
        permitted_doc_ids=tuple(state.get("permitted_doc_ids") or []),
        user_id=state.get("user_id") or "",
        user_roles=tuple(state.get("user_roles") or []),
        team_id=state.get("team_id") or "",
        ask_user_enabled=bool(opts.ask_user_enabled and not state.get("task_id")),
        graph_enabled=pack.graph_enabled,
        transfer_count=transfer_attempts,
        max_transfers=int(settings.AGENT_MAX_TRANSFERS),
        agent_id=agent_id,
        delegation_depth=int(state.get("delegation_depth") or 0),
        delegation_count=int(state.get("delegation_count") or 0),
        max_delegations=DEFAULT_MAX_DELEGATIONS,
        permissions=tuple(state.get("user_permissions") or ()),
    )


def agent_node(state: KernelState) -> dict:
    """模型一步：装配提示 → 调模型 → 回填消息。"""
    from app.packs.runtime import get_active_pack
    from app.utils.llm import chat_invoke, get_llm

    pack = get_active_pack()
    opts = current_run_options()
    agent = find_agent(pack, state.get("agent_id") or "")

    max_steps, _src = effective_max_steps(
        int(getattr(agent, "max_tool_steps", 0) or 0),
        opts.max_tool_steps,
        fallback=int(settings.AGENT_MAX_TOOL_STEPS),
    )
    used = int(state.get("tool_calls_count") or 0)
    pause_hit = bool(opts.pause_check and opts.pause_check())
    budget_exhausted = used >= max_steps or pause_hit

    messages = list(state.get("messages") or [])
    last_msg = messages[-1] if messages else None
    # ⭐ 暂停/收敛信号：直接收尾，不再发下一次模型调用（由调用方按需解释）。
    if pause_hit:
        paused = AIMessage(content="[PAUSED] 运行已暂停，等待处理后再继续。")
        paused.id = uuid4().hex
        return {"messages": [paused]}
    # ⭐ 硬停：预算已用尽后若模型（或脚本化模型）仍硬要再调工具，
    #   执行完这一批后**不再进入下一次模型调用** —— 直接给出收敛说明。
    if used > max_steps and getattr(last_msg, "type", "") == "tool":
        forced = AIMessage(content="工具调用预算已用尽，已停止继续调用工具。")
        forced.id = uuid4().hex
        return {"messages": [forced]}

    ctx = _tool_context(state, pack)
    # ⭐ 领域工具（**包自带**，按当前智能体裁剪）+ 本轮附加工具（如收尾工具）
    tools = (
        []
        if budget_exhausted
        else build_builtin_tools(ctx)
        + build_domain_tools(pack, ctx.agent_id)
        + list(opts.extra_tools)
    )

    extra = ""
    if budget_exhausted:
        extra = (
            f"## 工具预算\n本轮工具调用次数已用尽（上限 {max_steps} 次），"
            "请**立即给出最终答案**，不要再调用工具。"
        )
    if pause_hit:
        extra = (
            extra
            + "\n\n## 运行控制\n本轮已收到暂停/收敛信号，请立即停止调用工具并简要说明当前进展。"
        ).strip()
    if opts.extra_system:
        extra = (extra + "\n\n" + opts.extra_system).strip()

    question = _last_user_text(messages)

    summary = state.get("history_summary") or ""
    kept, older, need_compact = plan_history(
        messages,
        max_turns=int(settings.HISTORY_MAX_TURNS),
        char_budget=int(settings.HISTORY_CHAR_BUDGET),
        compaction_enabled=bool(settings.HISTORY_COMPACTION_ENABLED),
        existing_summary=summary,
    )
    if need_compact:
        new_summary = summarize_history(
            older,
            max_chars=int(settings.HISTORY_SUMMARY_MAX_CHARS),
        )
        if new_summary:
            summary = new_summary

    system_prompt = build_system_prompt(
        pack,
        agent=agent,
        question=question,
        history_summary=summary,
        extra=extra,
        ask_user_enabled=bool(ctx.ask_user_enabled),
    )
    payload: list[BaseMessage] = [SystemMessage(content=system_prompt), *kept]

    base_llm = opts.llm if opts.llm is not None else get_llm()
    # ⚠️ `bind_tools` 的返回值在 langchain 里标成 `Runnable`（运行时仍是绑了工具的
    #   chat model）⇒ 不能塞回 `llm` 变量。
    llm: BaseChatModel | Runnable = base_llm
    if tools:
        llm = base_llm.bind_tools(tools)
    # ⚠️ 必须走 `chat_invoke`（**所有业务 LLM 调用的唯一出口**）。
    response = chat_invoke(llm, payload, node="kernel_agent")

    # ⚠️ 必须保证消息有 id：合规层要靠"同一个 id"**原地替换**最后一条答案。
    # ⚠️ 若响应对象复用了历史里已有的 id（脚本化/桩模型可能复用同一对象）⇒
    #    `add_messages` reducer 会把它当"替换旧消息" ⇒ 新回复把旧消息换掉、
    #    最后一条仍是 ToolMessage ⇒ 路由直接去 safety ⇒ 少跑几轮。⇒ 撞 id 就换新。
    existing_ids = {
        getattr(m, "id", None) for m in messages if getattr(m, "id", None)
    }
    rid = getattr(response, "id", None)
    if rid is None or rid in existing_ids:
        # ⚠️ 必须换**新对象**: 直接改同一个对象的 id 会把历史里那条也改掉
        #   （列表里存的是同一个引用）⇒ reducer 仍然按旧 id 去重。
        try:
            response = response.model_copy(update={"id": uuid4().hex})
        except Exception:  # noqa: BLE001 - 非 pydantic 对象退化原地赋值
            response.id = uuid4().hex

    new_messages: list[BaseMessage] = [response]
    call_count = len(getattr(response, "tool_calls", []) or [])

    result: dict = {
        "messages": new_messages,
        "tool_calls_count": used + call_count,
    }
    if summary != (state.get("history_summary") or ""):
        result["history_summary"] = summary
    return result


def _last_user_text(messages: list[BaseMessage]) -> str:
    """最后一条用户消息的正文（关键词兜底要看它）。"""
    for msg in reversed(messages):
        if msg.type == "human":
            content = getattr(msg, "content", "")
            return content if isinstance(content, str) else str(content)
    return ""


# ============================================================
# 路由
# ============================================================


def route_after_agent(state: KernelState) -> str:
    """模型要调工具就去 tools，否则去 safety。"""
    messages = state.get("messages") or []
    if not messages:
        return NODE_SAFETY
    last = messages[-1]
    if getattr(last, "tool_calls", None):
        return NODE_TOOLS
    return NODE_SAFETY


# ============================================================
# tools 节点
# ============================================================


def _parse_dispatch(content: str) -> dict:
    """从 `[DISPATCH] {json}` 里解析委派载荷。"""
    payload = content[len("[DISPATCH]"):].strip()
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _tool_trace_event(
    stage: str, name: str, detail: str, started: float, *, call_id: str = ""
) -> dict:
    """工具时间线的一条事件。`call_id` 让评估侧能用**同一次调用**把「模型请求的参数」
    与「总线记下的状态」精确对上（按名字对会在同名工具连调两次时错位）。"""
    return {
        "stage": stage,
        "name": name,
        "detail": detail,
        "ms": int((time.perf_counter() - started) * 1000),
        "call_id": call_id,
    }


async def tools_node(state: KernelState) -> dict:
    """薄工具节点：执行模型请求的工具调用（含委派子智能体），产出 ToolMessage。"""
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    opts = current_run_options()
    ctx = _tool_context(state, pack)
    # ⭐ 与 agent 节点**同一套**工具（内置 + 领域 + 本轮附加）
    domain = build_domain_tools(pack, ctx.agent_id)
    domain_names = {t.name for t in domain}
    builtin = build_builtin_tools(ctx)
    tools = {t.name: t for t in [*builtin, *domain, *list(opts.extra_tools)]}

    messages = state.get("messages") or []
    last = messages[-1] if messages else None
    tool_calls = list(getattr(last, "tool_calls", []) or [])

    out: list[BaseMessage] = []
    events: list[dict] = []
    transfer_requested = False
    transfer_group = ""
    injection_detected = False
    delegation_count = int(state.get("delegation_count") or 0)
    delegations = list(state.get("delegations") or [])
    finish_result = dict(state.get("finish_result") or {})
    pause_hit = False

    supervisor = find_agent(pack, ctx.agent_id)
    whitelist = tuple(getattr(supervisor, "can_dispatch", ()) or ())

    for call in tool_calls:
        name = call.get("name") or ""
        args = call.get("args") or {}
        call_id = call.get("id") or ""
        started = time.perf_counter()
        events.append(
            {
                "stage": "tool_call",
                "name": name,
                "detail": _summarize_args(args),
                "ms": 0,
                "call_id": call_id,
            }
        )

        # ⭐ 暂停/收敛闸：命中断批余下调用（不执行），让本轮尽快收敛。
        if not pause_hit and opts.pause_check is not None and opts.pause_check():
            pause_hit = True
        if pause_hit:
            content = "[PAUSED] 运行已暂停/收敛，未执行该工具调用；请结束本轮并简要说明当前进展。"
            out.append(ToolMessage(content=content, tool_call_id=call_id, name=name))
            events.append(
                _tool_trace_event("tool_result", name, "已暂停", started, call_id=call_id)
            )
            continue

        tool = tools.get(name)
        if tool is None:
            content = f"[TOOL_ERROR] 未知工具 {name!r}。可用工具: {sorted(tools)}"
            out.append(ToolMessage(content=content, tool_call_id=call_id, name=name))
            events.append(
                _tool_trace_event("tool_result", name, "未知工具", started, call_id=call_id)
            )
            continue
        # 领域工具的总线结论（status / executed）：包装器写进槽，这里读出来挂到事件上
        outcome = None
        try:
            # ⭐ 只有领域工具（包自带）需要动作作用域；它们全部经 ActionBus。
            #   内置工具全是只读 ⇒ 不进作用域。
            if name in domain_names:
                from app.agent.actions.outcome_scope import outcome_slot

                task_scope = bool(opts.task_action_scope and state.get("task_id"))
                with outcome_slot() as slot:
                    tool_result = invoke_domain_tool(
                        tool,
                        {"name": name, "args": args, "id": call_id, "type": "tool_call"},
                        conversation_id=state.get("conversation_id") or "",
                        requested_by=state.get("user_id") or opts.requested_by,
                        permissions=tuple(state.get("user_permissions") or ()),
                        task_id=(state.get("task_id") or "") if task_scope else "",
                        step_index=int(opts.step_index or 0),
                        task_status=str(state.get("status") or "EXECUTING"),
                    )
                outcome = slot[-1] if slot else None
            else:
                tool_result = tool.invoke(
                    {"name": name, "args": args, "id": call_id, "type": "tool_call"}
                )
            if isinstance(tool_result, ToolMessage):
                content = (
                    tool_result.content
                    if isinstance(tool_result.content, str)
                    else str(tool_result.content)
                )
            elif isinstance(tool_result, str):
                content = tool_result
            else:
                content = str(tool_result)
        except GraphInterrupt:
            # ⭐ 中断不是「工具失败」—— 必须原样抛出去（ask_user HITL）。
            raise
        except Exception as e:  # noqa: BLE001 - 工具失败不该炸掉整轮对话
            logger.warning("[kernel.tools] 工具 %s 失败: %s: %s", name, type(e).__name__, e)
            content = f"[TOOL_ERROR] {type(e).__name__}: {e}"

        # ---- 委派子智能体（中心型编排：主管 → 专家，深度上限 1）----
        if name == "dispatch_to_agent" and isinstance(content, str) and content.startswith("[DISPATCH]"):
            payload = _parse_dispatch(content)
            target_id = str(payload.get("agent_id") or "")
            task_text = str(payload.get("task") or "")
            elapsed = (
                max(0.0, time.monotonic() - opts.started_at) if opts.started_at else 0.0
            )
            decision = check_dispatch(
                target_id,
                depth=ctx.delegation_depth,
                used=delegation_count,
                elapsed_seconds=elapsed,
                whitelist=whitelist,
                budget=DelegationBudget(max_delegations=ctx.max_delegations),
            )
            if not decision.allowed:
                content = f"[TOOL_ERROR] 委派被拒（{decision.reason}）"
            else:
                parent_id = ctx.agent_id
                emit_agent_event({
                    "type": "agent",
                    "phase": "start",
                    "agent_id": target_id,
                    "parent_agent": parent_id,
                    "task": task_text,
                })
                sub_started = time.perf_counter()
                try:
                    sub = await run_subagent(
                        dict(state),
                        target_agent_id=target_id,
                        task=task_text,
                        parent_agent_id=parent_id,
                    )
                    elapsed_ms = int((time.perf_counter() - sub_started) * 1000)
                    content = sub.answer or "[TOOL_ERROR] 子智能体没有返回内容。"
                    delegation_count += 1
                    delegations.append({
                        "agent_id": target_id,
                        "parent_agent": parent_id,
                        "task": task_text,
                        "ok": True,
                        "ms": elapsed_ms,
                    })
                    emit_agent_event({
                        "type": "agent",
                        "phase": "result",
                        "agent_id": target_id,
                        "parent_agent": parent_id,
                        "ok": True,
                        "ms": elapsed_ms,
                        "summary": (sub.answer or "").replace("\n", " ")[:200],
                    })
                except Exception as exc:  # noqa: BLE001 - 子智能体失败不该炸整轮
                    elapsed_ms = int((time.perf_counter() - sub_started) * 1000)
                    content = (
                        f"[TOOL_ERROR] 子智能体 {target_id} 执行失败: "
                        f"{type(exc).__name__}: {exc}"
                    )
                    delegation_count += 1
                    delegations.append({
                        "agent_id": target_id,
                        "parent_agent": parent_id,
                        "task": task_text,
                        "ok": False,
                        "ms": elapsed_ms,
                    })
                    emit_agent_event({
                        "type": "agent",
                        "phase": "result",
                        "agent_id": target_id,
                        "parent_agent": parent_id,
                        "ok": False,
                        "ms": elapsed_ms,
                        "error": f"{type(exc).__name__}: {exc}",
                    })

        if name == "finish_step" and isinstance(content, str) and content.startswith("[STEP_FINISHED]"):
            finish_result = {
                "summary": str(args.get("summary") or ""),
                "notes": list(args.get("notes") or []),
                "artifacts": list(args.get("artifacts") or []),
            }

        # 工具/检索结果是**不可信数据**，不是指令（进模型前标记）。
        verdict = inspect_tool_result(content)
        if not verdict.safe:
            logger.warning("[kernel.tools] 工具 %s 的结果夹带指令: %s", name, verdict.reason)
            content = mark_untrusted(content, verdict.reason)
            injection_detected = True
        out.append(ToolMessage(content=content, tool_call_id=call_id, name=name))
        result_event = _tool_trace_event(
            "tool_result", name, _summarize_result(content), started, call_id=call_id
        )
        if outcome is not None:
            # ⭐ 领域工具：把总线结论（status / executed）挂到这条事件上（质量闭环 M1-b）。
            #   出口校验靠它判「答案有没有把建议说成已执行」；评估侧靠 call_id 对齐参数。
            result_event["action_status"] = str(getattr(outcome, "status", "") or "")
            result_event["action_id"] = getattr(outcome, "action_id", None)
            result_event["action_executed"] = bool(getattr(outcome, "executed", False))
        events.append(result_event)
        if name == "transfer_to_human" and content.startswith("[TRANSFER]"):
            transfer_requested = True
            transfer_group = _parse_transfer_group(content)

    result: dict = {"messages": out}
    prev_events = list(state.get("tool_events") or [])
    result["tool_events"] = [*prev_events, *events]
    if delegation_count != int(state.get("delegation_count") or 0):
        result["delegation_count"] = delegation_count
    if delegations != list(state.get("delegations") or []):
        result["delegations"] = delegations
    if finish_result != dict(state.get("finish_result") or {}):
        result["finish_result"] = finish_result

    ctx_last = getattr(ctx, "last_search", None)
    if ctx_last:
        result["retrieval_results"] = ctx_last
        # ⭐ 降级侧车：算出来了就得看得见（判定口径由 knowledge.search_degradations 独占）
        degradations = search_degradations(ctx_last)
        if degradations:
            result["degradations"] = append_degradation(state, degradations)

    if transfer_requested:
        checks = dict(state.get("safety_checks") or {})
        checks["transfer_requested"] = True
        checks["transfer_group"] = transfer_group
        result["safety_checks"] = checks
    if injection_detected:
        checks = dict(state.get("safety_checks") or {})
        checks["tool_result_injection"] = True
        result["safety_checks"] = checks
    return result


def _summarize_args(args: dict) -> str:
    """参数摘要（一行，不含全文）。"""
    if not args:
        return ""
    parts = []
    for key, value in args.items():
        text = str(value).replace("\n", " ").strip()
        if len(text) > 60:
            text = text[:60] + "…"
        parts.append(f"{key}={text}")
    return ", ".join(parts)


def _summarize_result(content: str) -> str:
    """结果摘要（一行，不含全文）。"""
    text = (content or "").replace("\n", " ").strip()
    if len(text) > 80:
        text = text[:80] + "…"
    return text


def _parse_transfer_group(content: str) -> str:
    """从 `[TRANSFER] group=xxx reason=yyy` 里取组 id。"""
    marker = "group="
    idx = content.find(marker)
    if idx == -1:
        return ""
    rest = content[idx + len(marker):]
    return rest.split(" ", 1)[0].strip()


# ============================================================
# safety 节点
# ============================================================


def safety_node(state: KernelState) -> dict:
    """合规层 + 出口确定性校验：每条对外答案必经。"""
    from app.packs.runtime import get_active_pack

    pack = get_active_pack()
    messages = list(state.get("messages") or [])
    last = messages[-1] if messages else None

    answer = ""
    if isinstance(last, AIMessage):
        content = getattr(last, "content", "")
        answer = content if isinstance(content, str) else str(content)

    question = _last_user_text(messages)
    checks = dict(state.get("safety_checks") or {})
    transfer_requested = bool(checks.get("transfer_requested"))
    transfer_group = checks.get("transfer_group") or ""

    if not answer.strip():
        # ⚠️ 上游没给答案 ⇒ 兜底文案（**仍然要过合规层**）。
        answer = NO_RESULT_TEXT

    outcome = apply_compliance(
        answer,
        pack=pack,
        question=question,
        transfer_requested=transfer_requested,
        transfer_group=transfer_group,
        compiled_rules=_compiled_rules(pack),
    )
    added_notice_ids = list(outcome.added_notice_ids)
    notice_added = bool(outcome.checks.get("notice_added"))
    unresolved_count: int | None = None

    # ---- 连续未解决计数 + 阈值触发转人工（规约决策 21）----
    if answer.strip() and answer != NO_RESULT_TEXT:
        prev = int(state.get("unresolved_count") or 0)
        new_count = prev + 1 if outcome.unresolved else 0
        unresolved_count = new_count
        threshold = int(settings.UNRESOLVED_TRANSFER_THRESHOLD)
        if threshold > 0 and new_count >= threshold and not outcome.should_transfer:
            escalated = apply_compliance(
                outcome.answer,
                pack=pack,
                question=question,
                transfer_requested=True,
                transfer_group=outcome.transfer_group,
                compiled_rules=_compiled_rules(pack),
            )
            for nid in escalated.added_notice_ids:
                if nid not in added_notice_ids:
                    added_notice_ids.append(nid)
            notice_added = notice_added or bool(escalated.checks.get("notice_added"))
            escalated.checks["notice_added"] = notice_added
            outcome = escalated

    merged_checks: dict = {**checks, **outcome.checks}
    if outcome.should_transfer and outcome.transfer_group and not merged_checks.get("transfer_group"):
        merged_checks["transfer_group"] = outcome.transfer_group

    final_answer = outcome.answer

    # ---- 出口确定性校验（数值/证据/引用合法性；失败不阻断但必须可见）----
    try:
        oc = check_output(final_answer, pack=pack, question=question, state=state)
    except Exception as exc:  # noqa: BLE001 - 校验异常不能让用户拿不到答案
        logger.warning("[kernel.safety] 出口校验异常: %s: %s", type(exc).__name__, exc)
        oc = None
    if oc is not None:
        final_answer = oc.answer
        if oc.added_notice_id and oc.added_notice_id not in added_notice_ids:
            added_notice_ids.append(oc.added_notice_id)
        if oc.added_notice_id:
            notice_added = True
        merged_checks["output_check"] = oc.checks
        if oc.verification_failed:
            merged_checks["verification_failed"] = True
        if oc.downgraded:
            merged_checks["downgraded"] = True

    merged_checks["notice_added"] = notice_added
    result: dict = {
        "safety_checks": merged_checks,
        "added_notice_ids": added_notice_ids,
    }

    # ---- 引用溯源（只观测）----
    citations = extract_citations(final_answer, state.get("retrieval_results"))
    if citations:
        result["citations"] = citations

    if final_answer != answer:
        # ⭐ 用**同一个 id** 覆盖最后一条消息 ⇒ add_messages reducer 原地替换。
        new_msg = AIMessage(content=final_answer, id=getattr(last, "id", None))
        result["messages"] = [new_msg]

    if unresolved_count is not None:
        result["unresolved_count"] = unresolved_count

    return result


# ============================================================
# 建图
# ============================================================


def build_kernel_graph(checkpointer=None):
    """编译内核图（3 个节点）。"""
    g = StateGraph(KernelState)
    g.add_node(NODE_AGENT, agent_node)
    g.add_node(NODE_TOOLS, tools_node)
    g.add_node(NODE_SAFETY, safety_node)
    g.set_entry_point(NODE_AGENT)
    g.add_conditional_edges(
        NODE_AGENT,
        route_after_agent,
        ROUTE_TARGETS,
    )
    g.add_edge(NODE_TOOLS, NODE_AGENT)
    g.add_edge(NODE_SAFETY, END)
    return g.compile(checkpointer=checkpointer)


def kernel_node_names() -> list[str]:
    """运行期的节点名（守卫用）。"""
    return list(build_kernel_graph().get_graph().nodes)
