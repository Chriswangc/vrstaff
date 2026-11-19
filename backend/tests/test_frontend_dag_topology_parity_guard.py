"""
============================================================
守卫: 前端 DAG 投影与后端真图**同源**（PRD F-04-b · 2026-11-19 UX-v4）
============================================================

⭐ 守的是什么:
  `frontend/src/components/pages/dagTopology.ts` 是后端建图节点的**前端投影**。
  此前两者之间只有一条间接链路（.mmd dump + `tests/dagTopologySync.test.ts`
  比对 dump 文件），而 dump 文件本身是**一次性产物** ⇒ 后端加了节点、
  忘了重导 dump 时，前端投影会**静默过期**，没有任何东西变红。

  真实代价（PRD F-04 的证据行）：
    · README 写「18 节点」，真图 22 个节点（20 真节点 + 2 入口标记）；
    · 编排页标题写「真实 22 节点快照」，而 22 里有 2 个是 `__start__`/`__end__`
      入口标记 ⇒ 真节点只有 20。

  ⇒ 本守卫直接把**后端运行时那张图**的节点集合与**前端投影**的节点集合
    对账，差集必须为空。

⭐ 口径（必须与前端一致，否则守卫会说谎）:
  · **入口标记**：`__start__` / `__end__` —— LangGraph 画图时自动加的，
    不是业务节点 ⇒ 两边都**排除**后再比；
  · **真节点**：后端 `build_supervisor_graph()` 出来的业务节点集合，
    与前端 `DAG_NODES` 里 `type !== 'entry'` 的那一部分。

⭐⭐ 为什么判据要**能报出问题**（反向自检）:
  仓库纪律: 「守卫必须证明自己能红」。所以下面有一条用例**故意**往
  前端节点集合里塞一个不存在的节点 ⇒ 必须被报出来。
  ⇒ 否则「差集为空」可能只是因为**解析器失明**（什么都没读出来 ⇒ 空集恒等）。
"""

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent

DAG_TOPOLOGY_TS = REPO_ROOT / "frontend" / "src" / "components" / "pages" / "dagTopology.ts"

#: LangGraph 自动加的入口/出口标记 —— **不是**业务节点。
ENTRY_MARKERS = frozenset({"__start__", "__end__"})

#: 前端 dagTopology.ts 里节点定义的形状: `{ id: 'xxx', label: ... }`
#: ⚠️ 只匹配 `id:` —— 边用的是 `from:` / `to:` ⇒ 不会误抓。
_NODE_ID_RE = re.compile(r"\bid:\s*'([^']+)'")


def _frontend_node_ids() -> set[str]:
    """从前端投影里抽出节点 id 集合。"""
    text = DAG_TOPOLOGY_TS.read_text(encoding="utf-8")
    return set(_NODE_ID_RE.findall(text))


def _backend_node_ids() -> set[str]:
    """从**运行时**那张图里抽出业务节点 id 集合（不含入口标记）。"""
    from app.graph.supervisor import build_supervisor_graph

    nodes = build_supervisor_graph().get_graph().nodes
    return {name for name in nodes if name not in ENTRY_MARKERS}


def parity_problems(backend_nodes: set[str], frontend_nodes: set[str]) -> list[str]:
    """两边节点的差集 —— 空 = 同源。"""
    problems: list[str] = []
    only_backend = sorted(backend_nodes - frontend_nodes)
    only_frontend = sorted(frontend_nodes - backend_nodes)
    if only_backend:
        problems.append(
            "后端有、前端投影没有的节点: " + ", ".join(only_backend)
            + " ⇒ 前端画布少画了这些节点（重导 dagTopology.ts）"
        )
    if only_frontend:
        problems.append(
            "前端投影有、后端真图没有的节点: " + ", ".join(only_frontend)
            + " ⇒ 前端在画不存在的节点（重导 dagTopology.ts）"
        )
    return problems


# ============================================================
# 判据本身必须能报出问题（反向自检）
# ============================================================


def test_parity_checker_detects_a_phantom_frontend_node():
    """前端多一个不存在的节点 ⇒ 必须被报出来。"""
    problems = parity_problems({"a"}, {"a", "phantom"})
    assert problems, "多出来的节点必须被报出来"
    assert any("phantom" in p for p in problems), problems


def test_parity_checker_detects_a_missing_frontend_node():
    """前端少一个节点 ⇒ 必须被报出来。"""
    problems = parity_problems({"a", "b"}, {"a"})
    assert problems, "少掉的节点必须被报出来"
    assert any("b" in p for p in problems), problems


def test_parity_checker_is_quiet_on_identical_sets():
    """两边一样 ⇒ 不得报任何问题（守卫不能永远在喊）。"""
    assert parity_problems({"a", "b"}, {"a", "b"}) == []


# ============================================================
# 真清单
# ============================================================


def test_frontend_dag_topology_is_in_sync_with_the_real_graph():
    """⭐⭐⭐ 前端 DAG 投影与后端真图的节点集合**差集为空**（PRD F-04-b）。"""
    frontend = _frontend_node_ids() - ENTRY_MARKERS
    backend = _backend_node_ids()

    # ⭐ 前置: 两侧都读到了东西 —— 空集恒等 ⇒ 守卫会假绿
    assert backend, "后端真图一个节点都没有 ⇒ 解析失明"
    assert frontend, "前端投影一个节点都没读到 ⇒ 解析失明"

    problems = parity_problems(backend, frontend)
    assert not problems, (
        "前端 DAG 投影与后端真图**不同源**:\n  - "
        + "\n  - ".join(problems)
        + "\n修法: cd backend && python -m scripts.dev.dump_supervisor_topology "
        "重导 .mmd, 再把新拓扑投影进 frontend/src/components/pages/dagTopology.ts"
    )


def test_real_node_count_is_twenty_and_entry_markers_are_two():
    """⭐⭐ 口径钉死: 真节点 20 个 + 入口标记 2 个 = 画布上 22 个。

    ⭐ 这是 PRD F-04 的验收口径（「节点数改 20（真节点），并注明画布含 2 个入口标记」）
      —— 口径一变，README / 编排页标题 / 本守卫要一起改，不能各说各的。
    """
    backend = _backend_node_ids()
    frontend = _frontend_node_ids()
    assert len(backend) == 20, f"后端真节点数是 {len(backend)}，预期 20 —— 拓扑变了要一起改口径"
    assert len(frontend) == 22, f"前端投影节点数是 {len(frontend)}，预期 22（20 真节点 + 2 入口标记）"
    assert len(frontend & ENTRY_MARKERS) == 2, "入口标记应当正好 2 个（__start__ / __end__）"
