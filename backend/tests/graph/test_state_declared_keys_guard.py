"""
================================================================
模块名: test_state_declared_keys_guard.py
作用: 节点返回的 state 键必须在 AgentState 里声明 —— 否则被 LangGraph 静默丢弃
级别: L0 单元测试
对应 SPEC: AGENTS.md 约定 #11「图节点返回值必须声明在 AgentState schema」
================================================================

缺陷（2026-10-21 审计发现，已复核到源码行）:

    agents/employees.py 的 HandoffAgent 返回 `handoff_rejected_reason`,
    而 AgentState 里**没有**这个字段 → LangGraph 按"只应用已声明 channel"
    的规则**静默丢弃**它(约定 #11 的形态, 本项目已踩 3 次)。

    为什么 SSE 看起来正常: chat.py 是从**节点返回值**里读它的, 不是从 state
    读的 → 用户看得到一句话, 但 state/checkpoint 里没有 → 恢复轮、审计、
    下游节点都读不到"为什么没转交"。

⭐ 本守卫的作用范围刻意限定在**员工/转交这一族**节点:
    更广的"全 app 返回键 ⊆ schema"扫描是另一条(批次 7-C), 那里要处理
    intent/entity/safety/fusion 这些**本来就不该写 state** 的节点,
    口径不同(它们 output_key 为空, 返回的是业务结果而不是 state 键)。
    先把"确实在写 state 的那一族"守住, 比一上来做全覆盖更不容易假红。
"""

import ast
import inspect

import pytest


def _agent_state_annotations() -> set[str]:
    from app.graph.state import AgentState

    return set(AgentState.__annotations__)


def test_handoff_rejected_reason_is_declared():
    """回归点: 转交被拒原因必须在 schema 里声明。"""
    assert "handoff_rejected_reason" in _agent_state_annotations(), (
        "handoff_rejected_reason 未在 AgentState 声明 → 节点返回它时会被静默丢弃"
    )


def test_initial_state_resets_handoff_rejected_reason():
    """每轮必须清空: state 更新是按键覆盖的, 不回传 = 保留上一轮的值。

    不清空的话, 上一轮"转交被拒"的原因会漏到下一轮, 界面显示一个不存在的拒绝。
    """
    from app.graph.state import create_initial_state

    state = create_initial_state(user_message="你好")
    assert state.get("handoff_rejected_reason") == "", (
        "初始 state 没清空转交被拒原因 → 上一轮的值会漏到这一轮"
    )


def _returned_dict_keys(path) -> set[str]:
    """扫一个源码文件里所有 `return { ... }` 字面量的键。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    keys: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Return) or not isinstance(node.value, ast.Dict):
            continue
        for key in node.value.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                keys.add(key.value)
    return keys


@pytest.mark.parametrize(
    "module_path",
    [
        "app/agents/employees.py",
        "app/graph/supervisor.py",
    ],
)
def test_returned_keys_are_declared_in_agent_state(module_path, tmp_path):
    """⭐ 通用形态: 这些文件里 `return {...}` 的键都必须在 AgentState 声明。

    ⚠️ 口径说明: 这两个文件里的返回 dict **全部**是 state 键
      (员工节点与 supervisor 图节点返回的都是 state 更新), 不含
      "业务结果"混在里面的情况 —— 所以可以整份扫。
      若将来某个文件混入了非 state 的返回 dict, 需要给该文件加白名单,
      **不要**把这条守卫放宽成"扫不出来就算了"。
    """
    from pathlib import Path

    import app

    path = Path(app.__file__).parent.parent / module_path
    assert path.exists(), f"找不到源文件: {path}"

    declared = _agent_state_annotations()
    returned = _returned_dict_keys(path)
    undeclared = sorted(returned - declared)

    assert not undeclared, (
        f"{module_path} 返回了未在 AgentState 声明的键 {undeclared} —— "
        "这些键会被 LangGraph 静默丢弃(约定 #11)"
    )


def test_agent_state_declares_the_whole_employee_family():
    """员工/转交这一族用到的键必须齐全。"""
    declared = _agent_state_annotations()
    for key in (
        "task_id",
        "current_employee",
        "requested_employee",
        "handoff_hops",
        "handoff_rejected_reason",
        "status",
        "retrieval_results",
        "agent_outputs",
    ):
        assert key in declared, f"AgentState 缺字段: {key}"


def test_state_module_docstring_mentions_the_silent_drop_rule():
    """ⓘ 说明性守卫: 防止有人把"必须声明"这条注释删掉。

    这条守的是**知识留在代码里**, 不守行为 —— 但正因为是行为守卫,
    下一个人改 schema 时不会知道为什么某个字段"看起来没用"也能删。
    """
    from app.graph import state as state_mod

    src = inspect.getsource(state_mod)
    assert "静默丢弃" in src, "state.py 里关于'未声明的键会被静默丢弃'的说明不见了"
