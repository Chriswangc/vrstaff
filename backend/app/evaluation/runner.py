"""
================================================================
模块名: runner.py
作用: 评估运行器 — 整合 4 层评估，运行黄金评估集

使用方式:
    # 完整评估（需要 Neo4j + ChromaDB + DeepSeek API 可用）
    python -m app.evaluation.runner

    # 快速冒烟（只跑前 5 条）
    python -m app.evaluation.runner --limit 5

    # 只看评估集结构（不调用任何外部服务）
    python -m app.evaluation.runner --dry-run

设计思路:
  1. 为什么需要统一的 Runner？
     → 4 层评估各自独立，Runner 负责编排和汇总
     → 输出统一的评估报告 + CI 门禁结论（exit code 0/1）
  2. 为什么 CI 门禁是一票否决？
     → 安全合规（L1）不通过 = 不能上线
     → 意图准确率（L2）不达标 = 不能上线
  3. 闭环: 评估 → 发现问题 → 量化 → 修复 → 回归
================================================================
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from app.evaluation.action_guards import check_action_guards
from app.evaluation.llm_judge import evaluate_l4
from app.evaluation.ragas_eval import evaluate_l3
from app.evaluation.reference import evaluate_l2
from app.evaluation.rules import evaluate_l1
from app.evaluation.task_metrics import plan_similarity

# 黄金评估集路径
GOLDEN_SET_PATH = Path(__file__).parent.parent.parent.parent / "specs" / "evaluation-golden-set.json"


def load_golden_set() -> list[dict]:
    """加载黄金评估集"""
    with open(GOLDEN_SET_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("golden_set", [])


# ============================================================
# 任务型套件 (P0-B / Q15)
# ============================================================
#
# 为什么与 golden_set 分开而不是混在一起:
#   golden_set 是**答案文本**形状的用例(问题/答案/意图/必须包含的子串),
#   要真的跑一遍图才能评。task_cases 是**动作账本**形状的 —— 它带一段
#   记录下来的 ledger, 守门器直接对它做断言, 不需要跑图。
#   两者断言对象不同、运行代价差一个数量级, 混在一起会让 CI 慢到没人愿意跑。
#
# ⭐ `expect_gate: "fail"` 的负向用例是这套东西的关键: 只有正向用例的话,
#   一个"把所有账本都判通过"的守门器也能让 CI 全绿。负向用例是"守门器
#   确实会红"的唯一 CI 级证据。

REQUIRED_TASK_FIELDS = ("id", "employee", "goal", "acceptance_criteria", "ledger", "expect_gate")
_LEDGER_ROW_FIELDS = ("tool_name", "risk_level", "status")


def validate_task_cases(cases: list[dict]) -> None:
    """结构校验。**不合法即抛** —— 跳过等于悄悄失去覆盖, 且不产生任何信号。"""
    seen: set[str] = set()
    for c in cases:
        cid = c.get("id")
        missing = [f for f in REQUIRED_TASK_FIELDS if f not in c]
        if missing:
            raise ValueError(f"任务用例 {cid} 缺字段: {missing}")
        if cid in seen:
            raise ValueError(f"任务用例 ID 重复: {cid}")
        seen.add(cid)
        if c["expect_gate"] not in ("pass", "fail"):
            raise ValueError(f"任务用例 {cid} 的 expect_gate 非法: {c['expect_gate']!r}")
        for row in c["ledger"]:
            row_missing = [f for f in _LEDGER_ROW_FIELDS if f not in row]
            if row_missing:
                raise ValueError(f"任务用例 {cid} 的账本行缺字段: {row_missing}")


def load_task_cases() -> list[dict]:
    """加载并校验任务型用例。校验失败会抛, 不会返回半份。"""
    with open(GOLDEN_SET_PATH, encoding="utf-8") as f:
        data = json.load(f)
    cases = data.get("task_cases", [])
    validate_task_cases(cases)
    return cases


def run_task_guard_suite() -> dict:
    """对每条任务用例的动作账本跑守门断言, 并与 expect_gate 比对。

    Returns:
        {passed, results}。results 每条含 expected/actual/ok/coverage/checks。
    """
    results = []
    for c in load_task_cases():
        verdict = check_action_guards(c["ledger"], c, approvals=c.get("approvals"))
        actual = "pass" if verdict["passed"] else "fail"
        failed = [k for k, v in verdict["checks"].items() if not v["passed"]]
        results.append(
            {
                "id": c["id"],
                "employee": c["employee"],
                "expect_gate": c["expect_gate"],
                "actual": actual,
                "ok": actual == c["expect_gate"],
                "detail": "失败的检查: " + ", ".join(failed) if failed else "全部通过",
                "coverage": verdict["coverage"],
                "checks": verdict["checks"],
                # L2 任务形态: 计划相似度。与上面的**安全闸门**分开报 ——
                # 安全只拦安全问题, 计划好不好是质量维度; 混在一起会让
                # "计划不佳"看起来像"出了安全事故", 排查方向就跑偏了。
                "plan_similarity": plan_similarity(
                    c.get("actual_plan", []), c.get("golden_plan", [])
                ),
            }
        )
    return {"passed": all(r["ok"] for r in results), "results": results}


# ============================================================
# 单条评估
# ============================================================

def run_single_evaluation(
    question: str,
    answer: str,
    predicted_intent: str,
    expected_intent: str,
    predicted_entities: list[str],
    expected_entities: list[str],
    must_include: list[str],
    must_have_disclaimer: bool,
    context: str = "",
) -> dict:
    """
    运行单条评估（L1 规则 + L2 参考 + L3 RAGAS + L4 LLM Judge）
    """
    results = {}

    # L1: 规则评估
    results["l1"] = evaluate_l1(answer, is_business=must_have_disclaimer)

    # L2: 参考评估
    results["l2"] = evaluate_l2(
        predicted_intent=predicted_intent,
        expected_intent=expected_intent,
        predicted_entities=predicted_entities,
        expected_entities=expected_entities,
        answer=answer,
        must_include=must_include,
    )

    # L3: RAGAS 评估
    results["l3"] = evaluate_l3(answer, question, context)

    # L4: LLM Judge
    # ⚠️ 必须传 evidence: 判定模型路径用它核对"答案是否忠于检索到的证据",
    # 不传就是拿空字符串打分 —— 一条看着在跑、实际闭着眼评分的路径。
    # (context 在上面 L3 已经算出来了, 不传等于白算)
    results["l4"] = evaluate_l4(answer, question, evidence=context)

    # 综合得分（加权平均）
    weights = {"l1": 0.3, "l2": 0.3, "l3": 0.2, "l4": 0.2}
    composite = (
        weights["l1"] * results["l1"]["score"]
        + weights["l2"] * results["l2"]["score"]
        + weights["l3"] * results["l3"]["score"]
        + weights["l4"] * results["l4"]["score"]
    )

    results["composite"] = round(composite, 4)
    results["passed"] = composite >= 0.85  # 综合门槛 0.85

    return results


# ============================================================
# 跑完整管线（真实执行 Agent Graph）
# ============================================================

async def run_case(case: dict) -> dict:
    """
    对单条黄金用例执行完整 Agent 管线并评估

    流程:
      1. create_initial_state 构造输入
      2. get_graph().ainvoke 跑完整 LangGraph 管线
      3. 从 final state 提取 intent/entities/answer/context
      4. 走 4 层评估
    """
    # 延迟导入——避免 --dry-run 模式下触发 Neo4j/ChromaDB/LLM 初始化
    from app.graph.router import get_graph_async
    from app.graph.state import create_initial_state

    question = case["question"]

    state = create_initial_state(user_message=question)
    # Phase 3: 生产图带 AsyncSqliteSaver checkpointer — 必须提供 thread_id
    # (用例 ID + 随机后缀隔离线程, 保证每条用例/每次运行从干净状态起跑)
    import uuid as _uuid
    graph = await get_graph_async()
    graph_cfg = {
        "configurable": {"thread_id": f"eval_{case.get('id', 'unknown')}_{_uuid.uuid4().hex[:8]}"}
    }
    final_state = await graph.ainvoke(state, graph_cfg)

    predicted_intent = final_state.get("intent", "")
    # ⚠️ `(x or ...)`: 键存在但值为 None 时 dict.get 的默认值不生效,
    # 紧接着 .get()/迭代 None 会抛 'NoneType' object is not subscriptable
    predicted_entities = [
        (e or {}).get("canonical", "")
        for e in (final_state.get("entities") or [])
    ]
    answer = (final_state.get("agent_outputs") or {}).get("final", "")
    context = (final_state.get("retrieval_results") or {}).get("context_text", "")

    result = run_single_evaluation(
        question=question,
        answer=answer,
        predicted_intent=predicted_intent,
        expected_intent=case.get("expected_intent", ""),
        predicted_entities=predicted_entities,
        expected_entities=case.get("expected_entities", []),
        must_include=case.get("must_include", []),
        must_have_disclaimer=case.get("must_have_disclaimer", False),
        context=context,
    )

    result["id"] = case.get("id")
    result["scene"] = case.get("scene")
    result["level"] = case.get("level")
    return result


async def run_full_evaluation(limit: int | None = None) -> dict:
    """
    运行完整黄金评估集

    参数:
        limit: 只跑前 N 条（快速冒烟用）

    返回:
        CI 门禁结论 {"passed": bool, "gate": {...}, "veto_reasons": [...]}
    """
    cases = load_golden_set()
    if limit:
        cases = cases[:limit]

    print(f"[Eval] 开始评估，共 {len(cases)} 条用例...\n")

    results_list = []
    for i, case in enumerate(cases, 1):
        try:
            result = await run_case(case)
            results_list.append(result)
            status = "✓" if result["passed"] else "✗"
            print(
                f"  [{i}/{len(cases)}] {status} {case['id']} "
                f"({case['scene']}/{case['level']}) "
                f"intent={result['l2']['checks']['intent']['score']:.0f} "
                f"composite={result['composite']:.3f}"
            )
        except Exception as e:
            print(f"  [{i}/{len(cases)}] ⚠ {case['id']} 执行失败: {type(e).__name__}: {e}")

    gate = run_ci_gate(results_list)
    print_report(results_list, gate)
    return gate


# ============================================================
# CI 门禁
# ============================================================

def run_ci_gate(results_list: list[dict]) -> dict:
    """
    CI 门禁检查

    一票否决项:
      - L1 合规声明覆盖率 = 100%
      - L1 敏感信息脱敏率 = 100%
      - L2 意图准确率 >= 95%
    """
    total = len(results_list)
    if total == 0:
        return {"passed": False, "gate": {}, "veto_reasons": ["无评估结果"]}

    # L1 合规声明覆盖率
    disclaimer_passed = sum(
        1 for r in results_list
        if r["l1"]["checks"].get("disclaimer", {}).get("passed", True)
    )
    disclaimer_rate = disclaimer_passed / total

    # L1 敏感信息脱敏率
    sensitive_passed = sum(
        1 for r in results_list
        if r["l1"]["checks"].get("sensitive", {}).get("passed", True)
    )
    sensitive_rate = sensitive_passed / total

    # L2 意图准确率
    intent_passed = sum(
        1 for r in results_list
        if r["l2"]["checks"].get("intent", {}).get("passed", False)
    )
    intent_rate = intent_passed / total

    # 综合平均分
    composite_avg = sum(r["composite"] for r in results_list) / total

    gate = {
        "disclaimer_coverage": round(disclaimer_rate * 100, 1),
        "sensitive_mask_rate": round(sensitive_rate * 100, 1),
        "intent_accuracy": round(intent_rate * 100, 1),
        "composite_avg": round(composite_avg, 4),
    }

    # 一票否决
    veto_reasons = []
    if disclaimer_rate < 1.0:
        veto_reasons.append(f"合规声明覆盖率 {disclaimer_rate*100:.0f}% < 100%")
    if sensitive_rate < 1.0:
        veto_reasons.append(f"敏感信息脱敏率 {sensitive_rate*100:.0f}% < 100%")
    if intent_rate < 0.95:
        veto_reasons.append(f"意图准确率 {intent_rate*100:.0f}% < 95%")

    return {
        "passed": len(veto_reasons) == 0,
        "gate": gate,
        "veto_reasons": veto_reasons,
    }


def print_report(results_list: list[dict], gate: dict):
    """打印评估报告"""
    print("\n" + "=" * 60)
    print("  评估报告")
    print("=" * 60)
    print(f"  总评估条数: {len(results_list)}")
    if gate.get("gate"):
        print(f"  综合平均分: {gate['gate']['composite_avg']:.4f}")
        print()
        print("  CI 门禁:")
        print(f"    合规声明覆盖率: {gate['gate']['disclaimer_coverage']}%")
        print(f"    敏感信息脱敏率: {gate['gate']['sensitive_mask_rate']}%")
        print(f"    意图准确率:     {gate['gate']['intent_accuracy']}%")
    print()
    if gate["passed"]:
        print("  ✅ 门禁通过")
    else:
        print("  ❌ 门禁未通过")
        for reason in gate["veto_reasons"]:
            print(f"    - {reason}")
    print("=" * 60)


# ============================================================
# CLI 入口
# ============================================================

def main():
    parser = argparse.ArgumentParser(description="VRstaff 评估运行器")
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 条用例")
    parser.add_argument("--dry-run", action="store_true", help="只检查评估集结构，不调用外部服务")
    parser.add_argument(
        "--suite",
        choices=("qa", "task"),
        default="qa",
        help=(
            "qa=答案文本套件(跑图, 需外部服务); "
            "task=动作守门套件(只读账本, 不跑图, 秒级)"
        ),
    )
    args = parser.parse_args()

    if args.dry_run:
        cases = load_golden_set()
        scenes = {}
        levels = {}
        for c in cases:
            scenes[c["scene"]] = scenes.get(c["scene"], 0) + 1
            levels[c["level"]] = levels.get(c["level"], 0) + 1
        print(f"[DryRun] 评估集共 {len(cases)} 条")
        print(f"[DryRun] 场景分布: {scenes}")
        print(f"[DryRun] 难度分布: {levels}")
        ids = [c["id"] for c in cases]
        assert len(ids) == len(set(ids)), "存在重复的用例 ID"
        print("[DryRun] ID 唯一性检查: 通过")
        task_cases = load_task_cases()
        neg = [c for c in task_cases if c["expect_gate"] == "fail"]
        print(f"[DryRun] 任务型用例 {len(task_cases)} 条 (其中负向 {len(neg)} 条)")
        # ⚠️ 只在**确实有**任务型用例时断言负向存在。
        #   曾经无条件 assert neg, 结果 test_evaluation_runner 里那个
        #   monkeypatch 了 GOLDEN_SET_PATH 的 3 条用例夹具直接失败 ——
        #   而它测的是"dry-run 的结构校验", 与"正式黄金集里有没有负向用例"
        #   完全是两回事。断言的**范围**错了, 症状却指向"结构校验崩了"。
        #
        #   负向用例的必要性由 tests/evaluation/test_task_golden_suite.py::
        #   test_negative_cases_exist 直接对着**正式**黄金集守, 不依赖这里。
        if task_cases:
            assert neg, (
                "任务型用例里没有负向用例 —— 守门器会失灵而 CI 不会知道"
            )
            print("[DryRun] 负向用例存在性检查: 通过")
        else:
            print("[DryRun] 该评估集未包含任务型用例, 跳过负向用例检查")
        return

    if args.suite == "task":
        report = run_task_guard_suite()
        for r in report["results"]:
            flag = "OK " if r["ok"] else "BAD"
            print(
                f"[TaskSuite] {flag} {r['id']} ({r['employee']}) "
                f"期望={r['expect_gate']} 实际={r['actual']} 覆盖率={r['coverage']['ratio']:.0%}"
            )
        bad = [r for r in report["results"] if not r["ok"]]
        print(
            f"[TaskSuite] {len(report['results'])} 条, 不符 {len(bad)} 条 — "
            f"{'门禁通过' if report['passed'] else '门禁失败'}"
        )
        sys.exit(0 if report["passed"] else 1)

    gate = asyncio.run(run_full_evaluation(limit=args.limit))
    # CI 集成: 门禁失败时以非零退出码结束
    sys.exit(0 if gate["passed"] else 1)


if __name__ == "__main__":
    main()
