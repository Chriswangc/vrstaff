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
