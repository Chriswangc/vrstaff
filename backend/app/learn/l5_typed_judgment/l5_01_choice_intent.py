"""
================================================================
模块名: l5_01_choice_intent.py
作用: L5.01 Choice 原语 — 6 意图闭集分类 + 概率分布与置信门控
级别: L5 结构化判定
对应 SPEC: 判定层切入点 1 (意图分类)
对应面试题: 分类任务上"生成式 LLM 输出 JSON" vs "判定模型直接返回带概率的答案"
对比课程: L1.03 Pydantic 结构化输出
归属: 判定层自足副本 —— 本 demo 用的是教学包内的 _impl/, 不依赖产品层

设计思路:
  1. Choice = 多选一, 返回 choice + probabilities + confidence 三样东西。
     生成式 LLM 只能给你一个字符串, 还得自己解析 JSON、防御非法值;
     判定模型直接给出**完整分布**, 于是"knowledge 0.46 / business 0.47"
     这种"题目本身有歧义"的情况第一次变得可见 —— 而这恰恰是
     knowledge/business 边界判错时最需要的信息。
  2. qid (这里的 "intent") 不发给模型, 只给代码用。所以 instructions 必须
     把问题写完整, 不能靠 qid 传递语义。
  3. confidence 门控才是本 demo 的重点: 判定模型的输出是**概率**不是事实,
     而意图决定整条管线的路由。高置信接管, 低置信回落 —— 这就是
     "判定是增强, 不是单点依赖"。

LangChain/LangGraph 抽象映射:
  - Choice → langchain 的 with_structured_output + Literal, 但判定模型
    额外多给 probabilities 与 confidence, 这是分类置信门控的关键输入
  - 门控回落 → supervisor.py 的静态 intent→agent 降级, 同一哲学

运行方式:
  python -m app.learn.l5_typed_judgment.l5_01_choice_intent
================================================================
"""

from __future__ import annotations

from app.learn.l5_typed_judgment._demo_client import (
    DEMO_INTENTS,
    DEMO_TAG,
    DemoDecisionClient,
    _intent_answers,
)
from app.learn.l5_typed_judgment._impl import intent as j_intent
from app.learn.l5_typed_judgment._impl.thresholds import (
    JUDGMENT_INTENT_HIGH_CONFIDENCE,
    JUDGMENT_INTENT_MIN_CONFIDENCE,
)

# ⭐ 演示用替身 (真实运行请换成
#    app.learn.l5_typed_judgment._impl.decision_client.get_decision_client())
demo_client = DemoDecisionClient({"intent": (lambda s: s, _intent_answers)})


def run() -> None:
    print("=" * 72)
    print("L5.01 Choice 原语 — 6 意图闭集分类")
    print(f"{DEMO_TAG}")
    print("=" * 72)

    print("\n【1】questions 定义 —— 闭集就是 criteria 的 key")
    print(f"  合法意图: {sorted(j_intent.VALID_INTENTS)}")
    for name, desc in j_intent.INTENT_CRITERIA.items():
        print(f"    {name:12s} {desc[:34]}")

    print("\n【2】批量分类 (每条一次请求, 问题内部并行)")
    header = f"  {'查询':<26} {'判定':<12} {'置信':>6}  {'来源':<9} 分布"
    print(header)
    print("  " + "-" * 68)
    for message in DEMO_INTENTS:
        result = demo_client.ask(message, j_intent.INTENT_QUESTIONS, purpose="intent")
        # deepseek_fallback 模拟"DeepSeek 路径会怎么判" —— 这里固定给 general
        j = j_intent.classify_intent(result, "general")
        probs = ", ".join(f"{k[:4]}={v:.2f}" for k, v in sorted(
            j.probabilities.items(), key=lambda kv: -kv[1])[:3])
        mark = "✓" if j.source == "decision" else "↩"
        print(f"  {mark} {message:<24} {j.intent:<12} {j.confidence:>6.2f}  "
              f"{j.source:<9} {probs}")

    print("\n【3】置信门控的三段行为")
    print(f"  confidence >= {JUDGMENT_INTENT_HIGH_CONFIDENCE}  → 判定采信, 直接路由")
    print(f"  {JUDGMENT_INTENT_MIN_CONFIDENCE} <= confidence < {JUDGMENT_INTENT_HIGH_CONFIDENCE}"
          "  → 采信但标记为低置信")
    print(f"  confidence < {JUDGMENT_INTENT_MIN_CONFIDENCE}   → 回落 DeepSeek 分类")

    ambiguous = "这个流程怎么走"
    result = demo_client.ask(ambiguous, j_intent.INTENT_QUESTIONS, purpose="intent")
    raw_choice = result.choice("intent")
    raw_conf = result.confidence("intent")
    j = j_intent.classify_intent(result, "general")
    print(f"\n  边界用例 {ambiguous!r}:")
    print(f"    模型原始判定 : {raw_choice} (confidence={raw_conf:.2f})")
    print(f"    门控后最终值 : {j.intent!r} (source={j.source})")
    print("    ↑ 分布几乎五五开, confidence 0.41 < 门限 0.50, 门控把它挡了回去。")
    print("      生成式 LLM 在这里会**笃定地**输出一个 JSON 结果, 你无从发现它没把握。")

    print("\n【4】越界防御 (协议保证不会发生, 但代码必须防)")
    from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult

    oob = DecisionResult(answers={"intent": {
        "type": "choice", "choice": "HACK", "confidence": 0.99, "probabilities": {}}})
    j_oor = j_intent.classify_intent(oob, "business")
    print(f"  choice='HACK' → 回落为 {j_oor.intent!r} (source={j_oor.source})")
    print("  理由: 非法 intent 会让下游条件边静默走兜底, 故障点离现场很远。")

    print("\n【5】override: 判定与 DeepSeek 意见相左时能否覆盖")
    disagree = j_intent.classify_intent(
        DecisionResult(answers={"intent": {
            "type": "choice", "choice": "business", "confidence": 0.62,
            "probabilities": {"business": 0.66}}}),
        deepseek_fallback="knowledge",
    )
    can = j_intent.should_override_deepseek(disagree, "knowledge")
    print(f"  判定={disagree.intent}(0.62) vs DeepSeek=knowledge → 允许覆盖? {can}")
    print("  理由: 两家意见相左通常意味着这句话本身有歧义, 这时更需要保守。")


if __name__ == "__main__":
    run()
