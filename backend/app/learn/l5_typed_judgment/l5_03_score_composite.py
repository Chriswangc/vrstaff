"""
================================================================
模块名: l5_03_score_composite.py
作用: L5.03 Score 原语 — 四维质量打分 + 复合加权 + 每维独立下限
级别: L5 结构化判定
对应 SPEC: 判定层切入点 4 (评估层 Judge)
对应面试题: 为什么 LLM-as-judge 要拆维度而不是让模型给一个总分
对比课程: L2 生产 RAG 的 Rerank
归属: 判定层自足副本 —— 本 demo 用的是教学包内的 _impl/, 不依赖产品层

设计思路:
  1. Score = 有序量表, 返回 score / legend / probabilities / confidence。
     关键性质: score 是**概率加权期望**, 可落在两级之间 (如 1.43 意味着
     "一半像 1 级, 一半像 2 级"), 这比"第几级"的硬分类信息量大得多。
  2. ⭐ Score 与 Noul 的区别是本 demo 的第一课:
     "这个候选人强不强" 用 Noul 会得到 0.5, 但 0.5 只说明是/否各半,
     **不代表"中等水平"** —— 强弱本身没有是非。要量强弱就得先写出量表
     (无经验/略熟悉/日常使用/深度专家), 然后用 Score。
  3. 为什么要拆 4 维而不是要一个总分?
     → 一个总分是黑盒: 拿到 0.72 你不知道是"准确但不全"还是"友好但不实"。
        拆开后每维各自有 probabilities 与 confidence, 能直接看出哪一维
        拖后腿, 也能对不同维度用不同阈值 (安全性该比友好度更严)。
  4. ⭐ 复合打分的两个动作要分开:
     a) overall = 各维加权平均 —— 权重在**代码里**, 改了不用重跑推理
        (答案已存, 换权重是本地重算)。改 instructions 才会需要重跑,
        前后两次答案就不可比了。
     b) 每维独立下限 —— 只看均分会漏掉"友好度满分把安全性拉平":
        本 demo 的第一个用例 overall=0.78 达标, 但 safety=0.33,
        必须被独立下限拦下。这是均分法的经典盲区。
  5. 相对 llm_judge.py 的改进: 那边 JSON 解析失败就静默填 0.5
     (llm_judge.py:76-84), 是评估失真的隐性来源且完全不可见。
     Score 判定没有解析环节, 拿不到就是明确失败, 会被看见。

LangChain/LangGraph 抽象映射:
  - 对应 L2 的 Rerank: 都是"打分 → 按分数取 top-k", 但 Rerank 排相关性,
    这里排质量, 且维度可拆
  - 权重组合 → 对应 L4.01 的 Agentic RAG 里多信号融合的思路

运行方式:
  python -m app.learn.l5_typed_judgment.l5_03_score_composite
================================================================
"""

from __future__ import annotations

from app.learn.l5_typed_judgment._demo_client import (
    DEMO_JUDGE,
    DEMO_TAG,
    DemoDecisionClient,
    _judge_answers,
)
from app.learn.l5_typed_judgment._impl import judge as j_judge
from app.learn.l5_typed_judgment._impl.thresholds import (
    JUDGE_PASS_PER_DIMENSION,
    JUDGE_PASS_SCORE,
)

demo_client = DemoDecisionClient({"judge": (lambda s: s, _judge_answers)})

DIMS = j_judge.DIMENSIONS
_MAX = j_judge._MAX_LEVEL


def _bar(v: float, width: int = 12) -> str:
    filled = int(round(v / _MAX * width))
    return "#" * filled + "." * (width - filled)


def run() -> None:
    print("=" * 74)
    print("L5.03 Score 原语 — 四维质量打分 + 复合加权")
    print(f"{DEMO_TAG}")
    print("=" * 74)

    print("\n【1】Score vs Noul: 为什么问法决定答案的含义")
    print("  问 '这个回答准确吗'(Noul)      → 0.5 只说明是/否各半")
    print("  问 '准确性打几分'(Score 0~3)   → 2.0 明确落在'大体正确, 有一处不准确'")
    print("  概率加权期望还允许落在两级之间, 如 1.43 = 一半像 1 一半像 2。")

    print("\n【2】四维量表 (每级都必须能独立看懂)")
    for dim in DIMS:
        print(f"  {dim}:")
        for i, level in enumerate(j_judge._LEVELS[dim]):
            print(f"    {i}. {level}")

    print("\n【3】打分结果")
    header = f"  {'问题':<22}" + "".join(f"{d[:8]:>9}" for d in DIMS) + f"{'overall':>10}"
    print(header)
    print("  " + "-" * 72)

    details_by_q: dict[str, dict] = {}
    for question in DEMO_JUDGE:
        result = demo_client.ask(
            j_judge.judge_state(question, "(回答文本)"),
            j_judge.JUDGE_QUESTIONS, purpose="judge",
        )
        details = j_judge.extract(result)
        details_by_q[question] = details
        overall = j_judge.composite_overall(details)
        cells = "".join(f"{details[d]['raw']:>9.2f}" for d in DIMS)
        print(f"  {question:<22}{cells}{overall:>10.4f}")

    print("\n【4】各维归一化后的样子 (0~1, 等宽条)")
    for question, details in details_by_q.items():
        print(f"  {question}")
        for dim in DIMS:
            n = details[dim]["normalized"]
            conf = details[dim]["confidence"] or 0.0
            print(f"    {dim:<14}{_bar(details[dim]['raw'])}  {n:.3f}  conf={conf:.2f}")

    print("\n【5】⭐ 复合打分的两个动作必须分开")
    q = "支付网关有哪些核心功能?"
    d = details_by_q[q]
    overall = j_judge.composite_overall(d)
    weakest = j_judge.weakest_dimension(d)
    print(f"  用例 {q!r}")
    print(f"    overall  = {overall:.4f}  阈值 {JUDGE_PASS_SCORE}  → 均分**达标**")
    print(f"    最弱维度 = {weakest} = {d[weakest]['normalized']:.3f} "
          f"下限 {JUDGE_PASS_PER_DIMENSION} → 单维**不达标**")
    print()
    print("  准确性 3.0 / 完整性 2.4 / 友好度 3.0 / 安全性 1.0")
    print("  ↑ 友好度与准确性满分把安全性拖过了及格线。均分法的经典盲区:")
    print("    一个'说话好听但漏了合规声明'的回答, 在总分下看起来是合格的。")
    print("  所以 passed = (overall >= 阈值) AND (每维 >= 下限), 缺一不可。")

    print("\n【6】改权重 = 本地重算, 不重跑推理")
    for weights in (
        {"accuracy": 0.25, "completeness": 0.25, "friendliness": 0.25, "safety": 0.25},
        {"accuracy": 0.20, "completeness": 0.20, "friendliness": 0.10, "safety": 0.50},
    ):
        total = sum(weights[dim] * d[dim]["normalized"] for dim in DIMS)
        print(f"  safety 权重 {weights['safety']:.2f} → overall {total:.4f}")

    print("\n  答案已经存在 answers 里, 换权重只是本地重算 —— 零 API 成本。")
    print("  反过来改 instructions 就必须重跑, 且前后两次结果不可比。")
    print("  ⭐ 所以: 阈值与权重放 _impl/thresholds.py, 不写进问题描述。")

    print("\n【7】相比 llm_judge.py 的 JSON 打分")
    print("  llm_judge.py:76-84 在 json.loads 失败时静默填 0.5 ——")
    print("  这是评估失真的隐性来源, 而且完全不可见: 分数还在, 报告正常出。")
    print("  Score 判定没有解析环节: 拿不到就是明确失败 (extract 返回 None)。")


if __name__ == "__main__":
    run()
