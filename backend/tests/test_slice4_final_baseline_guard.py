"""
=============================================================
守卫: **切片 4 终测标尺表**不许腐化（切片 4 · 4-5 新）
=============================================================
批次: 切片 4 · 2026-12-07（4-5 终测标尺）

⭐ 为什么要有这条守卫
-------------------
切片 4 的验收写死两条（规约切片表）：「**AGENTS.md 不超过 600 行**；
**标尺数字全部落盘**」⇒ 4-5 交付一张**终点表**
（`docs/baseline/slice4-final-baseline.md` + `.json`）。

⚠️ 而「一张表」本身是最容易腐烂的东西：数字手抄 ⇒ 必然漂；
漂了没人抓 ⇒ 表就在骗人。**切片 0 那张起点表就是这么退役的**
（它的测量脚本依赖的三份遗留评估集被删 ⇒ 脚本没法重跑 ⇒
「看起来还能刷新」的按钮成了装饰 ⇒ 表也没法再校验过期）。

⇒ 这条守卫把那张表钉住：

  **R1** 表与**现在的实测**一致（`--check` 绿）
        —— 过期的表 = 骗人的表 ⇒ 红。
  **R2** 「起点」列的每个数字都能在**冻结的起点表**里找到
        —— 起点是历史事实，抄本漂了就红（抄本与出处不许各说各话）。
  **R3** 「未跑 / 不作结论」那一节的**每一项**都在场
        —— 少写一项 = 把一次没做的测量说成做了（**skip ≠ 通过**）。
  **R4** 人看的 MD 与机器读的 JSON **不许分叉**（MD 的数 = JSON 的数）。
  **R5** ⭐ **反向自检**：判据本身必须**能报出问题**
        —— 喂一份**故意改坏**的产物进去 ⇒ 必须报出差异
        （否则 R1 是「永远绿」的许愿）。

⚠️ 这些用例必须能**变红**才算有效守卫
  · 把 `--check` 的比较改成永远通过 ⇒ R1 + R5 红
  · 把「起点」抄本里的数字改掉 ⇒ R2 红
  · 从 MD 里删掉「未跑」那一节 ⇒ R3 红
  · 让 MD 与 JSON 各说各话 ⇒ R4 红
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(BACKEND_ROOT / "scripts" / "dev"))

from scripts.dev import measure_slice4_final as ruler  # noqa: E402

MD_PATH = ruler.MD_OUT
JSON_PATH = ruler.JSON_OUT
SLICE0_DOC = ruler.SLICE0_DOC


def _md_text() -> str:
    return MD_PATH.read_text(encoding="utf-8")


def _json_data() -> dict:
    return json.loads(JSON_PATH.read_text(encoding="utf-8"))


# ============================================================
# R1: 表与实测一致（过期的表 = 骗人的表）
# ============================================================


def test_final_baseline_is_not_stale():
    """已落盘的终点表必须与**现在的实测**一致。

    ⚠️ 判据 = 工具自己的 `check()`（**唯一**口径出处）⇒
      守卫与生成器不会各写一套「什么算过期」。
    """
    problems = ruler.check(ruler.compute())
    assert not problems, (
        "终点标尺表已过期（或读不到）：\n  " + "\n  ".join(problems) + "\n"
        "⇒ 跑 `python -m scripts.dev.measure_slice4_final --write` 刷新"
    )


# ============================================================
# R2: 「起点」列的抄本不许漂（起点是历史事实）
# ============================================================


#: ⭐ 起点列的键 → **冻结起点表里的行标题片段**（交叉核对的锚）
#:
#: ⚠️ 为什么是「片段 + 可多个」而不是「精确行标题」：
#:   · 领域字面量那个数（**53 处 / 19 文件** = PACK_LITERALS 全集口径）写在
#:     冻结表的 §2.1（三套口径那张表）里，**不在** §1 那一行
#:     ⇒ 只锚 §1 的行会找不到 ⇒ 锚必须是「片段」且可指向多行。
#:   · 为什么不用「数字在文里出现过就算」：
#:     存在性判据**太弱** —— 某个数只要在冻结表**任何地方**出现过就通过
#:     （例如「31」在冻结表的脚注里出现过 ⇒ 把状态键的起点改成 31 也照样绿）
#:     ⇒ 改成「**对应行**里出现」：先按行标题定位到那一行，再看数在不在**那一行**里。
#:   · 行标题改了就红 ⇒ 映射不会静默腐烂。
SLICE0_ROW_LABELS: dict[str, tuple[str, ...]] = {
    "backend_unit": ("后端单测",),
    "backend_e2e": ("后端 E2E",),
    "frontend_unit": ("前端单测",),
    "frontend_e2e": ("前端 E2E",),
    "kernel_graph": ("运行期图",),
    "state_keys": ("状态键",),
    "domain_literals": ("领域字面量", "PACK_LITERALS"),
    "eval_suites": ("评测集",),
    "judgment_layer": ("判定层",),
    "mutation_matrix": ("变异矩阵",),
}


def _slice0_rows() -> dict[str, str]:
    """冻结起点表里「行标题 → 该行的文本」。"""
    rows: dict[str, str] = {}
    for line in SLICE0_DOC.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.startswith("|") or not stripped.endswith("|"):
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if len(cells) < 2:
            continue
        rows.setdefault(cells[0], " ".join(cells[1:]))
    return rows


def _rows_for(rows: dict[str, str], fragments: tuple[str, ...]) -> str:
    """把「行标题含这些片段」的行文本拼起来。"""
    hits = [text for label, text in rows.items() if any(f in label for f in fragments)]
    return " ".join(hits)


def test_slice0_start_column_matches_the_frozen_snapshot():
    """起点列的**每个数字**都必须出现在冻结起点表的**对应行**里。

    ⭐ 为什么不是「等于某个写死的数」：
      写死的数在起点表被修订时**悄悄失效** ⇒ 反例变 no-op。
    ⭐⭐ 为什么不是「在文里出现过就行」：
      存在性判据**太弱**（实测：把状态键的起点改成 31 —— 31 在冻结表的脚注里
      出现过 ⇒ 弱判据照样绿）⇒ 判据必须**定位到行**。
    """
    rows = _slice0_rows()
    missing = []
    for key, value in ruler.SLICE0_START.items():
        fragments = SLICE0_ROW_LABELS.get(key)
        assert fragments is not None, f"起点列的 {key} 没有对应的冻结表行标题 ⇒ 映射漏了"
        row_text = _rows_for(rows, fragments)
        assert row_text, f"冻结起点表里找不到含 {fragments} 的行 ⇒ 表的结构变了"
        for num in re.findall(r"\d+", value):
            if num not in row_text:
                missing.append(f"{key}（{'/'.join(fragments)} 行）的 {num}")
    assert not missing, (
        "起点列里这些数字在冻结起点表的**对应行**里**找不到** ⇒ 抄本与出处漂了:\n  "
        + "\n  ".join(missing)
        + "\n⇒ 起点是**历史事实**，抄错了等于把起点擦掉"
    )


def test_slice0_row_labels_are_all_mapped():
    """冻结表里那几行**都要**能定位到 ⇒ 少映射一行 = 少核一行。"""
    rows = _slice0_rows()
    unmapped = [
        label
        for key, fragments in SLICE0_ROW_LABELS.items()
        for label in fragments
        if not _rows_for(rows, (label,))
    ]
    assert not unmapped, f"冻结起点表里找不到这些行（表被改了？）：{unmapped}"


def test_final_table_actually_shows_the_start_column():
    """终点表必须**真的有**「起点 → 终点」这一列（不是只有终点）。"""
    text = _md_text()
    assert "切片 0 起点" in text, "终点表里没有「起点」列 ⇒ 答不出「改成了什么样」"
    for key, value in ruler.SLICE0_START.items():
        head = value.split(" ")[0]
        assert head in text, f"起点列里没有 {key} 那一行（缺 {head!r}）"


# ============================================================
# R3: 「未跑 / 不作结论」必须逐项在场
# ============================================================


def test_not_measured_section_lists_every_item():
    """⚠️ **未跑 ≠ 通过** —— 每一项「没跑的测量」都必须在表里点名。

    ⭐ 判据落在**项名**上（不是「有没有类似的一节」）⇒
      改个措辞糊弄过去会被抓。
    """
    text = _md_text()
    missing = [name for name, _why in ruler.NOT_MEASURED if name not in text]
    assert not missing, (
        "终点表里少了这些「未跑 / 不作结论」的项:\n  "
        + "\n  ".join(missing)
        + "\n⇒ 少写一项 = 把一次没做的测量从结论里抹掉"
    )


def test_not_measured_section_cannot_be_dropped_entirely():
    """整节被删 ⇒ 红（哪怕项名在别处出现过也不算数）。

    ⭐⭐ 判据落在**标题行**上（`^## … 未跑 / 不作结论`），不是「文中出现过这七个字」
      —— 本轮实测踩到：表头的引言里也写了「另有『未跑 / 不作结论』一节」
      ⇒ 只查「出现过」⇒ 删掉整节**照样绿** ⇒ 弱判据静默失效
      （与 4-4a 那次「关键词出现过」的教训同款）。
    """
    text = _md_text()
    assert re.search(r"^##\s.*未跑 / 不作结论", text, re.M), (
        "终点表里没有「未跑 / 不作结论」的**标题行** ⇒ 那一节被删了（或被降级成正文）"
        " ⇒ 没法读出边界"
    )


def test_residue_section_is_present_and_not_claimed_as_pass():
    """「已知残留」这一节必须在场 —— 残留**不是**「通过」。

    ⭐ 4-6 起判据**跟着数据走**（不能只判「有没有那七个字」）：
      · **有**残留 ⇒ 必须标出「尚未完全成立」（不许读起来像已解决）
      · **无**残留 ⇒ 必须显式写「无残留」，且**不许**再留「尚未完全成立」
        的旧措辞 ⇒ 否则表会**同时**说「已清零」和「尚未成立」
        ⇒ 读者无从判断，表格就在骗人。
    """
    text = _md_text()
    assert "已知残留" in text, "终点表里没有「已知残留」这一节 ⇒ 残留被藏起来了"
    details = (_json_data().get("domain_literals") or {}).get("details") or []
    if details:
        assert "尚未完全成立" in text, (
            "「已知残留」里还有条目，却没有标出它**尚未**成立 ⇒ 读起来像已解决"
        )
    else:
        assert "无残留" in text, "残留已清零 ⇒ 这一节必须**显式**写「无残留」"
        assert "尚未完全成立" not in text, (
            "残留已清零，表里却还写着「尚未完全成立」⇒ 两句话互相打架 ⇒ 表在骗人"
        )


def test_residue_section_lists_every_hit():
    """「已知残留」里**每一条**命中都必须点名（不许只写一句总结）。

    ⭐ 为什么要这条：
      R4 只核对**数字**（MD 与 JSON 里的 int）⇒ 「有 3 处残留」但表里
      只列了 1 个文件，R4 照样绿 ⇒ 少列的那两条**没人看得见**。
    """
    text = _md_text()
    details = (_json_data().get("domain_literals") or {}).get("details") or []
    missing = [det["file"] for det in details if det["file"] not in text]
    assert not missing, (
        "终点表里少了这些残留条目 ⇒ 残留被藏起来了:\n  " + "\n  ".join(missing)
    )


# ============================================================
# R4: MD 与 JSON 不许分叉
# ============================================================


def test_markdown_and_json_agree():
    """⚠️ 两份产物同源 ⇒ 不许各说各话（否则读者读到的那份可能是旧的）。

    ⭐ 判据 = **每个终点数字**都必须在 MD 里出现
      （数字取自 JSON ⇒ JSON 改了就必然对不上）。
    """
    text = _md_text()
    data = _json_data()
    missing: list[str] = []

    def _walk(prefix: str, node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in {"cases_source", "details"}:
                    continue
                _walk(f"{prefix}.{key}" if prefix else key, value)
            return
        if isinstance(node, list):
            return
        if isinstance(node, int) and str(node) not in text:
            missing.append(f"{prefix} = {node}")

    _walk("", data)
    assert not missing, (
        "这些数字在 JSON 里有、在 MD 里**找不到** ⇒ 两份产物分叉了:\n  "
        + "\n  ".join(missing)
    )


# ============================================================
# R5: 反向自检 —— 判据本身必须能报出问题
# ============================================================


def test_check_reports_a_tampered_artifact():
    """喂一份**故意改坏**的产物进去 ⇒ 必须报出差异。

    ⭐ 为什么必须单独一条：
      R1 依赖「产物与实测一致」这个**前提** ⇒ 若 `check()` 变成永远返回空，
      R1 照样绿 ⇒ 那条守卫就是**许愿**。
      ⇒ 这里直接喂坏数据 ⇒ `check()` 必须报警。
    """
    data = ruler.compute()
    tampered = json.loads(json.dumps(data))
    tampered["kernel_graph"]["business_nodes"] = 999  # 谎报成 999 个节点
    problems = ruler.check(data, stored=tampered)
    assert problems, "喂一份改坏的产物，`check()` 居然说没问题 ⇒ 判据坏了（R1 是许愿）"
    assert any("business_nodes" in p for p in problems), (
        "报错没指向被改坏的那一项:\n  " + "\n  ".join(problems)
    )


def test_check_accepts_the_real_artifact():
    """反向自检的另一半：好数据 ⇒ **不许**报错（否则它是"永远红"）。"""
    problems = ruler.check(ruler.compute(), stored=_json_data())
    assert not problems, (
        "好数据被判成有问题 ⇒ 判据过头了:\n  " + "\n  ".join(problems)
    )


# ============================================================
# R7: 表里指向的**文件**必须真的存在（否则那张表在指路到虚空）
# ============================================================


def test_referenced_files_in_the_table_exist():
    """表里提到的每个**文件路径**都必须存在。

    ⭐⭐ 为什么必须这条（**本轮实测踩到**）：
      终点表 §2 指名了几条守卫（谁在钉哪条不变量）——
      而我第一版把 LLM 预算守卫写成了 `tests/kernel/test_llm_call_budget_guard.py`
      ⇒ **那个文件根本不存在**（真名是 `tests/test_llm_call_budget.py`）
      ⇒ 表在指路到虚空 ⇒ 读者按它去找会一无所获。
      ⇒ 「落点指向的文件必须存在」这条纪律（AGENTS.md 文档地图那条）
      在**这张表**上同样成立。

    ⚠️ 判据 = **路径真的存在**（不是「看起来像路径」）。
    """
    text = _md_text()
    candidates = set(re.findall(r"`([A-Za-z0-9_./\-]+\.(?:py|json|md|yaml))`", text))
    missing = []
    for raw in sorted(candidates):
        rel = raw.replace("\\", "/")
        if rel.startswith(("backend/", "docs/", "packs/", "specs/")):
            target = REPO_ROOT / rel
        else:
            target = BACKEND_ROOT / rel
        if not target.exists():
            missing.append(rel)
    assert not missing, (
        "终点表里指向这些**不存在的文件** ⇒ 表在指路到虚空:\n  " + "\n  ".join(missing)
    )


# ============================================================
# R6: 生成器必须**只依赖还存在的东西**（切片 0 退役的教训）
# ============================================================


def test_generator_has_a_runnable_entry_point():
    """测量器必须**可重跑** —— 有 `--write` / `--check` 两个入口。

    ⚠️ 切片 0 的测量脚本退役的教训：输入没了 ⇒ 「可重跑」是装饰
      ⇒ 表也没法再校验过期 ⇒ 所以这条守住「入口还在、且真的跑得动」。
    """
    src = Path(ruler.__file__).read_text(encoding="utf-8")
    assert "--write" in src and "--check" in src, "测量器没有 --write / --check ⇒ 没法刷新也没法查过期"


def test_generator_does_not_depend_on_the_retired_eval_sets():
    """⚠️ 生成器**不许**引用已退役的三份遗留评估集（切片 4 · 4-4a 已删）。

    ⇒ 引用了就等于把「退役」复活 ⇒ 表会**静默**退化成「读别的文件」。
    """
    src = Path(ruler.__file__).read_text(encoding="utf-8")
    for retired in (
        "evaluation-golden-set.json",
        "evaluation-multihop-set.json",
        "dispatch-injection-golden-set.json",
    ):
        assert retired not in src, f"测量器引用了已退役的 {retired} ⇒ 它跑不动 / 或读错文件"
