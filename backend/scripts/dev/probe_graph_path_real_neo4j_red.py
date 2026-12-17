#!/usr/bin/env python
"""「真 Neo4j 图谱路」守卫的**自证红**探针（切片 4 · 4-10 新）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
这一条守卫守的是**两个只有真环境才暴露的缺陷**（2026-12-08 真 Neo4j 5.25 实测）：

  ⭐ A：包 schema 的 `relations` 写成**一个字符串** ⇒ 白名单是整串
        ⇒ 每条关系都被判「不在白名单」⇒ 图谱里**一条边也没有**；
  ⭐ B：`SHOW CONSTRAINTS YIELD labels` 是 **Neo4j 4.x 的列名**
        ⇒ 5.x 上语法错 ⇒ 旧的单列约束删不掉 ⇒ 整批节点 ConstraintError。

假驱动**测不出**这两条（假 session 对任何语句都点头、临时包的 schema 写成
正规 YAML 列表）⇒ 只有**变异**能把它们打出来。

六条变异对应六条「图谱路会悄悄瞎掉」的路：
  ① relations 单串不再按空白拆开（⇒ 白名单失效，关系一条也写不进）
  ② relations 只取第一个类型（⇒ 第二个类型开始全部不在白名单）
  ③ SHOW CONSTRAINTS 写回旧列名 `labels`（⇒ 5.x 上语法错 ⇒ 约束删不掉）
  ④ DROP 条件写成复合约束（⇒ 旧约束留着 ⇒ 新节点整批冲突）
  ⑤ 干脆不 DROP（⇒ 同上）
  ⑥ 关系白名单判据反过来（⇒ 关系全被跳过 ⇒ 图谱里没有边）

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
    临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_graph_path_real_neo4j_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

TARGET_FILE = "tests/kg/test_graph_path_real_neo4j_guard.py"
IMPORTER_REL = "app/knowledge/kg/pack_importer.py"
GRAPH_TOOL_REL = "app/agent/kernel/graph_tool.py"


def _node(cls: str, name: str) -> str:
    return f"{cls}::{name}"


#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
MUTATIONS = [
    (
        "relations 单串不再按空白拆开（白名单失效，关系一条也写不进）",
        GRAPH_TOOL_REL,
        [(
            "    if isinstance(relations, str):\n        relations = relations.split()\n",
            "    if isinstance(relations, str):\n        relations = [relations]  # 变异: 不拆\n",
        )],
        _node("TestSchemaParsing", "test_space_separated_relations_are_split_into_types"),
        TARGET_FILE,
    ),
    (
        "relations 只取第一个类型（其余类型全部不在白名单）",
        GRAPH_TOOL_REL,
        [(
            "        relations = relations.split()\n",
            "        relations = relations.split()[:1]  # 变异: 只取第一个\n",
        )],
        _node("TestRealPackSchema", "test_it_pack_relations_are_whitelisted_one_by_one"),
        TARGET_FILE,
    ),
    (
        "SHOW CONSTRAINTS 写回旧列名 labels（5.x 上语法错 ⇒ 约束删不掉）",
        IMPORTER_REL,
        [(
            '        rows = list(session.run("SHOW CONSTRAINTS YIELD *"))\n',
            '        rows = list(session.run("SHOW CONSTRAINTS YIELD labels, properties, name"))'
            "  # 变异: 旧列名\n",
        )],
        _node("TestNeo4j5Dialect", "test_legacy_single_column_constraints_are_dropped"),
        TARGET_FILE,
    ),
    (
        "DROP 条件写成复合约束（旧单列约束留着 ⇒ 新节点整批冲突）",
        IMPORTER_REL,
        [(
            '            if props == ["name"] and labels_:\n',
            '            if props == ["name", "pack_id"] and labels_:\n',
        )],
        _node("TestNeo4j5Dialect", "test_legacy_single_column_constraints_are_dropped"),
        TARGET_FILE,
    ),
    (
        "干脆不 DROP 旧约束",
        IMPORTER_REL,
        [(
            "                session.run(f\"DROP CONSTRAINT `{row.get('name')}`\")\n",
            "                pass  # 变异: 不删旧约束\n",
        )],
        _node("TestNeo4j5Dialect", "test_legacy_single_column_constraints_are_dropped"),
        TARGET_FILE,
    ),
    (
        "DROP 语句写回不存在的 IF EXISTS 语法（真 Neo4j 上整条语句语法错）",
        IMPORTER_REL,
        [(
            "                session.run(f\"DROP CONSTRAINT `{row.get('name')}`\")\n",
            "                session.run(f\"DROP CONSTRAINT IF EXISTS `{row.get('name')}`\")"
            "  # 变异: 无效语法\n",
        )],
        _node("TestNeo4j5Dialect", "test_legacy_single_column_constraints_are_dropped"),
        TARGET_FILE,
    ),
    (
        "关系白名单判据反过来（关系全被跳过 ⇒ 图谱里没有边）",
        IMPORTER_REL,
        [(
            "            if rel_type not in allowed_relations:\n",
            "            if True:  # 变异: 一律跳过\n",
        )],
        _node("TestRealPackImport", "test_it_pack_import_skips_no_relation"),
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
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _make_isolated_copy() -> Path:
    """复制一份可运行的 backend 到临时目录（工作树不动）。"""
    tmp = Path(tempfile.mkdtemp(prefix="slice4_graphpath_"))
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
    print("「真 Neo4j 图谱路」守卫 自证红探针")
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

            # ⚠️ pytest 退出码 4 = no tests ran ⇒ 那是「没跑到」，不是「红」。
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
    print(f"✅ {len(mutations)} 条「真 Neo4j 图谱路」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
