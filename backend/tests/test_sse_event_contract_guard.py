"""
================================================================
守卫: 前端 SSE 事件处理面 **不许**有死分支（切片 4 · 4-8 新）
================================================================

目标: **前端处理的事件类型，必须是后端真的会发的事件类型。**

⭐ 为什么要有这条守卫（2026-12-08 实测挖到的）
------------------------------------------------
前端 `stores/chatSseReducer.ts` 里曾经有**后端从不下发**的事件分支：

    case 'role':      // 注释写着"后端 ROLE_MAP 每个角色都备了色值"
    case 'safety':    // 从来就不是一种事件类型

**实测证据**（不是推断）：

1. 后端 SSE 事件类型全集 = `app/api/chat.py` 里 `_sse({... "type": X ...})` 的
   AST 扫描结果 ⇒ `role` / `safety` **不在**其中；
2. `git log --all -S'"type": "role"'` **全历史零命中** ⇒ 不是"现在没接上"，
   是**从来没有**（切片 1 换掉旧编排时一并退役）；
3. 后端只在 `done` / `interrupt` 事件里带一个 `role: KERNEL_ROLE_NAME` **字段**
   —— 那是**字段**，不是**事件类型**。

⇒ 留着那些分支的后果不是"多几行代码"，而是**一整套幻觉**：
读代码的人以为后端会下发角色身份，于是照着**永远不会发生的契约**
写测试、画界面 ⇒ 界面永远显示默认值，而没人知道"数据没到"。

⭐⭐ **`employee` 是例外，它在 4-9 恢复了**（本守卫的**契约快照**里有它）：
切片 1 之前后端**真的在**下发它（`master:backend/app/api/chat.py:1206`）⇒
前端的受理人条因此亮着；切片 1 换内核时**没被补回来** ⇒ 那块 UI 变成
**永远不会亮起的死 UI**。⇒ 4-9 让后端在内核**换身份**时重新下发
⇒ 契约**显式**改回来（守卫的快照与退役名单一起改 —— 这正是它该干的事）。

⚠️ 本守卫的判据落在**行**上（`case 'X':`），不是"文里出现过 role" ——
后者会被注释与 docstring 满足（例如旧注释里就写着 ROLE_MAP）。

判据：
  **R1** 后端会发的事件类型 == **钉死的契约快照**（15 种）——
       后端改契约必须是**一次显式的、有意识的动作**（改快照 + 改前端），
       而不是"顺手加一个事件类型 ⇒ 前端从此漏处理"。
  **R2** ⭐ 前端处理的事件类型 **必须是** 后端会发的类型
       （死分支 = 前端处理面 ⊄ 后端下发面）⇒ 死分支直接判红。
  **R3** **退役类型**（role / safety）不许出现在前端处理面 ——
       把"这些类型已经退役"钉成**事实**，不许悄悄复活。
  **R4** **扫描面自检**：两个集合都必须非空，且前端处理面必须含核心类型
       （token / done / sources）⇒ 防"扫错文件 = 永远绿"。
  **R5** ⭐ **反向自检**：判据本体必须**能报出死分支**（喂一份含假分支的
       集合 ⇒ 判据必须报出来）—— 否则 R2 是"永远绿"的许愿。
  **R6** 前端**事件类型分派面**不许长出第三个文件（`switch (data.type)`
       只能出现在那两个文件里）⇒ 防"新增一个文件处理事件 ⇒ 扫不到"。

⚠️ 这些用例必须能**变红**才算有效守卫（探针：
   `backend/scripts/dev/probe_sse_event_contract_red.py`）
  · 前端加回 `case 'role':` ⇒ R2 / R3 红
  · 前端加一条**全新的**死分支（`case 'ghost':`）⇒ R2 红
  · 后端删掉一种事件类型 ⇒ R1 红
  · 前端处理面被掏空 ⇒ R4 红
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
FRONTEND_ROOT = REPO_ROOT / "frontend"

#: 后端下发 SSE 事件的唯一位置（实测：全仓只有它构造 event-stream）
CHAT_PY = BACKEND_ROOT / "app" / "api" / "chat.py"

#: ⭐ 后端**会发**的 SSE 事件类型 —— 契约快照（改它 = 一次显式的契约变更）
BACKEND_SSE_EVENT_TYPES = frozenset(
    {
        "action",
        "approval_required",
        "done",
        "employee",
        "error",
        "interrupt",
        "reasoning",
        "replace",
        "sources",
        "step",
        "task",
        "thinking_end",
        "thinking_start",
        "token",
        "tool_call",
        "transfer",
    }
)

#: ⭐ **已退役**的事件类型（后端从不下发；前端不许再处理）
#:
#: ⚠️ `employee` **不在**这里了 —— 它在切片 4 · 4-9 **恢复**了
#:    （切片 1 之前后端就在下发；切片 1 换内核时没被补回来 ⇒ 前端受理人条成了
#:    死 UI ⇒ 4-9 让后端在内核换身份时重新下发 ⇒ 契约**显式**改回来）。
RETIRED_SSE_EVENT_TYPES = frozenset({"role", "safety"})

#: 前端做**事件类型分派**的两个文件（纯状态映射 + 有副作用的那一半）
FRONTEND_DISPATCH_FILES = (
    "src/stores/chatSseReducer.ts",
    "src/stores/chat.ts",
)

#: ⭐ 核心类型：前端处理面必须含它们（防"扫错文件 = 永远绿"的自检）
CORE_SSE_EVENT_TYPES = frozenset({"token", "done", "sources"})

#: `case 'xxx':` —— 只认**字符串字面量**的 case 标签
_CASE_RE = re.compile(r"case\s+'([A-Za-z_][A-Za-z0-9_]*)'\s*:")

#: `switch (data.type)` —— 事件类型分派的落点
_SWITCH_RE = re.compile(r"switch\s*\(\s*data\.type\s*\)")


# ============================================================
# 提取：后端下发面（AST）/ 前端处理面（源码行）
# ============================================================


def _backend_emitted_types(path: Path = CHAT_PY) -> set[str]:
    """扫后端**实际下发**的事件类型（AST 口径，不是字符串搜）。

    ⭐ 为什么用 AST 而不是正则：`"type": X` 这种写法在 chat.py 里到处都是
    （事件字典、动作事件、非 SSE 的载荷）；正则会把非 SSE 的 dict 也算进来。
    AST 只认**字符串常量** ⇒ 口径明确。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=True):
            if (
                isinstance(key, ast.Constant)
                and key.value == "type"
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                found.add(value.value)
    return found


def _frontend_handled_types(files: tuple[str, ...] = FRONTEND_DISPATCH_FILES) -> set[str]:
    """扫前端**处理**的事件类型（`case 'xxx':` 标签）。

    ⚠️ 判据落在**行**上（源码里的 case 标签），不是"文里出现过 role" ——
    后者会被注释与 docstring 满足（旧注释里就写着 ROLE_MAP / role 事件）。
    """
    found: set[str] = set()
    for rel in files:
        text = (FRONTEND_ROOT / rel).read_text(encoding="utf-8")
        found.update(_CASE_RE.findall(text))
    return found


def _dead_branches(frontend_types: set[str], backend_types: set[str]) -> list[str]:
    """死分支 = 前端处理、但后端从不下发的事件类型（**纯函数**）。"""
    return sorted(frontend_types - backend_types)


# ============================================================
# R1: 后端下发表 == 契约快照
# ============================================================


def test_backend_emitted_event_types_match_the_contract_snapshot():
    """后端会发的事件类型必须与**钉死的快照**一致。

    ⚠️ 这条不是"钉一个数", 是**钉一次契约**: 后端要加一种事件类型时，
    必须同时更新本快照与前端处理面 —— 否则「前端从此漏处理一种事件」
    会静默发生（前端走 default 分支 ⇒ 什么都不改 ⇒ 不报错）。
    """
    emitted = _backend_emitted_types()
    assert emitted == set(BACKEND_SSE_EVENT_TYPES), (
        "后端下发的 SSE 事件类型与契约快照不一致:\n"
        f"  实际下发: {sorted(emitted)}\n"
        f"  快照    : {sorted(BACKEND_SSE_EVENT_TYPES)}\n"
        "  ⇒ 契约变了。必须**显式**更新本快照**并**检查前端处理面"
        "（前端在 chatSseReducer.ts / chat.ts 里按事件类型分派）。"
    )


# ============================================================
# R2: 前端不许有死分支
# ============================================================


def test_frontend_handles_only_event_types_the_backend_emits():
    """⭐ 本守卫的主判据：前端处理面 ⊆ 后端下发面。"""
    frontend_types = _frontend_handled_types()
    backend_types = _backend_emitted_types()
    dead = _dead_branches(frontend_types, backend_types)
    assert not dead, (
        f"前端处理了后端**从不下发**的事件类型（死分支）: {dead}\n"
        "  ⇒ 这类分支永远不会触发 ⇒ 照着它写的测试与界面都是幻觉。\n"
        "  ⇒ 要么删掉分支，要么让后端真的下发（那就是契约变更，须显式做）。"
    )


# ============================================================
# R3: 退役类型不许复活
# ============================================================


def test_retired_event_types_are_not_handled_by_the_frontend():
    """`role` / `employee` / `safety` 是**退役**的事件类型。"""
    frontend_types = _frontend_handled_types()
    revived = sorted(frontend_types & set(RETIRED_SSE_EVENT_TYPES))
    assert not revived, (
        f"退役的 SSE 事件类型又出现在前端处理面: {revived}\n"
        "  ⇒ 后端从不下发它们（切片 1 换掉旧编排时一并退役）。\n"
        "  ⇒ 要么删掉分支，要么**显式**恢复后端下发（那是一次契约变更）。"
    )


# ============================================================
# R4: 扫描面自检（防"扫错文件 = 永远绿"）
# ============================================================


def test_scan_surface_is_real():
    """两个集合都必须**真的扫到了东西**，且前端处理面含核心类型。"""
    emitted = _backend_emitted_types()
    assert len(emitted) >= 10, (
        f"后端只扫到 {len(emitted)} 种事件类型（{sorted(emitted)}）⇒ "
        "扫描面大概率扫错了 ⇒ 下面的判据会永远绿"
    )

    frontend_types = _frontend_handled_types()
    assert frontend_types, (
        "前端一个事件类型都没扫到 ⇒ 扫描面扫错了文件 ⇒ 判据会永远绿"
    )
    missing = sorted(CORE_SSE_EVENT_TYPES - frontend_types)
    assert not missing, (
        f"前端处理面缺核心事件类型 {missing} ⇒ 扫描面扫错了文件 "
        "（或前端真的不处理它们 ⇒ 那也该显式说明）"
    )


# ============================================================
# R5: 反向自检（判据本体必须能报出问题）
# ============================================================


def test_dead_branch_detector_actually_reports():
    """⭐ 判据本体必须**能报出**死分支 —— 否则 R2 是"永远绿"的许愿。"""
    backend = {"token", "done"}
    clean = _dead_branches({"token", "done"}, backend)
    assert clean == [], f"没有死分支时判据却报了 {clean}"

    dirty = _dead_branches({"token", "ghost", "role"}, backend)
    assert dirty == ["ghost", "role"], (
        f"判据没能报出死分支（实际报了 {dirty}）⇒ 判据本体失效 ⇒ "
        "R2 那条守卫是装饰"
    )


# ============================================================
# R6: 事件类型分派面不许长出第三个文件
# ============================================================


def test_event_dispatch_surface_has_not_grown():
    """`switch (data.type)` 只允许出现在那两个文件里。

    ⚠️ 防的是"新增一个文件处理事件类型 ⇒ 本守卫扫不到 ⇒ 死分支复活"。
    """
    offenders: list[str] = []
    for path in FRONTEND_ROOT.joinpath("src").rglob("*"):
        if path.suffix not in {".ts", ".tsx"}:
            continue
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if _SWITCH_RE.search(text):
            rel = path.relative_to(FRONTEND_ROOT).as_posix()
            if rel not in FRONTEND_DISPATCH_FILES:
                offenders.append(rel)
    assert not offenders, (
        f"这些文件在按事件类型分派，但不在本守卫的扫描面里: {offenders}\n"
        "  ⇒ 前端事件处理面长出了第三个文件 ⇒ 本守卫会漏判。\n"
        "  ⇒ 要么把文件加进 FRONTEND_DISPATCH_FILES，要么把分派收回那两个文件。"
    )


if __name__ == "__main__":  # pragma: no cover - 手动自检入口
    print("后端下发:", sorted(_backend_emitted_types()))
    print("前端处理:", sorted(_frontend_handled_types()))
    print("死分支  :", _dead_branches(_frontend_handled_types(), _backend_emitted_types()))
    sys.exit(0)
