"""
================================================================
模块名: test_state_declared_keys_guard.py
作用: 节点返回的 state 键必须在 AgentState 里声明 —— 否则被 LangGraph 静默丢弃
级别: L0 单元测试
对应 SPEC: AGENTS.md 约定 #11「图节点返回值必须声明在 AgentState schema」
================================================================

缺陷（2026-10-21 审计发现 A-5，已复核到源码行）:

    agents/employees.py 的 HandoffAgent 返回 `handoff_rejected_reason`,
    而 AgentState 里**没有**这个字段 → LangGraph 按"只应用已声明 channel"
    的规则**静默丢弃**它。

    为什么 SSE 看起来正常: chat.py 是从**节点返回值**里读它的, 不是从 state
    读的 → 用户看得到一句话, 但 state/checkpoint 里没有 → 恢复轮、审计、
    下游节点都读不到"为什么没转交"。

⭐ 批次 7-G (D-2): 本文件从"逐文件手写清单"升级为**通用口径**。

    旧版只扫 employees.py + supervisor.py 两个文件 (手写清单), 于是
    "新加的节点写了一个没声明的键"这件事, 只要发生在别的文件里就没人管。
    审计原文的修法是"加一条 AST 守卫, 扫 app/agents/**、app/graph/** 的
    return {...} 字面量键 ⊆ AgentState.__annotations__"。

    ⭐ 但直接全扫会**假红**: 那些包里还有大量**非 state 更新**的 dict
      (引用校验报告、判定层结果、升级日志条目), 它们的键当然不在 schema 里。
      实测(7-G 探针): 60 处未声明键全部来自这类载荷, 真正的 state 更新是
      24 处 return + 5 处 with_producer 实参。

    ⇒ 本守卫用**两个正交的口径**把两者分开:

      口径 1「位置 + 启发式」(规则 A): state 更新只可能出现在三个位置 ——
        (a) `return {...}` 字面量
        (b) `return <局部变量>` 且该变量在同函数里被赋成 dict 字面量
            (safety.py 就是这种: `result = {...}` → `return result`)
        (c) `with_producer(state, {...})` 的 dict 实参
        命中任一位置, 且**含至少一个已声明键** ⇒ 判定为 state 更新 ⇒
        它的**每一个键**都必须已声明。
        启发式的前提是: state 更新至少会写一个 state 键; 而载荷 dict
        (引用校验/判定层/日志条目) 一个 state 键都不碰。7-G 探针实测
        "混合型"(既含 state 键又含载荷键)在整个包里 **0 处**。

      口径 2「节点入口」(规则 B): 节点集合取**运行期**真值
        (`build_supervisor_graph().get_graph().nodes`, 19 个), 不用手写清单;
        源码侧用 AST 按 `name = "<节点名>"` 类属性定位每个节点的类
        (含跨模块继承解析), 其 `__call__` 里 return 的 dict 键
        **必须全部已声明** —— 这一条**不设启发式豁免**, 因为节点入口
        返回的 dict 按定义就是 state 更新。
        实测: 运行期 19 个节点与源码定位到的 19 个类**完全相等**。

    ⭐ 两条防空转断言 (判据过期 ⇒ 断言空转, 是本项目踩过的坑):
      - 规则 A 必须扫到足够多的 state 更新位置 (今天 29 处), 且覆盖足够多文件
      - 规则 B 必须**每个运行期节点都解析到源码类**, 少一个就红
      - 另外反向断言: 包里**确实存在**载荷型 dict ⇒ 证明启发式不是
        "把所有 dict 都当 state 更新"(那等于没有分类)
"""

import ast
import inspect
from pathlib import Path

_APP_DIR = Path(__file__).resolve().parents[2] / "app"
_SCAN_GLOBS = ("agents/**/*.py", "graph/**/*.py")

# 防空转下限: 7-G 探针实测 24 处 return + 5 处 with_producer = 29 处 state 更新
_MIN_STATE_UPDATES = 20
# 防空转下限: 载荷型 dict 实测 60 处 —— 证明分类器不是"什么都当 state 更新"
_MIN_PAYLOAD_DICTS = 10


# ============================================================
# 基础工具
# ============================================================


def _declared_keys() -> set[str]:
    from app.graph.state import AgentState

    return set(AgentState.__annotations__)


def _scan_files() -> list[Path]:
    files: list[Path] = []
    for pattern in _SCAN_GLOBS:
        files.extend(sorted(_APP_DIR.glob(pattern)))
    return files


def _rel(path: Path) -> str:
    return path.relative_to(_APP_DIR).as_posix()


def _dict_keys(node: ast.Dict) -> list[str]:
    """只取**字面量**键; `**spread` 的键是 None, 跳过 (已知盲点, 见文件头)。"""
    return [
        k.value
        for k in node.keys
        if isinstance(k, ast.Constant) and isinstance(k.value, str)
    ]


def _walk_without_nested_defs(func: ast.AST) -> list[ast.AST]:
    """遍历函数体, 但**不下钻**嵌套的 def/lambda (它们的 return 属于它们自己)。"""

    out: list[ast.AST] = []

    def _recurse(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            out.append(child)
            _recurse(child)

    _recurse(func)
    return out


class _FuncScan:
    """一个函数里的 state 更新位置 + 载荷 dict 统计。"""

    def __init__(self) -> None:
        self.direct_returns: list[tuple[int, list[str]]] = []
        self.with_producer: list[tuple[int, list[str]]] = []
        self.assigned: dict[str, tuple[int, list[str]]] = {}
        self.returned_names: list[tuple[int, str]] = []
        self.all_dicts: list[tuple[int, list[str]]] = []

    def scan(self, func: ast.AST) -> "_FuncScan":
        for node in _walk_without_nested_defs(func):
            if isinstance(node, ast.Return):
                if isinstance(node.value, ast.Dict):
                    keys = _dict_keys(node.value)
                    if keys:
                        self.direct_returns.append((node.lineno, keys))
                elif isinstance(node.value, ast.Name):
                    self.returned_names.append((node.lineno, node.value.id))
            elif isinstance(node, ast.Assign):
                if isinstance(node.value, ast.Dict):
                    keys = _dict_keys(node.value)
                    if keys and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                        self.assigned[node.targets[0].id] = (node.lineno, keys)
            elif isinstance(node, ast.Call):
                fname = None
                if isinstance(node.func, ast.Name):
                    fname = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    fname = node.func.attr
                if fname == "with_producer":
                    for arg in node.args:
                        if isinstance(arg, ast.Dict):
                            keys = _dict_keys(arg)
                            if keys:
                                self.with_producer.append((node.lineno, keys))
            elif isinstance(node, ast.Dict):
                keys = _dict_keys(node)
                if keys:
                    self.all_dicts.append((node.lineno, keys))
        return self


def _state_update_positions(func: ast.AST) -> list[tuple[int, str, list[str]]]:
    """一个函数里的 state 更新位置: (行号, 位置描述, 键列表)。"""
    scan = _FuncScan().scan(func)
    out: list[tuple[int, str, list[str]]] = []
    for lineno, keys in scan.direct_returns:
        out.append((lineno, "return {...}", keys))
    for lineno, keys in scan.with_producer:
        out.append((lineno, "with_producer(state, {...})", keys))
    for _lineno, name in scan.returned_names:
        if name in scan.assigned:
            alineno, keys = scan.assigned[name]
            out.append((alineno, f"return {name}", keys))
    return out


def _all_functions(path: Path) -> list[ast.AST]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


# ============================================================
# 原有回归点 (A-5)
# ============================================================


def test_handoff_rejected_reason_is_declared():
    """回归点: 转交被拒原因必须在 schema 里声明。"""
    assert "handoff_rejected_reason" in _declared_keys(), (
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


def test_agent_state_declares_the_whole_employee_family():
    """员工/转交这一族用到的键必须齐全。"""
    declared = _declared_keys()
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


# ============================================================
# 规则 A: 全包 state 更新位置 ⊆ AgentState
# ============================================================


class TestStateUpdateKeys:
    def test_state_update_positions_only_use_declared_keys(self):
        """规则 A: 判定为 state 更新的 dict, 它的每一个键都必须已声明。"""
        declared = _declared_keys()
        violations: list[str] = []
        updates: list[tuple[str, int, str, list[str]]] = []

        for path in _scan_files():
            for func in _all_functions(path):
                for lineno, where, keys in _state_update_positions(func):
                    if not any(k in declared for k in keys):
                        continue  # 载荷 dict (引用校验/判定层/日志条目)
                    updates.append((_rel(path), lineno, where, keys))
                    bad = [k for k in keys if k not in declared]
                    if bad:
                        violations.append(
                            f"{_rel(path)}:{lineno} [{where}] 未声明键 {bad} (全部键={keys})"
                        )

        assert not violations, (
            "以下 state 更新含未在 AgentState 声明的键 —— 会被 LangGraph 静默丢弃:\n  "
            + "\n  ".join(violations)
        )
        assert len(updates) >= _MIN_STATE_UPDATES, (
            f"只扫到 {len(updates)} 处 state 更新 (下限 {_MIN_STATE_UPDATES}) —— "
            "判据可能空转(扫描逻辑坏了, 或包被改空了)"
        )

    def test_payload_dicts_exist_so_the_classifier_is_not_trivial(self):
        """反向断言: 包里**确实存在**载荷型 dict。

        ⭐ 没有这条, 规则 A 可能退化成"把所有 dict 都当 state 更新" ——
        那它就会把引用校验报告/判定层结果/升级日志条目全报成违规,
        或者 (更糟) 有人为了让它变绿而把这些载荷挪进 schema。
        """
        declared = _declared_keys()
        payloads = 0
        for path in _scan_files():
            for func in _all_functions(path):
                for _lineno, _where, keys in _state_update_positions(func):
                    if not any(k in declared for k in keys):
                        payloads += 1
        assert payloads >= _MIN_PAYLOAD_DICTS, (
            f"只扫到 {payloads} 处载荷型 dict (下限 {_MIN_PAYLOAD_DICTS}) —— "
            "说明包里已经没有非 state 更新的 dict 了, 分类器失去意义"
        )

    def test_scan_covers_both_agent_and_graph_packages(self):
        """覆盖面: 两个包都要扫到, 防止只扫了一半还绿。"""
        covered = {_rel(p).split("/")[0] for p in _scan_files()}
        assert covered == {"agents", "graph"}, f"扫描范围不对: {covered}"


# ============================================================
# 规则 B: 图节点入口 (运行期节点集合 × AST 源码定位)
# ============================================================


def _runtime_node_names() -> set[str]:
    """运行期真值: 图里到底有哪些节点。"""
    from app.graph.supervisor import build_supervisor_graph

    return set(build_supervisor_graph().get_graph().nodes) - {"__start__", "__end__"}


def _node_class_index() -> dict[str, tuple[Path, ast.ClassDef]]:
    """节点名 → (文件, 类)。靠类属性 `name = "<节点名>"` 定位。"""
    index: dict[str, tuple[Path, ast.ClassDef]] = {}
    for path in _scan_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and stmt.targets[0].id == "name"
                    and isinstance(stmt.value, ast.Constant)
                    and isinstance(stmt.value.value, str)
                ):
                    index.setdefault(stmt.value.value, (path, node))
    return index


def _all_classes_index() -> dict[str, list[tuple[Path, ast.ClassDef]]]:
    index: dict[str, list[tuple[Path, ast.ClassDef]]] = {}
    for path in _scan_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                index.setdefault(node.name, []).append((path, node))
    return index


def _resolve_callable(path: Path, cls: ast.ClassDef, index) -> tuple[Path, ast.ClassDef, ast.AST] | None:
    """找这个类的 `__call__` (可跨模块沿基类向上找)。"""
    queue: list[tuple[str, Path]] = [(cls.name, path)]
    seen: set[str] = set()
    while queue:
        name, mod = queue.pop(0)
        if name in seen:
            continue
        seen.add(name)
        candidates = index.get(name) or []
        pick = next((c for c in candidates if c[0] == mod), None)
        if pick is None and candidates:
            pick = candidates[0]
        if pick is None:
            continue
        cpath, ccls = pick
        for item in ccls.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name == "__call__":
                return cpath, ccls, item
        for base in ccls.bases:
            bname = base.id if isinstance(base, ast.Name) else (
                base.attr if isinstance(base, ast.Attribute) else None
            )
            if bname:
                queue.append((bname, cpath))
    return None


class TestGraphNodeEntries:
    def test_runtime_node_set_matches_source_classes(self):
        """⭐ 集合相等 (不是"没有 X")。

        只断言"运行期节点都能定位到源码类"是不够的: 源码里多出一个带
        `name` 属性的类 (可能根本不是节点) 时, 反向的漂移就没人管。
        """
        runtime = _runtime_node_names()
        source = set(_node_class_index())
        assert source == runtime, (
            f"运行期节点与源码类不一致 —— "
            f"运行期有源码无: {sorted(runtime - source)}; "
            f"源码有运行期无: {sorted(source - runtime)}"
        )

    def test_node_entry_returns_only_declared_keys(self):
        """规则 B: 节点入口 `__call__` 返回的 dict 键必须全部已声明。

        这一条**不设启发式豁免** —— 节点返回的 dict 按定义就是 state 更新。
        """
        declared = _declared_keys()
        index = _all_classes_index()
        node_index = _node_class_index()
        unresolved: list[str] = []
        violations: list[str] = []
        checked = 0

        for node in sorted(_runtime_node_names()):
            entry = node_index.get(node)
            if entry is None:
                unresolved.append(node)
                continue
            path, cls = entry
            resolved = _resolve_callable(path, cls, index)
            if resolved is None:
                unresolved.append(node)
                continue
            cpath, ccls, func = resolved
            checked += 1
            for lineno, _where, keys in _state_update_positions(func):
                bad = [k for k in keys if k not in declared]
                if bad:
                    violations.append(
                        f"节点 {node} ({_rel(cpath)}::{ccls.name}:{lineno}) 未声明键 {bad}"
                    )

        assert not unresolved, (
            f"这些运行期节点没解析到源码类的 __call__ —— 等于没被扫到: {unresolved}"
        )
        assert not violations, (
            "以下节点入口返回了未声明的 state 键 —— 会被 LangGraph 静默丢弃:\n  "
            + "\n  ".join(violations)
        )
        assert checked == len(_runtime_node_names()), (
            f"只检查了 {checked} 个节点, 共有 {len(_runtime_node_names())} 个 —— 判据空转"
        )
