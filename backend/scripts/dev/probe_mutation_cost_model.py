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

  # ④ 自检：证明"没跑成的文件会被点名 + 退出码非 0"这条**真的成立**
  python -m scripts.dev.probe_mutation_cost_model --self-check

⚠️ **测量期间会真的跑测试** ⇒ 别和"变异整轮"同时跑：
  两者抢 CPU ⇒ 整轮的实测秒数会被污染 ⇒ 而那个数正是预算的权威口径。

══════════════════════════════════════════════════════════════════════════
口径（与变异脚本**完全同源**，不手填常数）
══════════════════════════════════════════════════════════════════════════
  ⭐ 计时**直接复用变异脚本自己的跑器**（`_run_tests`）：
    它按扩展名分发到 pytest / vitest，并且**自带"真的跑起来了没有"**的判据
    （`executed`）—— 而整轮里每条变异跑的就是它 ⇒ 同样的参数、同样的清过的
    环境变量、同样的 cwd ⇒ 测出来的秒数**就是**变异阶段的真实成本。
    ⚠️ **不许在这里另写一套跑法**：另写一套 ⇒ 口径漂移 ⇒ 成本模型失真。

  每条变异的成本 ≈ Σ(它挂的每个用例文件的**单独实测**秒数)
  ⚠️ 后端多个文件在注册表里是**一次 pytest 调用**跑的 ⇒ 这里按"各文件单独跑"求和
    ⇒ **偏保守的上界**（把共享的 pytest 启动算了两遍）⇒ 方向安全，不会低估。

  ⭐ **没跑成的文件不进求和**（fail-closed）：路径写错 / 收集期失败 ⇒ 秒数只有零点几
    ⇒ 混进表里就是一行"0.3s"，**和其它数字长得一模一样** ⇒ 没人会怀疑它
    ⇒ 成本模型被**静默低估** ⇒ ⇒ 这类文件必须**点名 + 退出码非 0**。

  分片口径沿用注册表自己的轮转切分（`entries[i::n]`）⇒ 不另写一套。
"""

from __future__ import annotations

import argparse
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


def time_file(rel: str) -> tuple[float, bool, str]:
    """实测一个用例文件**单独跑**要几秒。

    ⭐ 计时**直接用变异脚本的跑器**（`_run_tests`）：
      · 跑法与整轮里每条变异**完全一致**（参数 / 环境变量 / cwd 都一样）
        ⇒ 测出来的秒数**就是**变异阶段的真实成本；
      · 它自带"真的跑起来了没有"的判据（`executed`）⇒
        **不用**在这里另写一套 "no tests ran / No test files found" 的检查。

    返回 (秒, 是否跑成了, 没跑成时的说明)。
    """
    path = _abs_file(rel)
    if not path.exists():
        return 0.0, False, "文件不存在"
    mod = _script_module()
    t0 = time.time()
    try:
        failed, out, executed = mod._run_tests([rel])
    except Exception as exc:  # noqa: BLE001 —— 跑器炸了也是"没跑成"，不能当已测
        return time.time() - t0, False, f"跑器抛异常: {exc}"
    secs = time.time() - t0
    if not executed:
        # ⚠️ 这就是**静默低估**的来源：秒数只有零点几，却长得跟真数据一模一样。
        #    ⇒ 必须点名 + 退出码非 0（见 measure 的收尾），绝不能静默进表。
        return secs, False, f"跑器报「未真正执行测试」(failed={failed})"
    # ⭐⭐ 光有 `executed` **不够**（2026-10-24 自检实测抓到）：
    #   `executed` 只回答"跑没跑测试"，**不回答"文件是不是在收集期就炸了"** ——
    #   一个语法错误的文件会打印 "ERROR collecting ... 1 error in 0.05s"
    #   ⇒ 那个 "1 error" 会被 `executed` 的判据当成"跑了测试" ⇒ **判成已测**。
    # ⇒ "文件坏了"由变异脚本自己的 `_classify_mutation` 判（哨兵前缀 ⇒ "broken"）⇒
    #   两个判据都用上，才与整轮里"这条条目到底跑没跑起来"的口径**一致**。
    verdict = mod._classify_mutation(failed, out)
    if verdict == "broken":
        return secs, False, "文件被改坏(收集期/转译炸) ⇒ 守卫根本没跑"
    return secs, True, ""


def measure(entries: list, shards: int, only: list[str] | None) -> int:
    refs, entry_files = collect(entries)
    if only:
        # ⚠️ **不与注册表求交集**：用户写错的路径必须**进表并被点名** ——
        #   静默过滤掉 = "看起来跑过了" = 假绿 ⇒ 与"没跑成的文件不进求和"
        #   是同一条纪律的两面。
        targets = list(only)
    else:
        targets = sorted(refs)
    if not targets:
        print("❌ 没有可测的文件")
        return 2

    print("=== 变异成本模型 · 实测（每个用例文件单独跑一次）===")
    print(f"  待测文件数 = {len(targets)}（这一步会真的跑测试，别与整轮并行）\n")
    per_file: dict[str, float] = {}
    unmeasured: list[tuple[str, str]] = []
    for i, f in enumerate(targets, 1):
        secs, ok, why = time_file(f)
        if ok:
            per_file[f] = secs
            print(f"  [{i:3d}/{len(targets)}] {secs:7.1f}s  {f}", flush=True)
        else:
            unmeasured.append((f, why))
            print(f"  [{i:3d}/{len(targets)}] ⚠️ 未跑成  {f}   ({why})", flush=True)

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
    for f in refs:
        by_file[f] = (refs[f], per_file.get(f, 0.0))
    # ⭐ `--files` 里指定的、但**不在注册表里**的文件也要能进这张表（引用数记 0）
    #   ⇒ 否则它既不在表里、也不在"未跑成"名单里 ⇒ 又是一次静默丢失。
    for f in per_file:
        by_file.setdefault(f, (0, per_file[f]))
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

    if unmeasured:
        # ⚠️ fail-closed：**没跑成的文件不进求和**（上面已经排除了），
        #    但更要紧的是**必须让人看见** —— 一张混进 0.3 秒假行的成本表
        #    比"表里少一行"危险得多：后者一眼看得出，前者看起来完全正常。
        print("\n  ❌ 以下文件**没跑成**，已排除在求和外：")
        for f, why in unmeasured:
            print(f"       - {f}   ({why})")
        print("     ⇒ 成本表**不完整** ⇒ 别拿它回填预算（否则会静默低估）。")
        return 1
    print("\n  ✅ 全部文件都跑成了 ⇒ 成本表完整")
    return 0


def self_check() -> int:
    """证明"没跑成的文件会被**认出**（而不是混进表里当'很快'）"这条真的成立。

    ⚠️ 不能只测"文件不存在"（那走的是一条捷径）⇒ 这里造一个**真的存在、
    但收集期就炸**的临时文件 ⇒ 走的是真实路径（跑器报「未真正执行测试」）。
    """
    import tempfile

    print("=== 自检：故意造一个'存在但收集期就炸'的文件 ===")
    with tempfile.TemporaryDirectory() as td:
        bad = Path(td) / "test_cost_model_selfcheck_broken.py"
        bad.write_text("def broken(:\n    pass\n", encoding="utf-8")
        secs, ok, why = time_file(str(bad))
        print(f"  {bad.name}  ⇒  跑成了? {ok}  ({why})  用时 {secs:.2f}s")
    if ok:
        print("  ❌ 洞还在：没跑成的文件被当成了'已测' ⇒ 成本表会被静默低估")
        return 1
    print("  ✅ 洞已堵：没跑成的文件会被认出 ⇒ 不会进求和 ⇒ 不会被当成'很快'")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="变异成本模型探针（只读）")
    parser.add_argument("--plan", action="store_true", help="只列结构，不执行测试（默认）")
    parser.add_argument("--measure", action="store_true", help="实测每个用例文件的耗时")
    parser.add_argument("--shards", type=int, default=3, help="分片数（与 ci.yml 的 matrix 对齐）")
    parser.add_argument("--files", nargs="*", default=None, help="只测这些文件（配合 --measure）")
    parser.add_argument(
        "--self-check", action="store_true", help="自检：没跑成的文件会被认出（不静默进表）"
    )
    args = parser.parse_args(argv)

    if args.self_check:
        return self_check()

    try:
        entries = registry_entry_list(REGISTRY_SCRIPT)
    except Exception as exc:  # noqa: BLE001 —— fail-closed：数不出来就报错
        print(f"❌ 注册表读不出来（fail-closed）: {exc}")
        return 2
    if not entries:
        print("❌ 注册表是空的（fail-closed）")
        return 2

    if args.measure:
        return measure(entries, args.shards, args.files)
    plan(entries, args.shards)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
