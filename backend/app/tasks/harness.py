"""
================================================================
模块名: app/tasks/harness.py
作用: 长时运行 harness 的**纯函数内核** —— 计划结构、步骤推进、预算触顶、
      验收重做、续跑点、审批分叉
级别: 数字员工重构 · 切片 3（规约决策 30-39）
对应 SPEC: specs/anthropic-alignment-refactor-spec.md
          · 决策 30 状态机沿用现有 9 个状态，不新增状态
          · 决策 31 计划结构 steps[]（序号/标题/验收标准/状态/结果摘要/笔记/产物）
          · 决策 32 初始化器：一次 LLM 调用出结构化计划，步数上限 10，
            每步必须有非空验收标准；不合法则重试一次，再不合法任务 FAILED
          · 决策 33 工作者：每步在全新上下文里跑，步内预算 15 次工具调用 / 10 分钟，
            触顶即该步失败并写明原因
          · 决策 34 验收：每步一次验收调用；不通过带理由重做一次；再不通过该步失败
          · 决策 35 持久化与续跑：EXECUTING 的任务从库里未完成的步骤续跑
          · 决策 36 审批：停进待审批 ⇒ WAITING_APPROVAL；批准 ⇒ 重入当前步骤；
            拒绝 ⇒ CANCELLED
对应测试: tests/tasks/test_harness_budget_guard.py（预算触顶 + 续跑 + 验收重做
          + 审批分叉 + 计划校验）

设计思路:
  1. ⭐ 为什么这一层是**纯函数**（规约「测试接缝」第三条明确要求）:
     「harness 的计划与步骤推进」是第三测试接缝 ⇒ 输入输出都是数据 ⇒
     状态推进、预算触顶、失败收敛都能**脱离数据库与 LLM** 单独证明。
     ⇒ 这里**不 import** repo / LLM 客户端 / 任何有副作用的东西。
  2. ⭐ 为什么「预算」要有三种触顶而不是一种:
     步数触顶（计划太长）、工具调用触顶（步内循环打转）、时长触顶（外部调用卡住）
     是**三种不同的病** ⇒ 必须**分别**显式失败并写明原因 ——
     合成一个「预算超了」的话，用户看到的是「卡了」，而不是「哪一维爆了」。
  3. ⭐ 为什么验收「重做一次」写进纯函数而不是 worker 里:
     「重做一次」是**规则**（不通过 ⇒ 再来一次 ⇒ 再不通过才失败），
     规则写在纯函数里 ⇒ 它能被**穷举**证明（0/1/2 次不通过分别落到哪条分支）。
  4. ⭐ 为什么审批分叉也在这里:
     审批的两个结局（批准重入 / 拒绝取消）都是**状态判据** ⇒ 与状态机同族 ⇒
     放在纯函数里 ⇒ 守卫能证明「WAITING_APPROVAL 不被当成失败」。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

# ============================================================
# 步骤状态（规约决策 31：每步含「待执行 / 执行中 / 通过 / 失败」）
# ============================================================

STEP_PENDING = "pending"
STEP_RUNNING = "running"
STEP_PASSED = "passed"
STEP_FAILED = "failed"

#: 步骤的合法状态集合 —— 纯数据的白名单，不接受「未知状态」（⇒ 宁可吵，不可静默）
STEP_STATUSES: frozenset[str] = frozenset(
    {STEP_PENDING, STEP_RUNNING, STEP_PASSED, STEP_FAILED}
)

# ============================================================
# 预算初值（规约决策 32/33 + 表格「初始值」行）
#   ⚠️ 表格明写「切片 3 之后按实测调整」⇒ 这三个数是**初值**，不是铁律；
#      但「触顶必须显式失败并写明原因」是铁律。
# ============================================================

#: 计划最多几步（决策 32）
MAX_STEPS = 10
#: 每步最多几次工具调用（决策 33）
MAX_TOOL_CALLS_PER_STEP = 15
#: 每步最多多少秒（决策 33）
MAX_STEP_SECONDS = 600


@dataclass(frozen=True)
class Step:
    """计划里的**一步**（规约决策 31 的字段集合）。"""

    index: int
    title: str
    acceptance: str
    status: str = STEP_PENDING
    summary: str = ""
    notes: tuple[str, ...] = ()
    artifacts: tuple[str, ...] = ()
    #: ⭐⭐「本步怎么做」—— 给人写的执行说明（自定义工作流模式新增）。
    #:
    #: ⚠️ **必须追加在字段列表的最后**: 既有守卫大量用**位置参数**构造
    #:   `Step(1, "t", "a")`（tests/tasks/test_harness_budget_guard.py 等）
    #:   ⇒ 插在中间会把 "a" 读成 status, 全线炸。
    #:
    #: ⚠️ 它是**可选**的: 初始化器出的计划没有这个字段 ⇒ 空串 ⇒
    #:   工作者提示词里那一段显示 "(无)"，既有行为**逐字不变**。
    instructions: str = ""

    def to_dict(self) -> dict:
        """落库形态（`tasks.plan_json` 里的一段）。"""
        return {
            "index": self.index,
            "title": self.title,
            "acceptance": self.acceptance,
            "status": self.status,
            "summary": self.summary,
            "notes": list(self.notes),
            "artifacts": list(self.artifacts),
            "instructions": self.instructions,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> Step:
        """从落库形态还原（字段缺失 ⇒ 空值，不抛 —— 旧计划不该让任务崩）。"""
        return cls(
            index=int(raw.get("index") or 0),
            title=str(raw.get("title") or ""),
            acceptance=str(raw.get("acceptance") or ""),
            status=str(raw.get("status") or STEP_PENDING),
            summary=str(raw.get("summary") or ""),
            notes=tuple(str(x) for x in (raw.get("notes") or ())),
            artifacts=tuple(str(x) for x in (raw.get("artifacts") or ())),
            instructions=str(raw.get("instructions") or ""),
        )


@dataclass(frozen=True)
class Plan:
    """一份计划（决策 31）。"""

    steps: tuple[Step, ...] = ()

    def to_dict(self) -> dict:
        return {"steps": [s.to_dict() for s in self.steps]}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any] | None) -> Plan:
        raw = raw or {}
        steps = raw.get("steps")
        if not isinstance(steps, Sequence):
            return cls()
        return cls(steps=tuple(Step.from_dict(s) for s in steps if isinstance(s, Mapping)))

    def step(self, index: int) -> Step | None:
        for s in self.steps:
            if s.index == index:
                return s
        return None


@dataclass(frozen=True)
class Budget:
    """一步的预算（决策 33）。"""

    max_tool_calls: int = MAX_TOOL_CALLS_PER_STEP
    max_seconds: float = float(MAX_STEP_SECONDS)

    def to_dict(self) -> dict:
        return {"max_tool_calls": self.max_tool_calls, "max_seconds": self.max_seconds}


# ============================================================
# 判据 1：初始化器产物的校验（决策 32）
# ============================================================


def validate_plan(raw: Any, *, max_steps: int = MAX_STEPS) -> tuple[Plan | None, list[str]]:
    """校验初始化器产出的计划。

    :returns: (合法计划 | None, 问题清单)
      ⭐ 问题清单**逐条**给 ⇒ 初始化器可以据此重试（决策 32：重试一次）。

    校验四件事:
      ① 结构：必须有 `steps` 列表；
      ② 步数：不超过 `max_steps`（决策 32 的上限 10）；
      ③ 每步：序号 + 标题 + **非空验收标准**（决策 32 明写「每步必须有非空验收标准」）；
      ④ 状态：只能是白名单里的四种（未知状态 ⇒ 报错，不静默当 pending）。
    """
    problems: list[str] = []
    if not isinstance(raw, Mapping):
        return None, [f"计划不是对象: {type(raw).__name__}"]
    steps_raw = raw.get("steps")
    if not isinstance(steps_raw, Sequence) or isinstance(steps_raw, (str, bytes)):
        return None, ["计划里没有 steps 列表"]
    if not steps_raw:
        return None, ["计划里一步都没有"]
    if len(steps_raw) > max_steps:
        problems.append(f"步数 {len(steps_raw)} 超过上限 {max_steps}")

    steps: list[Step] = []
    for i, s in enumerate(steps_raw):
        if not isinstance(s, Mapping):
            problems.append(f"第 {i + 1} 步不是对象")
            continue
        title = str(s.get("title") or "").strip()
        acceptance = str(s.get("acceptance") or "").strip()
        if not title:
            problems.append(f"第 {i + 1} 步没有标题")
        if not acceptance:
            problems.append(f"第 {i + 1} 步没有非空验收标准")
        status = str(s.get("status") or STEP_PENDING)
        if status not in STEP_STATUSES:
            problems.append(f"第 {i + 1} 步的状态未知: {status!r}")
            status = STEP_PENDING
        steps.append(
            Step(
                index=int(s.get("index") or (i + 1)),
                title=title,
                acceptance=acceptance,
                status=status,
                summary=str(s.get("summary") or ""),
                notes=tuple(str(x) for x in (s.get("notes") or ())),
                artifacts=tuple(str(x) for x in (s.get("artifacts") or ())),
            )
        )
    # 序号必须**唯一且递增**（决策 31 的「序号」字段不是装饰）：
    #   · 重复 ⇒ `advance(plan, index)` 一次会改**两步** ⇒ 状态错乱，
    #     而且症状是「某步莫名完成」，不会自己报错；
    #   · 乱序 ⇒ `step_context` 按「index < 当前步」收笔记 ⇒ 笔记会漏收/多收，
    #     跨步记忆悄悄少了一段。
    indices = [s.index for s in steps]
    duplicates = sorted({i for i in indices if indices.count(i) > 1})
    if duplicates:
        problems.append(f"步骤序号重复: {duplicates}")
    if indices != sorted(indices):
        problems.append(f"步骤序号必须递增: {indices}")
    if problems:
        return None, problems
    return Plan(steps=tuple(steps)), []


# ============================================================
# 判据 2：步骤推进与续跑（决策 35）
# ============================================================


def next_step(plan: Plan) -> Step | None:
    """**首个未完成**的步骤（续跑点，决策 35）。

    ⭐ 判定口径 = 「不是 passed 的第一步」⇒
      · PENDING / RUNNING 都算未完成 ⇒ 崩溃重启后 RUNNING 的那步会被**接着跑**
        （决策 35：EXECUTING 的任务从库里未完成的步骤续跑）；
      · FAILED 之后**不再**自动续跑（失败是**结论**，不是「还没做完」）——
        失败收敛由 `plan_outcome` 判。
    """
    for s in plan.steps:
        if s.status != STEP_PASSED:
            return s
    return None


def advance(
    plan: Plan,
    index: int,
    *,
    status: str,
    summary: str = "",
    notes: Sequence[str] = (),
    artifacts: Sequence[str] = (),
) -> Plan:
    """推进某一步的状态（纯函数 ⇒ 返回新计划，不改原对象）。"""
    if status not in STEP_STATUSES:
        raise ValueError(f"未知步骤状态: {status!r}")
    steps = tuple(
        replace(
            s,
            status=status,
            summary=summary or s.summary,
            notes=tuple(notes) if notes else s.notes,
            artifacts=tuple(artifacts) if artifacts else s.artifacts,
        )
        if s.index == index
        else s
        for s in plan.steps
    )
    return Plan(steps=steps)


def plan_outcome(plan: Plan) -> str:
    """整份计划的收敛结果：`running` / `passed` / `failed`。

    ⭐ 口径（决策 30/34）：
      · 任一步 FAILED ⇒ 整份计划 **failed**（不继续后面的步）；
      · 全部 PASSED ⇒ **passed**；
      · 否则 ⇒ **running**（还有未完成的步）。
    """
    if not plan.steps:
        return "running"
    if any(s.status == STEP_FAILED for s in plan.steps):
        return "failed"
    if all(s.status == STEP_PASSED for s in plan.steps):
        return "passed"
    return "running"


# ============================================================
# 判据 3：预算触顶（决策 33）—— 三种触顶分别显式失败
# ============================================================


@dataclass(frozen=True)
class BudgetVerdict:
    """预算判定的结论（**三档**触顶分别写明原因）。"""

    ok: bool
    reason: str = ""
    kind: str = ""  # tool_calls | seconds | steps

    def to_dict(self) -> dict:
        return {"ok": self.ok, "reason": self.reason, "kind": self.kind}


def step_budget_verdict(
    *,
    tool_calls: int,
    elapsed_seconds: float,
    budget: Budget = Budget(),
) -> BudgetVerdict:
    """一步之内的预算判定。

    ⭐ 三种触顶**分别**给原因（决策 33：「触顶即该步失败并写明原因」）：
      · 工具调用数触顶 ⇒ `tool_calls`；
      · 时长触顶 ⇒ `seconds`；
      · 步数触顶不在这里（那是**计划**级的，见 `plan_budget_verdict`）。
    """
    if tool_calls > budget.max_tool_calls:
        return BudgetVerdict(
            ok=False,
            kind="tool_calls",
            reason=(
                f"工具调用触顶：{tool_calls} 次 > 上限 {budget.max_tool_calls} 次"
                "（该步失败 —— 反复调同一个工具就是打转）"
            ),
        )
    if elapsed_seconds > budget.max_seconds:
        return BudgetVerdict(
            ok=False,
            kind="seconds",
            reason=(
                f"时长触顶：{elapsed_seconds:.1f} 秒 > 上限 {budget.max_seconds:.0f} 秒"
                "（该步失败 —— 外部调用卡住了）"
            ),
        )
    return BudgetVerdict(ok=True)


def plan_budget_verdict(plan: Plan, *, max_steps: int = MAX_STEPS) -> BudgetVerdict:
    """计划级预算（步数触顶，决策 32）。"""
    n = len(plan.steps)
    if n > max_steps:
        return BudgetVerdict(
            ok=False,
            kind="steps",
            reason=f"步数触顶：{n} 步 > 上限 {max_steps} 步（计划太长 ⇒ 该拆细）",
        )
    return BudgetVerdict(ok=True)


# ============================================================
# 判据 4：验收的重做一次（决策 34）
# ============================================================

ACCEPT_PASS = "passed"
ACCEPT_RETRY = "retry"
ACCEPT_FAILED = "failed"


def acceptance_verdict(
    *,
    passed: bool,
    reason: str = "",
    retry_used: bool = False,
) -> tuple[str, str]:
    """验收不通过 ⇒ 带理由重做一次；再不通过 ⇒ 该步失败。

    :returns: (结论, 理由)
      · `passed` ⇒ 步骤通过；
      · `retry` ⇒ 还没重做过 ⇒ 重做一次（**理由必须带回去**，决策 34）；
      · `failed` ⇒ 已经重做过一次还不行 ⇒ 该步失败（理由带验收理由）。

    ⭐ 为什么「重做次数」是入参而不是内部状态:
      规则要能被**穷举**证明 ⇒ 次数必须是调用方给的纯数据 ⇒
      「不通过 → 重做 → 再不通过 → 失败」这条链可以一条条断。
    """
    if passed:
        return ACCEPT_PASS, reason
    if not retry_used:
        return ACCEPT_RETRY, reason or "验收不通过（未写明理由）"
    return ACCEPT_FAILED, reason or "验收不通过（未写明理由）"


# ============================================================
# 判据 5：审批分叉（决策 36）
# ============================================================

APPROVAL_WAIT = "wait"
APPROVAL_REENTER = "reenter"
APPROVAL_CANCEL = "cancel"


def approval_transition(decision: str) -> tuple[str, str]:
    """审批结局 ⇒ 任务该往哪走（决策 36）。

    :param decision: `approved` / `rejected`（其它值按拒绝处理 —— 宁可保守）
    :returns: (分叉, 说明)
      · `wait`   ⇒ 动作停在待审批 ⇒ 任务 WAITING_APPROVAL（等人工，不算失败）
      · `reenter`⇒ 批准 ⇒ **重入当前步骤**（全新上下文；已批动作从账本读）
      · `cancel` ⇒ 拒绝 ⇒ 任务 CANCELLED
    """
    if decision == "approved":
        return APPROVAL_REENTER, "批准 ⇒ 重入当前步骤（全新上下文）"
    if decision == "rejected":
        return APPROVAL_CANCEL, "拒绝 ⇒ 任务取消"
    return APPROVAL_CANCEL, f"未识别的审批结论 {decision!r} ⇒ 按拒绝处理（保守）"


# ============================================================
# 判据 6：工作者的一步上下文（决策 33 的「全新上下文」口径）
# ============================================================


@dataclass
class StepContext:
    """工作者跑**一步**时的输入（决策 33：全新上下文）。

    ⭐ 字段与决策 33 逐条对应：目标 + 计划 + 进度 + 全部笔记 + 岗位身份 + 工具。
      · 「全部笔记」= 前面每步写下的笔记（追加式）⇒ 跨步记忆**只**走这里；
      · 「工具」= 该岗位**自己声明过**的那些（决策 27 的绑定口径）。
    """

    goal: str
    plan: Plan
    current_index: int
    notes: tuple[str, ...] = ()
    employee_id: str = ""
    employee_name: str = ""
    tools: tuple[dict, ...] = field(default_factory=tuple)

    def progress_text(self) -> str:
        """「计划 + 进度」的**文本形态**（写进工作者提示词的那一段）。"""
        lines = [f"当前第 {self.current_index} 步 / 共 {len(self.plan.steps)} 步"]
        for s in self.plan.steps:
            mark = {
                STEP_PENDING: "○",
                STEP_RUNNING: "◐",
                STEP_PASSED: "●",
                STEP_FAILED: "✗",
            }.get(s.status, "?")
            lines.append(f"{mark} {s.index}. {s.title} —— 验收：{s.acceptance}")
            if s.summary:
                lines.append(f"    结果摘要：{s.summary}")
        return "\n".join(lines)


def step_context(
    *,
    goal: str,
    plan: Plan,
    current_index: int,
    employee_id: str = "",
    employee_name: str = "",
    tools: Sequence[Mapping[str, Any]] = (),
) -> StepContext:
    """造一步的工作者上下文（把「全部笔记」收齐）。"""
    notes: list[str] = []
    for s in plan.steps:
        if s.index < current_index:
            notes.extend(s.notes)
    return StepContext(
        goal=goal,
        plan=plan,
        current_index=current_index,
        notes=tuple(notes),
        employee_id=employee_id,
        employee_name=employee_name,
        tools=tuple(dict(t) for t in tools),
    )
