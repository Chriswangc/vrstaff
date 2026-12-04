"""
================================================================
模块名: tests/learn_l4/test_l4_08_deep_agents.py
作用: L4.08 Deep Agents 测试 — 只测 public seam (build_demo_agent +
      list_exposed_tools + run_demo), 不进 deepagents 内部
级别: L4 单元测试
对应 SPEC: TDD 测试规范 — L4.08 seam

设计思路:
  1. 不假装有真 LLM:
     - build_demo_agent 真的调 create_deep_agent —— 这是我们要测的;
     - list_exposed_tools 真的从 tools_node 取 —— 也是我们要测的;
     - run_demo 是 build+invoke 的薄壳, 用 mock 替身 create_deep_agent
       测其"取最后一条 AIMessage.content"的提取语义;
  2. 工具白名单断言是版本无关的(version_agnostic):
     - 不写死期望的工具数(版本升级加工具就红);
     - 只断言"危险工具不在模型视野" — write_file/execute/edit_file/
       delete/ls/glob/grep 永远不该出现在 build_demo_agent 的输出里;
  3. 失败信息要把模型可见的工具全部列出, 方便回归时一眼定位;
  4. **不**依赖 deepagents 的 state schema 具体形状 —— 只看 messages
     列表最后一条 + tools_by_name 键集合, 这是 deepagents 公开契约。
================================================================
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool

#: L4.08 demo 永远不该出现在模型视野的工具(白盒生产不变量 D-1/D-2)。
#: 集合小 + 名字精确, 版本升级若新增工具不在此集 → 不破坏测试;
#: 若该集合的任何一个出现 → 测试红 + 报出全套可见工具, 一眼定位。
_FORBIDDEN = {
    "write_file",
    "edit_file",
    "delete",
    "execute",
    "ls",
    "glob",
    "grep",
}


@tool
def double_value(x: int) -> int:
    """Return x multiplied by 2. Demo extra tool."""
    return x * 2


class _ToolBindingFakeChatModel(BaseChatModel):
    """最小可用的 fake chat model —— 支持 bind_tools (deepagents 的硬要求)。

    必须继承 BaseChatModel: deepagents.resolve_model 用 isinstance 判定,
    非 BaseChatModel 实例会被当作 model 字符串拿去 init_chat_model, 然后
    在 apply_provider_profile 里 .partition(':') 报 AttributeError。
    FakeListChatModel 不实现 bind_tools → deepagents 在第一次 LLM 调用前
    NotImplementedError。本类只实现 bind_tools 透传 + invoke 返回固定
    AIMessage, 足够测试 build_demo_agent 的真实构造路径。
    """

    # Pydantic 字段: BaseChatModel 要求 model_config + 一个空字段占位
    model_config = {"arbitrary_types_allowed": True}

    content: str = "pong"

    @property
    def _llm_type(self) -> str:  # noqa: D401 - BaseChatModel 抽象方法
        return "fake-binding"

    def bind_tools(self, tools, **kwargs):  # noqa: D401 - 测试桩
        """透传, 返回自身 —— deepagents 只在乎返回的对象能 invoke。"""
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: D401
        from langchain_core.outputs import ChatGeneration, ChatResult

        msg = AIMessage(content=self.content)
        return ChatResult(generations=[ChatGeneration(message=msg)])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):  # noqa: D401
        return self._generate(messages, stop, run_manager, **kwargs)


class TestBuildDemoAgent:
    """Seam 1: build_demo_agent(model=...) -> CompiledStateGraph."""

    def test_returns_non_none(self):
        """build_demo_agent 应返回一个 langgraph 编译后的图对象。"""
        from app.learn.l4_advanced.l4_08_deep_agents import build_demo_agent

        agent = build_demo_agent(model=_ToolBindingFakeChatModel())
        assert agent is not None
        # deepagents 返回 CompiledStateGraph, 必须有 get_graph
        assert hasattr(agent, "get_graph") and callable(agent.get_graph)

    def test_forbidden_filesystem_tools_not_exposed(self):
        """D-1/D-2 守卫: write_file/execute/edit_file/delete/ls/glob/grep 不该出现。"""
        from app.learn.l4_advanced.l4_08_deep_agents import (
            build_demo_agent,
            list_exposed_tools,
        )

        agent = build_demo_agent(model=_ToolBindingFakeChatModel())
        exposed = set(list_exposed_tools(agent))
        leaked = exposed & _FORBIDDEN
        assert not leaked, (
            f"L4.08 demo 暴露了被禁工具 {leaked}; "
            f"完整可见工具: {sorted(exposed)}. "
            "D-1(关闭 fs)与 D-2(无 shell)被破坏。"
        )

    def test_extra_tools_are_additive(self):
        """extra_tools 不应被 FilesystemMiddleware 覆盖, 而应**叠加**。"""
        from app.learn.l4_advanced.l4_08_deep_agents import (
            build_demo_agent,
            list_exposed_tools,
        )

        agent = build_demo_agent(model=_ToolBindingFakeChatModel(), extra_tools=[double_value])
        exposed = set(list_exposed_tools(agent))
        assert "double_value" in exposed, f"extra_tools 没被注册; 可见工具: {sorted(exposed)}"
        # 同时也不应该泄露禁止的工具
        leaked = exposed & _FORBIDDEN
        assert not leaked, f"extra_tools 同时引入了禁工具 {leaked}"

    def test_no_interrupt_on_by_default(self):
        """D-4 守卫: 构造时不传 interrupt_on 不会抛; 这是默认值的间接验证。"""
        from app.learn.l4_advanced.l4_08_deep_agents import build_demo_agent

        agent = build_demo_agent(model=_ToolBindingFakeChatModel())
        # 仅断言"构造成功 + 返回可调用图"; 节点图形状由 deepagents 决定,
        # 版本敏感, 不在这里断言。
        assert agent is not None


class TestListExposedTools:
    """Seam 2: list_exposed_tools(compiled_graph) -> list[str]"""

    def test_returns_list(self):
        from app.learn.l4_advanced.l4_08_deep_agents import (
            build_demo_agent,
            list_exposed_tools,
        )

        agent = build_demo_agent(model=_ToolBindingFakeChatModel())
        tools = list_exposed_tools(agent)
        assert isinstance(tools, list)
        # 至少包含 read_file (FilesystemMiddleware 硬要求)
        assert "read_file" in tools, (
            f"read_file 是 FilesystemMiddleware 必需工具; 实际可见: {tools}"
        )


class TestRunDemo:
    """Seam 3: run_demo(model, question) -> str

    这里**不**真去 invoke deepagents —— 我们在 build_demo_agent 上测真实
    构造路径, 在 run_demo 上测提取语义(取最后一条 AIMessage.content)。
    """

    def test_extracts_last_ai_message_content(self):
        """run_demo 应取 messages 列表最后一条的 .content。"""
        from app.learn.l4_advanced.l4_08_deep_agents import run_demo

        fake_agent = MagicMock()
        fake_agent.invoke.return_value = {
            "messages": [
                AIMessage(content="hello"),
                AIMessage(content="world"),
                AIMessage(content="final answer"),
            ]
        }
        with patch(
            "app.learn.l4_advanced.l4_08_deep_agents.create_deep_agent",
            return_value=fake_agent,
        ):
            answer = run_demo(_ToolBindingFakeChatModel(), question="ping")

        assert answer == "final answer", f"run_demo 应取最后一条 AIMessage.content, 实际 {answer!r}"

    def test_returns_empty_string_when_no_messages(self):
        """messages=[] 时 run_demo 应降级为空串, 不抛 AttributeError。"""
        from app.learn.l4_advanced.l4_08_deep_agents import run_demo

        fake_agent = MagicMock()
        fake_agent.invoke.return_value = {"messages": []}
        with patch(
            "app.learn.l4_advanced.l4_08_deep_agents.create_deep_agent",
            return_value=fake_agent,
        ):
            answer = run_demo(_ToolBindingFakeChatModel(), question="ping")

        assert answer == "", f"messages=[] 时应返回 '', 实际 {answer!r}"

    def test_returns_empty_string_when_ai_message_has_empty_content(self):
        """AIMessage.content='' 时 run_demo 应返回空串。"""
        from app.learn.l4_advanced.l4_08_deep_agents import run_demo

        fake_agent = MagicMock()
        fake_agent.invoke.return_value = {"messages": [AIMessage(content="")]}
        with patch(
            "app.learn.l4_advanced.l4_08_deep_agents.create_deep_agent",
            return_value=fake_agent,
        ):
            answer = run_demo(_ToolBindingFakeChatModel(), question="ping")

        assert answer == "", f"AIMessage(content='') 应返回 '', 实际 {answer!r}"
