"""守卫：**成本制品**（逐条耗时）必须自洽 + fail-closed + 不撞「0 跳过」闸门。

============================================================
为什么要有这个守卫（它守的是哪个洞）
============================================================

`ci.yml` 的 `@budget per_entry_seconds` 之前是**人肉常数** ——
「实测」二字只活在旁边的散文里，而散文会被下一个人改口径、悄悄换掉数字，
**没有任何东西会红**（见 AGENTS.md §22 / §37）。

批次 7-V 实测又证明：**加贵条目 ≠ 加 N × 均价**
（新增 15 条前端 vitest 条目 ⇒ 整轮混合均值 9.17 → 11.21 秒/条）
⇒ 想回答「每加一条前端用例值不值」，成本必须能**从数据算出来**。

⇒ 批次 7-W 给变异脚本加了**逐条计时**，落一份**机器可读的成本制品**
（`--timings-out`）。本守卫盯的就是这份制品的**性质**：

  ① **fail-closed**：没跑成的条目（`ran=False`）**不进**求和
     —— 「没跑成的样本」若以极短耗时混进成本表，就是一行**看不出问题**的
     假数据 ⇒ 比「表里少一行」危险得多（后者一眼看得出）。
  ② **自洽**：制品里的每个数都能由它自己的字段算出来（不许有对不上的数）。
  ③ **归因不超发**：按被测文件归因时，单文件的秒数不得超过总额。
  ④ **不撞闸门**：制品那行日志**不许**被 CI 的「0 跳过」闸门命中
     —— 那道闸门判的是「某条性质完全没被验证」，而成本制品只是**观测**。

⚠️ 纪律：判据④的**闸门正则从已提交的 ci.yml 里抽**，待判定文本 =
  **本文件真实渲染出来的行**（不手抄文案、不手抄正则）。
============================================================
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND_ROOT))

from scripts.dev import verify_e2e_catches_regressions as vm  # noqa: E402

REPO_ROOT = _BACKEND_ROOT.parent
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"


def _sample_timings() -> list[dict]:
    """一份**合成**的逐条计时样本（覆盖：红 / 绿 / 没跑成 / 挂两个文件）。"""
    return [
        {"name": "A", "tests": ["tests/test_x.py"], "seconds": 10.0, "ran": True, "verdict": "red"},
        {
            "name": "B",
            "tests": ["tests/officeScene.test.tsx"],
            "seconds": 12.5,
            "ran": True,
            "verdict": "green",
        },
        {
            "name": "C",
            "tests": ["tests/test_z.py"],
            "seconds": 0.2,
            "ran": False,
            "verdict": "not-executed",
        },
        {
            "name": "D",
            "tests": ["tests/test_a.py", "tests/test_b.py"],
            "seconds": 8.0,
            "ran": True,
            "verdict": "red",
        },
    ]


def _artifact(timings: list[dict] | None = None) -> dict:
    return vm._build_timing_artifact(
        timings if timings is not None else _sample_timings(),
        shard_label="1/3",
        entries_total=4,
        baseline_seconds=100.0,
        mutation_seconds=30.7,
    )


def _skip_gate_pattern() -> re.Pattern[str]:
    """从**已提交的 ci.yml** 里抽「0 跳过」闸门（不手抄）。

    ⚠️ ci.yml 里模式**只允许有一个定义**（`PATTERN=` 或 `grep -X '...'`）
    —— 两处各写一份的模式会各自漂移 ⇒ 闸门的实际行为与人的理解不一致。
    """
    src = CI_YML.read_text(encoding="utf-8")
    found = set(re.findall(r"grep -[a-zA-Z]* '([^']*跳过[^']*)'", src))
    found |= set(re.findall(r"PATTERN='([^']*跳过[^']*)'", src))
    assert len(found) == 1, f"ci.yml 里的闸门模式有 {len(found)} 种写法 ⇒ 它们可能已经漂移: {found}"
    return re.compile(found.pop())


class TestTimingArtifactFailClosed:
    """① 没跑成的样本**不进**求和。"""

    def test_not_ran_sample_is_excluded_from_measured(self):
        art = _artifact()
        measured_names = {m["name"] for m in art["measured"]}
        not_ran_names = {m["name"] for m in art["not_ran"]}
        assert "C" not in measured_names, "没跑成的条目混进了 measured"
        assert "C" in not_ran_names, "没跑成的条目没被点名"

    def test_not_ran_seconds_are_not_in_the_total(self):
        art = _artifact()
        total = art["totals"]["measured_seconds"]
        # 样本里唯一"没跑成"的那条只要 0.2 秒 ⇒ 它若进了求和，总额会变成 30.7
        assert total == 30.5, f"总额把没跑成的样本算进去了: {total}"
        assert art["totals"]["measured_entries"] == 3

    def test_measured_entries_all_report_ran_true(self):
        art = _artifact()
        assert all(m.get("ran") is True for m in art["measured"]), (
            "measured 里混进了 ran!=True 的条目"
        )
        assert all(m.get("ran") is False for m in art["not_ran"]), (
            "not_ran 里混进了 ran!=False 的条目"
        )


class TestTimingArtifactSelfConsistent:
    """② 制品里每个数都能由它自己的字段算出来。"""

    def test_total_equals_sum_of_measured(self):
        art = _artifact()
        assert art["totals"]["measured_seconds"] == sum(m["seconds"] for m in art["measured"])

    def test_entry_counts_add_up(self):
        art = _artifact()
        assert art["totals"]["measured_entries"] == len(art["measured"])
        assert art["totals"]["not_ran_entries"] == len(art["not_ran"])
        assert len(art["measured"]) + len(art["not_ran"]) == 4

    def test_measured_and_not_ran_do_not_overlap(self):
        art = _artifact()
        a = {m["name"] for m in art["measured"]}
        b = {m["name"] for m in art["not_ran"]}
        assert not (a & b), f"同一条既在 measured 又在 not_ran: {a & b}"

    def test_schema_is_declared(self):
        art = _artifact()
        assert art["schema"] == vm.TIMING_ARTIFACT_SCHEMA

    def test_per_entry_average_is_derived(self):
        art = _artifact()
        t = art["totals"]
        assert t["measured_seconds_per_entry"] == round(
            t["measured_seconds"] / t["measured_entries"], 3
        )


class TestTimingArtifactAttribution:
    """③ 按被测文件归因时**不超发**。"""

    def test_single_file_seconds_never_exceed_total(self):
        art = _artifact()
        total = art["totals"]["measured_seconds"]
        for f, v in art["by_file"].items():
            assert v["seconds"] <= total + 1e-6, f"{f} 的秒数超过了总额"

    def test_single_file_entries_never_exceed_measured_count(self):
        art = _artifact()
        for f, v in art["by_file"].items():
            assert v["entries"] <= art["totals"]["measured_entries"], (
                f"{f} 的条目数超过了实测条目数"
            )

    def test_every_measured_entry_is_attributed_to_at_least_one_file(self):
        art = _artifact()
        assert sum(v["entries"] for v in art["by_file"].values()) >= len(art["measured"])

    def test_by_file_covers_exactly_the_files_that_were_run(self):
        art = _artifact()
        used = {f for m in art["measured"] for f in m["tests"]}
        assert set(art["by_file"]) == used, (
            f"by_file 的文件集合与实际跑过的文件对不上: {set(art['by_file'])} vs {used}"
        )


class TestTimingLineDoesNotTripSkipGate:
    """④ 制品那行**不许**被 CI 的「0 跳过」闸门命中。"""

    def test_rendered_line_does_not_match_skip_gate(self):
        art = _artifact()
        line = vm._render_timing_line(art, "out.json")
        gate = _skip_gate_pattern()
        assert not gate.search(line), f"成本制品那行会撞「0 跳过」闸门 ⇒ CI 会误红: {line!r}"

    def test_rendered_line_is_a_log_line(self):
        art = _artifact()
        line = vm._render_timing_line(art, "out.json")
        assert line.startswith("[verify] "), "制品那行不是日志行"
        assert "成本制品" in line, "制品那行没有自报身份"

    def test_gate_pattern_is_unique_in_ci_yml(self):
        # 抽正则本身就会断言唯一性；这里再显式跑一遍，让失败信息更直白
        assert _skip_gate_pattern() is not None
