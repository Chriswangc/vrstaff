"""守卫: 前端 DAG 投影必须等于**运行期真图**（批次 8-G）。

================================================================
背景 (2026-10-29, 批次 8-E §23 记录的事故 + 8-G 实测)
================================================================
    2026-10-26 新增第 7 岗 ``front_desk_employee`` 后**没人重导** ⇒
    编排画布少一个员工节点、页面写着「20 节点」⇒ **没有任何测试变红**。

    8-E 的修法是「重投影 + 加一条 ``.ts ↔ .mmd`` 的机械比对」——
    它堵住了「**投影写错了**」，却**没堵住「投影没重导」**，
    而后者正是它要守的那件事。

    ⇒ 原因很简单: 那条守卫比的是**两个静态文件**
      （``dagTopology.ts`` 与 ``langgraph-supervisor-topology-*.mmd``）,
      **两个都会跟着代码一起"保持不变"** ——
      真图变了而没人重导, 它俩**照样互相一致**, 守卫全绿。
      而 ``dump_supervisor_topology.py`` **没有任何测试碰它**。

================================================================
本守卫补的是那条缺失的链
================================================================
    运行期真图 (``build_supervisor_graph().get_graph()``)
        ↓ **本守卫**
    frontend/src/components/pages/dagTopology.ts (前端投影)

    与 ``frontend/tests/dagTopologySync.test.ts`` 的 ``.ts ↔ .mmd`` 合起来,
    整条链才闭合:

        运行期真图 →(本守卫)→ .ts →(dagTopologySync)→ .mmd
                    →(test_docs_match_code)→ AGENTS.md

⭐ 断言的是**集合相等**, 不是"数量相等" ——
   少一个节点 + 多一个假节点, 数量照样相等。
"""

from __future__ import annotations

import re

#: 前端投影里的节点行: ``{ id: 'safety_compliance', ... }``
_NODE_RE = re.compile(r"^\s*\{ id: '([^']+)'")

#: 前端投影里的边行: ``{ from: 'x', to: 'y'[, main: true] }``
#:
#: ⭐ ``main: true`` 表示**固定边**（与 .mmd 里的 ``-->`` 对应）,
#:   缺省则表示**条件边**（``.mmd`` 里的 ``-.->``）。
_EDGE_RE = re.compile(r"^\s*\{ from: '([^']+)', to: '([^']+)'(, main: true)?")


def _projection_path():
    from app.evaluation.paths import repo_root

    return (
        repo_root()
        / "frontend"
        / "src"
        / "components"
        / "pages"
        / "dagTopology.ts"
    )


def _parse_projection() -> tuple[set[str], set[tuple[str, str, bool]]]:
    """从前端投影里解析出 (节点集, 边集)。

    边集的三元组是 ``(from, to, conditional)`` —— 与运行期真图**同口径**,
    免得两边各用一套"主链/条件"的定义, 比对时对不上。
    """
    src = _projection_path().read_text(encoding="utf-8")
    nodes: set[str] = set()
    edges: set[tuple[str, str, bool]] = set()
    for line in src.splitlines():
        m = _NODE_RE.match(line)
        if m:
            nodes.add(m.group(1))
            continue
        m = _EDGE_RE.match(line)
        if m:
            # 写了 main: true ⇒ 固定边 ⇒ conditional=False
            edges.add((m.group(1), m.group(2), not bool(m.group(3))))
    return nodes, edges


def _live_topology() -> tuple[set[str], set[tuple[str, str, bool]]]:
    """运行期真图的 (节点集, 边集) —— **建出来**, 不读源码印象。"""
    from app.graph.supervisor import build_supervisor_graph

    draw = build_supervisor_graph().get_graph()
    nodes = set(draw.nodes.keys())
    edges: set[tuple[str, str, bool]] = set()
    for e in draw.edges:
        edges.add((e.source, e.target, bool(getattr(e, "conditional", False))))
    return nodes, edges


class TestDagCanvasMatchesLiveGraph:
    def test_projection_parser_actually_reads_something(self):
        """⭐ 守卫自身不能失明（解析器写坏了 ⇒ 一条都匹配不到 ⇒ 全绿）。

        这与本项目反复吃过的亏同形:
        一条正则守卫因为拼错常量名而永远匹配不到, 于是它守的东西早就坏了它也不响。
        """
        nodes, edges = _parse_projection()
        assert len(nodes) >= 20, f"只解析出 {len(nodes)} 个节点 —— 解析器失明了"
        assert len(edges) >= 50, f"只解析出 {len(edges)} 条边 —— 解析器失明了"

    def test_node_set_matches_live_graph(self):
        """投影的节点集合必须与运行期真图**完全一致**。"""
        live_nodes, _ = _live_topology()
        proj_nodes, _ = _parse_projection()

        missing = sorted(live_nodes - proj_nodes)
        extra = sorted(proj_nodes - live_nodes)
        assert not missing, (
            f"画布少了这些节点（真图里有、投影里没有）: {missing} —— "
            f"需要重跑 backend/scripts/dev/dump_supervisor_topology.py 并重新投影"
        )
        assert not extra, (
            f"画布多了这些节点（投影里有、真图里没有）: {extra} —— "
            f"投影已经过期, 请重跑 dump 脚本重新投影"
        )

    def test_edge_set_matches_live_graph(self):
        """投影的边集合（含固定/条件之分）必须与运行期真图**完全一致**。"""
        _, live_edges = _live_topology()
        _, proj_edges = _parse_projection()

        missing = sorted(live_edges - proj_edges)
        extra = sorted(proj_edges - live_edges)
        assert not missing, (
            f"画布少了这些边（真图里有、投影里没有）: {missing} —— 请重跑 dump 脚本重新投影"
        )
        assert not extra, (
            f"画布多了这些边（投影里有、真图里没有）: {extra} —— 投影已经过期"
        )

    def test_main_vs_conditional_classification_matches(self):
        """⭐ 「主链 vs 条件」的分类也要一致 —— 分类错了, 图例就在骗人。

        主链边的判据: 固定边（``main: true``）⇒ 运行期 ``conditional == False``。
        """
        _, live_edges = _live_topology()
        _, proj_edges = _parse_projection()

        live_fixed = {(f, t) for f, t, c in live_edges if not c}
        proj_fixed = {(f, t) for f, t, c in proj_edges if not c}

        assert live_fixed == proj_fixed, (
            "主链边的分类与真图不一致 —— 图例的「主链路」会指错边: "
            f"真图固定边 {sorted(live_fixed - proj_fixed)} 多/少, "
            f"投影固定边 {sorted(proj_fixed - live_fixed)} 多/少"
        )
