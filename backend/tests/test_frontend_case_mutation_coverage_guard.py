"""
=============================================================
守卫: 前端守卫的**用例级**覆盖矩阵 —— 每条 it() 都必须有一条
      **冲着它来**的变异（2026-10-24, 批次 7-U）
=============================================================

⭐ 为什么要有这条守卫（背景）:
  批次 7-I 的教训是「可计算 ≠ 看得见」; 本条是它的**用例级**版本:
  「这个守卫文件红过」≠「这条用例断言的性质被证明过」。

  审计实测（报告 §27 覆盖矩阵）: traceDegradation.test.tsx 的 11 条用例里
  只有 **2** 条有专属变异 ⇒ 另 **9** 条**彻底没人证明** ——
  而文件级覆盖报告显示「这个文件已覆盖」⇒ 缺口被**掩盖**了。

  ⇒ 本守卫把覆盖矩阵落到**用例级**: 一条用例 ↔ 一条专属变异, **一一对应**。
  ⇒ 任何一条**新增**用例没登记 ⇒ 本守卫立刻红。

  ⭐⭐ 批次 7-V（2026-10-24）把覆盖面从 1 个文件扩到 **3 个**（53 条用例）:
    traceDegradation 11 + officeScene 27 + virtualOffice 15。
    实测推翻了这张表里的旧结论: officeScene 的 27 条里**不是**"19 条级联",
    而是 **18 条彻底没人证明**（9 条各打红 1 条, 剩下 18 条一个变异都碰不到）;
    virtualOffice 的 15 条里**全部**被某个变异碰得到, 但有 **2 条**
    （工位顺序两条）只是被**别的**变异顺带弄红 ⇒ 性质同样没人证明。

本守卫做两件事:
  R1  真矩阵健康
      · 清单里的用例集合 == 测试文件里 it() 的集合（不多不少, 双向）
      · 每条用例登记的变异**真实存在**于注册表
      · 那条变异**挂着**这个测试文件（否则「冲着它来」不成立）
      · ⭐ **同一个文件内**, 一条变异不能被两条用例认领（一对一）
        ⇒ **跨文件共享允许**（同一条变异在两个文件里各认领一次）
      · 挂在受管测试文件上的变异**必须**被该文件的某条用例认领
  R2  ⭐ 反向自检: 判据本身必须**能报出问题** ——
      造坏清单(漏用例 / 变异名不存在 / 变异挂错文件 / 同文件内一条变异被两条用例认领 /
      变异没人认领) ⇒ 必须报出问题; 造好清单 ⇒ 必须**不**报。
      ⚠️ 没有 R2, 这条守卫就只是「永远绿」的许愿。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 变异注册表里那条变异的**名字**被改 ⇒ 清单里的名字取不到 ⇒ R1 红
  · 判据被改成「永远返回空列表」 ⇒ R2 全红
=============================================================
"""

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.dev import ci_timeout_budget  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
FRONTEND_ROOT = REPO_ROOT / "frontend"
MANIFEST_PATH = Path(__file__).resolve().parent / "data" / "frontend_case_coverage.json"

#: `it('xxx', ...)` / `test("xxx", ...)` 的第一个参数 —— **用例名**。
#: ⚠️ 只认**字面量**第一个参数: 用例名必须能从源码里**机械地**读出来,
#:   否则「清单 == 用例集合」这条比对就靠人眼 ⇒ 守不住。
_CASE_RE = re.compile(r"""\b(?:it|test)\(\s*(['"])(.+?)\1""")


def _load_manifest(path: Path = MANIFEST_PATH) -> dict:
    """读覆盖矩阵。`_` 开头的键是说明文字, 不是「文件 → 用例」映射。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def _cases_in_test_file(path: Path) -> list[str]:
    """从测试文件里读出全部用例名（保持源码顺序, 去重）。"""
    text = path.read_text(encoding="utf-8")
    seen: list[str] = []
    for m in _CASE_RE.finditer(text):
        if m.group(2) not in seen:
            seen.append(m.group(2))
    return seen


def _registry_by_label(entries: list) -> dict:
    """变异名 → [(目标文件, 挂的用例文件列表), ...]。

    ⚠️ 注册表里**允许同名**条目 ⇒ 用 list 存, 不覆盖。
    """
    out: dict[str, list] = {}
    for label, target, _pattern, _replacement, tests in entries:
        out.setdefault(label, []).append((target, list(tests)))
    return out


def _coverage_problems(manifest: dict, frontend_root: Path, entries: list) -> list[str]:
    """覆盖矩阵健康检查 —— **纯函数**（反向自检直接调用它）。"""
    problems: list[str] = []
    by_label = _registry_by_label(entries)

    for rel, cases in sorted(manifest.items()):
        fpath = frontend_root / rel
        if not fpath.exists():
            problems.append(f"清单里的测试文件不存在: {rel}")
            continue
        actual = _cases_in_test_file(fpath)

        # ① 双向: 测试文件里有、清单里没有 ⇒ 新增用例没登记
        for case in actual:
            if case not in cases:
                problems.append(
                    f"{rel}: 用例「{case}」没有登记覆盖变异 ⇒ 它断言的性质没人证明"
                )
        # ② 清单里有、测试文件里没有 ⇒ 清单过期（用例被删/改名）
        for case in cases:
            if case not in actual:
                problems.append(f"{rel}: 清单里的用例「{case}」在测试文件里已不存在(清单过期)")

        # ③ 登记的变异必须真实存在, 且挂在这个测试文件上
        for case, label in sorted(cases.items()):
            hits = by_label.get(label)
            if not hits:
                problems.append(f"{rel}: 用例「{case}」登记的变异「{label}」在注册表里不存在")
                continue
            if not any(rel in tests for _target, tests in hits):
                problems.append(
                    f"{rel}: 用例「{case}」登记的变异「{label}」没有挂到这个测试文件"
                    " ⇒ 它不是「冲着这条用例来」的"
                )

    # ④ 同一个文件内, 一条变异不能被两条用例认领（「冲着它来」= 一对一）
    #    ⭐⭐ **跨文件共享是允许的**（2026-10-24, 批次 7-V 实测后才放开的）:
    #      同一个行为被**两份守卫文件**各自断言时（例如「概览失败 → 显式错误态」
    #      在 officeScene 与 virtualOffice 里各有一条用例）, 一条变异挂两个文件
    #      才是**诚实的** —— 它在每个文件里各自证明了一件事。
    #      ⇒ 判据必须按**文件**分组: 跨文件不算"一条变异认领两条用例",
    #        同文件内才算（那才是"一条变异冒充两件事"）。
    #    ⚠️ 旧口径（全局一对一）与规则⑤**互斥**: 一条变异挂两个受管文件时,
    #      规则⑤要求它在**两个文件里都被认领** ⇒ 全局一对一必然报冲突。
    owners: dict[tuple[str, str], list[str]] = {}
    for rel, cases in manifest.items():
        for case, label in cases.items():
            owners.setdefault((rel, label), []).append(f"{rel}::{case}")
    for (rel, label), who in sorted(owners.items()):
        if len(who) > 1:
            problems.append(
                f"{rel}: 变异「{label}」被 {len(who)} 条用例认领"
                " ⇒「冲着它来」必须一对一(同一个文件内)"
            )

    # ⑤ 挂在受管测试文件上的变异必须被某条用例认领
    #    （否则它实际打红的那条用例**没人认领** ⇒ 那个性质仍然没人证明）
    claimed_by_file: dict[str, set[str]] = {}
    for rel, cases in manifest.items():
        claimed_by_file.setdefault(rel, set()).update(cases.values())
    for label, hits in sorted(by_label.items()):
        for _target, tests in hits:
            for rel in manifest:
                if rel in tests and label not in claimed_by_file.get(rel, set()):
                    problems.append(
                        f"{rel}: 变异「{label}」挂在这个测试文件上却没有用例认领它"
                        " ⇒ 它实际打红的那条用例没人认领"
                    )
    return problems


# ------------------------------------------------------------
# R1: 真矩阵必须健康
# ------------------------------------------------------------


def test_real_coverage_matrix_is_healthy():
    """真清单 + 真注册表 ⇒ 必须 0 问题。

    ⭐ 这一条是「用例级缺口」唯一的**常驻**防线: 新加一条 it() 而忘了登记
    专属变异, 只有这条守卫会红（变异脚本只管"锚点写没写错", 不管覆盖）。
    """
    manifest = _load_manifest()
    entries = ci_timeout_budget.registry_entry_list()
    problems = _coverage_problems(manifest, FRONTEND_ROOT, entries)
    assert problems == [], "用例级覆盖矩阵有问题:\n  - " + "\n  - ".join(problems)


# ------------------------------------------------------------
# R2: 判据本身必须能报出问题（反向自检）
# ------------------------------------------------------------


def _real_manifest() -> dict:
    return _load_manifest()


def _real_entries() -> list:
    return ci_timeout_budget.registry_entry_list()


def test_detects_unregistered_case():
    """新增一条 it() 没登记 ⇒ 必须报出来（这正是本守卫存在的理由）。"""
    manifest = _real_manifest()
    rel = "tests/traceDegradation.test.tsx"
    victim = sorted(manifest[rel])[0]
    manifest[rel] = {k: v for k, v in manifest[rel].items() if k != victim}
    problems = _coverage_problems(manifest, FRONTEND_ROOT, _real_entries())
    assert problems, "漏登记的用例必须被报出来"
    assert any("没有登记覆盖变异" in p for p in problems), problems


def test_detects_stale_case_in_manifest():
    """清单里留着已不存在的用例 ⇒ 必须报出来（清单过期会被误当成"已覆盖"）。"""
    manifest = _real_manifest()
    rel = "tests/traceDegradation.test.tsx"
    manifest[rel]["早已删除的用例"] = sorted(manifest[rel].values())[0]
    problems = _coverage_problems(manifest, FRONTEND_ROOT, _real_entries())
    assert problems, "清单里过期的用例必须被报出来"
    assert any("已不存在" in p for p in problems), problems


def test_detects_unknown_mutation_label():
    """登记了注册表里没有的变异名 ⇒ 必须报出来。"""
    manifest = _real_manifest()
    rel = "tests/traceDegradation.test.tsx"
    case = sorted(manifest[rel])[0]
    manifest[rel][case] = "这条变异在注册表里根本不存在"
    problems = _coverage_problems(manifest, FRONTEND_ROOT, _real_entries())
    assert problems, "指向不存在变异的用例必须被报出来"
    assert any("在注册表里不存在" in p for p in problems), problems


def test_detects_mutation_attached_to_another_file():
    """登记的变异挂在**别的**测试文件上 ⇒ 必须报出来（那就不是「冲着它来」）。"""
    manifest = _real_manifest()
    rel = "tests/traceDegradation.test.tsx"
    case = sorted(manifest[rel])[0]
    entries = _real_entries()
    victim = manifest[rel][case]
    entries = [
        (label, target, pattern, repl, ["tests/别的文件.test.tsx"])
        if label == victim
        else (label, target, pattern, repl, tests)
        for label, target, pattern, repl, tests in entries
    ]
    problems = _coverage_problems(manifest, FRONTEND_ROOT, entries)
    assert problems, "挂错文件的变异必须被报出来"
    assert any("没有挂到这个测试文件" in p for p in problems), problems


def test_detects_one_mutation_claimed_by_two_cases():
    """**同一个文件内**一条变异被两条用例认领 ⇒ 必须报出来（「冲着它来」必须一对一）。"""
    manifest = _real_manifest()
    rel = "tests/traceDegradation.test.tsx"
    cases = sorted(manifest[rel])
    manifest[rel][cases[1]] = manifest[rel][cases[0]]
    problems = _coverage_problems(manifest, FRONTEND_ROOT, _real_entries())
    assert problems, "一条变异被两条用例认领必须被报出来"
    assert any("一对一" in p for p in problems), problems


def test_allows_cross_file_sharing(tmp_path):
    """⭐ 跨文件共享**不许**被误报（2026-10-24, 批次 7-V）。

    ⭐ 为什么必须显式钉住这条: 同一个行为被两份守卫文件各自断言时,
    **一条**变异挂两个文件才是诚实的 —— 它在每个文件里各自证明了一件事。
    ⇒ 判据按**文件**分组（见 `_coverage_problems` ④）;
    ⇒ 而「跨文件共享必须被允许」这件事本身, 一旦判据被改回全局一对一
    就会**静默**把共享判成冲突 ⇒ 那时候清单会红, 但红的原因没人看得懂。

    ⭐ 2026-12-16 S5: 旧版依赖 officeScene/virtualOffice 两份已删守卫文件的
    真实共享条目; 现在自家夹具自带两份测试文件 + 一条挂两个文件的变异
    (判据与产品内容解耦, 不再随某份守卫退役而失效)。
    """
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    for name in ("a.test.tsx", "b.test.tsx"):
        (tests_dir / name).write_text("it('共享用例', () => {})\n", encoding="utf-8")
    manifest = {
        "tests/a.test.tsx": {"共享用例": "跨文件共享变异"},
        "tests/b.test.tsx": {"共享用例": "跨文件共享变异"},
    }
    entries = [
        (
            "跨文件共享变异",
            tmp_path / "target.ts",
            r"^a$",
            "b",
            ["tests/a.test.tsx", "tests/b.test.tsx"],
        )
    ]
    problems = _coverage_problems(manifest, tmp_path, entries)
    assert problems == [], f"跨文件共享被误判成冲突 / 夹具不干净: {problems}"


def test_detects_unclaimed_mutation():
    """挂着这个测试文件、却没有任何用例认领的变异 ⇒ 必须报出来。"""
    manifest = _real_manifest()
    rel = "tests/traceDegradation.test.tsx"
    entries = _real_entries()
    entries.append(
        ("没人认领的变异", BACKEND_ROOT / "app" / "x.py", r"^a$", "b", [rel])
    )
    problems = _coverage_problems(manifest, FRONTEND_ROOT, entries)
    assert problems, "没人认领的变异必须被报出来"
    assert any("没有用例认领它" in p for p in problems), problems


def test_healthy_manifest_reports_nothing():
    """真清单 + 真注册表 ⇒ 判据**不许**报问题（反向敏感性: 证明不是「永远报」）。"""
    problems = _coverage_problems(_real_manifest(), FRONTEND_ROOT, _real_entries())
    assert problems == [], f"健康矩阵不该有问题, 却报了: {problems}"
