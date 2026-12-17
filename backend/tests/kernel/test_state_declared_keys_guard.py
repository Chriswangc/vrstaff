"""
================================================================
守卫: **节点入口**返回的 state 键必须先声明（规则 B）
================================================================

来源（迁移）:
    旧守卫 `tests/graph/test_state_declared_keys_guard.py`（切片 1 随旧编排删除）。
    新路径由 `app/agent/kernel/state.py` 的文件头点名：`tests/kernel/test_state_declared_keys_guard.py`。

为什么这条必须存在:
    LangGraph 会**静默丢弃**未在 schema 里声明的键。症状是"节点返回了它，
    界面一切正常，但恢复轮 / 审计 / 下游节点读不到" —— 没有任何报错。
    旧图上这个坑发作过好几次（`supervisor_decision` / `handoff_rejected_reason` /
    `status` 是同一个坑的不同发作），所以新内核必须**自己**有一条守卫。

⭐ 本文件只守**规则 B**（节点入口），规则 A（全包扫描）由
    `tests/kernel/test_kernel_state_keys.py` 守（它扫 `app/agent/kernel/**`）。
    两份不重叠：
      · 规则 A = "**被判定为** state 更新的 dict，键必须已声明"（带启发式）
      · 规则 B = "**节点入口返回**的 dict，键必须已声明"（**不设豁免**）

⚠️ 口径为什么从"类"改成"函数":
    旧图的节点是**类**（`name = "<节点名>"` 属性 + `__call__`），
    新内核的节点是**模块级函数**（`app/agent/kernel/graph.py` 的 `agent_node` /
    `tools_node` / `safety_node`）。
    ⇒ 定位规则从"类属性 name"改成"**函数名 = `<节点名>_node`**"，
      并且集合相等（运行期节点 ⇄ 源码里的 `*_node` 函数，双向）。

⭐ 比旧守卫更严的一处:
    旧规则 B 只看 `return {...}` 的字面量键；新内核的节点还会用
    `result["history_summary"] = ...` 这种**下标赋值**补键
    （条件成立时才写）。字面量扫描会漏掉它 ⇒ 本文件同时扫
    **返回变量上的下标赋值**，否则那条路径就是无人看管的盲区。

防空转（断言过期 ⇒ 断言空转，是本项目踩过的坑）:
    · 运行期节点集合必须与源码里的 `*_node` 函数集合**相等**（双向）
    · 每个运行期节点都必须解析到源码函数，少一个就红
    · 反向：每个已声明键必须**要么**被 `create_kernel_state` 初始化，
      **要么**被某个节点产出 —— 否则"声明了却没人写"= 永远读到空值
================================================================
"""

from __future__ import annotations

import ast
import inspect
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_APP_DIR = BACKEND_ROOT / "app"
_KERNEL_DIR = _APP_DIR / "agent" / "kernel"


# ============================================================
# 基础工具
# ============================================================


def _api():
    """函数内 import（conftest 每个测试前后会清掉 sys.modules 里的 app.*）。"""
    from app.agent.kernel import graph

    return graph


def _state_api():
    from app.agent.kernel import state

    return state


def _declared_keys() -> set[str]:
    return set(_state_api().KernelState.__annotations__)


def _runtime_node_names() -> set[str]:
    """运行期真值：图里到底有哪些节点。"""
    g = _api()
    return set(g.build_kernel_graph().get_graph().nodes) - {"__start__", "__end__"}


def _docstring_ids(tree: ast.AST) -> set[int]:
    """收集所有 docstring 的 id（注释与 docstring 不算"代码里的字面量"）。"""
    ids: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (
            body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)
        ):
            ids.add(id(body[0].value))
    return ids


def _literal_keys(node: ast.Dict) -> list[str]:
    """只取**字面量**键；`**spread` 的键是 None，跳过（已知盲点）。"""
    return [
        k.value
        for k in node.keys
        if isinstance(k, ast.Constant) and isinstance(k.value, str)
    ]


def _returned_names(func: ast.AST) -> set[str]:
    """函数里 `return <变量>` 的变量名。"""
    names: set[str] = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Name):
            names.add(node.value.id)
    return names


def _state_update_keys(func: ast.AST) -> set[str]:
    """节点函数里"state 更新"用到的键。

    覆盖三种写法：
      1. `return {...}` 字面量
      2. `result = {...}` / `result: dict = {...}` 后 `return result`
      3. `result["k"] = ...`（返回变量上的**下标赋值**）
    """
    returned = _returned_names(func)
    keys: set[str] = set()

    for node in ast.walk(func):
        # (1) return {...}
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            keys.update(_literal_keys(node.value))
            continue
        # (2) 赋值给返回变量的 dict 字面量
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            if set(targets) & returned and isinstance(node.value, ast.Dict):
                keys.update(_literal_keys(node.value))
        elif isinstance(node, ast.AnnAssign):
            if (
                isinstance(node.target, ast.Name)
                and node.target.id in returned
                and isinstance(node.value, ast.Dict)
            ):
                keys.update(_literal_keys(node.value))
        # (3) 返回变量上的下标赋值
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Subscript)
                    and isinstance(target.value, ast.Name)
                    and target.value.id in returned
                    and isinstance(target.slice, ast.Constant)
                    and isinstance(target.slice.value, str)
                ):
                    keys.add(target.slice.value)

    return keys


def _node_functions() -> dict[str, ast.AST]:
    """源码里的 `*_node` 函数：名字 → 函数定义。

    ⚠️ 直接取**模块对象**的源码（`inspect.getsource`）而不是硬编码文件路径 ——
       模块搬家时这条守卫不该跟着改路径才活。
    """
    g = _api()
    tree = ast.parse(inspect.getsource(g))
    out: dict[str, ast.FunctionDef] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.endswith("_node"):
            out[node.name] = node
    return out


# ============================================================
# 规则 B：节点入口返回的键必须全部已声明
# ============================================================


def test_runtime_node_set_matches_source_functions():
    """⭐ 集合相等（不是"没有多出来"）。

    只断言"运行期节点都能定位到源码函数"是不够的：源码里多出一个
    `xxx_node` 函数（可能根本不是节点）时，反向的漂移就没人管。
    """
    runtime = _runtime_node_names()
    # 源码侧的函数名是 `<节点名>_node` ⇒ 比的是**节点名**，不是函数名
    source = {name[: -len("_node")] for name in _node_functions()}
    assert source == runtime, (
        f"运行期节点与源码函数不一致 —— "
        f"运行期有源码无: {sorted(runtime - source)}; "
        f"源码有运行期无: {sorted(source - runtime)}"
    )


def test_node_entry_returns_only_declared_keys():
    """规则 B：节点入口返回的 dict 键必须**全部**已声明（不设启发式豁免）。"""
    declared = _declared_keys()
    functions = _node_functions()
    unresolved: list[str] = []
    violations: list[str] = []
    checked = 0

    for node in sorted(_runtime_node_names()):
        func = functions.get(f"{node}_node")
        if func is None:
            unresolved.append(node)
            continue
        checked += 1
        for key in sorted(_state_update_keys(func)):
            if key not in declared:
                violations.append(f"节点 {node} (app/agent/kernel/graph.py::{func.name}) 未声明键 {key}")

    assert not unresolved, (
        f"这些运行期节点没解析到源码函数 —— 等于没被扫到: {unresolved}"
    )
    assert not violations, (
        "以下节点入口返回了未声明的 state 键 —— 会被 LangGraph 静默丢弃:\n  "
        + "\n  ".join(violations)
    )
    assert checked == len(_runtime_node_names()), (
        f"只检查了 {checked} 个节点，共有 {len(_runtime_node_names())} 个 —— 判据空转"
    )


def test_node_update_keys_are_not_trivially_empty():
    """防空转：节点入口必须真的产出 state 键（否则上面那条是在扫空气）。"""
    functions = _node_functions()
    total = sum(len(_state_update_keys(f)) for f in functions.values())
    assert total >= 5, f"节点入口只扫到 {total} 个 state 键 —— 判据可能空转"


# ============================================================
# 运行期复核：节点**真的**返回的键也必须已声明
# ============================================================


class _FakeLLM:
    """假模型：只回一句话，不调工具（够走通 agent → safety）。"""

    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        from langchain_core.messages import AIMessage

        return AIMessage(content="这是答案")


def test_node_runtime_returns_only_declared_keys(monkeypatch):
    """⭐ 运行期复核：把三个节点**真的跑一遍**，看它们返回的键。

    为什么 AST 之外还要这一条:
        AST 只能看见"字面量键"和"下标赋值的字面量键"。将来有人写成
        `result[some_var] = ...`（键是算出来的），静态扫就漏了 ——
        而漏掉的后果正是本守卫要防的"静默丢弃"。

    ⚠️ 需要包能离线加载（it_support 自带）—— 不碰网络、不碰 Milvus。
    """
    import app.utils.llm as llm_mod

    monkeypatch.setattr(llm_mod, "get_llm", lambda *a, **k: _FakeLLM())

    g = _api()
    state_api = _state_api()
    declared = _declared_keys()
    state = state_api.create_kernel_state("你好")

    import asyncio

    for name in ("agent", "tools", "safety"):
        node = getattr(g, f"{name}_node")
        out = node(state)
        if asyncio.iscoroutine(out):
            out = asyncio.run(out)
        assert isinstance(out, dict), f"{name}_node 返回的不是 dict: {type(out)!r}"
        bad = sorted(set(out) - declared)
        assert not bad, (
            f"节点 {name} 运行时返回了未声明的 state 键 {bad} —— 会被 LangGraph 静默丢弃"
        )


# ============================================================
# 反向：声明了却没人写的键（永远读到空值）
# ============================================================


def test_every_declared_key_is_initialized_or_produced():
    """每个已声明键都必须**要么**被初始化、**要么**被某个节点产出。

    两个方向的漂移都在这条里：
      · 声明了但没人写 ⇒ `state.get(k)` 永远是空/上一轮残留
      · 初始化/产出里出现了未声明的键 ⇒ 被静默丢弃
    """
    declared = _declared_keys()
    state_api = _state_api()

    initial = state_api.create_kernel_state("你好")
    initialized = set(initial.keys())

    functions = _node_functions()
    produced: set[str] = set()
    for func in functions.values():
        produced |= _state_update_keys(func)

    unknown = (initialized | produced) - declared
    assert not unknown, (
        f"这些键被写进了 state，但没在 KernelState 里声明: {sorted(unknown)} —— 会被静默丢弃"
    )

    orphan = declared - (initialized | produced)
    assert not orphan, (
        f"这些键在 KernelState 里声明了，却既没被初始化也没被任何节点写: {sorted(orphan)} —— "
        "读它们永远是空值（或上一轮的残留）"
    )
