"""
=============================================================
守卫: 切片 4 · 4-4 —— **评估集真相源不许分叉/复活**
=============================================================
批次: 切片 4 · 2026-12-07（4-4a 评测迁移收尾）

⭐ 为什么要有这条守卫
-------------------
切片 4 · 4-4 把评估集拆成了**两份不同的东西**，各自的真相源必须唯一：

  1. **答案文本黄金集**（跑内核、判条款/脱敏/转人工落点）
     ⇒ 真相源 = **领域包**（`packs/<id>/eval/golden.yaml`，规约决策 53）
  2. **动作守门套件**（只读动作账本，判风险闸门）
     ⇒ 真相源 = **仓库级** `specs/task-action-golden-set.json`
     （断言对象是动作账本、跨岗位 ⇒ 塞进某个包是分类错误）

而切片 1/2 之前，它们**混装在同一份** `specs/evaluation-golden-set.json` 里
（`golden_set` 48 条 + `task_cases` 9 条），另有三份只服务于旧编排的
评估集（多跳 / 派单注入）。4-4a 把这些全部删除 ⇒ 风险从"混装"变成
"**复活**"：

  · 有人把旧文件加回来 ⇒ 出现**第二份**答案文本套件 ⇒ 两份会漂，
    而门禁只读其中一份 ⇒ 另一份是装饰；
  · 有人把 runner 改回读旧文件 ⇒ 门禁读空集 ⇒ **全绿但什么都没测**
    （最坏的一种失效：假绿）；
  · 有人把两套件又塞回一个文件 ⇒ 回到"两个入口两个常量"的反面。

⇒ 所以本守卫守 **R1 ~ R5**：

  **R1** 遗留评估集（3 份 json）不许复活；
  **R2** 答案文本套件的真相源 = 包（不许有第二份；代码不许引用旧名）；
  **R3** 动作守门套件的真相源 = 仓库级 task-action json（且不许再混装）；
  **R4** 判定层金标 = **教学包自足副本**（产品侧不依赖仓库级 specs）；
  **R5** 退役的一次性/基线脚本不许复活；
  **R6** 扫描面自检（防「扫错目录 = 永远绿」）。

⚠️ 判据风格说明（沿用本项目既有纪律）：
  · 「代码里引用了旧文件名」只看 **AST 字符串常量**（且**排除 docstring**）——
    注释与 docstring 里提到旧文件名是**历史记录**，不算引用
    （守卫自己、台账、注释都要写它们的名字）；
  · 「真的读了哪份文件」用**运行时断言**（runner 真的返回哪些用例），
    不用正则猜路径；
  · 每条新守卫都必须能自证红 ⇒ 探针
    `scripts/dev/probe_slice4_eval_truth_red.py`。
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent

#: ⭐ 遗留评估集文件名（切片 4 · 4-4a 删除，不许复活）
RETIRED_EVAL_SETS = (
    "evaluation-golden-set.json",
    "evaluation-multihop-set.json",
    "dispatch-injection-golden-set.json",
)

#: ⭐ 退役的一次性 / 基线脚本（切片 4 · 4-4a 删除，不许复活）
RETIRED_DEV_SCRIPTS = (
    "backend/scripts/dev/measure_slice0_baseline.py",
    "backend/scripts/dev/migrate_golden_set_to_pack.py",
)

#: ⭐ 代码扫描根：产品代码 + 工具脚本 + 前端源码
#:    （**不含** tests/ —— 守卫与探针自己必须提到这些名字）
CODE_SCAN_ROOTS = (
    BACKEND_ROOT / "app",
    BACKEND_ROOT / "scripts",
    REPO_ROOT / "frontend" / "src",
)

#: ⭐ 豁免文件（相对仓库根）：这些文件**必须**提到旧文件名
#:    —— 守卫自己（写判据）与探针（写变异）都属于此类。
#:    ⚠️ 4-4b 的 CI 口径探针也在此列：它的变异之一就是
#:    「CI 又引用了已删除的遗留评估集 / 已退役脚本」
#:    ⇒ 要构造那条变异，**必须**写出那些文件名。
EXEMPT_CODE_FILES = (
    "backend/tests/test_slice4_eval_truth_guard.py",
    "backend/scripts/dev/probe_slice4_eval_truth_red.py",
    "backend/scripts/dev/probe_ci_eval_caliber_red.py",
)

#: 判定层金标（教学资产）的位置 —— 切片 4 · 4-4a 从 specs/ 搬进教学包
JUDGMENT_GOLDEN_PATH = (
    BACKEND_ROOT / "app" / "learn" / "l5_typed_judgment" / "_impl" / "golden_set.json"
)

#: 动作守门套件的真相源（仓库级）
TASK_ACTION_SUITE_PATH = REPO_ROOT / "specs" / "task-action-golden-set.json"


# ============================================================
# 工具
# ============================================================


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _code_files() -> list[Path]:
    out: list[Path] = []
    for root in CODE_SCAN_ROOTS:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix not in (".py", ".ts", ".tsx"):
                continue
            if "__pycache__" in p.parts or "node_modules" in p.parts:
                continue
            out.append(p)
    return sorted(out)


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """返回所有 docstring 节点的 id（模块/类/函数的第一个字符串常量）。"""
    ids: set[int] = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list) or not body:
            continue
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            ids.add(id(first.value))
    return ids


def _strip_ts_comments(text: str) -> str:
    """去掉 TS/TSX 里的行注释与块注释（保留字符串字面量里的内容）。

    ⚠️ 只做**粗粒度**处理：字符串字面量内部的 `//` 会被误当注释起点。
    对本守卫的用途（找"代码里引用了某个文件名"）足够 ——
    真要精确就得引 TS parser，那是另一件事。
    """
    out: list[str] = []
    i = 0
    n = len(text)
    in_block = False
    in_str: str | None = None
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if in_block:
            if ch == "*" and nxt == "/":
                in_block = False
                i += 2
                continue
            i += 1
            continue
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            in_block = True
            i += 2
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
        out.append(ch)
        i += 1
    return "".join(out)


def _string_literals(path: Path) -> list[str]:
    """这个文件里**作为代码**用到的字符串常量（docstring 不算）。"""
    if path.suffix != ".py":
        # TS/TSX：没有 docstring 概念 ⇒ 先**真正去掉注释**再扫。
        # ⚠️ 不能只按「行首是 // 或 *」粗筛 —— 块注释的续行不一定以 * 开头
        #   ⇒ 那样会把注释里的历史文件名当成代码引用（误红）。
        return [_strip_ts_comments(path.read_text(encoding="utf-8", errors="replace"))]
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        return []
    docstrings = _docstring_nodes(tree)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docstrings:
                continue
            out.append(node.value)
    return out


def _specs_jsons() -> list[Path]:
    d = REPO_ROOT / "specs"
    return sorted(p for p in d.glob("*.json") if p.is_file()) if d.is_dir() else []


# ============================================================
# R1: 遗留评估集不许复活
# ============================================================


class TestRetiredEvalSetsDoNotComeBack:
    """⭐ R1：三份遗留评估集 json 不许回来。"""

    def test_retired_eval_sets_do_not_exist_in_specs(self):
        offenders = [name for name in RETIRED_EVAL_SETS if (REPO_ROOT / "specs" / name).exists()]
        assert not offenders, (
            "这些遗留评估集又出现了（切片 4 · 4-4a 已删除）⇒ 出现**第二份**"
            "答案文本/动作套件 ⇒ 两份会漂，而门禁只读一份 ⇒ 另一份是装饰:\n  "
            + "\n  ".join(offenders)
        )

    def test_specs_dir_is_not_empty(self):
        """扫描面自检：`specs/` 下确实有 json（防「扫错目录 = 永远绿」）。"""
        assert _specs_jsons(), "specs/ 下一个 json 都没有 ⇒ 守卫失明"

    def test_no_code_references_the_retired_file_names(self):
        """⭐ 代码里不许再引用这些文件名（AST 字符串常量口径，docstring 不算）。

        ⚠️ 为什么不用正则扫全文：注释与 docstring 里提到旧文件名是**历史记录**
        （守卫、台账、注释都要写它们的名字）⇒ 用正则会把"文档写了这件事"
        误判成"代码还在用"。
        """
        offenders = []
        for f in _code_files():
            rel = _rel(f)
            if rel in EXEMPT_CODE_FILES:
                continue
            blob = "\n".join(_string_literals(f))
            for name in RETIRED_EVAL_SETS:
                if name in blob:
                    offenders.append(f"{rel} 引用了 {name}")
        assert not offenders, (
            "代码里又引用了已删除的遗留评估集 ⇒ 机制被悄悄接回去了:\n  " + "\n  ".join(offenders)
        )


# ============================================================
# R2: 答案文本套件的真相源 = 包
# ============================================================


class TestAnswerTextSuiteTruthSourceIsThePack:
    """⭐ R2：答案文本套件只有一个真相源 —— 包。"""

    def test_no_other_json_in_specs_carries_a_golden_set(self):
        """`specs/` 下不许再有第二份带 `golden_set` 段的 json。"""
        offenders = []
        for p in _specs_jsons():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and "golden_set" in data:
                offenders.append(_rel(p))
        assert not offenders, (
            "这些文件里又出现了 `golden_set` 段 ⇒ 仓库级有了第二份答案文本套件:\n  "
            + "\n  ".join(offenders)
        )

    def test_runner_reads_the_pack_golden_set(self):
        """runner 真的返回**包里那份**的用例（新口径字段齐全、没有 expected_intent）。"""
        from app.evaluation import runner

        cases = runner.load_golden_set()
        assert cases, "runner 读到空评估集 —— 门禁会全绿但什么都没测"

        import yaml

        pack_golden = REPO_ROOT / "packs" / "equipment_ops" / "eval" / "golden.yaml"
        expected = yaml.safe_load(pack_golden.read_text(encoding="utf-8"))["cases"]
        assert [c["id"] for c in cases] == [c["id"] for c in expected], (
            "runner 读到的用例与包里的黄金集不是同一批 ⇒ 真相源分叉了"
        )
        for case in cases:
            assert "expected_notices" in case, (
                f"用例 {case.get('id')} 缺新口径字段 expected_notices ⇒ "
                "它读的不是包里那份（包黄金集用新口径）"
            )
            assert "expected_intent" not in case, (
                f"用例 {case.get('id')} 还带 expected_intent ⇒ "
                "这是旧口径的评估集（意图识别已在切片 1 删除）"
            )


# ============================================================
# R3: 动作守门套件的真相源 = 仓库级 task-action json
# ============================================================


class TestTaskActionSuiteTruthSource:
    """⭐ R3：动作守门套件只装它自己，且不许再混装答案文本用例。"""

    def test_runner_points_at_the_repo_level_task_suite(self):
        from app.evaluation import runner

        path = runner.TASK_CASES_PATH.resolve()
        assert path == TASK_ACTION_SUITE_PATH.resolve(), (
            f"动作守门套件的真相源是 {path}，不是 {TASK_ACTION_SUITE_PATH} "
            "⇒ 两个入口两个常量被改成了一处"
        )

    def test_task_suite_exists_and_holds_only_task_cases(self):
        assert TASK_ACTION_SUITE_PATH.exists(), f"动作守门套件不存在: {TASK_ACTION_SUITE_PATH}"
        data = json.loads(TASK_ACTION_SUITE_PATH.read_text(encoding="utf-8"))
        assert "task_cases" in data, "动作守门套件里没有 task_cases 段"
        assert "golden_set" not in data, (
            "动作守门套件里混进了 `golden_set` 段 ⇒ 两套件又混装在一个文件里"
        )

    def test_no_other_json_in_specs_carries_task_cases(self):
        offenders = []
        for p in _specs_jsons():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if (
                isinstance(data, dict)
                and "task_cases" in data
                and p.resolve() != (TASK_ACTION_SUITE_PATH.resolve())
            ):
                offenders.append(_rel(p))
        assert not offenders, (
            "仓库级又出现了第二份带 `task_cases` 段的 json ⇒ 动作守门套件真相源分叉:\n  "
            + "\n  ".join(offenders)
        )

    def test_task_suite_keeps_negative_cases(self):
        """负向用例（`expect_gate=fail`）是"守门器确实会红"的唯一 CI 级证据。

        ⚠️ 只有正向用例的话，一个"把所有账本都判通过"的守门器也能让 CI 全绿。
        """
        data = json.loads(TASK_ACTION_SUITE_PATH.read_text(encoding="utf-8"))
        negatives = [c for c in data["task_cases"] if c.get("expect_gate") == "fail"]
        assert negatives, "动作守门套件里没有负向用例（expect_gate=fail）⇒ 守门器恒真也能让 CI 全绿"


# ============================================================
# R4: 判定层金标 = 教学包自足副本
# ============================================================


class TestJudgmentGoldenSetIsSelfContained:
    """⭐ R4：带 `expected_intent` 的金标只存在于**教学包**里。"""

    def test_judgment_golden_set_lives_inside_the_teaching_package(self):
        assert JUDGMENT_GOLDEN_PATH.exists(), (
            f"判定层金标副本不存在: {JUDGMENT_GOLDEN_PATH} —— "
            "判定层基准必须有自足副本（它已随切片 1 整体搬进教学包）"
        )
        data = json.loads(JUDGMENT_GOLDEN_PATH.read_text(encoding="utf-8"))
        cases = data.get("golden_set") or []
        assert cases, "判定层金标副本是空的"
        assert all("expected_intent" in c for c in cases), (
            "判定层金标副本里有用例缺 expected_intent ⇒ 它不是那份带意图标注的金标"
        )

    def test_judgment_bench_reads_the_teaching_copy(self):
        from app.evaluation import judgment_bench

        assert judgment_bench.GOLDEN_SET_PATH.resolve() == JUDGMENT_GOLDEN_PATH.resolve(), (
            f"判定层基准读的是 {judgment_bench.GOLDEN_SET_PATH}，"
            f"不是教学包副本 {JUDGMENT_GOLDEN_PATH}"
        )

    def test_product_evaluation_dir_has_no_second_judgment_golden_set(self):
        """`app/evaluation/` 下不许再放一份带 `expected_intent` 的 json。"""
        eval_dir = BACKEND_ROOT / "app" / "evaluation"
        offenders = []
        for p in sorted(eval_dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and "golden_set" in data:
                offenders.append(_rel(p))
        assert not offenders, (
            "产品侧又出现了一份带 `golden_set` 段的 json ⇒ 判定层金标没随教学包走:\n  "
            + "\n  ".join(offenders)
        )


# ============================================================
# R5: 退役脚本不许复活
# ============================================================


class TestRetiredDevScriptsDoNotComeBack:
    """⭐ R5：一次性迁移脚本与基线测量脚本都不许回来。"""

    def test_retired_dev_scripts_do_not_exist(self):
        offenders = [rel for rel in RETIRED_DEV_SCRIPTS if (REPO_ROOT / rel).exists()]
        assert not offenders, "这些脚本又出现了（切片 4 · 4-4a 已退役）:\n  " + "\n  ".join(
            offenders
        )

    def test_the_frozen_baseline_table_still_declares_itself_frozen(self):
        """切片 0 基线表必须**仍然**声明自己是冻结快照。

        ⚠️ 为什么还要这条：那张表的生成脚本已退役（它依赖已删除的评估集），
        ⇒ 表不再可重跑 ⇒ 它只能作为**历史快照**存在。
        若有人把它当成"现状表"引用，就是在拿切片 0 的数字回答今天的问题。
        """
        doc = REPO_ROOT / "docs" / "baseline" / "slice0-baseline.md"
        assert doc.exists(), "切片 0 基线表不见了"
        text = doc.read_text(encoding="utf-8")
        # ⚠️ 判据**必须够具体**：只查「冻结」二字出现过 ⇒ 一次提及就能过
        #   （4-4a 给表加的抬头里也写着「冻结的历史快照」⇒ 替掉正文那句，
        #    抬头那句还在 ⇒ 守卫照样绿 ⇒ 那条变异就成了装饰）。
        # ⇒ 真正承载「不再刷新」这个意思的是**「不再刷新」**这句声明本身。
        assert "不再刷新" in text, (
            "切片 0 基线表不再声明自己被冻结 ⇒ 它会被误当成现状表"
        )
