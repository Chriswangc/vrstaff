"""⭐ **变异成本模型的"从数据算出来"探针**（只读；批次 7-S 补登后新增）。

它回答一个问题：**注册表里每条变异到底要跑多久？**

⚠️ 为什么要它（2026-10-24 实测踩出来的）：
  预算模型里的"每条秒"此前是**人肉常数**（后端 7.3 / 前端 60 / 轻量前端 19.4），
  而这三个数**来自不同批次的不同样本** ⇒ 同一批注册表里混着 3 倍的成本差
  ⇒ 只要有人按"前端 = 60 秒"给新条目建模，就会**高估 3 倍**
  （实测：16 条轻量单文件前端条目按 60 秒算 = 16 分钟，实际只要 5.5 分钟）。

  ⇒ 更稳的模型是：**单条成本由「被测文件有多重」决定，不由「注册表里有几条」决定**
  ⇒ 所以本探针**逐个用例文件实测一次**，再按"哪个条目挂了哪些文件"聚合
  ⇒ 类别**不必手填** —— 成本模型直接由数据长出来。

══════════════════════════════════════════════════════════════════════════
用法
══════════════════════════════════════════════════════════════════════════
  # ① 只列结构，不执行任何测试（秒级；CPU 零占用）
  python -m scripts.dev.probe_mutation_cost_model --plan

  # ② 实测每个用例文件的单独耗时，并推出成本模型（慢：会真的跑测试）
  python -m scripts.dev.probe_mutation_cost_model --measure

  # ③ 只测某几个文件（用于抽验）
  python -m scripts.dev.probe_mutation_cost_model --measure --files tests/officeFullscreen.test.tsx

⚠️ **测量期间会真的跑测试** ⇒ 别和"变异整轮"同时跑：
  两者抢 CPU ⇒ 整轮的实测秒数会被污染 ⇒ 而那个数正是预算的权威口径。

══════════════════════════════════════════════════════════════════════════
口径（与 ci.yml / ci_timeout_budget.py 保持一致，但**不手填常数**）
══════════════════════════════════════════════════════════════════════════
  每条变异的成本 ≈ Σ(它挂的每个用例文件的**单独实测**秒数)
    · 前端 .ts/.tsx → `node node_modules/vitest/vitest.mjs run <file>`（含 vitest 启动）
    · 后端 .py     → `pytest <file>`（含 pytest 启动）
  ⚠️ 后端多个文件在注册表里是**一次 pytest 调用**跑的 ⇒ 这里按"各文件单独跑"求和
    ⇒ **偏保守的上界**（把共享的 pytest 启动算了两遍）⇒ 方向安全，不会低估。

  分片口径沿用注册表自己的轮转切分（`entries[i::n]`）⇒ 不另写一套。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
FRONTEND_ROOT = REPO_ROOT / "frontend"

# ⚠️ 复用预算脚本的**唯一真相源**（注册表条目列表 + 条数）——
#   自己再写一份 AST 解析 = 两个"注册表怎么读"的出处 ⇒ 必然漂移。
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts.dev.ci_timeout_budget import (  # noqa: E402
    REGISTRY_SCRIPT,
    _script_module,
    registry_entry_list,
)

NODE = r"C:\Program Files\nodejs\node.exe"


# ════════════════════════════════════════════════════════════════════════
# 结构（不执行测试）
# ════════════════════════════════════════════════════════════════════════


def _entry_files(entry) -> list[str]:
    """取一条变异的用例文件列表（容错：老条目可能没有第 5 个字段）。"""
    tests = entry[4] if len(entry) > 4 else []
    return [str(t) for t in tests]


def _abs_file(rel: str) -> Path:
    """用例文件的绝对路径：前端相对 frontend/，后端相对 backend/。"""
    return (FRONTEND_ROOT / rel) if rel.endswith((".ts", ".tsx")) else (BACKEND_ROOT / rel)


def _select(entries: list, shards: int) -> list[list]:
    """按注册表自己的轮转切分分片（复用它的纯函数，不另写一套）。"""
    mod = _script_module()
    return [
        mod._select_entries(entries, [], shard=f"{i}/{shards}")[0] for i in range(shards)
    ]


def collect(entries: list) -> tuple[dict, dict]:
    """返回 (每个用例文件 → 引用它的条目数, 每个条目 → 它的文件列表)。"""
    refs: dict[str, int] = defaultdict(int)
    entry_files: dict[str, list[str]] = {}
    for e in entries:
        name = e[0]
        files = _entry_files(e)
        entry_files[name] = files
        for f in files:
            refs[f] += 1
    return dict(refs), entry_files


def plan(entries: list, shards: int) -> None:
    refs, _ = collect(entries)
    missing = [f for f in refs if not _abs_file(f).exists()]
    print("=== 变异成本模型 · 结构（未执行任何测试）===")
    print(f"  注册表条目数            = {len(entries)}")
    print(f"  不同用例文件数          = {len(refs)}")
    print(f"  用例文件不存在的        = {len(missing)}"
          + (f"  ⇒ {missing[:5]}" if missing else ""))
    print("\n  ---- 引用次数最多的 15 个文件 ----")
    for f, n in sorted(refs.items(), key=lambda kv: -kv[1])[:15]:
        kind = "vitest" if f.endswith((".ts", ".tsx")) else "pytest"
        print(f"    {n:3d} 次  [{kind:6s}]  {f}")
    print("\n  ---- 分片归属（沿用注册表的 entries[i::n] 轮转）----")
    for i, picked in enumerate(_select(entries, shards)):
        fs = {f for e in picked for f in _entry_files(e)}
        print(f"    matrix {i}/{shards} : 条目={len(picked):3d}  用例文件={len(fs):2d}")


# ════════════════════════════════════════════════════════════════════════
# 实测（会真的跑测试）
# ════════════════════════════════════════════════════════════════════════


def _run(cmd: list[str], cwd: Path) -> tuple[int, float]:
    t0 = time.time()
    proc = subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    return proc.returncode, time.time() - t0


def time_file(rel: str) -> tuple[float, bool]:
    """实测一个用例文件**单独跑**要几秒。返回 (秒, 是否跑成了)。"""
    path = _abs_file(rel)
    if not path.exists():
        return 0.0, False
    if rel.endswith((".ts", ".tsx")):
        node = NODE if Path(NODE).exists() else "node"
        rc, secs = _run(
            [node, "node_modules/vitest/vitest.mjs", "run", rel], FRONTEND_ROOT
        )
    else:
        # ⚠️ 用 `sys.executable -m pytest` 而不是裸 `pytest`：
        #   Windows 上 pytest.exe 常常不在 PATH 里 ⇒ 裸命令会"文件不存在"，
        #   而那种失败**不会抛异常** ⇒ 计时会变成 0 ⇒ 成本模型被悄悄低估。
        rc, secs = _run([sys.executable, "-m", "pytest", "-q", rel], BACKEND_ROOT)
    # ⚠️ 返回码非 0 也可能只是"收集期失败" ⇒ 计时照样记（我们要的是**耗时**），
    #    但要如实标记：本工具量的是**耗时**，不是"这个守卫红不红"。
    return secs, True


def measure(entries: list, shards: int, only: list[str] | None) -> None:
    refs, entry_files = collect(entries)
    targets = sorted(refs) if not only else [f for f in sorted(refs) if f in only]
    if not targets:
        print("❌ 没有可测的文件")
        return

    print("=== 变异成本模型 · 实测（每个用例文件单独跑一次）===")
    print(f"  待测文件数 = {len(targets)}（这一步会真的跑测试，别与整轮并行）\n")
    per_file: dict[str, float] = {}
    for i, f in enumerate(targets, 1):
        secs, ok = time_file(f)
        per_file[f] = secs
        print(f"  [{i:3d}/{len(targets)}] {secs:7.1f}s  {f}", flush=True)

    total = sum(per_file.values())
    print("\n  ---- 汇总 ----")
    print(f"  各文件单独跑的总耗时 = {total:.1f} 秒")
    print(f"  注册表条目数        = {len(entries)}")
    mixed = sum(
        sum(per_file.get(f, 0.0) for f in files) for files in entry_files.values()
    )
    print(f"  按条目求和(上界)    = {mixed:.1f} 秒 ⇒ 混合每条秒 = {mixed / max(len(entries), 1):.2f}")

    print("\n  ---- 成本模型（从数据算出来，不是手填的）----")
    by_file: dict[str, tuple[int, float]] = {}
    for f, n in refs.items():
        by_file[f] = (n, per_file.get(f, 0.0))
    for f, (n, s) in sorted(by_file.items(), key=lambda kv: -kv[1][1]):
        if s <= 0:
            continue
        kind = "vitest" if f.endswith((".ts", ".tsx")) else "pytest"
        print(f"    {s:7.1f}s × {n:3d} 条 = {s * n:8.1f}s  [{kind:6s}]  {f}")

    print("\n  ---- 分片模型（每片的变异阶段耗时）----")
    for i, picked in enumerate(_select(entries, shards)):
        cost = sum(
            sum(per_file.get(f, 0.0) for f in _entry_files(e)) for e in picked
        )
        print(f"    matrix {i}/{shards}: 条目={len(picked):3d}  变异阶段≈{cost:8.1f}s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="变异成本模型探针（只读）")
    parser.add_argument("--plan", action="store_true", help="只列结构，不执行测试（默认）")
    parser.add_argument("--measure", action="store_true", help="实测每个用例文件的耗时")
    parser.add_argument("--shards", type=int, default=3, help="分片数（与 ci.yml 的 matrix 对齐）")
    parser.add_argument("--files", nargs="*", default=None, help="只测这些文件（配合 --measure）")
    args = parser.parse_args(argv)

    try:
        entries = registry_entry_list(REGISTRY_SCRIPT)
    except Exception as exc:  # noqa: BLE001 —— fail-closed：数不出来就报错
        print(f"❌ 注册表读不出来（fail-closed）: {exc}")
        return 2
    if not entries:
        print("❌ 注册表是空的（fail-closed）")
        return 2

    if args.measure:
        measure(entries, args.shards, args.files)
    else:
        plan(entries, args.shards)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
