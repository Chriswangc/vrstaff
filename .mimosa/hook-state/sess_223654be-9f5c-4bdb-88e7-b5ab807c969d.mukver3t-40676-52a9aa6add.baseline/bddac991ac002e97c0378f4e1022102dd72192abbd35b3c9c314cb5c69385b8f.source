"""
时间工具: 统一的 UTC ISO8601 格式.
所有写 SQLite timestamp 的模块都用这个, 避免格式不一致 (本地时区 / naive datetime / 缺 timezone).
"""
from datetime import UTC, datetime


def now_iso() -> str:
    """当前 UTC 时间, ISO8601 字符串 (例: 2026-09-20T10:00:00+00:00).

    用于:
      - SQLite 时间戳字段 (created_at / updated_at)
      - 对话消息 / 用户 / 角色 / 团队 / 文档元数据
    """
    return datetime.now(UTC).isoformat()


def now_naive() -> str:
    """兼容老代码: UTC 但不带 timezone 标记. 用于历史表 (如 conversation.messages)."""
    return datetime.utcnow().isoformat()
