"""⭐ 安全地跑一批自证红探针（Windows 硬化版）。

为什么需要它（2026-12-06 桶 G 实测踩到）:
  探针会**临时改写产品文件**（改完跑一次守卫 ⇒ 必须变红 ⇒ 再还原）。
  Windows 上 `Path.write_bytes` 偶发 `OSError: [Errno 22]`（文件锁）⇒
  还原步骤跟着失败 ⇒ **产品文件永久留在变异态** ⇒ 后续所有测试都在测一个
  被改坏的产品 ⇒ 症状是「莫名其妙的一堆红」。

⚠️⚠️ **绝不能用 `git checkout` 还原**（第一版踩到）:
  工作区里有**大量合法的未提交改动**（切片 1 的产品代码就在里面）⇒
  `git checkout -- <file>` 会把**本轮的成果一起抹掉** ⇒ 灾难。
  ⇒ 正确做法：**跑之前**把产品文件按字节**快照在内存里**，
    跑之后**逐文件比对** ⇒ 只有「内容真的变了」的文件才是探针污染
    ⇒ 用**内存快照**还原（不是 git）。

用法:
    python scripts/dev/run_probes_safely.py probe_a.py probe_b.py ...
    python scripts/dev/run_probes_safely.py --all
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
PY = BACKEND_ROOT / ".venv" / "Scripts" / "python.exe"

#: 需要保证干净的产品目录（相对仓库根）
PRODUCT_DIRS = ("backend/app", "frontend/src")


def _product_files() -> list[Path]:
    out: list[Path] = []
    for rel in PRODUCT_DIRS:
        base = REPO_ROOT / rel
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                out.append(p)
    return out


def _snapshot() -> dict[Path, bytes]:
    """产品文件的**字节快照**（跑探针前）。"""
    snap: dict[Path, bytes] = {}
    for p in _product_files():
        try:
            snap[p] = p.read_bytes()
        except OSError:
            continue
    return snap


def _restore(snap: dict[Path, bytes]) -> list[str]:
    """把变了的产品文件按**字节**还原回快照。返回失败清单。"""
    failed = []
    for path, original in snap.items():
        try:
            current = path.read_bytes()
        except OSError:
            current = None
        if current == original:
            continue
        try:
            path.write_bytes(original)
        except OSError as exc:
            # Windows 文件锁 ⇒ 重试几次
            ok = False
            for _ in range(5):
                try:
                    path.write_bytes(original)
                    ok = True
                    break
                except OSError:
                    pass
            if not ok:
                failed.append(f"{path}: 还原失败（{exc}）")
                continue
        # 还原后校验
        try:
            if path.read_bytes() != original:
                failed.append(f"{path}: 还原后字节仍不一致")
        except OSError as exc:
            failed.append(f"{path}: 还原后读不回（{exc}）")
    return failed


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2

    probes: list[Path] = []
    for arg in argv:
        if arg == "--all":
            probes = sorted((BACKEND_ROOT / "scripts" / "dev").glob("probe_*_red.py"))
            break
        p = Path(arg)
        if not p.is_absolute():
            p = BACKEND_ROOT / "scripts" / "dev" / arg
        probes.append(p)

    if not probes:
        print("没有探针可跑")
        return 2

    failures: list[str] = []
    for probe in probes:
        print(f"\n{'=' * 70}\n▶ {probe.name}\n{'=' * 70}", flush=True)
        # ⭐ 跑之前先快照（合法改动也要保住）
        before = _snapshot()
        proc = subprocess.run(
            [str(PY), str(probe)],
            cwd=BACKEND_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        out = (proc.stdout or "")
        print(out[-3000:])
        if proc.stderr:
            err = proc.stderr.strip()
            if err:
                print(f"--- stderr ---\n{err[-1500:]}")
        print(f"◀ 退出码 {proc.returncode}", flush=True)

        # ⭐ 跑之后逐文件比对 ⇒ 只有「内容真的变了」的才是探针污染
        changed = [
            p for p, orig in before.items() if p.exists() and p.read_bytes() != orig
        ]
        if changed:
            print(f"⚠️ 探针改动了 {len(changed)} 个产品文件 ⇒ 按快照还原")
            for p in changed:
                print(f"    {p.relative_to(REPO_ROOT).as_posix()}")
            failed = _restore(before)
            if failed:
                for f in failed:
                    print(f"❌ {f}")
                failures.append(f"{probe.name}: 还原失败")
                print("⛔ 立刻中止（绝不带着被改坏的产品继续跑）")
                return 1
            still = [
                p
                for p, orig in before.items()
                if p.exists() and p.read_bytes() != orig
            ]
            if still:
                failures.append(f"{probe.name}: 还原后仍不一致: {still}")
                print(f"❌ 还原后仍不一致: {still}")
                return 1
            print("✅ 产品文件已按快照还原（合法改动未被触碰）")

        if proc.returncode != 0:
            failures.append(f"{probe.name}: 退出码 {proc.returncode}")

    print(f"\n{'=' * 70}")
    if failures:
        print("❌ 探针失败:")
        for f in failures:
            print(f"   - {f}")
        return 1
    print(f"✅ {len(probes)} 个探针全部通过，且产品文件已确认还原")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
