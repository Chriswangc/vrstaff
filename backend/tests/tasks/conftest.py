"""
================================================================
conftest.py —— 任务域测试的 PostgreSQL 隔离（切片 5.3）
================================================================
为什么需要这个文件:
  切片 5.3 把任务域的存储底座从"每个用例一个 SQLite 文件"换成**单库
  PostgreSQL** ⇒ 用例之间不再天然隔离（大家共用同一个库）⇒ 计数类断言
  （"库里恰好 2 条任务"）会被别的用例留下的行污染。

本文件提供两层隔离:
  ① 会话级: 建一个**专用测试库**（库名带进程号）, 用 Alembic 建出与生产
     同构的 schema, 再把连接池指过去。
     ⭐ 为什么用"独立库"而不是"独立 schema": 同库并行迁移的同事仍在
     public schema 上干活 —— 独立库对他们**零干扰**（共享工作区里
     互相清表是最容易踩的坑）。
     ⭐ schema 由 Alembic 建（不是手写 DDL）⇒ 测试库与生产库**同构**,
     列名/类型对不上就会立刻炸, 而不是"测试库能跑、生产库炸"。
  ② 用例级: 每个用例前后 TRUNCATE 任务域七张表 ⇒ 用例之间彻底隔离。

⚠️ 为什么不改 backend/tests/conftest.py: 那是全局文件, 多个迁移者同时
   在改（共享工作区）⇒ 本目录自带的 conftest 只作用于 tests/tasks,
   不影响别的目录的用例。

⚠️ 为什么用环境变量注入 PG_DSN（而不是改 settings 对象）:
   全局 conftest 每个用例前后会**清空 sys.modules 里的 app.*** ⇒ 下一
   个用例重新 import app.config 时会拿到**全新的 settings 实例** ⇒ 打在
   settings 对象上的补丁会随旧实例一起消失。环境变量是唯一跨实例生效的
   注入点（pydantic-settings: 环境变量优先于 .env）。
================================================================
"""

from __future__ import annotations

import os
from pathlib import Path

import psycopg
import pytest

_BACKEND_ROOT = Path(__file__).resolve().parents[2]

#: 任务域的七张表（Alembic 基线 0001_baseline 建的）—— 每个用例前后清空。
#: ⚠️ 只清任务域: app_settings / users 等表由别的模块（settings_store /
#:   admin）自己管, 且它们目前还在 SQLite 侧, 与本文件无关。
_TASK_TABLES = (
    "tasks",
    "task_events",
    "task_actions",
    "task_approvals",
    "task_queue",
    "org_facts",
    "workflows",
)


def _dsn_for_db(base_dsn: str, db_name: str) -> str:
    """把 DSN 里的库名换成 db_name（连接参数原样保留）。"""
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(base_dsn)
    return urlunsplit(parts._replace(path=f"/{db_name}"))


def _truncate_task_tables(dsn: str) -> None:
    """清空任务域七张表（含自增序列复位）。"""
    tables = ", ".join(_TASK_TABLES)
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {tables} RESTART IDENTITY")  # noqa: S608 - 常量表名


@pytest.fixture(scope="session")
def _pg_task_test_db() -> str:
    """建专用测试库 + 用 Alembic 建 schema, 返回测试库 DSN。"""
    from app.config import settings

    base_dsn = settings.PG_DSN
    db_name = f"vrstaff_test_tasks_{os.getpid()}"
    test_dsn = _dsn_for_db(base_dsn, db_name)

    # ① 建库（CREATE DATABASE 不能跑在事务里 ⇒ autocommit）
    with psycopg.connect(base_dsn, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (db_name,)
        ).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{db_name}"')

    # ② 用 Alembic 建 schema —— 真相源 = backend/alembic/versions/0001_baseline.py
    from alembic import command
    from alembic.config import Config

    previous = settings.PG_DSN
    settings.PG_DSN = test_dsn
    try:
        cfg = Config(str(_BACKEND_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(_BACKEND_ROOT / "alembic"))
        command.upgrade(cfg, "head")
    finally:
        settings.PG_DSN = previous

    try:
        yield test_dsn
    finally:
        # ③ 收尾: 删掉测试库。FORCE 会踢掉残留连接（池可能还攥着连接）。
        with psycopg.connect(base_dsn, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')


@pytest.fixture(autouse=True)
def _isolate_task_tables(monkeypatch, _pg_task_test_db):
    """每个用例: 把连接池指到测试库, 并清空任务域表。"""
    # ⚠️ 环境变量注入: 全局 conftest 会清 sys.modules ⇒ settings 实例会被重建,
    #   只有环境变量能跨实例生效（pydantic-settings: env 优先于 .env）。
    monkeypatch.setenv("PG_DSN", _pg_task_test_db)
    # 当前这一批 app.* 实例上的 settings 也直接改一份（双保险: 已经 import
    # 好的实例不会因为 env 变化而自动更新）。
    from app import config as _config

    _config.settings.PG_DSN = _pg_task_test_db

    _truncate_task_tables(_pg_task_test_db)
    yield
    _truncate_task_tables(_pg_task_test_db)
    # 池在用例之间**必须**关掉: 全局 conftest 清 sys.modules 会把
    # app.storage.pool 整个丢掉, 而池里的连接还攥在 PG 那边 ⇒ 不关的话
    # 几百个用例会一路把 max_connections 撑爆。
    try:
        from app.storage import pool as _pool

        _pool.close_pools()
    except Exception:  # noqa: BLE001 —— 收尾不该盖掉用例本身的失败
        pass
