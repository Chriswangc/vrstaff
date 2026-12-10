"""
================================================================
模块名: test_trace_retention_guard.py
作用: trace 保留期必须有独立开关, 且不误删
级别: L0 守卫 (审计整改 B-4)
================================================================

缺陷 (2026-10-22, 缺陷 B-4):

    agent_traces 是**纯增长表** —— 一次对话写十几行 (节点 + LLM + 工具),
    而 /api/traces 的聚合还要按时间窗扫它。此前没有任何保留期,
    库会随使用量线性膨胀, 且越旧的行越没人看。

⭐ 本守卫锁四件事:
    1. 保留期**默认开** (TRACE_RETENTION_ENABLED=True);
    2. 保留期**独立于 TASK_SCHEDULER_ENABLED** ——
       那个开关默认**关**(演示/测试要确定性), 挂上去等于保留期形同虚设:
       库照旧无限增长, 而配置看上去"已经配过了";
    3. 清理只删**超期**的行, 新行必须留着;
    4. days<=0 **拒绝执行** —— 参数写错就等于清空整个可观测历史,
       这类误删不可逆, 必须在入口挡住, 而不是靠调用方自觉。
"""

import inspect
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from app.config import settings
from app.observability.tracer import purge_traces_older_than

# ⭐ 切片 5.5: `trace_db` 夹具**统一由 `tests/conftest.py` 提供**
#   (每次用例前后 TRUNCATE agent_traces) ⇒ 本文件**不得**再定义一份。


def _seed(run_id: str, created_at: str) -> None:
    """写一条 span，created_at 传**带时区的 ISO 字符串**（PG timestamptz）。

    ⚠️ 为什么必须带时区: PG 的 timestamptz 会把裸字符串按**会话时区**解释 ⇒
       同一串字面量在不同机器上落到不同时刻 ⇒ "旧数据/新数据"的相对关系
       会漂。带时区 ⇒ 时刻唯一确定。
    """
    _insert(run_id, "%s", (created_at,))


def _seed_offset_days(run_id: str, days: int) -> None:
    """写一条 span，时间 = **数据库的** now() ± N 天。

    ⚠️ 为什么用数据库的 now() 而不是客户端算的时刻:
       保留期的判定语句是 `created_at < now() - make_interval(days => N)`
       —— 同一侧都用**数据库**的时钟 ⇒ 客户端与数据库时钟不一致时
       也不会把"刚写的行"误判成超期（那种误判会让用例随机变红）。
    """
    _insert(run_id, "now() + make_interval(days => %s)", (days,))


def _insert(run_id: str, created_at_sql: str, params: tuple) -> None:
    from app.storage import dbx

    conn = dbx.connect()
    try:
        conn.execute(
            "INSERT INTO agent_traces (run_id, thread_id, kind, name, duration_ms,"
            " status, tokens_in, tokens_out, meta, created_at, token_source)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s," + created_at_sql + ",%s)",
            (run_id, "t", "node", "x", 1.0, "ok", None, None, "{}") + params + ("unknown",),
        )
        conn.commit()
    finally:
        conn.close()


def _runs() -> list[str]:
    from app.storage import dbx

    conn = dbx.connect()
    try:
        return [r[0] for r in conn.execute("SELECT run_id FROM agent_traces").fetchall()]
    finally:
        conn.close()


def _count() -> int:
    from app.storage import dbx

    conn = dbx.connect()
    try:
        return conn.execute("SELECT COUNT(*) FROM agent_traces").fetchone()[0]
    finally:
        conn.close()


# ============================================================
# 1. 配置: 默认开 + 独立于任务调度器
# ============================================================

def test_retention_defaults_are_on():
    """默认开、保留 7 天、每小时一轮。"""
    assert settings.TRACE_RETENTION_ENABLED is True, (
        "保留期默认关闭 —— 数据库会无限增长, 而这只是一条运维需求, 不是业务功能"
    )
    assert settings.TRACE_RETENTION_DAYS == 7
    assert settings.TRACE_RETENTION_INTERVAL_SECONDS == 3600


def test_retention_is_independent_of_task_scheduler():
    """
    ⭐ 保留期**不许**挂在 TASK_SCHEDULER_ENABLED 下面。

    那个开关默认关 —— 挂上去等于保留期形同虚设, 而配置看上去"已经配过了"。
    这条断言把"默认关的调度器"与"默认开的保留期"钉在一起: 只要
    TASK_SCHEDULER_ENABLED 是 False, 保留期就必须是 True。
    """
    assert settings.TASK_SCHEDULER_ENABLED is False, (
        "任务调度器默认应关闭 (演示/测试要确定性)"
    )
    assert settings.TRACE_RETENTION_ENABLED is True, (
        "保留期被绑到默认关的调度器上了 —— 等于没有保留期"
    )


def test_main_starts_retention_loop_under_its_own_switch():
    """main.py 的 lifespan 必须**独立**起保留期循环。"""
    import app.main as main_mod

    src = inspect.getsource(main_mod.lifespan)
    assert "settings.TRACE_RETENTION_ENABLED" in src, (
        "lifespan 没有按 TRACE_RETENTION_ENABLED 决定是否起保留期循环"
    )
    assert "_trace_retention_loop()" in src, (
        "lifespan 没有启动 trace 保留期循环"
    )
    # ⭐ 保留期的启动**不许**在调度器的 if 块里
    sched_idx = src.find("if settings.TASK_SCHEDULER_ENABLED:")
    ret_idx = src.find("if settings.TRACE_RETENTION_ENABLED:")
    assert sched_idx != -1 and ret_idx != -1
    assert ret_idx > sched_idx, (
        "保留期循环的启动位置在调度器之后 —— 检查它是不是被包在调度器的 if 里"
    )
    # 关闭时两个任务都要 cancel (否则 asyncio 任务泄漏)
    assert src.count(".cancel()") >= 2, (
        "lifespan 的关闭段只 cancel 了一个任务 —— 另一个会泄漏"
    )


def test_retention_loop_is_a_coroutine():
    """_trace_retention_loop 必须是 async (它是常驻循环)。"""
    import app.main as main_mod

    assert inspect.iscoroutinefunction(main_mod._trace_retention_loop)


# ============================================================
# 2. 清理行为
# ============================================================

def test_purge_deletes_only_expired_rows(trace_db):
    """只删超期的, 新行必须留着。"""
    _seed_offset_days("old", -30)
    _seed_offset_days("new", 30)

    removed = purge_traces_older_than(days=7)
    assert removed == 1, f"应只删 1 行超期数据, 实际 {removed}"

    assert _runs() == ["new"]


def test_purge_keeps_everything_when_nothing_expired(trace_db):
    _seed_offset_days("a", 30)
    _seed_offset_days("b", 30)

    assert purge_traces_older_than(days=7) == 0


def test_purge_refuses_non_positive_days(trace_db):
    """
    ⭐ days<=0 一律拒绝执行。

    0 天的语义是"删掉所有不是今天的数据", 参数写错就等于
    "清空整个可观测历史" —— 不可逆, 所以在入口挡住。
    """
    _seed_offset_days("a", -30)

    assert purge_traces_older_than(days=0) == 0
    assert purge_traces_older_than(days=-1) == 0
    assert purge_traces_older_than(days=None) == 0

    assert _count() == 1, "非正 days 把数据删了 —— 这是不可逆的误删"


def test_purge_on_unavailable_ledger_does_not_raise(trace_db, monkeypatch):
    """账本读不出来时调用不得抛 (清理失败不该影响服务)。

    ⚠️ 切片 5.5：**性质改写**。原来靠"表还没建"（指向一个从没建过表的
    SQLite 文件）触发降级。PG 时代表由 Alembic 建在测试库里 ⇒
    "表不存在"这个前提不成立 ⇒ 改成等价做法: **让连接失败**
    （账本不可达）。守的性质不变: 清理失败**不得**把服务带崩,
    也不得顺手删掉不该删的数据。
    """
    from app.observability import tracer

    def _boom(*_args, **_kwargs):
        raise RuntimeError("账本不可达")

    monkeypatch.setattr(tracer, "dbx", SimpleNamespace(connect=_boom))

    assert purge_traces_older_than(days=7) == 0
