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

⭐ 口径与既有守卫一致（`tests/test_slice4_docs_guard.py`）：
    运行时编译出来的图，排除 LangGraph 自动加的 `__start__` / `__end__`。
    ⚠️ 不用 AST 数 `add_node` 调用点 —— 业务节点在循环里注册，
    那样只能数到 4 个调用点，会低估到毫无意义。

⭐ 切片 1.8-c：**旧编排（`app/graph/`）已整体删除** ⇒ 这把尺现在量的
    是**新内核图**（`app/agent/kernel/graph.py`），不是旧图。
    ⇒ 守卫从「xfail(strict) 等着转绿」变成「**恒绿**」：
       旧图那个 20 节点的现状已经不存在了，没法再等。

⭐ 切片 4 收尾（2026-12-08）：「旧编排不许复活」那条的**判据被改写**。
    原来判的是 `importlib.util.find_spec("app.graph") is None` ⇒
    **`git rm` 删掉源码后，磁盘上会留下未被 git 跟踪的 `__pycache__/*.pyc`**
    ⇒ 那个目录仍能被 Python 当成**命名空间包** ⇒ `find_spec` 非 None
    ⇒ 守卫**误报**「旧编排复活」（而且在第一条断言就失败 ⇒
    `app.agents` / `app.domain` 的同类误报**根本没跑到**）。
    ⇒ 判据改成「退役位置里**没有可导入的源码**」：
       `.py` 源文件、以及**顶层**的 `.pyc`（旧式 sourceless 布局，可导入）
       算复活；只剩 `__pycache__/` 残留（无源文件时**不可导入**）⇒ 不算复活。
    ⚠️ 同时补上**模块形态**的漏网：`app/graph.py`（单文件模块，不是包）
       也要被这条判据盖住。
================================================================
"""

from __future__ import annotations

from pathlib import Path

#: 内核图的节点预算（规约决策 5：agent / tools / safety）
MAX_BUSINESS_NODES = 3

#: LangGraph 自动加的虚拟端点，不算业务节点
VIRTUAL_NODES = frozenset({"__start__", "__end__"})

#: 切片 1.8-c 随旧编排一起删除的模块（**退役** ⇒ 不许复活）
RETIRED_MODULES = ("app.graph", "app.agents", "app.domain")


def _business_nodes() -> list[str]:
    """运行时编译出来的**内核图**里的业务节点。"""
    from app.agent.kernel.graph import build_kernel_graph

    nodes = build_kernel_graph().get_graph().nodes
    return sorted(name for name in nodes if name not in VIRTUAL_NODES)


def test_budget_matches_the_spec() -> None:
    """预算常量必须与规约一致 —— 否则这把尺的刻度自己会漂。"""
    assert MAX_BUSINESS_NODES == 3, (
        f"节点预算写成 {MAX_BUSINESS_NODES}，规约决策 5 说的是 3 —— "
        "改预算要走规约改写，不能在守卫里偷偷改"
    )


def test_graph_has_at_most_three_business_nodes() -> None:
    """图不得超过 3 个业务节点。"""
    nodes = _business_nodes()
    assert len(nodes) <= MAX_BUSINESS_NODES, (
        f"图里有 {len(nodes)} 个业务节点（预算 {MAX_BUSINESS_NODES}）：{nodes} —— "
        "多 agent 编排是本轮重构要消灭的东西；"
        "确有必要加节点时，先在规约里写清楚它替掉了什么"
    )


def _importable_sources(module: str) -> list[str]:
    """退役模块位置上**还能被 Python 导入的源码**（相对 `app/` 的路径）。

    ⭐ 判据只认「**能导入**」的源码：
      · `app/<name>.py` —— **模块形态**（不是包）也算复活；
      · `app/<name>/` 下任意 `.py` —— **包形态**；
      · `app/<name>/*.pyc`（**顶层**）—— 旧式 sourceless 布局，**可导入**；
      · 只剩 `app/<name>/__pycache__/*.pyc` ⇒ **不可导入**（无源文件）
        ⇒ 只是**编译缓存残留**，不算复活。

    ⇒ 为什么不用 `importlib.util.find_spec(...) is None`：
      `git rm` 删掉源码后那个目录仍在（里面只剩未跟踪的 `__pycache__`）
      ⇒ Python 把它当**命名空间包** ⇒ `find_spec` 非 None ⇒ 守卫误报。
    """
    import app

    base = Path(app.__path__[0])
    name = module.split(".")[-1]

    hits: list[str] = []
    single = base / f"{name}.py"
    if single.is_file():
        hits.append(str(single.relative_to(base)))

    pkg_dir = base / name
    if pkg_dir.is_dir():
        for path in sorted(pkg_dir.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix == ".py" or (path.suffix == ".pyc" and path.parent == pkg_dir):
                hits.append(str(path.relative_to(base)))
    return hits


def test_legacy_orchestration_is_gone() -> None:
    """⭐ 旧编排**不许复活**（`app/graph/` / `app/agents/` / `app/domain/`）。

    为什么这条不能省: 节点预算只管"新图有几个节点"—— 如果有人把旧图
    目录拷回来并让某条路径又走它，节点预算**照样绿**（它量的是内核图）。
    ⇒ 必须有一条独立的守卫钉住「旧编排不存在」。

    ⭐ 判据口径（切片 4 收尾改写，见模块 docstring）：
       判「**还有没有可导入的源码**」，而不是判「目录还在不在」——
       `git rm` 之后的 `__pycache__` 残留**不可导入**，不该误报。
    """
    resurrected: dict[str, list[str]] = {}
    for mod in RETIRED_MODULES:
        files = _importable_sources(mod)
        if files:
            resurrected[mod] = files

    assert not resurrected, (
        f"旧编排又出现了：{resurrected} —— 旧编排（20 节点多 agent + Python 画像）"
        "已经被切片 1.8-c 删除，复活它 = 把这次重构的意义抹掉"
    )
