"""
============================================================
守卫: 变异清单**本身**的有效性（锚点 / 目标文件 / 用例文件）
  —— 让"锚点写错"从**静默跳过**变成一条会红的检查（2026-10-23）
============================================================

⭐ 背景: 变异验证脚本有一条**安静**的失效路径 ——
  锚点在本 checkout 里**命中 0 次** ⇒ 那条变异被判成"本 checkout 不适用"
  而**跳过** ⇒ "那条性质本轮没有被验证" —— 而症状("一切正常")与
  "变异写错了"**完全一样**, 没有任何报错。

  2026-10-23 实测: 同伴新增的办公室场景变异锚点写成
  `' office-badge-breathe'`(引号后多一个空格), 代码里是
  `'office-badge-breathe'` ⇒ 命中 0 次 ⇒ 静默跳过 ⇒ CI 的"0 跳过"闸门红。
  ⚠️ 而"锚点写错"与"这条变异不适用于本 checkout"**没法从症状上区分** ——
    所以它必须有一条**会红**的常驻守卫, 而不是靠人记得去跑自检。

本守卫做两件事:

  R1  真清单必须健康
      （跑脚本自带的 `--check-anchors`: 锚点恰好命中 1 次 /
        目标文件在 / 用例文件在 / .py 替换后仍能编译）

  R2  ⭐ 反向自检: 判据本身必须**能报出问题** ——
      造一条坏条目(锚点打空 / 打重 / 目标缺失 / 用例缺失 / 改出语法错)
      ⇒ 必须报出问题; 造一条好条目 ⇒ 必须**不**报。
      ⚠️ 没有 R2, 这条守卫就只是"永远绿"的许愿:
        哪怕 _registry_problems 被改成永远返回空, 它照样绿。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 锚点计数被改坏(不再数命中次数 / 只看有没有命中) ⇒ R2 全红
  · 判据被改成"永远返回空列表" ⇒ R2 全红
  · 真清单里出现锚点打空/打重的条目 ⇒ R1 红
  · `--check-anchors` 分支被删掉 ⇒ R1 红(退出码非 0)
============================================================
"""

import ast
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.dev import verify_e2e_catches_regressions as vm  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_REL = Path("scripts") / "dev" / "verify_e2e_catches_regressions.py"


def _healthy_entry(tmp_path: Path) -> list:
    """一条**健康**的合成条目: 目标存在、锚点恰好命中 1 次、用例文件存在。

    ⚠️ 必须显式 newline="\\n": write_text 在 Windows 上默认把 "\\n"
    转成 "\\r\\n" ⇒ 行尾多一个 "\\r" ⇒ `^alpha = 1$` 这种锚点**匹配不到**
    ⇒ 夹具自己就成了"坏条目"(2026-10-23 实踩: 三条用例因此变红)。
    仓库的 .gitattributes 规定 `* text=auto eol=lf`, 所以夹具也必须是 LF。
    """
    target = tmp_path / "sample.py"
    target.write_text("alpha = 1\nbeta = 2\n", encoding="utf-8", newline="\n")
    return [
        (
            "合成健康条目",
            target,
            r"^alpha = 1$",
            "alpha = 3  # 变异",
            ["tests/test_mutation_registry_guard.py"],
        )
    ]


# ------------------------------------------------------------
# R1: 真清单必须健康
# ------------------------------------------------------------


def test_real_registry_is_healthy():
    """真清单跑一遍自检: 必须 0 问题、退出码 0。

    ⭐ 这一条是"锚点写错"唯一的**常驻**防线: 变异脚本本身把锚点
    不匹配当成"跳过", 不会失败 —— 只有这条守卫会红。
    """
    proc = subprocess.run(
        [sys.executable, str(BACKEND_ROOT / SCRIPT_REL), "--check-anchors"],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode == 0, f"变异清单自检没过(rc={proc.returncode}):\n{out}"
    assert "锚点全部恰好命中 1 次" in out, f"自检输出不像成功:\n{out}"


# ------------------------------------------------------------
# R2: 判据本身必须能报出问题（反向自检）
# ------------------------------------------------------------


def test_detects_anchor_miss(tmp_path):
    """锚点命中 0 次 ⇒ 必须报出来（这正是同伴那条的形态）。"""
    entries = _healthy_entry(tmp_path)
    name, target, _pattern, _replacement, tests = entries[0]
    entries[0] = (name, target, r"^gamma = 3$", "gamma = 4  # 变异", tests)
    problems = vm._registry_problems(entries)
    assert problems, "锚点命中 0 次必须被报出来"
    assert any("命中 0 次" in p for p in problems), problems


def test_detects_duplicate_anchor(tmp_path):
    """锚点命中多次 ⇒ 必须报出来（变异落到哪一处全靠"谁先出现"= 不可复现）。"""
    entries = _healthy_entry(tmp_path)
    name, target, _pattern, _replacement, tests = entries[0]
    entries[0] = (name, target, r"^(alpha|beta) = \d$", "alpha = 9  # 变异", tests)
    problems = vm._registry_problems(entries)
    assert problems, "锚点命中多次必须被报出来"
    assert any("命中 2 次" in p for p in problems), problems


def test_detects_missing_target_file(tmp_path):
    """目标文件不存在 ⇒ 必须报出来（那条变异会被判成"跳过"）。"""
    entries = _healthy_entry(tmp_path)
    name, _target, pattern, replacement, tests = entries[0]
    entries[0] = (name, tmp_path / "nope.py", pattern, replacement, tests)
    problems = vm._registry_problems(entries)
    assert problems, "目标文件缺失必须被报出来"
    assert any("目标文件不存在" in p for p in problems), problems


def test_detects_missing_test_file(tmp_path):
    """用例文件不存在 ⇒ 必须报出来（守卫压根不会跑 = 假绿）。"""
    entries = _healthy_entry(tmp_path)
    name, target, pattern, replacement, _tests = entries[0]
    entries[0] = (name, target, pattern, replacement, ["tests/test_zzz_不存在.py"])
    problems = vm._registry_problems(entries)
    assert problems, "用例文件缺失必须被报出来"
    assert any("用例文件不存在" in p for p in problems), problems


def test_detects_broken_python_syntax(tmp_path):
    """.py 替换后语法错 ⇒ 必须报出来（守卫根本没跑 = 假绿）。"""
    entries = _healthy_entry(tmp_path)
    name, target, pattern, _replacement, tests = entries[0]
    entries[0] = (name, target, pattern, "alpha = (  # 变异", tests)
    problems = vm._registry_problems(entries)
    assert problems, "替换后语法错必须被报出来"
    assert any("语法错误" in p for p in problems), problems


def test_healthy_entry_reports_nothing(tmp_path):
    """健康条目 ⇒ **不许**报问题（反向敏感性: 证明判据不是"永远报"）。"""
    problems = vm._registry_problems(_healthy_entry(tmp_path))
    assert problems == [], f"健康条目不该有问题, 却报了: {problems}"


def test_registry_is_still_a_literal_list():
    """清单必须仍是**字面量列表** —— CI 的「报告条数」那一步靠 AST 数它。

    ⭐ 场景（2026-10-23 批次 7-O 实测踩到）：`--only` 子集过滤原先把
    `BEHAVIOR_MUTATIONS` **重新赋值**成一个 ListComp ⇒ CI 里
    `print(len(node.value.elts))` 就是 **AttributeError**
    ⇒ job 红在「报告条数」这一步 ⇒ 真正的变异验证**根本没开始**
    ⇒ 而且症状（CI 红）完全看不出是"名单被改成 ListComp"造成的。
    ⇒ 修法: 名单保持字面量列表, 过滤结果另起名字。
    ⇒ 本条把那个依赖**钉住**: 以后谁再动名单的形态, 这里立刻红。
    """
    path = Path(vm.__file__)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: dict[str, int] = {}
    for node in ast.walk(tree):
        for tgt in getattr(node, "targets", []):
            if isinstance(tgt, ast.Name) and tgt.id in {
                "BEHAVIOR_MUTATIONS",
                "TEST_MUTATIONS",
            }:
                assert isinstance(node.value, ast.List), (
                    f"{tgt.id} 必须是**字面量列表**, 现在是 {type(node.value).__name__}"
                    " —— CI 的「报告条数」那一步按 AST 取 .elts"
                )
                found[tgt.id] = len(node.value.elts)
    assert found.get("BEHAVIOR_MUTATIONS", 0) > 0, "没找到行为变异名单"
