#!/usr/bin/env python
"""「按包写图谱」导入器守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
这一层最容易「看起来能用、其实不成立」：节点不带 pack_id（被内核包过滤挡掉）、
关系只限定一端、白名单失效、幂等失效、清理误删别的包、约束退化成单列 ——
而这些**都不会报错**，只会让「图谱路恒空」或「跨包串味」。

本脚本对**产品代码**（`app/knowledge/kg/pack_importer.py` / `app/agent/kernel/graph_tool.py` /
`app/main.py`）做真实变异：改产品代码 → 跑守卫 → 必须变红 → 还原。

九条变异对应九条「图谱语义会悄悄失效」的路：
  ① 节点不带 pack_id（⇒ 内核包过滤把它全部挡掉）
  ② 关系只限定一端 pack_id（⇒ 连到别的包的同名节点）
  ③ 白名单失效（未知标签也写进图）
  ④ 幂等失效（反复启动重复写）
  ⑤ 清理误删**别的包**的节点
  ⑥ 复合唯一约束退化成单列 `name`（⇒ 跨包同名节点互相冲突）
  ⑦ schema 关系类型被 `list()` 拆成字符（⇒ 白名单失效，关系一条也写不进）
  ⑧ lifespan 不再调用图谱导入（⇒ 导入器变成死代码）
  ⑨ 启动函数里不真的调用导入器（⇒ 只剩定义）

运行模式：
  * **默认（隔离副本）**：复制 `app/` + `tests/` + `scripts/` + `packs/` 到
    临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
  * **`--in-place`**：就地变异，跑完按**字节**还原。

用法：
    python backend/scripts/dev/probe_pack_graph_importer_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次。

⚠️ 两种模式都要**串行**跑。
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

TARGET_FILE = "tests/kg/test_pack_graph_importer.py"
IMPORTER_REL = "app/knowledge/kg/pack_importer.py"
GRAPH_TOOL_REL = "app/agent/kernel/graph_tool.py"
MAIN_REL = "app/main.py"


def _node(cls: str, name: str) -> str:
    return f"{cls}::{name}"


#: 每条变异：(名称, 目标文件, [(原文, 替换), ...], 期望变红的用例, 守卫文件)
MUTATIONS = [
    (
        "节点不带 pack_id（被内核包过滤全部挡掉）",
        IMPORTER_REL,
        [(
            '                        f"MERGE (n:{label} {{name: $name, pack_id: $pack_id}}) "\n',
            '                        f"MERGE (n:{label} {{name: $name}}) "  # 变异: 不带 pack_id\n',
        )],
        _node("TestNodeWrite", "test_nodes_are_written_with_pack_id"),
        TARGET_FILE,
    ),
    (
        "关系只限定一端 pack_id（连到别的包的同名节点）",
        IMPORTER_REL,
        [(
            '                    f"MATCH (b:{to_label} {{name: $to_name, pack_id: $pack_id}}) "\n',
            '                    f"MATCH (b:{to_label} {{name: $to_name}}) "  # 变异: 少一端\n',
        )],
        _node("TestRelationWrite", "test_relation_endpoints_are_scoped_to_the_same_pack"),
        TARGET_FILE,
    ),
    (
        "白名单失效（未知标签也写进图）",
        IMPORTER_REL,
        [(
            "            if label not in allowed_labels:\n",
            "            if False:  # 变异: 白名单失效\n",
        )],
        _node("TestWhitelist", "test_unknown_label_is_skipped"),
        TARGET_FILE,
    ),
    (
        "幂等失效（反复启动重复写）",
        IMPORTER_REL,
        [(
            "                if existing and int(existing.get(\"c\") or 0) > 0:\n",
            "                if False:  # 变异: 幂等失效\n",
        )],
        _node("TestIdempotencyAndIsolation", "test_existing_pack_nodes_are_skipped"),
        TARGET_FILE,
    ),
    (
        "清理误删别的包（不按 pack_id 限定）",
        IMPORTER_REL,
        [(
            '                "MATCH (n {pack_id: $pack_id}) DETACH DELETE n",\n',
            '                "MATCH (n) DETACH DELETE n",  # 变异: 不限定包\n',
        )],
        _node("TestIdempotencyAndIsolation", "test_cleanup_only_touches_this_pack"),
        TARGET_FILE,
    ),
    (
        "复合唯一约束退化成单列 name（跨包同名冲突）",
        IMPORTER_REL,
        [(
            '                "REQUIRE (n.name, n.pack_id) IS UNIQUE"\n',
            '                "REQUIRE (n.name) IS UNIQUE"  # 变异: 退化\n',
        )],
        _node("TestConstraints", "test_composite_unique_constraint_is_created"),
        TARGET_FILE,
    ),
    (
        "schema 关系类型不再归一化（白名单失效）",
        GRAPH_TOOL_REL,
        [(
            "    relations = data.get(\"relations\") or []\n"
            "    if isinstance(relations, str):\n"
            "        relations = relations.split()\n"
            "    elif isinstance(relations, dict):\n",
            "    relations = data.get(\"relations\") or []\n"
            "    if isinstance(relations, dict):  # 变异: 单字符串不再归一化\n",
        )],
        _node(
            "TestSchemaWhitelistParsing",
            "test_relation_type_written_as_single_string_is_not_split_into_chars",
        ),
        TARGET_FILE,
    ),
    (
        "lifespan 不再调用图谱导入（导入器变死代码）",
        MAIN_REL,
        [(
            "    _import_pack_graph()\n",
            "    pass  # 变异: 摘掉图谱导入接线\n",
        )],
        _node("TestStartupWiring", "test_lifespan_invokes_the_graph_import"),
        TARGET_FILE,
    ),
    (
        "启动函数里不真的调用导入器（只剩定义）",
        MAIN_REL,
        [(
            "        report = import_pack_graph(pack)\n",
            "        report = None  # 变异: 不调用导入器\n",
        )],
        _node("TestStartupWiring", "test_startup_function_calls_the_graph_importer"),
        TARGET_FILE,
    ),
    (
        "节点身份键只认 name（错误码整批被跳过）",
        IMPORTER_REL,
        [(
            "                identity, source_key = _identity(row)\n",
            "                identity, source_key = ((row.get(\"name\") or \"\").strip(), \"name\")"
            "  # 变异: 只认 name\n",
        )],
        _node("TestNodeIdentity", "test_node_with_code_key_is_written_under_name"),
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
    tmp = Path(tempfile.mkdtemp(prefix="slice2_packgraph_"))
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
    print("「按包写图谱」导入器守卫 自证红探针")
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
    print(f"✅ {len(mutations)} 条「按包写图谱」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
