"""
================================================================
模块名: backend/tests/_conv_pg.py
作用: 会话域测试的 **PostgreSQL 隔离** + 种子助手（切片 5.3）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.3 —— 业务表迁 PG

设计思路:
  1. 为什么需要它?
     → 迁到 PG 之前, 每个用例有一份**独立的临时 SQLite 文件** ⇒ 用例之间
       天然隔离。迁到 PG 之后大家共用同一个库 ⇒ "库里恰好 2 条会话"这类
       计数断言会被别的用例留下的行污染。
     ⇒ 隔离必须**换库**, 而不是换表。
  2. ⭐ 为什么是"**进程专属的独立库**"而不是全局那个测试库?
     → 同库并行迁移的同事仍在同一个库里干活 ⇒ 我们清表就会清掉他们的数据
       （共享工作区里互相清表是最容易踩的坑）。
     ⇒ 独立库对他们**零干扰**；schema 由 Alembic 建 ⇒ 与生产库同构,
       列名/类型对不上会立刻炸, 而不是"测试库能跑、生产库炸"。
     （口径与 tests/tasks/conftest.py 完全一致。）
  3. ⭐ 为什么**不用改 backend/tests/conftest.py**?
     → 那是全局文件, 多个迁移者同时在改（共享工作区）⇒ 本模块自带夹具,
       由各测试文件**显式 import** 进来, 不影响别的目录的用例。
  4. 为什么种子助手直接写 PG 而不走 admin.py?
     → app/api/admin.py 属于别的迁移者的范围（它还在 SQLite 侧）⇒
       借它的连接写出来的用户行**不在** PG 里 ⇒ 鉴权查库时找不到这个人
       ⇒ 列表接口返回空。所以这里直连 PG 建行。
================================================================
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest

_BACKEND_ROOT = Path(__file__).resolve().parents[1]

#: 会话域相关的表（每个用例前后清空）
#:
#: ⚠️ 为什么连 users / user_roles 一起清: 归属判据与权限都查这两张表
#:   ⇒ 上一条用例留下的用户会让"列表里有多少条会话"这类计数失真。
_CONV_TABLES = ("messages", "conversations", "user_roles", "users")


def _dsn_for_db(base_dsn: str, db_name: str) -> str:
    """把 DSN 里的库名换成 db_name（连接参数原样保留）。"""
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(base_dsn)
    return urlunsplit(parts._replace(path=f"/{db_name}"))


def _admin_dsn_for(base_dsn: str) -> str:
    """把 DSN 的库名换成 `postgres`（管理库）—— 用来建/删库。

    ⭐ 为什么删库必须连**别的库**:
      PG 不许「删掉自己正连着的那个库」⇒ 报
      `cannot drop the currently open database`。
      ⇒ DROP 语句必须在**管理库**连接上执行。
    """
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(base_dsn)
    return urlunsplit(parts._replace(path="/postgres"))


def _truncate_conv_tables(dsn: str) -> None:
    """清空会话域四张表（含自增序列复位）。"""
    tables = ", ".join(_CONV_TABLES)
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")  # noqa: S608 - 常量表名


@pytest.fixture(scope="session")
def conv_pg_dsn() -> str:
    """建**进程专属**的测试库 + 用 Alembic 建 schema, 返回该库的 DSN。"""
    from app.config import settings

    base_dsn = settings.PG_DSN
    db_name = f"vrstaff_test_conv_{os.getpid()}"
    test_dsn = _dsn_for_db(base_dsn, db_name)

    # ① 建库（CREATE DATABASE 不能跑在事务里 ⇒ autocommit）
    #    ⚠️ 连**管理库**建：base_dsn 指向的库万一还没建，连不上就没法建库了。
    with psycopg.connect(_admin_dsn_for(base_dsn), autocommit=True) as conn:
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
        #    ⚠️ 必须在**管理库**连接上删（PG 不许删自己正连着的库）。
        try:
            with psycopg.connect(_admin_dsn_for(base_dsn), autocommit=True) as conn:
                conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        except Exception as exc:  # noqa: BLE001 —— 删库失败不该让整轮测试算红
            print(f"[tests] ⚠️ 删测试库 {db_name} 失败（{type(exc).__name__}: {exc}）")


@pytest.fixture(autouse=True)
def _isolate_conv_pg(monkeypatch, conv_pg_dsn):
    """每个用例: 把连接池指到进程专属测试库, 并清空会话域表。

    ⚠️ 环境变量注入: 全局 conftest 每个用例前后会**清空 sys.modules 里的 app.***
      ⇒ 下一次 import app.config 会拿到**全新的 settings 实例** ⇒ 打在
      settings 对象上的补丁会随旧实例一起消失。环境变量是唯一跨实例生效的
      注入点（pydantic-settings: 环境变量优先于 .env）。
    """
    monkeypatch.setenv("PG_DSN", conv_pg_dsn)
    # 当前这一批 app.* 实例上的 settings 也直接改一份（双保险: 已经 import
    # 好的实例不会因为 env 变化而自动更新）。
    from app import config as _config

    _config.settings.PG_DSN = conv_pg_dsn

    _truncate_conv_tables(conv_pg_dsn)
    yield
    _truncate_conv_tables(conv_pg_dsn)
    # 池在用例之间**必须**关掉: 全局 conftest 清 sys.modules 会把
    # app.storage.pool 整个丢掉, 而池里的连接还攥在 PG 那边 ⇒ 不关的话
    # 几百个用例会一路把 max_connections 撑爆。
    try:
        from app.storage import pool as _pool

        _pool.close_pools()
    except Exception:  # noqa: BLE001 —— 收尾不该盖掉用例本身的失败
        pass


# ============================================================
# 种子助手
# ============================================================


def _utc_iso(value: str) -> str:
    """把"不带时区"的时间文本补上 UTC 偏移。

    ⚠️ 为什么: PG 的 timestamptz 按**会话时区**解释不带时区的文本 ⇒
      同一批种子数据的相对顺序仍然正确（口径一致）, 但补上偏移后
      "写进去的值"与"读出来的值"是同一个绝对时刻 ⇒ 断言不会随
      PG 容器时区设置而漂移。
    """
    text = value.strip()
    if text.endswith("Z") or "+" in text[10:] or text[10:].count("-") > 0:
        return text
    return f"{text}+00:00"


def seed_user(username: str, roles: list[str]) -> str:
    """建用户行并返回 id（**直连 PG**）。

    ⚠️ 必须同时写 user_roles: 权限来自查库（app/api/deps.py → get_user_roles）,
      **不看 JWT 里的 roles** ⇒ 只建 users 行的话 short_roles=[] ⇒
      admin 也拿不到 user:read:any ⇒ 列表返回空。
    ⚠️ must_change_password 在 PG 里是 **boolean** ⇒ 必须写 False（写 0 会被拒）。
    """
    from app.storage import dbx

    uid = f"user_{uuid.uuid4().hex[:12]}"
    now = "2026-01-01T00:00:00+00:00"
    conn = dbx.connect()
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, "
            "status, team_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'active', ?, ?, ?)",
            (uid, username, "x", False, "team_default", now, now),
        )
        for role_id in roles:
            conn.execute(
                "INSERT OR IGNORE INTO user_roles (user_id, role_id) VALUES (?, ?)",
                (uid, role_id),
            )
        conn.commit()
    finally:
        conn.close()
    return uid


def seed_conv(
    cid: str,
    title: str,
    user_id: str | None,
    updated_at: str | None = None,
    pending: bool = False,
) -> None:
    """造一条会话行（并按需改 updated_at / pending_interrupt）。

    ⚠️ pending_interrupt 在 PG 里是 **boolean** ⇒ 写侧必须写 True/False。
    """
    from app.api.conversation import ensure_conversation, get_db

    ensure_conversation(cid, title, user_id=user_id)
    conn = get_db()
    try:
        if updated_at is None:
            conn.execute(
                "UPDATE conversations SET pending_interrupt=? WHERE id=?",
                (bool(pending), cid),
            )
        else:
            conn.execute(
                "UPDATE conversations SET updated_at=?, pending_interrupt=? WHERE id=?",
                (_utc_iso(updated_at), bool(pending), cid),
            )
        conn.commit()
    finally:
        conn.close()
