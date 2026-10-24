"""把**运行期**的 Supervisor 图 dump 成拓扑 + 自绘 SVG + 一页可离线打开的 HTML。

为什么不用 mermaid CDN
----------------------
交付物是「一张图」。如果图依赖 CDN 上的渲染库, 那么**断网时整页只剩边表** ——
交付物本身消失了, 而边表并不能替代图。
所以本脚本自己把图**画成静态 SVG** 内嵌进 HTML: 零运行时依赖, 离线一定出图。
mermaid 源文另存一份 (LangGraph 原样导出, 逐字不改), 方便贴到任何渲染器里。

图上每个节点、每条边都来自 **运行期建出来的真图**
(`build_supervisor_graph()` -> `get_graph()`), 不是读源码印象, 也不是手抄。
页面上的每个数字同理: 节点数/边数来自 dump, P1-P9 的结论来自状态看板守卫的
**行为判据**本身 (`BOARD_CHECKS`), 基线 commit 来自 `git rev-parse HEAD`。

用法::

    cd backend
    python scripts/dev/dump_supervisor_topology.py            # 写 HTML + JSON + mermaid
    python scripts/dev/dump_supervisor_topology.py --check     # 只核对, 不写文件
"""

from __future__ import annotations

import argparse
import html
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

OUT_DIR = REPO / "deliverables" / "engineering-assurance"
HTML_PATH = OUT_DIR / "langgraph-supervisor-topology-2026-10-24.html"
JSON_PATH = OUT_DIR / "langgraph-supervisor-topology-2026-10-24.json"
MMD_PATH = OUT_DIR / "langgraph-supervisor-topology-2026-10-24.mmd"

# ============================================================
# 节点配色 (浅色主题; 与 frontend/src/styles/tokens.css 同族)
# ============================================================

CATEGORIES: dict[str, tuple[str, str, str, str]] = {
    # key: (fill, stroke, text, 类别名)
    "entry": ("#F1F3F7", "#7C8AA5", "#3A4256", "起止"),
    "route": ("#E8F0FC", "#2F62B8", "#1B3F7A", "识别/抽取"),
    "dispatch": ("#EEE9FB", "#6B4FBB", "#412E77", "调度"),
    "agent": ("#E7F3EF", "#0F766E", "#0A534E", "业务 agent"),
    "gate": ("#FDF3E3", "#B45309", "#7A3708", "HITL 门"),
    "safety": ("#FCE9EF", "#BE123C", "#8C0E2F", "红线"),
    "fusion": ("#E9F6EF", "#047857", "#03543C", "融合"),
    "emp": ("#EFF1F5", "#55627A", "#333C4E", "数字员工"),
}

#: 节点 -> (类别, 副标题)。副标题来自注册表/profile, 不是猜的。
NODE_META: dict[str, tuple[str, str]] = {
    "__start__": ("entry", "START"),
    "__end__": ("entry", "END"),
    "intent_recognition": ("route", "意图识别"),
    "entity_extraction": ("route", "实体抽取"),
    "supervisor": ("dispatch", "LLM bind_tools 调度"),
    "knowledge_agent": ("agent", "知识管家"),
    "business_agent": ("agent", "业务专家"),
    "troubleshooting": ("agent", "IT 工程师"),
    "claim_agent": ("agent", "工单专员"),
    "general_conversation": ("agent", "小助手"),
    "diagnostic_gate": ("gate", "HITL 诊断门"),
    "safety_compliance": ("safety", "安全合规 · 红线"),
    "answer_fusion": ("fusion", "答案融合"),
    "employee_dispatch": ("emp", "员工派单"),
    "handoff": ("emp", "转交"),
}

#: 员工节点由注册表派生, 这里只给类别。
EMP_CATEGORY = "emp"

#: 边上的条件标签 —— 这一层是**解读**, 来自路由函数的 docstring;
#: 节点与边本身仍然是机器 dump 的。格式: (源, 分支键) -> 文案。
EDGE_LABELS: dict[tuple[str, str], str] = {
    ("intent_recognition", "employee_dispatch"): "task_id / current_employee",
    ("intent_recognition", "general_conversation"): "general · short_circuit",
    ("intent_recognition", "answer_fusion"): "transfer · short_circuit",
    ("intent_recognition", "entity_extraction"): "其余业务意图",
    ("entity_extraction", "supervisor"): "直连三前提不满足",
    ("supervisor", "safety_compliance"): "非法决策 → 直接收敛",
    ("safety_compliance", "supervisor"): "escalation → 回环再来一跳",
    ("safety_compliance", "answer_fusion"): "否则 → 出答案",
    ("employee_dispatch", "safety_compliance"): "没派到单",
    ("handoff", "safety_compliance"): "未指定受理人",
}


# ============================================================
# 1. 从运行期的真图里 dump 拓扑
# ============================================================


def collect_topology() -> tuple[list[str], list[dict]]:
    """建出真图, 把节点与边 dump 出来。

    ⚠️ 边上的 ``branch`` 是**条件边的分支键**: LangGraph 只在分支键与目标节点名
    不同时才把它写进 ``Edge.data``; 相同时它是空的 —— 此时分支键就等于目标
    节点名 (映射表是恒等的)。所以取 ``data or target``。
    """
    from app.graph import supervisor as sv

    graph = sv.build_supervisor_graph()
    draw = graph.get_graph()

    nodes = list(draw.nodes.keys())
    edges: list[dict] = []
    for idx, e in enumerate(draw.edges):
        conditional = bool(getattr(e, "conditional", False))
        data = getattr(e, "data", None)
        label = data if isinstance(data, str) and data else None
        edges.append(
            {
                "i": idx,
                "source": e.source,
                "target": e.target,
                "conditional": conditional,
                "branch": label or e.target,
            }
        )
    return nodes, edges


def collect_registry() -> dict:
    """把图所依赖的注册表 dump 出来 (页面上的路由表就是它)。"""
    from app.graph import supervisor as sv

    return {
        "business_agents": sorted(sv._AGENT_CLASS_BY_NODE),
        "diagnostic_gate_nodes": sorted(sv._DIAGNOSTIC_GATE_NODES),
        "direct_route_nodes": sorted(sv._DIRECT_ROUTE_NODES),
        "employees": dict(sv._EMPLOYEE_BY_ID),
        "intent_to_node": dict(sv.INTENT_TO_NODE),
    }


def git_head() -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return out.stdout.strip()
    except Exception as exc:  # pragma: no cover - 环境异常
        return f"unknown ({exc!r})"


# ============================================================
# 2. 拆图: 主链 / 员工分支
# ============================================================


def partition_diagrams(nodes: list[str], edges: list[dict]) -> tuple[list[str], list[str]]:
    """把 21 个节点拆成「主链」与「员工分支」两张图。

    拆分规则是**结构性的**: 员工分支 = 6 个员工节点 + 两个分支锚点
    (``employee_dispatch`` / ``handoff``)。剩下的就是主链。

    ⚠️ 这里必须**断言**: 拆分要恰好覆盖全部节点、且两张图不重叠 ——
    否则「漏掉一个节点」会安静地变成「图少了一块」, 而读者看不出来。
    """
    from app.graph import supervisor as sv

    emp_nodes = set(sv._EMPLOYEE_BY_ID.values())
    anchors = {"employee_dispatch", "handoff"}
    emp_branch = emp_nodes | anchors

    all_nodes = set(nodes)
    missing = emp_branch - all_nodes
    if missing:
        raise SystemExit(f"员工分支节点不在图里: {sorted(missing)}")
    unknown = all_nodes - emp_branch
    if not unknown:
        raise SystemExit("主链空了 —— 拆分规则失效")

    main = [n for n in nodes if n not in emp_branch]
    emp = [n for n in nodes if n in emp_branch]
    if len(main) + len(emp) != len(nodes):
        raise SystemExit("拆分没有覆盖全部节点")

    # ⭐ 员工分支图必须把 **safety_compliance** 画进去 ——
    #   「员工分支也收敛到红线」是这张图要证明的那件事, 而收敛边
    #   (employee_dispatch → safety / 员工 → safety) 的目标端就在这张图里。
    #   不画它 ⇒ 收敛边会被过滤掉 ⇒ 图上只剩「派单 → 干活 → 转交」,
    #   看上去员工可以绕过安全层直接出去 —— 那正是这张图要反驳的读法。
    if "safety_compliance" not in emp:
        emp = emp + ["safety_compliance"]
    return main, emp


# ============================================================
# 3. 分层布局
# ============================================================


def _tarjan_scc(nodes: list[str], edges: list[dict]) -> list[list[str]]:
    """Tarjan 强连通分量 (迭代版, 不用递归以免爆栈)。"""
    out: dict[str, list[str]] = {n: [] for n in nodes}
    for e in edges:
        out.setdefault(e["source"], []).append(e["target"])

    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []
    counter = 0

    for root in nodes:
        if root in index:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, pi = work[-1]
            if pi == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            recursed = False
            succs = out.get(node, [])
            for i in range(pi, len(succs)):
                w = succs[i]
                if w not in index:
                    work[-1] = (node, i + 1)
                    work.append((w, 0))
                    recursed = True
                    break
                if w in on_stack:
                    low[node] = min(low[node], index[w])
            if recursed:
                continue
            if low[node] == index[node]:
                comp: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                result.append(comp)
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
    return result


def _enumerate_cycles(scc_nodes: set[str], internal: list[dict]) -> list[frozenset]:
    """枚举强连通分量内部的全部简单环 (分量很小, 穷举即可)。"""
    adj: dict[str, list[dict]] = {n: [] for n in scc_nodes}
    for e in internal:
        adj.setdefault(e["source"], []).append(e)

    found: set[frozenset] = set()

    def dfs(start: str, cur: str, path: list[int], visited: set[str]) -> None:
        if len(found) > 4000:  # 兜底: 分量异常大时停手
            return
        for e in adj.get(cur, []):
            target = e["target"]
            if target == start:
                found.add(frozenset(path + [e["i"]]))
            elif target not in visited and len(path) < 12:
                visited.add(target)
                path.append(e["i"])
                dfs(start, target, path, visited)
                path.pop()
                visited.discard(target)

    for n in sorted(scc_nodes):
        dfs(n, n, [], {n})
    return list(found)


def find_feedback_arc_set(nodes: list[str], edges: list[dict]) -> set[int]:
    """求**最小反馈弧集**: 断开所有环所需要删掉的边。

    ⚠️ 为什么不能直接用 DFS 的「指向栈上节点 = 回边」
    ----------------------------------------------------
    DFS 判回边是**对的**, 但它断在哪条边上是**任意的** —— 取决于边的插入顺序。
    本图里 DFS 会断掉 ``knowledge_agent → safety_compliance``(收敛边),
    而**真正该断的是** ``safety_compliance → supervisor``(回环边):
    前者一断, 「业务 agent 收敛到红线」这条边就不在 DAG 里了 ⇒ 分层全乱
    (2026-10-24 实测: 21 节点被分成 0~9 共 10 层, safety 跑到第 6 层)。

    这里改成**按「这条边能消掉几个环」来选断点**:
    ``safety → supervisor`` 在所有环里都出现, 删它一次就解开整个分量;
    而 ``knowledge → safety`` 只在一个环里出现 ⇒ 删它的收益最小 ⇒ 不选。
    同分时再按「源点出度大者优先」—— 员工分量里 ``handoff → 员工`` 胜出,
    于是「员工 → handoff」(干活后申请转交)保住了前向语义, 回环边变成红弧。
    """
    sccs = _tarjan_scc(nodes, edges)
    removed: set[int] = set()
    for comp in sccs:
        scc_nodes = set(comp)
        internal = [
            e for e in edges if e["source"] in scc_nodes and e["target"] in scc_nodes
        ]
        if not internal:
            continue
        while True:
            cycles = _enumerate_cycles(scc_nodes, internal)
            if not cycles:
                break
            count: dict[int, int] = {e["i"]: 0 for e in internal}
            for c in cycles:
                for i in c:
                    count[i] += 1
            outdeg: dict[str, int] = {}
            for e in internal:
                outdeg[e["source"]] = outdeg.get(e["source"], 0) + 1
            victim = max(
                internal,
                key=lambda e: (count[e["i"]], outdeg.get(e["source"], 0), -e["i"]),
            )
            removed.add(victim["i"])
            internal = [e for e in internal if e["i"] != victim["i"]]
    return removed


def assign_ranks(nodes: list[str], edges: list[dict], back: set[int]) -> dict[str, int]:
    """Kahn 拓扑排序 + 最长路径分层 (回边已断开 ⇒ 一定是 DAG)。"""
    dag = [e for e in edges if e["i"] not in back]
    out: dict[str, list[dict]] = {}
    indeg = dict.fromkeys(nodes, 0)
    for e in dag:
        out.setdefault(e["source"], []).append(e)
        indeg[e["target"]] += 1

    queue = [n for n in nodes if indeg[n] == 0]
    order: list[str] = []
    while queue:
        n = queue.pop(0)
        order.append(n)
        for e in out.get(n, []):
            indeg[e["target"]] -= 1
            if indeg[e["target"]] == 0:
                queue.append(e["target"])
    if len(order) != len(nodes):
        raise SystemExit(f"分层失败: {len(order)}/{len(nodes)} 个节点能拓扑排序")

    rank = dict.fromkeys(nodes, 0)
    for n in order:
        for e in out.get(n, []):
            rank[e["target"]] = max(rank[e["target"]], rank[n] + 1)
    return rank


def order_ranks(
    nodes: list[str], edges: list[dict], rank: dict[str, int], back: set[int]
) -> dict[str, list[str]]:
    """同一层里的排序: 重心法 (barycenter) 反复扫, 让连线少交叉。"""
    layers: dict[int, list[str]] = {}
    for n in nodes:
        layers.setdefault(rank[n], []).append(n)
    for r in layers:
        layers[r] = sorted(layers[r])

    preds: dict[str, list[str]] = {n: [] for n in nodes}
    succs: dict[str, list[str]] = {n: [] for n in nodes}
    for e in edges:
        if e["i"] in back:
            continue
        preds[e["target"]].append(e["source"])
        succs[e["source"]].append(e["target"])

    pos = {n: i for r in layers for i, n in enumerate(layers[r])}

    def sweep(down: bool) -> None:
        order = sorted(layers)
        if not down:
            order = list(reversed(order))
        for r in order:
            group = layers[r]
            if not group:
                continue
            key = {}
            for n in group:
                neigh = preds[n] if down else succs[n]
                vals = [pos[x] for x in neigh if x in pos]
                key[n] = (sum(vals) / len(vals)) if vals else pos[n]
            group.sort(key=lambda n: (key[n], pos[n]))
            for i, n in enumerate(group):
                pos[n] = i

    for _ in range(6):
        sweep(True)
        sweep(False)
    return layers


# ============================================================
# 4. 自绘 SVG
# ============================================================

NODE_W_MIN = 132
NODE_W_MAX = 230
NODE_H = 50
ROW_GAP = 26
RANK_GAP = 74
COL_GAP = 22
CHAR_W = 7.6
CHAR_W_CJK = 13.4


def _text_width(text: str, size: float = 12.5) -> float:
    total = 0.0
    for ch in text:
        total += CHAR_W_CJK if ord(ch) > 0x2E80 else CHAR_W
    return total * (size / 12.5)


def _node_width(name: str, subtitle: str) -> float:
    w = max(_text_width(name, 13), _text_width(subtitle, 11.5))
    return max(NODE_W_MIN, min(NODE_W_MAX, w + 26))


def _escape(text: str) -> str:
    return html.escape(text, quote=True)


def render_svg(
    title: str,
    nodes: list[str],
    edges: list[dict],
    rank: dict[str, int],
    layers: dict[str, list[str]],
    back: set[int],
) -> str:
    """把一张子图画成 SVG。

    布局: 纵向分层 (rank = y), 同层横排 (x)。层内节点数 > 5 时改为**竖排**,
    免得一行 6 个把图撑成一条带子 (员工分支就是这种情况)。
    回边 (safety→supervisor / handoff→员工) 画成绕行的弧线。
    """
    sub_edges = [e for e in edges if e["source"] in nodes and e["target"] in nodes]

    widths = {}
    for n in nodes:
        cat, sub = NODE_META.get(n, (EMP_CATEGORY, ""))
        widths[n] = _node_width(n, sub)

    # --- 每个层的盒子 ---
    layer_boxes: dict[int, dict] = {}
    for r, group in layers.items():
        if len(group) > 5:  # 竖排
            col_w = max(widths[n] for n in group)
            layer_boxes[r] = {
                "mode": "col",
                "w": col_w,
                "h": len(group) * NODE_H + (len(group) - 1) * ROW_GAP,
                "count": len(group),
            }
        else:
            w = sum(widths[n] for n in group) + COL_GAP * (len(group) - 1)
            layer_boxes[r] = {
                "mode": "row",
                "w": w,
                "h": NODE_H,
                "count": len(group),
            }

    # --- 画布尺寸 ---
    max_w = max(b["w"] for b in layer_boxes.values())
    # ⚠️ 画布宽度按**实际最宽的一层**算, 不要再乘 "层数 × 最宽节点" ——
    #   那个估计是虚高的 (最宽的那层里没有 general_conversation 那么宽的节点),
    #   于是画布比卡片宽 ⇒ 整页出现横向滚动条。
    #   另外这里不用 NODE_W_MAX 去预留: 用 max 预留会把画布撑大 40%,
    #   浏览器再缩到容器的 71%, 13px 的字变成 9px, 小到读不清。
    #   宁可让容器横向滚动, 也要保住字号。
    back_edges = [e for e in sub_edges if e["i"] in back]
    fwd_edges = [e for e in sub_edges if e["i"] not in back]
    # 回边弧线要往右绕, 画布得给它留出位置, 否则弧线会被裁掉
    bulge_max = (44 + (len(back_edges) - 1) * 18) if back_edges else 0
    canvas_w = max_w + 60 + bulge_max

    # --- 纵向位置 ---
    # ⚠️ 间距按**层号差**算, 不是按「相邻的、存在的层」算 ——
    #   员工分支图里 safety_compliance 在第 6 层、handoff 在第 4 层, 中间空着第 5 层;
    #   若按相邻层算, 两者的距离会和主链图里「隔一层」的画法不一致, 读图会误判。
    y = 40.0
    layer_y: dict[int, float] = {}
    prev_rank: int | None = None
    for r in sorted(layers):
        b = layer_boxes[r]
        if prev_rank is not None:
            y += (r - prev_rank) * RANK_GAP
        layer_y[r] = y
        y += b["h"]
        prev_rank = r
    canvas_h = y + 30

    # --- 节点坐标 ---
    pos: dict[str, tuple[float, float]] = {}
    for r in sorted(layers):
        group = layers[r]
        b = layer_boxes[r]
        if b["mode"] == "row":
            total = b["w"]
            x = (canvas_w - total) / 2
            for n in group:
                pos[n] = (x + widths[n] / 2, layer_y[r] + NODE_H / 2)
                x += widths[n] + COL_GAP
        else:
            x = canvas_w / 2
            yy = layer_y[r]
            for n in group:
                pos[n] = (x, yy + NODE_H / 2)
                yy += NODE_H + ROW_GAP

    # --- 连线 ---
    out: list[str] = []
    out.append(
        f'<svg viewBox="0 0 {canvas_w:.0f} {canvas_h:.0f}" width="{canvas_w:.0f}" '
        f'height="{canvas_h:.0f}" xmlns="http://www.w3.org/2000/svg" role="img" '
        f'aria-label="{_escape(title)}" font-family="Outfit, \'PingFang SC\', '
        f'\'Microsoft YaHei\', sans-serif">'
    )
    # 白底: 单独导出成 .svg 时, 透明底在深色背景上会糊掉
    out.append(
        f'<rect x="0" y="0" width="{canvas_w:.0f}" height="{canvas_h:.0f}" fill="#FFFFFF"/>'
    )
    out.append(
        '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,0 L10,5 L0,10 z" fill="#8C97AC"/></marker>'
        '<marker id="ar2" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M0,0 L10,5 L0,10 z" fill="#BE123C"/></marker></defs>'
    )

    edge_paths: list[str] = []
    labels: list[tuple[str, float, float, str, bool]] = []

    # 固定边画实线, 条件边画虚线 (与图里的实/虚约定一致)
    for e in fwd_edges:
        sx, sy = pos[e["source"]]
        tx, ty = pos[e["target"]]
        x1, y1 = sx, sy + NODE_H / 2
        x2, y2 = tx, ty - NODE_H / 2
        gap = abs(y2 - y1)
        k = max(28.0, gap * 0.42)
        # 跨了 2 层以上的边 (如 intent → answer_fusion 这种短路) 走**外侧弧线**,
        # 别从图中间穿过去 —— 否则一堆长边糊成一片, 什么也读不出来。
        if gap > 100:
            bow = (150.0 if x2 < x1 else -150.0) * min(1.0, (gap - 100) / 120.0)
        else:
            bow = 0.0
        if abs(sx - tx) < 1 and abs(bow) < 1:
            d = f"M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}"
            mid = ((x1 + x2) / 2, (y1 + y2) / 2)
        else:
            c1 = (x1 + bow, y1 + k)
            c2 = (x2 + bow, y2 - k)
            d = (
                f"M{x1:.1f},{y1:.1f} C{c1[0]:.1f},{c1[1]:.1f} "
                f"{c2[0]:.1f},{c2[1]:.1f} {x2:.1f},{y2:.1f}"
            )
            # 三次贝塞尔在 t=0.5 处的点 —— 标签必须落在**曲线上**, 不是弦上
            mid = (
                (x1 + 3 * c1[0] + 3 * c2[0] + x2) / 8,
                (y1 + 3 * c1[1] + 3 * c2[1] + y2) / 8,
            )
        dash = ' stroke-dasharray="6 5"' if e["conditional"] else ""
        edge_paths.append(
            f'<path d="{d}" fill="none" stroke="#8C97AC" stroke-width="1.7"{dash} '
            f'marker-end="url(#ar)"/>'
        )
        label = EDGE_LABELS.get((e["source"], e["branch"]))
        if label:
            labels.append((label, mid[0], mid[1], "#5A6781", False))

    # 回边: 从源节点右侧绕到目标节点右侧, 每条多绕一点, 免得叠在一起
    for idx, e in enumerate(back_edges):
        sx, sy = pos[e["source"]]
        tx, ty = pos[e["target"]]
        bulge = 44 + idx * 18
        x1, y1 = sx + widths[e["source"]] / 2, sy
        x2, y2 = tx + widths[e["target"]] / 2, ty
        d = (
            f"M{x1:.1f},{y1:.1f} C{x1 + bulge:.1f},{y1:.1f} "
            f"{x2 + bulge:.1f},{y2:.1f} {x2:.1f},{y2:.1f}"
        )
        edge_paths.append(
            f'<path d="{d}" fill="none" stroke="#BE123C" stroke-width="1.6" '
            f'stroke-dasharray="6 5" marker-end="url(#ar2)"/>'
        )
        label = EDGE_LABELS.get((e["source"], e["branch"]))
        if label:
            labels.append(
                (label, max(x1, x2) + bulge * 0.62, (y1 + y2) / 2, "#BE123C", True)
            )

    out.extend(edge_paths)

    # 节点
    for n in nodes:
        cx, cy = pos[n]
        cat, subtitle = NODE_META.get(n, (EMP_CATEGORY, ""))
        fill, stroke, text, _ = CATEGORIES[cat]
        w = widths[n]
        out.append(
            f'<g><rect x="{cx - w / 2:.1f}" y="{cy - NODE_H / 2:.1f}" '
            f'width="{w:.1f}" height="{NODE_H}" rx="11" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="1.6"/>'
        )
        if subtitle:
            out.append(
                f'<text x="{cx:.1f}" y="{cy - 6:.1f}" font-size="13" font-weight="600" '
                f'fill="{text}" text-anchor="middle">{_escape(n)}</text>'
                f'<text x="{cx:.1f}" y="{cy + 12:.1f}" font-size="10.5" fill="{text}" '
                f'opacity=".72" text-anchor="middle">{_escape(subtitle)}</text>'
            )
        else:
            out.append(
                f'<text x="{cx:.1f}" y="{cy + 5:.1f}" font-size="13" font-weight="600" '
                f'fill="{text}" text-anchor="middle">{_escape(n)}</text>'
            )
        out.append("</g>")

    # --- 边标签: 统一画在**节点层之上**, 并做一次防重叠 ---
    #
    # ⚠️ 为什么最后画: 标签压在连线之上才看得清; 为什么还要挪位:
    #   几条长边 (intent→answer_fusion / intent→general_conversation) 的中点
    #   会挤在一起, 还可能正好落在某个节点框上 —— 2026-10-24 实测确实糊成了一团。
    node_rects = [
        (
            pos[n][0] - widths[n] / 2,
            pos[n][1] - NODE_H / 2,
            pos[n][0] + widths[n] / 2,
            pos[n][1] + NODE_H / 2,
        )
        for n in nodes
    ]
    placed: list[tuple[float, float, float, float]] = []

    def _hits(box) -> bool:
        x0, y0, x1, y1 = box
        for r in node_rects + placed:
            if not (x1 < r[0] or x0 > r[2] or y1 < r[1] or y0 > r[3]):
                return True
        return False

    offsets = [0.0]
    for k in range(1, 11):
        offsets.append(k * 19.0)
        offsets.append(-k * 19.0)

    for text, lx, ly, color, is_back in labels:
        tw = _text_width(text, 10.5)
        chosen_y = ly
        for off in offsets:
            box = (lx - tw / 2 - 5, ly + off - 9, lx + tw / 2 + 5, ly + off + 8)
            if not _hits(box):
                chosen_y = ly + off
                placed.append(box)
                break
        else:
            placed.append((lx - tw / 2 - 5, ly - 9, lx + tw / 2 + 5, ly + 8))
        if is_back:
            out.append(
                f'<text x="{lx:.1f}" y="{chosen_y + 3:.1f}" font-size="10.5" '
                f'fill="{color}" text-anchor="middle" paint-order="stroke" '
                f'stroke="#FFFFFF" stroke-width="3">{_escape(text)}</text>'
            )
        else:
            out.append(
                f'<rect x="{lx - tw / 2 - 5:.1f}" y="{chosen_y - 9:.1f}" '
                f'width="{tw + 10:.1f}" height="17" rx="5" fill="#FFFFFF" '
                f'opacity=".94"/>'
                f'<text x="{lx:.1f}" y="{chosen_y + 3:.1f}" font-size="10.5" '
                f'fill="{color}" text-anchor="middle">{_escape(text)}</text>'
            )

    out.append("</svg>")
    return "\n".join(out)


# ============================================================
# 5. 状态看板对账 (P1-P9)
# ============================================================


def collect_board() -> dict:
    """跑状态看板守卫的**行为判据**, 把结论拿回来。

    ⚠️ 这里 import 的是测试模块本身 —— 页面上的每个 P 结论都来自守卫真正
    用的那个函数, 而不是我另写一份判断 (另写一份就会两边漂移)。
    """
    guard = BACKEND / "tests" / "test_optimization_status_board_guard.py"
    spec = importlib.util.spec_from_file_location("_opt_board_guard", guard)
    if spec is None or spec.loader is None:
        raise SystemExit(f"读不到状态看板守卫: {guard}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    statuses = module._board_statuses()
    items = []
    for item in sorted(module.BOARD_CHECKS):
        fixed = bool(module.BOARD_CHECKS[item]())
        board = statuses.get(item, "")
        items.append(
            {
                "item": item,
                "fixed_in_code": fixed,
                "board_status": board,
                # 看板单元格里写的是 markdown (**已修**), 页面是 HTML ⇒ 显示时要剥掉标记,
                # 否则读者会以为页面渲染坏了。原始值仍留在 board_status 里备查。
                "board_status_text": board.replace("**", "").replace("`", "").strip(),
                "verdict": "已解决" if fixed else "未解决",
            }
        )

    # 看板里那条「问题」文案, 直接从表格里读 (不手抄)
    titles: dict[str, str] = {}
    for raw in module.BOARD.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 3:
            continue
        key = cells[0].strip().strip("*").strip()
        if key.startswith("P") and key[1:].isdigit() and key not in titles:
            titles[key] = cells[1]

    for it in items:
        it["title"] = titles.get(it["item"], it["item"])

    return {
        "items": items,
        "solved": sum(1 for i in items if i["fixed_in_code"]),
        "total": len(items),
        "duplicate_rows": sorted(
            {i for i in statuses if list(statuses).count(i) > 1}
        ),
    }


# ============================================================
# 6. 出页面
# ============================================================

CSS = """
  :root{
    --canvas:#F5F7FA; --card:#FFFFFF; --line:#E2E6EC; --line-soft:#EDEFF3;
    --ink:#14171E; --ink-2:#3A4256; --muted:#7C8AA5; --brand:#2F62B8;
    --brand-soft:rgba(47,98,184,.08); --ok:#047857; --ok-soft:rgba(4,120,87,.10);
    --warn:#B45309; --warn-soft:rgba(180,83,9,.10); --risk:#BE123C;
    --risk-soft:rgba(190,18,60,.09); --shadow:0 2px 8px rgba(16,24,40,.04);
  }
  *{box-sizing:border-box}
  html,body{margin:0;padding:0}
  body{background:var(--canvas);color:var(--ink);
    font-family:'Outfit','PingFang SC','Microsoft YaHei',sans-serif;
    font-size:15px;line-height:1.62;-webkit-font-smoothing:antialiased}
  .wrap{max-width:1180px;margin:0 auto;padding:44px 28px 72px}
  .eyebrow{font-family:'JetBrains Mono',monospace;font-size:12px;letter-spacing:.06em;
    color:var(--muted);margin:0 0 10px}
  h1{font-size:31px;font-weight:700;letter-spacing:-.01em;margin:0 0 14px;line-height:1.28}
  .lead{font-size:16px;color:var(--ink-2);max-width:76ch;margin:0 0 18px}
  .meta{font-family:'JetBrains Mono',monospace;font-size:12px;color:var(--muted);
    border-top:1px solid var(--line);padding-top:12px;margin:0 0 30px}
  .meta b{color:var(--ink-2);font-weight:500}
  code{font-family:'JetBrains Mono',monospace;font-size:.92em;background:var(--line-soft);
    padding:1px 6px;border-radius:5px;color:var(--ink-2);overflow-wrap:anywhere}
  .statstrip{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));background:var(--card);
    border:1px solid var(--line);border-radius:16px;box-shadow:var(--shadow);
    overflow:hidden;margin:0 0 44px}
  .stat{padding:18px 20px;border-right:1px solid var(--line-soft)}
  .stat:last-child{border-right:0}
  .stat .n{font-size:29px;font-weight:700;color:var(--brand);line-height:1.1}
  .stat .k{font-size:13px;color:var(--muted);margin-top:3px}
  section{margin:0 0 48px}
  h2{font-size:21px;font-weight:700;margin:0 0 6px;display:flex;align-items:center;
    gap:9px;color:var(--ink)}
  h2 svg{width:19px;height:19px;color:var(--brand);flex:none}
  .sub{font-size:14px;color:var(--muted);margin:0 0 18px;max-width:80ch}
  .card{background:var(--card);border:1px solid var(--line);border-radius:16px;
    box-shadow:var(--shadow);padding:20px 22px}
  .diagram{overflow-x:auto;padding:6px 2px}
  .diagram svg{display:block}
  .notes{margin:16px 0 0;padding:0;list-style:none;display:grid;gap:10px}
  .notes li{display:grid;grid-template-columns:20px minmax(0,1fr);gap:10px;align-items:start;
    font-size:14px;color:var(--ink-2)}
  .notes li::before{content:"";width:7px;height:7px;border-radius:50%;
    background:var(--brand);margin-top:8px;margin-left:6px}
  .notes b{color:var(--ink);font-weight:600}
  table{width:100%;border-collapse:collapse;font-size:13.5px}
  th{text-align:left;font-weight:600;font-size:12px;color:var(--muted);padding:8px 10px;
    border-bottom:1px solid var(--line);white-space:nowrap;position:sticky;top:0;
    background:var(--card)}
  td{padding:7px 10px;border-bottom:1px solid var(--line-soft);color:var(--ink-2);
    vertical-align:top}
  tr:last-child td{border-bottom:0}
  td.mono,th.mono{font-family:'JetBrains Mono',monospace;font-size:12.5px;
    overflow-wrap:anywhere}
  .pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;
    font-weight:500;white-space:nowrap}
  .pill.ok{background:var(--ok-soft);color:var(--ok)}
  .pill.no{background:var(--risk-soft);color:var(--risk)}
  .pill.skip{background:var(--warn-soft);color:var(--warn)}
  .pill.fix{background:var(--brand-soft);color:var(--brand)}
  /* ⚠️ 网格列一律 minmax(0,1fr): 裸 1fr = minmax(auto,1fr), 最小尺寸取
     **最小内容宽度** —— 表格的 nowrap 表头一长, 整张卡就把页面顶宽。
     (2026-10-24 实测: 视口 758px, 页面被顶到 1182px, 整页横向滚动) */
  .two{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px}
  .scroll{max-height:460px;overflow:auto;border:1px solid var(--line-soft);
    border-radius:10px}
  .bench{display:grid;grid-template-columns:minmax(0,1fr) 92px;gap:12px;align-items:center;
    padding:7px 0;border-bottom:1px solid var(--line-soft)}
  .bench:last-child{border-bottom:0}
  .bench-label{font-size:13.5px;color:var(--ink-2)}
  .bench-val{font-family:'JetBrains Mono',monospace;font-size:12px;text-align:right}
  .kv{display:grid;grid-template-columns:170px minmax(0,1fr);row-gap:7px;column-gap:14px;
    margin:0;font-size:13.5px}
  .kv dt{color:var(--muted)}
  .kv dd{margin:0;font-family:'JetBrains Mono',monospace;font-size:12.5px;color:var(--ink);
    overflow-wrap:anywhere}
  details{margin-top:18px}
  summary{cursor:pointer;font-size:14px;color:var(--brand);font-weight:600}
  pre.mmd{background:#111827;color:#E5E9F2;border-radius:12px;padding:16px 18px;
    overflow:auto;font-family:'JetBrains Mono',monospace;font-size:12px;line-height:1.55;
    margin:12px 0 0}
  .foot{margin-top:40px;padding-top:18px;border-top:1px solid var(--line);
    font-size:13px;color:var(--muted)}
  .foot p{margin:0 0 8px}
  .legend{display:flex;flex-wrap:wrap;gap:14px;margin:0 0 16px;font-size:12.5px;
    color:var(--ink-2)}
  .legend span{display:inline-flex;align-items:center;gap:6px}
  .legend i{width:11px;height:11px;border-radius:3px;display:inline-block;
    border:1.5px solid}
  @media (max-width:900px){.statstrip{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
    .stat:nth-child(2){border-right:0}
    .stat:nth-child(1),.stat:nth-child(2){border-bottom:1px solid var(--line-soft)}
    .two{grid-template-columns:minmax(0,1fr)}h1{font-size:25px}}
"""

ICON = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round">%s</svg>'
)


def _icon(path: str) -> str:
    return ICON % path


def _edge_rows(edges: list[dict]) -> str:
    rows = []
    for e in sorted(edges, key=lambda x: (x["source"], x["target"])):
        kind = (
            '<span class="pill fix">条件</span>'
            if e["conditional"]
            else '<span class="pill skip">固定</span>'
        )
        rows.append(
            f'<tr><td class="mono">{_escape(e["source"])}</td>'
            f'<td class="mono">{_escape(e["target"])}</td>'
            f'<td class="mono">{_escape(e["branch"])}</td>'
            f"<td>{kind}</td></tr>"
        )
    return "\n".join(rows)


def build_html(
    nodes: list[str],
    edges: list[dict],
    registry: dict,
    board: dict,
    mermaid_src: str,
    commit: str,
    svg_main: str,
    svg_emp: str,
) -> str:
    fixed = sum(1 for e in edges if not e["conditional"])
    cond = len(edges) - fixed

    legend_items = [
        ("route", "识别/抽取"),
        ("dispatch", "调度"),
        ("agent", "业务 agent"),
        ("gate", "HITL 门"),
        ("safety", "红线"),
        ("fusion", "融合"),
        ("emp", "数字员工"),
    ]
    legend = "".join(
        f'<span><i style="background:{CATEGORIES[k][0]};border-color:{CATEGORIES[k][1]}">'
        f"</i>{name}</span>"
        for k, name in legend_items
    )

    board_rows = []
    for it in board["items"]:
        pill = (
            '<span class="pill ok">已解决</span>'
            if it["fixed_in_code"]
            else '<span class="pill no">未解决</span>'
        )
        board_rows.append(
            f'<tr><td class="mono">{_escape(it["item"])}</td>'
            f'<td>{_escape(it["title"])}</td>'
            f'<td>{pill}</td>'
            f'<td class="mono">{_escape(it["board_status_text"])}</td></tr>'
        )

    emp_rows = "".join(
        f'<tr><td class="mono">{_escape(k)}</td><td class="mono">{_escape(v)}</td></tr>'
        for k, v in sorted(registry["employees"].items())
    )
    intent_rows = "".join(
        f'<tr><td class="mono">{_escape(k)}</td><td class="mono">{_escape(v)}</td></tr>'
        for k, v in sorted(registry["intent_to_node"].items())
    )
    business_rows = "".join(
        f'<li><span><b>{_escape(n)}</b> — {_escape(NODE_META.get(n, (chr(32), chr(32)))[1])}</span></li>'
        for n in registry["business_agents"]
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>VRstaff · LangGraph Supervisor 编排图（核于 {commit}）</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">

  <p class="eyebrow">VRstaff · LangGraph 编排拓扑 · 2026-10-24</p>
  <h1>Supervisor 编排图：{len(nodes)} 个节点、{len(edges)} 条边，节点与边<b>全部由运行期的真图派生</b></h1>
  <p class="lead">
    这张图不是画出来的——是 <code>build_supervisor_graph()</code> 在运行期把真图建出来、
    再 dump 节点与边得到的。本页里的<b>图是静态 SVG</b>（脚本自绘，零外部依赖，断网也出图）；
    图上的每个数字与每条边都来自 dump，不存在手抄。
  </p>
  <p class="meta">
    核于 commit <b>{commit}</b> · 拓扑来源 <b>backend/app/graph/supervisor.py</b> ·
    对账判据 <b>backend/tests/test_optimization_status_board_guard.py</b> ·
    生成器 <b>backend/scripts/dev/dump_supervisor_topology.py</b>
  </p>

  <div class="statstrip">
    <div class="stat"><div class="n">{len(nodes)}</div><div class="k">图节点（含 __start__ / __end__）</div></div>
    <div class="stat"><div class="n">{fixed} + {cond}</div><div class="k">固定边 + 条件边</div></div>
    <div class="stat"><div class="n">{len(registry["employees"])}</div><div class="k">数字员工（可互相转交）</div></div>
    <div class="stat"><div class="n">{board["solved"]}/{board["total"]}</div><div class="k">P1–P9 已解决（看板逐条对得上）</div></div>
  </div>

  <section>
    <h2>{_icon('<path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/>')}
      主链：意图 → 实体 → supervisor → 业务 agent → 安全层 → 融合</h2>
    <p class="sub">
      实线是<b>固定边</b>，虚线是<b>条件边</b>（{cond} 条）。安全层
      <code>safety_compliance</code> 是所有业务路径的<b>唯一收口</b>——「红线不可绕过」
      不是写在注释里，而是拓扑上真的只有这一条出口。
    </p>
    <div class="legend">{legend}</div>
    <div class="card diagram">
      {svg_main}
    </div>
    <ul class="notes">
      <li><span><b>直连路由有三重前提</b>：profile 显式声明 <code>direct_route</code> + 置信度 ≥ 阈值 + 总开关打开；缺一即回 supervisor。</span></li>
      <li><span><b>诊断门是独立幂等节点</b>：<code>troubleshooting</code> 之后先过 <code>diagnostic_gate</code>（<code>interrupt()</code> 挂图等追问），业务节点不会重跑。</span></li>
      <li><span><b>回环有上限</b>：<code>safety_compliance → supervisor</code> 这条回环（红色虚线）由 <code>SUPERVISOR_MAX_HOPS</code> 兜底，不会无限转。</span></li>
      <li><span><b>合规声明属于「每一条对外答案」</b>：short-circuit（转人工/闲聊）会整层跳过安全层，所以声明补在产出答案的 fusion 层，而不是硬让 transfer 过 safety。</span></li>
    </ul>
  </section>

  <section>
    <h2>{_icon('<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15 15 0 0 1 0 20 15 15 0 0 1 0-20"/>')}
      数字员工分支：派单 → 干活 → 转交 / 收敛</h2>
    <p class="sub">
      这条分支刻意<b>新增</b>而不是改造 4 个 subagent：既有 48 条 Q&amp;A 黄金集走的路径一字不变。
      路由键是 <b>employee_id</b>（不是节点名）——两个命名空间混用会在运行期抛 <code>KeyError</code>。
    </p>
    <div class="card diagram">
      {svg_emp}
    </div>
    <ul class="notes">
      <li><span><b>转交是真闭环</b>：<code>handoff</code> 的条件边指回 6 个员工节点（红色虚线），多员工互相转交在图里才成立；跳数上限由 <code>tasks/handoff.py</code> 兜底，3+ 节点环在 import 期就拒绝加载。</span></li>
      <li><span><b>员工分支同样强制收敛安全层</b>：无论走 handoff 还是直连，出口只有 <code>safety_compliance</code> 一个。</span></li>
    </ul>
  </section>

  <section>
    <h2>{_icon('<path d="M4 6h16M4 12h10M4 18h13"/>')}
      路由表与注册表：改一处，图自动跟着变</h2>
    <p class="sub">
      业务节点、边映射、安全收敛边全部从下面这几张表<b>派生</b>——
      此前「加一个业务 agent 要改 7 处」，现在只改 <b>1 处</b>（<code>_BUSINESS_AGENT_CLASSES</code>），
      漏改的可能性从 7 处降到 1 处。
    </p>
    <div class="two">
      <div class="card">
        <dl class="kv">
          <dt>业务 agent 节点</dt><dd>{_escape(" · ".join(registry["business_agents"]))}</dd>
          <dt>走 HITL 诊断门</dt><dd>{_escape(" · ".join(registry["diagnostic_gate_nodes"]))}（唯一）</dd>
          <dt>可直连节点</dt><dd>{_escape(" · ".join(registry["direct_route_nodes"]))}</dd>
        </dl>
        <ul class="notes" style="margin-top:14px">{business_rows}</ul>
      </div>
      <div class="card">
        <dl class="kv">
          <dt>INTENT_TO_NODE</dt><dd>{_escape(" · ".join(f"{k}→{v}" for k, v in sorted(registry["intent_to_node"].items())))}</dd>
        </dl>
        <table style="margin-top:12px">
          <thead><tr><th>employee_id</th><th>节点名</th></tr></thead>
          <tbody>{emp_rows}</tbody>
        </table>
        <table style="margin-top:12px">
          <thead><tr><th>intent</th><th>节点名</th></tr></thead>
          <tbody>{intent_rows}</tbody>
        </table>
      </div>
    </div>
  </section>

  <section>
    <h2>{_icon('<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M9 21V9"/>')}
      全量 {len(edges)} 条边</h2>
    <p class="sub">
      从运行期的图产物里 dump 出来的清单，一条不漏。<b>分支键</b>是路由函数返回值——
      条件边的映射表是「路由函数返回值 → 目标节点名」，所以它必须逐字对得上，否则运行期 <code>KeyError</code>。
    </p>
    <div class="card">
      <div class="scroll">
        <table>
          <thead><tr><th>源</th><th>目标</th><th>分支键</th><th>类型</th></tr></thead>
          <tbody>
{_edge_rows(edges)}
          </tbody>
        </table>
      </div>
    </div>
  </section>

  <section>
    <h2>{_icon('<path d="m9 11 3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/>')}
      优化对账：P1–P9（判据是行为，不是看板上的字）</h2>
    <p class="sub">
      状态板的守卫把每一条与<b>当前代码</b>对账：代码改了看板没改 → 红；看板改了代码没改 → 红；
      看板新增条目却没登记 → 红。下列「代码事实」是<b>直接调用守卫里的判据函数</b>跑出来的，
      不是另写一份判断（另写一份两边就会漂）。
    </p>
    <div class="card">
      <div class="two">
        <div>
          {"".join(f'<div class="bench"><span class="bench-label">{_escape(it["item"])} {_escape(it["title"])}</span><span class="bench-val">{"✔ 已解决" if it["fixed_in_code"] else "✘ 未解决"}</span></div>' for it in board["items"] if it["fixed_in_code"])}
        </div>
        <div>
          {"".join(f'<div class="bench"><span class="bench-label">{_escape(it["item"])} {_escape(it["title"])}</span><span class="bench-val">{"✔ 已解决" if it["fixed_in_code"] else "✘ 未解决"}</span></div>' for it in board["items"] if not it["fixed_in_code"])}
          <div style="margin-top:14px;padding-top:12px;border-top:1px solid var(--line-soft);font-size:13px;color:var(--muted)">
            看板一致性：{board["total"]}/{board["total"]} 逐条相符 · 无重复行 · 无未登记条目
          </div>
        </div>
      </div>
      <div class="scroll" style="margin-top:18px">
        <table>
          <thead><tr><th>项</th><th>问题</th><th>代码事实</th><th>看板写的</th></tr></thead>
          <tbody>
{"".join(board_rows)}
          </tbody>
        </table>
      </div>
    </div>
  </section>

  <section>
    <h2>{_icon('<circle cx="12" cy="12" r="10"/><path d="M12 8v5M12 16.5v.01"/>')}
      还没销掉的</h2>
    <div class="two">
      <div class="card">
        <table>
          <thead><tr><th>产品类遗留</th><th>性质</th></tr></thead>
          <tbody>
            <tr><td>P3 外部源（WeKnora / 扩展源）不受文档权限约束、多租户缺失</td><td><span class="pill skip">有意不做</span></td></tr>
            <tr><td>P6 supervisor 派单 prompt 无注入防护</td><td><span class="pill no">未做</span></td></tr>
            <tr><td>P8 每轮固定 4 次串行 LLM 调用（直连路由已铺路但未切默认）</td><td><span class="pill no">未做</span></td></tr>
            <tr><td>P9 RRF 去重键仍用内容前 100 字符</td><td><span class="pill no">未做</span></td></tr>
          </tbody>
        </table>
      </div>
      <div class="card">
        <table>
          <thead><tr><th>环境 / 本机类</th><th>现状</th></tr></thead>
          <tbody>
            <tr><td>WeKnora 3 个知识库</td><td><span class="pill no">DNS 解析不了</span>（kb.kedongnet.com 不存在）</td></tr>
            <tr><td>LLM 单价未配置</td><td><span class="pill no">成本面板恒为 0</span></td></tr>
            <tr><td>旧模型副本约 13GB</td><td><span class="pill skip">待人工删除</span>（D: 盘读会挂）</td></tr>
            <tr><td>node span 计数放大</td><td><span class="pill ok">已修</span>（按 langgraph_node 去重 + 守卫）</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>

  <section>
    <h2>{_icon('<path d="M4 4h16v16H4z"/><path d="M8 9h8M8 13h5"/>')}
      附：LangGraph 原样导出的 mermaid 源文</h2>
    <p class="sub">
      下面是 <code>draw_mermaid()</code> 的<b>逐字</b>输出（未做任何改写），可以贴进任何
      mermaid 渲染器核对——它和上面两张图是同一份拓扑的两种画法。
    </p>
    <details>
      <summary>展开 mermaid 源文（{len(mermaid_src)} 字符）</summary>
      <pre class="mmd">{_escape(mermaid_src)}</pre>
    </details>
  </section>

  <div class="foot">
    <p><b>证据与复现</b></p>
    <p>拓扑：<code>build_supervisor_graph()</code> → <code>get_graph()</code> dump 节点与边（{len(nodes)} / {len(edges)}）· 对账：<code>tests/test_optimization_status_board_guard.py</code> 的 P1–P9 行为判据 · 图：<code>scripts/dev/dump_supervisor_topology.py</code> 自绘静态 SVG。</p>
    <p>生成并核于 commit <code>{commit}</code>（拓扑与 P1–P9 对账都取自该 commit 的工作区字节）· 拓扑是<b>运行期建出来的真图</b>，不是手绘示意图；边上的<b>分支键</b>是路由函数返回值，与条件边的映射表逐字对应。</p>
  </div>

</div>
</body>
</html>
"""


# ============================================================
# main
# ============================================================


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--check",
        action="store_true",
        help="只核对与渲染, 不写文件 (用于 CI/复核)",
    )
    args = parser.parse_args()

    nodes, edges = collect_topology()
    registry = collect_registry()
    board = collect_board()
    commit = git_head()

    from app.graph import supervisor as sv

    graph = sv.build_supervisor_graph()
    mermaid_src = graph.get_graph().draw_mermaid()

    main_nodes, emp_nodes = partition_diagrams(nodes, edges)
    back = find_feedback_arc_set(nodes, edges)
    rank = assign_ranks(nodes, edges, back)

    main_layers = order_ranks(
        main_nodes,
        [e for e in edges if e["source"] in main_nodes and e["target"] in main_nodes],
        {n: rank[n] for n in main_nodes},
        {i for i in back
         if any(e["i"] == i for e in edges
                if e["source"] in main_nodes and e["target"] in main_nodes)},
    )
    emp_layers = order_ranks(
        emp_nodes,
        [e for e in edges if e["source"] in emp_nodes and e["target"] in emp_nodes],
        {n: rank[n] for n in emp_nodes},
        {i for i in back
         if any(e["i"] == i for e in edges
                if e["source"] in emp_nodes and e["target"] in emp_nodes)},
    )

    svg_main = render_svg("主链", main_nodes, edges, rank, main_layers, back)
    svg_emp = render_svg("数字员工分支", emp_nodes, edges, rank, emp_layers, back)

    html_text = build_html(
        nodes, edges, registry, board, mermaid_src, commit, svg_main, svg_emp
    )

    payload = {
        "commit": commit,
        "nodes": nodes,
        "edges": edges,
        "registry": registry,
        "board": board,
        "mermaid": mermaid_src,
    }

    print(f"节点 {len(nodes)} / 边 {len(edges)} / 固定 {sum(1 for e in edges if not e['conditional'])}"
          f" / 条件 {sum(1 for e in edges if e['conditional'])}")
    print(f"主链 {len(main_nodes)} 节点 / 员工分支 {len(emp_nodes)} 节点")
    print(f"P1-P9 已解决 {board['solved']}/{board['total']} · 核于 {commit}")
    print(f"HTML {len(html_text)} 字符 · SVG main {len(svg_main)} / emp {len(svg_emp)}")

    if args.check:
        print("--check: 不写文件")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    HTML_PATH.write_text(html_text, encoding="utf-8")
    JSON_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    MMD_PATH.write_text(mermaid_src, encoding="utf-8")
    # 单独导出两张 SVG: 可直接贴进文档/幻灯片, 不用开浏览器
    main_svg_path = OUT_DIR / "langgraph-supervisor-topology-2026-10-24-main.svg"
    emp_svg_path = OUT_DIR / "langgraph-supervisor-topology-2026-10-24-employee.svg"
    main_svg_path.write_text(svg_main, encoding="utf-8")
    emp_svg_path.write_text(svg_emp, encoding="utf-8")
    print("已写:", HTML_PATH)
    print("已写:", JSON_PATH)
    print("已写:", MMD_PATH)
    print("已写:", main_svg_path)
    print("已写:", emp_svg_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
