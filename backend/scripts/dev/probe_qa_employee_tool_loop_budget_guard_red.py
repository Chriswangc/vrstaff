"""
============================================================
变异探针：普通员工路径 ReAct 循环护栏的 QA 独立守卫
（backend/tests/agents/test_qa_employee_tool_loop_budget_guard.py）
============================================================

⛔ 本脚本**不改产品代码**（跑完即还原）。它做两件事：

  ① 打上**参考实现**（C2 方案 A 的最小忠实实现）⇒ 跑守卫 ⇒ 必须**全绿**
     —— 这一步证明守卫是**可满足**的（不是"怎么写都红"的假守卫）。
  ② 逐条打**变异** ⇒ 跑守卫 ⇒ 每条必须**变红**且指明**命中的守卫用例名**
     —— 这一步证明守卫**有牙**（不是"怎么写都绿"的假守卫）。

⭐ 为什么要"参考实现"这一层（上一批没有、这批必须有）：
  C2 的后端实现**还没写**（后端工程师并行在做）⇒ 直接对现树做变异，
  守卫本来就是红的 ⇒ "变异后红"这件事**证明不了任何东西**（假绿）。
  ⇒ 本探针先垫一份**可运行的正确实现**当靶子，再逐条打坏它。
  参考实现是**探针资产**，不是产品代码：跑完还原，且不提交到实现分支。

⚠️ 变异清单**不进** verify_e2e_catches_regressions.py 的注册表
  （那是运维SRE 的模块，改它会连带 ci.yml 的 @budget entries）⇒
  变异条目写在本脚本的 MUTATIONS 里，交付报告里给出，技术总监统一登记。

用法：
    python scripts/dev/probe_qa_employee_tool_loop_budget_guard_red.py
    python scripts/dev/probe_qa_employee_tool_loop_budget_guard_red.py --only=M1
    python scripts/dev/probe_qa_employee_tool_loop_budget_guard_red.py --out=证据文件

退出码：0 = 全部变异都被咬住且还原后重新全绿；1 = 有洞。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
EMPLOYEES_PY = BACKEND / "app" / "agents" / "employees.py"
PROMPT_PY = BACKEND / "app" / "agents" / "employee_prompt.py"
CONFIG_PY = BACKEND / "app" / "config.py"
GUARD_REL = "tests/agents/test_qa_employee_tool_loop_budget_guard.py"

# ================================================================
# 参考实现（C2 方案 A 的最小忠实实现）—— 探针的靶子
# ================================================================
REF_LOOP = '''    def _run_tool_loop(
        self, emp_id: str, question: str, context_text: str, tools: list, action_ctx
    ) -> tuple[str, list[dict]]:
        """【QA 参考实现 · C2 方案 A】普通员工路径的 ReAct 循环护栏。

        ⛔ 探针用的参考实现（临时打上, 跑完还原）—— 不是产品代码。
           作用: 给 QA 守卫一个"正确的实现"当靶子, 证明守卫可满足且有牙。
        """
        from app.actions.bus import action_scope
        from app.agents.diagnostic_budget import (
            KIND_ROUNDS,
            AgentBudget,
            AgentBudgetExceeded,
        )
        from app.agents.employee_prompt import (
            bound_systems_for,
            build_system_prompt,
            render_budget_degraded_notice,
        )
        from app.config import settings
        from app.utils.llm import chat_invoke, get_llm

        budget = AgentBudget(
            max_rounds=self.MAX_TOOL_STEPS,
            round_limit=settings.EMPLOYEE_AGENT_ROUND_TIMEOUT,
            total_limit=settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT,
        )
        budget.start()
        system = build_system_prompt(
            self.spec,
            tool_names=[t.name for t in tools],
            bound_systems=bound_systems_for(emp_id),
        )
        messages = [
            SystemMessage(content=system),
            HumanMessage(content=f"任务: {question}\\n\\n{context_section(context_text)}"),
        ]
        try:
            llm_with_tools = get_llm().bind_tools(tools)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[%s] bind_tools 失败, 退化为单趟作答: %s", emp_id, exc)
            return self._answer(question, context_text), [tool_loop_degradation(exc)]

        def _degrade(exc, kind):
            body = self._answer(question, context_text)
            # QA-MUT-ANCHOR:notice:START
            notice = render_budget_degraded_notice(
                self.spec,
                kind=kind,
                rounds_started=budget.rounds_started,
                max_rounds=self.MAX_TOOL_STEPS,
                round_limit=settings.EMPLOYEE_AGENT_ROUND_TIMEOUT,
                total_limit=settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT,
            )
            answer = f"{notice}\\n\\n---\\n\\n{body}"
            # QA-MUT-ANCHOR:notice:END
            # QA-MUT-ANCHOR:reason:START
            reason = (
                "tool_loop_max_steps"
                if kind == KIND_ROUNDS
                else "tool_loop_budget_exceeded"
            )
            # QA-MUT-ANCHOR:reason:END
            # QA-MUT-ANCHOR:degradation-record:START
            records = [tool_loop_degradation(exc, reason)]
            # QA-MUT-ANCHOR:degradation-record:END
            return answer, records

        try:
            for step in range(self.MAX_TOOL_STEPS):
                # ⭐ 每轮模型调用之前: begin_round（查总预算）+ 起单轮计时
                budget.begin_round()
                # QA-MUT-ANCHOR:model-call:START
                resp = budget.call(
                    lambda: chat_invoke(llm_with_tools, messages, node=self.name),
                    label="model",
                )
                # QA-MUT-ANCHOR:model-call:END
                calls = list(getattr(resp, "tool_calls", None) or [])
                if not calls:
                    return str(getattr(resp, "content", "") or "").strip(), []
                messages.append(resp)
                budget.note_tool_round()
                for tc in calls:
                    # QA-MUT-ANCHOR:tool-budget-check:START
                    if budget.remaining() <= 0:
                        raise AgentBudgetExceeded(
                            "total",
                            limit=settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT,
                            detail="预算用尽",
                        )
                    # QA-MUT-ANCHOR:tool-budget-check:END
                    tool = next((t for t in tools if t.name == tc.get("name")), None)
                    if tool is None:
                        messages.append(
                            ToolMessage(
                                content=f"[错误] 未知工具 {tc.get('name')!r}",
                                tool_call_id=str(tc.get("id") or ""),
                            )
                        )
                        continue
                    # QA-MUT-ANCHOR:tool-invoke:START
                    with action_scope(replace(action_ctx, step_index=step)):
                        try:
                            args = tc.get("args")
                            out = tool.invoke(args if isinstance(args, dict) else {})
                            out_text = str(out)
                        except Exception as exc:  # noqa: BLE001
                            out_text = f"[动作失败] {type(exc).__name__}: {exc}"
                    # QA-MUT-ANCHOR:tool-invoke:END
                    messages.append(
                        ToolMessage(content=out_text, tool_call_id=str(tc.get("id") or ""))
                    )
        except AgentBudgetExceeded as exc:
            return _degrade(exc, getattr(exc, "kind", "total"))
        # QA-MUT-ANCHOR:step-degrade:START
        exhausted = AgentBudgetExceeded(
            KIND_ROUNDS, limit=self.MAX_TOOL_STEPS, detail="工具步数用满"
        )
        return _degrade(exhausted, KIND_ROUNDS)
        # QA-MUT-ANCHOR:step-degrade:END
'''

#: 共享的降级说明渲染函数（研究员路径那一份的副本）。
#: ⛔ 探针资产: a405132 上还没有它（它在 feature/employee-loop-guard-holes 分支上），
#:    参考实现要"复用共享渲染函数"，所以探针临时把它补进来，跑完还原。
REF_NOTICE = '''

def render_budget_degraded_notice(
    spec: EmployeeSpec,
    *,
    kind: str,
    rounds_started: int,
    max_rounds: int,
    round_limit: float,
    total_limit: float,
) -> str:
    """【QA 参考实现 · 探针资产】预算超限时前置给用户看的提示。"""
    from app.agents.diagnostic_budget import KIND_ROUND, KIND_ROUNDS, KIND_TOTAL

    reason = {
        KIND_ROUNDS: f"工具调用轮数用满（上限 {max_rounds} 轮）",
        KIND_ROUND: f"单轮耗时超过 {round_limit:g} 秒",
        KIND_TOTAL: f"整轮耗时超过 {total_limit:g} 秒",
    }.get(kind, "调用预算用尽")
    return (
        "## 说明：工具调用未完成\\n\\n"
        f"本轮工具调用因「{reason}」提前停止。"
        "**下面的回答是单趟作答**，只用了已经检索到的资料，"
        "没有用上多步工具的补充结果。\\n\\n"
        f"- 已用轮次: {rounds_started} / {max_rounds}\\n"
        f"- 单轮时间上限: {round_limit:g} 秒\\n"
        f"- 整轮时间上限: {total_limit:g} 秒\\n\\n"
        "建议: 把问题拆小一点再问（一次问一件事），"
        f"或者直接问 {spec.display_name} 之外的对应岗位。"
    )
'''


# ================================================================
# 变异：每条都必须让**指定**的守卫用例变红
# ================================================================
def _between(text: str, start: str, end: str) -> str:
    """取两个锚点之间的原文（锚点必须在，否则抛错 —— 变异没落地 = 假绿）。"""
    i = text.find(start)
    if i < 0:
        raise AssertionError(f"锚点缺失: {start!r} —— 变异没落地，结论不可信")
    j = text.find(end, i)
    if j < 0:
        raise AssertionError(f"锚点缺失: {end!r} —— 变异没落地，结论不可信")
    return text[i : j + len(end)]


def _mut_m1(emp: str, prompt: str, cfg: str):
    """M1 删掉「工具调用前的额度查询」⇒ 同轮第二个工具会照跑 ⇒ 重复写。"""
    block = _between(emp, "# QA-MUT-ANCHOR:tool-budget-check:START",
                     "# QA-MUT-ANCHOR:tool-budget-check:END")
    new = block.replace(
        "if budget.remaining() <= 0:", "if False:  # 变异: 额度查询被删掉"
    ).replace(
        "raise AgentBudgetExceeded(", "raise AssertionError("
    )
    return emp.replace(block, new), prompt, cfg


def _mut_m2(emp: str, prompt: str, cfg: str):
    """M2 步数用满改回抛异常 ⇒ 用户只看到「服务暂时不可用」。"""
    block = _between(emp, "# QA-MUT-ANCHOR:step-degrade:START",
                     "# QA-MUT-ANCHOR:step-degrade:END")
    new = (
        "# QA-MUT-ANCHOR:step-degrade:START\n"
        "        raise RuntimeError(  # 变异: 步数用满又变回抛异常\n"
        "            f\"员工 {emp_id} 超出最大工具步数({self.MAX_TOOL_STEPS})\"\n"
        "        )\n"
        "# QA-MUT-ANCHOR:step-degrade:END"
    )
    return emp.replace(block, new), prompt, cfg


def _mut_m3(emp: str, prompt: str, cfg: str):
    """M3 把工具也丢进 budget.call ⇒ 在途的写动作被掐断 ⇒ 重复写。"""
    block = _between(emp, "# QA-MUT-ANCHOR:tool-invoke:START",
                     "# QA-MUT-ANCHOR:tool-invoke:END")
    new = (
        "# QA-MUT-ANCHOR:tool-invoke:START\n"
        "                    with action_scope(replace(action_ctx, step_index=step)):\n"
        "                        try:\n"
        "                            args = tc.get(\"args\")\n"
        "                            # 变异: 工具也走预算线程 —— 在途写动作被掐断\n"
        "                            out = budget.call(\n"
        "                                lambda: tool.invoke(\n"
        "                                    args if isinstance(args, dict) else {}\n"
        "                                ),\n"
        "                                label=\"tool\",\n"
        "                            )\n"
        "                            out_text = str(out)\n"
        "                        except Exception as exc:  # noqa: BLE001\n"
        "                            out_text = f\"[动作失败] {type(exc).__name__}: {exc}\"\n"
        "# QA-MUT-ANCHOR:tool-invoke:END"
    )
    return emp.replace(block, new), prompt, cfg


def _mut_m4(emp: str, prompt: str, cfg: str):
    """M4 模型调用不挂预算 ⇒ 挂死的模型能把请求拖到天荒地老。"""
    block = _between(emp, "# QA-MUT-ANCHOR:model-call:START",
                     "# QA-MUT-ANCHOR:model-call:END")
    new = (
        "# QA-MUT-ANCHOR:model-call:START\n"
        "                resp = chat_invoke(  # 变异: 模型调用不挂预算\n"
        "                    llm_with_tools, messages, node=self.name\n"
        "                )\n"
        "# QA-MUT-ANCHOR:model-call:END"
    )
    return emp.replace(block, new), prompt, cfg


def _mut_m5(emp: str, prompt: str, cfg: str):
    """M5 两种降级原因用同一个 reason ⇒ 排查者分不清「问太多」与「机器慢」。"""
    block = _between(emp, "# QA-MUT-ANCHOR:reason:START",
                     "# QA-MUT-ANCHOR:reason:END")
    new = (
        "# QA-MUT-ANCHOR:reason:START\n"
        "            reason = \"tool_loop_degraded\"  # 变异: 两种原因不区分\n"
        "# QA-MUT-ANCHOR:reason:END"
    )
    return emp.replace(block, new), prompt, cfg


def _mut_m6(emp: str, prompt: str, cfg: str):
    """M6 降级说明不前置（答案里没有那段说明）⇒ 用户以为一切正常。"""
    block = _between(emp, "# QA-MUT-ANCHOR:notice:START",
                     "# QA-MUT-ANCHOR:notice:END")
    new = (
        "# QA-MUT-ANCHOR:notice:START\n"
        "            answer = body  # 变异: 不前置降级说明\n"
        "# QA-MUT-ANCHOR:notice:END"
    )
    return emp.replace(block, new), prompt, cfg


def _mut_m7(emp: str, prompt: str, cfg: str):
    """M7 降级不留痕（degradations 为空）⇒ 降级不可观测。"""
    block = _between(emp, "# QA-MUT-ANCHOR:degradation-record:START",
                     "# QA-MUT-ANCHOR:degradation-record:END")
    new = (
        "# QA-MUT-ANCHOR:degradation-record:START\n"
        "            records = []  # 变异: 降级不留痕\n"
        "# QA-MUT-ANCHOR:degradation-record:END"
    )
    return emp.replace(block, new), prompt, cfg


def _mut_m8(emp: str, prompt: str, cfg: str):
    """M8 把额度改大（45 → 9999）⇒ 守卫只查"名字在不在"就会假绿。"""
    anchor = "EMPLOYEE_AGENT_TOTAL_TIMEOUT: float = 45.0"
    if anchor not in cfg:
        raise AssertionError(f"锚点缺失: {anchor!r} —— 变异没落地，结论不可信")
    new_cfg = cfg.replace(anchor, "EMPLOYEE_AGENT_TOTAL_TIMEOUT: float = 9999.0")
    return emp, prompt, new_cfg


def _mut_m9(emp: str, prompt: str, cfg: str):
    """M9 把额度查询挪到工具跑完**之后** ⇒ 顺序反了守卫该红。"""
    check = _between(emp, "# QA-MUT-ANCHOR:tool-budget-check:START",
                      "# QA-MUT-ANCHOR:tool-budget-check:END")
    invoke = _between(emp, "# QA-MUT-ANCHOR:tool-invoke:START",
                       "# QA-MUT-ANCHOR:tool-invoke:END")
    stripped = check.replace(
        "if budget.remaining() <= 0:", "if False:  # 变异: 额度查询被挪走"
    ).replace(
        "raise AgentBudgetExceeded(", "raise AssertionError("
    )
    emp = emp.replace(check, "")
    emp = emp.replace(invoke, invoke + "\n" + stripped)
    return emp, prompt, cfg


MUTATIONS = [
    ("M1", "工具调用前的额度查询被删掉（同轮第二个工具会照跑 ⇒ 重复写）",
     "test_exhausted_budget_starts_no_new_action", _mut_m1),
    ("M2", "步数用满改回抛 RuntimeError", "test_step_limit_ends_with_degraded_answer_not_exception",
     _mut_m2),
    ("M3", "在途写动作被丢进 budget.call（被掐断 ⇒ 重复写）",
     "test_in_flight_write_is_not_cancelled_and_key_is_stable", _mut_m3),
    ("M4", "模型调用不挂预算（挂死不被掐断）", "test_hanging_model_call_is_cut_off", _mut_m4),
    ("M5", "两种降级原因用同一个 reason", "test_two_degradation_reasons_are_distinguishable",
     _mut_m5),
    ("M6", "降级说明不前置到答案正文", "test_step_limit_ends_with_degraded_answer_not_exception",
     _mut_m6),
    ("M7", "降级不留痕（degradations 为空）", "test_step_limit_leaves_a_degradation_record", _mut_m7),
    ("M8", "额度配置被改大（45 → 9999）", "test_budget_limits_come_from_config_and_are_evaluated",
     _mut_m8),
    ("M9", "额度查询挪到工具跑完之后（顺序反了）",
     "test_budget_check_happens_before_the_tool_action", _mut_m9),
]


# ================================================================
# 真实实现形态的变异（后端实现合入后用这一套）
# ================================================================
# ⭐ 为什么要有两套：
#   上面 M1~M9 的锚点是**参考实现**里��� `QA-MUT-ANCHOR:` 注释 ⇒ 只在
#   "还没有 C2 实现"的树上能落地。后端实现合入后，代码形态变了 ⇒ 必须
#   换成**真实实现**的锚点，否则探针会报"锚点缺失"（= 变异没落地 ⇒ 假绿）。
#   下面 R1~R9 锚的是真实实现的代码形态（用正则/整段文本，不用注释锚点）。

#: 真实实现里「工具调用前的额度查询」那一整段。
_REAL_CHECK_BLOCK = re.compile(
    r"[ \t]*if budget\.remaining\(\) <= 0:\n(?:[^\n]*\n)*?[ \t]*self\._budget_degradation\(budget_exc\)\n[ \t]*\]\n"
)


def _must_replace(text: str, old: str, new: str, label: str) -> str:
    if old not in text:
        raise AssertionError(f"锚点缺失({label}) —— 变异没落地，结论不可信")
    return text.replace(old, new, 1)


def _must_sub(text: str, pattern: str, repl: str, label: str) -> str:
    new, n = re.subn(pattern, repl, text)
    if n == 0:
        raise AssertionError(f"锚点缺失({label}) —— 变异没落地，结论不可信")
    return new


def _real_m1(emp: str, prompt: str, cfg: str):
    """R1 删掉「工具调用前的额度查询」⇒ 同轮第二个工具会照跑 ⇒ 重复写。"""
    m = _REAL_CHECK_BLOCK.search(emp)
    if not m:
        raise AssertionError("锚点缺失(R1): 'if budget.remaining() <= 0:' 那段")
    return (
        emp[: m.start()]
        + "                # 变异: 工具调用前的额度查询被删掉\n"
        + emp[m.end() :]
    ), prompt, cfg


def _real_m2(emp: str, prompt: str, cfg: str):
    """R2 步数用满改回抛 RuntimeError ⇒ 用户只看到「服务暂时不可用」。"""
    old = (
        "        return self._degraded_answer(question, context_text, step_exc, budget), [\n"
        "            self._budget_degradation(step_exc)\n"
        "        ]"
    )
    new = '        raise RuntimeError("员工超出最大工具步数")  # 变异: 又变回抛异常'
    return _must_replace(emp, old, new, "R2"), prompt, cfg


def _real_m3(emp: str, prompt: str, cfg: str):
    """R3 把工具也丢进 budget.call ⇒ 在途的写动作被掐断 ⇒ 重复写。"""
    old = "out = tool.invoke(args if isinstance(args, dict) else {})"
    new = (
        "out = budget.call(\n"
        "                            lambda: tool.invoke("
        "args if isinstance(args, dict) else {}),\n"
        '                            label="tool",\n'
        "                        )"
    )
    return _must_replace(emp, old, new, "R3"), prompt, cfg


def _real_m4(emp: str, prompt: str, cfg: str):
    """R4 模型调用不挂预算 ⇒ 挂死的模型能把请求拖到天荒地老。"""
    old = (
        "                resp = budget.call(\n"
        "                    lambda: chat_invoke(llm_with_tools, messages, node=self.name),\n"
        '                    label="model",\n'
        "                )"
    )
    new = "                resp = chat_invoke(llm_with_tools, messages, node=self.name)"
    return _must_replace(emp, old, new, "R4"), prompt, cfg


def _real_m5(emp: str, prompt: str, cfg: str):
    """R5 两种降级原因用同一个 reason ⇒ 排查者分不清「问太多」与「机器慢」。"""
    old = "        if kind == KIND_ROUNDS:"
    new = "        if True:  # 变异: 两种超限原因不区分"
    return _must_replace(emp, old, new, "R5"), prompt, cfg


def _real_m6(emp: str, prompt: str, cfg: str):
    """R6 降级说明不前置（答案里没有那段说明）⇒ 用户以为一切正常。"""
    old = '        return f"{notice}\\n\\n---\\n\\n{answer}"'
    new = "        return answer  # 变异: 不前置降级说明"
    return _must_replace(emp, old, new, "R6"), prompt, cfg


def _real_m7(emp: str, prompt: str, cfg: str):
    """R7 降级不留痕（degradations 为空）⇒ 降级不可观测。"""
    pattern = r", \[\n[ \t]+self\._budget_degradation\(\w+\)\n[ \t]+\]"
    return _must_sub(emp, pattern, ", []", "R7"), prompt, cfg


def _real_m8(emp: str, prompt: str, cfg: str):
    """R8 把额度改大（60 → 9999）⇒ 守卫只查"名字在不在"就会假绿。"""
    old = "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT: float = 60.0"
    new = "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT: float = 9999.0"
    return emp, prompt, _must_replace(cfg, old, new, "R8")


def _real_m9(emp: str, prompt: str, cfg: str):
    """R9 把额度查询挪到工具跑完之后 ⇒ 顺序反了守卫该红。"""
    m = _REAL_CHECK_BLOCK.search(emp)
    if not m:
        raise AssertionError("锚点缺失(R9): 'if budget.remaining() <= 0:' 那段")
    block = m.group(0)
    stripped = emp[: m.start()] + emp[m.end() :]
    anchor = (
        '                messages.append(ToolMessage(content=out_text, '
        "tool_call_id=str(tc.get(\"id\") or \"\")))"
    )
    if anchor not in stripped:
        raise AssertionError("锚点缺失(R9): 工具调用之后的 messages.append")
    moved = block.replace(
        "if budget.remaining() <= 0:",
        "if False:  # 变异: 额度查询被挪到工具跑完之后",
    )
    return stripped.replace(anchor, anchor + "\n" + moved.rstrip("\n"), 1), prompt, cfg


REAL_MUTATIONS = [
    ("R1", "工具调用前的额度查询被删掉（同轮第二个工具会照跑 ⇒ 重复写）",
     "test_exhausted_budget_starts_no_new_action", _real_m1),
    ("R2", "步数用满改回抛 RuntimeError", "test_step_limit_ends_with_degraded_answer_not_exception",
     _real_m2),
    ("R3", "在途写动作被丢进 budget.call（被掐断 ⇒ 重复写）",
     "test_in_flight_write_is_not_cancelled_and_key_is_stable", _real_m3),
    ("R4", "模型调用不挂预算（挂死不被掐断）", "test_hanging_model_call_is_cut_off", _real_m4),
    ("R5", "两种降级原因用同一个 reason", "test_two_degradation_reasons_are_distinguishable",
     _real_m5),
    ("R6", "降级说明不前置到答案正文", "test_step_limit_ends_with_degraded_answer_not_exception",
     _real_m6),
    ("R7", "降级不留痕（degradations 为空）", "test_step_limit_leaves_a_degradation_record", _real_m7),
    ("R8", "额度配置被改大（60 → 9999）", "test_budget_limits_come_from_config_and_are_evaluated",
     _real_m8),
    ("R9", "额度查询挪到工具跑完之后（顺序反了）",
     "test_budget_check_happens_before_the_tool_action", _real_m9),
]


def _detect_impl(emp_src: str) -> str:
    """树里现在是哪种实现形态。"""
    if "budget.remaining()" in emp_src and "AgentBudget" in emp_src:
        return "real"
    return "none"



# ================================================================
# 工具
# ================================================================
def _read(path: Path) -> str:
    """按字节读 —— 防止 Windows 的行尾转换把 LF 写成 CRLF。

    ⚠️ read_text/write_text 会在 Windows 上做换行翻译（LF ⇄ CRLF）⇒
    探针跑完"还原"出来的文件与原文件**字节不同** ⇒ git 立刻看到一堆
    无意义的改动。这里一律走字节。
    """
    return path.read_bytes().decode("utf-8")


def _write(path: Path, text: str) -> None:
    """按字节写（见 _read 的说明）。"""
    path.write_bytes(text.encode("utf-8"))


def _venv_python() -> Path:
    """找到能跑 pytest 的解释器。

    ⚠️ sys.executable 可能是系统 python（没装 pytest）⇒ 必须切到项目 venv。
    """
    if ".venv" in sys.executable:
        return Path(sys.executable)
    candidates = [
        BACKEND / ".venv" / "Scripts" / "python.exe",
        REPO / "backend" / ".venv" / "Scripts" / "python.exe",
        REPO.parent / "backend" / ".venv" / "Scripts" / "python.exe",
    ]
    for cand in candidates:
        if cand.exists():
            return cand
    raise SystemExit(
        "找不到项目 venv 的 python（试过: "
        + ", ".join(str(c) for c in candidates)
        + "）—— 用项目的 backend/.venv 跑本脚本"
    )


def _replace_method(src: str, header: str, new_text: str) -> str:
    """把类里某个方法（按 4 空格缩进定位）整段替换掉。"""
    lines = src.splitlines(keepends=True)
    start = None
    for i, line in enumerate(lines):
        if line.startswith(header):
            start = i
            break
    if start is None:
        raise AssertionError(f"找不到方法头 {header!r} —— 参考实现没落地")
    end = start + 1
    while end < len(lines) and not (
        lines[end].startswith("    def ") or lines[end].startswith("    @")
    ):
        end += 1
    return "".join(lines[:start]) + new_text + "".join(lines[end:])


def _apply_reference(emp: str, prompt: str) -> tuple[str, str]:
    """把参考实现打到 employees.py / employee_prompt.py 上。"""
    emp = _replace_method(emp, "    def _run_tool_loop(", REF_LOOP)
    if "def render_budget_degraded_notice" not in prompt:
        prompt = prompt + REF_NOTICE
    return emp, prompt


def _run_guard(python: Path) -> tuple[bool, list[str], str]:
    """跑守卫，返回 (是否全绿, 失败的用例名列表, 原始输出)。"""
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.run(
        [str(python), "-m", "pytest", GUARD_REL, "-q", "--tb=no", "-p", "no:cacheprovider"],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    failed = re.findall(r"^FAILED\s+\S*::([A-Za-z0-9_]+)", out, flags=re.MULTILINE)
    passed = proc.returncode == 0
    return passed, sorted(set(failed)), out


# ================================================================
# 主流程
# ================================================================
def main() -> int:
    # ⚠️ Windows 控制台默认 GBK ⇒ 打印"⇒"这类字符会 UnicodeEncodeError
    #   把整个探针带崩（而且崩在最后一步 ⇒ 看起来像"跑完了"）。统一转 UTF-8。
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # pragma: no cover - 老 Python 没有 reconfigure
            pass

    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="只跑某条变异（如 M3 / R3）")
    parser.add_argument("--out", default="", help="把报告写到文件")
    parser.add_argument(
        "--mode",
        default="auto",
        choices=["auto", "reference", "real"],
        help="auto: 树里有真实实现就跑真实变异，没有就垫参考实现",
    )
    args = parser.parse_args()

    python = _venv_python()
    original = {
        EMPLOYEES_PY: _read(EMPLOYEES_PY),
        PROMPT_PY: _read(PROMPT_PY),
        CONFIG_PY: _read(CONFIG_PY),
    }
    lines: list[str] = []

    def emit(text: str) -> None:
        print(text)
        lines.append(text)

    emit(f"[probe] 解释器: {python}")
    emit(f"[probe] 后端目录: {BACKEND}")
    emit(f"[probe] 守卫: {GUARD_REL}")
    emit("")

    try:
        # ── 选模式 ────────────────────────────────────────────
        impl = _detect_impl(original[EMPLOYEES_PY])
        mode = args.mode
        if mode == "auto":
            mode = "real" if impl == "real" else "reference"
        emit(f"[probe] 检出的实现形态: {impl} ⇒ 模式: {mode}")
        if mode == "real":
            base_emp = original[EMPLOYEES_PY]
            base_prompt = original[PROMPT_PY]
            mutations = REAL_MUTATIONS
        else:
            base_emp, base_prompt = _apply_reference(original[EMPLOYEES_PY], original[PROMPT_PY])
            mutations = MUTATIONS

        # ── ① 基线 ⇒ 守卫必须全绿 ─────────────────────────────
        _write(EMPLOYEES_PY, base_emp)
        _write(PROMPT_PY, base_prompt)
        _write(CONFIG_PY, original[CONFIG_PY])
        t0 = time.time()
        passed, failed, raw = _run_guard(python)
        emit(
            f"[probe] ① {'真实实现' if mode == 'real' else '参考实现（方案 A）'} ⇒ 守卫: "
            f"{'全绿 ✅' if passed else '有红 ❌ ' + ','.join(failed)}"
            f"（{time.time() - t0:.1f}s）"
        )
        if not passed:
            emit("[probe] ⚠️ 基线都过不了守卫 ⇒ 守卫可能写错了（或实现口径不同）")
            emit(raw[-4000:])
            return 1

        # ── ② 逐条变异 ⇒ 必须变红 ─────────────────────────────
        holes = 0
        for mid, desc, expect_test, mutate in mutations:
            if args.only and mid != args.only:
                continue
            try:
                m_emp, m_prompt, m_cfg = mutate(base_emp, base_prompt, original[CONFIG_PY])
            except AssertionError as exc:
                emit(f"[probe] {mid} ❌ 变异没落地: {exc}")
                holes += 1
                continue
            _write(EMPLOYEES_PY, m_emp)
            _write(PROMPT_PY, m_prompt)
            _write(CONFIG_PY, m_cfg)
            t0 = time.time()
            m_passed, m_failed, m_raw = _run_guard(python)
            hit = expect_test in m_failed
            status = "✅ 变红" if (not m_passed and hit) else "❌ 洞"
            if not hit:
                holes += 1
            emit(
                f"[probe] {mid} {status} · {desc}\n"
                f"        期望被咬住的用例: {expect_test} ｜ 实际失败的用例: "
                f"{','.join(m_failed) if m_failed else '（无 —— 守卫没红！）'}"
                f"（{time.time() - t0:.1f}s）"
            )
        # ── ③ 还原成基线 ⇒ 必须重新全绿（证明变异没留残留）────
        _write(EMPLOYEES_PY, base_emp)
        _write(PROMPT_PY, base_prompt)
        _write(CONFIG_PY, original[CONFIG_PY])
        passed2, failed2, _raw2 = _run_guard(python)
        emit("")
        emit(
            f"[probe] ③ 还原成基线（{'真实实现' if mode == 'real' else '参考实现'}）后重新跑守卫: "
            f"{'全绿 ✅' if passed2 else '有红 ❌ ' + ','.join(failed2)}"
            f"（证明 {len(mutations)} 条变异没留下残留）"
        )
        if not passed2:
            holes += 1

        # ── ④ 还原成原树 ─────────────────────────────────────
        for path, text in original.items():
            _write(path, text)
        passed3, failed3, _raw3 = _run_guard(python)
        if mode == "real":
            emit(
                f"[probe] ④ 还原成原树后重新跑守卫: "
                f"{'全绿 ✅（原树=真实实现，符合预期）' if passed3 else f'红 {len(failed3)} 条 ❌'}"
            )
            if not passed3:
                holes += 1
        else:
            emit(
                f"[probe] ④ 还原成原树（无 C2 实现）后重新跑守卫: "
                f"{'全绿' if passed3 else f'红 {len(failed3)} 条 ✅ 符合预期（C2 还没实现）'}"
            )
            if passed3:
                emit("[probe] ⚠️ 原树居然全绿 ⇒ 守卫没在守东西（或者 C2 已经在树里了）")
                holes += 1

        emit("")
        emit(f"[probe] 洞数: {holes}")
        return 0 if holes == 0 else 1
    finally:
        for path, text in original.items():
            _write(path, text)
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
            print(f"[probe] 报告已写到 {out_path}")


if __name__ == "__main__":
    sys.exit(main())
