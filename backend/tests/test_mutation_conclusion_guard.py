r"""
================================================================
守卫: 变异验证脚本的**结论段**必须诚实（2026-10-23，批次 7 收尾）
================================================================
背景（本轮真踩出来的三处）:

  ① 结论段那句「全部守卫都**证明了自己能红**」在**有跳过**时是**谎报**
     ⇒ 本地读者拿到一个假绿（CI 侧后来加了 skip-gate 已堵住 CI，
       但本地跑脚本的人看到的仍是"全部"）。

  ② 三种跳过里，**「目标文件不存在」这一种只打印不计数** ⇒ 它不进分母
     ⇒ 结论照样照抄"全部" ⇒ 仍然谎报。

  ③ CI 闸门是 `grep -E '^\[verify\] ℹ️ .*跳过'` ⇒ 命中就把 job 弄红。
     而冗余断言分析项 / 部分覆盖**性质其实已被验证**（只是覆盖面少了一部分）
     ⇒ 那几行**不该**含"跳过"二字 —— 否则语义与机械效果自相矛盾
     （行内写着"不影响结论"却真的让 job 变红）。

本守卫守的契约（结论段住在纯函数 `_render_conclusion()` 里，可直接调）:
  · 0 跳过 + 0 部分覆盖 ⇒ 第一行**逐字**是历史那句（文档/CHANGELOG 引用的就是它）
  · 有跳过 ⇒ 不再说"全部"，改说「已验证的 N 条」+ ⚠️「"全部"不成立」
  · 「已验证 N 条」+「另有 M 条被跳过」== 行为变异总条数（**互补**，不多不少）
  · 冗余断言分析项 / 部分覆盖 **不进分母**（否则"已验证 N 条"会少报）
  · 闸门命中表: 只有**行为作用域**的行命中；冗余/部分覆盖**一行都不命中**
================================================================
"""

import re
import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND_ROOT))

from scripts.dev import verify_e2e_catches_regressions as vm  # noqa: E402

REPO_ROOT = _BACKEND_ROOT.parent
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"

#: 历史文档与 CHANGELOG 引用的那句 —— **逐字**（改动它 ⇒ 文档与实跑对不上）
ALL_GREEN_LINE = (
    "[verify] ✅ 全部守卫都**证明了自己能红** —— "
    "把被它们守的行为破坏掉, 它们确实会红, 不是永远绿的摆设"
)


def _gate_pattern() -> re.Pattern[str]:
    """从**已提交的 ci.yml** 里抽闸门模式（不手抄）。

    ⚠️ 纪律: 喂进去的必须是"生产里真正被匹配的那一串" ⇒ 模式从 ci.yml 抽，
    待判定文本 = **本函数真实渲染出来的行**（不是手写样本）。
    """
    src = CI_YML.read_text(encoding="utf-8")
    match = re.search(r"grep -qE '([^']*跳过[^']*)'", src)
    assert match, "ci.yml 里找不到闸门模式 —— 闸门被改名/删除时本守卫必须先红"
    return re.compile(match.group(1))


def _render(
    *,
    ok: bool = True,
    total_behavior: int = 128,
    anchor_skipped: list[str] | None = None,
    tests_skipped: list[str] | None = None,
    target_missing_skipped: list[str] | None = None,
    partial_coverage: list[tuple[str, list[str]]] | None = None,
    test_anchor_skipped: list[str] | None = None,
    test_tests_skipped: list[str] | None = None,
) -> list[str]:
    return vm._render_conclusion(
        ok=ok,
        total_behavior=total_behavior,
        anchor_skipped=anchor_skipped or [],
        tests_skipped=tests_skipped or [],
        target_missing_skipped=target_missing_skipped or [],
        partial_coverage=partial_coverage or [],
        test_anchor_skipped=test_anchor_skipped or [],
        test_tests_skipped=test_tests_skipped or [],
    )


# ── ① 0 跳过 + 0 部分覆盖: 第一行逐字不变 ──────────────────────────────
def test_zero_skip_keeps_the_canonical_sentence_verbatim():
    lines = _render()
    assert lines[0] == ALL_GREEN_LINE, (
        "0 跳过时第一行必须**逐字**是历史那句 —— 文档与 CHANGELOG 引用的就是它"
    )
    assert not any('全部"不成立' in line for line in lines)
    assert not any("只跑了部分用例" in line for line in lines)


# ── ② 有跳过: 不再说"全部" ──────────────────────────────────────────────
def test_skipped_entries_invalidate_the_word_all():
    lines = _render(anchor_skipped=["锚点不适用的那条"])
    joined = "\n".join(lines)
    assert "全部守卫都**证明了自己能红**" not in joined, (
        "有跳过时**绝不能**再说'全部守卫都证明了自己能红'"
    )
    assert "已验证的 127 条守卫都**证明了自己能红**" in joined
    assert '"全部"不成立' in joined
    assert "另有 1 条被跳过" in joined


def test_all_three_skip_kinds_are_counted():
    """三种跳过**必须全进分母** —— 漏掉任何一种 ⇒ "全部"就在为没验证的性质背书。"""
    for kwargs in (
        {"anchor_skipped": ["A"]},
        {"tests_skipped": ["B"]},
        {"target_missing_skipped": ["C"]},
    ):
        lines = _render(**kwargs)
        joined = "\n".join(lines)
        assert "全部守卫都**证明了自己能红**" not in joined, (
            f"{list(kwargs)[0]} 这种跳过没有被计入分母 ⇒ 结论仍在谎报"
        )
        assert "已验证的 127 条守卫都**证明了自己能红**" in joined
        assert "另有 1 条被跳过" in joined


# ── ③ 口径: N + M == 行为变异总数（互补，不多不少）──────────────────────
def test_verified_plus_skipped_equals_total():
    total = 128
    lines = _render(
        total_behavior=total,
        anchor_skipped=["A"],
        tests_skipped=["B"],
        target_missing_skipped=["C"],
    )
    joined = "\n".join(lines)
    assert "已验证的 125 条守卫都**证明了自己能红**" in joined, (
        "已验证 N + 跳过 M 必须等于行为变异总条数（128 - 3 = 125）"
    )
    assert "另有 3 条被跳过" in joined


# ── ④ 冗余断言分析项 / 部分覆盖 **不进分母** ────────────────────────────
def test_redundancy_analysis_does_not_shrink_the_verified_count():
    """冗余项是"附加分析"，主性质**已验证** ⇒ 不该让"已验证 N 条"变少。

    ⚠️ 必须**同时**给一条行为跳过 —— 否则 0 跳过会走「全部」那一支，
    根本不会出现"已验证 N 条"（实测踩过：断言写错 ⇒ 守卫自己红了）。
    """
    lines = _render(
        total_behavior=128,
        anchor_skipped=["A"],
        test_anchor_skipped=["冗余A"],
        test_tests_skipped=["冗余B"],
    )
    joined = "\n".join(lines)
    assert "已验证的 127 条守卫都**证明了自己能红**" in joined, (
        "冗余分析项被跳过了还把'已验证 N 条'算少 ⇒ 少报"
        "（127 = 128 - 1 条行为跳过，冗余项**不进分母**）"
    )
    assert "已验证的 125 条" not in joined, "冗余项混进了分母 ⇒ 少报"
    assert "另有 2 条**冗余断言分析**项**本轮未做**" in joined


def test_partial_coverage_is_counted_as_verified_but_called_out():
    """部分覆盖: 该变异**确实变红了** ⇒ 计入已验证；但覆盖面少 ⇒ 必须点名。"""
    lines = _render(
        total_behavior=128,
        anchor_skipped=["A"],
        partial_coverage=[("办公室四态守卫", ["tests/test_office_endpoint.py"])],
    )
    joined = "\n".join(lines)
    assert "已验证的 127 条守卫都**证明了自己能红**" in joined
    assert "**其中** 1 条变异**只跑了部分用例**" in joined
    assert "下列 1 条变异**只跑了部分用例**" in joined


# ── ⑤ 有守卫仍绿 ────────────────────────────────────────────────────────
def test_still_green_branch():
    lines = _render(ok=False)
    assert lines[0] == "[verify] ⚠️ 有守卫在变异产品行为后仍绿 —— 它**根本没在守**对应性质"
    assert "全部守卫都" not in "\n".join(lines)


# ── ⑥ 闸门命中表: 只有行为作用域的行命中 ────────────────────────────────
def test_gate_only_hits_behavior_scope_lines():
    """CI 闸门 = `grep -E '^\\[verify\\] ℹ️ .*跳过'` ⇒ 命中就 job 红。

    ⇒ 只有"行为变异整条没跑"才该红；冗余分析项 / 部分覆盖**不该红**。
    """
    rx = _gate_pattern()

    # 支①: 0 跳过 ⇒ 一行都不该命中
    assert [line for line in _render() if rx.search(line)] == []

    # 支②: 有跳过 ⇒ **要**命中（性质没被验证 ⇒ job 该红）
    hits = [line for line in _render(anchor_skipped=["A"]) if rx.search(line)]
    assert hits, "有行为变异被跳过时闸门必须命中 —— 否则 CI 会绿着一个盲区"
    assert all("冗余" not in hit and "只跑了部分用例" not in hit for hit in hits), (
        f"命中行里混进了不该红的: {hits}"
    )

    # 支③: 只有部分覆盖 ⇒ 一行都不该命中（性质已被验证，只是覆盖面少）
    hits = [
        line
        for line in _render(partial_coverage=[("M", ["tests/x.py"])])
        if rx.search(line)
    ]
    assert hits == [], f"部分覆盖不该让 job 变红，却命中了: {hits}"

    # 支④: 只有冗余分析项没做 ⇒ 一行都不该命中
    hits = [
        line
        for line in _render(test_anchor_skipped=["R"], test_tests_skipped=["R2"])
        if rx.search(line)
    ]
    assert hits == [], f"冗余分析项没做不该让 job 变红，却命中了: {hits}"


# ── ⑦ 明细清单: 三种跳过**分别**点名 ────────────────────────────────────
def test_each_skip_kind_is_named_separately():
    lines = _render(
        anchor_skipped=["A"], tests_skipped=["B"], target_missing_skipped=["C"]
    )
    joined = "\n".join(lines)
    assert "因锚点不适用被跳过" in joined
    assert "因用例文件在本 checkout 不存在被跳过" in joined
    assert "因目标文件在本 checkout 不存在被跳过" in joined
    assert "· A" in joined and "· B" in joined and "· C" in joined


# ── ⑧ 纯函数性: 同样的输入 ⇒ 同样的输出；不改调用方的列表 ──────────────
def test_render_is_pure():
    anchor = ["A"]
    partial = [("M", ["tests/x.py"])]
    first = _render(anchor_skipped=anchor, partial_coverage=partial)
    second = _render(anchor_skipped=anchor, partial_coverage=partial)
    assert first == second, "同一输入必须给出同一输出（纯函数）"
    assert anchor == ["A"], "渲染不得改动调用方传进来的列表"
    assert partial == [("M", ["tests/x.py"])], "渲染不得改动调用方传进来的列表"
