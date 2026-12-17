"""
================================================================
守卫: 内核**节点清单只能有一份**，且不一致必须在**建图期**就炸
================================================================

来源（迁移）:
    旧守卫 `tests/test_node_registry_guard.py`（切片 1 随旧编排删除）。
    旧文件守的是"业务节点注册表四方一致"（注册表 ⇄ profile 声明 ⇄
    loader 白名单 ⇄ 建出来的图）。新内核**没有**业务节点注册表这层 ——
    节点只有 3 个，且名字是常量。

⭐ 但旧文件真正值钱的不变量**没有**随功能消失，转写成三条:
    ① **节点清单只有一份**（防第二份清单）
       旧版: 业务节点名不得在 `add_node` 里被写死、不得在代码里以字面量
             出现（节点名只能从注册表取）。
       新版: 节点名只有 `app/agent/kernel/graph.py` 里的 `NODE_AGENT` /
             `NODE_TOOLS` / `NODE_SAFETY` 三个常量；`add_node` 必须引用
             常量；别的文件里不得再出现这三个名字的字面量。
       ⇒ 旧版"多份清单漂移"的后果（派单到不存在的节点 / 新节点没进图）
          在新架构下变成"第 4 个节点悄悄长出来 / 路由指向空气"。

    ② **声明 ⇔ 事实一致**（旧版的"四方一致"）
       新版: 常量集合 == 运行期图里的节点集合（不是"没有多出来"，
             是**集合相等**，双向）。

    ③ **不一致必须在建图期就炸**（旧版的"启动期自检能红"）
       旧版有 `_assert_registry_consistent()`，新内核没有自检函数 ——
       但**编译器本身**就是自检：条件边指向不存在的节点时，
       `build_kernel_graph()` 直接抛 ValueError。
       ⇒ 这条把"编译期就会炸"钉成事实，而不是"我们打算让它炸"。

⚠️ 旧文件里"红线收敛"（每个业务节点都必须通到 safety）**不重复**：
    新内核由 `tests/kernel/test_kernel_graph_shape.py::test_safety_is_the_only_exit`
    守（断言到 END 的边**只有一条**且来自 safety）。
================================================================
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_KERNEL_DIR = BACKEND_ROOT / "app" / "kernel"


def _api():
    """函数内 import（conftest 每个测试前后会清掉 sys.modules 里的 app.*）。"""
    from app.agent.kernel import graph

    return graph


def _docstring_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            isinstance(body, list)
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            ids.add(id(body[0].value))
    return ids


def _constant_definitions(module_path: Path) -> dict[str, int]:
    """模块里 `NODE_*` 常量 → 行号。"""
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    out: dict[str, int] = {}
    for node in tree.body:
        targets: list[ast.expr] = []
        value = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        else:
            continue
        if not isinstance(value, ast.Constant) or not isinstance(value.value, str):
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id.startswith("NODE_"):
                out[target.id] = node.lineno
    return out


# ============================================================
# ① 节点清单只有一份
# ============================================================


def test_node_name_literals_only_exist_as_the_constants():
    """⭐ 节点名只允许出现在 `NODE_*` 常量的定义处。

    旧版守卫盯的是同一件事（旧叫"业务节点名不得在代码里被写死"）：
    一旦节点名在别处也写了一遍字面量，就多了一份会漂的清单。
    """
    g = _api()
    graph_module = Path(g.__file__)
    node_names = {
        getattr(g, name)
        for name in dir(g)
        if name.startswith("NODE_") and isinstance(getattr(g, name), str)
    }
    assert node_names, "app/agent/kernel/graph.py 里找不到 NODE_* 常量 —— 判据空转"

    allowed: set[tuple[str, int]] = set()
    for _const_name, lineno in _constant_definitions(graph_module).items():
        allowed.add((graph_module.name, lineno))

    violations: list[str] = []
    for path in sorted(_KERNEL_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        doc_ids = _docstring_ids(tree)
        for node in ast.walk(tree):
            if not (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and node.value in node_names
            ):
                continue
            if id(node) in doc_ids:
                continue  # docstring 是给人看的
            if (path.name, node.lineno) in allowed:
                continue  # 常量定义处
            violations.append(f"{path.relative_to(_KERNEL_DIR.parent).as_posix()}:{node.lineno}")

    assert not violations, (
        "节点名字面量出现在常量定义之外 —— 又多了一份会漂的清单:\n  "
        + "\n  ".join(sorted(violations))
    )


def test_add_node_references_the_constants_not_literals():
    """⭐ `add_node` 的节点名必须引用常量，不能写字面量。

    这是旧守卫"业务节点不得在 add_node 里被写死"的直译。
    """
    g = _api()
    tree = ast.parse(Path(g.__file__).read_text(encoding="utf-8"))

    hardcoded: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_node"
            and node.args
        ):
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                hardcoded.append(first.value)

    assert not hardcoded, (
        f"这些节点名在 add_node 里被写死了: {sorted(hardcoded)} —— "
        "节点名必须引用 NODE_* 常量，否则又多一份清单"
    )


# ============================================================
# ② 声明 ⇔ 事实一致
# ============================================================


def test_declared_constants_match_the_runtime_graph():
    """⭐ 常量集合 == 运行期图里的节点集合（**集合相等**，双向）。

    只断言"运行期节点都在常量里"是不够的：常量多写一个没人用的节点，
    反向的漂移就没人管（而多一个常量往往就是"第二份清单"的第一步）。
    """
    g = _api()
    declared = {
        getattr(g, name)
        for name in dir(g)
        if name.startswith("NODE_") and isinstance(getattr(g, name), str)
    }
    runtime = set(g.build_kernel_graph().get_graph().nodes) - {"__start__", "__end__"}
    assert declared == runtime, (
        f"节点常量与运行期图不一致 —— 常量有图无: {sorted(declared - runtime)}; "
        f"图有常量无: {sorted(runtime - declared)}"
    )


def test_runtime_node_count_is_three():
    """防空转：节点数确实是 3（不是"≤3"那种允许删节点的写法）。"""
    g = _api()
    runtime = set(g.build_kernel_graph().get_graph().nodes) - {"__start__", "__end__"}
    assert len(runtime) == 3, f"内核节点数变成了 {len(runtime)}: {sorted(runtime)}"


# ============================================================
# ③ 不一致必须在建图期就炸（自检能红）
# ============================================================


def test_unknown_conditional_target_fails_at_build_time(monkeypatch):
    """⭐ 条件边指向不存在的节点 ⇒ **建图期**必须报错。

    这是旧守卫"启动期自检能红"的直译：旧图有 `_assert_registry_consistent()`，
    新内核没有自检函数，但**编译器本身就是自检** ——
    不一致时不会拖到运行期才炸成 Unknown node。

    ⚠️ 变异时的坑（实测）：给一个**已有条件边**的节点再 `add_edge(node, END)`
       是**静默无效**的 ⇒ 想制造"指向空气"，只能改**条件路由的目标**。
    """
    g = _api()
    original = dict(g.ROUTE_TARGETS)
    monkeypatch.setattr(g, "ROUTE_TARGETS", {**original, "agent": "ghost_node"})

    with pytest.raises(ValueError) as exc:
        g.build_kernel_graph()
    assert "ghost_node" in str(exc.value), (
        f"报错信息里没有指出未知目标: {exc.value}"
    )
