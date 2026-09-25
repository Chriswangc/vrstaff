"""
================================================================
模块名: l4_05_rate_limit_circuit_breaker.py
作用: L4.05 限流熔断 — 令牌桶 + CircuitBreaker
级别: L4 高阶生产
对应 SPEC: Q5.2 生产级工程优化 / 限流 / 熔断 / 超时控制
对应面试题: 令牌桶算法;熔断器模式;CLOSED/OPEN/HALF_OPEN 状态机
对比课程: L0 graph_rag.py(无熔断) / L3.07 LoopProtection(单次循环防护)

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

LangChain/LangGraph 抽象映射:
  - 本模块自实现熔断器(简化版)
  - 生产可用 resilience4j / pybreaker / circuitbreaker 库
  - LangChain 没有官方熔断器抽象
================================================================
"""

import asyncio
import time
from typing import Any, Coroutine


# ============================================================
# Public API(Seam 1: TokenBucket)
# ============================================================

class TokenBucket:
    """令牌桶限流器"""

    def __init__(self, capacity: int = 10, refill_rate: float = 1.0):
        """
        Args:
            capacity: 桶容量(突发上限)
            refill_rate: 每秒补充令牌数(持续上限)
        """
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.tokens = capacity
        self.last_refill = time.time()

    def allow(self) -> bool:
        """检查是否允许通过"""
        now = time.time()
        # 补充令牌
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
        self.last_refill = now

        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


# ============================================================
# Public API(Seam 1: CircuitBreaker)
# ============================================================

class CircuitBreaker:
    """
    熔断器状态机:CLOSED / OPEN / HALF_OPEN

    状态转换:
      CLOSED → OPEN: 连续失败 >= failure_threshold
      OPEN → HALF_OPEN: 等待 recovery_timeout
      HALF_OPEN → CLOSED: 探测请求成功
      HALF_OPEN → OPEN: 探测请求失败
    """

    def __init__(self, failure_threshold: int = 5, recovery_timeout: float = 30.0):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.state = "CLOSED"
        self.failures = 0
        self.last_failure_time = 0.0

    def record_failure(self):
        """记录一次失败"""
        self.failures += 1
        self.last_failure_time = time.time()
        if self.state == "CLOSED" and self.failures >= self.failure_threshold:
            self.state = "OPEN"

    def record_success(self):
        """记录一次成功"""
        if self.state in ("HALF_OPEN", "OPEN"):
            self.state = "CLOSED"
            self.failures = 0

    def allow_request(self) -> bool:
        """检查是否允许请求"""
        if self.state == "CLOSED":
            return True
        elif self.state == "OPEN":
            # 等待 recovery_timeout 后转为 HALF_OPEN
            if (time.time() - self.last_failure_time) >= self.recovery_timeout:
                self.state = "HALF_OPEN"
                return True
            return False
        else:  # HALF_OPEN
            return True


# ============================================================
# Public API(Seam 2: call_with_protection)
# ============================================================

async def call_with_protection(coro: Coroutine, timeout: float = 30.0) -> Any:
    """
    带超时保护的协程调用

    Args:
        coro: 协程
        timeout: 超时时间(秒)

    Returns:
        协程结果

    Raises:
        asyncio.TimeoutError: 超时
    """
    return await asyncio.wait_for(coro, timeout=timeout)


if __name__ == "__main__":
    print("=" * 60)
    print("L4.05 限流熔断 演示")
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
    time.sleep(1.1)
    print(f"  等待 {cb.recovery_timeout}s 后: {cb.state}(HALF_OPEN)")