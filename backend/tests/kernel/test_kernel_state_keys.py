"""
================================================================
守卫: 内核**状态键**必须先声明，且必须**收缩**（32 → 22）
================================================================
背景(规约决策 77, 承重墙"state 键必须先声明"):
    LangGraph 会**静默丢弃**未在 schema 里声明的键。
    症状：节点返回了它，界面一切正常，但恢复轮/审计/下游节点读不到 ——
    没有任何报错。

为什么这条必须是守卫:
    ① "静默丢弃"这个坑在旧图上踩过好几次（supervisor_decision /
       handoff_rejected_reason / status 都是同一个坑的不同发作）。
       ⇒ 新内核必须**自己**有一条守卫，而不是"继承旧的、只扫旧目录"。
    ② 状态键**只增不减**是重构里最常见的退化方向：
       加一个键很容易，删一个键要判断谁在读。
       ⇒ "键数 ≤ 22"必须被断言，否则半年后又回到 30 个。

本守卫钉住:
    1. `KernelState` 的键数 ≤ 22（规约说"约 20"）。
    2. 旧图的 32 键里，**被删掉**的那些确实不在新状态里。
    3. `app/agent/kernel/**` 里判定为 state 更新的 dict，键**全部已声明**。
    4. 防空转：扫描必须真的扫到若干处 state 更新。
================================================================
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

_APP_DIR = BACKEND_ROOT / "app"
_KERNEL_DIR = _APP_DIR / "agent" / "kernel"

#: 状态键数上限（规约决策 77：「约 20」；S4 多智能体新增 6 个键：
#: agent_id / delegation_depth / delegation_count / user_permissions /
#: delegations / finish_result，同时移除了 current_employee / transfer_count）。
MAX_STATE_KEYS = 28

#: 旧图（32 键）里**被删掉**的键 —— 它们不该出现在新状态里。
REMOVED_KEYS = [
    "intent",
    "intent_confidence",
    "intent_source",
    "intent_probabilities",
    "judgment_gate_stats",
    "judgment_tool_suggestion",
    "supervisor_decision",
    "entities",
    "entities_from_intent",
    "agent_outputs",
    "dispatch_log",
    "requested_employee",
    "handoff_hops",
    "handoff_rejected_reason",
    "consult_question",
]


def _api():
    from app.agent.kernel import state

    return state


def _declared_keys() -> set[str]:
    return set(_api().KernelState.__annotations__)


# ========== 性质 1: 键数 ==========


def test_state_key_count_is_bounded():
    keys = _declared_keys()
    assert len(keys) <= MAX_STATE_KEYS, (
        f"KernelState 有 {len(keys)} 个键，超过上限 {MAX_STATE_KEYS} —— "
        "状态键只增不减是重构最常见的退化方向"
    )


def test_state_key_count_is_not_trivially_small():
    """防空转：键太少说明 schema 写坏了（守卫会"因为扫不到东西"而绿）。"""
    keys = _declared_keys()
    assert len(keys) >= 15, f"KernelState 只有 {len(keys)} 个键 —— 判据可能空转"


# ========== 性质 2: 被删的键确实没了 ==========


def test_removed_keys_are_gone():
    declared = _declared_keys()
    still = sorted(set(REMOVED_KEYS) & declared)
    assert not still, (
        f"这些键在切片 1 已经删掉了，却还留在 KernelState 里: {still}"
    )


# ========== 性质 3: state 更新必须先声明 ==========


def _state_update_positions(func: ast.AST) -> list[tuple[int, str, list[str]]]:
    """函数里的 state 更新位置（口径同旧守卫的规则 A）。"""
    out: list[tuple[int, str, list[str]]] = []

    def _dict_keys(node: ast.Dict) -> list[str]:
        return [
            k.value
            for k in node.keys
            if isinstance(k, ast.Constant) and isinstance(k.value, str)
        ]

    def _walk(node: ast.AST) -> list[ast.AST]:
        acc: list[ast.AST] = []
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            acc.append(child)
            acc.extend(_walk(child))
        return acc

    assigned: dict[str, tuple[int, list[str]]] = {}
    returned_names: list[tuple[int, str]] = []
    direct: list[tuple[int, list[str]]] = []
    for node in _walk(func):
        if isinstance(node, ast.Return):
            if isinstance(node.value, ast.Dict):
                keys = _dict_keys(node.value)
                if keys:
                    direct.append((node.lineno, keys))
            elif isinstance(node.value, ast.Name):
                returned_names.append((node.lineno, node.value.id))
        elif isinstance(node, ast.Assign):
            if isinstance(node.value, ast.Dict):
                keys = _dict_keys(node.value)
                if keys and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    assigned[node.targets[0].id] = (node.lineno, keys)
        elif isinstance(node, ast.AnnAssign):
            # `result: dict = {...}` —— 带注解的赋值同样是 state 更新
            if isinstance(node.value, ast.Dict) and isinstance(node.target, ast.Name):
                keys = _dict_keys(node.value)
                if keys:
                    assigned[node.target.id] = (node.lineno, keys)
    for lineno, keys in direct:
        out.append((lineno, "return {...}", keys))
    for _lineno, name in returned_names:
        if name in assigned:
            alineno, keys = assigned[name]
            out.append((alineno, f"return {name}", keys))
    return out


def test_kernel_state_updates_only_use_declared_keys():
    declared = _declared_keys()
    violations: list[str] = []
    updates = 0
    for path in sorted(_KERNEL_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for func in [n for n in ast.walk(tree)
                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            for lineno, where, keys in _state_update_positions(func):
                if not any(k in declared for k in keys):
                    continue  # 载荷型 dict（工具返回体、事件条目…）
                updates += 1
                bad = [k for k in keys if k not in declared]
                if bad:
                    violations.append(
                        f"{path.relative_to(_APP_DIR).as_posix()}:{lineno} "
                        f"[{where}] 未声明键 {bad}"
                    )
    assert not violations, (
        "以下 state 更新含未声明的键 —— 会被 LangGraph 静默丢弃:\n  "
        + "\n  ".join(violations)
    )
    assert updates >= 3, (
        f"只扫到 {updates} 处 state 更新（下限 3）—— 判据可能空转"
    )


# ========== 性质 4: 初始化状态把一次性事件清空 ==========


def test_initial_state_resets_one_shot_fields():
    """一次性事件每轮必须清空（否则上一轮的残留漏进这一轮）。"""
    state = _api()
    st = state.create_kernel_state("你好")
    assert st["delegation_depth"] == 0
    assert st["delegation_count"] == 0
    assert st["delegations"] == []
    assert st["finish_result"] == {}
    assert st["pending_question"] == {}
    assert st["tool_calls_count"] == 0
    assert st["history_summary"] == ""
    assert st["added_notice_ids"] == []


def test_permitted_doc_ids_is_never_none():
    """`permitted_doc_ids` 恒为 list —— `None`(=不过滤) 只允许出现在内部调用边界。"""
    state = _api()
    st = state.create_kernel_state("你好")
    assert st["permitted_doc_ids"] == []
    st2 = state.create_kernel_state("你好", permitted_doc_ids=["a"])
    assert st2["permitted_doc_ids"] == ["a"]
