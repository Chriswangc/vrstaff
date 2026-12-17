"""
================================================================
模块名: app/storage/tx.py
作用: 显式事务与连接上下文（业务侧唯一的数据库出入口）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §关键语义 —— 事务从 sqlite3 隐式改为 PG 显式
设计思路:
  1. 为什么必须有"显式事务"这一层?
     → sqlite3 的隐式事务（Python 3.12 前的 autocommit 行为 + 显式 commit()）
       让人很容易写出"忘了 commit"或"两个写操作不在同一事务"。
       而本项目有一条**硬不变量**:
       "任务事件与状态迁移必须在同一个事务里"（app/agent/tasks/repo.py 的模块 docstring）。
       在 PG 上, autocommit=False 时 psycopg3 仍然只在语句边界隐式开事务,
       事务边界必须由**代码**显式圈出来 ⇒ 这一层就是那个"圈"。
  2. 为什么同时提供 connection()（不开事务块）?
     → 只读查询不该开事务块（PG 里一个只读事务会持有快照, 妨碍 vacuum）。
       读走 connection(), 读写走 transaction()。
  3. 为什么不做成装饰器?
     → 装饰器隐藏了事务边界, 而这个项目要**看得见**边界在哪
       （审计与事故复盘都靠这个）。with 语句让边界在代码里一目了然。
抽象映射:
  with transaction() as cur:  ≈  sqlite3: conn = connect(); cur = conn.cursor(); ...; conn.commit()
运行方式:
  from app.storage import transaction
  with transaction() as cur:
      cur.execute("UPDATE tasks SET status=%s WHERE task_id=%s AND status=%s", ...)
      if cur.rowcount != 1:
          raise RuntimeError("状态迁移冲突")
================================================================
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from psycopg import Connection, Cursor

from app.storage.pool import get_pool


@contextmanager
def connection() -> Iterator[Connection]:
    """借一条连接（**不开**事务块）—— 只读查询用。

    ⚠️ 退出时连接归还池; 若块内抛异常, 连接会被丢弃而不是带脏状态归还
       （psycopg_pool 的默认行为: 出错的连接走 reset 后才复用）。
    """
    with get_pool().connection() as conn:
        yield conn


@contextmanager
def transaction() -> Iterator[Cursor]:
    """显式事务: 连接 + 事务块 + 游标。

    - 正常退出 ⇒ 提交（pool.connection() 的上下文在无异常时 commit）。
    - 抛异常 ⇒ 回滚, 异常继续向上抛（**不吞**）。
    - 嵌套 transaction() ⇒ psycopg3 内部用 savepoint, 语义与 sqlite3 不同
      （sqlite3 不支持嵌套事务）⇒ 本项目**不要**嵌套, 一层事务写完再开下一层。
    """
    with get_pool().connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                yield cur
