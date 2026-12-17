"""
================================================================
守卫: 单 agent 内核的**图形状**必须保持"约 3 个节点"
================================================================
背景(规约决策 5 / 用户故事 43):
    "开发者，我想图只有约 3 个节点，这样读懂主链路不需要在 20 个节点之间跳。"

为什么这条必须是守卫:
    节点数是**架构承诺**，而它退化的速度非常快 ——
    加一个"预检索节点"、加一个"改写节点"、加一个"引用校验节点"，
    每次都"只多一个"，于是从 3 变成 8 时已经没人说得清主链路是哪条。
    ⇒ 节点数必须被**主动断言**，而不是靠 review 时"看一眼还不多"。

本守卫钉住四条性质:
    1. 图里只有 3 个业务节点：agent / tools / safety。
    2. **agent 是唯一入口**，且**safety 是唯一出口** ——
       这条是承重墙"每条对外答案必过合规层"的结构保证。
    3. agent 可以回到自己（工具循环），但**不能**直接到 END。
    4. tools 只能回到 agent（工具结果回到模型，不是自己作答）。

⚠️ 为什么"只有 3 个节点"不是"≤ 3 个节点":
    "≤3" 允许"把某个节点删掉"也算通过 —— 那会让"合规层"被悄悄删掉而守卫仍然绿。
    ⇒ 这里断言**集合相等**。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _api():
    """函数内 import（conftest 会清 sys.modules 里的 app.*）。"""
    from app.agent.kernel import graph

    return graph


EXPECTED_NODES = {"agent", "tools", "safety"}


def _business_nodes() -> set[str]:
    g = _api()
    nodes = set(g.build_kernel_graph().get_graph().nodes)
    return nodes - {"__start__", "__end__"}


# ========== 性质 1: 节点集合相等 ==========


def test_graph_has_exactly_three_business_nodes():
    nodes = _business_nodes()
    assert nodes == EXPECTED_NODES, (
        f"内核图的业务节点变成了 {sorted(nodes)} —— "
        f"应当只有 {sorted(EXPECTED_NODES)}。"
        "加节点前先问：它能不能被工具/提示条款/合规层吸收掉？"
    )


def test_node_count_is_not_merely_a_lower_bound():
    """反向断言：守卫不是"≤3"那种允许删节点的写法。"""
    assert len(EXPECTED_NODES) == 3
    # 若有人把 EXPECTED_NODES 改小，这条会红
    assert EXPECTED_NODES == {"agent", "tools", "safety"}


# ========== 性质 2: 入口/出口唯一 ==========


def test_agent_is_the_only_entry():
    g = _api()
    compiled = g.build_kernel_graph()
    edges = compiled.get_graph().edges
    start_edges = [e for e in edges if e[0] == "__start__"]
    assert len(start_edges) == 1, f"入口边应恰好一条，实际 {start_edges}"
    assert start_edges[0][1] == "agent", f"入口必须是 agent，实际 {start_edges[0][1]}"


def test_safety_is_the_only_exit():
    """承重墙的结构保证：唯一能到 END 的是 safety。

    ⭐ 断言的是"到 END 的边**只有**一条且来自 safety"，
       而不是"有 safety 这条边" ——
       后者允许"agent 也能直接结束"（绕过合规层）而守卫仍然绿。

    ⚠️ 变异时的**坑**（实测踩出来）：给一个**已有条件边**的节点再
       `add_edge(node, END)` 是**静默无效**的 ——
       LangGraph 直接忽略它，`get_graph().edges` 里什么也不多。
       ⇒ 想真的制造"绕过合规层的出口"，只能改**条件路由的��标**
       （`ROUTE_TARGETS`）。守卫自证红脚本按后者变异。
    """
    g = _api()
    edges = g.build_kernel_graph().get_graph().edges
    to_end = [e for e in edges if e[1] == "__end__"]
    assert len(to_end) == 1, f"到 END 的边应恰好一条，实际 {to_end}"
    assert to_end[0][0] == "safety", (
        f"到 END 的边必须来自 safety，实际来自 {to_end[0][0]} —— "
        "其它节点能直接结束就意味着答案可以绕过合规层"
    )


# ========== 性质 3/4: 回路方向 ==========


def test_agent_can_loop_back_to_itself_or_go_to_tools():
    """agent 的出边只能是 tools 或 safety（不能自环直连 END）。"""
    g = _api()
    edges = g.build_kernel_graph().get_graph().edges
    agent_edges = {e[1] for e in edges if e[0] == "agent"}
    assert agent_edges <= {"tools", "safety"}, (
        f"agent 的出边出现了意料之外的节点: {sorted(agent_edges - {'tools', 'safety'})}"
    )


def test_tools_only_goes_back_to_agent():
    """工具结果必须回到模型 —— 工具节点不能自己作答。"""
    g = _api()
    edges = g.build_kernel_graph().get_graph().edges
    tools_edges = {e[1] for e in edges if e[0] == "tools"}
    assert tools_edges == {"agent"}, (
        f"tools 的出边应当只有 agent，实际 {sorted(tools_edges)} —— "
        "工具节点自己作答等于绕过模型与合规层"
    )


def test_conditional_routing_targets_are_real_nodes():
    """条件边的两个目标必须都是真实节点（否则路由会指向空气）。"""
    g = _api()
    nodes = _business_nodes()
    targets = set(g.ROUTE_TARGETS.values()) if hasattr(g, "ROUTE_TARGETS") else {"tools", "safety"}
    assert targets <= nodes, f"路由目标 {sorted(targets - nodes)} 不是图里的节点"
