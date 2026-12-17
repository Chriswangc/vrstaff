#!/usr/bin/env python
"""「图谱包过滤谓词」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
`scope_cypher` 此前**一个测试都没有** ⇒ 它把谓词插到"最后一个 RETURN 之前"
⇒ 带 `WITH` 的查询语法错（实测事故：台账 §3.3）—— 而没人发现，
因为**没有守卫**。

本脚本对**产品代码**做真实变异：改产品代码 → 跑守卫 → 必须变红 → 还原。

四种变异对应四种"插错位置/插丢"的路径：
  ① 谓词插在**最后一个 RETURN 之前**（旧实现）⇒ 带 WITH 的查询语法错
  ② 已有 WHERE 时也插在 RETURN 之前 ⇒ WHERE 子句被拆开
  ③ **不屏蔽字符串字面量** ⇒ 字面量里的 RETURN 被当成子句边界
  ④ 谓词挂在 WITH **之后** ⇒ 同样生成 `WITH … WHERE … RETURN …`

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` 到临时目录，
    在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_graph_tool_pack_filter_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。

⚠️ 两种模式都要**串行**跑。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

TARGET_FILE = "tests/kernel/test_graph_tool_pack_filter.py"

#: 用例都住在 `TestPackPredicatePlacement` 类里 ⇒ node id 必须带类名。
_CLS = "TestPackPredicatePlacement"


def _node(name: str) -> str:
    """带类前缀的 node id。"""
    return f"{_CLS}::{name}"

#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
MUTATIONS = [
    (
        "谓词插在最后一个 RETURN 之前（旧实现）",
        "app/agent/kernel/graph_tool.py",
        [(
            "    return _insert(cypher, boundary.start(), f\"WHERE {predicate}\")\n",
            "    marker = masked.rfind(\"RETURN\")\n"
            "    if marker == -1:\n"
            "        return cypher\n"
            "    return _insert(cypher, marker, f\"WHERE {predicate}\")  # 变异: 旧实现\n",
        )],
        _node("test_with_clause_does_not_swallow_the_predicate"),
        TARGET_FILE,
    ),
    (
        "已有 WHERE 时也插在 RETURN 之前",
        "app/agent/kernel/graph_tool.py",        [(
            "        end = _find_clause_boundary(masked, depths, boundary.end())\n"
            "        pos = end.start() if end is not None else len(cypher)\n"
            "        return _insert(cypher, pos, f\"AND {predicate}\")\n",
            "        marker = masked.rfind(\"RETURN\")\n"
            "        if marker == -1:\n"
            "            return cypher\n"
            "        return _insert(cypher, marker, f\"AND {predicate}\")  # 变异: 拆开 WHERE\n",
        )],
        _node("test_with_clause_and_where_clause"),
        TARGET_FILE,
    ),
    (
        "不屏蔽字符串字面量",
        "app/agent/kernel/graph_tool.py",
        [(
            "    masked = _mask_literals(cypher)\n",
            "    masked = cypher  # 变异: 不屏蔽字面量\n",
        )],
        _node("test_string_literal_containing_a_paren_is_not_a_boundary"),
        TARGET_FILE,
    ),
    (
        "谓词挂在 WITH 之后",
        "app/agent/kernel/graph_tool.py",
        [(
            "    return _insert(cypher, boundary.start(), f\"WHERE {predicate}\")\n",
            "    with_pos = masked.find(\"WITH\")\n"
            "    if with_pos != -1:\n"
            "        return _insert(cypher, with_pos + 4, f\"WHERE {predicate}\")  # 变异: WITH 之后\n"
            "    return _insert(cypher, boundary.start(), f\"WHERE {predicate}\")\n",
        )],
        _node("test_with_clause_does_not_swallow_the_predicate"),
        TARGET_FILE,
    ),
    (
        "子句边界不看括号深度（谓词插进 any(...) 里面）",
        "app/agent/kernel/graph_tool.py",
        [(
            "    boundary = _find_clause_boundary(masked, depths, first_match.end())\n",
            "    boundary = _CLAUSE_BOUNDARY.search(masked, first_match.end())  # 变异: 不看深度\n",
        ), (
            "        end = _find_clause_boundary(masked, depths, boundary.end())\n",
            "        end = _CLAUSE_BOUNDARY.search(masked, boundary.end())  # 变异: 不看深度\n",
        )],
        _node("test_nested_expression_is_not_a_clause_boundary"),
        TARGET_FILE,
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试（Windows 上偶发 OSError 22）。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            path.write_bytes(data)
            return
        except OSError as exc:  # noqa: PERF203 - 重试是本函数的目的
            last = exc
            time.sleep(0.2 * (i + 1))
    raise RuntimeError(f"写文件失败（重试 {attempts} 次）: {path}") from last


def _restore(path: Path, original: bytes, mutated: bytes) -> str | None:
    """把产品文件还原成 `original`; 返回一条告警文案（None = 干净还原）。"""
    current = path.read_bytes()
    if current == original:
        return None
    if current != mutated:
        return f"{path}: 探针运行期间该文件被外部改动 ⇒ 已跳过还原（请人工核对）"
    _write_bytes_retry(path, original)
    if path.read_bytes() != original:
        return f"{path}: 还原后校验不一致 ⇒ 请人工核对"
    return None


def _run(test_nodeid: str, cwd: Path, guard_file: str) -> tuple[int, str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            f"{guard_file}::{test_nodeid}",
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice1_graph_filter_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests", "scripts"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--in-place", action="store_true", help="就地变异（默认隔离副本）")
    parser.add_argument("--only", default="", help="只跑序号在逗号分隔列表里的变异")
    args = parser.parse_args()

    mutations = MUTATIONS
    if args.only.strip():
        wanted = {int(x) for x in args.only.replace("，", ",").split(",") if x.strip() != ""}
        mutations = [m for i, m in enumerate(MUTATIONS) if i in wanted]
        if not mutations:
            print(f"没有序号匹配 {sorted(wanted)} 的变异")
            return 2

    failures: list[str] = []
    concurrent: list[str] = []
    touched: dict[str, bytes] = {}
    print("=" * 72)
    print("「图谱包过滤谓词」守卫 自证红探针")
    print(f"模式: {'就地变异' if args.in_place else '隔离副本'}")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root: Path | None = None
    if args.in_place:
        root = BACKEND_ROOT
        cwd = BACKEND_ROOT
    else:
        tmp_root = _make_isolated_copy()
        root = tmp_root / "backend"
        cwd = root

    try:
        for name, rel_path, edits, case, guard_file in mutations:
            path = root / rel_path
            original = path.read_bytes()
            touched.setdefault(rel_path, original)
            mutated = original
            missing = False
            for old, new in edits:
                if old.encode("utf-8") not in mutated:
                    failures.append(f"{name}: 锚点没找到（产品代码变了？）→ {rel_path}")
                    print(f"[SKIP] {name} —— 锚点没找到")
                    missing = True
                    break
                mutated = mutated.replace(old.encode("utf-8"), new.encode("utf-8"), 1)
            if missing:
                continue
            try:
                _write_bytes_retry(path, mutated)
                code, out = _run(case, cwd, guard_file)
            finally:
                warning = _restore(path, original, mutated)
                if warning:
                    concurrent.append(warning)

            # ⚠️ pytest 退出码 4 = no tests ran ⇒ 那是"没跑到"，不是"红"。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1200:])
            elif code == 4:
                failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                print(out[-1200:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-3:]
                for ln in tail:
                    print(f"       {ln}")
    finally:
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)

    if root == BACKEND_ROOT:
        for rel_path, original_bytes in touched.items():
            p = root / rel_path
            try:
                now = p.read_bytes()
            except OSError:
                failures.append(f"{rel_path}: 收尾自检读不到文件 ⇒ 请人工核对")
                continue
            if now != original_bytes:
                failures.append(f"{rel_path}: 收尾自检发现文件**未被还原** ⇒ 请人工核对")
    else:
        print("ℹ️ 隔离模式：工作树**一个字节都没动** ⇒ 跳过收尾自检")

    print()
    print("=" * 72)
    if concurrent:
        print(f"⚠️  {len(concurrent)} 个文件在探针运行期间被外部改动 ⇒ 已跳过还原:")
        for c in concurrent:
            print(f"   - {c}")
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「图谱包过滤谓词」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
