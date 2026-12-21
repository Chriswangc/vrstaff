"""M19：按用户名 + 来源 IP 的进程内登录令牌桶（15 分钟 5 次）。"""

from __future__ import annotations

import time
from collections import defaultdict, deque

_attempts: dict[str, deque[float]] = defaultdict(deque)
WINDOW_SECONDS = 15 * 60
LIMIT = 5
#: ⭐ 2026-12-21 评审修复: 桶表超过该上限时清扫过期键, 防止任意用户名撑爆进程内存。
_MAX_BUCKETS = 10_000


def _prune(now: float) -> None:
    stale = [
        key for key, bucket in _attempts.items() if not bucket or now - bucket[-1] >= WINDOW_SECONDS
    ]
    for key in stale:
        del _attempts[key]


def check_login_rate(username: str, ip: str) -> bool:
    key = f"{username.strip().lower()}|{ip}"
    now = time.monotonic()
    if len(_attempts) > _MAX_BUCKETS:
        _prune(now)
    bucket = _attempts[key]
    while bucket and now - bucket[0] >= WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= LIMIT:
        return False
    bucket.append(now)
    return True


def reset_rate_limits() -> None:
    _attempts.clear()
