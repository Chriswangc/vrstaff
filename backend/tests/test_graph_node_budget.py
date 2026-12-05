"""
================================================================
守卫: 图节点数预算 —— 内核图不得超过 3 个真实节点
================================================================
目标（规约决策 5 / ADR-0005）：图只剩约 3 个节点
（agent 工具循环 / 工具 / 合规层）。

为什么这条是"标尺"而不是"检查":
--------------------------------
Anthropic 的方法论是「从最简单的开始，只在确有必要处加复杂度」。
而这个项目的复杂度是**自我繁殖**的：每加一层编排，就要再养一层守卫、
一份口径、一个回环判据。节点数是最直接的那把尺 —— 它一旦涨上去，
没人说得清是"必要"还是"顺手加的"。

⭐ 口径与既有守卫一致（`tests/test_docs_interview_numbers_guard.py`）：
    运行时编译出来的图，排除 LangGraph 自动加的 `__start__` / `__end__`。
    ⚠️ 不用 AST 数 `add_node` 调用点 —— 业务节点在循环里注册，
    那样只能数到 4 个调用点，会低估到毫无意义。

切片 0 状态：**红**（现状 20 个业务节点）。
    标记 xfail(strict=True) 而不是"裸红"：
    裸红会让整个测试套件常红，CI 就失去了信号意义；
    strict=True 保证切片 1 落地后它**转绿即失败** ——
    逼着人摘掉标记，而不是让"预期失败"悄悄变成"永远绿"。
================================================================
"""

from __future__ import annotations

import pytest

#: 内核图的节点预算（规约决策 5：agent / tools / safety）
MAX_BUSINESS_NODES = 3

#: LangGraph 自动加的虚拟端点，不算业务节点
VIRTUAL_NODES = frozenset({"__start__", "__end__"})


def _business_nodes() -> list[str]:
    """运行时编译出来的图里的业务节点。"""
    from app.graph.router import build_graph

    nodes = build_graph().get_graph().nodes
    return sorted(name for name in nodes if name not in VIRTUAL_NODES)


def test_budget_matches_the_spec() -> None:
    """预算常量必须与规约一致 —— 否则这把尺的刻度自己会漂。"""
    assert MAX_BUSINESS_NODES == 3, (
        f"节点预算写成 {MAX_BUSINESS_NODES}，规约决策 5 说的是 3 —— "
        "改预算要走规约改写，不能在守卫里偷偷改"
    )


@pytest.mark.xfail(
    strict=True,
    reason="切片 1：单 agent 内核落地后转绿（现状 20 个业务节点）",
)
def test_graph_has_at_most_three_business_nodes() -> None:
    """图不得超过 3 个业务节点。"""
    nodes = _business_nodes()
    assert len(nodes) <= MAX_BUSINESS_NODES, (
        f"图里有 {len(nodes)} 个业务节点（预算 {MAX_BUSINESS_NODES}）：{nodes} —— "
        "多 agent 编排是本轮重构要消灭的东西；"
        "确有必要加节点时，先在规约里写清楚它替掉了什么"
    )
