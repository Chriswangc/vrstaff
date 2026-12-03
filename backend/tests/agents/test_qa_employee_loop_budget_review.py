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
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool

REPO_ROOT = Path(__file__).resolve().parents[3]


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

    @property
    def _llm_type(self) -> str:
        return "qa-scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: ANN001, ANN003
        self.cursor += 1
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


@tool("qa_probe_tool")
def _slow_tool(query: str) -> str:
    """挂死的工具替身（模拟 MCP 不可达）。"""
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
        assert answer == "退化后的单趟答案", "超限时不能把'看起来正常的答案'交出去"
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

        assert elapsed < 4.0, f"模型挂死没有被单轮闸掐断（等了 {elapsed:.1f}s）"
        reasons = [d.get("reason") for d in degradations]
        assert "deep_agent_budget_exceeded" in reasons, (
            f"模型挂死必须如实降级，实际: {reasons}"
        )
        assert answer == "退化后的单趟答案"

    def test_hanging_tool_is_cut_off(self, monkeypatch):
        """⭐⭐ 效果级：工具挂死 ⇒ 必须在单轮上限内被掐断。

        ⚠️ 工具侧只"登记"违约（LangGraph 的 ToolNode 会吞工具异常），
          由下一次模型调用抛出 ⇒ 这里断言的是"确实被掐断了 + 确实降级了"。
        """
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

        assert elapsed < 4.0, f"工具挂死没有被单轮闸掐断（等了 {elapsed:.1f}s）"
        reasons = [d.get("reason") for d in degradations]
        assert "deep_agent_budget_exceeded" in reasons, (
            f"工具挂死必须如实降级（安全网），实际: {reasons}"
        )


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


def _backend_reasons() -> set[str]:
    """后端**实际写出**的降级原因码（扫源码里的字面量，不是猜）。"""
    backend = REPO_ROOT / "backend" / "app"
    reasons: set[str] = set()
    for path in backend.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r'tool_loop_degradation\([^)]*?"([a-z0-9_]+)"', text):
            reasons.add(m.group(1))
        for m in re.finditer(r'"reason"\s*:\s*"([a-z0-9_]+)"', text):
            reasons.add(m.group(1))
    return reasons


def _frontend_labels() -> set[str]:
    text = (REPO_ROOT / "frontend" / "src" / "degradations.ts").read_text(encoding="utf-8")
    block = re.search(
        r"DEGRADATION_REASON_LABELS[^=]*=\s*\{(.*?)\}", text, re.S
    )
    assert block, "frontend/src/degradations.ts 里找不到 DEGRADATION_REASON_LABELS"
    return set(re.findall(r"([a-z0-9_]+)\s*:", block.group(1)))


class TestDegradationIsVisibleToUsers:
    @pytest.mark.xfail(
        strict=True,
        reason=(
            "已知缺口（2026-12-03 QA 评审）：deep_agent_budget_exceeded 这个原因码"
            "没有进 frontend/src/degradations.ts 的码表 ⇒ 用户在 trace 抽屉里看到的是"
            "原始码而不是人话。修完（补码表）后本用例会 XPASS ⇒ strict xfail 变红，"
            "提醒把 marker 摘掉。"
        ),
    )
    def test_frontend_labels_cover_backend_reasons(self):
        """⭐ 后端写出的原因码，前端必须有中文标签（缺 ⇒ 用户看到原始码）。"""
        missing = sorted(_backend_reasons() - _frontend_labels())
        assert not missing, f"前端码表缺这些降级原因码: {missing}"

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


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
