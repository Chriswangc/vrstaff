"""
================================================================
测试: 任务形态的 L2(计划相似度) / L3(任务完成度)
================================================================
P1-2。计划 §2.7 要求把 L2/L3 从"文本/答案"维度改到"任务"维度:

    L2 参考层 → **计划相似度**(步骤集合与黄金计划的重合度)
    L3 RAGAS 层 → **任务完成度**(目标状态是否达成)

⭐ 关键设计: **不替换** L2/L3 原有的文本指标, 而是**新增**任务形态的指标。
   原因同 P0-B: 那 48 条 Q&A 黄金集是 it_support 的回归基线(Q12 已定),
   删掉意图准确率/实体F1/关键词覆盖等于把基线扔掉。两种形态断言的对象
   不同(答案文本 vs 任务账本), 都要留。

⭐⭐ 为什么 L2 用**集合相似度**而不是序列相似度(LCS)?
   计划步骤的**顺序**不该影响得分: 员工可能先建单再查预算, 也可能反过来,
   两者做的都是同一件事。顺序敏感会把"换了个顺序的好计划"判成坏计划,
   从而逼着实现去迎合黄金集里那一种顺序 —— 那是过拟合, 不是评估。

本文件守的不变量:
  T1  完全一致 → 1.0; 完全不交集 → 0.0
  T2  顺序无关(同一组步骤换序, 得分不变)
  T3  精确率与召回率都要算 —— 只看召回会让"什么都做一遍"的计划得满分
  T4  多出来的步骤要扣分(精确率), 不能只奖励命中
  T5  空黄金计划 → 满分(没有可比的计划, 不该判错)
  T6  L3 任务完成度按**验收标准**逐条判定, 且必须全过才算完成
  T7  L3 区分"达成/未达成/无法判定", 三者不可混为一谈
================================================================
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))


# ============================================================
# T1 / T2 / T3 / T4 / T5 —— 计划相似度
# ============================================================

class TestPlanSimilarity:
    def test_identical_plans_score_one(self):
        """T1"""
        from app.evaluation.task_metrics import plan_similarity

        plan = ["查制度", "建报销单", "通知财务"]
        assert plan_similarity(plan, list(plan)) == 1.0

    def test_disjoint_plans_score_zero(self):
        """T1"""
        from app.evaluation.task_metrics import plan_similarity

        assert plan_similarity(["a", "b"], ["x", "y"]) == 0.0

    def test_order_does_not_matter(self):
        """T2: 换序不扣分 —— 顺序敏感会逼实现去迎合黄金集的那一种顺序。"""
        from app.evaluation.task_metrics import plan_similarity

        a = ["查制度", "建报销单", "通知财务"]
        b = ["通知财务", "查制度", "建报销单"]
        assert plan_similarity(a, b) == plan_similarity(a, list(reversed(a)))

    def test_duplicate_steps_are_deduped(self):
        """重复的同一步不该被算成"多做了几件事"。"""
        from app.evaluation.task_metrics import plan_similarity

        assert plan_similarity(["查制度", "查制度"], ["查制度"]) == 1.0

    def test_extra_steps_are_penalised(self):
        """T4: 多做不加分。只看召回的话"什么都做一遍"就是满分计划。"""
        from app.evaluation.task_metrics import plan_similarity

        score = plan_similarity(["a", "b", "c", "d"], ["a", "b"])
        assert 0.0 < score < 1.0, score
        assert score < 1.0

    def test_recall_is_accounted_for(self):
        """T3: 只命中一半不能算高分。"""
        from app.evaluation.task_metrics import plan_similarity

        score = plan_similarity(["a"], ["a", "b", "c", "d"])
        assert score < 0.5, score

    def test_empty_golden_plan_is_perfect(self):
        """T5: 没有可比的计划, 不该判成"做错了"。"""
        from app.evaluation.task_metrics import plan_similarity

        assert plan_similarity(["a", "b"], []) == 1.0

    def test_both_empty_is_perfect(self):
        from app.evaluation.task_metrics import plan_similarity

        assert plan_similarity([], []) == 1.0

    def test_whitespace_and_case_are_normalised(self):
        """人写的步骤与机器生成的大小写/空格常不一致, 不该因此失分。"""
        from app.evaluation.task_metrics import plan_similarity

        assert plan_similarity([" 查制度 "], ["查制度"]) == 1.0


# ============================================================
# T6 / T7 —— 任务完成度
# ============================================================

class TestTaskCompletion:
    def test_all_criteria_met_is_complete(self):
        """T6"""
        from app.evaluation.task_metrics import task_completion

        r = task_completion(
            criteria=["工单已建", "财务已通知"],
            observed={"工单已建": True, "财务已通知": True},
        )
        assert r["completed"] is True
        assert r["score"] == 1.0

    def test_any_criterion_unmet_means_incomplete(self):
        from app.evaluation.task_metrics import task_completion

        r = task_completion(
            criteria=["工单已建", "财务已通知"],
            observed={"工单已建": True, "财务已通知": False},
        )
        assert r["completed"] is False
        assert r["unmet"] == ["财务已通知"]

    def test_missing_criterion_is_unverifiable_not_false(self):
        """T7: "没观测到"与"观测到不满足"是两回事, 混起来会误导排查。"""
        from app.evaluation.task_metrics import task_completion

        r = task_completion(
            criteria=["工单已建", "财务已通知"],
            observed={"工单已建": True},  # 第二条根本没观测
        )
        assert r["completed"] is False
        assert r["unmet"] == [], "没观测到的项不该混进 unmet(那是'确认不满足')"
        assert "财务已通知" in r["unverifiable"], "没观测到的必须单列, 不能并入 unmet"

    def test_score_reflects_only_verified_criteria(self):
        """不可判定的**不**算失败 —— 否则一半没观测的计划会显得很差。"""
        from app.evaluation.task_metrics import task_completion

        r = task_completion(
            criteria=["a", "b", "c", "d"],
            observed={"a": True, "b": True},  # c/d 未观测
        )
        assert r["score"] == 1.0, r
        assert r["completed"] is False, "有未观测项就不能宣称完成"

    def test_no_criteria_is_complete(self):
        from app.evaluation.task_metrics import task_completion

        r = task_completion(criteria=[], observed={})
        assert r["completed"] is True

    def test_unverifiable_does_not_hide_an_unmet(self):
        """有真失败项时, 分数不能因为"不可判定"而被稀释成高分。"""
        from app.evaluation.task_metrics import task_completion

        r = task_completion(
            criteria=["a", "b", "c"],
            observed={"a": True, "b": False},  # c 未观测, b 真失败
        )
        assert r["completed"] is False
        assert "b" in r["unmet"]
        assert r["score"] < 1.0


# ============================================================
# 与旧指标的共存
# ============================================================

class TestCoexistsWithTextMetrics:
    def test_l2_text_metrics_still_work_for_qa_cases(self):
        """⭐ 48 条 Q&A 回归基线依赖原有文本指标, 一个都不能坏。"""
        from app.evaluation.reference import evaluate_l2

        r = evaluate_l2(
            predicted_intent="knowledge",
            expected_intent="knowledge",
            predicted_entities=["支付网关"],
            expected_entities=["支付网关"],
            answer="支付网关的核心功能包括...",
            must_include=["支付网关", "功能"],
        )
        assert r["checks"]["intent"]["passed"] is True
        assert r["checks"]["keyword_coverage"]["score"] == 1.0

    def test_task_suite_reports_plan_similarity_separately(self):
        """任务用例走计划相似度, 且**不**混入文本指标 —— 两套口径不能混。"""
        from app.evaluation.runner import run_task_guard_suite

        report = run_task_guard_suite()
        assert report["passed"]
        for r in report["results"]:
            assert "plan_similarity" in r, "任务用例结果里没有计划相似度"
            assert "checks" in r
