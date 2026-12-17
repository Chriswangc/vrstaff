"""
================================================================
守卫: 内置工具的**契约**（名字 / 安全参数不可填 / 按需绑定 / 描述规范）
================================================================
背景(规约决策 24/29, ADR-0001/ADR-0002, 用户故事 46):
    内核内置工具全部**领域无关**；检索范围在构造期闭包注入，
    模型看不到也填不了；工具描述写清四件事。

为什么这条必须是守卫:
    ① 「安全参数进了 args_schema」的症状是**静默越权** ——
       模型只要填了 `permitted_doc_ids=[]` 之外的值就会绕过权限过滤，
       而检索照常返回结果、界面一切正常。
    ② 「工具绑定漏了」的症状是**模型看不到该能力**：
       于是它改用别的工具硬答，或编造。
    ③ 「描述含糊」的症状是模型乱调工具 —— 没有报错，只是答得越来越差。

本守卫钉住:
    1. 内置工具的名字**精确相等**（不多不少）—— 五个恒有/按需工具；
       第 6 个 `dispatch_to_agent` 只有**主管且声明了 can_dispatch** 才绑
       （「精确清单」那条用的是没有可委派代理的包）。
    2. args_schema 里**没有**任何安全参数（检索范围/用户/团队/权限）。
    3. `graph_query` 只在包声明了图谱时绑定；`ask_user` 可被关掉；
       `dispatch_to_agent` 专家实例不可见（深度上限 1）。
    4. 每个工具的描述都写清了「何时用 / 返回什么 / 出错怎么办」。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

#: 内置工具的**精确**清单（无子智能体可委派时绑定这五个）。
EXPECTED_TOOLS = [
    "knowledge_search",
    "document_read",
    "graph_query",
    "ask_user",
    "transfer_to_human",
]

#: 安全参数名（**绝不允许**出现在 args_schema 里）。
FORBIDDEN_PARAMS = [
    "permitted_doc_ids",
    "permitted_set",
    "user_id",
    "user_roles",
    "team_id",
    "scope",
    "pack_id",
    "permissions",
    "delegation_depth",
]


def _api():
    from app.agent.tools import builtin

    return builtin


def _pack(**overrides):
    """造一个最小包（纯数据，不读盘）。"""
    from app.packs.models import Pack

    base = {
        "id": "demo_pack",
        "name": "示例包",
        "persona": "你是一个演示用的助手。",
    }
    base.update(overrides)
    return Pack(**base)


def _multi_agent_pack():
    """带主管 + 专家名册的最小包（用于委派工具绑定守卫）。"""
    from app.packs.models import AgentSpec, Pack

    return Pack(
        id="demo_multi",
        name="示例多智能体包",
        persona="你是主管。",
        agents=(
            AgentSpec(
                id="lead",
                name="主管",
                role="supervisor",
                can_dispatch=("expert_a",),
            ),
            AgentSpec(id="expert_a", name="专家甲", role="specialist"),
        ),
    )


def _ctx(**overrides):
    from app.agent.tools.builtin import ToolContext

    base = {
        "pack": _pack(),
        "permitted_doc_ids": ["doc-a"],
        "graph_enabled": False,
        "ask_user_enabled": True,
    }
    base.update(overrides)
    return ToolContext(**base)


# ========== 性质 1: 工具清单精确相等 ==========


def test_builtin_tool_names_are_exact():
    tools = _api()
    ctx = _ctx(graph_enabled=True)
    names = [t.name for t in tools.build_builtin_tools(ctx)]
    assert names == EXPECTED_TOOLS, (
        f"内置工具清单变成了 {names}，应为 {EXPECTED_TOOLS}。"
        "加工具前先问：它是领域无关的吗？能不能被提示条款替代？"
    )


def test_dispatch_tool_not_bound_without_supervisor():
    """⭐ 包里没有可委派的主管 ⇒ 不绑 `dispatch_to_agent`。"""
    tools = _api()
    names = [t.name for t in tools.build_builtin_tools(_ctx())]
    assert "dispatch_to_agent" not in names


def test_dispatch_tool_bound_for_supervisor_with_can_dispatch():
    """⭐ 主管且声明了 can_dispatch ⇒ 必须绑 `dispatch_to_agent`（多智能体能力）。"""
    tools = _api()
    pack = _multi_agent_pack()
    ctx = _ctx(pack=pack, agent_id="lead", delegation_depth=0)
    names = [t.name for t in tools.build_builtin_tools(ctx)]
    assert "dispatch_to_agent" in names


def test_dispatch_tool_not_bound_for_specialist():
    """⭐ 专家子智能体**看不到** `dispatch_to_agent`（委派深度上限 1）。"""
    tools = _api()
    pack = _multi_agent_pack()
    ctx = _ctx(pack=pack, agent_id="expert_a", delegation_depth=0)
    names = [t.name for t in tools.build_builtin_tools(ctx)]
    assert "dispatch_to_agent" not in names


# ========== 性质 2: 安全参数不可填 ==========


def test_no_tool_exposes_security_parameters():
    tools = _api()
    for t in tools.build_builtin_tools(_ctx()):
        schema = t.args_schema.model_json_schema()
        props = set(schema.get("properties") or {})
        bad = props & set(FORBIDDEN_PARAMS)
        assert not bad, (
            f"工具 {t.name} 的参数里出现了安全参数 {sorted(bad)} —— "
            "模型能填就等于能改（ADR-0002：安全性来自结构，不来自纪律）"
        )


def test_knowledge_search_only_exposes_query():
    tools = _api()
    by_name = {t.name: t for t in tools.build_builtin_tools(_ctx())}
    props = set(by_name["knowledge_search"].args_schema.model_json_schema()["properties"])
    assert props == {"query"}, f"knowledge_search 的参数应是 {{query}}，实际 {sorted(props)}"


# ========== 性质 3: 按需绑定 ==========


def test_graph_query_only_bound_when_pack_declares_graph():
    tools = _api()
    without = [t.name for t in tools.build_builtin_tools(_ctx(graph_enabled=False))]
    with_graph = [t.name for t in tools.build_builtin_tools(_ctx(graph_enabled=True))]
    assert "graph_query" not in without, "包没声明图谱时不该绑 graph_query"
    assert "graph_query" in with_graph, "包声明了图谱时必须绑 graph_query"


def test_ask_user_can_be_disabled_for_unattended_runs():
    """无人值守任务不绑 `ask_user`（规约决策 37）。"""
    tools = _api()
    names = [t.name for t in tools.build_builtin_tools(_ctx(ask_user_enabled=False))]
    assert "ask_user" not in names


# ========== 性质 4: 描述规范 ==========


def test_every_tool_description_states_the_return_format():
    """描述必须写清「返回什么」（四要素之一）。"""
    tools = _api()
    for t in tools.build_builtin_tools(_ctx()):
        desc = t.description or ""
        assert "返回什么" in desc, f"工具 {t.name} 的描述没写「返回什么」"


def test_every_tool_description_states_when_to_use():
    tools = _api()
    for t in tools.build_builtin_tools(_ctx()):
        desc = t.description or ""
        assert "何时用" in desc, f"工具 {t.name} 的描述没写「何时用」"


def test_every_tool_description_states_error_handling():
    tools = _api()
    for t in tools.build_builtin_tools(_ctx()):
        desc = t.description or ""
        assert "出错怎么办" in desc, f"工具 {t.name} 的描述没写「出错怎么办」"
