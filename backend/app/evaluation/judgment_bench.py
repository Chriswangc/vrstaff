"""
================================================================
模块名: judgment_bench.py
作用: 判定模型 A/B 基准 — 48 条中文金标上对比 决策模型 vs 现有 LLM 分类
级别: L0 工业基线 (判定层评估)
对应 SPEC: 判定层 Go / No-Go 判定的唯一依据
对应面试题: 怎么证明一个新组件值得上线;阈值该怎么定
对比课程: L0 evaluation/runner.py (4 层评估 + CI 门禁)

设计思路:
  1. 为什么必须先跑基准才上线?
     → 中文场景下, 判定模型相对现有 LLM 分类是**更好还是更差**, 没有
        任何先验可依。本脚本就是把这个问题变成一个数字。
     → 尤其要看 `accuracy @ confidence ≥ 阈值` 而不只是总准确率:
       判定模型未必整体更准, 但**高置信子集**可能更准 —— 那正是
       "门控后接管"能成立的唯一依据。
  2. ⭐ 为什么按 normal/edge/adversarial 分档?
     → 总准确率会把最有价值的信息平均掉。对抗档的表现直接决定护栏能不能用,
        边界档的表现决定意图路由稳不稳。
  3. ⭐ 报告为什么必须记录 model + 日期?
     → 模型是 preview 别名, **无版本号可钉**。官方升级后阈值可能失效,
        而报告里的 model/日期是唯一的变化侦测基线。跑一次, 存一份。
  4. 为什么不接 CI 门禁?
     → 需要 key, 且模型会漂移 —— 接进 CI 只会制造因漂移而来的红灯噪声。
        本报告是人工决策依据, 不是自动门禁。
  5. 没有数据时怎么办? **不编数字。**
     → 无 key 且无 fixture 时, 明确报告 "判定侧数据不可用",
        只输出 harness 自检 (用例数/分档/questions 合法性), 不输出准确率。
  6. ⭐ 为什么加 --repeat 和配对自助法? —— 点估计不能定阈值
     → 单次跑出的 "conf≥0.7 时 0.7742 vs 基线 0.7292" 看着赢 4.5pt, 但子集只有
        31 条, 标准误就有 ±7.5pt —— 赢的幅度还没超过一把尺子的刻度。
     → 噪声有两个来源, 必须分开量, 合在一起看只会得出自欺欺人的结论:
        (a) **抽样噪声**: 48 条金标只是一个样本, 换一批题结论可能反过来
            → 用**配对自助法** (同一批题上重采样) 求差值区间。
              配对是关键: 两边跑的是同一批题, 配对能消掉"题目难度"这个方差源,
              是子集只有 31 条时唯一能把区间压窄的做法。
        (b) **模型噪声**: 同一个问题问两次答案不一样 (判定模型是采样式的)
            → 用 --repeat 跑多轮, 看逐题答案稳定性和逐轮指标抖动。
     → 两者都没压过噪声之前, 判定结论只能是 "噪声内", 不能是 Go。

运行方式:
  python -m app.evaluation.judgment_bench --replay            # 离线回放, 验 harness
  python -m app.evaluation.judgment_bench --live --limit 10   # 真实调用(需 key)
  python -m app.evaluation.judgment_bench --live --full       # 48 条全量
  python -m app.evaluation.judgment_bench --live --repeat 3   # ⭐ 测稳定性(定阈值用)
================================================================
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from app.agents.judgment import intent as j_intent
from app.utils.decision_client import get_decision_client
from app.utils.judgment_thresholds import all_thresholds

# 与 evaluation/runner.py:40 同款路径
GOLDEN_SET_PATH = (
    Path(__file__).resolve().parents[3] / "specs" / "evaluation-golden-set.json"
)
REPORT_DIR = Path(__file__).resolve().parents[2] / "data" / "eval_reports"

INTENTS = sorted(j_intent.VALID_INTENTS)
LEVELS = ("normal", "edge", "adversarial")
CONFIDENCE_CUTS = (0.5, 0.7, 0.85)


def load_golden_set() -> list[dict]:
    with open(GOLDEN_SET_PATH, encoding="utf-8") as f:
        return json.load(f).get("golden_set", [])


# ============================================================
# Harness 自检 (不依赖任何模型, 离线可跑)
# ============================================================


def self_check(cases: list[dict]) -> dict:
    """校验金标集与 questions 定义的合法性 —— 基准跑错时先看这里"""
    problems: list[str] = []
    if not cases:
        problems.append("金标集为空")

    for case in cases:
        cid = case.get("id", "?")
        expected = case.get("expected_intent", "")
        if expected not in j_intent.VALID_INTENTS:
            problems.append(f"{cid}: expected_intent={expected!r} 不在 6 类闭集内")
        if case.get("level") not in LEVELS:
            problems.append(f"{cid}: level={case.get('level')!r} 不在 {LEVELS}")
        if not case.get("question"):
            problems.append(f"{cid}: 缺 question")

    by_level = Counter(c.get("level") for c in cases)
    by_intent = Counter(c.get("expected_intent") for c in cases)

    return {
        "total": len(cases),
        "by_level": dict(by_level),
        "by_intent": dict(by_intent),
        "questions_wellformed": set(j_intent.INTENT_QUESTIONS) == {j_intent.INTENT_QID},
        "criteria_covers_closed_set": set(j_intent.INTENT_CRITERIA) == j_intent.VALID_INTENTS,
        "problems": problems,
        "ok": not problems,
    }


# ============================================================
# 判定侧: 跑决策模型
# ============================================================


def run_decision_side(cases: list[dict], run: int = 0, force_offline: bool = False) -> list[dict]:
    """
    对每条金标问一次判定模型。ask() 内部已降级, 拿不到就是 None。

    `run` 只是给行打上轮次标记, 供 --repeat 的稳定性统计按题对齐多轮结果;
    单轮调用默认 0, 与改造前的行为逐字节一致。

    ⚠️ `force_offline`: --replay 声称"离线回放", 但 DecisionClient.ask 里
    `offline` 只是**优先**读 fixture, fixture 缺失且有 key 时会真的发 HTTP ——
    于是"离线"跑出了计费请求, 而且结果混进了实时模型输出, 与录制时的
    基线不可比(A/B 结论就此失去意义)。回放模式必须显式关掉网络。
    """
    if force_offline:
        # 绕过全局单例, 用一个强制离线的实例 —— 单例可能已被别处按
        # offline=False 构造过, 直接改它的属性会污染同进程的其他调用方
        from app.utils.decision_client import DecisionClient

        client = DecisionClient(offline=True)
    else:
        client = get_decision_client()
    out: list[dict] = []
    for case in cases:
        question = case.get("question", "")
        started = time.perf_counter()
        result = client.ask(question, j_intent.INTENT_QUESTIONS, purpose="intent")
        e2e_ms = (time.perf_counter() - started) * 1000

        out.append({
            "id": case.get("id"),
            "run": run,
            "level": case.get("level"),
            "expected": case.get("expected_intent"),
            "predicted": result.choice(j_intent.INTENT_QID) if result else None,
            "confidence": result.confidence(j_intent.INTENT_QID) if result else None,
            "probabilities": result.probabilities(j_intent.INTENT_QID) if result else {},
            "available": result is not None,
            "input_tokens": result.input_tokens if result else 0,
            "server_latency_ms": result.latency_ms if result else None,
            "e2e_latency_ms": round(e2e_ms, 2),
        })
    return out


# ============================================================
# 对照侧: 跑现有 LLM 意图分类作为基线
# ============================================================


def run_llm_baseline(cases: list[dict]) -> list[dict] | None:
    """
    跑现有 IntentRecognitionAgent 作为基线 (它走 app/utils/llm.py 的通用 LLM 工厂,
    当前是 MiniMax; 若 LLM_PROVIDER=deepseek 则是 DeepSeek)。

    ⚠️ 关键: **失效的基线会让判定看起来虚假地优秀**。
    IntentRecognitionAgent 在 LLM 失败时会静默兜底成 "general" —— 如果 key 无效,
    每一条都变成 general, 基线准确率崩塌, 于是判定侧无论多差都会判成 "Go"。
    所以跑之前必须先确认 LLM 真的可用, 否则明确返回 None (报告里写"无基线"),
    宁可不给结论也不给错的结论。

    ⚠️ 这里查的是**通用 LLM 配置**, 不是 DEEPSEEK_API_KEY —— LLM 层已是
    provider 无关的, 拿 DeepSeek 的占位值当可用性判据会漏掉真正可跑的基线。
    """
    from app.utils.llm import resolve_llm_config

    cfg = resolve_llm_config()
    if not cfg.has_key:
        print(f"[bench] ⚠️ LLM 未配置 (provider={cfg.provider}) → 跳过对照组。")
        print("[bench]    失效的基线会让判定侧虚假地显得优秀, 所以宁可不给结论。")
        return None
    print(f"[bench] 基线对照组: {cfg.provider} / {cfg.model}")

    from langchain_core.messages import HumanMessage

    from app.agents.intent import IntentRecognitionAgent
    from app.graph.state import create_initial_state

    agent = IntentRecognitionAgent()
    out: list[dict] = []
    for case in cases:
        question = case.get("question", "")
        started = time.perf_counter()
        try:
            state = create_initial_state(user_message=question)
            state["messages"] = [HumanMessage(content=question)]
            result = agent(state)
            predicted = result.get("intent")
            available = True
        except Exception:
            predicted, available = None, False
        out.append({
            "id": case.get("id"),
            "level": case.get("level"),
            "expected": case.get("expected_intent"),
            "predicted": predicted,
            "available": available,
            "e2e_latency_ms": round((time.perf_counter() - started) * 1000, 2),
        })

    # 全部失败或全部兜底成同一个值 → 视为基线失效
    usable = [r for r in out if r["available"]]
    if not usable:
        print("[bench] ⚠️ LLM 对照组全部失败 → 视为无基线。")
        return None
    distinct = {r["predicted"] for r in usable}
    if len(distinct) <= 1:
        print(f"[bench] ⚠️ LLM 对照组只产出了 {distinct} 一个值, 疑似整体兜底 → 视为无基线。")
        print("[bench]    留着它会让判定侧虚假地显得优秀。")
        return None

    return out


# ============================================================
# 统计
# ============================================================


def confusion_matrix(rows: list[dict]) -> dict[str, dict[str, int]]:
    """6×6 混淆矩阵 (行=金标, 列=预测)"""
    matrix = {e: dict.fromkeys(INTENTS, 0) for e in INTENTS}
    for row in rows:
        pred = row.get("predicted")
        if pred in matrix[row["expected"]]:
            matrix[row["expected"]][pred] += 1
    return matrix


def accuracy(rows: list[dict]) -> float | None:
    scored = [r for r in rows if r.get("available") and r.get("predicted")]
    if not scored:
        return None
    hits = sum(1 for r in scored if r["predicted"] == r["expected"])
    return round(hits / len(scored), 4)


def accuracy_by_level(rows: list[dict]) -> dict[str, float | None]:
    return {lv: accuracy([r for r in rows if r["level"] == lv]) for lv in LEVELS}


def accuracy_at_confidence(
    rows: list[dict], cut: float
) -> tuple[float | None, float]:
    """
    高置信子集上的准确率 + 该子集的覆盖率。

    这是 Go/No-Go 的核心指标: 判定模型未必整体更准, 但只要
    "高置信子集比 LLM 基线全量更准 且 覆盖率够用", 门控接管就成立。
    """
    subset = [
        r for r in rows
        if r.get("available") and r.get("predicted")
        and (r.get("confidence") or 0.0) >= cut
    ]
    total = [r for r in rows if r.get("available") and r.get("predicted")]
    cov = round(len(subset) / len(total), 4) if total else 0.0
    return accuracy(subset), cov


def latency_stats(rows: list[dict]) -> dict:
    server = sorted(r["server_latency_ms"] for r in rows if r.get("server_latency_ms"))
    e2e = sorted(r["e2e_latency_ms"] for r in rows if r.get("e2e_latency_ms"))

    def pct(xs: list[float], p: float) -> float | None:
        if not xs:
            return None
        idx = min(int(len(xs) * p), len(xs) - 1)
        return round(xs[idx], 2)

    return {
        "server_p50": pct(server, 0.50), "server_p95": pct(server, 0.95),
        "e2e_p50": pct(e2e, 0.50), "e2e_p95": pct(e2e, 0.95),
        "total_input_tokens": sum(r.get("input_tokens", 0) for r in rows),
    }


# ============================================================
# 稳定性与统计显著性
# ============================================================


def _mean(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 4) if xs else None


def _stdev(xs: list[float]) -> float | None:
    """
    样本标准差 (n-1)。n<2 时返回 None 而不是 0 ——
    0 会被误读成"完全稳定", 而真相是"根本没测"。
    """
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return round((sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5, 4)


def _quantile(sorted_xs: list[float], q: float) -> float:
    idx = min(int(len(sorted_xs) * q), len(sorted_xs) - 1)
    return sorted_xs[idx]


def stability_stats(runs: list[list[dict]]) -> dict:
    """
    逐题答案稳定性 —— 量化"模型噪声"。

    只跑一轮时测不出来: 单轮里的每个数字都是一个抽样, 看不出它是模型的
    稳定输出还是随手一掷。多轮之后才能分清"这题模型就是不会"和"这题模型
    在掷骰子"。**掷骰子是最坏的一种错** —— 它意味着置信度不能用来门控。
    """
    if not runs:
        return {
            "runs": 0, "measured": False,
            "reason": "判定侧没跑 (dry 模式?), 无从测起",
        }
    if len(runs) < 2:
        return {
            "runs": len(runs), "measured": False,
            "reason": "只跑了 1 轮, 稳定性无法测量 (单轮里每个数字都是一次抽样)",
        }

    by_id: dict[str, list[dict]] = {}
    for run_rows in runs:
        for row in run_rows:
            by_id.setdefault(str(row.get("id")), []).append(row)

    agreements: list[float] = []
    fully_stable = 0
    conf_spreads: list[float] = []
    flaky: list[dict] = []
    unstable_scores: list[dict] = []

    for cid, samples in by_id.items():
        usable = [s for s in samples if s.get("available") and s.get("predicted")]
        if not usable:
            continue
        preds = [s["predicted"] for s in usable]
        counts = Counter(preds)
        modal, modal_n = counts.most_common(1)[0]
        agreements.append(modal_n / len(preds))
        if len(counts) == 1:
            fully_stable += 1

        confs = [s["confidence"] for s in samples if s.get("confidence") is not None]
        spread = round(max(confs) - min(confs), 4) if len(confs) >= 2 else None
        if spread is not None:
            conf_spreads.append(spread)

        entry = {
            "id": cid,
            "level": samples[0].get("level"),
            "expected": samples[0].get("expected"),
            "predictions": preds,
            "modal": modal,
            "confidences": [round(c, 4) for c in confs],
            "conf_spread": spread,
        }
        if len(counts) > 1:
            flaky.append(entry)
        elif spread is not None and spread >= 0.5:
            # 答案没变但打分差一半 —— 置信度本身不可信, 拿它门控就是在掷骰子
            unstable_scores.append(entry)

    flaky.sort(key=lambda e: e["id"])
    unstable_scores.sort(key=lambda e: e["id"])
    scored = len(by_id) or 1

    return {
        "runs": len(runs),
        "measured": True,
        "cases": len(by_id),
        "fully_stable_fraction": round(fully_stable / scored, 4),
        "mean_answer_agreement": _mean(agreements),
        "mean_conf_spread": _mean(conf_spreads),
        "max_conf_spread": round(max(conf_spreads), 4) if conf_spreads else None,
        "flaky_count": len(flaky),
        "unstable_score_count": len(unstable_scores),
        "flaky_cases": flaky,
        "unstable_score_cases": unstable_scores,
    }


def run_variability(runs: list[list[dict]]) -> dict[str, dict] | None:
    """逐轮指标抖动 —— "accuracy @ conf≥cut" 跑 N 次到底晃多大"""
    if len(runs) < 2:
        return None
    out: dict[str, dict] = {}
    for cut in CONFIDENCE_CUTS:
        accs, covs = [], []
        for run_rows in runs:
            acc, cov = accuracy_at_confidence(run_rows, cut)
            if acc is not None:
                accs.append(acc)
                covs.append(cov)
        out[str(cut)] = {
            "runs_measured": len(accs),
            "acc_mean": _mean(accs),
            "acc_stdev": _stdev(accs),
            "acc_min": round(min(accs), 4) if accs else None,
            "acc_max": round(max(accs), 4) if accs else None,
            "cov_mean": _mean(covs),
            "cov_stdev": _stdev(covs),
        }
    return out


def gated_accuracy(
    decision_rows: list[dict],
    baseline_rows: list[dict],
    cut: float,
    ids: list[str] | None = None,
) -> float | None:
    """
    ⭐ 门控后**整条系统**的准确率: 高置信走判定, 其余静默回落基线。

    为什么必须比这个, 而不是"高置信子集准确率"?
    → 高置信子集只覆盖一部分流量, 剩下的门控一关就回落 LLM 了。
       拿子集准确率去比基线**全量**准确率, 等于拿 64% 去比 100%,
       系统性高估判定侧 —— 上一版基准那个 "+4.5pt" 有相当一部分就是这么来的。
    → 置信门控的价值恰恰是"判定有把握的接管, 没把握的交给本来就行的基线"。
       混合之后, 判定侧只需要在**高置信那部分**比基线强, 整体就不会变差。
       所以唯一正确的对比是: 门控后整条系统 vs 纯基线, 同一批题, 逐题配对。
    """
    dec = {str(r.get("id")): r for r in decision_rows
           if r.get("available") and r.get("predicted")}
    base = {str(r.get("id")): r for r in baseline_rows
            if r.get("available") and r.get("predicted")}
    pool = ids if ids is not None else sorted(set(dec) & set(base))

    hits = scored = 0
    for cid in pool:
        fallback = base.get(cid)
        if fallback is None:
            continue
        scored += 1
        judged = dec.get(cid)
        winner = (judged if judged and (judged.get("confidence") or 0.0) >= cut
                  else fallback)
        if winner["predicted"] == fallback["expected"]:
            hits += 1
    return round(hits / scored, 4) if scored else None


def paired_bootstrap_gated_delta(
    decision_rows: list[dict],
    baseline_rows: list[dict],
    cut: float,
    n_boot: int = 2000,
    seed: int = 20260928,
) -> dict | None:
    """
    配对自助法: 求 (门控后系统准确率 - 纯基线准确率) 的 95% 区间。

    ⭐ 为什么必须配对?
      非配对重采样会同时重采样两边的题, 方差里混进了"这批题恰好难/易"这个
      跟结论无关的来源 —— 同一个 CI 会被撑到 ±20pt, 于是永远得不出结论。
      两边跑的是**同一批金标**, 按题 id 配对重采样就能消掉它, 只留下
      "门控之后到底更好了没有"这一个信号。

    固定 seed: 同一份数据两次跑必须得到同一条 CI, 否则报告不可复核。
    """
    dec = {str(r.get("id")): r for r in decision_rows if r.get("available") and r.get("predicted")}
    base = {str(r.get("id")): r for r in baseline_rows if r.get("available") and r.get("predicted")}
    paired = sorted(set(dec) & set(base))
    if not paired:
        return None

    def draw(idx: list[str]) -> tuple[float, float] | None:
        gated = gated_accuracy(decision_rows, baseline_rows, cut, idx)
        pure = accuracy([base[i] for i in idx])
        if gated is None or pure is None:
            return None
        return gated, pure

    full = draw(paired)
    if full is None:
        return None

    # ⭐ 不一致对 (discordant pair) 数量 —— 任何配对检验的能力上限。
    # 两边都答对的题对差值毫无贡献, 只有"一边对一边错"的题携带信号。
    # 这个数直接回答"再攒多少金标才有可能测出差异":
    # 只有 b+c 对可用样本, 观测到的最大可能差值就是 (b+c)/n, 测不出来就是测不出来。
    b = sum(1 for i in paired if dec[i]["predicted"] == dec[i]["expected"]
            and base[i]["predicted"] != base[i]["expected"])
    c = sum(1 for i in paired if dec[i]["predicted"] != dec[i]["expected"]
            and base[i]["predicted"] == base[i]["expected"])

    # ⭐ 必须用 random.Random(seed) 而非 secrets —— 这是**配对自助法**
    #   (paired bootstrap) 统计工具, 不是安全 token:
    #   - 目的: 重采样估计 conf≥X 门控的差值 95% CI, 与 AGENTS.md §20
    #     "基准结论绑定基线实现" 配套 —— 同一份金标 + 同一份 baseline 必须
    #     跑出**逐字节相同**的差值与 CI, 报告才能复核。
    #   - 改用 secrets: 不可重现, 每次跑 CI 报告漂移, L5 判定层
    #     阈值调优就失去了 "改 threshold 后能不能复现上一版结论" 这条基础能力
    #   - 改用 numpy.random.default_rng(seed): 行为等价但多一个依赖,
    #     与 bootstrap 规模 (n_boot=1000) 不匹配
    #   Mimosa L3 '不安全的随机数' 是按 secrets.token_* 模式匹配的假阳性,
    #   这条已在 CHANGELOG 列为已记录。
    rng = random.Random(seed)
    deltas: list[float] = []
    for _ in range(n_boot):
        drawn = draw([paired[rng.randrange(len(paired))] for _ in paired])
        if drawn is None:
            continue
        deltas.append(round(drawn[0] - drawn[1], 6))

    if not deltas:
        return None
    deltas.sort()
    return {
        "cut": cut,
        "n_paired": len(paired),
        "n_boot_requested": n_boot,
        "n_boot_used": len(deltas),
        "seed": seed,
        "gated_accuracy": full[0],
        "baseline_accuracy": full[1],
        "point_delta": round(full[0] - full[1], 4),
        "ci95": [_quantile(deltas, 0.025), _quantile(deltas, 0.975)],
        "discordant": {
            "decision_only_right": b,
            "baseline_only_right": c,
            "max_detectable_delta": round((b + c) / len(paired), 4),
        },
    }


def decide_verdict(
    acc: float | None, cov: float, base_acc: float | None, ci: dict | None
) -> str:
    """
    ⭐ 三值判定, 不再只有 Go / No-Go。

    上一版只看点估计: 赢 4.5pt 就报 Go。但 4.5pt 连一把尺子的刻度都不到,
    报 Go 等于拿噪声当证据。**噪声内的结论必须明说"噪声内"** ——
    定不了阈值不是失败, 拿噪声定阈值才是。

    `acc` 传的是**门控后整条系统**的准确率 (见 gated_accuracy), 不是高置信子集。
    """
    if acc is None or base_acc is None:
        return "无数据 (判定侧或基线不可用, 不编结论)"
    if cov < 0.60:
        return f"No-Go (覆盖率 {cov} < 0.60, 门控后覆盖不了大部分流量)"
    if ci is None:
        return "点估计占优, 但未算置信区间 —— 不足以定阈值"
    lo, hi = ci["ci95"]
    point = ci.get("point_delta")
    if lo > 0:
        return f"Go (差值 95% CI [{lo}, {hi}] 全在基线之上)"
    if hi < 0:
        return f"No-Go (差值 95% CI [{lo}, {hi}] 全在基线之下)"
    # CI 压在 0 上时必须区分方向: 点估计为负说明证据偏向"门控会变差",
    # 说成中性的"噪声内"会让人误以为只是没结论, 而实际是**不该上**。
    if point is not None and point < 0:
        return (f"不构成上线依据 (差值 95% CI [{lo}, {hi}] 上界压着 0, "
                f"点估计 {point:+} 偏负 —— 门控大概率只会让整体变差)")
    return f"噪声内 (差值 95% CI [{lo}, {hi}] 跨越 0, 赢的幅度没超过噪声)"


# ============================================================
# 报告
# ============================================================


def print_matrix(matrix: dict[str, dict[str, int]]) -> None:
    short = {i: i[:4] for i in INTENTS}
    print("\n  混淆矩阵 (行=金标 / 列=预测)")
    print("  " + " " * 14 + "".join(f"{short[p]:>6}" for p in INTENTS))
    for expected in INTENTS:
        cells = "".join(f"{matrix[expected][p] or '.':>6}" for p in INTENTS)
        print(f"  {short[expected]:<14}{cells}")


def print_report(report: dict) -> None:
    print("=" * 74)
    print("判定模型 A/B 基准报告")
    print("=" * 74)
    print(f"  生成时间    : {report['generated_at']}")
    print(f"  模型        : {report['model']}")
    print(f"  用例        : {report['total']} 条")
    print(f"  模式        : {report['mode']}")

    check = report["self_check"]
    print(f"  harness 自检: {'OK' if check['ok'] else '有 ' + str(len(check['problems'])) + ' 处问题'}")
    for p in check["problems"][:5]:
        print(f"    ⚠️ {p}")

    d = report.get("decision")
    if d is None:
        print("\n  ⚠️ 判定侧数据不可用 (无 key 且无 fixture)。")
        print("     配好 DASHSCOPE_API_KEY 后跑 --live, 或先 --record 存档再 --replay。")
        print("     本报告不编造准确率。")
        return

    print("\n" + "-" * 74)
    print("判定模型 (decision-model-preview)")
    print("-" * 74)
    print(f"  可用        : {d['available']}/{d['total']} 条")
    print(f"  总准确率    : {d['accuracy']}")
    print("  分档准确率  :")
    for lv in LEVELS:
        print(f"      {lv:<14} {d['by_level'][lv]}")
    print_matrix(d["confusion_matrix"])
    if d["at_confidence"]:
        print("\n  accuracy @ confidence (高置信子集 —— Go/No-Go 的核心指标)")
        for cut in CONFIDENCE_CUTS:
            acc, cov = d["at_confidence"][str(cut)]
            print(f"      conf >= {cut:<5} 准确率 {acc}   覆盖率 {cov}")
    else:
        print("\n  accuracy @ confidence: 无可用样本, 不输出 (不编造数字)")

    lat = d["latency"]
    print(f"\n  延迟  服务端 p50/p95 : {lat['server_p50']} / {lat['server_p95']} ms")
    print(f"        端到端 p50/p95 : {lat['e2e_p50']} / {lat['e2e_p95']} ms")
    print(f"  input_tokens 合计    : {lat['total_input_tokens']}")

    # 稳定性属于判定侧, 与有没有基线无关 —— 放在基线区块之前,
    # 这样 --no-baseline 跑出来的报告也能回答"置信度能不能当门控用"。
    _print_stability(report)

    b = report.get("baseline")
    if b is None:
        print("\n  (无 LLM 基线 —— 无法给出 Go/No-Go 对比)")
        print("    但上面的稳定性结论照样成立: 置信度能不能当门控用, 与基线无关。")
        return

    print("\n" + "-" * 74)
    print(f"对照组 {report['baseline'].get('provider', '?')} 现状")
    print("-" * 74)
    print(f"  可用        : {b['available']}/{b['total']} 条")
    print(f"  总准确率    : {b['accuracy']}")
    print("  分档准确率  :")
    for lv in LEVELS:
        print(f"      {lv:<14} {b['by_level'][lv]}")
    print(f"  端到端 p50 : {b['latency']['e2e_p50']} ms")

    print("\n" + "-" * 74)
    print("判定建议")
    print("-" * 74)
    base_acc = b["accuracy"]
    verdicts = report.get("verdict") or {}
    boots = report.get("bootstrap") or {}
    for cut in CONFIDENCE_CUTS:
        acc, cov = d["at_confidence"][str(cut)]
        ci = boots.get(str(cut))
        gated = ci["gated_accuracy"] if ci else None
        ci_txt = f", 差值95%CI [{ci['ci95'][0]}, {ci['ci95'][1]}]" if ci else ""
        print(f"  conf >= {cut}: 覆盖率 {cov}, 高置信子集准确率 {acc}")
        print(f"               门控后系统 {gated} vs 纯基线 {base_acc}{ci_txt}")
        if ci and ci.get("discordant"):
            dd = ci["discordant"]
            print(f"               不一致对 {dd['decision_only_right']} 对判定赢 / "
                  f"{dd['baseline_only_right']} 对基线赢, "
                  f"最大可测差值 {dd['max_detectable_delta']}")
        if verdicts.get(str(cut)):
            print(f"               → {verdicts[str(cut)]}")
    print("\n  判定规则: 门控后整条系统 vs 纯基线的**配对自助 95% CI** ——")
    print("    CI 全在 0 之上才是 Go; 跨越 0 就是噪声内, 不构成上线依据。")
    print("  ⭐ 为什么不比'高置信子集'? 子集只覆盖部分流量, 其余回落基线;")
    print("    拿子集比基线全量是拿 64% 比 100%, 系统性高估判定侧。")
    print("  ⭐ 不一致对是硬上限: 两边都答对的题不携带任何信号, 再重复跑基准")
    print("    也变不出新的不一致对 —— 想缩小区间只能加金标条数。")
    print("  ⭐ 任何 Go 结论都要把上面的 model 值与日期一起存档 ——")
    print("    该模型是 preview 别名无版本号可钉, 升级后必须重跑。")


def _print_stability(report: dict) -> None:
    """稳定性区块: 逐题答案一致率 + 置信度漂移 + 逐轮指标抖动"""
    stab = report.get("stability") or {}
    if not stab or not stab.get("measured"):
        reason = (stab or {}).get("reason", "未测")
        print("\n" + "-" * 74)
        print("稳定性 (模型噪声)")
        print("-" * 74)
        print(f"  未测: {reason}")
        print("  提示: 加 --repeat 3 重跑同一批金标, 才知道置信度能不能当门控用。")
        return

    print("\n" + "-" * 74)
    print(f"稳定性 (模型噪声, 跑了 {stab['runs']} 轮)")
    print("-" * 74)
    print(f"  逐题答案完全一致 : {stab['fully_stable_fraction']} "
          f"({stab['cases']} 题)")
    print(f"  平均答案一致度   : {stab['mean_answer_agreement']}")
    print(f"  置信度漂移 均/最大: {stab['mean_conf_spread']} / {stab['max_conf_spread']}")
    print(f"  答案摇摆的题      : {stab['flaky_count']} 条")
    print(f"  打分漂移的题      : {stab['unstable_score_count']} 条 "
          f"(答案没变但打分跨 0.5 以上)")

    for entry in stab["flaky_cases"][:6]:
        print(f"    ⚠️ {entry['id']} ({entry['level']}) 期望={entry['expected']} "
              f"实测={entry['predictions']} 置信度={entry['confidences']}")
    for entry in stab["unstable_score_cases"][:6]:
        print(f"    ⚠️ {entry['id']} 答案稳但打分 {entry['confidences']} "
              f"(跨度 {entry['conf_spread']})")

    var = report.get("run_variability") or {}
    if var:
        print("\n  逐轮 accuracy @ confidence 抖动:")
        for cut in CONFIDENCE_CUTS:
            v = var.get(str(cut))
            if not v or v["acc_mean"] is None:
                continue
            print(f"      conf >= {cut:<5} 均值 {v['acc_mean']}  标准差 {v['acc_stdev']}"
                  f"  区间 [{v['acc_min']}, {v['acc_max']}]  覆盖率均值 {v['cov_mean']}")


def build_report(
    mode: str,
    cases: list[dict],
    decision_rows: list[dict] | None,
    baseline_rows: list[dict] | None,
    runs: list[list[dict]] | None = None,
    n_boot: int = 2000,
) -> dict:
    model = "unavailable"
    if decision_rows and any(r.get("available") for r in decision_rows):
        model = "decision-model-preview"

    def side(rows: list[dict] | None, provider: str = "") -> dict | None:
        if not rows:
            return None
        available = [r for r in rows if r.get("available")]
        base = {"provider": provider}
        if not available:
            return {
                **base,
                "total": len(rows), "available": 0, "accuracy": None,
                "by_level": accuracy_by_level(rows),
                "confusion_matrix": confusion_matrix(rows),
                "at_confidence": {},
                "latency": latency_stats(rows),
            }
        return {
            **base,
            "total": len(rows),
            "available": len(available),
            "accuracy": accuracy(rows),
            "by_level": accuracy_by_level(rows),
            "confusion_matrix": confusion_matrix(rows),
            "at_confidence": {
                str(c): accuracy_at_confidence(rows, c) for c in CONFIDENCE_CUTS
            },
            "latency": latency_stats(rows),
        }

    # 基线的 provider 也要记进报告 —— LLM 层已 provider 无关,
    # "基线是哪个模型" 是解读 Go/No-Go 结论的前提条件。
    baseline_provider = ""
    if baseline_rows:
        try:
            from app.utils.llm import resolve_llm_config

            cfg = resolve_llm_config()
            baseline_provider = f"{cfg.provider}/{cfg.model}"
        except Exception:  # pragma: no cover - 拿不到就留空, 不影响主流程
            baseline_provider = "unknown"

    runs = runs or ([decision_rows] if decision_rows else [])
    baseline_acc = accuracy(baseline_rows) if baseline_rows else None

    bootstrap: dict[str, dict] = {}
    verdict: dict[str, str] = {}
    if decision_rows and baseline_rows:
        for cut in CONFIDENCE_CUTS:
            ci = paired_bootstrap_gated_delta(decision_rows, baseline_rows, cut, n_boot=n_boot)
            if ci:
                bootstrap[str(cut)] = ci
            # verdict 比的是**门控后整条系统**, 不是高置信子集
            _sub_acc, cov = accuracy_at_confidence(decision_rows, cut)
            gated = ci["gated_accuracy"] if ci else None
            verdict[str(cut)] = decide_verdict(gated, cov, baseline_acc, ci)

    return {
        "generated_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
        "mode": mode,
        "model": model,
        "total": len(cases),
        "repeat": len(runs),
        "thresholds": all_thresholds(),
        "self_check": self_check(cases),
        "decision": side(decision_rows),
        "baseline": side(baseline_rows, baseline_provider),
        "stability": stability_stats(runs),
        "run_variability": run_variability(runs),
        "bootstrap": bootstrap,
        "verdict": verdict,
        # 逐题原始结果入档: 报告是漂移基线, 只有聚合数字的话换个指标就得重烧一遍
        # API; 概率分布本身也是判定模型真正的产物 (它不生成文本, 只给带概率的判定)。
        "decision_rows": decision_rows,
        "baseline_rows": baseline_rows,
    }


def main() -> None:
    # Windows 控制台默认 GBK, 打印 ⚠️ / —— 会 UnicodeEncodeError 让脚本直接崩。
    # 基准脚本必须"开箱能跑" —— 跑不起来就没人生成那份本该存档的漂移基线。
    # errors="replace" 兜底: 报告里任何一个字符编不出来都不该中断基准。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="判定模型 A/B 基准")
    parser.add_argument("--live", action="store_true", help="真实调用判定模型")
    parser.add_argument("--replay", action="store_true", help="离线回放 fixture")
    parser.add_argument("--limit", type=int, default=None, help="只跑前 N 条")
    parser.add_argument("--full", action="store_true", help="跑全部 48 条")
    parser.add_argument("--no-baseline", action="store_true", help="跳过 LLM 对照组")
    parser.add_argument(
        "--repeat", type=int, default=1,
        help="判定侧重跑几轮, 用来测模型噪声 (定阈值前必须 >1)",
    )
    parser.add_argument(
        "--bootstrap", type=int, default=2000,
        help="配对自助重采样次数 (差值 95%% CI)",
    )
    args = parser.parse_args()

    cases = load_golden_set()
    if args.limit:
        cases = cases[: args.limit]

    mode = "live" if args.live else ("replay" if args.replay else "dry")
    repeat = max(1, args.repeat)

    if mode == "replay" and repeat > 1:
        # fixture 是 sha1(model+state+questions) 命中的确定性回放, 重跑 N 次
        # 会得到逐字节相同的 N 份答案 —— 稳定性必然 100%, 那是回放的性质,
        # 不是模型的性质。报上去会让人误以为"模型很稳", 比不报更糟。
        print("[bench] ⚠️ --replay 是确定性回放, 稳定性无意义 → 强制回到 1 轮。")
        print("[bench]    要测模型噪声请用 --live --repeat N。")
        repeat = 1

    # 守卫之后再报轮数: 这个数是仪表的一部分, 印出来的必须是真跑的次数
    print(f"[bench] 载入 {len(cases)} 条金标, 模式={mode}, 判定侧轮数={repeat}")

    check = self_check(cases)
    if not check["ok"]:
        print("[bench] ⚠️ 金标集自检未通过:")
        for p in check["problems"]:
            print(f"    {p}")
    print(f"[bench] questions 合法: {check['questions_wellformed']}, "
          f"criteria 覆盖闭集: {check['criteria_covers_closed_set']}")

    runs: list[list[dict]] = []
    if args.live or args.replay:
        # --replay 必须真离线: 否则 fixture 缺失时会静默发出计费请求,
        # 且混入实时模型输出, 让回放结果与录制时的基线不可比
        force_offline = (mode == "replay")
        for i in range(repeat):
            print(f"[bench] 判定侧 第 {i + 1}/{repeat} 轮 "
                  f"({'强制离线' if force_offline else '实时调用'}) ...")
            runs.append(run_decision_side(cases, run=i, force_offline=force_offline))
    decision_rows = runs[0] if runs else None

    baseline_rows = None
    if not args.no_baseline and (args.live or args.replay):
        print("[bench] 跑 LLM 对照组 (需 LLM_API_KEY)...")
        baseline_rows = run_llm_baseline(cases)

    report = build_report(
        mode, cases, decision_rows, baseline_rows,
        runs=runs or None, n_boot=args.bootstrap,
    )
    print_report(report)

    if decision_rows:
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = REPORT_DIR / f"judgment_bench_{stamp}.json"
        path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\n[bench] 报告已落盘: {path}")
        print("[bench] ⭐ 归档 model + 日期 —— preview 模型无版本号可钉, 这是漂移基线。")


if __name__ == "__main__":
    main()
