"""
================================================================
模块名: app/settings_store.py
作用: 运行时开关的 KV 存储（app_settings 表）+ TTL 内存缓存。
      Super-agent 四机制（watchdog / trigger / speculative / context_budget）
      的「页面可手动关闭」能力全部经由这里（specs/super-agent-alignment-spec.md §2）。
级别: Super-agent 架构对齐 批次 1
对应 SPEC: specs/super-agent-alignment-spec.md
对应测试: tests/tasks/test_settings_store.py

设计思路:
  1. 为什么不直接用 env 配置（像 TASK_SCHEDULER_ENABLED 那样）?
     → 用户硬性要求「页面上可手动关闭」。env 改配置要重启进程, 页面上
       只能"展示"开关状态而切不动 —— 那是假开关。运行时开关 = KV 表 +
       admin API + TTL 缓存, 改完最多一个缓存窗口生效, 不必重启。
  2. 为什么要有键名白名单?
     → PUT /api/settings/{key} 若接受任意 key, "运行时配置"就变成
       "可写任意配置"的隐藏注入面。白名单 = config.SUPER_AGENT_SWITCH_KEYS,
       不在表里的键写入一律拒绝（返回 False, 由 API 层回 400/404）。
  3. 为什么读走 TTL 缓存还要每次保证表存在?
     → 每次查库前 ensure_schema() 是幂等的（先例: repo.employee_task_stats /
       queue 巡检入口 —— "不该要求调用方先建表"）。全新库上第一个 GET
       就能返回全 False 的默认开关集, 而不是 "no such table" 被上层吞成
       "全员关闭也说不清是算出来的还是崩出来的"。
  4. 缓存为什么按键失效而不是整表失效?
     → set_switch 只改一个键, 精确失效避免把并发读到的其他键快照一并扔掉。
       TTL 窗口内的短暂不一致在单进程 SQLite 上可接受（spec §9 已知限制）。

运行方式: 无独立入口; 由 app/api/settings.py 与各机制挂钩点调用。

⭐⭐ 内部键(internal.*): 机制自用的运行时状态(巡检心跳 / 投机判据计数)
  也住这张表 —— 见下方 INTERNAL_KEY_PREFIX 的说明。内部键**不是开关**:
  用户 PUT /api/settings/{key} 只认白名单 ⇒ 碰不到它们。
================================================================
"""

from __future__ import annotations

import sqlite3
import time

from app.config import settings

# TTL 缓存: key -> (monotonic 戳, bool 值)。模块级单例（单进程语义, spec §9）。
_CACHE: dict[str, tuple[float, bool]] = {}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
)
"""


def _conn() -> sqlite3.Connection:
    """⚠️ settings.SQLITE_PATH 必须在调用时解析（repo._conn 同款纪律）:
    模块导入期取快照会让 conftest 的隔离守卫改不到它, 测试直写生产库。"""
    return sqlite3.connect(settings.SQLITE_PATH)


def _now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


def ensure_schema() -> None:
    conn = _conn()
    try:
        conn.executescript(_SCHEMA)
        conn.commit()
    finally:
        conn.close()


def _cache() -> dict[str, tuple[float, bool]]:
    return _CACHE


def invalidate_switch_cache(key: str | None = None) -> None:
    """失效缓存。key=None 清全部（测试隔离用）。"""
    cache = _cache()
    if key is None:
        cache.clear()
    else:
        cache.pop(key, None)


def _parse_bool(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "on", "yes")


def is_switch_enabled(key: str) -> bool:
    """读开关。白名单外的键**恒 False**（不抛异常 —— 机制挂钩点拿它当
    布尔闸门, 一个未知键不应该炸主链路; 白名单校验是写路径的职责）。"""
    if key not in settings.SUPER_AGENT_SWITCH_KEYS:
        return False
    cache = _cache()
    hit = cache.get(key)
    ttl = settings.SETTINGS_CACHE_TTL_SECONDS
    if hit is not None and (time.monotonic() - hit[0]) < ttl:
        return hit[1]
    ensure_schema()
    conn = _conn()
    try:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    value = _parse_bool(row[0]) if row else settings.SUPER_AGENT_SWITCH_DEFAULTS.get(key, False)
    cache[key] = (time.monotonic(), value)
    return value


def set_switch(key: str, value: bool) -> bool:
    """写开关。键不在白名单 → False（调用方据此回 400）; 成功 → True。"""
    if key not in settings.SUPER_AGENT_SWITCH_KEYS:
        return False
    ensure_schema()
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO app_settings(key, value, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (key, "true" if value else "false", _now()),
        )
        conn.commit()
    finally:
        conn.close()
    invalidate_switch_cache(key)
    return True


def get_all_switches() -> dict[str, bool]:
    """全量读（管理页开关区用）。缺行回落默认值。"""
    result = dict(settings.SUPER_AGENT_SWITCH_DEFAULTS)
    ensure_schema()
    conn = _conn()
    try:
        rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
    finally:
        conn.close()
    for key, raw in rows:
        if key in result:
            result[key] = _parse_bool(raw)
    return result


#: 内部键前缀 —— 机制自用的运行时状态(巡检心跳 / 投机判据计数)走这张表,
#: 但**绝不**与用户可写的开关混为一谈。
INTERNAL_KEY_PREFIX = "internal."


def _is_internal_key(key: str) -> bool:
    """内部键必须带前缀 —— 否则它可能与某个开关键同名, 两套语义抢一行。"""
    return bool(key) and key.startswith(INTERNAL_KEY_PREFIX)


def set_internal_value(key: str, value: str) -> bool:
    """写内部键。键没有 internal. 前缀 ⇒ False（调用方据此判定「写错了」）。

    ⚠️ **故意不走开关白名单**: 白名单管的是「用户能写什么」, 内部键由代码
    自己写。少了这道前缀校验, 一个手滑的键名就会覆盖某个开关的值。
    """
    if not _is_internal_key(key):
        return False
    ensure_schema()
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO app_settings(key, value, updated_at) VALUES(?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (key, value, _now()),
        )
        conn.commit()
    finally:
        conn.close()
    return True


def get_internal_value(key: str) -> str:
    """读内部键。取不到 ⇒ 空串（不是 None —— 调用方只判「有没有」）。"""
    if not _is_internal_key(key):
        return ""
    ensure_schema()
    conn = _conn()
    try:
        row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    finally:
        conn.close()
    return str(row[0]) if row else ""


def reset_for_tests() -> None:
    """清缓存 + 清表。仅供测试（conftest 隔离后每个用例自己兜底）。"""
    invalidate_switch_cache()
    ensure_schema()
    conn = _conn()
    try:
        conn.execute("DELETE FROM app_settings")
        conn.commit()
    finally:
        conn.close()
