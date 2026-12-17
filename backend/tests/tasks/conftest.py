"""
================================================================
conftest.py —— 任务域测试的**按进程**隔离（切片 5.3）
================================================================
为什么本目录要自带一层隔离:
  全局 conftest 的隔离手段是"所有测试连**同一个**测试库
  (`<生产库名>_test`) + 每个用例前 TRUNCATE 业务表"。
  那套机制在**单进程**跑测试时是对的; 但本机上有多个迁移者**并行**跑
  各自的套件 ⇒ 他们的"每个用例前清一次表"会把**别人刚写进去的行**清掉
  (实测症状: insert_action 刚返回 id, 紧接着 get_action 读回来是 None)。

  ⇒ 本目录改用**按进程**的独立库: 库名带进程号 ⇒
    · 本目录的用例彼此隔离 ✅
    · 与并行跑的其它套件**互不干扰** ✅
    · 全局机制仍然照常工作（它清的是"当前 DSN 指向的库",
      而这里把 DSN 指向了自己的库 ⇒ 清的是自己的库）✅

⚠️ 为什么在**模块导入期**改环境变量（而不是在 fixture 里）:
  全局 conftest 的 `_reset_pg_data` 是**每个用例**的 autouse fixture,
  它在目录级 fixture 之前跑 ⇒ 若只在 fixture 里改 DSN, 全局清表就已经
  打到共享库上了。模块导入期改 ⇒ 从第一个用例起, 全局清表也是清自己的库。

⚠️ 为什么每个用例后还要关连接池:
  全局 conftest 每个用例前后会清空 sys.modules 里的 app.* ⇒
  app.storage.pool 整个被丢掉, 而池里的连接还攥在 PG 那边 ⇒
  不关的话几百个用例会一路把 max_connections 撑爆。
================================================================
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest

_BACKEND_ROOT = Path(__file__).resolve().parents[2]

#: 任务域的五张表（Alembic 基线 0001_baseline 建；`org_facts` / `workflows`
#: 已随 S1/S4 清账在 0004_equipment_ops 里 DROP ⇒ 不再列入）。
#: ⚠️ 只清任务域: users / app_settings 等由全局机制（tests/_pg_truncation.py）
#:   按"参考数据 + 用例数据"的口径统一管, 本文件不重复发明口径。
_TASK_TABLES = (
    "tasks",
    "task_events",
    "task_actions",
    "task_approvals",
    "task_queue",
)


def _dsn_for_db(base_dsn: str, db_name: str) -> str:
    """把 DSN 里的库名换成 db_name（连接参数原样保留）。"""
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(base_dsn)
    return urlunsplit(parts._replace(path=f"/{db_name}"))


def _base_dsn() -> str:
    """生产 DSN（**不是**全局 conftest 换过的测试 DSN）。"""
    from app.config import settings

    return settings.PG_DSN


#: 本进程专属的测试库名（带进程号 ⇒ 并行跑也不会撞）。
_DB_NAME = f"vrstaff_test_tasks_{os.getpid()}"


def _truncate_task_tables(dsn: str) -> None:
    """清空任务域七张表（含自增序列复位）。"""
    tables = ", ".join(_TASK_TABLES)
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {tables} RESTART IDENTITY")  # noqa: S608 - 常量表名


@pytest.fixture(scope="session")
def _pg_task_test_db() -> str:
    """建本进程的测试库 + 用 Alembic 建 schema, 返回测试库 DSN。"""
    base_dsn = _base_dsn()
    test_dsn = _dsn_for_db(base_dsn, _DB_NAME)

    # ① 建库（CREATE DATABASE 不能跑在事务里 ⇒ autocommit）
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (_DB_NAME,)
        ).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{_DB_NAME}"')

    # ② 用 Alembic 建 schema —— 真相源 = backend/alembic/versions/0001_baseline.py
    from alembic import command
    from alembic.config import Config

    previous = settings_pg_dsn()
    set_settings_pg_dsn(test_dsn)
    try:
        cfg = Config(str(_BACKEND_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(_BACKEND_ROOT / "alembic"))
        command.upgrade(cfg, "head")
    finally:
        set_settings_pg_dsn(previous)

    # ③ 从这里起, 整个进程都指向本进程的库 ⇒ 全局 conftest 的"每用例清表"
    #    清的也是这个库（而不是与别人共享的那个）。
    os.environ["PG_DSN"] = test_dsn

    try:
        yield test_dsn
    finally:
        with psycopg.connect(base_dsn, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{_DB_NAME}" WITH (FORCE)')


def settings_pg_dsn() -> str:
    from app.config import settings

    return settings.PG_DSN


def set_settings_pg_dsn(value: str) -> None:
    from app import config as _config

    _config.settings.PG_DSN = value


@pytest.fixture(autouse=True)
def _isolate_task_tables(_pg_task_test_db):
    """每个用例: 确认连接池指向本进程的库, 并清空任务域表。"""
    # ⚠️ 环境变量 + settings 对象**双写**:
    #   环境变量管"之后新建的 settings 实例"（全局 conftest 会清 sys.modules）,
    #   settings 对象管"当前这一批实例"。
    os.environ["PG_DSN"] = _pg_task_test_db
    set_settings_pg_dsn(_pg_task_test_db)

    _truncate_task_tables(_pg_task_test_db)
    yield
    _truncate_task_tables(_pg_task_test_db)
    try:
        from app.storage import pool as _pool

        _pool.close_pools()
    except Exception:  # noqa: BLE001 —— 收尾不该盖掉用例本身的失败
        pass
