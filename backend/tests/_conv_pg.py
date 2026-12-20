"""
================================================================
模块名: backend/tests/_conv_pg.py
作用: 会话域测试的 **PostgreSQL 隔离**（进程专属库）+ 种子助手
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.3 —— 业务表迁 PG

设计思路:
  1. ⭐ 为什么要有"**进程专属的库**"?
     → 全局 conftest（切片 5.5）的用例隔离是"每个用例前清空业务表"，
       而**清表是全局动作** ⇒ 共享工作区里并行的另一条测试进程
       会在我 seed 之后、断言之前把 users/conversations **清掉**
       ⇒ 症状是"User not found"这种**与代码无关**的假红
       （实测: 同一批用例单跑绿、与别的进程并行跑红）。
     ⇒ 隔离必须**换库**：进程专属的库 ⇒ 别的进程看不见、也清不掉。
     （口径与 tests/tasks/conftest.py 一致。）
  2. ⭐ 为什么这个夹具是**会话级**的?
     → 夹具的**执行顺序**: 会话级 > 函数级 ⇒ 本夹具先跑 ⇒ 它把
       `PG_DSN` 指到进程专属库之后，**函数级**的全局清表夹具
       （tests/conftest.py::_reset_pg_data）才第一次建连接池
       ⇒ 池从一开始就是连到本进程专属库的。
       ⚠️ 如果换成函数级夹具, 全局清表夹具会**先**建池（连到共享测试库）,
         之后再改 DSN 就**来不及**了（池是进程级单例）⇒ 又变成两个库。
  3. 为什么种子助手**直连 PG** 而不走 admin.py?
     → admin.py 是**别人的模块**（API 层 + 路由 + 业务校验）
       ⇒ 借它的连接写"用户行"会让种子依赖一堆路由层的东西
       ⇒ 这里直接用适配层，最小依赖。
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

#: 固定的时间戳（种子用）—— 与"写本地时间字符串"的旧口径不同，
#: 这里显式带 UTC 偏移 ⇒ PG 的 timestamptz 存的是同一个绝对时刻。
_SEED_TS = "2026-01-01T00:00:00+00:00"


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


@pytest.fixture(scope="session", autouse=True)
def conv_pg_dsn():
    """建**进程专属**的测试库 + 用 Alembic 建 schema, 并把 PG_DSN 指过去。

    ⚠️ 为什么改**环境变量**而不只是改 settings 对象:
      全局 conftest 每个用例前后会清空 sys.modules 里的 app.* ⇒ 下一次
      import app.config 会拿到**全新的 settings 实例** ⇒ 打在 settings 对象上的
      补丁会随旧实例一起消失。环境变量是唯一跨实例生效的注入点
      （pydantic-settings: 环境变量优先于 .env）。
    """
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

    previous_dsn = settings.PG_DSN
    previous_env = os.environ.get("PG_DSN")
    settings.PG_DSN = test_dsn
    os.environ["PG_DSN"] = test_dsn
    try:
        cfg = Config(str(_BACKEND_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(_BACKEND_ROOT / "alembic"))
        command.upgrade(cfg, "head")
    finally:
        settings.PG_DSN = previous_dsn

    try:
        yield test_dsn
    finally:
        # ③ 复位环境变量 + 删掉测试库。FORCE 会踢掉残留连接（池可能还攥着连接）。
        #    ⚠️ 必须在**管理库**连接上删（PG 不许删自己正连着的库）。
        if previous_env is None:
            os.environ.pop("PG_DSN", None)
        else:
            os.environ["PG_DSN"] = previous_env
        try:
            with psycopg.connect(_admin_dsn_for(base_dsn), autocommit=True) as conn:
                conn.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        except Exception as exc:  # noqa: BLE001 —— 删库失败不该让整轮测试算红
            print(f"[tests] ⚠️ 删测试库 {db_name} 失败（{type(exc).__name__}: {exc}）")


@pytest.fixture(autouse=True)
def _isolate_conv_pg(conv_pg_dsn):
    """每个用例: 清空会话域表（**只清自己进程专属的库** ⇒ 不碰别人的数据）。"""
    _truncate_conv_tables(conv_pg_dsn)
    yield
    _truncate_conv_tables(conv_pg_dsn)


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
    if text.endswith("Z") or "+" in text[10:] or "-" in text[10:]:
        return text
    return f"{text}+00:00"


def seed_user(username: str, roles: list[str]) -> str:
    """建用户行并返回 id（**直连 PG**）。

    ⚠️ 必须同时写 user_roles: 权限来自查库（app/api/deps.py → get_user_roles）,
      **不看 JWT 里的 roles** ⇒ 只建 users 行 ⇒ 列表接口返回空。
    ⚠️ must_change_password 在 PG 里是 **boolean** ⇒ 必须写 False（写 0 会被拒）。
    """
    from app.storage import dbx

    uid = f"user_{uuid.uuid4().hex[:12]}"
    conn = dbx.connect()
    try:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, must_change_password, "
            "status, team_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'active', ?, ?, ?)",
            (uid, username, "x", False, "team_default", _SEED_TS, _SEED_TS),
        )
        for role_id in roles:
            # ⚠️ INSERT OR IGNORE 由适配层翻成 ON CONFLICT DO NOTHING（幂等）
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
    pinned: bool = False,
) -> None:
    """造一条会话行（并按需改 updated_at / pending_interrupt / pinned）。

    ⚠️ pending_interrupt 与 pinned 在 PG 里都是 **boolean** ⇒ 写侧必须写 True/False。
    """
    from app.modules.conversation.router import ensure_conversation, get_db

    ensure_conversation(cid, title, user_id=user_id)
    conn = get_db()
    try:
        if updated_at is None:
            conn.execute(
                "UPDATE conversations SET pending_interrupt=?, pinned=? WHERE id=?",
                (bool(pending), bool(pinned), cid),
            )
        else:
            conn.execute(
                "UPDATE conversations SET updated_at=?, pending_interrupt=?, pinned=? WHERE id=?",
                (_utc_iso(updated_at), bool(pending), bool(pinned), cid),
            )
        conn.commit()
    finally:
        conn.close()
