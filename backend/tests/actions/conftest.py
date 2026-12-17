"""
================================================================
conftest.py —— 动作总线测试的**按进程**隔离（切片 5.3）
================================================================
为什么本目录要自带一层隔离:
  全局 conftest 的隔离手段是"所有测试连**同一个**测试库
  (`<生产库名>_test`) + 每个用例前 TRUNCATE 业务表"。
  那套机制在**单进程**跑测试时是对的; 但本机上有多个迁移者**并行**跑
  各自的套件 ⇒ 他们的"每个用例前清一次表"会把**别人刚写进去的行**清掉
  (实测症状: insert_action 刚返回 id, 紧接着 get_action 读回来是 None;
   会话域同一形态的症状是 "User not found")。

  ⇒ 本目录改用**按进程**的独立库: 库名带进程号 ⇒
    · 本目录的用例彼此隔离 ✅
    · 与并行跑的其它套件**互不干扰** ✅
    · 全局机制仍然照常工作（它清的是"当前 DSN 指向的库",
      而这里把 DSN 指向了自己的库 ⇒ 清的是自己的库）✅

⚠️ 为什么夹具是**会话级**:
  全局 conftest 的 `_reset_pg_data` 是**每个用例**的 autouse fixture;
  若 DSN 只在函数级夹具里改, 全局清表就已经打到共享库上了。
  ⇒ 会话级夹具在**任何函数级夹具之前**把 DSN 指到本进程的库 ⇒
    从第一个用例起, 全局清表清的也是自己的库。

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

#: 动作总线落脚的表（任务域七张 + 运行时开关表）。
#:
#: ⚠️ app_settings 也要清: 总线读 `super_agent.watchdog` 开关来决定
#:   幂等键的命名空间（app/agent/actions/bus.py::_idempotency_scope_task_id）
#:   ⇒ 上一条用例留下的开关值会让下一条用例的键算错。
_TASK_TABLES = (
    "tasks",
    "task_events",
    "task_actions",
    "task_approvals",
    "task_queue",
    "app_settings",
    "ops.verification_events",
)

#: 本进程专属的测试库名（带进程号 ⇒ 并行跑也不会撞）。
_DB_NAME = f"vrstaff_test_actions_{os.getpid()}"


def _dsn_for_db(base_dsn: str, db_name: str) -> str:
    """把 DSN 里的库名换成 db_name（连接参数原样保留）。"""
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(base_dsn)
    return urlunsplit(parts._replace(path=f"/{db_name}"))


def _admin_dsn_for(base_dsn: str) -> str:
    """管理库 DSN（建/删库必须在**别的库**上做 —— PG 不许删自己连着的库）。"""
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(base_dsn)
    return urlunsplit(parts._replace(path="/postgres"))


def settings_pg_dsn() -> str:
    from app.config import settings

    return settings.PG_DSN


def set_settings_pg_dsn(value: str) -> None:
    from app import config as _config

    _config.settings.PG_DSN = value


def _truncate_action_tables(dsn: str) -> None:
    """清空动作域的表（含自增序列复位）。"""
    tables = ", ".join(_TASK_TABLES)
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {tables} RESTART IDENTITY")  # noqa: S608 - 常量表名


@pytest.fixture(scope="session", autouse=True)
def _pg_actions_test_db() -> str:
    """建本进程的测试库 + 用 Alembic 建 schema, 并把 PG_DSN 指过去。"""
    base_dsn = settings_pg_dsn()
    test_dsn = _dsn_for_db(base_dsn, _DB_NAME)

    # ① 建库（CREATE DATABASE 不能跑在事务里 ⇒ autocommit）
    with psycopg.connect(_admin_dsn_for(base_dsn), autocommit=True) as conn:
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
        try:
            with psycopg.connect(_admin_dsn_for(base_dsn), autocommit=True) as conn:
                conn.execute(f'DROP DATABASE IF EXISTS "{_DB_NAME}" WITH (FORCE)')
        except Exception as exc:  # noqa: BLE001 —— 删库失败不该让整轮测试算红
            print(f"[tests] ⚠️ 删测试库 {_DB_NAME} 失败（{type(exc).__name__}: {exc}）")


@pytest.fixture(autouse=True)
def _isolate_action_tables(_pg_actions_test_db):
    """每个用例: 确认连接池指向本进程的库, 并清空动作域的表。"""
    # ⚠️ 环境变量 + settings 对象**双写**:
    #   环境变量管"之后新建的 settings 实例"（全局 conftest 会清 sys.modules）,
    #   settings 对象管"当前这一批实例"。
    os.environ["PG_DSN"] = _pg_actions_test_db
    set_settings_pg_dsn(_pg_actions_test_db)

    _truncate_action_tables(_pg_actions_test_db)
    yield
    _truncate_action_tables(_pg_actions_test_db)
    try:
        from app.storage import pool as _pool

        _pool.close_pools()
    except Exception:  # noqa: BLE001 —— 收尾不该盖掉用例本身的失败
        pass
