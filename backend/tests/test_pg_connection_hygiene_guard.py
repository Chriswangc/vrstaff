"""
================================================================
守卫: PostgreSQL 连接**不许开了不还**（切片 5.5 的 PG 等价物）
================================================================
目标: `app/storage/dbx.py` 里凡是**从池里取连接**的代码，都必须**把连接还回去**。

⭐ 为什么要有这条守卫（性质没变，只是换了介质）
-------------------------------------------------------
SQLite 时代的原形态（`tests/test_sqlite_connection_hygiene_guard.py`，
已随 SQLite 退役而删除）守的是：
  `app/modules/conversation/router.py::_ConnMgr.ensure_db()` 的**两条路径**
  （首次 / 已初始化后再调）各自开出来的连接**必须都已经关闭**。
  ⇒ 2026-12-08 实测挖到的真缺陷：`ensure_db()` 在 `_initialized` 为真时
    **提前 return 却不关连接** ⇒ 第一次调用看不出来，第二次之后每次都漏
    ⇒ 后果是 Windows 上文件被锁（临时库删不掉）+ 生产级句柄泄漏。

⭐ PG 时代的**等价性质**（形态换了，性质没换）：
  · 「连接」不再是一个文件句柄，而是**池里的一条连接**；
  · 「忘了 close」的后果从"文件被锁"变成"**连接被占住不放**"
    ⇒ 池被抽干 ⇒ PG 报 `sorry, too many clients already`
    （本仓已实测踩过：池建在会被 `sys.modules` 清理的模块里 ⇒
      每个用例建一个新池、旧池没人关 ⇒ 批量跑就打满 max_connections）;
  · 「建表」不再是业务模块的职责（schema 归 Alembic）⇒
    `ensure_db()` 已退化成空操作 ⇒ **那条守卫的落点整体消失**，
    性质只能迁到存储层（`app/storage/dbx.py`）。

判据：
  **R1** 行为判据：取 N 条连接又关掉 ⇒ **必须都还回池**
      （池的 `pool_available` 必须回到取用前的水平 + N）。
      ⚠️ 为什么用"池的可用数"而不是"连接对象的状态"：
        适配层把连接包了一层，外部看不到底层连接 ⇒ 池的账本是唯一事实。
  **R2** 行为判据：`with dbx.connect() as conn:` —— 正常退出**提交**
      （行必须落库，新连接看得见）、异常退出**回滚**（行必须看不见）。
      ⇒ 这条守的是 PG 时代最容易被忽略的那半：`autocommit=False` 下
        **忘了 commit ⇒ 数据不落库**，而异常退出若不 rollback，
        池里那条连接会带着**未结束的事务**回到池中 ⇒ 下一个用它的人
        被卷进别人的事务。
  **R3** 静态兜底：`Connection.close()` 必须真的**把连接还给池**
      （`putconn`）⇒ 任何新增的 early return 都逃不掉。
  **R4** 反向自检（canary）：把 `close()` 换成"不归还"的替身 ⇒
      R1 的检测器**必须报出泄漏** —— 否则 R1 恒绿（那就不是守卫，是许愿）。

⚠️ 这些用例必须能**变红**才算有效守卫：
  · 把 `close()` 里的 `putconn` 去掉 ⇒ R1 红、R3 红；
  · 把 `__exit__` 的 commit 去掉 ⇒ R2 红；
  · 把 `__exit__` 的 rollback 去掉 ⇒ R2 红。
（变异清单登记在 `scripts/dev/verify_e2e_catches_regressions.py`；
  本文件自带 R4 canary，可在不跑变异清单的前提下自证 R1 不是许愿。）
"""

from __future__ import annotations

import ast
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
DBX_PATH = BACKEND_ROOT / "app" / "storage" / "dbx.py"


# ============================================================
# 工具：池的账本 + 泄漏检测器
# ============================================================


def _available() -> int:
    """池里**当前空闲**的连接数（池的账本 = 唯一事实）。"""
    from app.storage.pool import get_pool

    return int(get_pool().get_stats().get("pool_available", 0))


def _take_and_close(n: int = 3):
    """取 n 条连接又关掉 ⇒ 返回 (没还回池的条数, 这些连接对象)。

    ⚠️ 口径：`| 空闲数 |` 在"取用期间"掉了几条，"关掉之后"就该涨回几条。
      少涨的条数 = 泄漏条数。
    """
    from app.storage import dbx

    conns = [dbx.connect() for _ in range(n)]
    held = _available()
    for conn in conns:
        conn.close()
    after = _available()
    return (held + n) - after, conns


def _leak_count(n: int = 3) -> int:
    """取 n 条连接又关掉 ⇒ 返回**没还回池**的条数（0 = 没漏）。"""
    leaked, _conns = _take_and_close(n)
    return leaked


# ============================================================
# R1: 连接必须还回池
# ============================================================


def test_closing_a_connection_returns_it_to_the_pool():
    """⭐ 本守卫最重要的一条: 关掉的连接必须回到池里。"""
    leaked = _leak_count(3)
    assert leaked == 0, (
        f"有 {leaked} 条连接没还回池 ⇒ 池会被抽干 ⇒ "
        "PG 报 'sorry, too many clients already'（本仓已实测踩过）"
    )


def test_connection_manager_connections_also_return_to_the_pool():
    """⭐ 连接管理器（`app.modules.conversation.router`）取的连接也一样要还。

    ⚠️ 为什么单独一条: 它是**业务代码最常用的取连接入口**
      （会话 / 消息 / 文档全都走它）⇒ 它漏了 = 全仓漏。
    """
    from app.modules.conversation import router as conv

    conns = [conv.get_db() for _ in range(3)]
    held = _available()
    for conn in conns:
        conn.close()
    after = _available()
    leaked = (held + 3) - after
    assert leaked == 0, f"连接管理器有 {leaked} 条连接没还回池"


# ============================================================
# R2: 事务边界（提交 / 回滚）
# ============================================================


def test_context_manager_commits_on_normal_exit():
    """正常退出必须**提交** ⇒ 行落库, 新连接看得见。

    ⚠️ PG 的池默认 `autocommit=False` ⇒ 不提交 = 数据不落库，
      而**没有任何报错**（这正是 SQLite 时代被隐式事务掩盖的老坑）。
    """
    from app.storage import dbx

    probe_id = "conn_hygiene_commit_probe"
    with dbx.connect() as conn:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (probe_id, "提交探针", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
        )

    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT id FROM conversations WHERE id = ?", (probe_id,)
        ).fetchone()
        assert row is not None, (
            "`with` 块正常退出后行没落库 ⇒ 没提交 ⇒ "
            "业务代码以为存住了，其实全丢了"
        )
    finally:
        conn.close()


def test_context_manager_rolls_back_on_exception():
    """异常退出必须**回滚** ⇒ 行不可见。

    ⚠️ 为什么这条比"看起来像好事"更重要: 池里同一条连接会被下一个
      使用者复用 ⇒ 不回滚 = 带着未结束的事务回池 ⇒ 下一个请求被
      卷进别人的事务（读到不该看到的行 / 提交了不该提交的东西）。
    """
    from app.storage import dbx

    probe_id = "conn_hygiene_rollback_probe"

    class _Boom(RuntimeError):
        pass

    try:
        with dbx.connect() as conn:
            conn.execute(
                "INSERT INTO conversations (id, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (probe_id, "回滚探针", "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"),
            )
            raise _Boom("故意炸")
    except _Boom:
        pass

    conn = dbx.connect()
    try:
        row = conn.execute(
            "SELECT id FROM conversations WHERE id = ?", (probe_id,)
        ).fetchone()
        assert row is None, (
            "异常退出后行还在 ⇒ 没回滚 ⇒ 连接带着未结束的事务回到池里"
        )
    finally:
        conn.close()


# ============================================================
# R3: 静态兜底 —— close() 必须真的 putconn
# ============================================================


def test_close_puts_the_connection_back_to_the_pool():
    """静态兜底: `Connection.close()` 必须调用 `putconn`。

    ⭐ 为什么不能只靠 R1（行为）：行为判据只覆盖**今天这条路径**；
      明天有人加一条 early return（或把 close 改成只标记 `_closed`）
      ⇒ R1 可能只在特定调用顺序下才红 ⇒ 「真的归还」这条**结构性**约束
      才是兜底。
    """
    tree = ast.parse(DBX_PATH.read_text(encoding="utf-8"))
    func = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Connection":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "close":
                    func = item
    assert func is not None, "app/storage/dbx.py 里找不到 `Connection.close`（文件被改了？）"

    calls_putconn = any(
        isinstance(sub, ast.Call)
        and isinstance(sub.func, ast.Attribute)
        and sub.func.attr == "putconn"
        for sub in ast.walk(func)
    )
    assert calls_putconn, (
        "`Connection.close()` 没有把连接还给池（putconn）⇒ "
        "每开一条连接就少一条 ⇒ 池迟早被抽干"
    )


# ============================================================
# R4: 反向自检（canary）—— R1 必须能报出泄漏
# ============================================================


def test_leak_detector_can_go_red(monkeypatch):
    """canary: 把 `close()` 换成"不归还"的替身 ⇒ 检测器必须报出泄漏。

    ⚠️ 这一条是**给守卫自己看的**：没有它, R1 可能因为夹具失效而恒绿
      （那不是守卫，是许愿）。
    """
    from app.storage import dbx

    original = dbx.Connection.close

    def _broken_close(self):  # type: ignore[no-untyped-def]
        """只标记关闭, **不归还池**（= 2026-12-08 那条缺陷在 PG 时代的形状）。"""
        self._closed = True

    monkeypatch.setattr(dbx.Connection, "close", _broken_close)
    leaked, conns = _take_and_close(3)
    assert leaked == 3, (
        f"把 close 换成不归还的替身后，检测器只报出 {leaked} 条泄漏（应为 3）"
        f" ⇒ R1 的检测器失效 ⇒ R1 恒绿"
    )
    # 还原（monkeypatch 结束时会还原，但这里显式还原 ⇒ 泄漏的连接尽早回池）
    monkeypatch.setattr(dbx.Connection, "close", original)
    # ⚠️ canary 故意漏了 3 条连接 ⇒ 必须手工还回池，否则整个测试会话
    #   的池少 3 条槽位（后面别的用例会莫名其妙地拿到更小的池）。
    from app.storage.pool import get_pool

    pool = get_pool()
    for conn in conns:
        try:
            pool.putconn(conn._pg)
        except Exception:  # noqa: BLE001 —— 归还失败不该让 canary 失败
            pass
