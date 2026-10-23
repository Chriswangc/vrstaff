"""
================================================================
守卫: 变异验证脚本的「变异把文件改坏了」判定**不许失明**（2026-10-23）
================================================================

背景（实测事故，见 deliverables/engineering-assurance/
optimization-audit-2026-10-21.md §21.7）:

  脚本判"这条变异把文件改坏了(所以守卫根本没跑)"时，看的是**跑器返回的
  输出窗口**（只有尾部 800 字符）。而标记词("Transform failed" /
  "error during collection")常常落在窗口**之外** ⇒ 判定为 False ⇒

  ⇒ 一条"文件被改坏、守卫**一句断言都没执行**"的变异被记成
     **"✅ 变异后变红"** = **假红**。

  ⭐ 实测现场: 前端那条变异(办公室徽标)的替换串用了 **Python 风格的 `#`
  注释** ⇒ 在 TypeScript 里是语法错误 ⇒ esbuild 转译失败 ⇒
  vitest 收集到 **0 个用例** ⇒ 返回码非 0 ⇒ 假红成立。
  ⇒ 结论"全部守卫都证明了自己能红"里，**混进了一条什么都没证明的**。

本文件守的是修好之后的行为:

  D1  标记词落在**窗口之外**时, 窗口**仍然**要带上哨兵 ⇒ 调用方能判出来
  D2  哨兵本身能被 `_is_broken_mutation` 认出来(否则前缀白加)
  D3  **真的**断言失败(守卫抓到了) ⇒ **不许**被误判成"变异改坏了"
      (否则"守卫抓到了"会被读成"变异自己坏了" ⇒ 那条变异不算数)

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 窗口不再带哨兵 ⇒ test_marker_outside_window_is_still_flagged 变红
  · 哨兵不被承认 ⇒ test_sentinel_is_recognized_as_broken 变红
  · 断言失败被误判成"改坏了" ⇒ test_real_assertion_failure_is_not_broken 变红
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.dev import verify_e2e_catches_regressions as vm  # noqa: E402

#: 一段 vitest 的真实形态: 转译失败 ⇒ 守卫**根本没跑**
VITEST_TRANSFORM_FAILED = (
    " FAIL  tests/virtualOffice.test.tsx [ tests/virtualOffice.test.tsx ]\n"
    "Error: Transform failed with 1 error:\n"
    "frontend/src/components/OfficeDeskCard.tsx:65:1: ERROR: Syntax error \"1\"\n"
    "  Plugin: vite:esbuild\n"
    "error during build\n"
)

#: 一段 vitest 的真实形态: **守卫断言失败** ⇒ 这才是"守卫抓到了变异"
VITEST_ASSERTION_FAILED = (
    " FAIL  tests/virtualOffice.test.tsx > ⭐ 多任务时两件事不互相吞 (R3.1)\n"
    "AssertionError: Unable to find an element by: [data-testid=\"office-pending-it_support\"]\n"
    " ❯ tests/virtualOffice.test.tsx:210:31\n"
    "Tests  1 failed | 22 passed (23)\n"
)


def _pad(head: str, tail: str, width: int = 1200) -> str:
    """造一段"标记词在头部、尾巴是别的东西"的输出。

    ⭐ 关键: 标记词与尾部窗口**不重叠** ⇒ 只看窗口的旧实现必然失明。
    """
    filler = "x" * (width * 2)
    return head + filler + tail


def test_marker_outside_window_is_still_flagged():
    """D1: 标记词落在窗口外 ⇒ 窗口**仍要**带哨兵(这是本次的核心修复)。"""
    out = _pad(VITEST_TRANSFORM_FAILED, "nothing interesting here\n")
    window = vm._window_with_broken_flag(out)

    assert "Transform failed" not in window, (
        "前提不成立: 标记词本该落在窗口外, 否则这条用例证明不了什么"
    )
    assert vm._BROKEN_SENTINEL in window, (
        "标记词落在窗口外时, 窗口没有带哨兵 ⇒ 调用方会把它读成"
        "「✅ 变异后变红」= **假红**(守卫其实一句断言都没执行)"
    )


def test_sentinel_is_recognized_as_broken():
    """D2: 哨兵前缀必须能被 `_is_broken_mutation` 认出来(否则前缀白加)。"""
    assert vm._is_broken_mutation(vm._BROKEN_SENTINEL + " some output"), (
        "哨兵不被承认 ⇒ 调用方在窗口上还是判不出来 ⇒ 前缀等于没加"
    )


def test_real_assertion_failure_is_not_broken():
    """D3: **真的**断言失败 ⇒ 不许被误判成"变异把文件改坏了"。

    ⚠️ 方向反了也是错的: 误判成"改坏了"会让"守卫抓到了变异"这一条
    **不算数**(脚本判 ok=False) ⇒ 明明有效的守卫被说成证明不了自己。
    """
    assert not vm._is_broken_mutation(VITEST_ASSERTION_FAILED), (
        "守卫的断言失败被误判成『变异把文件改坏了』"
    )
    window = vm._window_with_broken_flag(VITEST_ASSERTION_FAILED)
    assert vm._BROKEN_SENTINEL not in window, (
        "守卫断言失败时不该带哨兵 —— 那会把『守卫抓到了变异』读成『变异自己坏了』"
    )


def test_window_still_carries_the_tail_for_diagnosis():
    """窗口除了带哨兵, 还得**留着尾部** ⇒ 打印出来才看得到现场。"""
    out = _pad(VITEST_TRANSFORM_FAILED, "TAIL-MARKER-HERE\n")
    window = vm._window_with_broken_flag(out)
    assert "TAIL-MARKER-HERE" in window, "窗口把尾部丢了 ⇒ 失败时看不到现场"
    assert vm._BROKEN_SENTINEL in window


def test_vitest_transform_failure_shape_is_recognized():
    """vitest 的转译失败形态必须落在标记词里(否则上面的用例只是自说自话)。"""
    assert vm._is_broken_mutation(VITEST_TRANSFORM_FAILED), (
        "vitest 的『Transform failed』没被认出来 ⇒ 前端侧仍是假红温床"
    )
