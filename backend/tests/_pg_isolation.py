"""
================================================================
模块名: backend/tests/_pg_isolation.py
作用: 让测试连**独立的测试库**，不碰生产库
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.3 —— 业务表迁 PG
设计思路:
  ⭐ 为什么必须有这一步?
     → 迁到 PG 之前，测试的隔离靠**临时 SQLite 文件**（tmp_path）
       —— 每个用例天然有一份自己的库。
       迁到 PG 之后，如果测试仍连**同一个库**，那隔离就没了：
       · 用例写的 users / tasks 行会**留在生产库里**（本机实测：
         一次并行跑测试就把 84 条垃圾 task 写进了真库）；
       · 两个用例写同一张表 ⇒ 唯一键冲突 ⇒ 互相干扰；
       · 测试删数据可能删掉生产数据。
     ⇒ 隔离必须**换库**，而不是换表。
  ⭐ 为什么是「另一个库」而不是「另一个 schema」?
     → PG 的 schema(search_path)隔离需要每个连接都带 search_path
       ⇒ 业务代码每处连接都要改，而业务代码不该知道"测试"这件事。
       换库是**零业务代码改动**的隔离。
  ⭐ 为什么库名是 `<生产库名>_test` 而不是固定写死?
     → 生产库的库名由部署决定（settings.PG_DSN）⇒ 派生出来的测试库名
       一定不会撞上生产库，也不需要额外配置。
运行方式:
  from tests._pg_isolation import test_dsn_for, ensure_test_database
================================================================
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit, urlunsplit

#: 测试库名的后缀
TEST_DB_SUFFIX = "_test"


def test_dsn_for(base_dsn: str) -> str:
    """把生产库 DSN 换成**测试库** DSN（只换库名，其余原样）。"""
    parts = urlsplit(base_dsn)
    db_name = parts.path.lstrip("/") or "vrstaff"
    test_db = db_name if db_name.endswith(TEST_DB_SUFFIX) else db_name + TEST_DB_SUFFIX
    return urlunsplit((parts.scheme, parts.netloc, "/" + test_db, parts.query, parts.fragment))


def ensure_test_database(test_dsn: str) -> None:
    """保证测试库存在且 schema 最新（幂等）。

    ⚠️ 失败**不抛**：
       → PG 不可达时，套件其余部分（纯逻辑用例）仍应能跑；
         真正需要库的用例会自己红并说清原因。
    """
    import psycopg

    parts = urlsplit(test_dsn)
    db_name = parts.path.lstrip("/")
    admin_dsn = urlunsplit(
        (parts.scheme, parts.netloc, "/postgres", parts.query, parts.fragment)
    )

    try:
        with psycopg.connect(admin_dsn, autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
                if cur.fetchone() is None:
                    # ⚠️ CREATE DATABASE 不支持参数绑定 ⇒ 库名必须自己转义
                    #   （库名来自 DSN 的路径段, 只可能是字母数字下划线）
                    safe = "".join(ch for ch in db_name if ch.isalnum() or ch == "_")
                    cur.execute(f'CREATE DATABASE "{safe}"')
    except Exception as exc:  # noqa: BLE001 —— 建库失败不该让整个套件起不来
        print(f"[tests] ⚠️ 测试库 {db_name} 不可用（{type(exc).__name__}: {exc}）")
        return

    # schema: 用 Alembic 把**业务表**建出来（checkpointer 的表由 saver.setup() 自建）
    try:
        from alembic import command
        from alembic.config import Config

        backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cfg = Config(os.path.join(backend_root, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(backend_root, "alembic"))
        # ⚠️ alembic/env.py 从 settings.PG_DSN 取连接串 ⇒ 必须在**导入 env.py 之前**
        #   把环境变量指到测试库（app.config 早已 import 过, settings 是单例 ⇒
        #   这里改 settings 属性才生效）。
        from app.config import settings

        settings.PG_DSN = test_dsn
        command.upgrade(cfg, "head")
    except Exception as exc:  # noqa: BLE001
        print(f"[tests] ⚠️ 测试库 schema 迁移失败（{type(exc).__name__}: {exc}）")
