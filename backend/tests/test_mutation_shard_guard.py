"""
============================================================
守卫: 变异脚本的**参数处理**与**分片**（2026-10-23 批次 7-R）
  —— 让「传错参数 ⇒ 白跑一整轮」与「分片漏条目」都变成会红的检查
============================================================

⭐ 背景（两个洞，**都是静默的**）：

  ① **未知参数被静默忽略**
     旧实现是手写 `if "--check-anchors" in sys.argv` + 手扫 `--only=` ⇒
     **任何拼错的参数都会被忽略**，然后**整轮开跑**（本机 ≈ 43 分钟）⇒
     症状（"跑完了"）与真相（"跑的是全量，不是你以为的那一片"）**无法区分**。
     ⇒ 现在用 argparse：未知参数 ⇒ 退出码 2 + 用法提示 ⇒ **秒级失败**。

  ② **分片必须不重不漏**
     分片是"把一轮拆成几片"的机制 ⇒ 一旦某片**漏了条目**或**两片重叠**，
     "这一轮验证过全部"就是**谎报** ⇒ 而分片结论只说"子集"，
     漏掉的那些条目**没有人会注意到**。

⚠️ 断言必须**走子进程**才能看见变异后的行为 ——
   进程内 `import` 拿到的是**变异前**的模块 ⇒ 断言进程内的东西 = 永远绿。
   （本守卫里凡是"针对脚本文件本身"的断言，都用子进程跑真脚本。）

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 参数解析被改成"忽略未知参数"(parse_known_args) ⇒ ① 那条红
  · 分片轮转被改坏(b[0::total]) ⇒ ② 那条红
  · 分片标签被清空 ⇒ 「子集运行那行必须出现」那条红
============================================================
"""

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.dev import verify_e2e_catches_regressions as vm  # noqa: E402

BACKEND_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_REL = Path("scripts") / "dev" / "verify_e2e_catches_regressions.py"
SCRIPT = BACKEND_ROOT / SCRIPT_REL

#: `--list-selection` 打印的每条条目前缀（脚本里的格式，**逐字**）
ITEM_PREFIX = "[verify] · "


def _run(*args: str, timeout: int = 180):
    """跑真脚本（**子进程**）⇒ 看得到脚本文件被改成什么样。"""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _selection(*args: str) -> list[str]:
    """本轮会跑哪些条目（走子进程 ⇒ 看得到脚本文件当前的样子）。"""
    rc, out = _run("--list-selection", *args)
    assert rc == 0, f"--list-selection 退出码 {rc}:\n{out}"
    return [
        ln[len(ITEM_PREFIX) :]
        for ln in out.splitlines()
        if ln.startswith(ITEM_PREFIX)
    ]


# ------------------------------------------------------------
# ① 未知参数必须报错退出（而不是"静默忽略并整轮开跑"）
# ------------------------------------------------------------


def test_unknown_argument_is_rejected():
    """传一个不存在的参数 ⇒ 必须**报错退出**。

    ⚠️ 同时带 `--check-anchors`：万一"拒绝未知参数"这条逻辑被改坏成
    "忽略未知参数"，脚本就会**继续**跑 `--check-anchors` ⇒ 退出码 0 ⇒ 本条红；
    而 `--check-anchors` 是**只读**的 ⇒ 不会变异任何文件 ⇒ 失败也是**安全**的。
    """
    rc, out = _run("--check-anchors", "--definitely-not-a-flag")
    assert rc != 0, f"未知参数竟然被接受了（rc={rc}）—— 它会静默整轮开跑:\n{out}"
    assert "unrecognized arguments" in out, f"没有 argparse 的报错提示:\n{out[-500:]}"


def test_unknown_argument_does_not_start_a_full_run():
    """未知参数 ⇒ **不许**开始跑整轮（基线都不该出现）。

    ⇒ 判据用"基线"这行日志：它只会在真正开跑时打印。
    """
    rc, out = _run("--check-anchors", "--definitely-not-a-flag")
    assert "基线" not in out, f"未知参数竟然开始跑整轮了:\n{out[-500:]}"


def test_known_arguments_still_work():
    """`--check-anchors` 仍然可用（别把门禁自己改坏了）。"""
    rc, out = _run("--check-anchors")
    assert rc == 0, f"--check-anchors 退出了 {rc}:\n{out[-500:]}"


# ------------------------------------------------------------
# ② 分片参数的 fail-closed
# ------------------------------------------------------------


def test_parse_shard_rejects_malformed_specs():
    """非法分片规格必须**抛错**（fail-closed）。

    ⚠️ 为什么要 fail-closed：悄悄按"全量"跑 ⇒ 那一片的报告会
    **谎报自己覆盖了全部** ⇒ 比报错糟得多。
    """
    for bad in ("", "x/3", "3/3", "-1/3", "1/0", "1", "1/2/3", "0 / 0"):
        try:
            vm._parse_shard(bad)
        except ValueError:
            continue
        raise AssertionError(f"_parse_shard({bad!r}) 竟然没报错 —— 它会悄悄按别的口径跑")


def test_parse_shard_accepts_valid_specs():
    """合法分片规格解析正确（i 从 0 开始）。"""
    assert vm._parse_shard("0/3") == (0, 3)
    assert vm._parse_shard("2/3") == (2, 3)
    assert vm._parse_shard(" 2 / 3 ") == (2, 3)
    assert vm._parse_shard("0/1") == (0, 1)


# ------------------------------------------------------------
# ③ 分片必须不重不漏（对**真清单**）
# ------------------------------------------------------------


def test_shards_partition_the_real_registry():
    """真清单被切成 n 片 ⇒ **并集 == 全集** 且 **两两不相交**。

    ⭐ 走子进程：这样才看得到脚本文件被改坏后的行为。
    """
    everything = sorted(_selection())
    assert everything, "一条都没列出来 —— 清单读取本身坏了"
    for total in (2, 3, 5):
        shards = [_selection("--shard", f"{i}/{total}") for i in range(total)]
        union = sorted(name for shard in shards for name in shard)
        assert union == everything, (
            f"切成 {total} 片后**并集 != 全集** ⇒ 有条目这一轮根本不会被验证: "
            f"少了 {sorted(set(everything) - set(union))}"
        )
        assert len(union) == len(set(union)), f"切成 {total} 片后**各片互相重叠** ⇒ 重复验证"


def test_every_shard_is_non_empty_and_labelled():
    """每一片都**非空**且**带标签**。

    ⭐ 标签非空是**语义**要求：结论段靠标签决定能不能说"全部"
    （见 `_render_conclusion`）⇒ 标签空了 ⇒ 结论会替没跑过的守卫背书。
    """
    for total in (2, 3):
        for i in range(total):
            rc, out = _run("--list-selection", "--shard", f"{i}/{total}")
            assert rc == 0, f"分片 {i}/{total} 退出码 {rc}:\n{out[-300:]}"
            assert "子集运行" in out, (
                f"分片 {i}/{total} 没有打印「子集运行」那行 ⇒ 标签可能是空的 ⇒ "
                f"结论会自称『全部』（谎报）:\n{out[:600]}"
            )
            assert f"第 {i + 1}/{total} 片" in out, (
                f"分片 {i}/{total} 的标签不对:\n{out[:600]}"
            )
            items = [
                ln for ln in out.splitlines() if ln.startswith(ITEM_PREFIX)
            ]
            assert items, f"分片 {i}/{total} 是空的"


def test_full_run_has_no_subset_label():
    """全量运行（不带 --only/--shard）**不许**带子集标签。

    ⇒ 否则结论会变成"子集结论"，把全量说小了（方向是**少报**，同样有害）。
    """
    rc, out = _run("--list-selection")
    assert rc == 0
    assert "子集运行" not in out, f"全量运行却带了子集标签:\n{out[:600]}"


def test_shard_conclusion_never_claims_all():
    """分片的结论**不许**自称『全部守卫都证明了自己能红』。

    ⇒ 分片只覆盖了一部分 ⇒ 说"全部"就是替没跑过的守卫背书。
    """
    lines = vm._render_conclusion(
        ok=True,
        total_behavior=10,
        anchor_skipped=[],
        tests_skipped=[],
        target_missing_skipped=[],
        partial_coverage=[],
        test_anchor_skipped=[],
        test_tests_skipped=[],
        subset_label="分片 1/3",
    )
    joined = "\n".join(lines)
    assert "全部守卫都**证明了自己能红**" not in joined, joined
    assert "子集" in joined, joined
