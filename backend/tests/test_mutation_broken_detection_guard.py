"""
============================================================
守卫: 变异验证脚本的「变异把文件改坏了」判定
  —— 既不许**失明**, 也不许**误判**（2026-10-23）
============================================================

两条相反的失败模式, 都是实测踩到的:

  ⭐ 失明（批次 7-L 修的）: 脚本判"这条变异把文件改坏了(所以守卫根本没跑)"
    时, 看的是**跑器返回的输出窗口**（只有尾部 800 字符）。而标记词
    ("Transform failed" / "error during collection")常常落在窗口**之外**
    ⇒ 判定为 False ⇒ 一条"文件被改坏、守卫**一句断言都没执行**"的变异
    被记成 **"✅ 变异后变红"** = **假红**。
    ⇒ 修法: 判定放到**跑器**里做（那时完整输出还在手上）, 结论用**哨兵前缀**
      到窗口上 ⇒ 调用方在窗口上也能判出来。

  ⭐⭐ 误判（批次 7-M 修的）: 哨兵 `[变异把文件改坏了]` 此前被放进了
    "标记词"集合里**全文扫描** ⇒ 而**守哨兵的这个守卫**, pytest 会把常量的
    repr 一并打进失败输出（`where '[变异把文件改坏了]' = vm._BROKEN_SENTINEL`）
    ⇒ 它把自己判成"变异把文件改坏了" ⇒ 明明红了 2 条断言, 却被记成
    "守卫根本没跑" ⇒ 那条变异**不算数** ⇒ 整轮 rc=1（实测踩到）。
    ⇒ 修法: ① 哨兵**不再参与**"是否坏了"的判定 —— 它只是**前缀**,
      调用方用 startswith 判; ② "是否坏了"的判据**先看失败计数摘要**
      （"2 failed, 300 passed" / "Tests  1 failed | 22 passed"）——
      有失败计数 ⇒ 就是**守卫红了**, 哪怕断言文案里出现了标记词。

本文件守的是修好之后的行为:

  D1  标记词落在**窗口之外**时, 窗口**仍然**要带上哨兵 ⇒ 调用方能判出来
  D2  ⭐ 哨兵**本身不构成**"坏了"的证据（它只是前缀）——
      哨兵靠 **startswith** 判定, 不是靠全文扫描
  D3  **真的**断言失败(守卫抓到了) ⇒ **不许**被误判成"变异改坏了"
      (否则"守卫抓到了"会被读成"变异自己坏了" ⇒ 那条变异不算数)
  D4  ⭐⭐ 断言文案里**恰好出现**标记词/哨兵字样 ⇒ 仍然判成"守卫红了"
      (这正是批次 7-M 实踩的那一类自撞)
  D5  ⭐ 端到端: 跑器加前缀 → 调用方分类 ⇒ "文件坏了"必须被认成 "broken"
      (登记的那条变异就是打在这里的 ⇒ 没有这条, 那条变异打空了也绿)

⚠️ 这些用例必须能**变红**才算有效守卫:
  · 窗口不再带哨兵 ⇒ D1 / D5 变红
  · 哨兵被当成"坏了"的证据 ⇒ D2 变红
  · 断言失败被误判成"改坏了" ⇒ D3 / D4 变红
  · 分类函数不认前缀 ⇒ D5 变红
============================================================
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

#: 一段 pytest 的真实形态: **守卫断言失败**
PYTEST_ASSERTION_FAILED = (
    "FAILED tests/test_mutation_broken_detection_guard.py::test_x - AssertionError: assert 1 == 2\n"
    "1 failed, 300 passed in 5.21s\n"
)

#: 一段 pytest 的真实形态: 收集期就炸了 ⇒ 守卫**根本没跑**
PYTEST_COLLECTION_ERROR = (
    "ERROR collecting tests/test_broken.py\n"
    "E   SyntaxError: invalid syntax\n"
    "=========================== short test summary info ============================\n"
    "ERROR tests/test_broken.py\n"
    "=============================== 1 error in 0.31s ===============================\n"
)


def _pad(head: str, tail: str, width: int = 1200) -> str:
    """造一段"标记词在头部、尾巴是别的东西"的输出。

    ⭐ 关键: 标记词与尾部窗口**不重叠** ⇒ 只看窗口的旧实现必然失明。
    """
    filler = "x" * (width * 2)
    return head + filler + tail


def test_marker_outside_window_is_still_flagged():
    """D1: 标记词落在窗口外 ⇒ 窗口**仍要**带哨兵(这是 7-L 的核心修复)。"""
    out = _pad(VITEST_TRANSFORM_FAILED, "nothing interesting here\n")
    window = vm._window_with_broken_flag(out)

    assert "Transform failed" not in window, (
        "前提不成立: 标记词本该落在窗口外, 否则这条用例证明不了什么"
    )
    assert vm._BROKEN_SENTINEL in window, (
        "标记词落在窗口外时, 窗口没有带哨兵 ⇒ 调用方会把它读成"
        "「✅ 变异后变红」= **假红**(守卫其实一句断言都没执行)"
    )


def test_sentinel_alone_is_not_evidence_of_broken():
    """D2: ⭐ 哨兵**本身**不构成"坏了"的证据 —— 它只是**前缀**。

    ⚠️ 这条是批次 7-M 实踩出来的: 哨兵原先在"标记词"集合里被**全文扫描**,
    而守它的这个守卫, pytest 会把常量的 repr 一并打进失败输出 ⇒
    它把自己判成"变异把文件改坏了" ⇒ 明明红了却被记成"守卫根本没跑"。
    """
    assert not vm._is_broken_mutation(vm._BROKEN_SENTINEL + " some output"), (
        "哨兵被当成了'文件坏了'的证据 ⇒ 守卫自己的失败输出里只要出现哨兵字样"
        "(pytest 会打印常量的 repr), 就会被误判 ⇒ 整轮 rc=1(2026-10-23 实踩)"
    )
    # ⭐ "坏了"只能靠**前缀**判定
    assert vm._classify_mutation(True, vm._BROKEN_SENTINEL + " tail") == "broken"


def test_real_assertion_failure_is_not_broken():
    """D3: **真的**断言失败 ⇒ 不许被误判成"变异把文件改坏了"。

    ⚠️ 方向反了也是错的: 误判成"改坏了"会让"守卫抓到了变异"这一条
    **不算数**(脚本判 ok=False) ⇒ 明明有效的守卫被说成证明不了自己。
    """
    assert not vm._is_broken_mutation(VITEST_ASSERTION_FAILED), (
        "守卫的断言失败被误判成『变异把文件改坏了』"
    )
    assert not vm._is_broken_mutation(PYTEST_ASSERTION_FAILED), (
        "pytest 的断言失败被误判成『变异把文件改坏了』"
    )
    window = vm._window_with_broken_flag(VITEST_ASSERTION_FAILED)
    assert vm._BROKEN_SENTINEL not in window, (
        "守卫断言失败时不该带哨兵 —— 那会把『守卫抓到了变异』读成『变异自己坏了』"
    )


def test_assertion_text_mentioning_markers_is_still_red():
    """D4: ⭐⭐ 断言文案里**恰好出现**标记词/哨兵 ⇒ 仍然判成"守卫红了"。

    ⭐ 这正是批次 7-M 实踩的那一类自撞: 守哨兵的守卫, pytest 打印了
      常量的 repr(`'[变异把文件改坏了]'`) ⇒ 老实现全文扫描 ⇒ 自己判成"坏了"。
    ⇒ 现在判据**先看失败计数摘要**: 有 failed 计数 ⇒ 就是守卫红了。

    ⭐ 夹具里**必须真的带一个标记词**(这里是 "Transform failed with 1 error:"),
      否则这条用例证明不了"标记词出现在断言文案里"这件事 ——
      只带哨兵字样的话, 哨兵已经不在标记集合里了, 那条断言会**恒绿**。
    """
    out = (
        "FAILED tests/test_mutation_broken_detection_guard.py::test_x - AssertionError\n"
        "E   assert window.startswith('[变异把文件改坏了]')\n"
        "E    +  where '[变异把文件改坏了]' = vm._BROKEN_SENTINEL\n"
        "E   Error: Transform failed with 1 error:\n"
        "1 failed, 3 passed in 1.40s\n"
    )
    assert not vm._is_broken_mutation(out), (
        "断言文案里出现哨兵/标记词 ⇒ 被误判成'文件坏了'(2026-10-23 实踩)"
    )
    assert vm._classify_mutation(True, vm._window_with_broken_flag(out)) == "red", (
        "守卫真的红了 ⇒ 必须被分类成 'red', 不许是 'broken'"
    )


def test_end_to_end_broken_is_classified_as_broken():
    """D5: ⭐ 端到端: 跑器加前缀 → 调用方分类 ⇒ "文件坏了"必须认成 "broken"。

    ⭐ 登记的那条变异(窗口不再带哨兵)打的就是这一段 ⇒
      没有这条断言, 那条变异打空了也绿。
    """
    out = _pad(VITEST_TRANSFORM_FAILED, "TAIL-MARKER-HERE\n")
    window = vm._window_with_broken_flag(out)
    assert vm._classify_mutation(True, window) == "broken", (
        "文件坏了(守卫根本没跑)必须被分类成 'broken' ⇒ 不算数, 不许当'守卫能红'"
    )
    # pytest 侧同理
    window2 = vm._window_with_broken_flag(PYTEST_COLLECTION_ERROR)
    assert vm._classify_mutation(True, window2) == "broken"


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


def test_pytest_collection_error_shape_is_recognized():
    """pytest 的收集期报错形态必须被认出来。"""
    assert vm._is_broken_mutation(PYTEST_COLLECTION_ERROR), (
        "pytest 的『ERROR collecting』没被认出来 ⇒ 后端侧仍是假绿温床"
    )
