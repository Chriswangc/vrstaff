"""
============================================================
模块名: test_qa_employee_loop_budget_review.py
作用: QA 独立评审守卫 —— 员工侧 ReAct 循环（deepagents 路径）护栏的**效果级**复验
级别: L0 单元测试（QA 评审产出，2026-12-03）

------------------------------------------------------------
为什么要有这份文件（不是重复 tests/agents/test_employee_agent_budget_guard.py）
------------------------------------------------------------
那份守卫是**结构级**的：R1-R6 全部用 AST 查"这段代码里有没有出现某个键 /
某个调用 / 某个 except 类型"。结构级守卫有一个已知的、已被实测证实的性质：

  **它认不出"数值被改大"**。
  · R1 只断言 invoke 的 config 里**有** `recursion_limit` 这个键
    ⇒ 把 19 改成 9_999（deepagents 的默认值）照样绿；
  · R1 只断言源码里**出现过** `MAX_TOOL_STEPS`
    ⇒ 把 `max_rounds=self.MAX_TOOL_STEPS` 改成 `max_rounds=100_000` 照样绿；
  · R4 只断言源码里**出现过** `settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT`
  · R5 只断言 **settings 里的值** < 180
    ⇒ 在调用点写 `total_limit=settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT * 0 + 1e9`
      两条都照样绿，而实际生效的总预算变成了 10 亿秒。

⇒ 本文件全部改成**效果级**断言：把真实的 deepagents 图跑起来，
  让"模型一直要工具 / 模型挂死 / 工具挂死"三种现场真的发生，
  然后断言**行为**（几轮被掐断、有没有降级记录、耗时多久）。

本文件另外补两条**契约级**断言：
  N5 传给 AgentBudget 的 max_rounds / total_limit 必须**就是** settings 里的值
     （不许在调用点做算术）—— 直接堵住上面那个"数值被改大"的洞；
  N6 前端码表必须覆盖后端写出的降级原因码 —— 已知缺口，用 xfail 记录。

------------------------------------------------------------
2026-12-03（技术总监复核后修订）：断言窗口必须锚在"挂死那一刻"
------------------------------------------------------------
QA 原版的两条墙钟用例用**整条 `_run_turn` 的耗时**当断言窗口
（`assert elapsed < 4.0`）。实测（证据：dev-team/evidence/frontend-2026-12-03/
phase-timing.utf8.txt）发现它**测的不是挂死**：

  · `build_deep_agent` 的**首次**调用要付 deepagents 包的导入成本
    **≈ 3.2s**（热调用只要 0.015s —— 证据：build-deeagent-cost.utf8.txt），
    而这段发生在**预算窗口之外**（budget.start() 在建图之后）；
  · 于是冷进程里 "挂死被掐断" 这条用例会因为**导入 3.2s** 而变红，
    跟在别的用例后面跑（导入已热）就变绿 ⇒ 断言随机红/绿。

⇒ 修订：断言窗口改为"**挂死开始 → 收口**"（模型/工具自己打时间戳），
  与冷启动成本彻底解耦；另加预热夹具让整份文件的耗时可复现。
  ⚠️ 预算闸门本身在 QA 原版里是**对的**（实测工具在 0.4s 被准确掐断、
    kind=round、降级记录正确）—— 坏的只是断言窗口，不是产品。

⚠️ 本文件**不改任何产品代码**；跑它不需要网络、不需要真 LLM、不需要 MCP。
"""

from __future__ import annotations

import ast
import inspect
import re
import textwrap
import time
from pathlib import Path

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool

REPO_ROOT = Path(__file__).resolve().parents[3]


# ============================================================
# 预热夹具：把 deepagents 的首次导入成本挪出断言窗口
# ============================================================
#
# ⚠️ 为什么需要（2026-12-03 实测）：`build_deep_agent` 里的
#   `from deepagents import create_deep_agent` 是**惰性导入**，
#   首次调用要付 ≈ 3.2s（热调用 0.015s）。
#   这段成本与"挂死有没有被掐断"无关，却会混进整条链路的耗时
#   ⇒ 不预热的话，墙钟断言在冷/热进程之间随机红绿。


@pytest.fixture(scope="module", autouse=True)
def _warm_deepagents_import() -> None:
    """把 deepagents 的惰性导入成本预热掉（失败也不该让用例红）。"""
    try:
        import deepagents  # noqa: F401
        from deepagents.middleware.filesystem import (  # noqa: F401
            FilesystemMiddleware,
        )
    except Exception:  # noqa: BLE001 - deepagents 是可选依赖
        pass


# ============================================================
# 夹具：会睡的假模型 / 会睡的假工具
# ============================================================


class _ScriptedModel(BaseChatModel):
    """按剧本吐工具调用的假模型。

    ⭐ `tool_rounds`: 前 N 次要工具，之后收尾（造"正常收尾"）。
    ⭐ `delay`: 模拟**挂死的模型**（单轮超时闸的唯一可靠造法）。
    """

    tool_rounds: int = 99
    delay: float = 0.0
    cursor: int = 0
    #: ⭐ 第一次模型决策的**绝对时刻**（time.monotonic）——
    #:   墙钟断言的窗口锚点用它，避开冷启动成本（见模块 docstring）。
    first_call_at: float | None = None

    @property
    def _llm_type(self) -> str:
        return "qa-scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: ANN001, ANN003
        self.cursor += 1
        if self.first_call_at is None:
            self.first_call_at = time.monotonic()
        if self.delay:
            time.sleep(self.delay)
        if self.cursor <= self.tool_rounds:
            return ChatResult(
                generations=[
                    ChatGeneration(
                        message=AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "name": "qa_probe_tool",
                                    "args": {"query": f"q{self.cursor}"},
                                    "id": f"call_{self.cursor}",
                                }
                            ],
                        )
                    )
                ]
            )
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content="## 结论\n已完成"))])

    def bind_tools(self, tools, **kwargs):  # noqa: ANN001, ANN003
        """BaseChatModel.bind_tools 默认抛 NotImplementedError —— 这里放行。

        ⚠️ 必须返回 **self**（一个 BaseChatModel）：deepagents 走的是
          `create_agent(model, tools=...)`，它要的是一个能 bind_tools 的模型。
        """
        return self


@tool("qa_probe_tool")
def qa_probe_tool(query: str) -> str:
    """QA 探针工具（假）。"""
    return f"probe:{query}"


#: ⭐ 挂死工具的**开始时刻**（每次调用追加一个）——
#:   墙钟断言的窗口锚点用它（理由见模块 docstring）。
_SLOW_TOOL_STARTS: list[float] = []


@tool("qa_probe_tool")
def _slow_tool(query: str) -> str:
    """挂死的工具替身（模拟 MCP 不可达）。"""
    _SLOW_TOOL_STARTS.append(time.monotonic())
    time.sleep(5.0)
    return "done"


def _employee_run(
    monkeypatch,
    *,
    model: BaseChatModel,
    tools=None,
    round_timeout: float = 5.0,
    total_timeout: float = 30.0,
    max_tool_steps: int | None = None,
):
    """跑一遍研究员员工的 **deepagents 真实链路**，返回 (答案, 降级记录, 模型)。

    ⚠️ 刻意**不** mock `build_deep_agent` —— 守卫必须钉在真实图上，
      否则"接线掉了"（模型没套预算 / 工具没套预算）也一样绿。
    """
    from app.agents.deep_employee import DeepAgentEmployee
    from app.config import settings

    monkeypatch.setattr("app.utils.llm.get_llm", lambda *a, **k: model)
    monkeypatch.setattr(
        "app.agents.employees._mcp_tools_for_employee",
        lambda eid: list(tools) if tools is not None else [qa_probe_tool],
    )
    monkeypatch.setattr(settings, "EMPLOYEE_AGENT_ROUND_TIMEOUT", round_timeout)
    monkeypatch.setattr(settings, "EMPLOYEE_AGENT_TOTAL_TIMEOUT", total_timeout)
    if max_tool_steps is not None:
        monkeypatch.setattr(DeepAgentEmployee, "MAX_TOOL_STEPS", max_tool_steps)

    emp = DeepAgentEmployee()
    monkeypatch.setattr(emp, "_answer", lambda q, c: "退化后的单趟答案")

    from unittest.mock import MagicMock

    answer, degradations = emp._run_turn(
        emp_id="researcher",
        question="q",
        context_text="c",
        action_ctx=MagicMock(task_id="task-qa"),
    )
    return answer, degradations, model


#: 降级提示的**可断言片段**（与 employee_prompt.render_budget_degraded_notice 的标题一致）
DEGRADED_NOTICE_MARK = "工具调用未完成"


def _assert_degraded_answer(answer: str) -> None:
    """降级后的答案必须**自带**"工具调用没跑完"的说明（QA 评审 C1）。

    ⚠️ 为什么这条要断言在**答案正文**里:
      降级记录是结构化侧车，写在 trace 抽屉里 —— **用户看不见**；
      只有答案正文里的说明能被用户读到。
      ⇒ 光有降级记录不够（QA 评审 C1 的核心指控）。
    """
    assert DEGRADED_NOTICE_MARK in answer, (
        f"降级后的答案里没有「{DEGRADED_NOTICE_MARK}」的说明 ⇒ 用户看不出这一轮被掐断了: "
        f"{answer[:200]!r}"
    )
    assert "单趟作答" in answer, (
        f"降级提示没说清「下面是单趟作答」⇒ 提示本身也在骗人: {answer[:200]!r}"
    )


# ============================================================
# N1 轮数闸：模型一直要工具 ⇒ 必须被掐断，且**如实降级**
# ============================================================


class TestRoundCapIsReal:
    def test_spinning_model_is_stopped_and_reported(self, monkeypatch):
        """⭐⭐ 效果级：模型每一轮都要工具 ⇒ 必须在 MAX_TOOL_STEPS 附近被掐断。

        ⚠️ 这条咬得住"把 max_rounds / recursion_limit 改大"的变异 ——
          结构级守卫（只看键是否存在）抓不住，**效果级**能抓住。
        """
        model = _ScriptedModel(tool_rounds=10_000)
        t0 = time.monotonic()
        answer, degradations, model = _employee_run(
            monkeypatch, model=model, max_tool_steps=8, round_timeout=5.0, total_timeout=60.0
        )
        elapsed = time.monotonic() - t0

        assert model.cursor <= 10, (
            f"模型被调用了 {model.cursor} 次 ⇒ 轮数闸没生效（MAX_TOOL_STEPS=8）"
        )
        reasons = [d.get("reason") for d in degradations]
        assert "deep_agent_budget_exceeded" in reasons, (
            f"轮数用满必须**如实降级**（留下降级记录），实际: {reasons}"
        )
        assert "退化后的单趟答案" in answer, "超限时不能把'看起来正常的答案'交出去"
        _assert_degraded_answer(answer)
        assert elapsed < 30.0, f"掐断太慢（等了 {elapsed:.1f}s）"

    def test_normal_path_still_answers(self, monkeypatch):
        """⚠️ 反向断言：正常路径不许被兜底改坏（不许一律返回降级）。"""
        model = _ScriptedModel(tool_rounds=1)
        answer, degradations, _ = _employee_run(
            monkeypatch, model=model, max_tool_steps=8, round_timeout=5.0, total_timeout=60.0
        )
        assert degradations == [], f"正常路径不该有降级记录: {degradations}"
        assert "结论" in answer, f"正常路径的答案被改坏了: {answer!r}"


# ============================================================
# N2/N3 墙钟闸：模型挂死 / 工具挂死 ⇒ 必须**及时**收口
# ============================================================


class TestWallClockGatesAreReal:
    #: 收口上限：掐断本身要 **快**（不是"最终会停"）。
    #: ⚠️ 4s ≫ 单轮闸 0.4s ⇒ 留足"线程放弃 + 图收尾"的余量，
    #:   但远小于工具的 5s 挂死时长 ⇒ 挂死不被掐断时必红。
    CLOSE_OUT_LIMIT = 4.0

    def test_hanging_model_is_cut_off(self, monkeypatch):
        """⭐⭐ 效果级：模型挂死 ⇒ 必须在单轮上限内被掐断（不能吊着）。

        ⚠️ 这条咬得住"预算壳不再掐表"的变异（结构级 R3 抓不住）。
        """
        model = _ScriptedModel(tool_rounds=1, delay=5.0)
        t0 = time.monotonic()
        answer, degradations, _ = _employee_run(
            monkeypatch, model=model, round_timeout=0.4, total_timeout=30.0
        )
        elapsed = time.monotonic() - t0

        # ⭐ 窗口锚点 = **第一次模型决策**的时刻（不是整条链路的起点）：
        #   冷启动（deepagents 惰性导入 ≈3.2s）与"挂死有没有被掐断"无关。
        assert model.first_call_at is not None, "模型压根没被调用 ⇒ 场景没搭起来"
        window = time.monotonic() - model.first_call_at
        assert window < self.CLOSE_OUT_LIMIT, (
            f"模型挂死没有被单轮闸掐断（从挂死起等了 {window:.1f}s）"
        )
        assert elapsed < 60.0, f"整条链路异常地慢（{elapsed:.1f}s）"
        reasons = [d.get("reason") for d in degradations]
        assert "deep_agent_budget_exceeded" in reasons, (
            f"模型挂死必须如实降级，实际: {reasons}"
        )
        assert "退化后的单趟答案" in answer
        _assert_degraded_answer(answer)

    def test_hanging_tool_is_cut_off(self, monkeypatch):
        """⭐⭐ 效果级：工具挂死 ⇒ 必须在单轮上限内被掐断。

        ⚠️ 工具侧只"登记"违约（LangGraph 的 ToolNode 会吞工具异常），
          由下一次模型调用抛出 ⇒ 这里断言的是"确实被掐断了 + 确实降级了"。
        """
        _SLOW_TOOL_STARTS.clear()
        model = _ScriptedModel(tool_rounds=10_000)
        t0 = time.monotonic()
        answer, degradations, _ = _employee_run(
            monkeypatch,
            model=model,
            tools=[_slow_tool],
            round_timeout=0.4,
            total_timeout=30.0,
        )
        elapsed = time.monotonic() - t0

        # ⭐ 窗口锚点 = **挂死工具开始执行**的时刻。
        assert _SLOW_TOOL_STARTS, "挂死工具压根没被调用 ⇒ 场景没搭起来"
        window = time.monotonic() - _SLOW_TOOL_STARTS[0]
        assert window < self.CLOSE_OUT_LIMIT, (
            f"工具挂死没有被单轮闸掐断（从挂死起等了 {window:.1f}s）"
        )
        assert elapsed < 60.0, f"整条链路异常地慢（{elapsed:.1f}s）"
        reasons = [d.get("reason") for d in degradations]
        assert "deep_agent_budget_exceeded" in reasons, (
            f"工具挂死必须如实降级（安全网），实际: {reasons}"
        )
        _assert_degraded_answer(answer)

    def test_tool_side_breach_is_reported_even_when_the_graph_ends_normally(
        self, monkeypatch
    ):
        """⭐⭐ 效果级：**工具侧登记的超限**，在图**正常收尾**时也必须如实降级。

        ⚠️ 这条守的是**第二道保险**（安全网）:
          工具异常会被 LangGraph 的 ToolNode 吞掉 ⇒ 预算内核只能"登记"违约
          （budget.record_breach）⇒ 如果图在违约之后**正常收尾**了，
          那个异常**永远不会被抛出来** ⇒ 只有
          `if budget.breach is not None:` 这道安全网能兜住。

        ⭐⭐ 这条是**变异探针逼出来的**（2026-12-03）:
          把安全网那段降级记录抹掉，原先**没有任何守卫**变红
          ⇒ 那是一条真空洞（"降级要留痕"只覆盖了模型侧抛异常那条路径）。
        """
        from app.agents import deep_employee as deep_mod

        captured: dict = {}

        class _FakeNormalAgent:
            """假装图**正常收尾**（不抛任何异常）的替身。"""

            def __init__(self, model, tools) -> None:
                self._model = model
                self._tools = tools

            def invoke(self, payload, config=None, **_kw):
                # ① 先走一次模型: 预算的 begin_round 在这里 ⇒ 单轮 deadline 生效
                self._model.invoke([HumanMessage(content="q")])
                # ② 再调工具: 它挂死 ⇒ 预算内核**登记**违约（异常被工具壳吞掉）
                #   ⚠️ 循环变量不叫 `tool`：那个名字已被文件顶部的 import 占着
                #     （ruff F402 会判遮蔽 ⇒ CI 的 ruff 会红）
                for hanging_tool in self._tools:
                    try:
                        hanging_tool.invoke({"query": "q"})
                    except Exception:  # noqa: BLE001 - 工具壳已吞异常，这里只是兜底
                        pass
                # ③ 图**正常收尾** ⇒ 违约永远不会被抛出来 ⇒ 只剩安全网
                return {"messages": [AIMessage(content="## 结论\n看起来完成了")]}

        def _fake_build(**kw):
            captured["model"] = kw.get("model")
            captured["tools"] = list(kw.get("mcp_tools") or [])
            return _FakeNormalAgent(captured["model"], captured["tools"])

        monkeypatch.setattr(deep_mod, "build_deep_agent", _fake_build)

        model = _ScriptedModel(tool_rounds=10_000)
        answer, degradations, _ = _employee_run(
            monkeypatch,
            model=model,
            tools=[_slow_tool],
            round_timeout=0.2,
            total_timeout=30.0,
        )

        reasons = [d.get("reason") for d in degradations]
        assert "deep_agent_budget_exceeded" in reasons, (
            f"工具侧登记的超限在图正常收尾时也必须如实降级，实际: {reasons}"
        )
        assert "看起来完成了" not in answer, (
            "违约之后不许把图的『成功收尾』当成正常答案交出去"
        )
        _assert_degraded_answer(answer)


# ============================================================
# N4/N5 契约级：数值不许在调用点被改大
# ============================================================


def _deep_agent_method_ast() -> ast.FunctionDef:
    from app.agents.deep_employee import DeepAgentEmployee

    tree = ast.parse(textwrap.dedent(inspect.getsource(DeepAgentEmployee._run_deep_agent)))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_run_deep_agent":
            return node
    raise AssertionError("没找到 _run_deep_agent")


def _eval_int_expr(node: ast.AST, max_tool_steps: int) -> int:
    """把 `self.MAX_TOOL_STEPS * 2 + 3` 这类表达式算成整数。

    ⚠️ 只允许"常量 + self.MAX_TOOL_STEPS"这种形状：先把 `self.MAX_TOOL_STEPS`
      换成常量，剩下的就是纯算术 ⇒ 可以安全求值（不许 eval 任意源码）。
    """

    class _Sub(ast.NodeTransformer):
        def visit_Attribute(self, node: ast.Attribute):  # noqa: N802
            if (
                isinstance(node.value, ast.Name)
                and node.value.id == "self"
                and node.attr == "MAX_TOOL_STEPS"
            ):
                return ast.Constant(value=max_tool_steps)
            return node

    expr = _Sub().visit(ast.Expression(body=node))
    ast.fix_missing_locations(expr)
    code = compile(expr, "<recursion_limit>", "eval")
    value = eval(code, {"__builtins__": {}}, {})  # noqa: S307 - 上面已把变量替成常量
    if not isinstance(value, int) or isinstance(value, bool):
        raise AssertionError(f"recursion_limit 不是整数: {value!r}")
    return value


class TestCapsAreNotInflated:
    def test_recursion_limit_value_is_bounded(self):
        """⭐⭐ R1 只查"键在不在" ⇒ 9999 照样绿；这里查**值**。

        判定：recursion_limit 算出来必须是有限整数，且 ≤ MAX_TOOL_STEPS*2+3。
        """
        from app.agents.deep_employee import DeepAgentEmployee

        cap = DeepAgentEmployee.MAX_TOOL_STEPS * 2 + 3
        values: list[int] = []
        for node in ast.walk(_deep_agent_method_ast()):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr != "invoke":
                continue
            for kw in node.keywords:
                if kw.arg != "config":
                    continue
                for sub in ast.walk(kw.value):
                    if not isinstance(sub, ast.Dict):
                        continue
                    for k, v in zip(sub.keys, sub.values, strict=True):
                        if not (isinstance(k, ast.Constant) and k.value == "recursion_limit"):
                            continue
                        values.append(_eval_int_expr(v, DeepAgentEmployee.MAX_TOOL_STEPS))

        assert values, "没找到 recursion_limit（若写法变了请补判定）"
        for v in values:
            assert v <= cap, (
                f"recursion_limit={v} 超过上限 {cap}（MAX_TOOL_STEPS*2+3）"
                f" ⇒ 落到 deepagents 默认 9999 的量级"
            )

    def test_budget_arguments_are_the_settings_values_verbatim(self):
        """⭐⭐⭐ 堵"R4/R5 认不出数值被改大"的洞。

        R4 断言源码里出现过 `settings.EMPLOYEE_AGENT_*`，R5 断言 **settings 里的值**
        —— 于是调用点写 `settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT * 0 + 1e9` 两条都绿。
        ⇒ 这里断言：传给 AgentBudget 的 max_rounds / round_limit / total_limit
          **必须就是** settings / MAX_TOOL_STEPS 本身（不许任何算术）。
        """
        found: dict[str, ast.AST] = {}
        for node in ast.walk(_deep_agent_method_ast()):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if node.func.id != "AgentBudget":
                continue
            for kw in node.keywords:
                if kw.arg in {"max_rounds", "round_limit", "total_limit"}:
                    found[kw.arg] = kw.value

        assert set(found) == {"max_rounds", "round_limit", "total_limit"}, (
            f"AgentBudget 的三个额度不齐: {sorted(found)}"
        )

        def _is(expr: ast.AST, dotted: str) -> bool:
            return ast.unparse(expr) == dotted

        assert _is(found["max_rounds"], "self.MAX_TOOL_STEPS"), (
            f"max_rounds 必须是 self.MAX_TOOL_STEPS 本身，实际: {ast.unparse(found['max_rounds'])}"
        )
        assert _is(found["round_limit"], "settings.EMPLOYEE_AGENT_ROUND_TIMEOUT"), (
            f"round_limit 必须是 settings.EMPLOYEE_AGENT_ROUND_TIMEOUT 本身，"
            f"实际: {ast.unparse(found['round_limit'])}"
        )
        assert _is(found["total_limit"], "settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT"), (
            f"total_limit 必须是 settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT 本身，"
            f"实际: {ast.unparse(found['total_limit'])}"
        )


# ============================================================
# N6 可见性：前端码表必须覆盖后端写出的降级原因码
# ============================================================


def _dict_literal_codes(text: str, key: str) -> set[str]:
    """扫出所有 `{"stage": ..., "reason": "..."}` 字面量里的指定键的值。

    ⚠️ 为什么必须用 **AST** 而不是正则（2026-12-03 复核）:
      正则 `"reason": "([a-z0-9_]+)"` 会把**非降级**的 JSON 也算进来 ——
      实测抓到 app/tasks/trigger_inbox.py 的 `{"accept": true, "reason": "r"}`
      ⇒ 守卫误报「前端缺码 r」。
      ⇒ 只认**同时**带 stage 与 reason 两个键的 dict 字面量（那才是降级记录），
        且只取**常量**值（变量值来自调用点，由调用扫描兜住）。
    """
    found: set[str] = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:  # pragma: no cover - 源码不该有语法错
        return found
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        keys = {
            k.value
            for k in node.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)
        }
        if not {"stage", "reason"} <= keys:
            continue
        for k, v in zip(node.keys, node.values, strict=True):
            if not (isinstance(k, ast.Constant) and k.value == key):
                continue
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                found.add(v.value)
    return found


def _backend_reasons() -> set[str]:
    """后端**实际写出**的降级原因码（扫源码里的字面量，不是猜）。"""
    backend = REPO_ROOT / "backend" / "app"
    reasons: set[str] = set()
    for path in backend.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r'tool_loop_degradation\([^)]*?"([a-z0-9_]+)"', text):
            reasons.add(m.group(1))
        reasons |= _dict_literal_codes(text, "reason")
    return reasons


def _backend_stages() -> set[str]:
    """后端**实际写出**的降级阶段码（同一套 AST 扫描）。"""
    backend = REPO_ROOT / "backend" / "app"
    stages: set[str] = set()
    for path in backend.rglob("*.py"):
        stages |= _dict_literal_codes(path.read_text(encoding="utf-8"), "stage")
    return stages


def _frontend_labels() -> set[str]:
    text = (REPO_ROOT / "frontend" / "src" / "degradations.ts").read_text(encoding="utf-8")
    block = re.search(
        r"DEGRADATION_REASON_LABELS[^=]*=\s*\{(.*?)\}", text, re.S
    )
    assert block, "frontend/src/degradations.ts 里找不到 DEGRADATION_REASON_LABELS"
    return set(re.findall(r"([a-z0-9_]+)\s*:", block.group(1)))


class TestDegradationIsVisibleToUsers:
    def test_frontend_labels_cover_backend_reasons(self):
        """⭐ 后端写出的原因码，前端必须有中文标签（缺 ⇒ 用户看到原始码）。

        ⚠️ 这条原本是 **strict xfail**（2026-12-03 QA 评审登记的已知缺口：
          `deep_agent_budget_exceeded` 没进 frontend/src/degradations.ts）。
          缺口已修（码表补齐 + 答案正文前置说明）⇒ marker 已摘。
          守卫继续留着：后端再加新的降级原因码时，它会立刻变红提醒补码表。
        """
        missing = sorted(_backend_reasons() - _frontend_labels())
        assert not missing, f"前端码表缺这些降级原因码: {missing}"

    def test_frontend_stage_labels_cover_backend_stages(self):
        """⭐ 阶段码同理：后端写出的 stage，前端必须有中文标签。

        ⚠️ 2026-12-03 摘掉 strict xfail 时**顺手暴露**的真缺口：
          `injection_blocked`（supervisor 阶段的静态注入拦截）一直在
          前端码表里缺席 ⇒ 用户在 trace 抽屉里看到的是原始英文码。
          ⇒ 阶段码也纳入守卫（此前只守了原因码）。
        """
        text = (REPO_ROOT / "frontend" / "src" / "degradations.ts").read_text(
            encoding="utf-8"
        )
        block = re.search(r"DEGRADATION_STAGE_LABELS[^=]*=\s*\{(.*?)\}", text, re.S)
        assert block, "frontend/src/degradations.ts 里找不到 DEGRADATION_STAGE_LABELS"
        labels = set(re.findall(r"([a-z0-9_]+)\s*:", block.group(1)))
        missing = sorted(_backend_stages() - labels)
        assert not missing, f"前端码表缺这些降级阶段码: {missing}"

    def test_degradation_reason_reaches_the_span_meta(self):
        """⭐⭐ 降级事实必须能进 span meta（否则"如实降级"只是日志里的一句话）。"""
        from app.agents.employees import tool_loop_degradation
        from app.observability.tracer import _degradation_meta

        rec = tool_loop_degradation(RuntimeError("x"), "deep_agent_budget_exceeded")
        meta = _degradation_meta({"degradations": [rec]})
        assert meta is not None, "降级摘要没被提取出来 ⇒ trace 抽屉看不到"
        assert meta["degradation_entries"] == [
            {"stage": "tool_loop", "reason": "deep_agent_budget_exceeded"}
        ], f"降级配对记录不对: {meta}"


# ============================================================
# N7 配置级口径（技术总监补：QA 的 N1-N6 钉的是"接线与数值"，这里钉"两个限额之间的关系"
#     —— 限额本身写错比例，N1-N6 全绿也照样会误杀或形同虚设）
# ============================================================


class TestBudgetRatiosMakeSense:
    """限额之间的比例必须自洽。

    ⚠️ 前提纠正（2026-12-03 QA 评审）：**别拿"前端等待窗口 180s"当依据** ——
      180s 是 Playwright 的断言超时；生产前端**没有**答案超时（只有用户主动停止的
      AbortController）。真正的约束是下面这三条。
    """

    def test_round_limit_is_below_total_limit(self):
        """单轮上限必须小于总预算，否则单轮闸形同虚设。"""
        from app.config import settings

        assert settings.EMPLOYEE_AGENT_ROUND_TIMEOUT < settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT, (
            f"单轮 {settings.EMPLOYEE_AGENT_ROUND_TIMEOUT}s 不得 >= 总预算 "
            f"{settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT}s"
        )

    def test_total_limit_is_not_wider_than_the_diagnostic_one(self):
        """员工侧是"用工具回答业务问题"，不该比"排障取证"的预算还宽。"""
        from app.config import settings

        assert settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT <= settings.DIAGNOSTIC_TOTAL_TIMEOUT, (
            "员工侧总预算不该比诊断侧宽（诊断是更重的排障取证）"
        )

    def test_total_limit_binds_before_the_worst_case(self):
        """总预算必须小于"轮数 × 单轮"—— 否则总闸是摆设（每轮都刚好不超总闸）。"""
        from app.agents.deep_employee import DeepAgentEmployee
        from app.config import settings

        worst = DeepAgentEmployee.MAX_TOOL_STEPS * settings.EMPLOYEE_AGENT_ROUND_TIMEOUT
        assert settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT < worst, (
            f"总预算 {settings.EMPLOYEE_AGENT_TOTAL_TIMEOUT}s 必须小于 "
            f"{DeepAgentEmployee.MAX_TOOL_STEPS}轮×单轮 {settings.EMPLOYEE_AGENT_ROUND_TIMEOUT}s"
            f" = {worst}s，否则总闸永远轮不到"
        )

    def test_round_limit_cuts_mcp_tool_timeout_far_short(self):
        """单轮闸的真正职责是掐断挂死的 MCP 工具（其默认超时 300s）。"""
        from app.config import settings

        assert settings.EMPLOYEE_AGENT_ROUND_TIMEOUT <= 60.0, (
            "单轮闸必须远小于 MCP 写操作工具的默认超时(300s, 见 app/retrieval/mcp_client.py)"
            f"，当前 {settings.EMPLOYEE_AGENT_ROUND_TIMEOUT}s"
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
