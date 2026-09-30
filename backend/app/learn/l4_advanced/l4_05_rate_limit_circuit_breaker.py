"""
================================================================
模块名: l4_05_rate_limit_circuit_breaker.py
作用: L4.05 限流熔断 — 教学演示 (真实实现见 app/utils/resilience.py)
级别: L4 高阶生产
对应 SPEC: Q5.2 生产级工程优化 / 限流 / 熔断 / 超时控制
对应面试题: 令牌桶算法;熔断器模式;CLOSED/OPEN/HALF_OPEN 状态机
对比课程: L0 utils/resilience.py(生产实现) / L3.07 LoopProtection(单次循环防护)

设计思路:
  1. 限流(令牌桶):
     → 容量 = 突发流量上限
     → refill_rate = 持续流量上限
     → 桶空 → 拒绝(快速失败,避免雪崩)
  2. 熔断器(Circuit Breaker):
     → CLOSED: 正常通过
     → OPEN: 连续失败达到阈值,直接拒绝
     → HALF_OPEN: 等待 recovery_timeout,允许探测请求
     → 探测成功 → CLOSED;失败 → OPEN
  3. 为什么需要熔断:
     → 服务持续失败时,熔断避免无效请求浪费资源
     → 给下游服务恢复时间
     → 避免请求堆积导致雪崩
  4. 状态机转换:
     CLOSED →(连续失败 ≥ threshold)→ OPEN
     OPEN →(等待 recovery_timeout)→ HALF_OPEN
     HALF_OPEN →(探测成功)→ CLOSED
     HALF_OPEN →(探测失败)→ OPEN

⭐ 本模块现在 import 的就是生产代码 (app/utils/resilience.py):
  L0 的判定模型客户端 (app/utils/decision_client.py) 直接用同一份实现限流熔断,
  所以这里演示的行为 = 生产行为, 不存在"教学里能跑、生产里是另一套"的偏差。
  反过来 L0 不能 import app/learn/* — AGENTS.md 架构边界明写 L0 独立于 L 层,
  所以实现放 L0 中立的 utils/, 教学层反向引用。

LangChain/LangGraph 抽象映射:
  - LangChain 没有官方限流/熔断抽象
  - 生产可用 resilience4j / pybreaker 库
  - 判定模型的 1200 RPM 配额由 TokenBucket 守护 (限流而非成本才是瓶颈)
================================================================

运行方式:
  python -m app.learn.l4_advanced.l4_05_rate_limit_circuit_breaker
"""

# 教学层反向引用 L0 的生产实现 — 公开 API 保持不变, 现有测试无需修改
from app.utils.resilience import CircuitBreaker, TokenBucket, call_with_protection

__all__ = ["TokenBucket", "CircuitBreaker", "call_with_protection"]


if __name__ == "__main__":
    print("=" * 60)
    print("L4.05 限流熔断 演示 (实现来自 app/utils/resilience.py)")
    print("=" * 60)

    print("\n[1] TokenBucket(令牌桶限流):")
    bucket = TokenBucket(capacity=3, refill_rate=0.5)
    for i in range(5):
        print(f"  请求 {i+1}: {'通过' if bucket.allow() else '拒绝'}")

    print("\n[2] CircuitBreaker(熔断器):")
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=1.0)
    print(f"  初始状态: {cb.state}")
    for _ in range(3):
        cb.record_failure()
    print(f"  3 次失败后: {cb.state}")
    import time

    time.sleep(1.1)
    print(f"  等待 {cb.recovery_timeout}s 后: {cb.state}(HALF_OPEN)")
