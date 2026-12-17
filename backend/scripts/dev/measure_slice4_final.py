"""切片 4 的**终测标尺**（终点那一档的实测数字）—— 可重跑的测量器。

⭐ 为什么要有这个脚本（它在补切片 0 留下的一个洞）
------------------------------------------------
切片 0 立过一张**起点表**（`docs/baseline/slice0-baseline.md`），
但切片 1 起它被**冻结**（"起点不许被擦掉"）⇒ 到切片 4 收尾时，
**没有一张"终点表"** ⇒ 「重构把它改成了什么样」这个问题**答不出来**。

⇒ 切片 4 · 4-5 的交付物就是这张**终点表**：
`docs/baseline/slice4-final-baseline.md`（人看的）+ `.json`（机器读的）。

⭐⭐ 为什么必须是**脚本**而不是手抄的表
----------------------------------------
切片 0 那张表的**测量脚本已被退役**（`measure_slice0_baseline.py` 删除），
原因写得很清楚：它依赖的三份遗留评估集没了 ⇒ **脚本没法重跑**
⇒ 「看起来还能刷新」的按钮是**装饰** ⇒ 表也就**没法再校验过期**。

⇒ 所以本脚本必须满足三条：
  ① **只依赖还存在的东西**（包黄金集 / 仓库级动作守门集 / 变异注册表 /
    内核图 / 教学包副本）—— **不依赖**任何已删的遗留评估集；
  ② **可重跑**：`--write` 随时能刷新，`--check` 随时能发现它过期；
  ③ **数字只有一个出处**：终点表的每个数都由本脚本**算**出来；
  「起点」那一列是**冻结快照的抄本**（有守卫核对它与冻结表一致）。

⭐ 口径与切片 0 表**逐项对齐**（否则「变了多少」没法比）：
  · 后端/前端用例数 = `pytest --collect-only -q` 的**收集数**
    （后端单测数直接**复用** `docs/test-counts.json` 这份既有生成产物 ⇒
      单一真相源，不重复收集）；
  · 图节点/边 = **构建真的图**后数 `get_graph()`（AST 数会低估）；
  · 状态键 = AST 读 `KernelState` 的带注解赋值；
  · 领域字面量 = **复用** `tests/test_domain_literal_scan.py` 的清单与扫描器
    （不另写一份 ⇒ 两处口径不会漂）；
  · 变异锚点 = AST 数 `BEHAVIOR_MUTATIONS`（清单在函数体内 ⇒ 只能走 AST）；
  · 判定层行数 = 产品侧三处（`judgment/` + `decision_client` + `judgment_thresholds`）
    与教学包自足副本，**分别**数（产品侧应归零）。

⚠️ **未跑 ≠ 通过**：本表另有「未跑 / 不作结论」一节
   （向量路的**评测档同构复跑** / CI 上的 `--suite wall`；真模型档 / 包图谱种子 / 浏览器级 e2e
   已在切片 4 · 4-10 / 4-11 **实测**通过 ⇒ 已移出该节），
   **由守卫强制它必须在场** —— 少写一行 ⇒ 红。
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(BACKEND_ROOT / "scripts" / "dev"))

from scripts.dev import ci_timeout_budget  # noqa: E402

#: ⭐ 承重墙名单（CI 必跑那一档的条数）—— **单一真相源** = `wall_scopes`。
#: ⚠️ 用**包路径**导入（顶层名 = `scripts` ⇒ 本仓自有）：裸名 `import wall_scopes`
#:   会被「依赖契约」守卫当成**第三方包**（那条守卫只认得本仓的顶层包名）。
from scripts.dev import wall_scopes  # noqa: E402  # isort: skip

#: 终点表的两个产物
JSON_OUT = REPO_ROOT / "docs" / "baseline" / "slice4-final-baseline.json"
MD_OUT = REPO_ROOT / "docs" / "baseline" / "slice4-final-baseline.md"

#: 切片 0 的**冻结起点表**（"起点"那一列的来源）
SLICE0_DOC = REPO_ROOT / "docs" / "baseline" / "slice0-baseline.md"

#: 既有生成产物（后端/前端用例数）—— **单一真相源**，不重复收集
TEST_COUNTS = REPO_ROOT / "docs" / "test-counts.json"

#: ⭐ **切片 0 的起点数字**（抄自冻结表 `docs/baseline/slice0-baseline.md` §1）
#:
#: ⚠️ 这份抄本**不许自己变** —— 守卫会逐个数字核对它是否仍出现在冻结表里
#:    （`tests/test_slice4_final_baseline_guard.py` 的 R2）⇒ 抄本与出处漂了就红。
#:    起点是**历史事实**，不是"现状" ⇒ 抄错了等于把起点擦掉。
SLICE0_START: dict[str, str] = {
    "backend_unit": "352 文件 / 85202 行 / 3890 用例",
    "backend_e2e": "9 文件 / 2558 行 / 48 用例",
    "frontend_unit": "125 文件 / 25230 行",
    "frontend_e2e": "50 文件 / 13587 行",
    "kernel_graph": "20 业务节点 / 62 边",
    "state_keys": "32",
    "domain_literals": "53 处 / 19 文件",
    "eval_suites": "黄金集 48 + 动作守门 9 + 多跳 6 + 派单注入 4",
    "judgment_layer": "1968 行",
    "mutation_matrix": "1232 条",
}

#: ⭐ **未跑 / 不作结论**的项（守卫强制它们必须在终点表里出现）
#:
#: ⚠️ 纪律：这些东西**没跑**就不能写成"通过" —— 终点表是给外部看的结论，
#:    少写一项 = 把一次没做的测量说成做了。
NOT_MEASURED: tuple[tuple[str, str], ...] = (
    (
        "向量路的**评测档同构复跑**（bge-m3 / reranker，约 4.5GB）",
        "向量路**本身是通的**（2026-12-08 实测：Milvus 3.0.2 容器活 + 模型权重读得动 + "
        "预加载后 `failed_paths` 为**空**）⇒ 但**评测档脚本主动关闭了它**"
        "（三个开关）⇒ 评测数字仍是**词法路口径**；⛔ 「向量路同构」那一档"
        "**尚未实跑**（要真模型 key + 长时间 + 共享向量集合的破坏性重建风险）",
    ),
    (
        "CI 上的 `--suite wall`",
        "未在真实 CI 跑过 ⇒ 只在本机两片实测通过",
    ),
)


# ── 工具：文件与行数 ─────────────────────────────────────────────────────
def _count_files(root: Path, suffixes: tuple[str, ...]) -> tuple[int, int]:
    """(文件数, 总行数) —— 行数口径 = 各文件 `splitlines()` 长度之和。

    ⭐ 口径与**切片 0 表逐项同源**（已比对被退役的
    `measure_slice0_baseline.py`：`frontend/tests` + `frontend/e2e` 的
    `.ts`/`.tsx`，`tests/` + `tests_e2e/` 的 `.py`，排除 `node_modules`，
    行数 = `splitlines()` 之和）⇒ **两表可比**。
    """
    files = 0
    lines = 0
    for path in sorted(root.rglob("*")):
        if path.suffix not in suffixes or not path.is_file():
            continue
        if "node_modules" in path.parts:
            continue
        files += 1
        try:
            lines += len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            continue
    return files, lines


def _e2e_cases() -> int:
    """后端 E2E 的**收集数**（与切片 0 同口径：`pytest --collect-only -q`）。"""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests_e2e/",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=900,
    )
    if proc.returncode != 0:
        raise SystemExit(
            "tests_e2e 收集失败（终点表无法取 E2E 用例数）:\n"
            f"--- stdout ---\n{proc.stdout[-1500:]}\n--- stderr ---\n{proc.stderr[-1500:]}"
        )
    return len([ln for ln in proc.stdout.splitlines() if "::" in ln])


# ── 工具：内核图 / 状态键 / 领域字面量 ──────────────────────────────────
def _kernel_graph() -> tuple[int, int]:
    """(业务节点数, 边数) —— **构建真的图**后数（AST 数会低估）。"""
    from app.agent.kernel import graph as kernel_graph

    g = kernel_graph.build_kernel_graph().get_graph()
    nodes = set(g.nodes) - {"__start__", "__end__"}
    return len(nodes), len(list(g.edges))


def _state_keys() -> int:
    """状态键数 —— AST 读 `KernelState` 的带注解赋值。"""
    path = BACKEND_ROOT / "app" / "agent" / "kernel" / "state.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "KernelState":
            return sum(
                1
                for item in node.body
                if isinstance(item, ast.AnnAssign)
                and isinstance(item.target, ast.Name)
            )
    raise SystemExit(f"{path} 里找不到 KernelState ⇒ 口径失效（先修实现再谈数字）")


def _domain_literals() -> tuple[int, int, list[dict]]:
    """(命中处数, 命中文件数, 逐条明细) —— **复用**领域字面量守卫的清单与扫描器。"""
    import importlib.util

    guard_path = BACKEND_ROOT / "tests" / "test_domain_literal_scan.py"
    spec = importlib.util.spec_from_file_location("_domain_literal_guard", guard_path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"加载不了领域字面量守卫: {guard_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    hits = mod._hits_by_file()
    details = [
        {
            "file": rel,
            "literal": lit,
        }
        for rel, lits in sorted(hits.items())
        for lit in lits
    ]
    return sum(len(v) for v in hits.values()), len(hits), details


# ── 工具：评测集 / 判定层 / 变异矩阵 ─────────────────────────────────────
def _pack_golden_cases() -> int:
    """答案文本套件的条数（**真相源 = 包**：`packs/*/eval/golden.yaml`）。"""
    import yaml

    total = 0
    for path in sorted((REPO_ROOT / "packs").glob("*/eval/golden.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        total += len(data.get("cases") or [])
    return total


def _task_action_cases() -> int:
    """动作守门套件的条数（**真相源 = 仓库级** `specs/task-action-golden-set.json`）。"""
    data = json.loads((REPO_ROOT / "specs" / "task-action-golden-set.json").read_text(encoding="utf-8"))
    return len(data.get("task_cases") or [])


def _judgment_lines() -> tuple[int, int]:
    """(产品侧行数, 教学副本行数) —— 产品侧应归零，教学副本保留。"""
    product = 0
    for rel in (
        "app/agents/judgment",
        "app/utils/decision_client.py",
        "app/utils/judgment_thresholds.py",
    ):
        p = BACKEND_ROOT / rel
        if p.is_dir():
            product += sum(
                len(f.read_text(encoding="utf-8", errors="replace").splitlines())
                for f in p.rglob("*.py")
            )
        elif p.is_file():
            product += len(p.read_text(encoding="utf-8", errors="replace").splitlines())
    teaching = 0
    teach_dir = BACKEND_ROOT / "app" / "learn" / "l5_typed_judgment" / "_impl"
    if teach_dir.is_dir():
        teaching = sum(
            len(f.read_text(encoding="utf-8", errors="replace").splitlines())
            for f in teach_dir.rglob("*.py")
        )
    return product, teaching


def _mutation_counts() -> tuple[int, int]:
    """(全量条数, 承重墙条数) —— AST 数 + 承重墙名单（单一真相源）。"""
    entries = ci_timeout_budget.registry_entry_list()
    return len(entries), len(wall_scopes.wall_entries(entries))


# ── 汇总 ────────────────────────────────────────────────────────────────
def compute() -> dict:
    """算出**终点表**的全部数字（一次算完 ⇒ 表里的数不是手抄的）。"""
    unit_files, unit_lines = _count_files(BACKEND_ROOT / "tests", (".py",))
    e2e_files, e2e_lines = _count_files(BACKEND_ROOT / "tests_e2e", (".py",))
    fe_unit_files, fe_unit_lines = _count_files(REPO_ROOT / "frontend" / "tests", (".ts", ".tsx"))
    fe_e2e_files, fe_e2e_lines = _count_files(REPO_ROOT / "frontend" / "e2e", (".ts", ".tsx"))
    nodes, edges = _kernel_graph()
    lit_hits, lit_files, lit_details = _domain_literals()
    product_lines, teaching_lines = _judgment_lines()
    mut_total, mut_wall = _mutation_counts()

    counts = json.loads(TEST_COUNTS.read_text(encoding="utf-8")) if TEST_COUNTS.exists() else {}

    return {
        "backend_unit": {
            "files": unit_files,
            "lines": unit_lines,
            "cases": int(counts.get("backend_total") or 0),
            "cases_source": "docs/test-counts.json（既有生成产物，单一真相源）",
        },
        "backend_e2e": {
            "files": e2e_files,
            "lines": e2e_lines,
            "cases": _e2e_cases(),
            "cases_source": "pytest tests_e2e/ --collect-only -q",
        },
        "frontend_unit": {
            "files": fe_unit_files,
            "lines": fe_unit_lines,
            "static_cases": int(counts.get("frontend_static") or 0),
        },
        "frontend_e2e": {"files": fe_e2e_files, "lines": fe_e2e_lines},
        "kernel_graph": {"business_nodes": nodes, "edges": edges},
        "state_keys": _state_keys(),
        "domain_literals": {
            "hits": lit_hits,
            "files": lit_files,
            "details": lit_details,
        },
        "eval_suites": {
            "answer_text_pack": _pack_golden_cases(),
            "task_action_repo": _task_action_cases(),
        },
        "judgment_layer": {"product_lines": product_lines, "teaching_copy_lines": teaching_lines},
        "mutation_matrix": {"total": mut_total, "wall": mut_wall},
    }


def render_markdown(data: dict) -> str:
    """把数字渲染成终点表（**起点列 = 冻结快照的抄本**，终点列 = 实测）。"""
    b = data["backend_unit"]
    e = data["backend_e2e"]
    fu = data["frontend_unit"]
    fe = data["frontend_e2e"]
    g = data["kernel_graph"]
    dl = data["domain_literals"]
    ev = data["eval_suites"]
    jl = data["judgment_layer"]
    mm = data["mutation_matrix"]

    rows = [
        (
            "后端单测",
            SLICE0_START["backend_unit"],
            f"{b['files']} 文件 / {b['lines']} 行 / **{b['cases']} 用例**",
            "`pytest tests/ --collect-only -q`（用例数取自 `docs/test-counts.json`）",
        ),
        (
            "后端 E2E",
            SLICE0_START["backend_e2e"],
            f"{e['files']} 文件 / {e['lines']} 行 / **{e['cases']} 用例**",
            "`pytest tests_e2e/ --collect-only -q`",
        ),
        (
            "前端单测",
            SLICE0_START["frontend_unit"],
            f"{fu['files']} 文件 / {fu['lines']} 行（静态 {fu['static_cases']} 条）",
            "`frontend/tests/**` 的 `it(`/`test(` 静态计数（保守下界）",
        ),
        (
            "前端 E2E",
            SLICE0_START["frontend_e2e"],
            f"{fe['files']} 文件 / {fe['lines']} 行",
            "`frontend/e2e/**` 文件与行数",
        ),
        (
            "运行期图",
            SLICE0_START["kernel_graph"],
            f"**{g['business_nodes']} 业务节点** / {g['edges']} 边",
            "构建真的图后数 `get_graph()`（排除 `__start__`/`__end__`）",
        ),
        (
            "状态键",
            SLICE0_START["state_keys"],
            f"**{data['state_keys']}**",
            "AST 读 `KernelState` 的带注解赋值",
        ),
        (
            "领域字面量（包声明清单全集）",
            SLICE0_START["domain_literals"],
            f"**{dl['hits']} 处 / {dl['files']} 文件**",
            "复用 `tests/test_domain_literal_scan.py` 的清单与扫描器（清单**从包现算**）",
        ),
        (
            "评测集",
            SLICE0_START["eval_suites"],
            f"答案文本 **{ev['answer_text_pack']}**（包）+ 动作守门 **{ev['task_action_repo']}**（仓库级）",
            "读 `packs/*/eval/golden.yaml` 与 `specs/task-action-golden-set.json`",
        ),
        (
            "判定层（产品侧）",
            SLICE0_START["judgment_layer"],
            f"**{jl['product_lines']} 行**（教学包自足副本 {jl['teaching_copy_lines']} 行）",
            "`judgment/` + `decision_client` + `judgment_thresholds` 的行数",
        ),
        (
            "变异矩阵",
            SLICE0_START["mutation_matrix"],
            f"**{mm['total']} 条**（承重墙 **{mm['wall']} 条** = CI 必跑那一档）",
            "AST 数 `BEHAVIOR_MUTATIONS` + 承重墙名单（`wall_scopes`）",
        ),
    ]

    lines = [
        "# 切片 4 终测标尺（2026-12-07）",
        "",
        "> ⭐ 本表是**终点**：回答「切片 1–4 的重构把起点改成了什么样」。",
        "> 起点（切片 0 的对照起点）是**冻结的历史快照** ⇒ `docs/baseline/slice0-baseline.md`。",
        ">",
        "> ⭐ **本表是生成产物**（`backend/scripts/dev/measure_slice4_final.py`）：",
        "> `python -m scripts.dev.measure_slice4_final --write` 刷新，`--check` 查它过期。",
        "> ⇒ 数字**不手抄** ⇒ 也就不会「悄悄漂」。",
        ">",
        "> ⚠️ **未跑 ≠ 通过**：本表末尾另有「未跑 / 不作结论」一节",
        "> （守卫强制它必须在场 —— 少写一行就红）。",
        "",
        "## 1. 起点 → 终点",
        "",
        "| 维度 | 切片 0 起点（冻结） | 终测（实测） | 口径 |",
        "|---|---|---|---|",
    ]
    for name, start, end, caliber in rows:
        lines.append(f"| {name} | {start} | {end} | {caliber} |")

    lines += [
        "",
        "> ⚠️ **口径变更（切片 4 · 4-6）——「领域字面量」那一行的两列不是同一份清单**：",
        "> 起点 **53 处 / 19 文件** 是**旧那份硬编码清单**（`PACK_LITERALS`）量的 ——",
        "> 它含 6 个**随旧画像删掉**的角色名 + 4 个**从未在任何包里出现**的岗位 id；",
        "> 终点 **0 处 / 0 文件** 是**清单从 `packs/*/pack.yaml` 现算**后的实测值。",
        "> ⇒ 可比的是「**产品代码里还剩多少包字面量**」这件事本身（53 ⇒ **0**），",
        "> **不是**同一份清单下的前后对比 ⇒ 引用这一行时**必须带上这句口径说明**。",
        "",
    ]

    lines += [
        "",
        "## 2. 架构不变量（由守卫钉住，不靠这张表）",
        "",
        "| 不变量 | 目标 | 守卫 |",
        "|---|---|---|",
        "| 图的业务节点 | **恰好 3**（agent / tools / safety，集合相等） | "
        "`tests/kernel/test_kernel_graph_shape.py` |",
        "| agent 是唯一入口 / safety 是唯一出口 | 每条对外答案必过合规层 | "
        "`tests/kernel/test_kernel_graph_shape.py` |",
        "| 领域包字面量 | 产品代码**零命中**（清单从 `packs/*/pack.yaml` 现算） | "
        "`tests/test_domain_literal_scan.py` |",
        "| LLM 调用预算 | 剧本恰好一次检索 ⇒ 总调用 **2** | "
        "`tests/test_llm_call_budget.py`（动态判据走**替身模型** ⇒ 确定性可测；"
        "⭐ 真模型档 48 条已重跑、门禁通过 ⇒ 台账 §2.24；"
        "⚠️ 本机检索仍是**词法路**口径，见 §3） |",
        "| 合规层逐答案规则 | 每条对外答案都过合规层 | `tests/kernel/test_kernel_compliance.py` |",
        "",
        "## 3. 未跑 / 不作结论（这一节**不许**被删小）",
        "",
        "| 项 | 为什么不作结论 |",
        "|---|---|",
    ]
    for name, why in NOT_MEASURED:
        lines.append(f"| {name} | {why} |")

    lines += [
        "",
        "## 4. 已知残留（**实测到**的；清零了就写「无残留」，不许留旧措辞）",
        "",
    ]
    details = dl.get("details") or []
    if details:
        lines += [
            "| 文件 | 字面量 |",
            "|---|---|",
        ]
        for det in details:
            lines.append(f"| `{det['file']}` | `{det['literal']}` |")
        lines += [
            "",
            "> ⚠️ 这些是**产品代码里**剩下的包字面量 ⇒ 「**换一个垂类不改产品代码**」"
            "这条不变量**尚未完全成立**（守卫的零容忍判据会让它们变红 ⇒ 必须当场清掉）。",
            "> ⇒ 它们是**已知残留**，不是「通过」。",
        ]
    else:
        lines += [
            "> ✅ **无残留** —— 产品代码里**一处**包字面量都没有 ⇒",
            "> 「**换一个垂类不改产品代码**」这条不变量**成立**",
            "> （清单 = **从 `packs/*/pack.yaml` 现算**的包声明标识符，"
            "判据 = `backend/tests/test_domain_literal_scan.py` 的**零容忍**）。",
            "",
            "> ⚠️ 口径说明：`VRSTAFF_DOMAIN_PACK` 的**默认值** `packs/it_support` "
            "是**部署默认**（规约决策 42 / ADR-0006：默认是 IT 运维包）——",
            "> 换垂类靠**环境变量**，不改产品代码 ⇒ 它不是「垂类耦合」，不在本表口径内。",
        ]
    lines += [
        "",
        "## 5. 怎么重跑",
        "",
        "```bash",
        "cd backend",
        "python -m scripts.dev.measure_slice4_final --write   # 刷新本表 + json",
        "python -m scripts.dev.measure_slice4_final --check   # 表是否已过期",
        "```",
        "",
        "> ⚠️ 本脚本**只依赖还存在的东西**（包黄金集 / 仓库级动作守门集 / 变异注册表 /",
        "> 内核图 / 教学包副本）—— 切片 0 那个测量脚本退役的教训正是：",
        "> **输入没了 ⇒ 「可重跑」就是装饰** ⇒ 表也没法再校验过期。",
        "",
        "> ⚠️ **这张表会数到它自己的守卫文件**（`backend/tests/**` 的文件数与行数）",
        "> ⇒ **改动任何测试文件** ⇒ 本表过期 ⇒ 跑一次 `--write` 刷新。",
        "> ⇒ 这是**故意的**：表若不算测试规模，就没人能看出「这轮到底加了多少守卫」。",
        "",
        "> ⭐ 口径与**切片 0 表逐项同源**（比对过已退役的切片 0 测量脚本",
        "> measure_slice0_baseline.py —— **它已删除**，从 git 历史里读出来对过：",
        "> `frontend/tests` + `frontend/e2e` 的 `.ts`/`.tsx`、`tests/` + `tests_e2e/` 的 `.py`，",
        "> 排除 `node_modules`，行数 = `splitlines()` 之和）⇒ **两表可比**。",
        "",
    ]
    return "\n".join(lines)


def write(data: dict) -> None:
    """落盘两份产物 —— ⚠️ **按字节写**（Windows 下 `write_text` 会把 LF 变成 CRLF）。"""
    JSON_OUT.parent.mkdir(parents=True, exist_ok=True)
    JSON_OUT.write_bytes(
        (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    MD_OUT.write_bytes(render_markdown(data).encode("utf-8"))


def check(data: dict, stored: dict | None = None) -> list[str]:
    """已落盘的数字与**现在的实测**是否一致。返回问题清单（空 = 一致）。

    ⭐ `stored` **可注入** —— 反向自检（守卫自己的「判据能报出问题吗」那条）
      必须能拿一份**故意改坏的**产物喂进来 ⇒ 夹具不与真产物耦合
      （7-AH 教训：反向自检若依赖真产物的内容，它就只在真产物那个形状下有效）。
    """
    problems: list[str] = []
    if stored is None:
        if not JSON_OUT.exists():
            return [f"缺生成产物 {JSON_OUT} ⇒ 跑一次 `--write`"]
        try:
            stored = json.loads(JSON_OUT.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return [f"读不了生成产物 {JSON_OUT}: {exc}"]

    def _walk(prefix: str, want, got) -> None:
        if isinstance(want, dict) and isinstance(got, dict):
            for key in sorted(set(want) | set(got)):
                if key not in want or key not in got:
                    problems.append(f"{prefix}.{key}：生成产物与实测对不上（少一边）")
                    continue
                _walk(f"{prefix}.{key}", want[key], got[key])
            return
        if want != got:
            problems.append(f"{prefix}：生成产物写 {want!r}，实测是 {got!r} ⇒ 表已过期")

    _walk("", stored, data)
    return problems


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    data = compute()
    if "--json" in argv:
        print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if "--write" in argv:
        write(data)
        print(f"已刷新 {MD_OUT.relative_to(REPO_ROOT)} 与 {JSON_OUT.relative_to(REPO_ROOT)}")
        return 0
    if "--check" in argv:
        problems = check(data)
        if problems:
            print("❌ 终点标尺表已过期：")
            for p in problems:
                print(f"  - {p}")
            print("⇒ 跑 `python -m scripts.dev.measure_slice4_final --write` 刷新")
            return 1
        print("✅ 终点标尺表与实测一致")
        return 0
    print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
    print("用法: --json | --write | --check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
