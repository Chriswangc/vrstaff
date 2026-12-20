"""M19：按用户名 + 来源 IP 的进程内登录令牌桶（15 分钟 5 次）。"""

from __future__ import annotations

import time
from collections import defaultdict, deque

_attempts: dict[str, deque[float]] = defaultdict(deque)
WINDOW_SECONDS = 15 * 60
LIMIT = 5


def check_login_rate(username: str, ip: str) -> bool:
    key = f"{username.strip().lower()}|{ip}"
    now = time.monotonic()
    bucket = _attempts[key]
    while bucket and now - bucket[0] >= WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= LIMIT:
        return False
    bucket.append(now)
    return True


def reset_rate_limits() -> None:
    _attempts.clear()
