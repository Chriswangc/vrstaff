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
    """
    m = re.search(r"^([ \t]{2})test-guard-effectiveness:.*?$", src, re.S | re.M)
    assert m, "ci.yml 里找不到 test-guard-effectiveness 这个 job"
    head_end = m.end()
    nxt = re.search(r"^([ \t]{2})[a-z][a-z-]*:\s*$", src[head_end:], re.M)
    end = head_end + (nxt.start() if nxt else len(src) - head_end)
    block = src[head_end:end]
    listing = ", ".join(f'"{i}"' for i in items)
    injected = (
        "    strategy:\n"
        "      fail-fast: false\n"
        "      matrix:\n"
        f"        shard: [{listing}]\n"
    )
    assert "    steps:" in block, "该 job 里没找到 steps ⇒ 格式变了，本条要跟着改"
    new_block = block.replace("    steps:", injected + "    steps:", 1)
    return src[:head_end] + new_block + src[end:]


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

    ⚠️ 如果有人把算法改成"整轮 ÷ 片数"（乐观），这条会红
    ⇒ 它守的正是"摊得不均匀"那件事。
    """
    src = CI_YML.read_text(encoding="utf-8")
    variant = re.sub(
        r"# @budget safety_factor:\s*[\d.]+",
        "# @budget safety_factor: 8\n    # @budget shards: 3",
        src,
    )
    assert "# @budget shards: 3" in variant, "预算块里插不进 shards ⇒ 格式变了，本条要跟着改"
    variant = _set_matrix_shards(variant, ["0/3", "1/3", "2/3"])
    variant = _set_job_timeout(variant, 60)
    rc, out = _run_check(_write_variant(tmp_path, "shard_small.yml", variant))
    assert rc == 1, f"分片上限不足竟然放行了（rc={rc}）:\n{out}"


def test_shard_mode_green_when_enough(tmp_path: Path):
    """分片模式 + 足够的上限 ⇒ 绿（证明上一条不是"永远红"）。"""
    src = CI_YML.read_text(encoding="utf-8")
    variant = re.sub(
        r"# @budget safety_factor:\s*[\d.]+",
        "# @budget safety_factor: 8\n    # @budget shards: 3",
        src,
    )
    need = max(
        row["required_minutes"]
        for row in budget.shard_requirements(
            shards=3,
            baseline_seconds=328.1,
            per_entry_seconds=13.71,
            safety_factor=8,
        )
    )
    variant = _set_matrix_shards(variant, ["0/3", "1/3", "2/3"])
    variant = _set_job_timeout(variant, need)
    rc, out = _run_check(_write_variant(tmp_path, "shard_ok.yml", variant))
    assert rc == 0, f"分片上限足够却红了（rc={rc}）:\n{out}"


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
