"""守卫：**「这条变异打红了哪几条用例」必须被实测出来**，且不能瞎编。

============================================================
为什么要有这个守卫（它守的是哪个洞）
============================================================

批次 7-W 实测发现：CI 轮里每条变异都把**整个用例文件**重跑一遍 ⇒
「只跑目标用例」是唯一的大杠杆（后端实测省 **95%**，见报告 §30.4）。

但「只跑目标用例」需要一张 **mutation → 用例** 的映射表。而这张表：

  · ⛔ **不该人写** —— 人写的映射会**静默过期**（用例被改名 ⇒ 映射指空
    ⇒ 过滤匹配到 0 条 ⇒ 「没跑到测试」与「跑完了没红」返回码**长得一样**
    ⇒ 门禁静默失效）。
  · ✅ **该被测出来** —— 变异跑完后，从**完整**输出里抽失败用例名。

⇒ 本守卫盯的就是这个抽取器（`_failed_test_names`）与它在制品里的落地。

⭐ 三条最要紧的性质：

  ① **只认行首的标记词** ⇒ 守卫**自己的断言文案**里出现 "FAIL" 时
     不会被当成一条失败用例（否则计数虚高 ⇒ 映射表指向一堆假用例）。
  ② **空输出必须返回空列表** ⇒ 抽取器**不许编**用例名。
     「没抽到」必须长得像「没抽到」，不能像「抽到了但是空的」。
  ③ ⭐ **夹具必须是实测的，不是猜的**（2026-10-24 实测踩出来的）:
     · **vitest 的失败行带 ANSI 颜色码** ⇒ 行首是 ESC 而不是 "FAIL"
       ⇒ 不剥 ANSI ⇒ 正则**永远**匹配不上 ⇒ 抽取器静默失明;
     · **pytest 在 Windows 上用反斜杠** ⇒ 不归一化成 "/"
       ⇒ 同一个用例在「映射表」与「命令行 nodeid」里长得不一样
       ⇒ 过滤匹配 0 条 ⇒ 门禁静默失效。
     ⇒ 下面两条 `*_MEASURED` 夹具是**真跑一遍抓回来的原始行**，
       不是手写的理想形态。
============================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND_ROOT))

from scripts.dev import verify_e2e_catches_regressions as vm  # noqa: E402

#: ⭐ pytest 的真实失败行（2026-10-24 实测原文，**含 Windows 反斜杠**）
PYTEST_FAILED_MEASURED = (
    "FAILED tests\\test__probe_fail_format.py::test_probe_alpha - AssertionError: p..."
)

#: ⭐ vitest 的真实失败行（2026-10-24 实测原文，**含 ANSI 颜色码**）
VITEST_FAILED_MEASURED = (
    "\x1b[31m\x1b[1m\x1b[7m FAIL \x1b[27m\x1b[22m\x1b[39m "
    "tests/test__probe_fail_format.test.tsx\x1b[2m > \x1b[22m"
    "探针套件\x1b[2m > \x1b[22m探针用例甲"
)

#: ⭐ pytest **参数化**用例的失败行（实测原文）——
#: 非 ASCII 参数会被 pytest 转义成 ``\uXXXX`` 形态。
#: ⚠️ 这里的反斜杠**必须原样保留** —— 一旦被"归一化"成 "/",
#:    nodeid 就**损坏**了 ⇒ 拿它当过滤器必然匹配 0 条。
PYTEST_PARAM_ESCAPED_MEASURED = (
    r"FAILED tests\test_query_normalize_gating.py::TestNoPollutionOnUnrelatedNumbers"
    r"::test_unrelated_number_is_not_expanded[\u62a5\u9500\u91d1\u989d - AssertionError: ..."
)

#: pytest 失败摘要行长这样（**行首**才是标记词）
PYTEST_FAILED = "FAILED tests/test_x.py::test_alpha - AssertionError: 期望 1，实际 2"

#: vitest 的失败行长这样（**无颜色码**的简化形态）
VITEST_FAILED = "FAIL  tests/officeScene.test.tsx > 办公室场景 > 渲染出场景容器"


class TestFailedTestNameExtraction:
    """① 解析：两种跑者的格式都要认得。"""

    def test_pytest_failed_line_is_extracted(self):
        assert vm._failed_test_names(PYTEST_FAILED) == ["tests/test_x.py::test_alpha"]

    def test_vitest_failed_line_is_extracted(self):
        assert vm._failed_test_names(VITEST_FAILED) == [
            "tests/officeScene.test.tsx > 办公室场景 > 渲染出场景容器"
        ]

    def test_mixed_output_yields_both(self):
        out = "\n".join([PYTEST_FAILED, "", VITEST_FAILED, "12 passed, 1 failed"])
        names = vm._failed_test_names(out)
        assert names == [
            "tests/test_x.py::test_alpha",
            "tests/officeScene.test.tsx > 办公室场景 > 渲染出场景容器",
        ]

    def test_assertion_text_mentioning_fail_is_not_a_failed_case(self):
        """⭐ 守卫自己的断言文案里常带 "FAIL"/"FAILED" ⇒ 不能被当成失败用例。

        症状（如果判据没做对）：映射表里多出一堆**根本不存在的用例名**
        ⇒ 「只跑目标用例」时过滤匹配到 0 条 ⇒ 门禁静默失效。
        """
        out = "\n".join(
            [
                "E   AssertionError: expected 'FAIL' marker in output",
                "E   AssertionError: the FAILED sentinel must appear",
                "not-a-failure line",
            ]
        )
        assert vm._failed_test_names(out) == [], "断言文案里的 FAIL 被当成失败用例了"

    def test_empty_output_yields_empty_list(self):
        """⭐ 抽取器**不许编**用例名。"""
        assert vm._failed_test_names("") == []
        assert vm._failed_test_names("12 passed in 1.2s") == []

    def test_only_line_start_markers_count(self):
        out = "\n".join(["  indented FAILED tests/test_x.py::test_beta", "E   FAILED nope"])
        assert vm._failed_test_names(out) == [], "行首之外的标记词被当成失败用例了"


class TestMeasuredFormats:
    """② ⭐ 夹具必须是**实测的** —— 猜出来的夹具会让守卫在真实输出上失明。"""

    def test_measured_pytest_line_is_extracted_with_normalized_path(self):
        """⭐ pytest 在 Windows 上用 **反斜杠** ⇒ 必须归一化成 "/"。

        不归一化的后果：同一个用例在「映射表」与「命令行 nodeid」里
        长得不一样 ⇒ 过滤匹配 0 条 ⇒ 门禁静默失效。
        """
        assert vm._failed_test_names(PYTEST_FAILED_MEASURED) == [
            "tests/test__probe_fail_format.py::test_probe_alpha"
        ]

    def test_measured_vitest_line_with_ansi_is_extracted(self):
        """⭐ vitest 的失败行**带 ANSI 颜色码** ⇒ 不剥 ANSI 就永远认不出来。

        这是抽取器最容易**静默失明**的地方：正则写对了、守卫也绿，
        但真实输出一行都抽不到 ⇒ 映射表全空 ⇒ 后续过滤全部匹配 0 条。
        """
        assert vm._failed_test_names(VITEST_FAILED_MEASURED) == [
            "tests/test__probe_fail_format.test.tsx > 探针套件 > 探针用例甲"
        ]

    def test_measured_vitest_surrounding_noise_is_not_counted(self):
        """⭐ vitest 的输出里还有一堆**含 "fail" 字样但不是失败用例**的行。

        症状（如果判据没做对）：映射表里多出一堆**根本不存在的用例名**
        ⇒ 「只跑目标用例」时过滤匹配到 0 条 ⇒ 门禁静默失效。
        """
        out = "\n".join(
            [
                "\x1b[2m Test Files \x1b[22m \x1b[1m\x1b[31m1 failed\x1b[39m\x1b[22m",
                "\x1b[31m   \x1b[31m×\x1b[31m 探针套件\x1b[2m > \x1b[22m探针用例甲",
                "\x1b[31m\x1b[1m\x1b[7m Failed Tests 1 \x1b[27m\x1b[22m",
                VITEST_FAILED_MEASURED,
            ]
        )
        assert vm._failed_test_names(out) == [
            "tests/test__probe_fail_format.test.tsx > 探针套件 > 探针用例甲"
        ]

    def test_parametrized_escaped_param_is_not_corrupted(self):
        """⭐⭐ pytest **参数化** nodeid 里的转义 ``\\uXXXX`` 必须**原样保留**。

        ⚠️ 这是一条**实测**踩出来的 bug（2026-10-24）：
        归一化路径时用了 ``replace("\\\\", "/")`` ⇒ 把**转义里的反斜杠**
        也换成了正斜杠 ⇒ nodeid 从 ``[\\u62a5]`` 变成 ``[/u62a5]``
        ⇒ **被损坏** ⇒ 拿它当过滤器必然匹配 0 条 ⇒ 门禁静默失效。

        ⇒ 纪律：归一化**只动 ``::`` 之前**的路径那一段。
        """
        assert vm._failed_test_names(PYTEST_PARAM_ESCAPED_MEASURED) == [
            r"tests/test_query_normalize_gating.py::TestNoPollutionOnUnrelatedNumbers"
            r"::test_unrelated_number_is_not_expanded[\u62a5\u9500\u91d1\u989d"
        ]

    def test_parametrized_node_keeps_its_brackets(self):
        """⚠️ 参数化 nodeid 的 ``[...]`` 必须完整保留（少一个括号就匹配不上）。"""
        out = (
            "FAILED tests\\test_x.py::test_a[2024] - AssertionError: boom"
        )
        assert vm._failed_test_names(out) == ["tests/test_x.py::test_a[2024]"]


class TestCasesForVerdictWiring:
    """④ ⭐ 接线：「**什么时候**该点名用例」也是一条独立性质。

    ⛔ 绿/坏/没跑成**都不该**点名用例 —— 点名了就等于替它们背书:
    「这条守卫打红了 X 用例」会被读成真话, 而它压根没红。
    """

    def test_red_verdict_names_the_failed_cases(self):
        assert vm._cases_for_verdict("red", [VITEST_FAILED_MEASURED]) == [
            "tests/test__probe_fail_format.test.tsx > 探针套件 > 探针用例甲"
        ]

    def test_green_verdict_names_nothing(self):
        out = "\n".join([PYTEST_FAILED_MEASURED, VITEST_FAILED_MEASURED])
        assert vm._cases_for_verdict("green", [out]) == [], "绿却点名了用例"

    def test_broken_verdict_names_nothing(self):
        out = "\n".join([PYTEST_FAILED_MEASURED, VITEST_FAILED_MEASURED])
        assert vm._cases_for_verdict("broken", [out]) == [], "坏却点名了用例"

    def test_not_executed_verdict_names_nothing(self):
        out = "\n".join([PYTEST_FAILED_MEASURED, VITEST_FAILED_MEASURED])
        assert vm._cases_for_verdict("not-executed", [out]) == [], "没跑成却点名了用例"

    def test_empty_output_names_nothing(self):
        assert vm._cases_for_verdict("red", [""]) == []


class TestTimingLineShowsCoverage:
    """⑤ ⭐ CI 日志里必须**看得见**「抽取器有没有失明」。"""

    def _line(self, *, with_cases: bool) -> str:
        art = vm._build_timing_artifact(
            [
                {
                    "name": "A",
                    "tests": ["tests/test_x.py"],
                    "seconds": 1.0,
                    "ran": True,
                    "verdict": "red",
                    "cases": ["tests/test_x.py::test_alpha"] if with_cases else [],
                }
            ]
        )
        return vm._render_timing_line(art, "out.json")

    def test_line_carries_both_red_counters(self):
        line = self._line(with_cases=True)
        assert "变红 1 条" in line, f"日志行没印变红条数: {line!r}"
        assert "点名用例 1 条" in line, f"日志行没印点名覆盖: {line!r}"

    def test_blind_extraction_is_visible_in_the_log(self):
        """⭐ 判红却抽不到用例名 ⇒ 日志里必须**当场**看得见。

        否则症状（一切正常）与真相（抽取器失明）完全一样，
        要翻 JSON 才知道出了事 —— 而 JSON 没人看。
        """
        line = self._line(with_cases=False)
        assert "变红 1 条" in line
        assert "点名用例 0 条" in line, f"失明在日志里看不出来: {line!r}"

    def test_line_has_no_skip_word(self):
        """⚠️ 这行**绝不能**含「跳过」二字 ⇒ 否则会撞 CI 的「0 跳过」闸门。"""
        for with_cases in (True, False):
            assert "跳过" not in self._line(with_cases=with_cases)

    def test_coverage_helper_shows_the_gap(self):
        """⭐ 覆盖度段本身：两个数**必须不一样**时才看得出失明。"""
        assert vm._render_coverage({"red_entries": 3, "red_entries_with_cases": 0}) == (
            "变红 3 条(其中点名用例 0 条)"
        )
        assert vm._render_coverage({"red_entries": 3, "red_entries_with_cases": 3}) == (
            "变红 3 条(其中点名用例 3 条)"
        )


class TestEntryRecordShape:
    """③⭐ 记录（循环里造的那条）**本身**也要被守 —— 它是制品的**唯一**输入。

    ⚠️ 这条类存在的理由是**实测踩到的一个打偏的变异**：
    那条变异把记录里的 `cases` 字段改名 ⇒ 而守卫只测了制品构建器
    （拿**合成**记录喂它）⇒ 守卫**一条断言都没碰到** ⇒ 变异**仍绿**
    ⇒ 那条变异**什么都没证明**。
    ⇒ 把记录构建抽成纯函数 `_entry_record` 之后，缺口才被堵上。
    """

    def _record(self, **over):
        base = {
            "name": "A",
            "tests": ["tests/test_x.py"],
            "seconds": 1.0,
            "ran": True,
            "verdict": "red",
            "cases": ["tests/test_x.py::test_alpha"],
        }
        base.update(over)
        return vm._entry_record(**base)

    def test_record_carries_cases(self):
        rec = self._record()
        assert rec["cases"] == ["tests/test_x.py::test_alpha"], "记录里没有 cases"

    def test_record_carries_the_other_fields(self):
        rec = self._record()
        assert rec["name"] == "A"
        assert rec["tests"] == ["tests/test_x.py"]
        assert rec["ran"] is True
        assert rec["verdict"] == "red"

    def test_record_is_the_shape_the_artifact_consumes(self):
        """⭐ 记录 → 制品的**形状契约**：制品必须原样带出 `cases`。"""
        rec = self._record()
        art = vm._build_timing_artifact([rec])
        assert art["measured"][0]["cases"] == rec["cases"], "制品没原样带出 cases"
        assert art["totals"]["red_entries_with_cases"] == 1, "覆盖度没算上这条"

    def test_record_copies_its_inputs(self):
        """⚠️ 记录必须**拷贝**入参 ⇒ 否则调用方后续改列表会**回溯改掉**已落盘的记录。"""
        cases = ["tests/test_x.py::test_alpha"]
        rec = vm._entry_record(
            name="A",
            tests=["tests/test_x.py"],
            seconds=1.0,
            ran=True,
            verdict="red",
            cases=cases,
        )
        cases.append("tests/test_x.py::test_beta")
        assert rec["cases"] == ["tests/test_x.py::test_alpha"], "记录没拷贝 cases"


class TestArtifactCarriesCases:
    """③ 制品里必须**看得见**「red 但没点名用例」这件事。"""
    def _timings(self, *, with_cases: bool):
        return [
            {
                "name": "A",
                "tests": ["tests/test_x.py"],
                "seconds": 1.0,
                "ran": True,
                "verdict": "red",
                "cases": ["tests/test_x.py::test_alpha"] if with_cases else [],
            },
            {
                "name": "B",
                "tests": ["tests/test_y.py"],
                "seconds": 2.0,
                "ran": True,
                "verdict": "green",
                "cases": [],
            },
        ]

    def test_measured_records_carry_a_cases_field(self):
        art = vm._build_timing_artifact(self._timings(with_cases=True))
        assert all("cases" in m for m in art["measured"]), "measured 里没有 cases 字段"

    def test_red_entry_with_cases_is_counted(self):
        art = vm._build_timing_artifact(self._timings(with_cases=True))
        assert art["totals"]["red_entries"] == 1
        assert art["totals"]["red_entries_with_cases"] == 1

    def test_red_entry_without_cases_is_visible_not_hidden(self):
        """⭐ 「red 却没点名用例」必须**暴露在 totals 里**，而不是被悄悄吞掉。

        这是 fail-closed 的形态：不是"禁止出现"，而是"出现时必须被看见"
        ⇒ 否则抽取器失明了也没人知道。
        """
        art = vm._build_timing_artifact(self._timings(with_cases=False))
        assert art["totals"]["red_entries"] == 1
        assert art["totals"]["red_entries_with_cases"] == 0, (
            "red 却没点名用例这件事被吞掉了 ⇒ 抽取器可能已经失明却没人知道"
        )

    def test_totals_are_derivable_from_the_records(self):
        art = vm._build_timing_artifact(self._timings(with_cases=True))
        t = art["totals"]
        assert t["red_entries"] == sum(1 for m in art["measured"] if m["verdict"] == "red")
        assert t["red_entries_with_cases"] == sum(
            1 for m in art["measured"] if m["verdict"] == "red" and m["cases"]
        )

    def test_green_entry_has_no_cases(self):
        art = vm._build_timing_artifact(self._timings(with_cases=True))
        green = [m for m in art["measured"] if m["verdict"] == "green"]
        assert all(not m["cases"] for m in green), "green 的条目不该点名用例"
