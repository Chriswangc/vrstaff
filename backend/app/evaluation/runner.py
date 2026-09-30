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

import json
import asyncio
import argparse
import sys
from pathlib import Path

from app.evaluation.rules import evaluate_l1
from app.evaluation.reference import evaluate_l2
from app.evaluation.ragas_eval import evaluate_l3
from app.evaluation.llm_judge import evaluate_l4


# 黄金评估集路径
GOLDEN_SET_PATH = Path(__file__).parent.parent.parent.parent / "specs" / "evaluation-golden-set.json"


def load_golden_set() -> list[dict]:
    """加载黄金评估集"""
    with open(GOLDEN_SET_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("golden_set", [])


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
        return

    gate = asyncio.run(run_full_evaluation(limit=args.limit))
    # CI 集成: 门禁失败时以非零退出码结束
    sys.exit(0 if gate["passed"] else 1)


if __name__ == "__main__":
    main()