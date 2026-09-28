"""
================================================================
模块名: resilience.py
作用: 限流 (令牌桶) + 熔断 (CLOSED/OPEN/HALF_OPEN) — 判定模型调用的生产实现
级别: L0 工业基线 (与 kg/queries.py 的 Neo4j 驱动单例同层级的基础设施)

对应 SPEC: Q5.2 生产级工程优化 / 限流 / 熔断 / 超时控制
对应面试题: 令牌桶算法; 熔断器模式; CLOSED/OPEN/HALF_OPEN 状态机
对比课程: L4.05 l4_05_rate_limit_circuit_breaker (教学版, 现在 import 本模块的同一份实现)

设计思路:
  1. 为什么单独抽一层而不是写在 decision_client 里?
     → 限流与熔断是跨服务的通用基础设施 (判定模型、外部知识库、自定义 API 都要用),
        写死在某个客户端里就成了那个客户端的私有实现, 下次要用得再抄一遍。
  2. 为什么 L0 反而放在这里, 而不是在 L4?
     → AGENTS.md 架构边界: L0 独立于 L 层, L 层不互相依赖。若 L0 的判定模型
        直接 import app/learn/l4_*, 就破坏了这条边界。所以实现放 L0 中立的
        utils/, L4.05 教学 demo 改为 import 这一份 —— 教学代码与生产代码同源,
        避免"教学里能跑、生产里是另一套"的经典陷阱。
  3. 熔断为什么必要 (而不是只靠重试)?
     → 服务持续失败时, 重试只会让无效请求堆积并持续占用配额, 拖垮调用方。
        熔断让调用方快速失败并给下游恢复时间, 是雪崩前的刹车。
================================================================
"""

import asyncio
import time
from collections.abc import Coroutine
from typing import Any

# ============================================================
# Public API (Seam 1: TokenBucket)
# ============================================================


class TokenBucket:
    """
    令牌桶限流器

    capacity     = 突发流量上限 (桶大小)
    refill_rate  = 持续流量上限 (每秒补充令牌数)
    """

    def __init__(self, capacity: int = 10, refill_rate: float = 1.0):
        self.capacity = capacity
        self.refill_rate = refill_rate
        self.tokens = float(capacity)
        self.last_refill = time.time()

    def allow(self) -> bool:
        """检查是否允许通过, 并消耗 1 个令牌"""
        now = time.time()
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.refill_rate)
        self.last_refill = now

        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


# ============================================================
# Public API (Seam 1: CircuitBreaker)
# ============================================================


class CircuitBreaker:
    """
    熔断器状态机: CLOSED / OPEN / HALF_OPEN

    状态转换:
      CLOSED   → OPEN       : 连续失败 >= failure_threshold
      OPEN     → HALF_OPEN  : 等待 recovery_timeout
      HALF_OPEN → CLOSED    : 探测请求成功
      HALF_OPEN → OPEN      : 探测请求失败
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
        if self.state == "HALF_OPEN":
            # 探测失败 → 立刻回到 OPEN。
            # ⚠️ 这一支不能省: 只在 CLOSED 下判阈值的话, HALF_OPEN 的探测失败
            #    会把熔断器永久卡在半开态, 之后每个请求都放行到已知的坏服务 ——
            #    熔断形同虚设, 而且比不熔断更危险 (看起来有保护, 实际没有)。
            self.state = "OPEN"
        elif self.state == "CLOSED" and self.failures >= self.failure_threshold:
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
        if self.state == "OPEN":
            # 等待 recovery_timeout 后转 HALF_OPEN, 放一个探测请求
            if (time.time() - self.last_failure_time) >= self.recovery_timeout:
                self.state = "HALF_OPEN"
                return True
            return False
        return True  # HALF_OPEN


# ============================================================
# Public API (Seam 2: call_with_protection)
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
