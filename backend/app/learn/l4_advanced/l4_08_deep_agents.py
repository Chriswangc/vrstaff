"""
================================================================
模块名: l4_08_deep_agents.py
作用: L4.08 Deep Agents — LangChain 出品的 opinionated agent harness
级别: L4 高阶生产
对应 SPEC: Deep Agents 接入 / sub-agent 委派 / filesystem / skills / memory
对应测试: tests/learn_l4/test_l4_08_deep_agents.py

设计思路:
  1. 什么是 Deep Agents?
     → LangChain 团队出品的"装好电池的"智能体 harness: 在 langgraph + langchain.
       create_agent 之上, 默认捆绑 sub-agent 委派(task 工具)/ filesystem 操作(
       ls/read_file/write_file/edit_file/grep/glob)/ 沙箱 shell(execute, 需要
       SandboxBackendProtocol backend)/ Skills(从文件按需加载的"操作手册")/
       HITL(interrupt_on)/ 跨会话 memory。
     → 主要 API 是 create_deep_agent(...) 返回一个 CompiledStateGraph,
       与 langgraph-prebuilt 的 create_react_agent 关系: 后者是裸 ReAct 循环,
       前者是"想清楚长程任务该用什么样子再给出一段全部"。
     → 0.7.x 仍在 Beta(4), API 漂移概率不低(参数 internal/add 字段上,
       filesystem 与 task 工具的可见性受版本策略影响)。本模块把"装好电池"
       的部分剥掉, 只演示骨架。

  2. ⭐ 为什么 L 层 demo 也要**关掉** filesystem 与 shell?
     → 与生产策略保持一致: VRstaff 的所有副作用必须经 ActionBus, 不允许
       deepagent 自带的 write_file / execute 出现在 demo 里 —— 否则 demo 就
       在演示一个被生产禁止的姿势, 学习者抄走本会得出"绕开 ActionBus 也
       行"的错误结论。
     → 关掉方法:
        a) middleware=[FilesystemMiddleware(tools=['read_file'])] — 显式覆盖
           默认 middleware, 只放行 read_file(StateBackend 内存读, 无副作用);
        b) 不传任何 SandboxBackendProtocol 后端(默认 StateBackend 不实现
           该协议) → execute 工具**不会**被注册, 即便源码里的声明照单全收;
        c) interrupt_on=None(默认值) → deepagents 的内置 HITL 通道关闭,
           沿用项目 supervisor 的 langgraph.types.interrupt() 单一 HITL。

  3. ⭐ 为什么 task 工具保留而不强制 subagents=[]=空?
     → 0.7.x 的 create_deep_agent 总是插入一个 general-purpose 子 agent
       (除非走 deepagents 的 Profile API), subagents=[] 不能阻止默认值, 而
       该子 agent 继承我们的 middleware=[FilesystemMiddleware(tools=
       ['read_file'])] —— 所以**它**也只有 read_file + task, 没有 execute
       / write_file / delete。可接受的妥协: general-purpose subagent 的
       工具集与父 agent **逐字节一致**, 不会突然冒出更强的能力。

  4. 测试原则:
     → 测试只测 public seam (build_demo_agent), 不去 LLM 内部断言;
     → 测试用 FakeListChatModel 替代真实 LLM — 既零网络又零 key;
     → 不依赖 deepagents 的 tools/ 列表中具体含哪些工具名(版本漂移) ——
       只断言"不暴露 write_file / execute / edit_file / delete"(白名单)。

LangChain/LangGraph 抽象映射:
  - deepagents.create_deep_agent 是 langgraph.StateGraph 的工厂;
  - FilesystemMiddleware 是 langchain.agents.middleware.AgentMiddleware 子类;
  - 返回的 CompiledStateGraph 与项目 supervisor 的图同等形状, 可直接挂
    进同一个 checkpointer 或 supervisor 的 bind_tools 路径。

运行方式:
  python -m app.learn.l4_advanced.l4_08_deep_agents
================================================================
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

# 导入即存在此处, 不在测试里跑 __init__ —— 这是 deepagents 的 Seam 1。
from deepagents import create_deep_agent
from deepagents.middleware.filesystem import FilesystemMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.tools.base import BaseTool

#: L4 demo 暴露给模型的工具白名单 —— 仅 read_file, 其余文件系统能力工具被
#: 主动隐藏。这是与生产 D-1/D-2 不变量对齐的硬约束。
_FS_ALLOWED_TOOLS: tuple[str, ...] = ("read_file",)

#: deepagents 默认会注入的工具中, 我们**不希望**出现在模型视野里的集合
#: (用于白盒测试断言; 版本升级时若这个集合仍存在 → 配置正确)。
#: shadow-ban图谱: 0.7.23 默认 tools_by_name = {ls, read_file, write_file,
#: edit_file, delete, glob, grep, execute, task}。
_FORBIDDEN_DEFAULT_TOOLS: frozenset[str] = frozenset(
    {"write_file", "edit_file", "delete", "execute", "ls", "glob", "grep"}
)


def _safe_model(model: BaseChatModel | str | None) -> BaseChatModel | str:
    """模型归一: None → 默认占位字符串(让 demo 离线可构造)。

    生产代码(DeepAgentEmployee)会传真 get_llm(), 这里只确保 demo 不在
    缺 LLM 配置时炸 init_chat_model, 让学习者能 import + 看到 graph 形状。
    """
    if model is None:
        return "openai:gpt-4o-mini"  # 仅占位; 真调用由调用方负责
    return model


def build_demo_agent(
    model: BaseChatModel | str | None = None,
    *,
    extra_tools: Sequence[BaseTool | Any] = (),
    system_prompt: str | None = None,
) -> Any:
    """L4.08 Seam 公开 API — 构造一个 deepagents 编译后的图。

    Args:
        model: 任何 langchain BaseChatModel 或 provider:model 字符串。
               None 时使用占位(学习者可构造图, 但 invoke 需要真模型)。
        extra_tools: 额外的 LangChain @tool 装饰工具, 与 build 出来的 fs
                 工具**叠加**(deepagents 设计: extra_tools 永不移除内置)。
        system_prompt: 系统提示词, 缺省时走 L4 demo 自带的固定串。

    Returns:
        langgraph.graph.state.CompiledStateGraph, 与项目 supervisor 同形。

    Invariants:
        - 中间件被显式替换为 [FilesystemMiddleware(tools=['read_file'])],
          不暴露 write_file / edit_file / delete / execute(默认 backend 是
          StateBackend, 不实现 SandboxBackendProtocol, execute 永不注册)。
        - interrupt_on=None(默认), 不引入 deepagents 的内置 HITL。
        - subagents 不传(空 tuple), general-purpose 子 agent 由 deepagents
          默认插入但受同等 middleware 限制, 不会突然冒出更强能力。
    """
    # ⭐ 关键不变量: middleware= 显式覆盖默认, 只放行 read_file。
    #   不能传 tools=[] —— FilesystemMiddleware.__init__ 校验 read_file
    #   必须出现在白名单里, 否则 ValueError("read_file must be included...")。
    fs_middleware = FilesystemMiddleware(tools=list(_FS_ALLOWED_TOOLS))

    return create_deep_agent(
        model=_safe_model(model),
        tools=list(extra_tools),
        system_prompt=system_prompt or "你是一个 L4 教学演示 agent, 只能用 read_file。",
        middleware=[fs_middleware],
        name="l4_08_demo_agent",
    )


def list_exposed_tools(compiled_graph: Any) -> list[str]:
    """从已编译的 deepagents 图中提取模型可见的工具名。

    深 agents 的 ToolNode 是图里的 'tools' 节点; 通过 graph.get_graph()
    拿到节点后, 取 .data.tools_by_name 的键集合。

    Args:
        compiled_graph: create_deep_agent 的返回值。

    Returns:
        模型可调用的工具名列表(去重, 顺序按 deepagents 内部存储)。
    """
    graph = compiled_graph.get_graph()
    tools_node = graph.nodes.get("tools")
    if tools_node is None:
        return []
    inner = getattr(tools_node, "data", tools_node)
    by_name = getattr(inner, "tools_by_name", None) or {}
    return list(by_name.keys())


def run_demo(model: BaseChatModel, question: str = "ping") -> str:
    """端到端跑一遍: 构造图 → invoke → 返回最后一条 AI 文本。

    Args:
        model: 必须是真模型(FakeListChatModel 即可); None 会被 build_demo_agent
               替换为占位字符串, 但真调用需要 key。
        question: 用户问题。

    Returns:
        最后一条 AI 消息的 content 字符串。
    """
    agent = build_demo_agent(model=model)
    result = agent.invoke({"messages": [HumanMessage(content=question)]})
    # deepagents 的 state["messages"] 是 add_messages reducer, 返回最后一帧
    msgs = result.get("messages") or []
    if not msgs:
        return ""
    last = msgs[-1]
    return str(getattr(last, "content", "") or "").strip()


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":  # pragma: no cover - 手工演示
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    print("=" * 60)
    print("L4.08 Deep Agents 演示")
    print("=" * 60)

    fake_llm = FakeListChatModel(responses=["pong"])
    agent = build_demo_agent(model=fake_llm)
    exposed = list_exposed_tools(agent)
    print(f"\n[1] 模型可见工具 ({len(exposed)}):")
    for name in exposed:
        print(f"    - {name}")

    forbidden_seen = [t for t in exposed if t in _FORBIDDEN_DEFAULT_TOOLS]
    if forbidden_seen:
        print(f"\n[!!] 不变量被破坏: 模型看到了 {forbidden_seen}")
    else:
        print("\n[1] OK: write_file/edit_file/delete/execute/ls/glob/grep 均未暴露")

    print("\n[2] 端到端 invoke (FakeListChatModel):")
    answer = run_demo(fake_llm, question="ping")
    print(f"    answer = {answer!r}")
