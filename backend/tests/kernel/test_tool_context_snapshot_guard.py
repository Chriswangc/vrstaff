"""
================================================================
守卫: ToolContext 的 **scope 快照**契约
================================================================
背景(桶 A 分诊发现, 切片 1 收尾):
    旧诊断工具的 scope 是**构造期快照** —— 工具执行期间看到的检索范围,
    就是派发那一刻的范围。切片 1 换成单 agent 内核后, `ToolContext`
    变成了**活引用**: 构造之后还能改写 `permitted_doc_ids`。

为什么这条必须是守卫:
    · 活引用的症状是**静默越权** —— 中途有一行代码把检索范围放宽了,
      检索照常返回、界面一切正常, 而"谁在什么时候被授权看哪篇文档"
      这条链在日志里断了。没有测试会红。
    · "目前没人改写"是运气, 不是契约。

本守卫钉住:
    1. 构造期**拷贝**: 调用方之后改自己那份 list, 工具看不见。
    2. scope 字段**不可变**: 序列字段冻结成 tuple, 改写抛 AttributeError。
    3. scope 字段构造后**不可改写**: 改写抛 AttributeError(快照边界)。
    4. `last_search` **仍可写** —— 工具要往它写检索结果,
       `tools` 节点再回填 state; 冻结只覆盖 scope, 不能把这条链冻死。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def _pack():
    from app.packs.models import Pack

    return Pack(
        id="demo_pack",
        name="示例包",
        persona="你是一个演示用的助手。",
    )


def _ctx(**overrides):
    from app.agent.tools.builtin import ToolContext

    base = {
        "pack": _pack(),
        "permitted_doc_ids": ["doc-a"],
        "user_roles": ["viewer"],
        "graph_enabled": False,
        "ask_user_enabled": True,
    }
    base.update(overrides)
    return ToolContext(**base)


# ========== 性质 1: 构造期拷贝（活引用 = 快照失效） ==========


def test_mutating_source_list_does_not_leak_into_context():
    """调用方手里那份 list 之后被改写 ⇒ 工具**看不见**。"""
    source = ["doc-a"]
    ctx = _ctx(permitted_doc_ids=source)

    source.append("doc-b")

    assert tuple(ctx.permitted_doc_ids) == ("doc-a",), (
        f"ctx.permitted_doc_ids 变成了 {ctx.permitted_doc_ids} —— "
        "scope 是活引用：构造之后还能被外部改写，权限链就断了"
    )


def test_user_roles_are_copied_at_construction():
    roles = ["viewer"]
    ctx = _ctx(user_roles=roles)

    roles.append("admin")

    assert tuple(ctx.user_roles) == ("viewer",), (
        f"ctx.user_roles 变成了 {ctx.user_roles} —— 用户身份也是 scope 的一部分"
    )


# ========== 性质 2: 序列字段本身不可变 ==========


def test_scope_sequences_are_immutable():
    ctx = _ctx()

    assert isinstance(ctx.permitted_doc_ids, tuple), (
        f"permitted_doc_ids 是 {type(ctx.permitted_doc_ids).__name__} —— "
        "必须是不可变序列（tuple），否则 ctx.permitted_doc_ids.append(x) 就能加权限"
    )
    assert isinstance(ctx.user_roles, tuple), (
        f"user_roles 是 {type(ctx.user_roles).__name__} —— 必须是不可变序列"
    )


def test_appending_to_scope_sequence_raises():
    ctx = _ctx()

    try:
        ctx.permitted_doc_ids.append("doc-b")  # type: ignore[union-attr]
    except AttributeError:
        return
    raise AssertionError("permitted_doc_ids 还能被 append —— scope 不是快照")


# ========== 性质 3: 构造后不可改写 scope ==========


def test_reassigning_scope_field_after_construction_raises():
    ctx = _ctx()

    try:
        ctx.permitted_doc_ids = ("doc-x",)  # type: ignore[misc]
    except AttributeError:
        return
    raise AssertionError("permitted_doc_ids 构造后还能被改写 —— scope 不是快照")


def test_reassigning_user_roles_after_construction_raises():
    ctx = _ctx()

    try:
        ctx.user_roles = ("admin",)  # type: ignore[misc]
    except AttributeError:
        return
    raise AssertionError("user_roles 构造后还能被改写 —— 身份不是快照")


# ========== 性质 4: last_search 仍可写（工具 → 节点的数据通道） ==========


def test_last_search_stays_writable():
    """冻结只覆盖 scope；`last_search` 是工具写、节点读的通道。"""
    ctx = _ctx()

    ctx.last_search = {"entries": [], "failed_paths": ["bm25"]}

    assert ctx.last_search["failed_paths"] == ["bm25"], (
        "last_search 被冻住了 —— 检索结果就回填不进 state，"
        "降级侧车也会跟着一起失效"
    )


def test_builtin_tools_still_receive_the_frozen_scope():
    """工具闭包拿到的就是那份冻结后的 scope（构造期注入）。"""
    from app.agent.tools.builtin import build_builtin_tools

    ctx = _ctx()
    names = [t.name for t in build_builtin_tools(ctx)]

    assert "knowledge_search" in names, f"工具清单变成了 {names}"
    assert tuple(ctx.permitted_doc_ids) == ("doc-a",)
