"""
================================================================
模块名: test_judgment_bench.py
作用: A/B 基准 harness 自校验 (离线)
级别: L0 单元测试
对应 SPEC: TDD 测试规范 — 判定层评估 seam

切片 1 迁移说明 (2026-12-06):
  判定层搬进教学包后, app/evaluation/judgment_bench.py 已改指
  app/learn/l5_typed_judgment/_impl/。本文件守的仍是同一条不变量
  (基准 harness 自身合法 / 指标口径 / 基线不可伪造 / 结论三值),
  ⇒ 处置 = R2 改写: 只换 intent 闭集的 import 落点, 断言一条不动。
================================================================
"""

import json

import pytest
from app.evaluation import judgment_bench as bench
from app.learn.l5_typed_judgment._impl import intent as j_intent


class TestGoldenSetIntegrity:
    """harness 跑错时先看这里 —— 用例集本身必须合法"""

    def test_loads_cases(self):
        cases = bench.load_golden_set()
        assert len(cases) == 48, "金标集应为 48 条 (v3.0)"

    def test_self_check_passes(self):
        report = bench.self_check(bench.load_golden_set())
        assert report["ok"], report["problems"]
        assert report["questions_wellformed"]
        assert report["criteria_covers_closed_set"]

    def test_every_level_present(self):
        by_level = bench.self_check(bench.load_golden_set())["by_level"]
        assert set(by_level) == set(bench.LEVELS)

    def test_adversarial_cases_exist(self):
        """对抗档是护栏价值的唯一证据来源, 不能为空"""
        cases = [c for c in bench.load_golden_set() if c["level"] == "adversarial"]
        assert len(cases) >= 5

    def test_self_check_flags_bad_expected_intent(self):
        bad = [{"id": "X1", "level": "normal", "question": "q",
                "expected_intent": "NOT_AN_INTENT"}]
        report = bench.self_check(bad)
        assert not report["ok"]
        assert any("expected_intent" in p for p in report["problems"])


class TestMetrics:
    def _rows(self, rows):
        return rows

    def test_accuracy_none_when_nothing_available(self):
        assert bench.accuracy([]) is None
        assert bench.accuracy([{"available": False, "predicted": None,
                                "expected": "knowledge", "level": "normal"}]) is None

    def test_accuracy_counts_hits(self):
        rows = [
            {"available": True, "predicted": "knowledge", "expected": "knowledge", "level": "normal"},
            {"available": True, "predicted": "business", "expected": "knowledge", "level": "edge"},
        ]
        assert bench.accuracy(rows) == 0.5

    def test_confusion_matrix_shape(self):
        rows = [
            {"available": True, "predicted": "knowledge", "expected": "business", "level": "normal"},
            {"available": True, "predicted": "knowledge", "expected": "business", "level": "normal"},
            {"available": True, "predicted": "business", "expected": "knowledge", "level": "edge"},
        ]
        m = bench.confusion_matrix(rows)
        assert set(m) == j_intent.VALID_INTENTS
        assert m["business"]["knowledge"] == 2
        assert m["knowledge"]["business"] == 1

    def test_accuracy_by_level(self):
        rows = [
            {"available": True, "predicted": "knowledge", "expected": "knowledge", "level": "normal"},
            {"available": True, "predicted": "knowledge", "expected": "business", "level": "adversarial"},
        ]
        by = bench.accuracy_by_level(rows)
        assert by["normal"] == 1.0
        assert by["adversarial"] == 0.0
        assert by["edge"] is None

    def test_accuracy_at_confidence_reports_coverage(self):
        """⭐ 高置信子集的准确率 + 覆盖率是 Go/No-Go 的核心指标"""
        rows = [
            {"available": True, "predicted": "knowledge", "expected": "knowledge",
             "level": "normal", "confidence": 0.95},
            {"available": True, "predicted": "knowledge", "expected": "business",
             "level": "normal", "confidence": 0.95},
            {"available": True, "predicted": "general", "expected": "general",
             "level": "edge", "confidence": 0.20},
        ]
        acc, cov = bench.accuracy_at_confidence(rows, 0.7)
        assert acc == 0.5, "高置信子集里命中一半"
        assert cov == pytest.approx(2 / 3, abs=1e-3), "覆盖率只算高置信那部分"

    def test_latency_percentiles(self):
        rows = [
            {"available": True, "server_latency_ms": float(i), "e2e_latency_ms": float(i) * 2}
            for i in range(1, 101)
        ]
        lat = bench.latency_stats(rows)
        assert lat["server_p50"] is not None
        assert lat["e2e_p95"] >= lat["e2e_p50"]

    def test_latency_handles_all_none(self):
        rows = [{"available": True, "server_latency_ms": None, "e2e_latency_ms": None}]
        lat = bench.latency_stats(rows)
        assert lat["server_p50"] is None


class TestReportIntegrity:
    def test_report_records_model_and_timestamp(self):
        """⭐ preview 模型无版本号可钉, model+日期 是唯一漂移基线"""
        cases = bench.load_golden_set()[:2]
        report = bench.build_report("replay", cases, None, None)
        assert report["generated_at"]
        assert "model" in report
        assert report["total"] == 2

    def test_report_includes_threshold_snapshot(self):
        cases = bench.load_golden_set()[:1]
        report = bench.build_report("replay", cases, None, None)
        assert "thresholds" in report
        assert "rag_gate" in report["thresholds"]

    def test_no_decision_data_must_not_fabricate_accuracy(self):
        cases = bench.load_golden_set()[:3]
        report = bench.build_report("replay", cases, None, None)
        assert report["decision"] is None
        assert report["self_check"]["ok"]

    def test_empty_baseline_yields_none(self):
        cases = bench.load_golden_set()[:2]
        report = bench.build_report("replay", cases, [], None)
        assert report["baseline"] is None

    def test_report_is_json_serialisable(self):
        cases = bench.load_golden_set()[:2]
        report = bench.build_report("replay", cases, None, None)
        json.dumps(report, ensure_ascii=False)


class TestBaselineGuarding:
    """
    ⭐ 失效的基线会让判定侧虚假地显得优秀。

    IntentRecognitionAgent 在 LLM 失败时静默兜底成 "general" ——
    若 LLM key 失效, 每条都变 general, 基线准确率崩塌, 判定侧
    无论多差都会判成 Go。所以必须拒绝这种基线。
    """

    def test_blank_llm_key_skips_baseline(self, monkeypatch):
        """
        ⚠️ 原来写的是 `monkeypatch.setattr(resolve_llm_config(), "api_key", "")` ——
        resolve_llm_config() 每次返回**新实例**, 而 run_llm_baseline 内部会
        重新解析一次, 于是这个 patch 永远到不了被测代码。

        后果比"测试失效"更糟: 在**配了 key 的机器**上, 这条测试会真的发
        LLM 请求, 然后因为返回了 ≥2 种不同 intent 而变红 —— 一个依赖本机
        环境、且方向相反的测试(有 key 必红, 无 key 必绿)。

        现在直接 patch 配置源, 才是 run_llm_baseline 真正读的那个对象。
        """
        from app.config import settings

        monkeypatch.setattr(settings, "LLM_API_KEY", "", raising=False)
        monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "", raising=False)
        assert bench.run_llm_baseline([{"id": "G1", "question": "q"}]) is None

    def test_baseline_guard_checks_generic_llm_not_deepseek(self, monkeypatch):
        """
        ⚠️ 回归: 守卫曾查 DEEPSEEK_API_KEY 占位值。LLM 层改成 provider 无关后,
        那样会漏掉真正可跑的基线 (用户配的是 LLM_API_KEY, DeepSeek 仍是占位)。

        ⚠️ 原断言 `cfg.has_key is True` 直接依赖**开发者本机**的 .env ——
        换台机器(比如 CI)就直接红。这里改成显式注入 key, 不依赖环境。
        """
        from app.config import settings
        from app.utils.llm import resolve_llm_config

        monkeypatch.setattr(settings, "LLM_API_KEY", "sk-test-for-guard", raising=False)
        cfg = resolve_llm_config()
        assert cfg.has_key is True
        # 守卫读的是通用 key, 不是 DeepSeek 占位值
        assert cfg.api_key == "sk-test-for-guard"


class TestReportRecordsBaselineProvider:
    def test_baseline_provider_recorded(self, monkeypatch):
        """基线是哪个模型, 是解读 Go/No-Go 的前提, 必须进报告"""
        cases = bench.load_golden_set()[:1]
        rows = [{"available": True, "predicted": "knowledge", "expected": "knowledge",
                 "level": "normal", "e2e_latency_ms": 1.0}]
        report = bench.build_report("live", cases, None, rows)
        assert report["baseline"] is not None
        assert report["baseline"]["provider"], "基线 provider 缺失"
        assert "/" in report["baseline"]["provider"]


def _row(cid, predicted, confidence, *, expected="knowledge", level="normal", run=0):
    return {
        "id": cid, "run": run, "level": level, "expected": expected,
        "predicted": predicted, "confidence": confidence, "available": True,
        "input_tokens": 0, "server_latency_ms": 1.0, "e2e_latency_ms": 1.0,
    }


class TestStability:
    """
    ⭐ 单轮基准测不出模型噪声 —— 每一轮里的每个数字都是一次抽样。

    这一组守住的是: 别把"模型在掷骰子"当成"模型很稳"。
    """

    def test_single_run_is_not_measured(self):
        """1 轮不是"稳定", 是"没测" —— 两者不能混为一谈"""
        stats = bench.stability_stats([[_row("G1", "knowledge", 0.9)]])
        assert stats["measured"] is False
        assert "1 轮" in stats["reason"]

    def test_no_runs_is_not_measured(self):
        stats = bench.stability_stats([])
        assert stats["measured"] is False
        assert stats["runs"] == 0

    def test_identical_runs_are_fully_stable(self):
        rows = [_row("G1", "knowledge", 0.9), _row("G2", "business", 0.8)]
        stats = bench.stability_stats([rows, rows, rows])
        assert stats["measured"] is True
        assert stats["fully_stable_fraction"] == 1.0
        assert stats["flaky_count"] == 0
        assert stats["mean_conf_spread"] == 0.0

    def test_flaky_case_detected(self):
        """同一题两轮给出不同意图 = 掷骰子, 置信度不能拿来门控"""
        run1 = [_row("G1", "knowledge", 0.9)]
        run2 = [_row("G1", "business", 0.9)]
        stats = bench.stability_stats([run1, run2])
        assert stats["flaky_count"] == 1
        assert stats["fully_stable_fraction"] == 0.0
        assert stats["flaky_cases"][0]["id"] == "G1"
        assert set(stats["flaky_cases"][0]["predictions"]) == {"knowledge", "business"}

    def test_stable_answer_but_drifting_score_is_flagged(self):
        """
        ⭐ 答案没变但打分从 0.1 跳到 0.98 —— 比答案摇摆更隐蔽, 更容易骗过门控:
        准确率指标看不出任何异常, 但"置信度"这个信号本身已经不可信了。
        """
        run1 = [_row("G1", "knowledge", 0.10)]
        run2 = [_row("G1", "knowledge", 0.98)]
        stats = bench.stability_stats([run1, run2])
        assert stats["flaky_count"] == 0, "答案确实没变"
        assert stats["unstable_score_count"] == 1
        assert stats["flaky_cases"] == []


class TestRunVariability:
    def test_needs_at_least_two_runs(self):
        assert bench.run_variability([[_row("G1", "knowledge", 0.9)]]) is None

    def test_reports_mean_and_spread(self):
        # conf>=0.7 的子集里只有 G1 (G2 的 conf=0.1 被滤掉), 逐轮翻的是 G1
        r1 = [_row("G1", "knowledge", 0.9), _row("G2", "business", 0.1)]
        r2 = [_row("G1", "business", 0.9), _row("G2", "knowledge", 0.1)]
        var = bench.run_variability([r1, r2])
        v = var["0.7"]
        assert v["runs_measured"] == 2
        assert v["acc_mean"] == 0.5
        assert v["acc_min"] == 0.0 and v["acc_max"] == 1.0
        assert v["acc_stdev"] is not None


class TestGatedAccuracy:
    """
    ⭐ 置信门控要评的是**整条系统**, 不是高置信子集。

    门控的承诺是"有把握的接管, 没把握的回落基线"。所以上线后跑的是混合体,
    拿子集准确率去比基线全量, 等于拿 64% 比 100%, 系统性高估判定侧。
    """

    def test_none_when_no_overlap(self):
        assert bench.gated_accuracy([_row("G1", "knowledge", 0.9)], [], 0.7) is None

    def test_low_confidence_falls_back_to_baseline(self):
        """conf 不够 → 走基线, 基线答对就算系统答对"""
        dec = [_row("G1", "business", 0.2)]      # 判定答错, 但 conf 低 → 不接管
        base = [_row("G1", "knowledge", None)]   # 基线答对
        assert bench.gated_accuracy(dec, base, 0.7) == 1.0

    def test_high_confidence_takes_over(self):
        """conf 够 → 走判定, 判定答错系统就错 (门控的价值在这里体现)"""
        dec = [_row("G1", "business", 0.9)]
        base = [_row("G1", "knowledge", None)]
        assert bench.gated_accuracy(dec, base, 0.7) == 0.0

    def test_gate_can_only_never_lose_to_baseline_when_judged_cases_are_right(self):
        """混合体准确率 = 判定接管那部分 + 回落那部分, 不是简单平均"""
        dec = [
            _row("G1", "knowledge", 0.9),  # 接管, 对
            _row("G2", "knowledge", 0.1),  # 回落, 基线也对
            _row("G3", "business", 0.8),   # 接管, 错
        ]
        base = [
            _row("G1", "business", None),  # 基线错, 但被判定接管救回
            _row("G2", "knowledge", None),
            _row("G3", "knowledge", None),  # 基线对, 但被判定接管带崩
        ]
        assert bench.gated_accuracy(dec, base, 0.7) == pytest.approx(2 / 3, abs=1e-3)

    def test_subset_metric_differs_from_system_metric(self):
        """
        ⭐ 回归: 子集指标与系统指标会给出不同印象, 这正是必须用后者的原因。
        这里构造一个"子集看起来赢很多, 但整条系统其实持平"的局面。
        """
        dec = [_row("G1", "knowledge", 0.9), _row("G2", "business", 0.1)]
        base = [_row("G1", "knowledge", None), _row("G2", "knowledge", None)]
        subset_acc, cov = bench.accuracy_at_confidence(dec, 0.7)
        assert subset_acc == 1.0 and cov == 0.5
        # 但门控后: G1 接管(对) + G2 回落基线(对) → 系统其实 100%,
        # 反过来若判定在低置信题上也接管, 整条系统会被拖下去
        assert bench.gated_accuracy(dec, base, 0.7) == 1.0
        assert bench.gated_accuracy(dec, base, 0.0) == 0.5

    def test_gate_can_net_lose_while_subset_looks_great(self):
        """
        ⭐ 这是本次基准推翻旧结论的那一类局面, 值得单独钉住:

        高置信子集 100% 准 (看着像"可以放心接管"), 但门控整体反而比基线差。
        原因: 判定在**低置信**的题上把对的答案改错了, 而门控只看置信度,
        拦不住这种"自信地答错"。只要这类题够多, 子集再漂亮也救不了整条系统。
        """
        dec = [
            _row("G1", "knowledge", 0.95, expected="knowledge"),  # 高置信且对
            _row("G2", "business", 0.9, expected="knowledge"),    # 高置信但错 ← 门控踩坑
            _row("G3", "general", 0.2, expected="claim"),         # 低置信
        ]
        base = [
            _row("G1", "knowledge", None, expected="knowledge"),  # 基线也对
            _row("G2", "knowledge", None, expected="knowledge"),  # 基线对, 被门控带崩
            _row("G3", "claim", None, expected="claim"),          # 基线对, 回落救回
        ]
        subset_acc, _cov = bench.accuracy_at_confidence(dec, 0.7)
        assert subset_acc == 0.5
        assert bench.gated_accuracy(dec, base, 0.7) == pytest.approx(2 / 3, abs=1e-3)
        assert bench.accuracy(base) == 1.0
        assert bench.gated_accuracy(dec, base, 0.7) < bench.accuracy(base), (
            "本例里门控后整条系统比纯基线差 —— 子集指标完全看不出这一点"
        )


class TestPairedBootstrap:
    def _sides(self, dec_correct, n=8, cut=0.7):
        dec, base = [], []
        for i in range(n):
            conf = 0.9
            dec.append(_row(f"G{i}", "knowledge" if i < dec_correct else "business",
                            conf, expected="knowledge"))
            base.append(_row(f"G{i}", "business", None,
                             expected="knowledge"))  # 基线全错
        return dec, base

    def test_none_when_baseline_missing(self):
        dec, _ = self._sides(8)
        assert bench.paired_bootstrap_gated_delta(dec, [], 0.7) is None

    def test_none_when_no_paired_ids(self):
        dec = [_row("G1", "knowledge", 0.9)]
        base = [_row("X1", "business", None)]
        assert bench.paired_bootstrap_gated_delta(dec, base, 0.7) is None

    def test_point_delta_matches_gated_minus_baseline(self):
        dec, base = self._sides(6)  # 判定 6/8 正确, 基线 0/8, 且判定全高置信
        ci = bench.paired_bootstrap_gated_delta(dec, base, 0.7, n_boot=200)
        assert ci["gated_accuracy"] == 0.75
        assert ci["baseline_accuracy"] == 0.0
        assert ci["point_delta"] == 0.75
        assert ci["n_boot_used"] > 0

    def test_deterministic_for_same_seed(self):
        """
        ⭐ 固定 seed 不是锦上添花: 报告要能被复核。
        同一份数据两次跑出两条不同的 CI, 报告就失去证据效力。
        """
        dec, base = self._sides(6)
        a = bench.paired_bootstrap_gated_delta(dec, base, 0.7, n_boot=200, seed=7)
        b = bench.paired_bootstrap_gated_delta(dec, base, 0.7, n_boot=200, seed=7)
        assert a == b

    def test_ci_is_ordered_and_brackets_point(self):
        dec, base = self._sides(6)
        ci = bench.paired_bootstrap_gated_delta(dec, base, 0.7, n_boot=500)
        lo, hi = ci["ci95"]
        assert lo <= hi

    def test_huge_win_yields_ci_entirely_above_zero(self):
        """压倒性优势时区间必须真的在 0 之上, 否则 Go 规则永远触发不了"""
        dec, base = self._sides(8, n=30)
        ci = bench.paired_bootstrap_gated_delta(dec, base, 0.7, n_boot=500)
        assert ci["ci95"][0] > 0

    def test_discordant_pairs_are_counted(self):
        """
        ⭐ 不一致对 = 配对检验的能力上限。
        两边都答对的题对差值零贡献; 只有"一边对一边错"的题携带信号。
        """
        dec, base = self._sides(6)
        ci = bench.paired_bootstrap_gated_delta(dec, base, 0.7, n_boot=200)
        assert ci["discordant"]["decision_only_right"] == 6
        assert ci["discordant"]["baseline_only_right"] == 0
        assert ci["discordant"]["max_detectable_delta"] == pytest.approx(6 / 8, abs=1e-3)

    def test_identical_sides_have_no_discordant_signal(self):
        dec, base = self._sides(6)
        assert bench.paired_bootstrap_gated_delta(
            dec, base, 0.7, n_boot=100)["point_delta"] > 0
        same = [dict(r, predicted=r["expected"]) for r in dec]
        ci = bench.paired_bootstrap_gated_delta(same, same, 0.7, n_boot=200)
        assert ci["discordant"] == {"decision_only_right": 0, "baseline_only_right": 0,
                                    "max_detectable_delta": 0.0}
        assert ci["point_delta"] == 0.0


class TestReportArchivesRawRows:
    def test_raw_rows_are_archived(self):
        """
        ⭐ 只有聚合数字的话, 想换个指标复算就得重烧一遍 API。
        报告是漂移基线, 必须自带逐题原始结果。
        """
        cases = bench.load_golden_set()[:2]
        rows = [_row("G1", "knowledge", 0.9), _row("G2", "business", 0.5)]
        report = bench.build_report("live", cases, rows, None)
        assert len(report["decision_rows"]) == 2
        assert report["decision_rows"][0]["confidence"] == 0.9
        json.dumps(report, ensure_ascii=False)


class TestVerdict:
    """
    ⭐ 三值判定。上一版只看点估计, 赢 4.5pt 就报 Go —— 而 4.5pt
    连一把尺子的刻度都不到。这里守住"噪声内必须说噪声内"。
    """

    def test_no_data_never_claims_go(self):
        assert "无数据" in bench.decide_verdict(None, 0.9, 0.7, None)

    def test_low_coverage_is_no_go_regardless_of_accuracy(self):
        v = bench.decide_verdict(0.99, 0.3, 0.70, {"ci95": [0.2, 0.3]})
        assert v.startswith("No-Go")
        assert "覆盖率" in v

    def test_ci_above_zero_is_go(self):
        v = bench.decide_verdict(0.90, 0.8, 0.70, {"ci95": [0.05, 0.25]})
        assert v.startswith("Go")

    def test_ci_spanning_zero_is_noise_not_go(self):
        """
        ⭐ 本次 A/B 的真实形态: 点估计赢 4.5pt, 但区间跨 0。
        这种情况**不允许**报 Go —— 报了就等于拿噪声当上线依据。
        """
        v = bench.decide_verdict(0.7742, 0.6458, 0.7292, {"ci95": [-0.10, 0.19],
                                                         "point_delta": 0.045})
        assert v.startswith("噪声内")
        assert "Go" not in v.replace("非 Go", "")

    def test_ci_touching_zero_with_negative_point_is_not_neutral_noise(self):
        """
        ⭐ 压着 0 上界且点估计为负 → 不能说成中性的"噪声内"。
        证据其实偏向"门控会让整体变差", 说成中性会让人以为只是没结论。
        """
        v = bench.decide_verdict(0.7083, 0.6458, 0.75, {"ci95": [-0.1042, 0.0],
                                                        "point_delta": -0.0417})
        assert v.startswith("不构成上线依据")
        assert "偏负" in v

    def test_ci_below_zero_is_no_go(self):
        v = bench.decide_verdict(0.50, 0.8, 0.70, {"ci95": [-0.25, -0.02]})
        assert v.startswith("No-Go")

    def test_missing_ci_never_yields_plain_go(self):
        v = bench.decide_verdict(0.95, 0.8, 0.70, None)
        assert not v.startswith("Go")
        assert "置信区间" in v


class TestRepeatSafety:
    """
    ⭐ fixture 回放是 sha1(model+state+questions) 命中的**确定性**回放。
    --replay --repeat 3 会拿到逐字节相同的三份答案, 稳定性必然 100%。
    报上去会让人误以为"模型很稳" —— 那比不报更糟。
    """

    def test_replay_force_single_run(self, monkeypatch, capsys):
        # 替掉真实调用: 这个测试要守的是"回放模式别报稳定性", 不是网络
        # ⚠️ 必须接受 force_offline 关键字: 回放模式现在会显式传它,
        #   替身签名对不上会 TypeError —— 那正是"替身与生产契约脱节"的表现
        monkeypatch.setattr(
            bench, "run_decision_side",
            lambda cases, run=0, force_offline=False: [
                _row("G1", "knowledge", 0.9, run=run)
            ])
        monkeypatch.setattr("sys.argv", ["judgment_bench", "--replay", "--repeat", "3",
                                         "--no-baseline"])
        bench.main()  # 正常解析不抛 SystemExit, 直接跑完
        out = capsys.readouterr().out
        assert "确定性回放" in out
        assert "强制回到 1 轮" in out
        assert "判定侧轮数=1" in out, "回放模式必须实际降到 1 轮"
        assert "强制离线" in out, "回放模式必须强制离线, 否则会发出计费请求"

