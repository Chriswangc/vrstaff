"""
================================================================
模块名: app/tasks/harness_llm.py
作用: harness 的 **LLM 侧** —— 初始化器 / 工作者 / 验收（规约决策 32/33/34）
级别: 数字员工重构 · 切片 3
对应 SPEC: specs/anthropic-alignment-refactor-spec.md
          · 决策 32 初始化器：一次 LLM 调用出结构化计划；不合法重试一次，再不合法 FAILED
          · 决策 33 工作者：每步在全新上下文里跑工具循环，必须以 finish_step 结束；
            步内预算 15 次工具调用 / 10 分钟，触顶即该步失败并写明原因
          · 决策 34 验收：每步一次 LLM 验收调用，输出「通过 / 不通过 + 理由」
对应测试: tests/tasks/test_harness_llm_guard.py（提示词契约 / JSON 解析 / 收尾判据）
          tests/tasks/test_harness_budget_guard.py（预算触顶的纯函数口径）

设计思路:
  1. ⭐ 为什么**不**复用内核那张图：
     内核是「一问一答」的对话主链路（3 节点：agent / tools / safety），
     它的出口是**合规层**、它的终止条件是「模型不再调工具」。
     而工作者要的是：① 每步**全新上下文**（不是接着上一轮聊）、
     ② **必须**以结构化工具 `finish_step` 收尾（不靠自由文本）、
     ③ 步内**预算**触顶要显式失败。
     ⇒ 硬塞进内核就得给内核加「模式」开关 ⇒ 对话主链路（切片 1 最重的守卫区）
       每次都要被牵动。
     ⇒ 这里另起一个**独立执行器**，但**复用**内核的零件：
       `build_builtin_tools`（工具与描述）/ `build_domain_tools`（按身份裁剪）/
       `chat_invoke`（唯一 LLM 出口）/ `inspect_tool_result`（注入守卫）。
  2. ⭐ `finish_step` **不进内核内置工具表**：
     规约决策 24 的内核工具表是封闭的（6 个）⇒ 加第 7 个会破掉那份表，
     而 `tests/kernel/` 里有多条守卫按那张表断言。
     ⇒ `finish_step` 是**任务层**的工具（决策 33 明确要求它存在）。
  3. ⭐ 所有 LLM 调用都走 `chat_invoke`：
     否则就没有熔断 / 限流 / token 计量（守卫：
     `tests/observability/test_llm_resilience_guard.py::test_no_direct_llm_invoke_in_business_code`）。
  4. ⭐ 验收不通过 ⇒ **带理由**重做一次（决策 34）：
     重做次数是**入参**（`retry_used`）而不是内部状态 ⇒ 规则可穷举证明。
================================================================
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from app.tasks.harness import (
    Budget,
    Plan,
    StepContext,
    step_budget_verdict,
    validate_plan,
)

logger = logging.getLogger(__name__)

#: 工作者收尾工具的名字（决策 33：「必须以 finish_step(summary, notes, artifacts) 结束」）。
FINISH_STEP_TOOL = "finish_step"

#: LLM 调用归节点名（写进 trace span，让「这次调用是 harness 发的」有据可查）。
NODE_INITIALIZER = "harness_init"
NODE_WORKER = "harness_worker"
NODE_ACCEPTANCE = "harness_accept"


# ============================================================
# 提示词（**产品常量** —— 假 LLM 按特征串匹配它们，见 scripts/dev/fake_llm_server.py）
# ============================================================


#: 初始化器的 system 提示词。⭐ 第一行是**特征串**：假 LLM 按它匹配剧本。
INITIALIZER_SYSTEM_PROMPT = """[harness:initializer] 你是任务规划器。把一个任务目标拆成可执行的步骤。
只输出**一个 JSON 对象**，不要解释、不要代码块标记，格式：
{"steps": [{"index": 1, "title": "步骤标题", "acceptance": "这一步怎样算做完（可判定）"}]}
要求：步骤数不超过 {max_steps}；每一步都必须有非空且可判定的 acceptance；index 从 1 递增。
目标：{goal}
岗位：{employee}
可用工具：{tools}
"""

#: 重新规划时的追加指令（决策 32 的「重试一次」）。
INITIALIZER_RETRY_SUFFIX = """
上一次的计划**不合法**，问题如下：
{problems}
请只输出修正后的 JSON 对象（同样的格式，不要任何其他文字）。
"""

#: 工作者的 system 提示词。⭐ 第一行是**特征串**。
WORKER_SYSTEM_PROMPT = """[harness:worker] 你是任务工作者，一次只做**一步**。
你看到的是：目标 + 计划 + 进度 + 前面各步的笔记 + 你的岗位身份 + 可用工具。
⛔ 不用向用户提问（无人值守）：遇到歧义就按合理假设继续，并把假设写进 notes。
✅ 必须以 `finish_step` 工具收尾（summary=这一步做完了什么，notes=要带走的笔记，
   artifacts=产物）；不要用自由文本代替收尾。
{extra}
"""

#: 验收的 system 提示词。⭐ 第一行是**特征串**。
ACCEPTANCE_SYSTEM_PROMPT = """[harness:acceptance] 你是验收员。判断这一步是否**真的**达成了验收标准。
只输出**一个 JSON 对象**，不要解释、不要代码块标记，格式：
{"passed": true, "reason": "判定理由（一句话）"}
验收标准：{criteria}
本步结果摘要：{summary}
本步动作账本：{actions}
"""


# ============================================================
# JSON 解析（容错）
# ============================================================


def extract_json_object(text: str) -> dict | None:
    """从模型正文里**抠出**一个 JSON 对象；抠不出返回 None。

    ⭐ 为什么要有这一层：让模型"只输出 JSON"是**祈使**，不是保证 ——
      真实模型经常带一句"好的，这是计划："或 ```json 包裹。
      ⇒ 解析失败**必须**显式变成"不合法"（决策 32 的重试才有意义），
        而不是让一个 `json.loads` 异常把整条任务带崩。
    """
    if not text:
        return None
    cleaned = text.strip()
    cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(cleaned)):
        ch = cleaned[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    data = json.loads(cleaned[start : i + 1])
                except (TypeError, ValueError):
                    return None
                return data if isinstance(data, dict) else None
    return None


def _response_text(response: Any) -> str:
    """模型响应 → 纯文本。"""
    content = getattr(response, "content", "")
    return content if isinstance(content, str) else str(content)


def _fill(template: str, **values: Any) -> str:
    """按 `{名字}` 占位符填模板。

    ⭐ 为什么不用 `str.format`：提示词里**带着 JSON 示例**（`{"steps": ...}`）⇒
    `format` 会把那些花括号当占位符解析 ⇒ `KeyError: '"steps"'`。
    ⇒ 这里做**字面替换**：占位符是 `{max_steps}` 这种带名字的形式，
      不会与 JSON 示例里的 `{"steps"` 撞。
    """
    out = template
    for key, value in values.items():
        out = out.replace("{" + key + "}", str(value))
    return out


# ============================================================
# 收尾工具（决策 33）
# ============================================================


class _FinishStepInput(BaseModel):
    """`finish_step` 的入参（决策 33 的三个字段）。"""

    summary: str = Field(description="这一步做完了什么（一句话结论）")
    notes: list[str] = Field(
        default_factory=list,
        description="要带给后面步骤的笔记（事实 / 结论 / 踩过的坑）",
    )
    artifacts: list[str] = Field(
        default_factory=list, description="这一步的产物（文件名 / 工单号 / 链接）"
    )


def build_finish_step_tool(sink: dict) -> BaseTool:
    """构造 `finish_step` 工具（结果写进 `sink`）。

    ⭐ 为什么用 `sink` 而不是返回值：
      工具的返回值会回到**模型**（模型看到的是「已收尾」），
      而 harness 需要的是**结构化**的 summary/notes/artifacts ⇒ 单独收进 sink。
    """

    def _finish_step(summary: str, notes: list[str] | None = None,
                     artifacts: list[str] | None = None) -> str:
        sink["summary"] = summary
        sink["notes"] = list(notes or [])
        sink["artifacts"] = list(artifacts or [])
        return "[STEP_FINISHED] 本步已收尾。"

    return StructuredTool(
        name=FINISH_STEP_TOOL,
        description=(
            "结束当前这一步。**何时用**：这一步的目标已经达成（或者确定做不成）时，"
            "在给出任何自由文本回答之前调用它。**怎么用**："
            "summary=这一步做完了什么（一句话）；notes=要带给后面步骤的笔记；"
            "artifacts=这一步的产物。**返回什么**：`[STEP_FINISHED] 本步已收尾。`。"
            "**出错怎么办**：不调用它就结束对话 ⇒ 本步会被判失败"
            "（步骤必须以本工具收尾，不靠自由文本）。"
        ),
        args_schema=_FinishStepInput,
        func=_finish_step,
    )


# ============================================================
# 初始化器（决策 32）
# ============================================================


def initializer(
    *,
    goal: str,
    employee: str = "",
    tools: Sequence[Mapping[str, Any]] = (),
    max_steps: int = 10,
    llm: Any = None,
) -> tuple[Plan | None, list[str]]:
    """**初始化器**：一次 LLM 调用出结构化计划（决策 32）。

    :returns: (合法计划 | None, 问题清单)
      · 合法 ⇒ (plan, [])；
      · 重试一次后仍不合法 ⇒ (None, problems) ⇒ 调用方把任务置 FAILED。

    ⭐ 「重试一次」的次数是**写死的一次**（决策 32 明写）⇒
      最多两次 LLM 调用，之后任务 FAILED（不无限重试，也不静默接受坏计划）。
    """
    from app.utils.llm import chat_invoke, get_llm

    base_llm = llm if llm is not None else get_llm()
    tool_lines = "\n".join(
        f"- {t.get('name', '?')}: {(t.get('description') or '')[:120]}" for t in tools
    )
    prompt = _fill(
        INITIALIZER_SYSTEM_PROMPT,
        max_steps=max_steps,
        goal=goal or "(空)",
        employee=employee or "(未指定)",
        tools=tool_lines or "(无)",
    )
    messages: list[Any] = [SystemMessage(content=prompt), HumanMessage(content=goal or "请规划这个任务。")]

    problems: list[str] = []
    for attempt in range(2):
        response = chat_invoke(base_llm, messages, node=NODE_INITIALIZER)
        text = _response_text(response)
        raw = extract_json_object(text)
        if raw is None:
            problems = [f"第 {attempt + 1} 次：模型没有返回可解析的 JSON"]
        else:
            plan, found = validate_plan(raw, max_steps=max_steps)
            if plan is not None:
                return plan, []
            problems = found
        # ---- 重试（把问题带回去，决策 32）----
        messages = [
            *messages,
            AIMessage(content=text),
            HumanMessage(
                content=_fill(INITIALIZER_RETRY_SUFFIX, problems="\n".join(problems))
            ),
        ]
    return None, problems


# ============================================================
# 工作者（决策 33）
# ============================================================


@dataclass
class WorkerResult:
    """一步的执行结论。"""

    ok: bool
    summary: str = ""
    notes: tuple[str, ...] = ()
    artifacts: tuple[str, ...] = ()
    reason: str = ""
    #: 触顶/未收尾/异常 的**类别**（`tool_calls` / `seconds` / `no_finish_step` / `error`）
    kind: str = ""
    tool_calls: int = 0
    #: True = 动作停在待审批（任务已被总线挂起 ⇒ 本步**暂停**，不是失败）
    paused: bool = False
    extra: dict = field(default_factory=dict)
    #: ⭐⭐ 这一步**观察到的降级**（`{stage, reason}` 列表）。
    #:
    #: ⭐ 为什么任务路径要**自己产出**降级：
    #:   任务执行链 = harness（初始化器 → 工作者 → 验收），**不经**内核那张
    #:   3 节点图 ⇒ 图侧的 `degradations` 侧车**不在**任务路径上
    #:   ⇒ 以前任务**永远**没有降级明细 ⇒ 前端「有降级」标记在真实任务上
    #:   **从不出现**（"可计算" ≠ "看得见" 同族）。
    #:
    #: ⭐ 判定口径**不在这里**写 —— 由 `kernel.knowledge.search_degradations`
    #:   独占（内核图路也用它）⇒ 两条路径对"什么算降级"是**同一份**判定；
    #:   另写一份就是两份真相源 ⇒ 界面上会出现"同一个降级，对话里标了、
    #:   任务里没标"。
    degradations: tuple[dict, ...] = ()


def _tool_descriptions(tools: Sequence[BaseTool]) -> list[dict]:
    """工具清单（给提示词用）。"""
    return [{"name": t.name, "description": (t.description or "")[:200]} for t in tools]


def _current_step_instructions(ctx: StepContext) -> str:
    """当前步的「执行说明」段落（自定义工作流模式）。

    ⭐ 为什么**只给当前步**: 把全部步骤的说明都罗列出来, 工作者会把别的
    步的指令当成本步的动作 ⇒ 反而更危险。
    ⭐ 为什么没有也**保留这一段**（写 "(无)"）: 段落本身恒在 ⇒ 工作者不会
    因为"这轮没有这一段"而怀疑提示词被截断; 初始化器出的计划没有
    instructions ⇒ 这一段是 "(无)", **既有行为逐字不变**。
    """
    step = ctx.plan.step(ctx.current_index)
    text = (getattr(step, "instructions", "") or "").strip()
    return f"本步执行说明：{text or '(无)'}"


def worker_step(
    *,
    ctx: StepContext,
    pack: Any,
    budget: Budget | None = None,
    llm: Any = None,
    permitted_doc_ids: Sequence[str] | None = None,
    user_id: str = "",
    user_roles: Sequence[str] = (),
    team_id: str = "",
    task_id: str = "",
    requested_by: str = "",
    retry_reason: str = "",
    should_pause: Callable[[], bool] | None = None,
) -> WorkerResult:
    """**工作者**：在**全新上下文**里跑完一步（决策 33）。

    ⭐ 「全新上下文」的落地方式：每一步的 messages 从零开始 ——
      上一轮的消息**不继承**，跨步的记忆**只**走 `ctx.notes`（决策 33 的原话：
      「读到的是目标 + 计划 + 进度 + 全部笔记 + 岗位身份 + 工具」）。
    """
    from app.kernel.pack_tools import build_domain_tools
    from app.kernel.tools import ToolContext, build_builtin_tools
    from app.utils.llm import chat_invoke, get_llm

    budget = budget or Budget()
    base_llm = llm if llm is not None else get_llm()

    tool_ctx = ToolContext(
        pack=pack,
        permitted_doc_ids=list(permitted_doc_ids or []) or None,
        user_id=user_id,
        user_roles=list(user_roles),
        team_id=team_id,
        # ⭐ 决策 37：无人值守第一版**不绑定** `ask_user` ⇒ 工作者不会挂起等人。
        ask_user_enabled=False,
        graph_enabled=bool(getattr(pack, "graph_enabled", False)),
        current_employee=ctx.employee_id,
    )
    builtin = build_builtin_tools(tool_ctx)
    domain = build_domain_tools(pack, ctx.employee_id)
    domain_names = {t.name for t in domain}

    sink: dict = {}
    finish_tool = build_finish_step_tool(sink)
    tools = [*builtin, *domain, finish_tool]

    extra = ""
    if retry_reason:
        extra = f"\n⚠️ 上一次尝试**没通过验收**：{retry_reason}\n请据此改进后重做这一步。\n"

    messages: list[Any] = [
        SystemMessage(content=_fill(WORKER_SYSTEM_PROMPT, extra=extra)),
        HumanMessage(
            content=(
                f"目标：{ctx.goal}\n"
                f"当前身份：{ctx.employee_name or ctx.employee_id or '主管'}\n"
                f"已有笔记：\n"
                + ("\n".join(f"- {n}" for n in ctx.notes) if ctx.notes else "- (无)")
                + "\n\n"
                + ctx.progress_text()
                + "\n\n"
                + _current_step_instructions(ctx)
                + "\n\n可用工具："
                + ", ".join(t.name for t in tools)
            )
        ),
    ]

    bound = base_llm.bind_tools(tools) if tools else base_llm
    started = time.perf_counter()
    tool_calls = 0
    #: ⭐⭐ 本步观察到的**降级**（累积，见 `WorkerResult.degradations` 的说明）。
    #:
    #: ⚠️ 为什么**每次工具调用后**都看一眼，而不是只在收尾时看:
    #:   `ToolContext.last_search` 是**最近一次** `knowledge_search` 的结果
    #:   ⇒ 只在最后读一次的话，中间那次检索挂掉的事实会被后一次覆盖
    #:   ⇒ 降级"消失"且**没有任何报错**。
    degradations: list[dict] = []

    def _collect_degradations() -> None:
        """把工具上下文里**新出现**的检索降级并进累积列表。"""
        from app.kernel.knowledge import search_degradations

        for entry in search_degradations(getattr(tool_ctx, "last_search", None)):
            if entry not in degradations:
                degradations.append(entry)

    while True:
        response = chat_invoke(bound, messages, node=NODE_WORKER)
        messages.append(response)
        calls = list(getattr(response, "tool_calls", []) or [])
        if not calls:
            # ⭐ 决策 33：步骤**必须**以 finish_step 结束 ⇒ 自由文本收尾 = 失败。
            _collect_degradations()
            return WorkerResult(
                ok=False,
                reason="步骤没有以 finish_step 结束（模型给了自由文本）",
                kind="no_finish_step",
                tool_calls=tool_calls,
                degradations=tuple(degradations),
            )

        for call in calls:
            name = call.get("name") or ""
            args = call.get("args") or {}
            call_id = call.get("id") or ""
            tool = next((t for t in tools if t.name == name), None)
            if tool is None:
                content = f"[TOOL_ERROR] 未知工具 {name!r}"
            else:
                content = _invoke_one(
                    tool,
                    name,
                    args,
                    domain_names=domain_names,
                    task_id=task_id,
                    step_index=ctx.current_index,
                    requested_by=requested_by,
                )
            messages.append(ToolMessage(content=content, tool_call_id=call_id, name=name))
            # ⭐⭐ 每跑一次工具就**看一眼**检索降级 ——
            #   `last_search` 是「最近一次」检索的结果 ⇒ 只在收尾看一次的话，
            #   中间那次检索挂掉的事实会被后一次覆盖 ⇒ 降级"消失"且无任何报错。
            _collect_degradations()
            # ⭐ **每一次工具调用都计入预算**（含收尾这一次）——
            #   否则「第 16 次才收尾」的步会绕过预算：它已经超了上限，
            #   却因为"收尾了"而被判成功 ⇒ 预算成了一句空话。
            tool_calls += 1
            verdict = step_budget_verdict(
                tool_calls=tool_calls, elapsed_seconds=time.perf_counter() - started
            )
            if not verdict.ok:
                # ⭐ 触顶即该步失败，且**写明是哪一维爆了**（决策 33）。
                return WorkerResult(
                    ok=False,
                    reason=verdict.reason,
                    kind=verdict.kind,
                    tool_calls=tool_calls,
                    degradations=tuple(degradations),
                )

            # ⭐ 2026-12-16 评审修复: **每跑一次工具就查一次暂停** —— 此前只在
            #   整批 tool_calls 之后检查, 同一条 AIMessage 里的后续调用 (含
            #   finish_step) 会在任务已被总线挂成 WAITING_APPROVAL 后继续执行
            #   ⇒ 步骤被判成功、任务接着往下跑。
            if should_pause is not None and should_pause():
                return WorkerResult(
                    ok=False,
                    reason="动作停在待审批，步骤暂停等待人工批准",
                    kind="waiting_approval",
                    tool_calls=tool_calls,
                    paused=True,
                    degradations=tuple(degradations),
                )

            if name == FINISH_STEP_TOOL:
                return WorkerResult(
                    ok=True,
                    summary=str(sink.get("summary") or ""),
                    notes=tuple(str(x) for x in (sink.get("notes") or [])),
                    artifacts=tuple(str(x) for x in (sink.get("artifacts") or [])),
                    tool_calls=tool_calls,
                    degradations=tuple(degradations),
                )

        verdict = step_budget_verdict(
            tool_calls=tool_calls, elapsed_seconds=time.perf_counter() - started
        )
        if not verdict.ok:
            # ⭐ 触顶即该步失败，且**写明是哪一维爆了**（决策 33）。
            return WorkerResult(
                ok=False,
                reason=verdict.reason,
                kind=verdict.kind,
                tool_calls=tool_calls,
                degradations=tuple(degradations),
            )
        if should_pause is not None and should_pause():
            # ⭐ 动作停在待审批 ⇒ 本步**暂停**（不是失败）：任务已被总线挂起。
            return WorkerResult(
                ok=False,
                reason="动作停在待审批，步骤暂停等待人工批准",
                kind="waiting_approval",
                tool_calls=tool_calls,
                paused=True,
                degradations=tuple(degradations),
            )


def _invoke_one(
    tool: BaseTool,
    name: str,
    args: dict,
    *,
    domain_names: set[str],
    task_id: str,
    step_index: int,
    requested_by: str,
) -> str:
    """执行一个工具并返回**文本**结果。

    ⭐ 领域工具（包自带）走**任务作用域**（真 task_id）⇒ 动作有归属、
      EXTERNAL 档能建审批单并挂起任务（决策 27 / 36）。
    ⭐ 内置工具走普通路径（它们全是只读，不需要归属）。
    """
    from app.kernel.tool_guard import inspect_tool_result, mark_untrusted

    try:
        if name in domain_names:
            from app.actions.task import task_action_scope

            with task_action_scope(
                task_id, step_index=step_index, requested_by=requested_by
            ):
                result = tool.invoke({"name": name, "args": args, "id": "", "type": "tool_call"})
        else:
            result = tool.invoke({"name": name, "args": args, "id": "", "type": "tool_call"})
        if isinstance(result, ToolMessage):
            content = result.content if isinstance(result.content, str) else str(result.content)
        elif isinstance(result, str):
            content = result
        else:
            content = str(result)
    except Exception as exc:  # noqa: BLE001 - 单个工具失败不该炸掉整步
        logger.warning("[harness] 工具 %s 失败: %s: %s", name, type(exc).__name__, exc)
        content = f"[TOOL_ERROR] {type(exc).__name__}: {exc}"

    # ⭐ 工具结果是**不可信数据**（与内核同一道注入守卫）。
    verdict = inspect_tool_result(content)
    if not verdict.safe:
        content = mark_untrusted(content, verdict.reason)
    return content


# ============================================================
# 验收（决策 34）
# ============================================================


def acceptance(
    *,
    criteria: str,
    summary: str,
    actions: Sequence[str] = (),
    llm: Any = None,
) -> tuple[bool, str]:
    """**验收**：一次 LLM 调用判「通过 / 不通过 + 理由」（决策 34）。

    :returns: (是否通过, 理由)

    ⭐ 解析不出来 ⇒ **判不通过**（保守）：
      判不出真伪时放行 = 「看起来在验收、其实没验」。
      理由里写明"验收输出无法解析"，这样重做一次后仍失败时，
      任务 FAILED 的原因里能看出是**验收环节**坏了，而不是步骤没做。
    """
    from app.utils.llm import chat_invoke, get_llm

    base_llm = llm if llm is not None else get_llm()
    prompt = _fill(
        ACCEPTANCE_SYSTEM_PROMPT,
        criteria=criteria or "(未写验收标准)",
        summary=summary or "(无结果摘要)",
        actions="\n".join(f"- {a}" for a in actions) or "(无动作)",
    )
    response = chat_invoke(
        base_llm, [SystemMessage(content=prompt), HumanMessage(content="请给出验收结论。")],
        node=NODE_ACCEPTANCE,
    )
    raw = extract_json_object(_response_text(response))
    if raw is None:
        return False, "验收输出无法解析为 JSON（判定不通过）"
    passed = bool(raw.get("passed"))
    reason = str(raw.get("reason") or "").strip()
    if not reason:
        reason = "通过（验收未写明理由）" if passed else "不通过（验收未写明理由）"
    return passed, reason


__all__ = [
    "ACCEPTANCE_SYSTEM_PROMPT",
    "FINISH_STEP_TOOL",
    "INITIALIZER_SYSTEM_PROMPT",
    "NODE_ACCEPTANCE",
    "NODE_INITIALIZER",
    "NODE_WORKER",
    "WORKER_SYSTEM_PROMPT",
    "WorkerResult",
    "acceptance",
    "build_finish_step_tool",
    "extract_json_object",
    "initializer",
    "worker_step",
]
