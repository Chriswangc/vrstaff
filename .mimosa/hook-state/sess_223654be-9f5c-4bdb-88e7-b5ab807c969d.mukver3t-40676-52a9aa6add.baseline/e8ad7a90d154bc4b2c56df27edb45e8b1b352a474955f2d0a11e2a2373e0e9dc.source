"""
================================================================
模块名: tests/learn_l4/test_l4_05_circuit_breaker.py
作用: L4.05 限流熔断测试
级别: L4 单元测试
对应 SPEC: TDD 测试规范 — L4.05 seam
================================================================
"""

import pytest
import asyncio


class TestTokenBucket:
    """Seam 1: TokenBucket"""

    def test_allows_request_within_capacity(self):
        """RED → GREEN: 容量内的请求应通过"""
        from app.learn.l4_advanced.l4_05_rate_limit_circuit_breaker import (
            TokenBucket,
        )

        bucket = TokenBucket(capacity=5, refill_rate=1)
        assert bucket.allow() is True

    def test_denies_when_empty(self):
        """桶空时应拒绝"""
        from app.learn.l4_advanced.l4_05_rate_limit_circuit_breaker import (
            TokenBucket,
        )

        bucket = TokenBucket(capacity=1, refill_rate=0)
        bucket.allow()  # 消耗唯一令牌
        assert bucket.allow() is False


class TestCircuitBreaker:
    """Seam 1: CircuitBreaker"""

    def test_state_transitions(self):
        """连续失败后状态应从 CLOSED → OPEN"""
        from app.learn.l4_advanced.l4_05_rate_limit_circuit_breaker import (
            CircuitBreaker,
        )

        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=10)
        assert cb.state == "CLOSED"

        # 模拟连续失败 3 次
        for _ in range(3):
            cb.record_failure()

        assert cb.state == "OPEN"

    def test_recovers_after_timeout(self):
        """OPEN 状态经过 recovery_timeout 后应转为 HALF_OPEN"""
        from app.learn.l4_advanced.l4_05_rate_limit_circuit_breaker import (
            CircuitBreaker,
        )

        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.01)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == "OPEN"

        import time
        time.sleep(0.02)
        # 触发 state 检查
        cb.allow_request()
        assert cb.state in ("HALF_OPEN", "CLOSED")


class TestCallWithProtection:
    """Seam 2: call_with_protection(coro)"""

    def test_returns_result_on_success(self):
        """正常返回结果"""
        from app.learn.l4_advanced.l4_05_rate_limit_circuit_breaker import (
            call_with_protection,
        )

        async def success():
            return "ok"

        result = asyncio.run(call_with_protection(success()))
        assert result == "ok"