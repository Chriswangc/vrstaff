"""
============================================================
守卫: CI「超时预算」校验器**自己**必须能报出问题（2026-10-23 批次 7-P/7-R）
  —— 让「预算过时 / 上限不够 / 预算块被删」都变成会红的检查
============================================================

⭐ 背景:
  `backend/scripts/dev/ci_timeout_budget.py` 是 CI 里**跑变异之前**的一步：
  它把「条数」按 AST 从变异注册表数出来，把「上限」按式子算出来再比。
  ⚠️ 如果它**坏了**，最坏情况是**默默放行** ⇒ 预算过期了也没人知道
  ⇒ 门禁又变成"job 被 kill ⇒ 一条失败断言都没有"的老症状。

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 判据被改成"永远返回空" ⇒ 全红
  · 条数改成从**注释**里读（而不是 AST） ⇒ 「条数改旧」那条红
  · fail-closed 被去掉（数不出来时返回 0 / 放行） ⇒ 「预算块被删」那条红
  · 分片模式被改成"整轮 ÷ 片数"（而不是按最慢那一片算） ⇒ 「分片上限不足」那条红

⭐ 一条纪律（实测踩到）:
  **反例里不许写死会变的数**（例如把 `@budget entries: 164` 写死）——
  注册表一长大，那个替换就**悄悄失效** ⇒ 反例变成 no-op ⇒
  看起来像"守卫坏了"，其实是反例过期了。
  ⇒ 一律用**正则**替换当前值。
============================================================
"""

import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.dev import ci_timeout_budget as budget  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "ci_timeout_budget.py"
CI_YML = BACKEND_ROOT.parent / ".github" / "workflows" / "ci.yml"

#: ⭐⭐ **夹具专用的保守系数**（2026-10-26 批次 7-AJ 实测踩到 ⇒ 才定成 1）
#:
#: 为什么变体里**不能**沿用真 ci.yml 的 8:
#:   平台单 job 上限 = 360 ⇒ 判定用的下限是 `platform_floor(need) = min(need, 360)`
#:   ⇒ 只要 need ≥ 360, 「最慢那一片」(max) 与「全部之和」(sum) **都被压成 360**
#:   ⇒ 两者**不可区分** ⇒ 守「上限按最慢那一片算」的那条守卫**对性质不敏感**
#:   ⇒ 实测症状: 那条专属变异（`max` → `sum`）verdict=**green**
#:   ⇒ 性质**没被守住**，却**没有任何东西会红**。
#:
#: ⇒ 变体里把保守系数取 1 ⇒ need 落到平台上限**之下** ⇒ max/sum 可区分。
#: ⭐ 这**只影响夹具**（变体），真 ci.yml 的 8 一个字都没动。
FIXTURE_SAFETY_FACTOR = 1.0


def _run_check(ci_path: Path, timeout: int = 180):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "check", str(ci_path)],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _write_variant(tmp_path: Path, name: str, text: str) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def _set_job_timeout(src: str, value: int) -> str:
    """只改 `test-guard-effectiveness` **这个 job** 的 `timeout-minutes`。

    ⚠️ 纪律：ci.yml 里有**好几个** `timeout-minutes`（每个 job 一个）⇒
    用"替换第一个"会改到**别的 job** 头上（本批实测踩到：改的是 test-backend 的 30
    ⇒ 守卫按 job 作用域取值时看到的是没变过的值 ⇒ 反例静默失效）。
    ⇒ 必须**按 job 作用域**定位。
    """
    m = re.search(r"^([ \t]{2})test-guard-effectiveness:.*?$", src, re.S | re.M)
    assert m, "ci.yml 里找不到 test-guard-effectiveness 这个 job"
    head_end = m.end()
    nxt = re.search(r"^([ \t]{2})[a-z][a-z-]*:\s*$", src[head_end:], re.M)
    end = head_end + (nxt.start() if nxt else len(src) - head_end)
    block = src[head_end:end]
    new_block, n = re.subn(
        r"^([ \t]*)timeout-minutes:\s*\d+",
        rf"\1timeout-minutes: {value}",
        block,
        count=1,
        flags=re.M,
    )
    assert n == 1, "该 job 里没找到 timeout-minutes ⇒ 格式变了，本条要跟着改"
    return src[:head_end] + new_block + src[end:]


def _set_matrix_shards(src: str, items: list[str]) -> str:
    """在该 job 里写入 `strategy.matrix.shard` 列表（分片模式的配套件）。

    ⚠️ 格式统一成 `"i/N"` ⇒ "N" 只出现在**列表内容**里，
    预算守卫会拿它与 `@budget shards` 交叉核对。

    ⭐⭐ **必须替换**已有的 `shard:` 行，不能**再注入一个** `strategy:` 块
      （2026-10-25 批次 7-AI 实测揪出）:
      · 注入 ⇒ 变体里出现**两个** `shard:` 行 ⇒ 预算工具做**文本扫描**时
        读到的是**第一个** ⇒ 报「matrix.shard 有 6 项，但预算块写 shards=3」。
      · 症状极具误导性: 在 **3 片**时代这条守卫一直是**绿的** ——
        因为真 ci.yml 恰好也是 3 项 ⇒ 两边**恰好**同值 ⇒ 混搭看不出来。
      · 改 6 片后暴露 ⇒ 那不是「守卫坏了」，是**夹具的隐性耦合**:
        夹具的 matrix 来自**真 ci.yml**，而预算块是**自建**的 ⇒ 两个来源。
      ⇒ 修法: 变体的 matrix 必须**自足** —— 与自建预算块同源，
        **不依赖**真 ci.yml 现在的分片数。
    """
    m = re.search(r"^([ \t]{2})test-guard-effectiveness:.*?$", src, re.S | re.M)
    assert m, "ci.yml 里找不到 test-guard-effectiveness 这个 job"
    head_end = m.end()
    nxt = re.search(r"^([ \t]{2})[a-z][a-z-]*:\s*$", src[head_end:], re.M)
    end = head_end + (nxt.start() if nxt else len(src) - head_end)
    block = src[head_end:end]
    listing = ", ".join(f'"{i}"' for i in items)
    # ⭐ 先试**替换**已有的 shard 行（变体里必须**只有一个** shard 行）
    shard_pat = re.compile(r"^([ \t]*)shard:\s*\[.*\][ \t]*$", re.M)
    if shard_pat.search(block):
        new_block = shard_pat.sub(lambda mm: f"{mm.group(1)}shard: [{listing}]", block)
    else:
        injected = (
            "    strategy:\n"
            "      fail-fast: false\n"
            "      matrix:\n"
            f"        shard: [{listing}]\n"
        )
        assert "    steps:" in block, "该 job 里没找到 steps ⇒ 格式变了，本条要跟着改"
        new_block = block.replace("    steps:", injected + "    steps:", 1)
    return src[:head_end] + new_block + src[end:]


def _real_budget() -> dict[str, float]:
    """从**真** ci.yml 里读出预算块（**不写死任何数字**）。

    ⭐ 纪律（实测踩到）：反例里写死的数会在注册表/预算变化后**悄悄失效**
      ⇒ 反例变成 no-op ⇒ 看起来像"守卫坏了"，其实是**反例过期了**。
      ⇒ 一律现读现用。
    """
    return budget.read_budget(CI_YML.read_text(encoding="utf-8"))


def _aligned_shard_seconds(src: str, shards: int) -> list[float]:
    """把 `shard_seconds` 序列**对齐到**给定的片数（每片一个值）。

    ⭐⭐ 为什么必须有这一步（2026-10-25 批次 7-AI 实测，本批 §39.9 的**同款病**）:
      `@budget shard_seconds` 是**每片一个值**的序列 ⇒ 它的**个数**必须等于 `shards`
      ⇒ 否则 `check()` 会先报「shard_seconds 写了 N 个值，但 shards=M」
      ⇒ 变体**因别的原因红** ⇒
        · 守「上限不足 ⇒ 必须红」的那条会**假绿**（红的原因不是它要守的性质）；
        · 守「上限足够 ⇒ 必须绿」的那条会**直接红** ⇒ 整轮 g1 挂掉。
      ⇒ 规模参数一变（3 片 → 6 片）这病就发作 ⇒ 与「夹具写死了会变的数」同源，
        但形状更隐蔽：**不是写死了片数，而是继承了与片数不匹配的序列长度**。

    ⚠️ 取值策略：多出来的截断，不够的**用最后一个补齐** ⇒ 长度恒等于 `shards`。
    """
    series = budget.read_budget_series(src, "shard_seconds")
    if not series:
        return []
    vals = list(series[:shards])
    while len(vals) < shards:
        vals.append(series[-1])
    return vals


def _with_shard_mode(src: str, shards: int, safety_factor: float = FIXTURE_SAFETY_FACTOR) -> str:
    """给 ci.yml 变体加上分片模式（`@budget shards` + `strategy.matrix.shard`）。

    ⚠️ 保守系数**现读现用**（不写死）—— 写死会在预算块改动后悄悄失效。
    ⭐⭐ 例外：变体里的保守系数取 `FIXTURE_SAFETY_FACTOR`（=1），
      理由见它的定义（平台上限会把 max/sum 两种口径压平 ⇒ 守卫对性质不敏感）。
    """
    # ⭐ 这里曾有一行 `b = _real_budget()` —— 赋值后**从未被使用** ⇒ ruff F841。
    #   ⭐ 它是**仓库级的既有欠账**（2026-10-29 批次 8-E 收官时 `ruff check app/ tests/ scripts/`
    #   才暴露 ⇒ CI 的 lint job 在 HEAD 上就已经红着）。
    #   ⇒ 已删: `_real_budget()` 是**纯读**(无副作用) ⇒ 删掉不改变任何行为。
    # 先去掉可能已存在的 shards 行（避免同一块里出现两个同键 ⇒ 读出来只认最后一个）
    cleaned = re.sub(r"^[ \t]*#[ \t]*@budget shards:.*\n", "", src, flags=re.M)
    variant = re.sub(
        r"# @budget safety_factor:\s*[\d.]+",
        f"# @budget safety_factor: {safety_factor}\n    # @budget shards: {shards}",
        cleaned,
    )
    assert f"# @budget shards: {shards}" in variant, "预算块里插不进 shards ⇒ 格式变了，本条要跟着改"
    # ⭐⭐ shard_seconds 的**个数**必须跟着片数走（否则变体「因别的原因红」）
    vals = _aligned_shard_seconds(variant, shards)
    if vals:
        variant = _set_shard_seconds(variant, vals)
    return _set_matrix_shards(variant, [f"{i}/{shards}" for i in range(shards)])


def _shard_rows(variant: str, shards: int) -> list[dict]:
    """按**变体自己**的预算块算每片需求（与 `check()` 同一套输入 ⇒ 同源）。

    ⭐ 为什么不能用「真 ci.yml 的预算」算期望:
      变体把保守系数改成 1（见 `FIXTURE_SAFETY_FACTOR`）⇒ 期望必须跟着变
      ⇒ 否则期望与变体**不同源** ⇒ 变体会「因别的原因红」。

    ⭐⭐ **套件档也必须同源**（切片 4 · 4-4c）:
      `check()` 会先从 ci.yml 里读出 CI **实际跑的是哪一档**（`--suite`），
      再按那一档算条数 ⇒ 期望若按**全量**算 ⇒ 两边规模不同 ⇒
      变体「因别的原因红」（上限对不上）⇒ 那条守卫就**白挂了**。
      ⇒ 期望必须用**变体自己**的套件档。
    """
    b = budget.read_budget(variant)
    secs = budget.read_budget_series(variant, "shard_seconds")
    return budget.shard_requirements(
        shards=shards,
        baseline_seconds=float(b["baseline_seconds"]),
        per_entry_seconds=float(b["per_entry_seconds"]),
        safety_factor=float(b["safety_factor"]),
        shard_seconds=secs or None,
        suite=budget.read_ci_suite(variant),
    )


def _set_shard_seconds(src: str, values: list[float]) -> str:
    """在预算块里写入 `@budget shard_seconds`（**每片**的实测秒数）。

    ⚠️ 纪律: **替换**而不是**追加** —— 同一个键出现两行时, 读取端只认**最后一行**
      ⇒ 追加会造成"旧行仍然生效" ⇒ 反例静默失效(看着像"守卫坏了")。
    """
    if re.search(r"^[ \t]*#[ \t]*@budget shard_seconds:", src, flags=re.M):
        return re.sub(
            r"^([ \t]*#[ \t]*@budget shard_seconds:).*$",
            lambda m: m.group(1) + " " + ", ".join(str(v) for v in values),
            src,
            flags=re.M,
        )
    out: list[str] = []
    for ln in src.splitlines(keepends=True):
        out.append(ln)
        if re.match(r"^[ \t]*#[ \t]*@budget shards:", ln):
            out.append(
                "    # @budget shard_seconds: " + ", ".join(str(v) for v in values) + "\n"
            )
    text = "".join(out)
    assert "@budget shard_seconds:" in text, "预算块里找不到 shards 行 ⇒ 格式变了，本条要跟着改"
    return text


# ── ① 真 ci.yml 必须绿 ────────────────────────────────────────────────
def test_real_ci_yml_is_green():
    """已提交的 ci.yml 必须自洽（预算块 / 条数 / 上限三者对齐）。"""
    rc, out = _run_check(CI_YML)
    assert rc == 0, f"真 ci.yml 没过预算校验（rc={rc}）:\n{out}"


# ── ② 上限改小 ⇒ 必须红 ───────────────────────────────────────────────
def test_too_small_timeout_is_rejected(tmp_path: Path):
    """把 `timeout-minutes` 改小 ⇒ 必须报"不够"（⇒ job 会被 kill）。"""
    src = CI_YML.read_text(encoding="utf-8")
    variant = _set_job_timeout(src, 5)
    rc, out = _run_check(_write_variant(tmp_path, "too_small.yml", variant))
    assert rc == 1, f"上限改小竟然放行了（rc={rc}）:\n{out}"


# ── ③ 条数改旧 ⇒ 必须红 ───────────────────────────────────────────────
def test_stale_entry_count_is_rejected(tmp_path: Path):
    """预算块里的条数与注册表不符 ⇒ 必须报"预算已过时"。

    ⚠️ 用**正则**替换当前值（不写死数字）—— 写死会在注册表增长后悄悄失效。
    """
    src = CI_YML.read_text(encoding="utf-8")
    variant = re.sub(r"# @budget entries:\s*\d+", "# @budget entries: 158", src)
    assert variant != src, "预算块里没有 `# @budget entries:` ⇒ 格式变了，本条要跟着改"
    rc, out = _run_check(_write_variant(tmp_path, "stale.yml", variant))
    assert rc == 1, f"条数过期竟然放行了（rc={rc}）:\n{out}"


# ── ④ 预算块被删 ⇒ 必须红（fail-closed）───────────────────────────────
def test_missing_budget_block_is_rejected(tmp_path: Path):
    """预算块整段被删 ⇒ 必须红（**不是**放行）。

    ⇒ 返回 0 会让"预算对不上"变成"预算正好" ⇒ fail-closed 的反面。
    """
    src = CI_YML.read_text(encoding="utf-8")
    variant = "".join(ln for ln in src.splitlines(keepends=True) if "@budget" not in ln)
    rc, out = _run_check(_write_variant(tmp_path, "no_budget.yml", variant))
    assert rc == 2, f"预算块被删竟然放行了（rc={rc}）:\n{out}"


# ── ⑤ 分片模式：上限按**最慢那一片**算 ────────────────────────────────
def test_shard_mode_requires_the_slowest_shard(tmp_path: Path):
    """分片模式下，上限低于**最慢那一片**的需求 ⇒ 必须红。

    ⚠️ 如果有人把算法改成"整轮 ÷ 片数"（乐观）或"全部之和"，这条会红
    ⇒ 它守的正是"摊得不均匀"那件事。
    ⚠️ **矩阵必须一起写上**（2026-10-23 补）: 不写矩阵的话, 预算守卫会因为
      "有 shards 但没有 matrix.shard 列表"而红 ⇒ 那条红**不是**本条要守的性质
      ⇒ 反例会"因为别的原因红" ⇒ 这条守卫就白挂了。
    ⭐⭐ **期望一律从变体自己算**（`_shard_rows`）⇒ 变体与期望**同源**
      ⇒ 变体不会「因别的原因红」。
    """
    src = CI_YML.read_text(encoding="utf-8")
    shards = 3
    variant = _with_shard_mode(src, shards)
    need = max(row["required_minutes"] for row in _shard_rows(variant, shards))
    # ⭐ 上限**不足** ⇒ 必须红（取 need − 1 ⇒ 不写死任何会变的数）
    small = _set_job_timeout(variant, max(1, need - 1))
    rc, out = _run_check(_write_variant(tmp_path, "shard_small.yml", small))
    assert rc == 1, f"分片上限不足竟然放行了（rc={rc}）:\n{out}"
    assert "下限" in out, (
        "红的原因不是「上限低于下限」⇒ 本条**没在守**它该守的性质:\n" + out
    )
    # 守卫不能是"永远红": 用**按最慢那一片算出来的**上限 ⇒ 必须绿。
    # ⚠️ 这一段才是「上限按最慢那一片算」这个性质的**判红通道**:
    #   变体被改成"全部之和" ⇒ 下限被抬高 ⇒ 这里会红 ⇒ 性质被守住。
    ok = _set_job_timeout(variant, need)
    rc_ok, out_ok = _run_check(_write_variant(tmp_path, "shard_ok.yml", ok))
    assert rc_ok == 0, f"分片上限足够却红了（rc={rc_ok}）:\n{out_ok}"


def test_shard_mode_green_when_enough(tmp_path: Path):
    """分片模式 + 足够的上限 ⇒ 绿（证明上一条不是"永远红"）。"""
    src = CI_YML.read_text(encoding="utf-8")
    shards = 3
    variant = _with_shard_mode(src, shards)
    need = max(row["required_minutes"] for row in _shard_rows(variant, shards))
    ok = _set_job_timeout(variant, need)
    rc, out = _run_check(_write_variant(tmp_path, "shard_ok.yml", ok))
    assert rc == 0, f"分片上限足够却红了（rc={rc}）:\n{out}"


# ── ⑤'' 夹具必须**对性质敏感**（否则上面两条是废的）──────────────────
def test_shard_fixture_is_sensitive_to_max_vs_sum():
    """夹具必须能区分「最慢那一片」(max) 与「全部之和」(sum)。

    ⭐⭐ 为什么必须单独一条（2026-10-26 批次 7-AJ 实测抓到）:
      判定用的下限是 `platform_floor(need) = min(need, 360)`
      ⇒ 只要 need ≥ 360, max 与 sum **都被压成 360** ⇒ 两者**不可区分**
      ⇒ 守「上限按最慢那一片算」那条守卫**对性质不敏感**
      ⇒ 实测症状: 那条专属变异 verdict=**green**
      ⇒ 性质**没被守住**，却**没有任何东西会红**。
      ⇒ 本条把「夹具还敏感吗」变成**会红的**判据（而不是靠人记得）。
    """
    src = CI_YML.read_text(encoding="utf-8")
    shards = 3
    variant = _with_shard_mode(src, shards)
    rows = _shard_rows(variant, shards)
    need_max = max(row["required_minutes"] for row in rows)
    need_sum = sum(row["required_minutes"] for row in rows)
    assert need_max < budget.PLATFORM_JOB_LIMIT_MINUTES, (
        f"夹具被平台上限({budget.PLATFORM_JOB_LIMIT_MINUTES})压平了（need_max={need_max}）"
        f"⇒ max 与 sum 不可区分 ⇒「上限按最慢那一片算」这条守卫**已经失效**"
        f"⇒ 把 FIXTURE_SAFETY_FACTOR 调小，让 need 落到平台上限之下"
    )
    assert need_sum > need_max, "夹具里 max 与 sum 相同 ⇒ 本条守卫不可能敏感"


# ── ⑤' 分片基线必须用**实测**（模型会低估 43%）────────────────────────
def test_measured_shard_seconds_are_used(tmp_path: Path):
    """给了 `@budget shard_seconds` ⇒ 上限需求**必须**按它抬上去。

    ⭐ 为什么需要这条: 等比分摊模型把基线**低估了 43%**
      (模型 187.5 秒 vs 实测 268.9 秒) ⇒ 模型只能当兜底, 实测才作数。
    ⚠️ 反例用**巨大**的实测秒数: 若"实测值被忽略"这个性质坏了,
      需求会退回模型值 ⇒ 上限就够 ⇒ **红不起来** ⇒ 这条会失败(而不是假绿)。
    """
    src = CI_YML.read_text(encoding="utf-8")
    shards = 3
    base_variant = _with_shard_mode(src, shards)
    b = budget.read_budget(base_variant)
    # ⚠️ 这里要的是**纯模型**需求（不含任何实测秒数）:
    #   变体里的 shard_seconds 被**覆盖**成 999999 ⇒ 变体需求被抬到天上
    #   ⇒ 只给「够模型」的 timeout ⇒ 必须红
    #   ⇒ 若这里误带上真实测值 ⇒ 期望被抬高 ⇒ 变体反而够用 ⇒ 测试假失败。
    #   ⭐ 期望的输入同样取自**变体自己**（保守系数是夹具改过的 ⇒ 必须同源）。
    model_need = max(
        row["required_minutes"]
        for row in budget.shard_requirements(
            shards=shards,
            baseline_seconds=float(b["baseline_seconds"]),
            per_entry_seconds=float(b["per_entry_seconds"]),
            safety_factor=float(b["safety_factor"]),
            shard_seconds=None,
            # ⭐ 套件档同源（与 `check()` 读的是同一个）—— 见 `_shard_rows` 的说明
            suite=budget.read_ci_suite(base_variant),
        )
    )
    variant = _set_shard_seconds(base_variant, [999999.0] * shards)
    variant = _set_job_timeout(variant, model_need)  # 只够"模型"那个需求
    rc, out = _run_check(_write_variant(tmp_path, "shard_measured.yml", variant))
    assert rc == 1, f"实测分片秒数没被采纳（上限按模型算就够了）⇒ rc={rc}:\n{out}"
    assert "下限" in out, (
        "红的原因不是「上限低于下限」⇒ 本条**没在守**它该守的性质:\n" + out
    )


def test_measured_shard_seconds_count_must_match_shards(tmp_path: Path):
    """实测基线的**条数**与片数不符 ⇒ 必须红（不能静默回落模型）。

    ⭐⭐⭐ 必须断言**红的原因**，不能只判 `rc == 1`（2026-10-25 批次 7-AI 实测抓到）：
      变体的 `timeout` 取的是**真 ci.yml** 的值，而变体的 need 是按 **3 片**算的
      ⇒ 变体**本来就会**因「上限不够」而红
      ⇒ 只判 `rc == 1` ⇒ 就算「条数与片数不符不再报错」那个判据被撤走了，它**照样红**
      ⇒ 断言照样通过 ⇒ 那个性质**根本没被守住**，而**没有任何东西会红**
      ⇒ （实跑症状：那条专属变异 verdict=green —— 整轮 699 条里唯一一条「无效变异」）
      ⇒ 所以这里必须断言 check 的输出里**确实有**「条数与片数不符」那条问题。
    """
    src = CI_YML.read_text(encoding="utf-8")
    shards = 3
    variant = _set_shard_seconds(_with_shard_mode(src, shards), [100.0, 200.0])  # 少一个
    rc, out = _run_check(_write_variant(tmp_path, "shard_count.yml", variant))
    assert rc == 1, f"实测分片基线条数与片数不符竟然放行了（rc={rc}）:\n{out}"
    assert "shard_seconds 写了 2 个值，但 shards=3" in out, (
        "红的原因不是「条数与片数不符」⇒ 本条**没在守**它该守的性质:\n" + out
    )


# ── ⑥ 判据本身：条数必须来自 AST，而不是注释 ──────────────────────────
def test_registry_count_comes_from_ast_not_comments():
    """注册表条数必须**按 AST 数**出来。

    ⚠️ 如果有人改成"从 ci.yml 注释里读条数" ⇒ 预算块自己证明自己 ⇒ 永远绿。
    """
    n = budget.registry_entries()
    assert n > 0, "数不出条数（fail-closed 坏了？）"
    entries = budget.registry_entry_list()
    assert len(entries) == n, f"两条路径数出来的条数不一致：AST={n} 列表={len(entries)}"


def test_registry_count_fails_closed_when_list_is_not_a_literal():
    """清单不是**字面量列表**时 ⇒ 必须抛错（绝不返回 0）。

    ⇒ 返回 0 会让"预算对不上"变成"预算正好"。
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp) / "fake_registry.py"
        fake.write_text(
            "def main():\n    BEHAVIOR_MUTATIONS = [e for e in range(3)]\n",
            encoding="utf-8",
            newline="\n",
        )
        try:
            budget.registry_entries(fake)
        except ValueError:
            return
        raise AssertionError("清单被改成 ListComp 竟然没报错 ⇒ 条数会静默变成 0")
