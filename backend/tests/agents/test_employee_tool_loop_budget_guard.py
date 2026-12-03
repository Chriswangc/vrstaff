"""
================================================================
测试: 普通员工路径（app/agents/employees.py::_run_tool_loop）的墙钟预算护栏
================================================================
2026-12-03 · P0 批次 C2（普通员工路径 ReAct 循环护栏）

⭐ 为什么这份守卫是**效果级**的:
  上一批的评审实测过"结构级守卫认不出数值被改大"（QA 变异探针 M1/M2/M4/M8b
  4 条洞）⇒ 这里守的必须是**行为**：真跑一遍循环，断言"预算耗尽时没有启动
  新动作"、"步数用满返回降级答案而不是抛异常"。
  凡是只能靠查源码证明的，一律标注清楚是结构级。

守的不变量:

  E1  步数用满 ⇒ **不再抛 RuntimeError**：返回单趟作答 + 降级记录 +
      答案正文前置说明（用户看得见）
  E2  预算耗尽 ⇒ **不再启动新的工具动作**（检查点在动作之间，
      不是"把在途动作杀掉"）
  E3  在途的写动作**不被掐断**（放弃 ≠ 取消：被放弃的调用仍会在 MCP 侧做完
      ⇒ 模型跨步重试会换幂等键 ⇒ 重复写）
  E4  挂死的**模型调用**会被单轮闸掐断（模型无副作用 ⇒ 可以安全掐）
  E5  降级记录能区分「轮数用满」与「墙钟超限」两种原因（正文也一样）
  E6  额度口径自洽：单轮 < 总预算 ≤ 诊断侧总预算；额度取自 settings 且
      **调用点不许做算术**（结构级：AST 取真的调用参数）
  E7  降级原因码必须进前端码表（用户看到的不能是原始码）

对应测试: tests/graph/test_employee_tools.py（既有 W5 已随语义改动更新）
"""

from __future__ import annotations

import ast
import re
import time
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import StructuredTool

REPO_ROOT = Path(__file__).resolve().parents[3]

#: 员工节点的降级原因码（与 app/agents/employees.py::_budget_degradation 写出的
#: 三个字面量一一对应）—— 前端码表必须覆盖它们。
BUDGET_REASON_CODES = (
    "employee_tool_loop_max_steps",
    "employee_tool_loop_round_timeout",
    "employee_tool_loop_total_timeout",
)


def _state(**over) -> dict:
    base = {
        "messages": [HumanMessage(content="帮我建个工单")],
        "task_id": "task_budget",
        "current_employee": "it_support",
        "user_id": "u1",
        "status": "EXECUTING",
        "entities": [],
        "permitted_doc_ids": [],
    }
    base.update(over)
    return base


class _ScriptedLLM:
    """按脚本吐 AIMessage 的假 LLM（与 tests/graph/test_employee_tools.py 同款形状）。

    ⚠️ `bind_tools` 返回自身 ⇒ 员工循环拿到的是可调用对象；
      `invoke` 逐条弹出脚本，弹完就抛（防止"脚本写多了"变成静默通过）。
    """

    def __init__(self, script):
        self._script = list(script)
        self.invocations = 0

    def bind_tools(self, _tools):
        return self

    def invoke(self, _messages):
        self.invocations += 1
        if not self._script:
            raise AssertionError("假 LLM 的脚本被用完了 —— 用例的脚本条数不够")
        return self._script.pop(0)


class _HangingLLM:
    """invoke 永远挂住（模拟"模型侧不可达"）—— 单轮闸必须把它掐断。"""

    def __init__(self, sleep: float = 30.0):
        self._sleep = sleep
        self.invocations = 0

    def bind_tools(self, _tools):
        return self

    def invoke(self, _messages):
        self.invocations += 1
        time.sleep(self._sleep)
        return AIMessage(content="永远到不了这里")


@pytest.fixture
def emp_env(tmp_db_path, monkeypatch):
    """员工节点的最小运行环境（检索替身 + 库初始化）。"""
    from app.tasks import repo

    repo.ensure_schema()

    from app.agents import employees as emp

    monkeypatch.setattr(
        emp,
        "grounded_retrieve",
        lambda question, linked_entities=None, top_k=None, *, permitted_doc_ids=None,
        user_id=None, user_roles=None: {
            "merged": [], "context_text": "条文", "has_results": True,
            "is_high_risk": False, "vector_results": [], "bm25_results": [],
            "graph_results": [], "weknora_results": [], "reranked": False,
        },
    )
    return emp


def _slow_tool(calls: list, name: str, sleep: float) -> StructuredTool:
    """会睡 sleep 秒的假工具；每次真跑完都往 calls 里记一笔（副作用计数）。"""

    def _call(x: int = 0):
        time.sleep(sleep)
        calls.append(("done", name, x))
        return "ok-result"

    return StructuredTool.from_function(func=_call, name=name, description="probe")


class TestStepLimitDegradesInsteadOfFailing:
    """E1 + E5: 步数用满 ⇒ 降级答案（不是异常），且原因可区分。"""

    def test_step_limit_returns_degraded_answer_not_exception(self, emp_env, monkeypatch):
        emp = emp_env
        started: list = []
        monkeypatch.setattr(
            emp, "_mcp_tools_for_employee", lambda eid: [_slow_tool(started, "probe_tool", 0.0)]
        )
        endless = _ScriptedLLM([
            AIMessage(content="", tool_calls=[
                {"name": "probe_tool", "args": {"x": i}, "id": f"c{i}"},
            ])
            for i in range(50)
        ])
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: endless)

        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]

        # ⭐ 不抛异常就是第一半断言（旧行为在这里 raise RuntimeError）。
        out = agent(_state())
        answer = out["agent_outputs"]["knowledge"]
        assert "## 说明：工具调用未完成" in answer, f"降级答案没有前置说明: {answer}"
        assert "单趟答案" in answer, f"降级答案没有单趟作答正文: {answer}"
        assert "工具调用轮数用满" in answer, (
            f"正文没有说清是轮数用满: {answer}"
        )
        reasons = [d.get("reason") for d in (out.get("degradations") or [])]
        assert "employee_tool_loop_max_steps" in reasons, (
            f"步数用满的降级记录没写进侧车: {reasons}"
        )
        # 步数上限就是 MAX_TOOL_STEPS（8）⇒ 只跑满 8 步就该停
        assert len(started) == agent.MAX_TOOL_STEPS, (
            f"工具执行次数不是步数上限: {len(started)}"
        )

    def test_wall_clock_and_step_limit_have_different_reasons(self, emp_env, monkeypatch):
        """E5: 两种原因必须是**两个码**（排查时能一眼分开）。"""
        from app.config import settings

        emp = emp_env
        started: list = []
        monkeypatch.setattr(
            emp, "_mcp_tools_for_employee", lambda eid: [_slow_tool(started, "probe_tool", 0.0)]
        )
        endless = _ScriptedLLM([
            AIMessage(content="", tool_calls=[
                {"name": "probe_tool", "args": {"x": i}, "id": f"c{i}"},
            ])
            for i in range(50)
        ])
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: endless)
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT", 5.0)

        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        out = agent(_state())
        step_reasons = [d.get("reason") for d in (out.get("degradations") or [])]

        # 墙钟场景: 单轮 0.2s, 工具睡 0.5s ⇒ 预算在工具之后耗尽
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT", 0.2)
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT", 5.0)
        started2: list = []
        monkeypatch.setattr(
            emp, "_mcp_tools_for_employee", lambda eid: [_slow_tool(started2, "probe_tool", 0.5)]
        )
        two_rounds = _ScriptedLLM([
            AIMessage(content="", tool_calls=[
                {"name": "probe_tool", "args": {"x": i * 10 + 1}, "id": f"c{i}a"},
                {"name": "probe_tool", "args": {"x": i * 10 + 2}, "id": f"c{i}b"},
            ])
            for i in range(50)
        ])
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: two_rounds)
        agent2 = emp.ItSupportEmployee()
        agent2._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        out2 = agent2(_state())
        wall_reasons = [d.get("reason") for d in (out2.get("degradations") or [])]

        assert step_reasons != wall_reasons, (
            f"轮数用满与墙钟超限用了同一个码, 排查时分不开: {step_reasons} / {wall_reasons}"
        )
        assert set(wall_reasons) & {
            "employee_tool_loop_round_timeout",
            "employee_tool_loop_total_timeout",
        }, f"墙钟超限的码不对: {wall_reasons}"


class TestBudgetStopsStartingNewActions:
    """E2 + E3: 预算耗尽后**不再启动新动作**，而在途的动作**跑完**。"""

    def test_budget_exhausted_does_not_start_a_new_action(self, emp_env, monkeypatch):
        """⭐ 核心守卫: 一轮里两个工具调用，第一个睡过单轮预算 ⇒
        **第二个绝不能被启动**（动作之间的检查，不是掐断在途）。

        ⚠️ 为什么这条是本批的**硬约束**（不是优化）:
          ActionBus 的幂等键 = sha256(task_id|step_index|tool_name|args)
          （app/actions/bus.py:69-90）⇒ 跨步重试 = 另一把键 = 真执行。
          若把在途写动作掐掉并让模型重试 ⇒ 重复工单/重复提交。
        """
        from app.config import settings

        emp = emp_env
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT", 0.2)
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT", 5.0)

        done: list = []
        monkeypatch.setattr(
            emp, "_mcp_tools_for_employee", lambda eid: [_slow_tool(done, "probe_tool", 0.5)]
        )
        # ⚠️ 脚本给足 50 条: 万一"预算检查"被摘掉, 循环会继续跑 ⇒ 断言落在
        #   "启动了几个动作"上（而不是"脚本用完了"这种噪声报错）。
        script = _ScriptedLLM([
            AIMessage(content="", tool_calls=[
                {"name": "probe_tool", "args": {"x": i * 10 + 1}, "id": f"c{i}a"},
                {"name": "probe_tool", "args": {"x": i * 10 + 2}, "id": f"c{i}b"},
            ])
            for i in range(50)
        ])
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: script)

        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        out = agent(_state())

        # ① 只启动了**一个**动作（第二个被预算挡住）
        assert len(done) == 1, (
            f"预算耗尽后仍然启动了新动作(共 {len(done)} 个): {done}"
        )
        # ② 在途的那个动作**跑完了**（没有被掐断在半路）
        assert done and done[0][1] == "probe_tool", f"在途动作没有跑完: {done}"
        # ③ 结局是降级答案，不是异常
        answer = out["agent_outputs"]["knowledge"]
        assert "## 说明：工具调用未完成" in answer, f"没有降级说明: {answer}"
        reasons = [d.get("reason") for d in (out.get("degradations") or [])]
        assert "employee_tool_loop_round_timeout" in reasons, (
            f"预算耗尽的降级码不对: {reasons}"
        )

    def test_in_flight_action_is_not_killed(self, emp_env, monkeypatch):
        """E3: 在途的动作即使睡过单轮预算，也必须**跑完**（放弃 ≠ 取消）。

        ⚠️ 判据是**副作用计数**而不是耗时：在途动作跑完 ⇒ 计数 == 1；
          若实现把它掐断，计数会是 0（动作没跑完）或 2（模型重试了一次）。
        """
        from app.config import settings

        emp = emp_env
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT", 0.2)
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT", 5.0)

        done: list = []
        monkeypatch.setattr(
            emp, "_mcp_tools_for_employee", lambda eid: [_slow_tool(done, "probe_tool", 0.6)]
        )
        script = _ScriptedLLM([
            AIMessage(content="", tool_calls=[
                {"name": "probe_tool", "args": {"x": i * 10 + 1}, "id": f"c{i}a"},
                {"name": "probe_tool", "args": {"x": i * 10 + 2}, "id": f"c{i}b"},
            ])
            for i in range(50)
        ])
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: script)

        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        agent(_state())

        assert len(done) == 1, (
            f"在途动作被掐断或被重复执行(计数 {len(done)}): {done}"
        )


class TestModelCallIsCutOff:
    """E4: 挂死的模型调用会被单轮闸掐断（模型无副作用 ⇒ 可以安全掐）。"""

    def test_hanging_model_is_cut_off(self, emp_env, monkeypatch):
        from app.config import settings

        emp = emp_env
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT", 0.3)
        monkeypatch.setattr(settings, "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT", 5.0)
        monkeypatch.setattr(
            emp, "_mcp_tools_for_employee", lambda eid: [_slow_tool([], "probe_tool", 0.0)]
        )
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: _HangingLLM(sleep=8.0))

        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]

        t0 = time.monotonic()
        out = agent(_state())
        elapsed = time.monotonic() - t0

        assert elapsed < 5.0, f"挂死的模型调用没有被掐断(等了 {elapsed:.1f}s)"
        answer = out["agent_outputs"]["knowledge"]
        assert "## 说明：工具调用未完成" in answer, f"没有降级说明: {answer}"
        reasons = [d.get("reason") for d in (out.get("degradations") or [])]
        assert "employee_tool_loop_round_timeout" in reasons, (
            f"挂死模型被掐断的降级码不对: {reasons}"
        )


class TestBudgetLimitsAreSane:
    """E6: 额度口径（单轮 < 总预算 ≤ 诊断侧总预算）+ 调用点不许做算术。"""

    def test_round_limit_is_below_total_limit(self):
        from app.config import settings

        assert settings.EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT < settings.EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT, (
            f"单轮 {settings.EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT}s 不得 >= 总预算 "
            f"{settings.EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT}s"
        )

    def test_total_limit_is_not_wider_than_the_diagnostic_one(self):
        from app.config import settings

        assert settings.EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT <= settings.DIAGNOSTIC_TOTAL_TIMEOUT, (
            "普通员工路径的总预算不该比诊断侧宽（诊断是更重的排障取证）"
        )

    def test_call_site_uses_the_settings_values_verbatim(self):
        """结构级: 额度必须**逐字**是 settings 的值，不许在调用点做算术。

        ⚠️ 为什么用 AST 而不是文本子串（QA 评审的教训）: 方法里的**注释**
          就能满足一个字符串子串判定 ⇒ 探针咬不住 ⇒ 守卫是假绿。
          这里解析 AST，取 AgentBudget(...) 调用的关键字实参，
          断言它们就是 settings.XXX 的 Attribute 节点。
        """
        src = (REPO_ROOT / "backend" / "app" / "agents" / "employees.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(src)
        found: dict[str, ast.expr] = {}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if name != "AgentBudget":
                continue
            for kw in node.keywords:
                if kw.arg in ("round_limit", "total_limit", "max_rounds"):
                    found[kw.arg] = kw.value
        assert set(found) == {"max_rounds", "round_limit", "total_limit"}, (
            f"AgentBudget 的额度参数不完整: {sorted(found)}"
        )
        for key, expected in (
            ("round_limit", "EMPLOYEE_TOOL_LOOP_ROUND_TIMEOUT"),
            ("total_limit", "EMPLOYEE_TOOL_LOOP_TOTAL_TIMEOUT"),
        ):
            value = found[key]
            assert isinstance(value, ast.Attribute) and value.attr == expected, (
                f"{key} 必须是 settings.{expected} 本身, 实际是 {ast.dump(value)}"
            )
            assert isinstance(value.value, ast.Name) and value.value.id == "settings", (
                f"{key} 必须取自 settings, 实际是 {ast.dump(value)}"
            )


class TestFrontendCoversTheCodes:
    """E7: 降级原因码必须进前端码表（用户看到的不能是原始码）。"""

    def test_frontend_labels_cover_the_budget_codes(self):
        text = (REPO_ROOT / "frontend" / "src" / "degradations.ts").read_text(encoding="utf-8")
        block = re.search(r"DEGRADATION_REASON_LABELS[^=]*=\s*\{(.*?)\}", text, re.S)
        assert block, "frontend/src/degradations.ts 里找不到 DEGRADATION_REASON_LABELS"
        labels = set(re.findall(r"([a-z0-9_]+)\s*:", block.group(1)))
        missing = sorted(set(BUDGET_REASON_CODES) - labels)
        assert not missing, f"前端码表缺这些降级原因码: {missing}"

    def test_backend_writes_the_codes_as_literals(self):
        """结构级: 三个码必须写成 tool_loop_degradation(...) 的**字面量**参数。

        ⚠️ 为什么要钉这个: 前端码表覆盖守卫是**扫源码里的字面量**的
          （QA N6 的口径）⇒ 码一旦改成变量推导，守卫就看不见它 ⇒
          前端会静默显示原始码，而**没有任何报错**。
        """
        src = (REPO_ROOT / "backend" / "app" / "agents" / "employees.py").read_text(
            encoding="utf-8"
        )
        written = set(re.findall(r'tool_loop_degradation\([^)]*?"([a-z0-9_]+)"', src))
        missing = sorted(set(BUDGET_REASON_CODES) - written)
        assert not missing, f"后端没有以字面量写出这些降级码: {missing}"
