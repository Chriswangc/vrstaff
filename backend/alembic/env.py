"""
================================================================
模块名: alembic/env.py
作用: Alembic 迁移运行时 —— 从 app.config 取 DSN（与后端同源），执行迁移
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §切片 5.1 第 6 条（schema 演进）
设计思路:
  1. 为什么连接串不写在 alembic.ini 里?
     → 凭据不进版本库。ini 里只留占位符, 真连接串由
       app.config.settings.PG_DSN 提供（环境变量 / .env 注入）,
       **与后端运行时同源** —— 两边不同源 = 迁移打在 A 库、跑在 B 库。
  2. 为什么用 SQLAlchemy 的 engine 而不是 psycopg 直连?
     → Alembic 只认 SQLAlchemy 的连接（它要 dialect 的 DDL 能力）。
       ⚠️ 本项目**只用 Alembic 做 DDL**, 业务代码继续裸 SQL —
         SQLAlchemy 在这里是迁移工具, 不是业务 ORM（边界见 docs/architecture.md）。
  3. 为什么 target_metadata = None?
     → 本项目没有 ORM 模型, 表结构由迁移脚本自己描述。
       设成 None ⇒ alembic 不会尝试"从模型反推 schema"。
抽象映射:
  alembic upgrade head  ≈  原来散落各处的 CREATE TABLE IF NOT EXISTS + ALTER TABLE
运行方式:
  cd backend && python -m alembic upgrade head
================================================================
"""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import settings

#: 本项目没有 ORM 模型 ⇒ 无 metadata 可 autogenerate
target_metadata = None


def get_url() -> str:
    """迁移用连接串。

    ⚠️ SQLAlchemy 2.0 的 psycopg3 方言前缀是 **postgresql+psycopg**
       （不是 postgresql+psycopg2，也不是裸 postgresql —— 那个会去找 psycopg2）。
    """
    dsn = settings.PG_DSN
    if dsn.startswith("postgresql://"):
        return "postgresql+psycopg://" + dsn[len("postgresql://") :]
    if dsn.startswith("postgres://"):
        return "postgresql+psycopg://" + dsn[len("postgres://") :]
    return dsn


def run_migrations_offline() -> None:
    """离线模式：只生成 SQL 脚本，不连库。"""
    context.configure(
        url=get_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """在线模式：真连库执行迁移。"""
    connectable = engine_from_config(
        {"sqlalchemy.url": get_url()},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
