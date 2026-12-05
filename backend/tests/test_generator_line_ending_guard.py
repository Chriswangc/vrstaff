"""
=============================================================
守卫: **生成器**写文件必须按字节写（LF），不得用 `write_text`
=============================================================

⭐⭐ 为什么要有这条守卫（2026-12-05 切片 1 实测踩到）

    `Path.write_text` 在 Windows 上默认把 `\\n` 转成 `\\r\\n`
    ⇒ 一次「生成」就把 LF 文件变成 CRLF。

    而本仓 `.gitattributes` 规定 `* text=auto eol=lf` / `*.md eol=lf`
    / `*.json eol=lf` / `*.yaml eol=lf` ⇒ git 于是报
    「CRLF will be replaced by LF」。

    ⭐⭐ **更要命的是**: 本仓大量守卫与变异用**行锚点**（`^...$` / `$`）比对
    ⇒ CRLF 让 `\\r` 混进行尾 ⇒ 锚点失配 ⇒
    **症状（守卫红 / 变异静默跳过）与「写错了」完全一样**。

    ⚠️ **最毒的一层**: 手工把文件归一化回 LF 只是治标 ——
    只要**生成器**还在用 `write_text`，下次跑一次 `--write` 就又变回去。
    ⇒ 实测就发生过: README 手工归一化后，
    `readme_test_counts.py` 一次 `--write` 立刻把它变回 CRLF。
    ⇒ **根因必须在生成器里修** ⇒ 这条守卫钉的就是生成器。

判据

    R1  **仓库产物生成器**（`backend/scripts/dev/**` 里会写盘的那批）
        不得用 `write_text` 写文件 ⇒ 除非显式给了 `newline="\\n"`
        （`newline=""` 也算合法：它让 Python **不做**任何转换）。

    R2  反向自检: 判据本身必须**能报出问题** ——
        造一条用 `write_text` 的假生成器 ⇒ 必须被报出来。

⭐ 扫描范围只覆盖**会写盘**的生成器：
    `write_text` 本身在只读场景（夹具、临时文件）是无害的
    ⇒ 一刀切禁掉会逼人用更糟的办法 ⇒ 反而降低守卫的可信度。
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
DEV_SCRIPTS = BACKEND_ROOT / "scripts" / "dev"

#: 明确豁免的脚本（逐个写明理由 —— 豁免本身也要可审）
#: ⚠️ 豁免列表为空是**目标状态**；每加一条都要写清「为什么它写的东西不受行尾影响」。
EXEMPT: dict[str, str] = {
    "gen_mock_docs.py": "仓库根的 mock 文档生成器，产物不进 git（生成即用）",
    "dump_supervisor_topology.py": "产物是 .mmd / .svg 拓扑 dump（切片 4 随旧编排一起删）",
    "probe_intent_baseline_compare.py": "一次性探针，产物在临时目录",
    "probe_mutation_cost_model.py": "一次性探针，写的是临时坏文件（故意）",
    "fake_llm_server.py": "写的是运行时统计（临时目录），不是仓库产物",
    "check_requirements.py": "写的是指纹 stamp（单行，无行尾语义）",
    "probe_tool_span_latency.py": "一次性探针，产物在临时目录",
    "backend_case_evidence.py": "写的是实测快照（.json，运行时产物）",
    "probe_pack_loading.py": "写的是临时目录里的**坏包夹具**（用完即弃，不进仓库）",
}

#: `newline=""` / `newline="\n"` ⇒ 合法（不做任何转换 / 强制 LF）
_LEGAL_NEWLINE = {"", "\n"}


def _is_write_text_call(node: ast.Call) -> bool:
    """是不是 `x.write_text(...)` 调用？"""
    func = node.func
    return isinstance(func, ast.Attribute) and func.attr == "write_text"


def _newline_kwarg(call: ast.Call) -> str | None:
    """取 `newline=` 的字面量值；没有这个 kwarg ⇒ None。"""
    for kw in call.keywords:
        if kw.arg == "newline":
            if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                return kw.value.value
            return None  # 非常量 ⇒ 判为「不可判定」⇒ 交给人工看
    return None


def _writes_to_disk(node: ast.Call) -> bool:
    """这个 `write_text` 是不是写**仓库里的文件**？

    ⚠️ 判据: 接收者是 `Path(...).write_text` / `DST.write_text` 这类
    **属性调用**（不是 `f.write_text(...)` 的临时句柄写法）。
    临时目录的产物由 EXEMPT / 逐个说明覆盖。
    """
    func = node.func
    assert isinstance(func, ast.Attribute)
    return not (isinstance(func.value, ast.Name) and func.value.id in {"f", "fh"})


def _offenders(path: Path) -> list[str]:
    """返回该脚本里「会写盘且用了 write_text（且没给合法 newline）」的行号。"""
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:  # pragma: no cover —— 非 UTF-8 文件不看
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:  # pragma: no cover —— 语法错由别的守卫管
        return []
    bad: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not _is_write_text_call(node):
            continue
        if not _writes_to_disk(node):
            continue
        newline = _newline_kwarg(node)
        if newline is not None and newline in _LEGAL_NEWLINE:
            continue
        bad.append(f"{path.name}:{node.lineno}")
    return bad


# ------------------------------------------------------------
# R1: 仓库产物生成器不得用 write_text
# ------------------------------------------------------------


def test_dev_generators_do_not_use_write_text_for_repo_files():
    """仓库产物生成器必须按字节写（或显式 `newline=""` / `newline="\\n"`）。"""
    problems: list[str] = []
    for path in sorted(DEV_SCRIPTS.rglob("*.py")):
        name = path.name
        if name in EXEMPT:
            continue
        problems.extend(_offenders(path))
    assert not problems, (
        "这些生成器用 `write_text` 写仓库文件 ⇒ Windows 上会把 LF 变成 CRLF ⇒ "
        "① git 报「CRLF will be replaced by LF」；"
        "② **行锚点**（`^...$`）失配 ⇒ 守卫假红 / 变异静默跳过。"
        "⇒ 改用 `write_bytes(text.encode(\"utf-8\"))`，"
        "或显式 `newline=\"\\n\"`（`newline=\"\"` 亦可）。\n"
        f"  offenders: {problems}"
    )


def test_repo_tracked_text_files_are_lf():
    """⭐ **行锚点目标的**文件必须是 LF（行锚点失配 ⇒ 守卫假红 / 变异静默跳过）。

    ⚠️ 范围为什么**不是**「全部被跟踪的文本文件」:
      本仓 `core.autocrlf=true` ⇒ Windows 上 checkout 出来的**大部分**文件
      在工作区是 CRLF（实测 136 个），而 **index 里全是 LF**
      ⇒ git 提交时会归一化 ⇒ **它不是缺陷**。

    ⇒ 真正有风险的是**行锚点打在哪**：那些文件一旦是 CRLF，
    `^...$` / `$` 锚点就会失配 ⇒ 变异被**静默跳过**
    （症状「一切正常」与「锚点写错了」完全一样）。

    ⇒ 所以这里钉的是「**变异/守卫的锚点目标**」——
    恰好是那些 CRLF 会造成实际伤害的文件。
    """
    import pathlib
    import sys as _sys

    _sys.path.insert(0, str(BACKEND_ROOT))
    from scripts.dev import ci_timeout_budget  # noqa: PLC0415

    offenders: list[str] = []
    for entry in ci_timeout_budget.registry_entry_list():
        target = pathlib.Path(str(entry[1]))
        if not target.exists():
            continue
        if b"\r\n" in target.read_bytes():
            offenders.append(f"{target.name} :: {entry[0]}")
    assert not offenders, (
        f"{len(offenders)} 个**行锚点目标**文件在工作区是 CRLF ⇒ "
        "`^...$` / `$` 锚点会失配 ⇒ 变异被**静默跳过**（症状与「锚点写错了」"
        "完全一样）⇒ 必须归一化成 LF。\n  " + "\n  ".join(offenders[:20])
    )


# ------------------------------------------------------------
# R2: 反向自检 —— 判据本身必须能报出问题
# ------------------------------------------------------------


def test_detects_write_text_without_newline(tmp_path):
    """⭐ 用 `write_text` 且不给 `newline` 的假生成器 ⇒ 必须被报出来。"""
    fake = tmp_path / "fake_generator.py"
    fake.write_text(
        "from pathlib import Path\n"
        "DST = Path('x.json')\n"
        "def main():\n"
        "    DST.write_text('{}', encoding='utf-8')\n",
        encoding="utf-8",
        newline="\n",
    )
    problems = _offenders(fake)
    assert problems, "用 write_text 写仓库文件的假生成器必须被报出来"
    assert "fake_generator.py:4" in problems, problems


def test_allows_write_bytes_and_legal_newline(tmp_path):
    """合法写法（`write_bytes` / `newline=""` / `newline="\\n"`）⇒ 不许报。"""
    good = tmp_path / "good_generator.py"
    good.write_text(
        "from pathlib import Path\n"
        "DST = Path('x.json')\n"
        "def main():\n"
        "    DST.write_bytes(b'{}')\n"
        "    DST.write_text('{}', encoding='utf-8', newline='')\n"
        "    DST.write_text('{}', encoding='utf-8', newline='\\n')\n",
        encoding="utf-8",
        newline="\n",
    )
    assert not _offenders(good), "合法写法不该被报出来"


def test_detector_actually_finds_a_real_offender(tmp_path):
    """⭐ 判据必须**真的**能找到一个已知有问题的写法（否则它可能整体失明）。"""
    bad = tmp_path / "bad_generator.py"
    bad.write_text(
        "from pathlib import Path\n"
        "DST = Path('x.json')\n"
        "def main():\n"
        "    DST.write_text('{}', encoding='utf-8')\n",
        encoding="utf-8",
        newline="\n",
    )
    found = _offenders(bad)
    assert len(found) == 1, f"应当恰好找到 1 处, 实际 {found}"
