"""
================================================================
测试: 员工工具循环 (BaseEmployeeAgent._run_tool_loop) 与工具装配
================================================================
P1 补全的守卫测试。守的不变量:

  W1  员工没有绑定 server(或无任务上下文) → 单趟作答, 不进工具循环
  W2  能力绑定的唯一真相 = extensions.config 的 employee_id 字段(计划 §3);
      只装配绑定给该员工的启用 mcp 扩展源, 改绑/停用立即生效
  W3  工具循环里每个动作经 action_scope 且 step_index 随步递增(进幂等键)
  W4  工具失败以文本回填给模型继续(审计已记 FAILED), 不炸节点、
      但也绝不渲染成"执行成功"
  W5  超出 MAX_TOOL_STEPS **不再抛错**(2026-12-03 改) → 如实降级:
      单趟作答 + 降级记录 + 答案正文前置说明（用户看得见），
      而不是让上层把任务判 FAILED、用户只见到「服务暂时不可用」
================================================================
"""

import os
import sys

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


def _state(**over):
    from langchain_core.messages import HumanMessage

    base = {
        "messages": [HumanMessage(content="帮我建个工单")],
        "task_id": "task_toolloop",
        "current_employee": "it_support",
        "user_id": "u1",
        "status": "EXECUTING",
        "entities": [],
        "permitted_doc_ids": [],
    }
    base.update(over)
    return base


def _probe_tool(seen: list, name: str = "probe_tool"):
    """经 require_action_context 记录 step_index 的假工具 —— 证明循环把
    每步的 action_scope 绑对了(这正是幂等键的输入之一)。
    ⚠️ 形参必须与脚本里的 tool_calls args 键一致: StructuredTool 按
    args_schema 校验, 键不匹配会在进函数体之前就抛 ValidationError。"""
    from app.actions.bus import require_action_context

    def _call(x: int = 0):
        ctx = require_action_context()
        seen.append((name, ctx.step_index, ctx.task_id))
        return "ok-result"

    return StructuredTool.from_function(func=_call, name=name, description="probe")


class _ScriptedLLM:
    """按脚本吐 AIMessage 的假 LLM: bind_tools 返回自身, invoke 逐条弹出。"""

    def __init__(self, script):
        self._script = list(script)
        self.invocations = 0

    def bind_tools(self, _tools):
        return self

    def invoke(self, _messages):
        self.invocations += 1
        return self._script.pop(0)


@pytest.fixture
def tool_env(tmp_db_path, monkeypatch):
    from app.tasks import repo

    repo.ensure_schema()

    from app.agents import employees as emp

    monkeypatch.setattr(
        emp, "grounded_retrieve",
        lambda question, linked_entities=None, top_k=None, *, permitted_doc_ids=None,
        user_id=None, user_roles=None: {
            "merged": [], "context_text": "条文", "has_results": True,
            "is_high_risk": False, "vector_results": [], "bm25_results": [],
            "graph_results": [], "weknora_results": [], "reranked": False,
        },
    )
    return emp


class TestNoToolsKeepsSinglePass:
    def test_no_bound_servers_runs_single_pass(self, tool_env, monkeypatch):
        """W1: it_support 名下没有启用的绑定 server → 不进工具循环。"""
        emp = tool_env
        calls: list = []
        monkeypatch.setattr(emp, "_mcp_tools_for_employee", lambda eid: calls.append(eid) or [])
        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        out = agent(_state())
        assert calls == ["it_support"], "工具装配没有被查询"
        assert out["agent_outputs"]["knowledge"] == "单趟答案"

    def test_tools_without_task_context_skip_loop(self, tool_env, monkeypatch):
        """W1: 纯对话路径(无 task_id)不进工具循环 —— 无归属的副作用会被
        总线拒绝, 与其每个工具都失败, 不如不进循环。"""
        emp = tool_env
        monkeypatch.setattr(emp, "_mcp_tools_for_employee", lambda eid: [_probe_tool([])])
        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "对话答案"  # type: ignore[method-assign]
        out = agent(_state(task_id=""))
        assert out["agent_outputs"]["knowledge"] == "对话答案"


class TestToolAssembly:
    @staticmethod
    def _ext(ext_id: str, employee_id: str | None = None, type_: str = "mcp"):
        from types import SimpleNamespace

        return SimpleNamespace(
            id=ext_id,
            type=type_,
            config={"employee_id": employee_id} if employee_id else {},
            enabled=True,
        )

    def test_assembles_only_servers_bound_to_the_employee(self, tmp_db_path, monkeypatch):
        """W2: 绑定的唯一真相是 extensions.config 的 employee_id 字段(计划 §3)。

        只装配**绑定给该员工**的启用 mcp 扩展源; 绑给别人的 / 未绑定的 /
        非 mcp 类型的都不装 —— 员工能力必须显式授予(与总线"缺省最严"同向)。
        """
        import app.api.extensions as ext_mod
        import app.retrieval.mcp_client as mcp_mod
        from app.agents import employees as emp

        built_for: list[str] = []
        monkeypatch.setattr(
            ext_mod,
            "list_enabled",
            lambda: [
                self._ext("hr_server", employee_id="hr_assistant"),
                self._ext("finance_server", employee_id="finance"),
                self._ext("orphan_server"),  # 没写 employee_id = 未授予任何人
                self._ext("api_source", type_="api"),
            ],
        )
        monkeypatch.setattr(
            mcp_mod,
            "mcp_tools_to_langchain",
            lambda config, server_label: built_for.append(server_label) or [{"t": 1}],
        )

        tools = emp._mcp_tools_for_employee("hr_assistant")

        assert built_for == ["hr_server"], f"装配了未绑定给该员工的扩展源: {built_for}"
        assert tools == [{"t": 1}]

    def test_rebinding_takes_effect_without_code_change(self, tmp_db_path, monkeypatch):
        """W2 的另一半: 在扩展里把 server 改绑给别的员工, 原员工立即失去
        该能力 —— 这正是"能力在扩展里管理"的验收形态。"""
        import app.api.extensions as ext_mod
        import app.retrieval.mcp_client as mcp_mod
        from app.agents import employees as emp

        monkeypatch.setattr(
            ext_mod,
            "list_enabled",
            lambda: [self._ext("hr_server", employee_id="finance")],
        )
        monkeypatch.setattr(
            mcp_mod, "mcp_tools_to_langchain", lambda config, server_label: []
        )
        assert emp._mcp_tools_for_employee("hr_assistant") == []


class TestToolLoop:
    def test_loop_executes_tools_and_increments_step_index(self, tool_env, monkeypatch):
        """W3: 循环执行工具, 每步 step_index 递增; 最终答案来自收尾文本。

        ⚠️ 步数按"一轮 LLM 调用"计: 同一条响应里的多个调用是**同一步**
          (同工具同参的并行重复调用幂等合并, 是对的); 跨步才递增。
        """
        emp = tool_env
        seen: list = []
        tools = [_probe_tool(seen)]
        monkeypatch.setattr(emp, "_mcp_tools_for_employee", lambda eid: tools)
        script = _ScriptedLLM([
            AIMessage(content="", tool_calls=[
                {"name": "probe_tool", "args": {"x": 1}, "id": "call_1"},
            ]),
            AIMessage(content="", tool_calls=[
                {"name": "probe_tool", "args": {"x": 2}, "id": "call_2"},
            ]),
            AIMessage(content="工单已建好", tool_calls=[]),
        ])
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: script)

        agent = emp.ItSupportEmployee()
        out = agent(_state())
        assert out["agent_outputs"]["knowledge"] == "工单已建好"
        assert [(s[1], s[2]) for s in seen] == [(0, "task_toolloop"), (1, "task_toolloop")], (
            f"step_index 没有随步递增: {seen} —— 幂等键会撞"
        )
        assert script.invocations == 3

    def test_tool_failure_is_fed_back_not_fatal(self, tool_env, monkeypatch):
        """W4: 工具抛错 → 以失败文本回填, 模型收尾, 节点不炸。"""
        emp = tool_env

        def _boom(x: int = 0):
            raise RuntimeError("扩展源挂了")

        failing = StructuredTool.from_function(func=_boom, name="boom_tool", description="x")
        monkeypatch.setattr(emp, "_mcp_tools_for_employee", lambda eid: [failing])
        script = _ScriptedLLM([
            AIMessage(content="", tool_calls=[
                {"name": "boom_tool", "args": {}, "id": "c1"},
            ]),
            AIMessage(content="工具失败了, 我先人工跟进", tool_calls=[]),
        ])
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: script)

        agent = emp.ItSupportEmployee()
        out = agent(_state())
        assert "人工跟进" in out["agent_outputs"]["knowledge"]

    def test_step_limit_degrades_instead_of_raising(self, tool_env, monkeypatch):
        """W5（2026-12-03 改）: 模型永远要工具 → 步数用满**不再抛错**。

        ⚠️ 旧行为是 `raise RuntimeError("超出最大工具步数")` ⇒ 上层把任务判
          FAILED ⇒ 用户只见「服务暂时不可用」，看不出"这一轮到底干了什么"。
          现在按"预算用尽"如实降级：单趟作答 + 降级记录 + 答案正文前置说明。

        ⚠️ 这条**改了任务状态机语义**（FAILED ⇒ 完成但带降级）⇒
          与 app/agents/employees.py::_run_tool_loop 的注释是同一件事的两面。
        """
        emp = tool_env
        seen: list = []
        monkeypatch.setattr(emp, "_mcp_tools_for_employee", lambda eid: [_probe_tool(seen)])
        endless = _ScriptedLLM([
            AIMessage(content="", tool_calls=[
                {"name": "probe_tool", "args": {"x": i}, "id": f"c{i}"},
            ])
            for i in range(50)
        ])
        monkeypatch.setattr("app.utils.llm.get_llm", lambda **kw: endless)

        agent = emp.ItSupportEmployee()
        agent._answer = lambda q, c: "单趟答案"  # type: ignore[method-assign]
        out = agent(_state())
        answer = out["agent_outputs"]["knowledge"]
        assert "## 说明：工具调用未完成" in answer, f"降级答案没有前置说明: {answer}"
        assert "单趟答案" in answer, f"降级答案没有单趟作答正文: {answer}"
        reasons = [d.get("reason") for d in (out.get("degradations") or [])]
        assert "employee_tool_loop_max_steps" in reasons, (
            f"步数用满的降级记录没写进侧车: {reasons}"
        )


class TestHandoffStrategy:
    def _emp_module(self):
        from app.agents import employees as emp

        return emp

    def test_strategy_off_by_default(self, tool_env, monkeypatch):
        from app.config import settings

        monkeypatch.setattr(settings, "EMPLOYEE_HANDOFF_STRATEGY", "off")
        emp = self._emp_module()
        agent = emp.ItSupportEmployee()
        assert agent._decide_handoff(_state(), {}) == "", (
            "策略关闭时竟然转交了"
        )

    def test_llm_strategy_respects_whitelist(self, tool_env, monkeypatch):
        """LLM 决策器的输出只能落在 handoff_targets 白名单里。"""
        from app.config import settings

        emp = self._emp_module()
        monkeypatch.setattr(settings, "EMPLOYEE_HANDOFF_STRATEGY", "llm")
        monkeypatch.setattr(
            "app.utils.llm.get_llm", lambda **kw: _ScriptedLLM([AIMessage(content="finance")])
        )
        state = _state(current_employee="hr_assistant")
        # hr_assistant 的 handoff_targets 里没有 finance → 不转
        agent = emp.HrAssistantEmployee()
        assert agent._decide_handoff(state, {}) == "", "LLM 说了白名单之外的人竟然照转"
        # 返回白名单内的人 → 转
        monkeypatch.setattr(
            "app.utils.llm.get_llm", lambda **kw: _ScriptedLLM([AIMessage(content="it_support")])
        )
        assert agent._decide_handoff(state, {}) == "it_support"

    def test_llm_failure_means_no_handoff(self, tool_env, monkeypatch):
        from app.config import settings

        emp = self._emp_module()
        monkeypatch.setattr(settings, "EMPLOYEE_HANDOFF_STRATEGY", "llm")

        def _boom(**kw):
            raise RuntimeError("LLM 超时")

        monkeypatch.setattr("app.utils.llm.get_llm", _boom)
        agent = emp.HrAssistantEmployee()
        assert agent._decide_handoff(_state(current_employee="hr_assistant"), {}) == "", (
            "判定失败必须落在'不转交'的安全侧"
        )

    def test_injected_decider_wins_over_config(self, tool_env, monkeypatch):
        """显式注入优先于配置(机制可独立测试, 约定 #4)。"""
        from app.config import settings

        emp = self._emp_module()
        monkeypatch.setattr(settings, "EMPLOYEE_HANDOFF_STRATEGY", "off")
        agent = emp.HrAssistantEmployee()
        agent.handoff_decider = staticmethod(lambda state: "it_support")
        assert agent._decide_handoff(_state(current_employee="hr_assistant"), {}) == "it_support"
