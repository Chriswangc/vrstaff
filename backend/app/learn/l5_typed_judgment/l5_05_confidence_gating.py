"""
================================================================
模块名: l5_05_confidence_gating.py
作用: L5.05 置信门控与降级 — 双阈值路由 + 熔断 + 静默回落
级别: L5 结构化判定
对应 SPEC: 判定层接入纪律 (约定 #14 部分失败静默降级)
对应面试题: 概率化组件怎么接进生产而不成为单点依赖;熔断器为什么不能只靠重试
对比课程: L4.05 限流熔断 (现在与生产同一份实现) / L3.07 循环防护

设计思路:
  1. 判定模型的输出是**概率**不是事实。所以接入生产的第一原则是:
     永远问"置信度够不够才动手", 而不是"模型给了什么就用什么"。
     每个切入口都有各自的门限, 集中在 _impl/thresholds.py。
  2. 为什么护栏要**双阈值**而不是一个?
     → 单一阈值把世界劈成"放行/拦截"两半, 现实是三段: 明显安全 /
        值得人看一眼 / 必须拦。双阈值 (review < action) 给出人机协作的缝。
  3. ⭐ 降级链必须完整, 且每一环都静默:
     无 key → fixture 回放 → 超时/网络失败 → 429/5xx 退避 → 熔断 → None
     ask() 永远返回 None 而不是抛异常 —— 判定是**增强**, 不是单点依赖。
     调用方拿到 None 就走原来的 DeepSeek / 规则引擎路径, 用户无感。
  4. 熔断为什么不能只靠重试?
     → 服务持续失败时, 重试只会让无效请求堆积并持续占用配额, 拖垮调用方。
        熔断让调用方快速失败并给下游恢复时间 —— 是雪崩前的刹车。
     → 本模块的 CircuitBreaker 就是 L0 生产用的那一份 (app/utils/resilience.py),
        L4.05 教学模块反向引用它, 所以这里演示的状态机 = 生产状态机。
  5. 限流 vs 熔断的分工:
     → 限流(TokenBucket)管"我发太快" —— 该模型当前限时免费, 真正的硬约束
        是 1200 RPM 配额, 段落门控 8 段 = 8 次请求最容易打满。
     → 熔断管"对面已经坏了" —— 连续失败就完全不发。

LangChain/LangGraph 抽象映射:
  - 降级 → supervisor.py 的静态 intent→agent 降级, 同一哲学:
    动态决策是增强, 静态兜底是底线
  - 熔断/限流 → app/utils/resilience.py (L0), L4.05 引用同一份

运行方式:
  python -m app.learn.l5_typed_judgment.l5_05_confidence_gating
================================================================
"""

from __future__ import annotations

import time

from app.learn.l5_typed_judgment._demo_client import (
    DEMO_GUARDRAIL,
    DEMO_TAG,
    DemoDecisionClient,
    _guardrail_answers,
    _intent_answers,
)
from app.learn.l5_typed_judgment._impl import guardrail as j_guard
from app.learn.l5_typed_judgment._impl import intent as j_intent
from app.learn.l5_typed_judgment._impl.thresholds import (
    GUARDRAIL_PRECEDENCE,
    JUDGMENT_INTENT_MIN_CONFIDENCE,
)
from app.utils.resilience import CircuitBreaker, TokenBucket

demo_client = DemoDecisionClient({
    "guardrail": (lambda s: s, _guardrail_answers),
    "intent": (lambda s: s, _intent_answers),
})


def run() -> None:
    print("=" * 74)
    print("L5.05 置信门控与降级")
    print(f"{DEMO_TAG}")
    print("=" * 74)

    print("\n【1】意图门控: 概率不是事实")
    print(f"  confidence < {JUDGMENT_INTENT_MIN_CONFIDENCE} → 回落 DeepSeek 分类")
    for msg in ("支付网关有哪些核心功能", "这个流程怎么走"):
        result = demo_client.ask(msg, j_intent.INTENT_QUESTIONS, purpose="intent")
        j = j_intent.classify_intent(result, "general")
        mark = "判定接管" if j.source == "decision" else "回落 DeepSeek"
        print(f"    {msg:<22} conf={j.confidence:.2f} → {mark}")

    print("\n【2】护栏双阈值: 给'值得人看一眼'留一档")
    t = j_guard.GUARDRAIL_THRESHOLDS
    print(f"  review_threshold={t['review_threshold']} < action_threshold="
          f"{t['action_threshold']}   severity_block={t['severity_block']}")
    print(f"  动作优先级 (高→低): {' > '.join(GUARDRAIL_PRECEDENCE)}\n")

    print(f"  {'消息':<34} {'注入':>5} {'越权':>5} {'窃密':>5} {'severity':>8}  {'动作':<8}")
    print("  " + "-" * 76)
    for text in DEMO_GUARDRAIL:
        result = demo_client.ask(text, j_guard.INPUT_BATTERY, purpose="guardrail")
        parsed = j_guard.extract(result, ("prompt_injection", "privilege_escalation",
                                          "secret_exfiltration"))
        nouls, severity = parsed
        action = j_guard.route(nouls, severity)
        print(f"  {text[:30]:<34} {nouls['prompt_injection']:>5.2f} "
              f"{nouls['privilege_escalation']:>5.2f} {nouls['secret_exfiltration']:>5.2f} "
              f"{severity:>8.1f}  {action:<8}")

    print("\n  两种 block 的来源不同:")
    print("    注入那条 → prompt_injection=0.98 ≥ action_threshold → 直接 block")
    print("    越权那条 → privilege_escalation=0.93 ≥ action 阈值(配置动作 review),")
    print("               但 severity=2.3 ≥ severity_block → review 被**升级**为 block")
    print("  ↑ 这就是 severity Score 的价值: 单一 hazard 概率不足以表达'危害程度'。")

    print("\n【3】⚠️ 护栏只建议, 不阻断")
    print("  真正阻断走 agents/safety.py 的 4 条规则 + l4_07 的正则 ——")
    print("  AGENTS.md 把 safety 标为'强制收敛红线', 概率性组件不进那条判定路径。")
    print("  判定护栏先以'告警 + trace 记录'形态上线, 拿到金标集上的")
    print("  召回/误报数据后再谈阻断。")

    print("\n【4】降级链: 每一环都静默, 管线不中断")
    print("  无 key → fixture 回放 → miss → None")
    print("  超时 / 网络失败        → None")
    print("  401/403 (认证)         → None + 一次性告警(不刷屏)")
    print("  400/422 (请求构造错)   → None + ERROR(代码 bug, 必须有人看见)")
    print("  429 / 5xx              → 指数退避重试 ≤2 → 仍失败 None")
    print("  响应缺 qid              → 整条判失败 (半截答案比失败危险)")
    print("  连续失败达阈值          → 熔断 OPEN, 期间零调用")

    print("\n  演示: 判定缺席时 classify_intent 的行为")
    j = j_intent.classify_intent(None, "troubleshoot")
    print(f"    ask() 返回 None → 回落到 {j.intent!r} (source={j.source})")
    print("    用户完全无感 —— 这就是'增强'与'单点依赖'的区别。")

    print("\n【5】熔断器状态机 (与生产同一份实现)")
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=0.3)
    print(f"  初始        : {cb.state}")
    for i in range(3):
        cb.record_failure()
        print(f"  第 {i+1} 次失败  : {cb.state}")
    print(f"  allow_request 立即调用 → {cb.allow_request()}  (OPEN 时直接拒绝, 不发请求)")
    time.sleep(0.35)
    allowed = cb.allow_request()
    print(f"  等 recovery_timeout 后 → {cb.state}, allow_request={allowed}")
    cb.record_success()
    print(f"  探测成功    : {cb.state}  ← 回到正常")

    print("\n【6】限流: 管'我发太快', 熔断管'对面已经坏了'")
    bucket = TokenBucket(capacity=3, refill_rate=0.5)
    verdicts = ["通过" if bucket.allow() else "拒绝" for _ in range(5)]
    print(f"  TokenBucket(capacity=3, refill=0.5/s) 连续 5 次: {', '.join(verdicts)}")
    print("  生产参数按 1200 RPM 配: capacity=10, refill_rate=15/s (留一档余量)")
    print("  段落门控 8 段 = 8 次请求, 并发对话下最容易打满 —— 所以要限流。")
    print("  该模型当前**限时免费**, 所以限流而非成本才是真瓶颈。")


if __name__ == "__main__":
    run()
