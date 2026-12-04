"""
================================================================
模块名: tests/agents/test_deep_employee.py
作用: DeepAgentEmployee 单元测试 —— D-1/D-2/D-3/D-4 不变量 + 路由逻辑
级别: 单元测试(进程内, 不依赖真 LLM)
对应 SPEC: deepagents 接入计划 §3.3 守卫测试

设计思路:
  1. 测 build_deep_agent 的真实构造路径(白盒, 不 mock create_deep_agent)
     —— 这才是 D-1/D-2/D-4 的真实验证, mock 会绕过整条防线;
  2. 测 _run_turn 的**分流**逻辑(有/无 task_id, 有/无 MCP 工具), 用
     monkeypatch _mcp_tools_for_employee 切换分支;
  3. 测 _run_deep_agent 的**降级**路径(get_llm 失败 / 工厂失败 /
     invoke 失败 / messages 空 / 最后一条 content 为空)—— 这些边界
     比 happy path 重要;
  4. 不依赖 deepagents 子 agent 的具体内部结构 —— 只看 tools_by_name
     键集合 + invoke 入口存在;
  5. 测 D-3 (ActionBus 旁路): 用 AST 扫描 deep_employee.py 不能直接调
     MCP 客户端/ActionBus 之外的副作用入口。
================================================================
"""

from __future__ import annotations

import inspect
from unittest.mock import MagicMock, patch

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.tools import tool


@tool
def _fake_mcp_tool(query: str) -> str:
    """Look something up. (test stub)"""
    return query


#: 与 L4.08 demo 同款 —— 永远不该出现在 DeepAgentEmployee 构造路径上的工具
_FORBIDDEN_TOOLS = frozenset({"write_file", "edit_file", "delete", "execute", "ls", "glob", "grep"})


class _ToolBindingFakeChatModel(BaseChatModel):
    """最小 fake —— 让 deepagents.resolve_model 不去 init_chat_model,
    让 model 节点不 NotImplementedError。详见 tests/learn_l4 同款实现。

    必须继承 BaseChatModel: deepagents.resolve_model 用 isinstance 判定,
    非 BaseChatModel 实例会被当作 model 字符串拿去 init_chat_model, 然后
    在 apply_provider_profile 里 .partition(':') 报 AttributeError。
    """

    # Pydantic 字段: BaseChatModel 要求 model_config + 一个空字段占位
    model_config = {"arbitrary_types_allowed": True}

    content: str = "pong"

    @property
    def _llm_type(self) -> str:
        return "fake-binding"

    def bind_tools(self, tools, **kwargs):
        self._bound_tool_count = len(tools) if tools else 0
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, ChatResult

        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=self.content))])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        return self._generate(messages, stop, run_manager, **kwargs)


@pytest.fixture
def fake_llm() -> _ToolBindingFakeChatModel:
    return _ToolBindingFakeChatModel()


# ============================================================
# D-1/D-2: 文件系统与 shell 工具白名单
# ============================================================


class TestBuildDeepAgentInvariants:
    """build_deep_agent 的真实构造路径应守住 D-1/D-2。"""

    def test_forbidden_filesystem_tools_not_exposed(self, fake_llm):
        """D-1: write_file/edit_file/delete/ls/glob/grep 不该暴露给模型。"""
        from app.agents.deep_employee import build_deep_agent

        agent = build_deep_agent(
            model=fake_llm,
            mcp_tools=[],
            system_prompt="你是深度研究员。",
            name="researcher-self-check",
        )
        tools_node = agent.get_graph().nodes.get("tools")
        assert tools_node is not None, "deepagents 图必须有 tools 节点"
        inner = getattr(tools_node, "data", tools_node)
        exposed = set((getattr(inner, "tools_by_name", None) or {}).keys())

        leaked = exposed & _FORBIDDEN_TOOLS
        assert not leaked, (
            f"DeepAgentEmployee 暴露了被禁工具 {leaked}; "
            f"完整可见: {sorted(exposed)}. "
            "D-1(关闭 fs)或 D-2(无 shell)被破坏。"
        )

    def test_exposes_read_file(self, fake_llm):
        """D-1 白名单: read_file 必须出现(FilesystemMiddleware 硬要求)。"""
        from app.agents.deep_employee import build_deep_agent

        agent = build_deep_agent(
            model=fake_llm,
            mcp_tools=[],
            system_prompt="你是深度研究员。",
            name="researcher-read-file",
        )
        inner = getattr(agent.get_graph().nodes["tools"], "data", None)
        exposed = set((getattr(inner, "tools_by_name", None) or {}).keys())
        assert "read_file" in exposed, (
            f"read_file 应被 FilesystemMiddleware 强制注册; 实际: {exposed}"
        )

    def test_extra_mcp_tools_are_additive(self, fake_llm):
        """D-3: extra MCP 工具经 mcp_tools_to_langchain 走 ActionBus; deepagents
        应原样暴露, 不替换/移除。"""
        from app.agents.deep_employee import build_deep_agent
        from langchain_core.tools import tool

        @tool
        def custom_lookup(query: str) -> str:
            """Look up something."""
            return query

        agent = build_deep_agent(
            model=fake_llm,
            mcp_tools=[custom_lookup],
            system_prompt="你是深度研究员。",
            name="researcher-extra",
        )
        inner = getattr(agent.get_graph().nodes["tools"], "data", None)
        exposed = set((getattr(inner, "tools_by_name", None) or {}).keys())
        assert "custom_lookup" in exposed, f"MCP 工具没被注册; 可见: {exposed}"
        # 同时禁工具也不能因此泄漏
        leaked = exposed & _FORBIDDEN_TOOLS
        assert not leaked, f"extra_tools 引入禁工具 {leaked}"


# ============================================================
# D-4: HITL 通道
# ============================================================


class TestDeepAgentNoHITL:
    """D-4: deepagents 自带 interrupt_on=None, 不启用 HITL。"""

    def test_construction_does_not_pass_interrupt_on(self):
        """build_deep_agent 的源代码里**不应**显式传 interrupt_on=True / Config。"""
        from app.agents.deep_employee import build_deep_agent

        src = inspect.getsource(build_deep_agent)
        # 显式断言: 不应有 "interrupt_on=" 子串(默认 None 是隐式 OK)
        assert "interrupt_on=" not in src, (
            "build_deep_agent 显式传了 interrupt_on, 会启用 deepagents 自带 HITL;"
            "D-4 要求沿用项目 supervisor 的 langgraph.types.interrupt(),"
            "不要让 deepagents 抢在前面触发。"
        )


# ============================================================
# D-3: ActionBus 旁路守卫(AST)
# ============================================================


class TestNoActionBusBypass:
    """D-3: deep_employee.py 不能直接绕过 ActionBus 调 MCP 客户端。"""

    def test_does_not_import_call_mcp_tool_directly(self):
        """deep_employee.py 源代码不应出现 mcp_client.call_mcp_tool 的直接调用。"""
        from app.agents import deep_employee

        src = inspect.getsource(deep_employee)
        # 直接 import call_mcp_tool 是旁路 ActionBus 的红旗
        assert "call_mcp_tool" not in src, (
            "deep_employee.py 直接调用 call_mcp_tool —— 这是绕开 ActionBus 的"
            "副作用入口(见 tests/actions/test_bypass_guard.py)。所有 MCP 工具"
            "必须经 mcp_tools_to_langchain → StructuredTool → ActionBus.invoke。"
        )

    def test_does_not_import_mcp_client_for_direct_invocation(self):
        """不应 import 任何 MCP 客户端旁路函数(只查 AI)");"""
        from app.agents import deep_employee

        src = inspect.getsource(deep_employee)
        # mcp_client 的"传输层旁路"导出全部拒掉 —— ActionBus 是唯一入口
        forbidden_imports = (
            "from app.retrieval.mcp_client import call_mcp",
            "from app.retrieval.mcp_client import list_mcp",
            "from app.retrieval.mcp_client import _render_or_raise",
        )
        for bad in forbidden_imports:
            assert bad not in src, (
                f"deep_employee.py 含旁路 import {bad!r} —— "
                "所有 MCP 调用必须经 mcp_tools_to_langchain → StructuredTool → "
                "ActionBus.invoke。"
            )


# ============================================================
# _run_turn 分流
# ============================================================


class TestRunTurnRouting:
    """_run_turn 应在 task_id 与 MCP 工具**同时存在**时走 deepagents, 否则
    退化到 _answer(与 BaseEmployeeAgent 同款分流)。"""

    def test_routes_to_answer_when_no_task_id(self):
        """无 task_id → 走 _answer, 不构造 deepagents 编译后的图。"""
        from app.agents.deep_employee import DeepAgentEmployee

        emp = DeepAgentEmployee()
        # 模拟 _mcp_tools_for_employee 返回有工具, action_ctx.task_id 空
        with patch(
            "app.agents.employees._mcp_tools_for_employee",
            return_value=[MagicMock(name="fake-tool")],  # 非空
        ):
            answer, degradations = emp._run_turn(
                emp_id="researcher",
                question="test",
                context_text="",
                action_ctx=MagicMock(task_id=""),  # 空 task_id
            )
        assert answer  # _answer 返回非空字符串(可能是降级文案)
        assert degradations == [], "旁路到 _answer 不是降级"

    def test_routes_to_answer_when_no_mcp_tools(self):
        """无 MCP 工具 → 走 _answer, 不构造 deepagents。"""
        from app.agents.deep_employee import DeepAgentEmployee

        emp = DeepAgentEmployee()
        with patch(
            "app.agents.employees._mcp_tools_for_employee",
            return_value=[],  # 空工具
        ):
            answer, degradations = emp._run_turn(
                emp_id="researcher",
                question="test",
                context_text="",
                action_ctx=MagicMock(task_id="task-123"),  # 有 task_id
            )
        assert answer
        assert degradations == [], "旁路到 _answer 不是降级"

    def test_routes_to_deep_agent_when_both_present(self, fake_llm):
        """有 task_id + 有 MCP 工具 → 走 deepagents 路径。"""
        from app.agents.deep_employee import DeepAgentEmployee

        emp = DeepAgentEmployee()
        # 替身 build_deep_agent: 不让它真去构造 langgraph 图(慢)
        captured: dict = {}

        def _fake_build(*, model, mcp_tools, system_prompt, name):
            captured["model"] = model
            captured["mcp_tools"] = list(mcp_tools)
            captured["system_prompt"] = system_prompt
            captured["name"] = name
            # 替身 agent: invoke 返回固定 state
            fake_agent = MagicMock()
            fake_agent.invoke.return_value = {"messages": [_msg("deepagent-final-answer")]}
            return fake_agent

        # 替身 get_llm: 返回 fake_llm 让 build_deep_agent 的真路径也跑得通,
        # 但避开 paths=10 因为 action_ctx 是 MagicMock。
        # 这里直接替身 build_deep_agent 即可, _run_deep_agent 会用替身版本。
        with (
            patch("app.agents.deep_employee.build_deep_agent", side_effect=_fake_build),
            patch(
                "app.agents.employees._mcp_tools_for_employee",
                return_value=[_fake_mcp_tool],
            ),
        ):
            answer, degradations = emp._run_turn(
                emp_id="researcher",
                question="test question",
                context_text="context here",
                action_ctx=MagicMock(task_id="task-456"),
            )

        # 我们没真去跑 deepagents 编译, 所以 captured 应被填上
        assert captured["mcp_tools"]  # MCP 工具被传到
        assert captured["system_prompt"]  # system_prompt 被生成
        assert "researcher" in captured["name"]
        assert answer == "deepagent-final-answer"
        assert degradations == [], "正常路径不该有降级记录"

    def test_run_deep_agent_returns_empty_when_messages_missing(self, fake_llm):
        """deepagents.invoke 返回 messages=[] 时, _run_deep_agent 应返回空串。"""
        from app.agents.deep_employee import DeepAgentEmployee

        emp = DeepAgentEmployee()
        fake_agent = MagicMock()
        fake_agent.invoke.return_value = {"messages": []}
        with patch("app.agents.deep_employee.build_deep_agent", return_value=fake_agent):
            answer, degradations = emp._run_deep_agent(
                emp_id="researcher",
                question="q",
                context_text="ctx",
                tools=[_fake_mcp_tool],
                action_ctx=MagicMock(task_id="task-789"),
            )
        assert answer == "", f"messages=[] 应返回 '', 实际 {answer!r}"
        # ⚠️ 空答案是**答案**层面的问题(安全层另有降级记录), 不是"工具循环
        #   退化" ⇒ 这里不该记 tool_loop 降级(否则同一件事两个来源)。
        assert degradations == []


def _msg(content: str):
    from langchain_core.messages import AIMessage

    return AIMessage(content=content)
