"""
=============================================================
守卫: 变异矩阵**切片归属台账**的渲染口径（2026-12-05 切片 1）
=============================================================

⭐⭐ 为什么要有这条守卫（实测揪出来的真 bug）

    `docs/baseline/mutation-matrix-freeze.md` 的 §3「切片 1 会作废的锚点
    （按目标文件）」**一直显示「（无）」** —— 而实际上**有 28 个目标文件**
    指向切片 1 会被删/重写的代码。

    根因: `by_target` 的值是 `Counter`，键是 **int**（切片号 1），
    而渲染时查的是 `c.get("1")`（**字符串**）⇒ 永远查不到 ⇒ 静默空集。

    ⭐⭐ **症状（表看起来完全正常）与「口径写错了」一模一样** ——
    「（无）」本身就是一个合法的渲染结果 ⇒ 没有任何报错、没有任何异常。
    ⇒ 而这张表的**唯一用途**就是回答「哪些锚点会作废」⇒
    它一直显示「（无）」= **这张表在回答问题的能力上是死的**，
    而没有一个人发现。

    ⇒ 同族的静默失效还有一处：`counts.get('0', 0)` 之类
    —— 字符串键在 **dict** 上永远 miss，在 **Counter** 上永远 miss，
    只有在 `str` 化的 dict 上才 work ⇒ 两种写法混用时**看起来都正常**。

判据

    R1  §3 必须列出**真实存在**的切片 1 目标文件
        （拿 `build()` 的事实做对照，不是拿文档自身）
    R2  §3 的行数必须等于事实里的切片 1 目标文件数
    R3  ⭐ 反向自检: 键类型写错（int → str）时，判据**必须**报出来
        —— 否则这条守卫自己也会变成「永远绿」的许愿

⚠️ 这些用例必须能**变红**才算有效守卫:
  · `c.get("1")` 改回字符串键 ⇒ R1 + R2 + R3 全红
  · 渲染改成永远输出「（无）」⇒ R1 红
  · 判据被改成永远返回空 ⇒ R3 红
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

from scripts.dev import map_mutation_matrix_to_slices as mx  # noqa: E402

FREEZE_DOC = REPO_ROOT / "docs" / "baseline" / "mutation-matrix-freeze.md"


def _module() -> object:
    """按路径加载脚本（它不在包的可导入面上 ⇒ 用 spec 加载）。"""
    spec = importlib.util.spec_from_file_location(
        "_mx_probe", BACKEND_ROOT / "scripts" / "dev" / "map_mutation_matrix_to_slices.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------
# 事实（纯函数，不读文档）
# ------------------------------------------------------------


def _slice1_targets(data: dict) -> dict[str, int]:
    """事实侧：切片 1 的目标文件 → 锚点数。

    ⚠️ 键是 **int**（Counter 的键）⇒ 这里用 `c.get(1)`。
    守卫与渲染**必须用同一个口径**，否则测的就是"渲染器的 bug"，
    而守卫自己也就是同款 bug 的复制品。
    """
    out: dict[str, int] = {}
    for target, counts in data["by_target"].items():
        n = counts.get(1)
        if n:
            out[target] = n
    return out


def _rendered_slice1_rows(markdown: str) -> list[tuple[str, int]]:
    """文档侧：§3 表格里列出的 (目标文件, 锚点数)。"""
    rows: list[tuple[str, int]] = []
    in_section = False
    for line in markdown.splitlines():
        if line.startswith("## 3."):
            in_section = True
            continue
        if in_section and line.startswith("## "):
            break
        if not in_section or not line.startswith("| `"):
            continue
        parts = [p.strip() for p in line.strip("|").split("|")]
        if len(parts) != 2:
            continue
        target = parts[0].strip("`")
        try:
            rows.append((target, int(parts[1])))
        except ValueError:
            continue
    return rows


# ------------------------------------------------------------
# R1 / R2: 文档必须与事实一致
# ------------------------------------------------------------


def test_freeze_doc_lists_every_slice1_target():
    """§3 必须列出事实里的**每一个**切片 1 目标文件。"""
    data = mx.build()
    expected = _slice1_targets(data)
    assert expected, "事实侧一个切片 1 目标文件都没有 ⇒ 先确认口径没写错"

    markdown = FREEZE_DOC.read_text(encoding="utf-8")
    rendered = dict(_rendered_slice1_rows(markdown))
    missing = sorted(set(expected) - set(rendered))
    assert not missing, (
        f"冻结台账 §3 漏掉了 {len(missing)} 个「切片 1 会作废」的锚点目标文件: {missing}"
        f" ⇒ 这张表的用途正是回答「哪些锚点会作废」⇒ 漏列 = 表在这个问题上是死的"
    )


def test_freeze_doc_slice1_counts_match_facts():
    """§3 每一行的锚点数必须与事实一致（不只是"有没有"，还有"多少"）。"""
    data = mx.build()
    expected = _slice1_targets(data)
    markdown = FREEZE_DOC.read_text(encoding="utf-8")
    rendered = dict(_rendered_slice1_rows(markdown))
    wrong = {
        target: (rendered[target], count)
        for target, count in expected.items()
        if target in rendered and rendered[target] != count
    }
    assert not wrong, f"冻结台账 §3 的锚点数与事实不符: {wrong}"


def test_freeze_doc_total_matches_registry():
    """台账 §1「合计」必须等于注册表的实数（它是脚本算的，不手抄）。"""
    data = mx.build()
    markdown = FREEZE_DOC.read_text(encoding="utf-8")
    assert f"**{data['total']}**" in markdown, (
        f"冻结台账 §1 的合计与注册表实数({data['total']})不符 ⇒ 跑 "
        "`python backend/scripts/dev/map_mutation_matrix_to_slices.py --write`"
    )


def test_freeze_doc_equals_freshly_rendered_markdown():
    """⭐ 落盘台账必须**等于**当前脚本渲染出来的 Markdown。

    ⭐⭐ 为什么这条不能省（实测踩到的坑）:
      只把「文档」对照「事实」(`build()`) 是不够的 —— **`build()` 不经过渲染** ⇒
      渲染函数里的口径 bug（键类型写错 ⇒ 渲染出「（无）」）**照样绿**。
      ⇒ 必须再钉一层：「文档 == 现在渲染出来的样子」⇒ 渲染改了它就红。

    ⇒ 这条守卫与 `test_freeze_doc_lists_every_slice1_target` 是**两件不同的事**：
      前者钉「事实 ↔ 文档」，这条钉「渲染器 ↔ 文档」。
      少了任一条，就有一类 bug 从缝里漏过去。
    """
    data = mx.build()
    rendered = mx.render_markdown(data)
    on_disk = FREEZE_DOC.read_text(encoding="utf-8")
    assert rendered.strip() == on_disk.strip(), (
        "落盘的冻结台账与当前脚本渲染出来的 Markdown 不一致 ⇒ "
        "要么台账过期（跑 `python backend/scripts/dev/map_mutation_matrix_to_slices.py --write`），"
        "要么**渲染器的口径坏了**（本次实测: `c.get(\"1\")` 查 Counter 的 int 键 ⇒ "
        "永远空 ⇒ §3 一直显示「（无）」⇒ 28 个目标文件被静默藏起来）"
    )


# ------------------------------------------------------------
# R3: 反向自检 —— 判据本身必须能报出问题
# ------------------------------------------------------------


def test_detects_string_key_mismatch():
    """⭐ 键类型写错（int → str）时，事实侧必须**认不出**切片 1 ⇒ 判据必须红。

    ⭐ 这条是本守卫的牙齿所在: 原来的 bug 就是 `c.get("1")`（字符串）
    查 `Counter`（int 键）⇒ 永远空 ⇒ 而「空」本身是合法结果 ⇒ 没人发现。

    ⇒ 这里**故意**用字符串键取一遍 ⇒ 断言它拿不到东西
    ⇒ 证明「int 键」这件事是**可判定的**，不是"看起来对"。
    """
    data = mx.build()
    by_target = data["by_target"]

    string_keyed = {t: c for t, c in by_target.items() if c.get("1")}
    int_keyed = _slice1_targets(data)

    assert int_keyed, "int 键口径必须拿得到东西（否则测不出差异）"
    assert not string_keyed, (
        "字符串键口径居然也拿到了东西 ⇒ 说明 by_target 的键是 str "
        "⇒ 本守卫的 int 键口径就错了 ⇒ 整条守卫在测一个不存在的问题"
    )


def test_rendered_section_is_not_empty_when_facts_exist():
    """事实侧有切片 1 目标时，文档 §3 绝不能是「（无）」。"""
    data = mx.build()
    assert _slice1_targets(data), "事实侧为空 ⇒ 先确认口径"

    markdown = FREEZE_DOC.read_text(encoding="utf-8")
    section = markdown.split("## 3.", 1)[-1].split("\n## ", 1)[0]
    assert "（无）" not in section, (
        "冻结台账 §3 显示「（无）」但事实侧有切片 1 目标文件 ⇒ "
        "这是**键类型不匹配**（Counter 的键是 int，查 str 永远 miss）"
        "⇒ 该表的用途正是回答「哪些锚点会作废」⇒ 显示「（无）」= 表是死的"
    )
