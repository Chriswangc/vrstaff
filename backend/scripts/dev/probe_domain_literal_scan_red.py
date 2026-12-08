#!/usr/bin/env python
"""「领域字面量」守卫的**自证红**探针（切片 4 · 4-6）。

为什么要有这个脚本
------------------
项目纪律：「**每条新写/改写的守卫必须证明自己能红**，并记录红因」。
一条永远绿的守卫不是保险，是**装饰** —— 它让人以为某个性质被守着，
而实际上没人守。

4-6 把这条守卫**改写了三样东西**（清单从包派生 / 判据改零容忍 / 自检换口径），
⇒ 每一样都要单独证明「它真的会红」：

  · 零容忍判据      ⇒ 往产品代码里塞一处包字面量，必须红
  · 清单从包派生    ⇒ 清单退回「旧那份硬编码」，必须红
  · 扫描面覆盖      ⇒ 扫描面缩到一两个文件，必须红
  · 扫描器本身      ⇒ 扫描器改成永远扫不到，必须红
  · 判据可被摘掉    ⇒ 把 `assert not hits` 改成恒真，必须红

⚠️ 变异必须破坏「**被测性质的逆命题**」：
  只改注释里的措辞（性质还在）**打不红任何东西** ⇒ 那是 no-op 变异。

⭐ 本探针默认跑在**隔离副本**里（临时目录）⇒ 工作树一个字节都不动。
  为什么必须隔离：产品代码是**共享资产**，就地跑会让并行跑的 CI 校验
  读到被改坏的内容。

用法：
    python backend/scripts/dev/probe_domain_literal_scan_red.py
退出码：0 = 每条守卫都成功变红过一次（副本已删除）。
⚠️ 退出码 4（pytest no tests ran）= **假红**，判失败。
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

#: 被测守卫文件（**相对副本根** —— 副本布局是 `<tmp>/backend/tests/...`）
GUARD_REL = "backend/tests/test_domain_literal_scan.py"

#: 被测守卫文件（**相对 pytest 的 cwd** = 副本的 backend/）
GUARD_FILE = "tests/test_domain_literal_scan.py"

#: 变异条目：(名称, 目标(相对副本根), [(原文, 替换), ...] 或 ("NEW", 内容), 期望变红的用例)
#:
#: ⚠️ 锚点必须**逐字**取自目标文件（脚本会逐条校验锚点存在，
#:   找不到就报 FAIL 而不是假装变红过 —— 那是自欺）。
MUTATIONS: list[tuple] = [
    (
        "判据被摘掉（命中也不报错 ⇒ 零容忍那条永远绿）",
        GUARD_REL,
        [(
            "    if not hits:\n"
            "        return \"\"",
            "    if True:  # 变异: 判据被摘掉，永远不报错\n"
            "        return \"\"",
        )],
        "test_zero_tolerance_judgement_reports_a_planted_hit",
    ),
    (
        "产品代码里塞进一处包字面量（⇒ 零容忍那条必须红）",
        "backend/app/_probe_pack_literal.py",
        ("NEW", 'EMPLOYEE_ID = "hr_assistant"\n'),
        "test_product_code_has_no_pack_literals",
    ),
    (
        "清单退回「旧那份硬编码」（含已删除画像的 6 个角色名 ⇒ 派生口径破了）",
        GUARD_REL,
        [(
            "    literals: set[str] = set()\n"
            "    for pack_dir in _pack_dirs():",
            "    literals: set[str] = {  # 变异: 退回写死的那份\n"
            "        \"it_support\", \"hr_assistant\", \"finance\", \"sales\", \"ops\",\n"
            "        \"front_desk\", \"researcher\", \"知识管家\", \"业务专家\", \"IT工程师\",\n"
            "        \"工单专员\", \"接线员\", \"小助手\",\n"
            "    }\n"
            "    for pack_dir in _pack_dirs():",
        )],
        "test_literal_list_is_derived_from_the_packs",
    ),
    (
        "扫描面缩到只剩一个文件（⇒ 扫错目录 = 永远绿，必须被抓住）",
        GUARD_REL,
        [(
            "    files: list[Path] = []\n"
            "    for path in sorted(APP_DIR.rglob(\"*.py\")):\n"
            "        rel_parts = path.relative_to(APP_DIR).parts\n"
            "        if \"learn\" in rel_parts or \"__pycache__\" in rel_parts:\n"
            "            continue\n"
            "        files.append(path)\n"
            "    return files",
            "    files: list[Path] = [APP_DIR / \"config.py\"]  # 变异: 扫描面缩了\n"
            "    return files",
        )],
        "test_scan_covers_the_whole_product_tree",
    ),
    (
        "扫描器改成永远扫不到（⇒ 合成样本自检必须红）",
        GUARD_REL,
        [(
            "    tree = ast.parse(source)\n"
            "    found: set[str] = set()",
            "    tree = ast.parse(source)\n"
            "    found: set[str] = set()  # 变异: 扫描器永远扫不到\n"
            "    return []",
        )],
        "test_scanner_detects_a_planted_literal",
    ),
]


def _write_bytes_retry(path: Path, data: bytes, *, attempts: int = 5) -> None:
    """按字节写文件, 失败重试。

    ⚠️⚠️ Windows 上偶发 `OSError: [Errno 22] Invalid argument` ——
       一次失败就把文件留在"被变异"的状态 ⇒ 写文件必须**重试到成功**,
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
    """复制一份可运行的仓库到临时目录（工作树不动）。

    ⚠️ 副本布局必须与**真实布局同构** ——
       否则守卫里的 `REPO_ROOT` / `BACKEND_ROOT` 解析会落到别处,
       变异就会打在"守卫根本没看的地方"（探针自证绿 = 假证）。
    ⚠️ `packs/` **必须**一起复制 —— 守卫的清单是**从包现算**的
       ⇒ 少了 packs/ ⇒ 清单算不出来 ⇒ 守卫「红」是因为**环境缺件**
       ⇒ 那是**假红**。
    """
    tmp = Path(tempfile.mkdtemp(prefix="domain_literal_scan_"))
    (tmp / "backend").mkdir()
    for rel in ("app", "tests"):
        src = BACKEND_ROOT / rel
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / "backend" / rel,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    shutil.copy2(REPO_ROOT / "pyproject.toml", tmp / "pyproject.toml")
    for rel_dir in ("packs",):
        src = REPO_ROOT / rel_dir
        if src.is_dir():
            shutil.copytree(
                src,
                tmp / rel_dir,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
    return tmp


def _apply(root: Path, rel: str, payload) -> None:
    path = root / rel
    if isinstance(payload, tuple) and payload and payload[0] == "NEW":
        if path.exists():
            raise RuntimeError(f"新建型变异的目标已存在: {rel}")
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_bytes_retry(path, payload[1].encode("utf-8"))
        return
    original = path.read_text(encoding="utf-8")
    mutated = original
    for old, new in payload:
        if old not in mutated:
            raise RuntimeError(f"锚点没找到（目标文件变了？）: {rel}\n{old!r}")
        mutated = mutated.replace(old, new, 1)
    if mutated == original:
        raise RuntimeError(f"锚点命中了但内容没变（no-op 变异）: {rel}")
    _write_bytes_retry(path, mutated.encode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser()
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
    print("=" * 72)
    print("「领域字面量」守卫 自证红探针（每条守卫都必须真的变红一次）")
    print("模式: 隔离副本（工作树一个字节都不动）")
    print(f"变异数: {len(mutations)}")
    print("=" * 72)

    tmp_root = _make_isolated_copy()
    cwd = tmp_root / "backend"

    try:
        for name, rel, payload, case in mutations:
            path = tmp_root / rel
            original = path.read_bytes() if path.exists() else None
            try:
                _apply(tmp_root, rel, payload)
            except Exception as exc:  # noqa: BLE001 - 锚点缺失 = 失败，不是跳过
                failures.append(f"{name}: 变异准备失败 ⇒ {exc}")
                print(f"[FAIL] {name} —— 变异准备失败: {exc}")
                if original is not None:
                    _write_bytes_retry(path, original)
                continue
            code, out = _run(case, cwd, GUARD_FILE)
            if original is not None:
                _write_bytes_retry(path, original)
            else:
                path.unlink(missing_ok=True)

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
        shutil.rmtree(tmp_root, ignore_errors=True)

    print()
    print("=" * 72)
    if failures:
        print(f"❌ {len(failures)} 条守卫没能自证红：")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(mutations)} 条「领域字面量」守卫全部成功变红过一次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
