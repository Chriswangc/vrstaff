"""
================================================================
守卫: 变异验证脚本的**兜底还原不得摧毁并发编辑**（2026-10-22，批次 7-C）
================================================================
背景（真实事故，见 deliverables/engineering-assurance/
optimization-audit-2026-10-21.md §13.8）:

  脚本的兜底逻辑原是:
      当前字节 != **启动快照** ⇒ 判为"未还原" ⇒ write_bytes(启动快照)
  这个判据把「**别人在我运行期间写的改动**」当成了"我没还原干净",
  于是**主动把它按启动快照覆盖掉**。而启动快照恰好 == HEAD →
  git status 显示干净、git diff 为空 → **零信号** → 双方都查不出发生过什么。

  实测后果: 另一会话的 5 个在途文件被抹成"脚本启动时的内容",
  丢的正是对方在途的编辑; 而受害文件的 mtime 全部相同(批量写回的指纹)。

本文件守的是修好之后的行为:
  · **我留下的变异态** → 还原（这是兜底的本职）
  · **别人改过的文件** → 只报告, **绝不写回**
================================================================
"""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from scripts.dev import verify_e2e_catches_regressions as vm  # noqa: E402


def _tmp_file(tmp_path: Path, content: bytes) -> Path:
    p = tmp_path / "target.py"
    p.write_bytes(content)
    return p


def test_foreign_edit_is_not_overwritten(tmp_path):
    """⭐ 别人在我运行期间改的文件 → **绝不能被写回**。

    这条就是事故本身的守卫: 旧逻辑会把它覆盖成启动快照。
    """
    original = b"line1\nline2\n"
    p = _tmp_file(tmp_path, original)
    foreign = "line1\nline2\n# 别人的在途改动\n".encode()

    vm.MUTATED_SNAPSHOTS.clear()
    p.write_bytes(foreign)
    dirty, foreign_files = vm._restore_leftover_mutations({p: original})

    assert p.read_bytes() == foreign, "别人的改动被写回了 —— 这就是那次事故的形态"
    assert dirty == [], "别人的改动不该被当成'我的变异态'"
    assert foreign_files == [p], "别人的改动必须被单独报出来"


def test_own_mutation_state_is_restored(tmp_path):
    """我留下的变异态 → 必须还原（兜底的本职不能丢）。"""
    original = b"line1\nline2\n"
    mutated = b"line1\nMUTATED\n"
    p = _tmp_file(tmp_path, mutated)

    vm.MUTATED_SNAPSHOTS.clear()
    vm.MUTATED_SNAPSHOTS[p] = mutated
    dirty, foreign_files = vm._restore_leftover_mutations({p: original})

    assert p.read_bytes() == original, "我留下的变异态没有被还原"
    assert dirty == [p]
    assert foreign_files == []


def test_already_restored_file_is_noop(tmp_path):
    """已经还原好的文件 → 不该有任何动作。"""
    original = b"line1\nline2\n"
    p = _tmp_file(tmp_path, original)

    vm.MUTATED_SNAPSHOTS.clear()
    dirty, foreign_files = vm._restore_leftover_mutations({p: original})

    assert p.read_bytes() == original
    assert dirty == [] and foreign_files == []


def test_foreign_edit_on_file_we_also_mutated_is_not_overwritten(tmp_path):
    """⭐ 最毒的情形：**同一个文件**，我变异过，别人又改了它。

    这时"当前字节"既不是 pristine 也不是我的变异态 →
    说明有人在我之后动过它 → 只报告, 不动手。
    （旧逻辑在这里会把对方刚写的内容直接抹掉。）
    """
    original = b"line1\nline2\n"
    mutated = b"line1\nMUTATED\n"
    theirs = "line1\nMUTATED\n# 对方接着改的\n".encode()
    p = _tmp_file(tmp_path, theirs)

    vm.MUTATED_SNAPSHOTS.clear()
    vm.MUTATED_SNAPSHOTS[p] = mutated
    dirty, foreign_files = vm._restore_leftover_mutations({p: original})

    assert p.read_bytes() == theirs, "对方在变异之后写的改动被抹掉了"
    assert dirty == []
    assert foreign_files == [p]


def test_mutate_records_the_mutated_snapshot(tmp_path):
    """⭐ `_mutate` 必须登记"变异态字节"，否则上面那条判据无从判断。

    没有这张表，"当前字节 != 启动快照"就只能一律当成"未还原"——
    也就回到了会摧毁并发编辑的那条老路。
    """
    p = tmp_path / "target.py"
    p.write_text("alpha = 1\nbeta = 2\n", encoding="utf-8", newline="")

    vm.MUTATED_SNAPSHOTS.clear()
    restore = vm._mutate(p, r"^beta = 2$", "beta = 999", "登记快照用")
    try:
        assert p.read_text(encoding="utf-8") == "alpha = 1\nbeta = 999\n"
        assert vm.MUTATED_SNAPSHOTS.get(p) == b"alpha = 1\nbeta = 999\n", (
            "变异态字节没有登记进 MUTATED_SNAPSHOTS"
        )
    finally:
        restore()
        vm.MUTATED_SNAPSHOTS.clear()


# ============================================================
# 变异"自身把文件改坏了"的判定 —— 别把断言文案当成 traceback
# ============================================================

def test_assertion_text_mentioning_an_exception_is_not_a_broken_mutation():
    """⭐ 守卫的**断言文案**里提到异常类名 ≠ 变异把文件改坏了（2026-10-22 实测）。

    背景：依赖契约守卫的提示语里写了 "try/except ImportError(可降度)"。
    旧实现是"整段输出里 `in` 一下异常类名就算数" ⇒ 守卫**正确地红了**却被读成
    "收集期报错、守卫根本没跑" ⇒ 这条变异不算数、整轮报失败。

    方向是保守的（不会放行假绿），但会让人误以为自己的新守卫证明不了自己 ——
    而真实原因只是**文案里提了一句异常名**。

    判据：真 traceback 里异常类名后面一定跟着冒号
    （"ModuleNotFoundError: No module named 'x'"），
    断言文案里则是句子里提到它，后面跟的是别的字符。
    """
    assertion_out = (
        "E   AssertionError: 以下第三方模块被代码直接 import, 但 requirements.txt 里没有声明\n"
        "若它确实只在该 import 外面包了 try/except ImportError(可降级), "
        "也**要声明** —— 否则用户第一次用到那个功能就撞 ImportError。\n"
        "1 failed, 4 passed in 3.20s\n"
    )
    assert not vm._is_broken_mutation(assertion_out), (
        "断言文案里提到异常类名被误判成'变异把文件改坏了' —— "
        "守卫正确变红却不算数"
    )


def test_real_traceback_is_still_detected_as_broken_mutation():
    """收紧判据**不能**放走真 traceback：收集期炸了仍然必须被识别出来。"""
    collection_out = (
        "ERROR collecting tests/test_x.py\n"
        "E   ModuleNotFoundError: No module named 'scripts.dev.repo_files'\n"
        "!!! Interrupted: 1 error during collection !!!\n"
    )
    assert vm._is_broken_mutation(collection_out), "真收集期报错没被识别出来"

    syntax_out = "E   SyntaxError: invalid syntax\n"
    assert vm._is_broken_mutation(syntax_out), "真语法错误没被识别出来"

    vitest_out = "Failed to load ./tests/x.test.ts\n"
    assert vm._is_broken_mutation(vitest_out), "vitest 侧的收集失败没被识别出来"


# ============================================================
# 锚点不适用 → 跳过，而不是让整轮崩掉（2026-10-22，批次 7-E）
# ============================================================

def test_anchor_miss_raises_a_dedicated_exception(tmp_path):
    """⭐ 锚点不匹配必须抛**专用异常**，而不是 AssertionError。

    背景（2026-10-22 实测）：某条变异指向 `app/agent/tasks/repo.py` 里一段
    **只有未提交版本才有**的代码 ⇒ 干净 checkout 里锚点不匹配 ⇒ 旧实现直接
    `raise AssertionError` ⇒ **整轮崩**（结论段都没打印），后面几十条变异
    一条没跑 —— 而"这条不适用"只是个局部事实。

    专用异常的两个要求：
      ① 必须是**可区分**的类型（调用方才能决定"跳过"还是"报错"）
      ② **不能**继承 AssertionError —— 否则会被"变异写坏了"那类判据当成
         broken mutation 处理，方向就错了
    """
    p = tmp_path / "target.py"
    p.write_text("def f():\n    return 1\n", encoding="utf-8")

    with pytest.raises(vm._AnchorMiss):
        vm._mutate(p, r"^(\s+)never_here = 1$", r"\1never_here = 2", "探针用例")

    assert not issubclass(vm._AnchorMiss, AssertionError), (
        "_AnchorMiss 不能继承 AssertionError —— 否则它会被当成"
        "'变异把文件改坏了'处理, 而它其实是'这条变异不适用'"
    )


def test_anchor_miss_leaves_the_file_untouched(tmp_path):
    """锚点不匹配时**不能**改文件（更不能写坏它）。"""
    original = "def f():\n    return 1\n"
    p = tmp_path / "target.py"
    p.write_text(original, encoding="utf-8")

    with pytest.raises(vm._AnchorMiss):
        vm._mutate(p, r"^(\s+)never_here = 1$", r"\1never_here = 2", "探针用例")

    assert p.read_text(encoding="utf-8") == original, (
        "锚点不匹配却动了文件 —— 那是变异失败后的残留"
    )
