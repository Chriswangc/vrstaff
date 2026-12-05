"""
============================================================
readme_test_counts.py — README 里的测试数**由收集数生成**, 不手写
                              （PRD F-04-d · 2026-11-19 UX-v4）
============================================================

⭐ 为什么要有这个脚本:
  README 曾经有两处后端测试数：徽章写 2080、正文写 2248 —— 同一件事
  两个数，读者挑一个记。这不是笔误，是**手写数字必然漂移**的必然结果:
  每加一条测试，两处都得记得改，而没人记得。

  ⇒ 现在：数字只有一个出处 —— **收集数**
      · 后端 = `pytest tests/ --collect-only -q` 的收集条数
      · 前端 = `frontend/tests/**` 里 `it(`/`test(` 的静态计数（保守下界）
  ⇒ 脚本把它写进 `docs/test-counts.json`（**生成产物**）并改写 README 的
    徽章与正文 ⇒ README 里的数**不是手写的**，是生成出来的。

⭐ 用法:
    python -m scripts.dev.readme_test_counts --json     # 看当前值
    python -m scripts.dev.readme_test_counts --write    # 刷新生成产物 + README
    python -m scripts.dev.readme_test_counts --check    # README 与生成产物是否一致

⭐ 为什么守卫**不**要求 README 的数永远等于当前收集数:
  精确值每加一条测试就过期 ⇒ 每批都要改 README ⇒ 改到最后没人改 ⇒ 又是漂移
  （`tests/test_docs_interview_numbers_guard.py` 记着这条教训）。
  ⇒ 守卫卡的是**说谎**（吹大）与**口径分裂**（两处不一致），
    "数字变老"由 `python -m scripts.dev.readme_test_counts --write` 主动刷新。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
REPO_ROOT = BACKEND_ROOT.parent
README = REPO_ROOT / "README.md"
ARTIFACT = REPO_ROOT / "docs" / "test-counts.json"

#: 前端测试用例的静态计数模式（vitest 的 it() / test()）
FRONTEND_CASE_RE = re.compile(r"\b(?:it|test)\s*\(")

#: README 徽章里后端/前端测试数的形状
BACKEND_BADGE_RE = re.compile(r"(badge/backend-)(\d+)(%20passed)")
FRONTEND_BADGE_RE = re.compile(r"(badge/frontend-)(\d+)(%20passed)")

#: README 正文里后端/前端测试数的形状（与徽章同值）。
#: ⭐ 数字段同时接受**占位字母**（N/M/A/B）⇒ 第一次生成时 README 里写的是占位符,
#:   脚本照样能替换 ⇒ 文档第一次落地不必手填数字。
BACKEND_BODY_RE = re.compile(r"(后端\s+)([0-9]+|N)(\s*条)")
FRONTEND_BODY_RE = re.compile(r"(前端\s+)([0-9]+|M)(\s*条)")

#: README 正文里 L0 / L1~L5 的拆分
L0_RE = re.compile(r"(L0 工业基线\s+)([0-9]+|A)")
LEARN_RE = re.compile(r"(L1~L5 教学\s+)([0-9]+|B)")

#: README 目录树里 tests/ 那行的形状
TREE_TESTS_RE = re.compile(
    r"(tests/\s+#\s*)([0-9]+|N)( tests\(L0\s+)([0-9]+|A)(\s*\+\s*learn_l1\.\.l5\s+)([0-9]+|B)(\))"
)

#: L1~L5 教学用例在**收集 id** 里的标识（注意 pytest 的 id 带仓库前缀 `backend/tests/…`）
_LEARN_MARK = "/learn_l"


def backend_collect_ids() -> list[str]:
    """跑一次 pytest 收集, 返回全部测试 id（**一次**收集给出两个口径）。"""
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/",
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
            "pytest 收集失败（守卫无法判断数字有没有吹大）:\n"
            f"--- stdout ---\n{proc.stdout[-2000:]}\n--- stderr ---\n{proc.stderr[-2000:]}"
        )
    return [line.strip() for line in proc.stdout.splitlines() if "::" in line]


def frontend_static_count() -> int:
    """前端测试文件的静态用例计数（保守下界）。"""
    total = 0
    tests_dir = REPO_ROOT / "frontend" / "tests"
    for path in sorted(tests_dir.rglob("*")):
        if path.suffix not in (".ts", ".tsx") or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        total += len(FRONTEND_CASE_RE.findall(text))
    return total


def compute_counts() -> dict:
    """算出三份口径: 后端总数 / L1~L5 教学数 / 前端静态数。"""
    ids = backend_collect_ids()
    backend = len(ids)
    learn = len([i for i in ids if _LEARN_MARK in i])
    return {
        "backend_total": backend,
        "backend_learn_l1_l5": learn,
        "backend_l0": backend - learn,
        "frontend_static": frontend_static_count(),
    }


def render_readme(text: str, counts: dict) -> str:
    """按生成值改写 README 的徽章与正文（**逐字**替换，不留半截旧数）。"""
    backend = counts["backend_total"]
    frontend = counts["frontend_static"]
    l0 = counts["backend_l0"]
    learn = counts["backend_learn_l1_l5"]

    text = BACKEND_BADGE_RE.sub(lambda m: f"{m.group(1)}{backend}{m.group(3)}", text)
    text = FRONTEND_BADGE_RE.sub(lambda m: f"{m.group(1)}{frontend}{m.group(3)}", text)
    text = BACKEND_BODY_RE.sub(lambda m: f"{m.group(1)}{backend}{m.group(3)}", text)
    text = FRONTEND_BODY_RE.sub(lambda m: f"{m.group(1)}{frontend}{m.group(3)}", text)
    text = L0_RE.sub(lambda m: f"{m.group(1)}{l0}", text)
    text = LEARN_RE.sub(lambda m: f"{m.group(1)}{learn}", text)
    text = TREE_TESTS_RE.sub(
        lambda m: f"{m.group(1)}{backend}{m.group(3)}{l0}{m.group(5)}{learn}{m.group(7)}", text
    )
    return text


def write(counts: dict) -> None:
    """落盘两个文件 —— ⚠️ **按字节写**，不用 `write_text`。

    ⭐⭐ 为什么（Windows 坑，2026-12-05 实测）:
      `Path.write_text` 在 Windows 上默认把 `\\n` 转成 `\\r\\n` ⇒
      一次 `--write` 就把 LF 文件变成 CRLF ⇒
      而本仓的 `.gitattributes` 规定 `* text=auto eol=lf` / `*.md eol=lf`
      ⇒ git 于是报「CRLF will be replaced by LF」，
      **更要命的是**基于 `$` 锚点的变异/守卫会因此失配。

      ⇒ 生成器自己把行尾搞坏 ⇒ 它就成了 CRLF 的**源头** ⇒
      下一个人手工归一化也没用，下次 `--write` 又变回去。
      ⇒ 根因必须在**生成器**里修。
    """
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_bytes(
        (json.dumps(counts, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    readme = README.read_text(encoding="utf-8")
    README.write_bytes(render_readme(readme, counts).encode("utf-8"))


def _as_int(raw: str) -> int | None:
    """占位字母（未生成）⇒ None。"""
    return int(raw) if raw.isdigit() else None


def check(counts: dict) -> list[str]:
    """README 与生成产物/当前收集数是否一致。返回问题清单（空 = 一致）。"""
    problems: list[str] = []
    readme = README.read_text(encoding="utf-8")

    backend_badges = [int(m.group(2)) for m in BACKEND_BADGE_RE.finditer(readme)]
    frontend_badges = [int(m.group(2)) for m in FRONTEND_BADGE_RE.finditer(readme)]
    backend_bodies = [_as_int(m.group(2)) for m in BACKEND_BODY_RE.finditer(readme)]
    frontend_bodies = [_as_int(m.group(2)) for m in FRONTEND_BODY_RE.finditer(readme)]
    l0_values = [_as_int(m.group(2)) for m in L0_RE.finditer(readme)]
    learn_values = [_as_int(m.group(2)) for m in LEARN_RE.finditer(readme)]
    tree_matches = list(TREE_TESTS_RE.finditer(readme))

    if not backend_badges:
        problems.append("README 里找不到后端测试数的徽章 ⇒ 守卫失明")
    if not backend_bodies:
        problems.append("README 里找不到正文的后端测试数 ⇒ 守卫失明")
    if not tree_matches:
        problems.append("README 目录树里找不到 tests/ 那行 ⇒ 守卫失明")

    if any(v is None for v in backend_bodies + frontend_bodies + l0_values + learn_values):
        problems.append(
            "README 里还有**占位符**没被替换 ⇒ 跑一次 "
            "`python -m scripts.dev.readme_test_counts --write`"
        )

    if backend_badges and backend_bodies and all(v is not None for v in backend_bodies):
        if set(backend_badges) != set(backend_bodies):  # type: ignore[arg-type]
            problems.append(
                f"README 徽章写 {backend_badges} 条后端测试, 正文写 {backend_bodies} 条 ⇒ 同一件事两个数"
            )
    if frontend_badges and frontend_bodies and all(v is not None for v in frontend_bodies):
        if set(frontend_badges) != set(frontend_bodies):  # type: ignore[arg-type]
            problems.append(
                f"README 徽章写 {frontend_badges} 条前端测试, 正文写 {frontend_bodies} 条 ⇒ 同一件事两个数"
            )
    if (
        l0_values
        and learn_values
        and l0_values[0] is not None
        and learn_values[0] is not None
        and l0_values[0] + learn_values[0] != counts["backend_total"]
    ):
        problems.append(
            f"README 说 L0 {l0_values[0]} + L1~L5 {learn_values[0]} = "
            f"{l0_values[0] + learn_values[0]}, 实际收集数 {counts['backend_total']} ⇒ 拆分对不上"
        )
    for m in tree_matches:
        tree_total = _as_int(m.group(2))
        if tree_total is not None and tree_total != counts["backend_total"]:
            problems.append(
                f"README 目录树说 {tree_total} tests, 实际收集数 {counts['backend_total']} ⇒ 吹大了"
            )
    if backend_badges and backend_badges[0] > counts["backend_total"]:
        problems.append(
            f"README 说 {backend_badges[0]} 条后端测试, 实际只收集到 {counts['backend_total']} 条 ⇒ 吹大了"
        )
    if frontend_badges and frontend_badges[0] > counts["frontend_static"]:
        problems.append(
            f"README 说 {frontend_badges[0]} 条前端测试, 实际静态计数只有 {counts['frontend_static']} 条 ⇒ 吹大了"
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    counts = compute_counts()
    if "--json" in argv:
        print(json.dumps(counts, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    if "--write" in argv:
        write(counts)
        print(f"已刷新 {ARTIFACT.relative_to(REPO_ROOT)} 与 README")
        return 0
    if "--check" in argv:
        problems = check(counts)
        if problems:
            for p in problems:
                print(f"  - {p}")
            return 1
        print("README 测试数与收集数一致")
        return 0
    print(json.dumps(counts, ensure_ascii=False, indent=2, sort_keys=True))
    print("用法: --json | --write | --check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
