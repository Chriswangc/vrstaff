"""
================================================================
守卫: CI 预算块的**回填**必须把四个数字**全部**写回来（2026-10-24 批次 7-AE）
================================================================

⭐ 背景（实测踩到的真缺陷，不是假想）:
  `ci.yml` 的 `@budget` 块里有四个数字：**条数 / 基线 / 每条 / 每片实测**。
  以前回填靠一个**临时脚本**（在 `%TEMP%` 里）⇒ 仓库里**没有**可复现的入口
  ⇒ 下一批只能手抄 ⇒ 手抄就会漏
  ⇒ 实测后果: `baseline_seconds` 长期停在 **390**（7-S 时代、注册表 188 条的实测），
    而 7-AD 那轮实测基线合计已是 **477.2s（+22%）** ——
    按仓库自己的规矩，它已退化成「偏低的下界」⇒ 拿旧测量冒充现状 = **谎报**，
    而**没有任何东西会红**。

⭐ 本守卫守两件事:
  ① **回填会写基线**（`backfill` 的能力）—— 用**夹具**成本制品跑一遍真 CLI；
  ② **过期会被抓**（`check` 的判据）—— 预算块里的基线低于最近一次实测 ⇒ 必须红。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 把 backfill 里写 `baseline_seconds` 的那行摘掉 ⇒ ① 红
  · 把 `check` 里「基线低于实测 ⇒ 报错」那条摘掉 ⇒ ② 红
  · 把 backfill 写上限改成**写死**的数 ⇒ ③ 红
  · 把 backfill 写**出处**（`source`）那行摘掉 ⇒ ⑧ 红（记录会指着上一轮）

⚠️ 纪律（7-AB 实测踩到）:
  **反例里不许写死会变的数**（例如把 `@budget entries: 238` 写死）——
  注册表一长大，那个替换就**悄悄失效** ⇒ 反例变成 no-op ⇒
  看起来像"守卫坏了"，其实是反例过期了。
  ⇒ 一律**现读现用**（条数从 AST 数，分片拆分也从工具问）。
================================================================
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.dev import ci_timeout_budget as budget  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py"
CI_YML = BACKEND_ROOT.parent / ".github" / "workflows" / "ci.yml"
ARTIFACT = budget.MEASUREMENTS


def _shards() -> int:
    """分片数 —— **现读现用**（不写死）。

    ⭐ 纪律（2026-10-25 批次 7-AI 实测揪出，与本文件头 7-AB 那条**同款**）:
      写死 3 ⇒ 夹具造 3 片的成本制品 ⇒ 与真 ci.yml 现在的片数**混搭**
      ⇒ 「`shard_seconds` 写了 3 个值，但 `shards=6`」⇒ 红。
      ⇒ 那不是「守卫坏了」, 是**反例过期了**（夹具写死了会变的数）
      ⇒ 而症状极具误导性: 报错看着像「回填工具算错了」, 其实是夹具的锅。
    """
    return int(budget.read_budget(CI_YML.read_text(encoding="utf-8"))["shards"])


def _fixture_baselines() -> list[float]:
    """每片的夹具基线秒（按**当前片数**生成 ⇒ 3 片时与历史值完全一致）。"""
    return [100.0 * (i + 1) for i in range(_shards())]


def _fixture_mutations() -> list[float]:
    """每片的夹具变异秒（按**当前片数**生成 ⇒ 3 片时与历史值完全一致）。"""
    return [400.0 + 100.0 * i for i in range(_shards())]


def _fixture_mutation_total() -> float:
    """夹具的变异合计（`per_entry_seconds` 的分子 ⇒ **不能写死**）。"""
    return sum(_fixture_mutations())


# ── 工具函数 ────────────────────────────────────────────────────────
def _run_check(
    ci_path: Path, timeout: int = 180, artifact: Path | None = None
) -> tuple[int, str]:
    """跑 `check`。

    ⭐ `artifact` 给**夹具**用：夹具用**合成** timings 回填了**自己的**实测记录
      ⇒ 验它自洽时必须拿**它自己那份**记录去比
      ⇒ 否则就会拿「合成的基线」去比「仓库里真实的实测基线」⇒ 必红，
         而那个红**与夹具对不对无关**（2026-10-24 批次 7-AH 实测暴露）。
      ⚠️ **不给** `artifact` 时走**默认**（仓库里那份）⇒ CI 的真实约束不变。
    """
    cmd = [sys.executable, str(SCRIPT), "check", str(ci_path)]
    if artifact is not None:
        cmd += ["--artifact", str(artifact)]
    proc = subprocess.run(
        cmd,
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _run_backfill(
    timings: list[Path], ci_path: Path, artifact_path: Path, timeout: int = 300
) -> tuple[int, str]:
    cmd = [
        sys.executable,
        str(SCRIPT),
        "backfill",
        "--timings",
        *[str(p) for p in timings],
        "--ci",
        str(ci_path),
        "--artifact",
        str(artifact_path),
        "--commit",
        "testsha",
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _ci_suite() -> str | None:
    """CI **实际跑的是哪一档套件**（从真 ci.yml 的命令里读）。

    ⭐⭐ 切片 4 · 4-4c 的口径: CI 跑的是**承重墙小矩阵**（`--suite wall`）
      ⇒ 夹具造的成本制品必须**按那一档的条数**造 ⇒ 否则回填写出的条数
      （全量）与 CI 实际会跑的那一档**对不上** ⇒ `check()` 会红
      ⇒ 而那个红**与夹具本身对不对无关**（同 7-AH 那次踩坑同款）。

    ⚠️ **不写死**：`--suite` 的值将来变了 ⇒ 这里跟着变 ⇒ 夹具不会过期。
    """
    return budget.read_ci_suite(CI_YML.read_text(encoding="utf-8"))


def _shard_entry_split() -> list[int]:
    """问工具要「注册表按当前片数怎么分」——**不写死**（注册表会长大）。

    ⭐ 套件档跟着 **CI 实际跑的那一档**走（见 `_ci_suite`）。
    """
    rows = budget.shard_requirements(
        shards=_shards(),
        baseline_seconds=1.0,
        per_entry_seconds=1.0,
        safety_factor=8.0,
        suite=_ci_suite(),
    )
    return [int(r["entries"]) for r in rows]


def _write_timings(path: Path, entries: int, baseline: float, mutation: float) -> Path:
    """造一份**夹具**成本制品（结构与真的 `timings_shard*.json` 一致）。"""
    payload = {
        "totals": {
            "measured_entries": entries,
            "measured_seconds": mutation,
            "measured_seconds_per_entry": mutation / max(entries, 1),
            "baseline_seconds": baseline,
            "mutation_seconds": mutation,
            "red_entries": entries,
            "red_entries_with_cases": entries,
            "not_ran_entries": 0,
        }
    }
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8", newline="")
    return path


def _fixture_round(tmp_path: Path) -> tuple[list[Path], float, float, list[float]]:
    """造一整轮（当前片数）的夹具。返回 (成本制品列表, 条数, 基线合计, 每片秒数)。"""
    split = _shard_entry_split()
    baselines = _fixture_baselines()
    mutations = _fixture_mutations()
    paths: list[Path] = []
    for i, (ent, base, mut) in enumerate(
        zip(split, baselines, mutations, strict=True), start=1
    ):
        paths.append(_write_timings(tmp_path / f"timings_shard{i}.json", ent, base, mut))
    return (
        paths,
        float(sum(split)),
        sum(baselines),
        [b + m for b, m in zip(baselines, mutations, strict=True)],
    )


# ── ① 回填会把**基线**写回来 ─────────────────────────────────────────
def test_backfill_writes_measured_baseline(tmp_path: Path):
    """`backfill` 必须把「各片实测基线之和」写进预算块。

    ⭐ 这条守的是那个**真缺陷**: 以前回填不写基线 ⇒ 它永远停在旧值
      ⇒ 退化成「偏低的下界」⇒ 模型偏乐观 ⇒ 过渡态下上限会偏紧。
    """
    ci_copy = tmp_path / "ci.yml"
    shutil.copy2(CI_YML, ci_copy)
    art = tmp_path / "measurements.json"
    timings, _entries, baseline, _shard_secs = _fixture_round(tmp_path)

    rc, out = _run_backfill(timings, ci_copy, art)
    assert rc == 0, f"backfill 失败了（rc={rc}）:\n{out}"

    block = budget.read_budget(ci_copy.read_text(encoding="utf-8"))
    got = float(block["baseline_seconds"])
    assert abs(got - baseline) < 0.05, (
        f"backfill 写出的 baseline_seconds={got} ≠ 实测基线合计 {baseline} ⇒ "
        f"它没把基线写回来 ⇒ 预算块会一直停在旧值 ⇒ 就是那个缺陷"
    )


# ── ② 回填不许漏任何一个数字（守恒律）────────────────────────────────
def test_backfill_writes_every_number(tmp_path: Path):
    """条数 / 基线 / 每条 / 每片实测 —— **四个都要被写**。

    ⭐ 漏掉任何一个 ⇒ 那个数字就永远停在旧值 ⇒ 而"没人会红"⇒ 慢慢腐烂。
    """
    ci_copy = tmp_path / "ci.yml"
    shutil.copy2(CI_YML, ci_copy)
    art = tmp_path / "measurements.json"
    timings, entries, baseline, shard_secs = _fixture_round(tmp_path)

    rc, out = _run_backfill(timings, ci_copy, art)
    assert rc == 0, f"backfill 失败了（rc={rc}）:\n{out}"

    src = ci_copy.read_text(encoding="utf-8")
    block = budget.read_budget(src)
    series = budget.read_budget_series(src, "shard_seconds")

    assert int(block["entries"]) == entries, f"条数没被写对：{block['entries']} ≠ {entries}"
    assert abs(float(block["baseline_seconds"]) - baseline) < 0.05, "基线没被写对"
    assert abs(float(block["per_entry_seconds"]) - _fixture_mutation_total() / entries) < 0.02, (
        "每条秒没被写对"
    )
    assert len(series) == _shards(), f"每片实测的条数不对：{len(series)} ≠ {_shards()}"
    for got, want in zip(series, shard_secs, strict=True):
        assert abs(got - want) < 0.05, f"每片实测秒数没被写对：{got} ≠ {want}"


# ── ③ 上限必须由**工具自己算**（不是写死的数）────────────────────────
def test_backfill_sets_timeout_to_tool_computed_need(tmp_path: Path):
    """写进去的上限必须 = 工具算出来的 need + 1。

    ⭐ 如果上限是**写死**的 ⇒ 注册表一长大它就不够 ⇒ job 被 kill
      ⇒ 一条失败断言都没有 ⇒ 门禁静默失效。
    """
    ci_copy = tmp_path / "ci.yml"
    shutil.copy2(CI_YML, ci_copy)
    art = tmp_path / "measurements.json"
    timings, _entries, _baseline, shard_secs = _fixture_round(tmp_path)

    rc, out = _run_backfill(timings, ci_copy, art)
    assert rc == 0, f"backfill 失败了（rc={rc}）:\n{out}"

    src = ci_copy.read_text(encoding="utf-8")
    block = budget.read_budget(src)
    need = max(
        row["required_minutes"]
        for row in budget.shard_requirements(
            shards=_shards(),
            baseline_seconds=float(block["baseline_seconds"]),
            per_entry_seconds=float(block["per_entry_seconds"]),
            safety_factor=float(block["safety_factor"]),
            shard_seconds=shard_secs,
            # ⭐ 套件档同源：`backfill` 自己也是按 CI 实际那一档算的
            suite=budget.read_ci_suite(src),
        )
    )
    timeout = budget.read_timeout(src)
    assert timeout == need + 1, (
        f"写进去的上限是 {timeout}，而工具算出来的 need+1 = {need + 1} ⇒ "
        f"它不是按需算的（写死的数会随注册表长大而失效）"
    )


# ── ④ 回填出来的块必须**自洽**（工具自己也要收尾自检）────────────────
def test_backfill_result_passes_check(tmp_path: Path):
    """回填后的文件必须过 `check`（⇒ 写进去就自洽，不是"回去再修"）。

    ⭐⭐ 2026-10-24 批次 7-AH 实测暴露（**这条自己红了**）:
      夹具用**合成** timings 回填 ⇒ 写进临时 ci.yml 的基线是**合成的**（600.0）
      ⇒ 而 `check` 若拿**仓库里那份真实**实测记录（当时 800.7）来比
      ⇒ 「600 < 800.7」⇒ 红 ⇒ 而那个红**与夹具本身对不对毫无关系**
      ⇒ ⇒ 夹具的绿灯只是「**恰好**没踩到那个跨文件耦合」。
    ⇒ 修法: 夹具验自洽时**必须用自己那份**实测记录（`--artifact`）
      ⇒ 夹具**自带**它所依赖的那份文件 ⇒ 不再受仓库现值影响。
    ⚠️ **默认路径不变**（仍读仓库里那份）⇒ 守卫 ⑤ 那条「谎报」防线不受影响。
    """
    ci_copy = tmp_path / "ci.yml"
    shutil.copy2(CI_YML, ci_copy)
    art = tmp_path / "measurements.json"
    timings, _entries, _baseline, _shard_secs = _fixture_round(tmp_path)

    rc, out = _run_backfill(timings, ci_copy, art)
    assert rc == 0, f"backfill 失败了（rc={rc}）:\n{out}"

    rc2, out2 = _run_check(ci_copy, artifact=art)
    assert rc2 == 0, f"回填后的预算块不自洽（rc={rc2}）:\n{out2}"


# ── ⑤ **过期**必须被抓（基线低于最近一次实测 ⇒ 红）──────────────────
def test_stale_baseline_is_rejected(tmp_path: Path):
    """把预算块里的基线**改小**（低于最近一次实测）⇒ 必须红。

    ⭐ 这条守的就是「谎报」：旧实测冒充现状 ⇒ 没有任何东西会红（实测教训）。
    """
    src = CI_YML.read_text(encoding="utf-8")
    variant = re.sub(
        r"^([ \t]*#[ \t]*@budget baseline_seconds:).*$",
        r"\g<1> 1",
        src,
        flags=re.M,
    )
    assert variant != src, "预算块里没有 `@budget baseline_seconds:` ⇒ 格式变了，本条要跟着改"
    p = tmp_path / "stale_baseline.yml"
    p.write_text(variant, encoding="utf-8", newline="\n")
    rc, out = _run_check(p)
    assert rc == 1, f"基线过期竟然放行了（rc={rc}）:\n{out}"
    assert "低于最近一次实测" in out, f"报错没指向「基线过期」这件事:\n{out}"


# ── ⑥ 实测记录不在 ⇒ **fail-closed**（不是默默放行）─────────────────
def test_missing_measurement_artifact_fails_closed(tmp_path: Path):
    """实测记录读不到 ⇒ 必须红（⇒ 不许默默放行）。

    ⭐ 没有这条下界 ⇒ 「谎报」就又变成没人抓的状态了。

    ⭐⭐ 2026-10-26 批次 7-AJ 修正：这条**只判 rc** ⇒ 会被**别的问题**顶替。
      实测症状: 把「找不到实测记录 ⇒ 报错」那条判据撤掉（变异）后，本条**仍然绿**
      —— 因为 `check()` 当时还报了**另一个**问题（注册表条数与预算块不一致）
      ⇒ rc 照样是 1 ⇒ 变异被**掩盖** ⇒ 那条变异其实什么都没证明。
      ⇒ 修法: 改用 CLI（能拿到输出）并**断言红因**（输出里必须出现
        「找不到实测记录」）⇒ 变异撤掉那条判据后，红因消失 ⇒ 本条**变红**。
    """
    ci_copy = tmp_path / "ci.yml"
    shutil.copy2(CI_YML, ci_copy)
    missing = tmp_path / "no-such-measurements.json"
    rc, out = _run_check(ci_copy, artifact=missing)
    assert rc == 1, f"实测记录缺失竟然放行了（rc={rc}）:\n{out}"
    # ⭐ 判**红因**：只判 rc 会让「别的问题」顶替 ⇒ 变异撤掉这条判据时它照样红
    assert "找不到实测记录" in out, f"报错没指向「实测记录缺失」这件事:\n{out}"


# ── ⑦ 仓库里那两份必须**对得上**（直接钉住那个真缺陷）──────────────
def test_real_budget_baseline_is_not_below_latest_measurement():
    """仓库里 ci.yml 的基线**不得低于**仓库里那份实测记录。

    ⚠️ 这条**不写死任何数字** ⇒ 注册表/预算变化后它照样成立。
    """
    meas = budget.read_measurements()
    assert meas is not None, f"读不到实测记录（{ARTIFACT}）⇒ 本条无从核对"
    floor = float(meas["measured_baseline_seconds"])
    block = budget.read_budget(CI_YML.read_text(encoding="utf-8"))
    got = float(block["baseline_seconds"])
    assert got + 0.05 >= floor, (
        f"ci.yml 里的 baseline_seconds({got}) 低于最近一次实测({floor}) ⇒ "
        f"它已经退化成「偏低的下界」⇒ 跑 `ci_timeout_budget.py backfill` 回填"
    )


# ── ⑧ 出处必须由**工具**写（不许手写 ⇒ 不会指着别的一轮）──────────────
def test_backfill_records_provenance(tmp_path: Path):
    """回填必须把「这批数来自哪**些**成本制品 / 哪天测的」写进记录。

    ⭐⭐ 这条守的是**本批自己的产物里**发现的真缺陷（2026-10-24 7-AE 收尾时实测）:
      `backfill` 刷了**数字**，却没刷**出处** ⇒ 记录里的 `source` 一直指着
      **上一轮**的文件 ⇒ 一份叫「实测记录」的文件指着错的轮次
      ⇒ 比没有出处更糟：它看起来是可信的。
      ⇒ 修法: 出处 / 日期由**工具**写 ⇒ 指着错轮次这件事**结构上不可能**发生。

    ⚠️ 夹具先放一份**指着别的一轮**的旧记录 ⇒ 直接复现那个症状。
    """
    ci_copy = tmp_path / "ci.yml"
    shutil.copy2(CI_YML, ci_copy)
    art = tmp_path / "measurements.json"
    art.write_text(
        json.dumps(
            {"source": "上一轮的成本制品", "measured_at": "1999-01-01"}, ensure_ascii=False
        ),
        encoding="utf-8",
        newline="",
    )
    timings, _entries, _baseline, _shard_secs = _fixture_round(tmp_path)

    rc, out = _run_backfill(timings, ci_copy, art)
    assert rc == 0, f"backfill 失败了（rc={rc}）:\n{out}"

    meas = json.loads(art.read_text(encoding="utf-8"))
    source = str(meas.get("source", ""))
    assert source, "回填没写出处 ⇒ 实测记录看不出它是哪一轮的 ⇒ 会一直指着上一轮"
    assert "上一轮的成本制品" not in source, (
        f"回填把**旧的出处**留下了（source={source!r}）⇒ 它指着别的一轮 ⇒ "
        f"这份「实测记录」在撒谎"
    )
    for p in timings:
        assert p.name in source, (
            f"出处里没有 {p.name} ⇒ 它记的不是这批成本制品 ⇒ 指着别的一轮"
        )
    assert meas.get("measured_at"), "回填没写日期 ⇒ 记录看不出是什么时候测的"


# ── ⑨ `check --artifact` 这个口子必须**真的生效**（且默认路径不受影响）──
def test_check_honors_explicit_artifact_but_default_still_uses_repo_record(tmp_path: Path):
    """给了 `--artifact` 就用它；**不给**就必须仍然用仓库里那份。

    ⭐⭐ 这条守的是「口子」本身（2026-10-24 批次 7-AH）：
      ④ 之所以会红，是因为 `check` 拿**仓库真实**的实测记录去比**夹具的合成**基线。
      ⇒ 修法是给 `check` 加 `--artifact`（`check()` 函数早有这个参数，只是 CLI 没暴露）。
      ⇒ ⚠️ **风险**：口子开大了 ⇒ 「谎报」那条防线（⑤）被架空。
      ⇒ 所以本条同时钉住两件事:
        · 显式 `--artifact` **真的生效**（用一份**下界很高**的记录 ⇒ 必须红）
        · **不给** `--artifact` 时**仍然**用仓库里那份（改小基线 ⇒ 仍然红）
    """
    ci_copy = tmp_path / "ci.yml"
    shutil.copy2(CI_YML, ci_copy)

    # ---- ① 显式 artifact: 下界很高 ⇒ 一定「过期」⇒ 必须红 ----
    high_floor = tmp_path / "high_floor.json"
    high_floor.write_text(
        json.dumps({"measured_baseline_seconds": 999999.0}, ensure_ascii=False),
        encoding="utf-8",
        newline="\n",
    )
    rc, out = _run_check(ci_copy, artifact=high_floor)
    assert rc == 1, f"给了 `--artifact` 也没被采纳（rc={rc}）⇒ 那个口子是假的:\n{out}"
    assert "低于最近一次实测" in out, f"报错没指向「基线过期」:\n{out}"

    # ---- ② 默认路径: 仍然用仓库里那份 ⇒ 把基线改小 ⇒ 仍然红 ----
    src = CI_YML.read_text(encoding="utf-8")
    variant = re.sub(
        r"^([ \t]*#[ \t]*@budget baseline_seconds:).*$",
        r"\g<1> 1",
        src,
        flags=re.M,
    )
    assert variant != src, "预算块里没有 `@budget baseline_seconds:` ⇒ 格式变了，本条要跟着改"
    p = tmp_path / "stale_default.yml"
    p.write_text(variant, encoding="utf-8", newline="\n")
    rc2, out2 = _run_check(p)  # ⚠️ **不给** artifact ⇒ 默认 = 仓库里那份
    assert rc2 == 1, f"默认路径不再核对仓库里的实测记录了（rc={rc2}）⇒ 「谎报」没人抓:\n{out2}"
    assert "低于最近一次实测" in out2, f"报错没指向「基线过期」:\n{out2}"
