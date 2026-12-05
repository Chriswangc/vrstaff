#!/usr/bin/env python
"""切片 0 结构基线测量脚本 —— 产出 `docs/baseline/slice0-baseline.md`。

为什么要有这个脚本（2026-12-05）
--------------------------------
基线数字如果靠**手抄**，第二次刷新就会和第一次对不上 —— 而"对不上"正是
本项目反复吃过亏的那类问题（`docs/test-counts.json` 记 3,583、实测 3,873）。
所以基线表的每个数字都必须**可重跑复现**：本脚本是唯一真相源，
基线表是它的产物（`--check` 模式会比对产物是否已过期）。

⭐ 只用标准库 —— 任何机器上都能跑（CI 的 security-audit 就是这个要求）。

用法：
    python backend/scripts/dev/measure_slice0_baseline.py            # 打印 Markdown
    python backend/scripts/dev/measure_slice0_baseline.py --json     # 打印 JSON
    python backend/scripts/dev/measure_slice0_baseline.py --check    # 比对已落盘的基线表
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
BASELINE_DOC = REPO_ROOT / "docs" / "baseline" / "slice0-baseline.md"

#: 冻结标记 —— 落盘表里出现它 ⇒ 本表是**历史快照**（不再是「现状表」）
#: ⇒ `--check` 与实测不一致是预期, 不是「表过期了」
#: ⚠️ 标记必须与 `docs/baseline/slice0-baseline.md` 里的那句话**逐字一致** ——
#:   改了一边就静默失效 ⇒ 冻结标记就变成了「装饰」。
FROZEN_MARKER = "切片 1 起，本表冻结为「切片 0 的对照起点」，不再刷新"


# ============================================================
# 基础计数
# ============================================================

def count_py(root: Path) -> tuple[int, int]:
    """(文件数, 总行数)"""
    files = 0
    lines = 0
    for path in root.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        files += 1
        lines += len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    return files, lines


def count_frontend(root: Path) -> tuple[int, int]:
    """(文件数, 总行数) —— 只数 .ts/.tsx"""
    files = 0
    lines = 0
    for ext in ("*.ts", "*.tsx"):
        for path in root.rglob(ext):
            if "node_modules" in path.parts:
                continue
            files += 1
            lines += len(path.read_text(encoding="utf-8", errors="replace").splitlines())
    return files, lines


def collect_tests() -> int | None:
    """pytest --collect-only 的用例数（跑不动就返回 None，不猜）。"""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/", "--collect-only", "-q",
             "-p", "no:cacheprovider"],
            cwd=str(BACKEND_ROOT),
            capture_output=True,
            timeout=600,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = proc.stdout.decode("utf-8", errors="replace")
    match = re.search(r"(\d+) tests? collected", out)
    return int(match.group(1)) if match else None


def collect_tests_dir(rel: str) -> int | None:
    """某个目录的用例数（tests_e2e 等）。"""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", rel, "--collect-only", "-q",
             "-p", "no:cacheprovider"],
            cwd=str(BACKEND_ROOT),
            capture_output=True,
            timeout=600,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    out = proc.stdout.decode("utf-8", errors="replace")
    match = re.search(r"(\d+) tests? collected", out)
    return int(match.group(1)) if match else None


# ============================================================
# AST 口径
# ============================================================

def ast_count_calls(path: Path, attr: str) -> int:
    """文件里 `.<attr>(...)` 的调用次数（注意：循环里只算**调用点**，不是节点数）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == attr:
                count += 1
    return count


def ast_class_field_count(path: Path, class_name: str) -> int:
    """TypedDict / class 里声明的字段数（带注解的赋值）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return sum(1 for item in node.body if isinstance(item, ast.AnnAssign))
    return 0


def ast_list_len(path: Path, assign_name: str) -> int:
    """模块级（或嵌套作用域里）`NAME = [...]` 的元素个数（AST 解析，不靠正则数逗号）。

    ⚠️ 必须 walk 整棵树：`BEHAVIOR_MUTATIONS` 是定义在函数体内的，
    只看 `tree.body` 会数出 0 —— 一个"数不到"的口径比没有口径更危险。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == assign_name:
                    value = node.value
                    if isinstance(value, (ast.List, ast.Tuple)):
                        return len(value.elts)
    return 0


def ast_string_literal_hits(root: Path, needle: str, skip_dirs: tuple[str, ...]) -> tuple[int, int]:
    """(命中次数, 命中文件数) —— 只算**字符串常量**，注释与 docstring 不算。

    ⭐ 口径说明：`it_support` 这类字面量有一半出现在注释/docstring 里。
    扫注释会立刻误报（"解释为什么删掉它"的注释自己把守卫弄红了），
    所以扫描一律按 AST 字符串常量算。
    """
    hits = 0
    files = 0
    for path in root.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in skip_dirs for part in rel_parts):
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except SyntaxError:
            continue
        file_hits = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                file_hits += node.value.count(needle)
        if file_hits:
            hits += file_hits
            files += 1
    return hits, files


def text_needle_hits(root: Path, needle: str, skip_dirs: tuple[str, ...]) -> tuple[int, int]:
    """(出现次数, 文件数) —— 全文口径（含注释），用于与 AST 口径对照。"""
    hits = 0
    files = 0
    for path in root.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in skip_dirs for part in rel_parts):
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        n = content.count(needle)
        if n:
            hits += n
            files += 1
    return hits, files


# ============================================================
# 专项测量
# ============================================================

def measure_graph() -> dict[str, int]:
    """运行期真实图：节点数与边数（不靠手抄投影）。

    口径：`__start__` / `__end__` 是 LangGraph 自动加的虚拟端点，
    **不算业务节点**（ADR-0005 的"20 个节点"指业务节点）。
    """
    sys.path.insert(0, str(BACKEND_ROOT))
    try:
        buf = io.StringIO()
        with redirect_stdout(buf):
            from app.graph.supervisor import build_supervisor_graph

            graph = build_supervisor_graph(None)
        compiled = graph.get_graph()
        nodes = list(compiled.nodes)
        edges = list(compiled.edges)
        virtual = {"__start__", "__end__"}
        return {
            "nodes_all": len(nodes),
            "nodes_business": len([n for n in nodes if n not in virtual]),
            "edges": len(edges),
        }
    except Exception as exc:  # noqa: BLE001 - 测量脚本不许因环境问题崩
        return {
            "nodes_all": -1,
            "nodes_business": -1,
            "edges": -1,
            "error": str(exc),
        }


def measure_eval_sets() -> dict[str, int]:
    """评测集条数（JSON 解析，不靠 grep）。"""
    out: dict[str, int] = {}
    golden = REPO_ROOT / "specs" / "evaluation-golden-set.json"
    if golden.exists():
        data = json.loads(golden.read_text(encoding="utf-8"))
        out["golden_set"] = len(data.get("golden_set", []))
        out["task_cases"] = len(data.get("task_cases", []))
    multihop = REPO_ROOT / "specs" / "evaluation-multihop-set.json"
    if multihop.exists():
        data = json.loads(multihop.read_text(encoding="utf-8"))
        out["multihop_set"] = len(data.get("multihop_set", []))
    injection = REPO_ROOT / "specs" / "dispatch-injection-golden-set.json"
    if injection.exists():
        data = json.loads(injection.read_text(encoding="utf-8"))
        for key, value in data.items():
            if isinstance(value, list):
                out[f"dispatch_injection_{key}"] = len(value)
    return out


def measure_judgment() -> dict[str, int]:
    """判定层行数（ADR 记 1,968 —— 这里给出可复核的口径）。"""
    groups = {
        "judgment_dir": BACKEND_ROOT / "app" / "agents" / "judgment",
        "decision_client": BACKEND_ROOT / "app" / "utils" / "decision_client.py",
        "judgment_thresholds": BACKEND_ROOT / "app" / "utils" / "judgment_thresholds.py",
    }
    out: dict[str, int] = {}
    total = 0
    for name, path in groups.items():
        if path.is_dir():
            n = sum(
                len(p.read_text(encoding="utf-8", errors="replace").splitlines())
                for p in path.rglob("*.py")
                if "__pycache__" not in p.parts
            )
        elif path.exists():
            n = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        else:
            n = 0
        out[name] = n
        total += n
    out["judgment_total"] = total
    return out


def measure_mmd() -> dict[str, int]:
    """拓扑投影（.mmd）：节点与边。

    ⚠️ 边的语法有三种（`-->` 实线、`-.->` 虚线、`-. label .->` 带标签），
    只数 `-->` 会少算一大半（实测 8 / 62）。
    """
    mmd = REPO_ROOT / "deliverables" / "engineering-assurance" / \
        "langgraph-supervisor-topology-2026-10-24.mmd"
    if not mmd.exists():
        return {"mmd_nodes": 0, "mmd_edges": 0}
    text = mmd.read_text(encoding="utf-8")
    nodes = len(re.findall(r"(?m)^\s*([A-Za-z_][A-Za-z0-9_]*)\(", text))
    edges = len([line for line in text.splitlines() if re.search(r"-->|\.->", line)])
    return {"mmd_nodes": nodes, "mmd_edges": edges}


def measure_declared_counts() -> dict[str, int]:
    """`docs/test-counts.json` 登记的数字 + 用**同一口径**重算的现行值。

    ⭐ 口径来源 = `scripts/dev/readme_test_counts.py::compute_counts()`
    （README 与 test-counts.json 的唯一生成者）。自己另算一套口径再跟它比，
    比的是两个不同的东西 —— 那样算出来的"漂移"是假的。
    """
    out: dict[str, int] = {}
    path = REPO_ROOT / "docs" / "test-counts.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        for key, value in data.items():
            if isinstance(value, int):
                out[f"declared_{key}"] = value
    try:
        sys.path.insert(0, str(BACKEND_ROOT))
        buf = io.StringIO()
        with redirect_stdout(buf):
            from scripts.dev.readme_test_counts import compute_counts

            fresh = compute_counts()
        for key, value in fresh.items():
            if isinstance(value, int):
                out[f"fresh_{key}"] = value
    except Exception as exc:  # noqa: BLE001
        out["counts_error"] = str(exc)[:120]
    return out


def measure_mutation_matrix() -> dict[str, int]:
    """变异矩阵条目数（AST 数列表元素，不数逗号）。"""
    path = BACKEND_ROOT / "scripts" / "dev" / "verify_e2e_catches_regressions.py"
    if not path.exists():
        return {"behavior_mutations": 0}
    return {"behavior_mutations": ast_list_len(path, "BEHAVIOR_MUTATIONS")}


def measure(with_collect: bool = True) -> dict:
    app_dir = BACKEND_ROOT / "app"
    tests_dir = BACKEND_ROOT / "tests"
    e2e_dir = BACKEND_ROOT / "tests_e2e"

    test_files, test_lines = count_py(tests_dir)
    e2e_files, e2e_lines = count_py(e2e_dir)
    fe_tests_files, fe_tests_lines = count_frontend(REPO_ROOT / "frontend" / "tests")
    fe_e2e_files, fe_e2e_lines = count_frontend(REPO_ROOT / "frontend" / "e2e")

    data: dict = {
        "backend_tests": {
            "files": test_files,
            "lines": test_lines,
            "collected": collect_tests() if with_collect else None,
        },
        "backend_tests_e2e": {
            "files": e2e_files,
            "lines": e2e_lines,
            "collected": collect_tests_dir("tests_e2e") if with_collect else None,
        },
        "frontend_tests": {"files": fe_tests_files, "lines": fe_tests_lines},
        "frontend_e2e": {"files": fe_e2e_files, "lines": fe_e2e_lines},
        "graph": measure_graph(),
        "mmd": measure_mmd(),
        "state_keys": ast_class_field_count(BACKEND_ROOT / "app" / "graph" / "state.py", "AgentState"),
        "add_node_call_sites": ast_count_calls(
            BACKEND_ROOT / "app" / "graph" / "supervisor.py", "add_node"
        ),
        "it_support_text": dict(
            zip(
                ("hits", "files"),
                text_needle_hits(app_dir, "it_support", ("learn",)),
                strict=True,
            )
        ),
        "it_support_code": dict(
            zip(
                ("hits", "files"),
                ast_string_literal_hits(app_dir, "it_support", ("learn",)),
                strict=True,
            )
        ),
        "eval_sets": measure_eval_sets(),
        "judgment": measure_judgment(),
        "mutation_matrix": measure_mutation_matrix(),
        "declared_counts": measure_declared_counts(),
    }
    return data


def render_markdown(data: dict) -> str:
    bt = data["backend_tests"]
    e2e = data["backend_tests_e2e"]
    graph = data["graph"]
    mmd = data["mmd"]
    ev = data["eval_sets"]
    jd = data["judgment"]
    mm = data["mutation_matrix"]
    declared = data["declared_counts"]
    drift_total = None
    if bt["collected"] is not None and declared.get("declared_backend_total") is not None:
        drift_total = bt["collected"] - declared["declared_backend_total"]
    drift_l0 = None
    if declared.get("fresh_backend_l0") is not None and declared.get("declared_backend_l0") is not None:
        drift_l0 = declared["fresh_backend_l0"] - declared["declared_backend_l0"]

    rows = [
        ("后端单测", f"{bt['files']} 文件 / {bt['lines']} 行 / **{bt['collected']} 用例**"),
        ("后端 E2E", f"{e2e['files']} 文件 / {e2e['lines']} 行 / **{e2e['collected']} 用例**"),
        ("前端单测", f"{data['frontend_tests']['files']} 文件 / {data['frontend_tests']['lines']} 行"),
        ("前端 E2E", f"{data['frontend_e2e']['files']} 文件 / {data['frontend_e2e']['lines']} 行"),
        ("运行期图", f"**{graph.get('nodes_business')} 业务节点**（加 `__start__`/`__end__` 共 "
                     f"{graph.get('nodes_all')}）/ {graph.get('edges')} 边"),
        ("拓扑投影 (.mmd)", f"{mmd['mmd_nodes']} 节点 / {mmd['mmd_edges']} 边"),
        ("状态键", f"**{data['state_keys']}** 个（`graph/state.py::AgentState`）"),
        ("领域字面量", f"`it_support` 全文 {data['it_support_text']['hits']} 次 / "
                       f"{data['it_support_text']['files']} 文件；"
                       f"**字符串常量口径** {data['it_support_code']['hits']} 次 / "
                       f"{data['it_support_code']['files']} 文件"),
        ("评测集", f"黄金集 {ev.get('golden_set')} + 动作守门 {ev.get('task_cases')} + "
                   f"多跳 {ev.get('multihop_set')} + 派单注入 "
                   f"{ev.get('dispatch_injection_cases', '?')}"),
        ("判定层", f"`judgment/` {jd['judgment_dir']} + `decision_client` {jd['decision_client']} + "
                   f"`judgment_thresholds` {jd['judgment_thresholds']} = **{jd['judgment_total']}** 行"),
        ("变异矩阵", f"**{mm['behavior_mutations']}** 条行为变异锚点"),
        ("已登记数字", f"`docs/test-counts.json` 登记 total={declared.get('declared_backend_total')} "
                       f"（l0={declared.get('declared_backend_l0')} / "
                       f"learn={declared.get('declared_backend_learn_l1_l5')}）"
                       f"⇒ 实测漂移 **{drift_total:+d}**" if drift_total is not None else "（无登记值）"),
        ("同口径重算", f"`readme_test_counts.compute_counts()` → total="
                       f"{declared.get('fresh_backend_total')} "
                       f"(l0={declared.get('fresh_backend_l0')} / "
                       f"learn={declared.get('fresh_backend_learn_l1_l5')})"
                       f" ⇒ l0 漂移 **{drift_l0:+d}**" if drift_l0 is not None else "（重算失败）"),
    ]

    out = ["| 维度 | 实测 |", "|---|---|"]
    for name, value in rows:
        out.append(f"| {name} | {value} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="测量切片 0 的结构基线")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--skip-collect", action="store_true", help="跳过 pytest 收集（更快）")
    parser.add_argument("--check", action="store_true", help="比对已落盘的基线表是否过期")
    args = parser.parse_args(argv)

    data = measure(with_collect=not args.skip_collect)

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    markdown = render_markdown(data)

    if args.check:
        if not BASELINE_DOC.exists():
            print("FAIL: 基线表不存在")
            return 1
        current = BASELINE_DOC.read_text(encoding="utf-8")
        if markdown not in current:
            # ⭐⭐ 切片 1 起本表**冻结为「切片 0 的对照起点」** ——
            #   它的用途是回答「重构把它改成了什么样」, 刷新它 = 把起点擦掉。
            #   ⇒ 代码变了 ⇒ --check 必然不一致 ⇒ 那不是「表过期了」,
            #     是「重构确实动了」⇒ 不能让工具喊「请重新生成」
            #     (那会把起点覆盖掉, 之后没人能说出「变了多少」)。
            if FROZEN_MARKER in current:
                print(
                    "OK: 基线表已冻结为切片 0 的对照起点 ⇒ 与实测不一致是**预期**的"
                    f"（检测到冻结标记 {FROZEN_MARKER!r}）"
                )
                print("   ⇒ 切片 1 的现状看 docs/test-counts.json 与 "
                      "docs/baseline/slice1-implementation-status.md")
                print("   ⇒ 本表只在「切片 4 收尾对账」时重跑一次。")
                return 0
            print("FAIL: 基线表与实测不一致 —— 请重新生成")
            return 1
        print("OK: 基线表与实测一致")
        return 0

    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
