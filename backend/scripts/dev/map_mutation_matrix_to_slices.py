#!/usr/bin/env python
"""变异矩阵 → 切片映射（切片 0 的"冻结台账"）。

为什么需要它（2026-12-05，规约决策 70 / Q10）
----------------------------------------------
旧的变异矩阵有 **1232 条**行为变异锚点，每条都钉在一个产品文件的具体行上。
重构会成批删除产品代码 ⇒ 锚点指向被删文件 ⇒ 整轮必然大面积红
（"锚点命中 0 次"）。

所以切片 0 先把矩阵**冻结**：
  ① 记录每条锚点归属哪个切片（哪一刀会砍掉它）；
  ② PR 门禁里摘掉这个 job（只剩 workflow_dispatch 手动跑）；
  ③ 切片 4 按新架构为承重墙重建一份**小矩阵**，再把门禁接回去。

⭐ 本脚本只读 AST，不执行任何变异 —— 它是台账，不是执行器。

用法：
    python backend/scripts/dev/map_mutation_matrix_to_slices.py            # 打印摘要
    python backend/scripts/dev/map_mutation_matrix_to_slices.py --json     # 完整映射
    python backend/scripts/dev/map_mutation_matrix_to_slices.py --write    # 落盘台账
"""

from __future__ import annotations

import argparse
import ast
import json
from collections import Counter
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
MATRIX_PATH = BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py"
OUT_MD = REPO_ROOT / "docs" / "baseline" / "mutation-matrix-freeze.md"

#: ⭐ 承重墙名单（切片 4 · 4-4c）—— **单一真相源**在 `wall_scopes`。
#: ⚠️ 用**包路径**导入（`scripts.dev.wall_scopes`）而不是裸名 —— 理由见
#:   `verify_e2e_catches_regressions.py` 里同一处的注释（依赖契约守卫
#:   只认得本仓的**顶层包**名，认不得「同级脚本模块」⇒ 裸名会被当成第三方）。
import sys  # noqa: E402

sys.path.insert(0, str(BACKEND_ROOT))
from scripts.dev import wall_scopes  # noqa: E402

#: 切片 1 会删掉/重写的产品文件（前缀）⇒ 指向它们的锚点归切片 1
SLICE1_PREFIXES = (
    "app/agents/intent.py",
    "app/agents/entity.py",
    "app/agents/knowledge.py",
    "app/agents/business.py",
    "app/agents/claim.py",
    "app/agents/troubleshoot.py",
    "app/agents/general.py",
    "app/agents/fusion.py",
    "app/agents/diagnostic.py",
    "app/agents/diagnostic_budget.py",
    "app/agents/diagnostic_memory.py",
    "app/agents/diagnostic_prompt.py",
    "app/agents/diagnostic_tools.py",
    "app/agents/speculative.py",
    "app/agents/answer_prompt.py",
    "app/agents/employees.py",
    "app/agents/employee_prompt.py",
    "app/agents/deep_employee.py",
    "app/agents/judgment/",
    "app/graph/supervisor.py",
    "app/graph/escalation.py",
    "app/graph/dispatch_log.py",
    "app/graph/injection_guard.py",
    "app/knowledge/retrieval/graph_rag.py",
    "app/evaluation/multihop.py",
    "app/evaluation/dispatch_injection.py",
    "app/evaluation/rules.py",
    "app/config.py",
    "app/domain/",
    "app/utils/decision_client.py",
    "app/utils/judgment_thresholds.py",
    "app/utils/security.py",
    "frontend/src/components/pages/dagTopology.ts",
    "frontend/src/components/pages/dagGeometry.ts",
    "frontend/src/components/pages/DagCanvas.tsx",
)

#: 切片 2/3 的归属
SLICE2_PREFIXES = (
    "app/api/extensions.py",
    "app/agent/actions/bus.py",
    "app/agent/actions/resume.py",
    "app/memory/org_facts.py",
    "frontend/src/components/ExtensionManager.tsx",
    "frontend/src/components/pages/OfficeScene.tsx",
    "frontend/src/components/pages/EmployeesPage.tsx",
    "frontend/src/components/EmployeeWorkspace.tsx",
    "frontend/src/components/ChiefHome.tsx",
    "frontend/src/assets/employees/",
    "frontend/src/assets/office/",
)
SLICE3_PREFIXES = (
    "app/agent/tasks/",
    "app/api/tasks.py",
    "frontend/src/components/WorkforceView.tsx",
)


def _flatten(node: ast.AST) -> list[str]:
    """把 `BACKEND_ROOT / "app" / "x" / "y.py"` 摊平成片段列表。

    ⚠️ 必须**递归**：除法是左结合的，`A / "b" / "c"` 的 AST 是嵌套 BinOp，
    迭代式只取最外层会丢掉中间层（实测：目标路径全丢了，1232 条全被判成"保留"）。
    """
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        return _flatten(node.left) + _flatten(node.right)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.Name):
        return [node.id]
    return []


def _path_of(node: ast.AST) -> str:
    """把路径表达式还原成**仓库相对路径**（人看的形式）。

    ⚠️ 2026-12-07（4-4c）修一处**口径错误**：
       原来只在表达式里找 `"backend/"` / `"app/"` 两个标记，找不到就
       **原样返回拼接串**（形如 `BACKEND_ROOT/scripts/dev/fake_llm_server.py`）
       ⇒ 前缀匹配全部失配 ⇒ 大量**活文件**被误判成「不属于任何切片」
       （实测：台账说 139 条锚点已删，按真实存在性判是 **0** 条）。

    ⇒ 现在**总**能解析出一个相对路径：以 `BACKEND_ROOT` / `REPO_ROOT`
      为基准拼出真实路径，再折成仓库相对形式。
    """
    parts = _flatten(node)
    if not parts:
        return ""
    joined = "/".join(p for p in parts if p)
    for root_marker in ("backend/", "app/"):
        idx = joined.find(root_marker)
        if idx >= 0:
            return joined[idx:]
    # ---- 兜底: 按 BACKEND_ROOT / REPO_ROOT 基准解析 ----
    rel = joined
    if rel.startswith("BACKEND_ROOT"):
        rel = rel[len("BACKEND_ROOT") :].lstrip("/")
        return f"backend/{rel}" if rel else "backend"
    if rel.startswith("REPO_ROOT"):
        rel = rel[len("REPO_ROOT") :].lstrip("/")
        return rel
    return rel


def _exists(rel: str) -> bool:
    """这个仓库相对路径**真的存在**吗？

    ⭐ 这是 4-4c 修的核心口径：台账此前按**字符串前缀**判定「锚点已随文件作废」，
       而前缀匹配既会漏（表达式拼不出来）也会误判。
       ⇒ 「锚点还在不在」这件事只有一个可靠答案：**文件是否存在**。

    ⚠️ **基准要看路径的首段**（2026-12-07 实测踩到）：
       台账里的 target 是**表达式**，摊平后可能是：
         · `app/observability/tracer.py`  ⇒ 相对 **backend/**（不是仓库根！）
         · `frontend/src/...`               ⇒ 相对**仓库根**
         · `backend/scripts/...`            ⇒ 相对仓库根
       ⇒ 一律拿仓库根去拼 ⇒ `app/...` 那几百条全部被误判成「已删」
       （实测：误判 348 条，真实 0 条）。
    """
    if not rel:
        return False
    if rel.startswith("app/"):
        return (BACKEND_ROOT / rel).exists()
    return (REPO_ROOT / rel).exists()


def _entries() -> list[dict]:
    """BEHAVIOR_MUTATIONS 的全部条目（AST 解析，不执行）。"""
    tree = ast.parse(MATRIX_PATH.read_text(encoding="utf-8"), filename=str(MATRIX_PATH))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "BEHAVIOR_MUTATIONS":
                    if not isinstance(node.value, (ast.List, ast.Tuple)):
                        continue
                    entries: list[dict] = []
                    for item in node.value.elts:
                        if not isinstance(item, (ast.Tuple, ast.List)) or len(item.elts) < 5:
                            continue
                        name_node = item.elts[0]
                        name = name_node.value if isinstance(name_node, ast.Constant) else ""
                        tests: list[str] = []
                        for t in item.elts[4].elts if isinstance(item.elts[4], (ast.List, ast.Tuple)) else []:
                            if isinstance(t, ast.Constant) and isinstance(t.value, str):
                                tests.append(t.value)
                        entries.append(
                            {
                                "name": name,
                                "target": _path_of(item.elts[1]),
                                "tests": tests,
                            }
                        )
                    return entries
    return []


def _slice_of(target: str) -> int:
    for prefix in SLICE1_PREFIXES:
        if target.startswith(prefix):
            return 1
    for prefix in SLICE2_PREFIXES:
        if target.startswith(prefix):
            return 2
    for prefix in SLICE3_PREFIXES:
        if target.startswith(prefix):
            return 3
    return 0  # 0 = 保留（锚点继续有效）


def build() -> dict:
    entries = _entries()
    mapped = []
    for entry in entries:
        slice_no = _slice_of(entry["target"])
        alive = _exists(entry["target"])
        # ⭐ 承重墙归域（切片 4 · 4-4c）—— 名单在 `wall_scopes`（单一真相源）
        wall = wall_scopes.wall_of(entry["target"])
        mapped.append({**entry, "slice": slice_no, "alive": alive, "wall": wall})
    counts = Counter(e["slice"] for e in mapped)
    alive_counts = Counter(e["slice"] for e in mapped if e["alive"])
    wall_counts = Counter(e["wall"] for e in mapped if e["wall"])
    by_target: dict[str, Counter] = {}
    for e in mapped:
        by_target.setdefault(e["target"], Counter())[e["slice"]] += 1
    return {
        "total": len(mapped),
        "counts": {str(k): v for k, v in sorted(counts.items())},
        "alive_counts": {str(k): v for k, v in sorted(alive_counts.items())},
        "wall_counts": dict(sorted(wall_counts.items())),
        "dead_total": sum(1 for e in mapped if not e["alive"]),
        "wall_total": sum(wall_counts.values()),
        "entries": mapped,
        "by_target": {k: dict(v) for k, v in sorted(by_target.items())},
    }


def render_markdown(data: dict) -> str:
    counts = data["counts"]
    alive = data["alive_counts"]
    wall_counts = data.get("wall_counts") or {}
    lines = [
        "# 变异矩阵台账（切片 0 冻结 → 切片 4 · 4-4c 承重墙小矩阵）",
        "",
        "> 规约决策 70：旧的变异覆盖矩阵在切片 0 冻结，收尾时（切片 4）",
        "> 按新架构为承重墙重建一份**小矩阵**。",
        ">",
        "> 生成方式：`python backend/scripts/dev/map_mutation_matrix_to_slices.py --write`",
        "",
        "## 1. 总量与归属",
        "",
        "| 归属 | 条数 | **锚点文件仍存在** | 含义 |",
        "|---|---|---|---|",
        f"| 保留 | {counts.get('0', 0)} | {alive.get('0', 0)} | 锚点指向的文件不动 ⇒ 锚点继续有效 |",
        f"| 切片 1 | {counts.get('1', 0)} | {alive.get('1', 0)} | 锚点指向的文件在切片 1 被删/重写 ⇒ 锚点随文件一起作废 |",
        f"| 切片 2 | {counts.get('2', 0)} | {alive.get('2', 0)} | 员工与工具（岗位绑定随包迁移） |",
        f"| 切片 3 | {counts.get('3', 0)} | {alive.get('3', 0)} | 任务 harness |",
        f"| **合计** | **{data['total']}** | **{data['total'] - data['dead_total']}** | 与 `BEHAVIOR_MUTATIONS` 的条目数一致 |",
        "",
        f"⭐ **锚点目标文件真已删的条目 = {data['dead_total']} 条**"
        "（判定口径 = **文件是否存在**，不是路径前缀匹配）。",
        "",
        "## 1.1 ⭐ 承重墙小矩阵（切片 4 · 4-4c · CI 必跑的那一档）",
        "",
        "规约决策 70 要求「收尾时**只为承重墙**重建一份小矩阵」⇒",
        "CI 的 `test-guard-effectiveness` 跑的是 `--suite wall` 这一档。",
        "名单在 `backend/scripts/dev/wall_scopes.py`（**单一真相源**）。",
        "",
        "| 承重墙 | 条数 |",
        "|---|---|",
    ]
    for name, n in wall_counts.items():
        lines.append(f"| {name} | {n} |")
    lines += [
        f"| **合计（必跑）** | **{data['wall_total']}** |",
        "",
        f"（全量 {data['total']} 条 ⇒ 承重墙 **{data['wall_total']}** 条，"
        f"占 {data['wall_total'] * 100 // max(1, data['total'])}%。）",
        "",
        "## 2. 为什么 PR 门禁里摘掉了这个 job",
        "",
        "切片 1 起成批删除产品代码 ⇒ 指向被删文件的锚点必然“命中 0 次” ⇒",
        "整轮大面积红。**红的原因与它宣称要守的东西无关** ⇒ 它不再是信号，是噪音。",
        "",
        "- CI：`.github/workflows/ci.yml` 的 `test-guard-effectiveness` 只保留",
        "  `workflow_dispatch`（手动跑），PR → master/dev 不再触发。",
        "- 冻结期间靠**本地自证脚本**证明新守卫能红：",
        "  `backend/scripts/dev/probe_slice0_red_guards.py`。",
        "- ⭐ **切片 4 · 4-4c 起已接回**：该 job 跑 `--suite wall`（承重墙小矩阵），",
        "  分片数按那一档的规模重算（6 → 2 片）。",
        "",
        "## 3. 切片 1 会作废的锚点（按目标文件）",
        "",
    ]
    # ⭐⭐ 键是 **int**（Counter 的 slice 号），不是 str ——
    #   早前这里写的是 `c.get("1")` ⇒ 永远查不到 ⇒ §3 一直显示「（无）」
    #   ⇒ **28 个「切片 1 会作废的锚点目标文件」被静默藏起来** ——
    #   而这张表的用途正是回答「哪些锚点会作废」。
    #   ⇒ 症状（表看起来正常）与「口径写错了」完全一样 ⇒ 只能靠断言钉住。
    targets = [
        (t, c)
        for t, c in sorted(data["by_target"].items())
        if c.get(1)
    ]
    if targets:
        lines.append("| 目标文件 | 锚点数 |")
        lines.append("|---|---|")
        for target, counts_by_slice in targets:
            lines.append(f"| `{target}` | {counts_by_slice.get(1, 0)} |")
    else:
        lines.append("（无）")
    lines += [
        "",
        "## 4. 冻结纪律",
        "",
        "1. 切片 1–3 **不维护**旧矩阵：指向被删文件的锚点直接作废，不改锚点、",
        "   不迁到新文件 —— 迁是给旧行为找新借口。",
        "2. 切片 4 重建的**小矩阵**只覆盖承重墙（合规层 / ActionBus / 状态机与审批 /",
        "   检索权限 / 内核工具循环），不追求条数。",
        "3. 新矩阵的每条锚点都要能自证变红（沿用 `verify_e2e_catches_regressions.py`",
        "   的 `--check-anchors` 机制）。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把变异矩阵映射到重构切片")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write", action="store_true", help="落盘 docs/baseline/mutation-matrix-freeze.md")
    args = parser.parse_args(argv)

    data = build()
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    markdown = render_markdown(data)
    if args.write:
        OUT_MD.parent.mkdir(parents=True, exist_ok=True)
        # ⚠️ **按字节写** —— `write_text` 在 Windows 上会把 `\n` 转成 `\r\n`
        #   ⇒ 产物行尾与 `.gitattributes` 的 `eol=lf` 冲突。
        OUT_MD.write_bytes(markdown.encode("utf-8"))
        print(f"已写入 {OUT_MD.relative_to(REPO_ROOT).as_posix()}")
        return 0
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
