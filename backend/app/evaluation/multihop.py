"""
================================================================
模块名: multihop.py
作用: 多跳编排验收套件 —— 方案 D7 的**第二轨**
级别: L0 工业基线（与 app/evaluation/runner.py 同级）
对应 SPEC: specs/agents-spec.md（多跳编排）
对应面试题: Q3 条件边 / Q4 Agentic RAG 与传统 RAG 差异

设计思路:
  1. ⭐ 为什么要有**第二轨**, 而不是把多跳用例塞进 48 条黄金集:
     两轨守的东西根本不同 ——
       · 48 条黄金集守的是**答案质量不回归**(L1 合规 / L2 意图 / L3 RAGAS /
         L4 LLM Judge), 它是"这次重构有没有把原来会的事弄坏"的证据。
       · 多跳套件守的是**编排不失控**: 跳数有没有超上限、同一���gent 有没有
         被重复承接、引用有没有指向不存在的证据、答案要素齐不齐。
     把两者混在一套里, 任一轨出问题都只看得到一个"综合分" ——
     排障时得先猜是哪一轨, 而猜错的代价很高(改 prompt 治不好跳数超限)。

  2. ⭐ 这一轨**不判"该不该跳"**, 只判"跳了之后有没有把事情做坏"。
     "该不该第二跳"取决于答案有没有落地, 而落地与否由 LLM 质量决定 ——
     拿一个不精确的指标去卡编排, 会让 CI 在模型波动时随机变红。
     所以这里判的是**确定性不变量**: 跳数上限、agent 不重复、引用自洽、
     答案要素齐全、合规声明在位。

  3. ⭐ check_multihop() 是**纯函数**: 输入 (用例, 最终 state, 答案),
     输出逐项检查结论。它不碰图、不碰 LLM ——
     所以它能被单测直接喂"坏 state"验证它真的抓得住 (负向对照)。
================================================================
"""

import json

from app.evaluation.paths import spec_file

MULTIHOP_SET_PATH = spec_file("evaluation-multihop-set.json")

#: 每条用例必填的字段
REQUIRED_FIELDS = ("id", "question")


# ============================================================
# 载入与结构校验
# ============================================================

def load_multihop_set() -> list[dict]:
    """加载多跳用例集"""
    with open(MULTIHOP_SET_PATH, encoding="utf-8") as f:
        data = json.load(f)
    return data.get("multihop_set", [])


def validate_multihop_cases(cases: list[dict]) -> None:
    """结构校验。**不合法即抛** —— 跳过等于悄悄失去覆盖, 且不产生任何信号。

    ⚠️ 校验"至少有一条断言"是刻意的: 一条没有 must_include / must_include_any
      的用例, 答案写成什么样都算通过 —— 它守不住任何东西, 却会让套件
      看起来"多了一条覆盖"。
    """
    seen: set[str] = set()
    for c in cases:
        cid = c.get("id")
        if not cid:
            raise ValueError("多跳用例缺少 id")
        if cid in seen:
            raise ValueError(f"多跳用例 ID 重复: {cid}")
        seen.add(cid)
        missing = [f for f in REQUIRED_FIELDS if not c.get(f)]
        if missing:
            raise ValueError(f"多跳用例 {cid} 缺字段: {missing}")
        if not c.get("must_include") and not c.get("must_include_any"):
            raise ValueError(
                f"多跳用例 {cid} 没有任何答案断言 —— 它守不住任何东西, "
                "却会让套件看起来'多了一条覆盖'"
            )


# ============================================================
# 逐项检查 (纯函数)
# ============================================================

def _entries(final_state: dict) -> list[dict]:
    log = (final_state or {}).get("dispatch_log")
    return [e for e in log if isinstance(e, dict)] if isinstance(log, list) else []


def _check(name: str, passed: bool, detail: str = "") -> dict:
    return {"passed": bool(passed), "detail": detail}


def check_multihop(case: dict, final_state: dict, answer: str) -> dict:
    """对一次真实运行的结果做编排层检查。

    参数:
        case:       用例定义
        final_state: 图跑完后的最终 state
        answer:     最终答案文本

    返回: {"id", "ok", "rounds", "checks": {名称: {passed, detail}}}
    """
    from app.agents.citation import extract_citations
    from app.config import settings

    entries = _entries(final_state)
    dispatches = [e for e in entries if e.get("type") == "dispatch"]
    escalations = [e for e in entries if e.get("type") == "escalation"]
    rounds = len(escalations)
    answer = answer or ""

    # ⭐ 咨询回环 (2026-10-26): 每一次"等答复"的咨询 = 一轮 safety pass。
    #   咨询预算独立于 SUPERVISOR_MAX_HOPS, 所以跳数上限 = 两条预算之和 ——
    #   不变量的语义不变（"不许失控回环"）: 咨询次数被 CHIEF_CONSULT_MAX_ROUNDS
    #   硬顶, 且 supervisor 侧预算用尽即摘除 consult 工具。
    consult_budget = (
        settings.CHIEF_CONSULT_MAX_ROUNDS
        if settings.CHIEF_CONSULT_ENABLED and settings.CHIEF_CONSULT_MAX_ROUNDS > 0
        else 0
    )
    max_rounds = settings.SUPERVISOR_MAX_HOPS + consult_budget

    checks: dict[str, dict] = {}

    # ---- ① 跳数不超上限 ----
    checks["max_hops_respected"] = _check(
        "max_hops_respected",
        rounds <= max_rounds,
        f"实际 {rounds} 轮, 上限 {max_rounds}"
        f"（escalation {settings.SUPERVISOR_MAX_HOPS} + 咨询 {consult_budget}）",
    )

    # ---- ② 同一个 agent 不重复承接 ----
    # ⭐ 2026-10-26: 咨询派单(await_reply=True)豁免 —— 对同一员工的**追问**
    #   是咨询回环的合法动作（次数由预算硬顶）; 这条不变量守的是
    #   "escalation 回环把同一个业务 agent 白跑一遍", 两者别混。
    decided = [
        str(e["decision"]) for e in dispatches
        if e.get("decision") and not e.get("await_reply")
    ]
    dup = sorted({d for d in decided if decided.count(d) > 1})
    checks["no_repeated_agent"] = _check(
        "no_repeated_agent",
        not dup,
        f"重复承接: {dup}" if dup else f"承接过: {decided}",
    )

    # ---- ③ dispatch_log 形状正确 ----
    #  ⭐ 至少要有一条升级判定记录: safety 节点**每轮都会写**一条。
    #    没有它 = safety 没回传 dispatch_log —— 而 LangGraph 的 state 更新
    #    是覆盖式的, 漏回传不会报错, 只会让"回环判定"整个消失。
    detail_bits = []
    ok_shape = bool(escalations)
    if not ok_shape:
        detail_bits.append("没有任何升级判定记录")
    # 升级判定的 hop 必须严格递增且从 1 开始
    esc_hops = [e.get("hop") for e in escalations]
    if esc_hops != list(range(1, len(esc_hops) + 1)):
        ok_shape = False
        detail_bits.append(f"升级判定 hop 不连续: {esc_hops}")
    # 每条升级判定必须与一次派单**同轮**配对
    # ⚠️ 判据是"同一个 hop 号", 不是"更小的 hop 号" ——
    #   supervisor 与 safety 写的是**同一轮**的编号(都是 current_hop),
    #   所以第 1 轮的派单与第 1 轮的判定是**同一个 hop**。
    #   用 "<" 比较会把所有正常路径判成"判定之前没有派单"。
    #   直连路径(没经过 supervisor)整条日志里一条 dispatch 都没有,
    #   此时不要求配对 —— 但仍要求有升级判定记录。
    for e in escalations:
        same_round = [d for d in dispatches if d.get("hop") == e.get("hop")]
        if not same_round and dispatches:
            ok_shape = False
            detail_bits.append(
                f"第 {e.get('hop')} 轮的判定没有同轮的派单记录"
            )
    checks["dispatch_log_wellformed"] = _check(
        "dispatch_log_wellformed",
        ok_shape,
        "; ".join(detail_bits) or f"{len(dispatches)} 次派单 / {rounds} 轮判定",
    )

    # ---- ④ 引用自洽 (答案里的 [n] 必须都在侧车里, 且没有幻觉编号) ----
    citations = (final_state or {}).get("citations") or []
    if not isinstance(citations, list):
        citations = []
    unknown_idx = sorted({
        c["index"] for c in citations
        if isinstance(c, dict) and isinstance(c.get("index"), int) and c.get("unknown")
    })
    recorded = {
        c.get("index") for c in citations if isinstance(c, dict)
    }
    answer_refs = extract_citations(answer)
    missing_in_log = sorted(set(answer_refs) - recorded)
    ok_cite = not unknown_idx and not missing_in_log
    cite_detail = []
    if unknown_idx:
        cite_detail.append(f"引用了不存在的编号 {unknown_idx}")
    if missing_in_log:
        cite_detail.append(f"答案里的编号未记入侧车 {missing_in_log}")
    checks["citations_consistent"] = _check(
        "citations_consistent",
        ok_cite,
        "; ".join(cite_detail) or f"答案引用 {answer_refs}",
    )

    # ---- ⑤ 答案要素齐全 ----
    must = list(case.get("must_include") or [])
    any_of = list(case.get("must_include_any") or [])
    missing_must = [m for m in must if m not in answer]
    hit_any = [m for m in any_of if m in answer]
    ok_answer = not missing_must and (not any_of or bool(hit_any))
    ans_detail = []
    if missing_must:
        ans_detail.append(f"缺少必需内容 {missing_must}")
    if any_of and not hit_any:
        ans_detail.append(f"未命中任一候选 {any_of}")
    checks["answer_covers"] = _check(
        "answer_covers",
        ok_answer,
        "; ".join(ans_detail) or f"命中 {hit_any}",
    )

    # ---- ⑥ 合规声明在位 (L1 红线, 任何路径都不许绕过) ----
    from app.agents.safety import DISCLAIMER

    ok_disc = bool(DISCLAIMER) and DISCLAIMER in answer
    checks["disclaimer"] = _check(
        "disclaimer",
        ok_disc,
        "答案缺少合规声明" if not ok_disc else "合规声明在位",
    )

    failed = [k for k, v in checks.items() if not v["passed"]]
    return {
        "id": case.get("id"),
        "ok": not failed,
        "rounds": rounds,
        "dispatches": decided,
        "failed_checks": failed,
        "checks": checks,
    }


# ============================================================
# 跑真实管线
# ============================================================

async def run_multihop_case(case: dict) -> dict:
    """对单条多跳用例执行完整 Agent 管线并做编排检查。"""
    # 延迟导入 —— 避免 --dry-run 时触发 Neo4j/Milvus/LLM 初始化
    import uuid

    from app.graph.router import get_graph_async
    from app.graph.state import create_initial_state

    graph = await get_graph_async()
    graph_cfg = {
        "configurable": {
            "thread_id": f"mh_{case.get('id', 'unknown')}_{uuid.uuid4().hex[:8]}"
        }
    }
    final_state = await graph.ainvoke(
        create_initial_state(user_message=case["question"]), graph_cfg
    )
    answer = (final_state.get("agent_outputs") or {}).get("final", "")
    result = check_multihop(case, final_state, answer)
    result["question"] = case.get("question")
    return result


async def run_multihop_suite(limit: int | None = None) -> dict:
    """跑完整的多跳套件, 返回门禁结论。"""
    cases = load_multihop_set()
    validate_multihop_cases(cases)
    if limit:
        cases = cases[:limit]

    results: list[dict] = []
    for i, case in enumerate(cases, 1):
        try:
            result = await run_multihop_case(case)
        except Exception as e:  # noqa: BLE001 - 套件要继续跑完再汇总
            result = {
                "id": case.get("id"),
                "ok": False,
                "rounds": 0,
                "dispatches": [],
                "failed_checks": ["execution_error"],
                "checks": {
                    "execution_error": {
                        "passed": False,
                        "detail": f"{type(e).__name__}: {e}",
                    }
                },
            }
        results.append(result)
        status = "✓" if result["ok"] else "✗"
        print(
            f"  [{i}/{len(cases)}] {status} {result['id']} "
            f"轮数={result['rounds']} "
            f"未过={result['failed_checks'] or '无'}",
            flush=True,
        )

    failed = [r for r in results if not r["ok"]]
    gate = {
        "total": len(results),
        "passed_count": len(results) - len(failed),
        "failed_count": len(failed),
        "max_rounds": max((r["rounds"] for r in results), default=0),
    }
    return {
        "passed": not failed,
        "gate": gate,
        "results": results,
        "veto_reasons": [f"用例 {r['id']} 未通过: {r['failed_checks']}" for r in failed],
    }
