#!/usr/bin/env python
"""「切包不串味」守卫的**自证红**探针。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

`tests/test_pack_switch_isolation.py` 是**切片 1 的验收项**（规约验收表：
「LLM 调用预算、节点数、**切包不串味**三条守卫转绿」）⇒ 它必须真的能红。

本脚本对**产品代码**做真实变异（不是改测试）：改产品代码 → 跑那条守卫
→ 必须变红 → 还原 → 记录红因。

四类变异对应四种"串味"路径：
  ① 检索层只问"是不是包文档"，不问"是不是**当前**包的"（归属判定放宽）
  ② 归属判定直接放行所有包文档
  ③ 包文档 id 不带包 id ⇒ 判不出归属
  ④ 两个包共用一个索引文件 ⇒ 后写的覆盖先写的

外加两条**接线**变异（守卫是 `tests/test_pack_import_wiring_guard.py`）：
  ⑤ lifespan 不再调用启动期导入（决策 47 被拆掉）
  ⑥ 启动期那一步不真的调用导入器（只有注释提到它）

两种运行模式
------------
* **默认（隔离副本）**：把 `app/` + `tests/` + `scripts/` + 仓库根 `packs/`
  复制到临时目录，在副本里变异与运行 —— **工作树一个字节都不动**。
* **`--in-place`（就地）**：改工作树里的产品文件，跑完立刻按**字节**还原。
  ⚠️ 这会短暂地让并行跑的 pytest 读到被改坏的产品代码。

用法：
    python backend/scripts/dev/probe_pack_switch_isolation_red.py [--in-place] [--only 0,1]
退出码：0 = 每条守卫都成功变红过一次（变异已还原 / 副本已删除）。

⚠️ 两种模式都要**串行**跑（同一时刻只跑一个探针实例）。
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

#: 被验证的守卫文件（相对 backend）—— 默认守卫。
TARGET_FILE = "tests/test_pack_switch_isolation.py"

#: 接线守卫（另一份守卫文件）。
WIRING_GUARD_FILE = "tests/test_pack_import_wiring_guard.py"

#: 每条变异：(名称, 目标文件(相对 backend), [(原文, 替换), ...], 期望变红的用例, 守卫文件)
#:
#: ⚠️ 锚点必须**逐字**取自产品代码（脚本会逐条校验锚点存在，找不到就报 SKIP
#:   而不是假装变红过 —— 那是自欺）。
MUTATIONS = [
    # ---------- ① 归属判定只问"是不是包文档" ----------
    (
        "检索层只判「是不是包文档」，不问「是不是当前包的」",
        "app/agent/kernel/knowledge.py",
        [(
            "    if owner.startswith(PACK_DOC_PREFIX):\n"
            "        return _is_pack_knowledge(owner)\n",
            "    if owner.startswith(PACK_DOC_PREFIX):\n"
            "        return True  # 变异: 只判前缀, 不判是哪个包\n",
        )],
        "test_cross_pack_documents_are_rejected_even_without_permission_filter",
        TARGET_FILE,
    ),
    # ---------- ② 归属判定直接放行 ----------
    (
        "归属判定对任何包文档都放行",
        "app/agent/kernel/knowledge.py",
        [(
            '        return owner.startswith(f"{PACK_DOC_PREFIX}{active_pack_id()}_")\n',
            "        return True  # 变异: 不判包 id\n",
        )],
        "test_switching_pack_does_not_leak_previous_pack_documents",
        TARGET_FILE,
    ),
    # ---------- ③ 包文档 id 不带包 id ----------
    (
        "包文档 id 不带包 id ⇒ 判不出归属",
        "app/packs/docindex.py",
        [(
            '    return f"{PACK_DOC_PREFIX}{pack.id}_{_slug(path.name)}_{digest}"\n',
            '    return f"{PACK_DOC_PREFIX}{_slug(path.name)}_{digest}"  '
            "# 变异: id 里没有包 id\n",
        )],
        "test_each_pack_index_contains_only_its_own_documents",
        TARGET_FILE,
    ),
    # ---------- ④ 两个包共用一个索引文件 ----------
    (
        "两个包共用同一个 BM25 索引文件（后写的覆盖先写的）",
        "app/agent/kernel/importer.py",
        [(
            "    paths = pack_paths(root, pack.id)\n",
            '    paths = pack_paths(root, "shared")  # 变异: 两个包共用一个索引文件\n',
        )],
        "test_the_two_pack_indexes_live_in_different_files",
        TARGET_FILE,
    ),
    # ---------- ⑤ 启动期不再调用导入 ----------
    (
        "lifespan 不再调用包文档导入（接线被拆掉）",
        "app/main.py",
        [(
            "    _import_pack_documents()\n",
            "    # 变异: 启动期导入被拆掉\n",
        )],
        "test_lifespan_invokes_the_pack_import",
        WIRING_GUARD_FILE,
    ),
    # ---------- ⑥ 导入器没被真的调用 ----------
    (
        "启动期那一步不调用导入器（只有注释提到它）",
        "app/main.py",
        [
            (
                '            report = import_pack_documents(pack, stages=("bm25",))\n',
                "            report = None  # 变异: 没有真的调用导入器\n",
            ),
            (
                '                rep = import_pack_documents(pack, stages=("vectors",))\n',
                "                rep = None  # 变异: 没有真的调用导入器\n",
            ),
        ],
        "test_startup_calls_the_pack_importer",
        WIRING_GUARD_FILE,
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ Windows 上偶发 `OSError: [Errno 22] Invalid argument` ——
       一次失败就把产品文件留在"被变异"的状态 ⇒ 写文件必须**重试到成功**,
       且调用方必须把"写失败"当**致命**处理。
    """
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
    tmp = Path(tempfile.mkdtemp(prefix="slice1_pack_switch_"))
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
    # ⚠️ 领域包在**仓库根**的 `packs/`（不是 backend/ 下）—— 不复制它，
    #   副本里的测试会因为"包清单不存在"而 ERROR（那是假红）。
    if (REPO_ROOT / "packs").is_dir():
        shutil.copytree(
            REPO_ROOT / "packs",
            tmp / "packs",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    return tmp


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="在**工作树**里变异与运行（默认是隔离副本, 工作树一个字节都不动）",
    )
    parser.add_argument(
        "--only",
        default="",
        help="只跑序号在逗号分隔列表里的变异（如 '0,1'）",
    )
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
    print("「切包不串味」守卫 自证红探针（每条守卫都必须真的变红一次）")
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

            # ⚠️ pytest 退出码 **4 = no tests ran** —— 那不是"红"，那是"没跑到"。
            #   把它算成红 = 假红（比假绿更坏）。
            if code == 0:
                failures.append(f"{name}: 变异后守卫仍然绿 ⇒ 这条守卫是装饰")
                print(f"[FAIL] {name} —— 守卫仍然绿")
                print(out[-1500:])
            elif code == 4:
                failures.append(f"{name}: pytest 退出码 4（no tests ran）⇒ 假红，不算自证红")
                print(f"[FAIL] {name} —— 没跑到测试（退出码 4）")
                print(out[-1500:])
            else:
                print(f"[RED ] {name} → {case}")
                tail = [ln for ln in out.splitlines() if ln.strip()][-4:]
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
    print(f"✅ {len(mutations)} 条「切包不串味」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
