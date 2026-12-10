"""
================================================================
模块名: app/storage/__init__.py
作用: 存储层收口点的公开 API（连接池 / 事务 / 向量端口）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §目标架构
设计思路:
  1. 为什么业务代码只能从这里拿连接?
     → 迁移期最大的失败模式是"有的地方走了连接工厂, 有的地方还在
       sqlite3.connect" —— 两套并存时, 事务边界与隔离级别就不再统一,
       而"哪里没迁"只能靠人记。
       ⇒ 公开面**只有**这里; app 内其他模块不得直接 import psycopg。
  2. 为什么 __init__ 不做重活?
     → import 期不许连库（连库是 pool.get_pool() 的事, 懒建）。
抽象映射:
  app.storage.transaction  ≈  原来的 sqlite3 connect/cursor/commit 三件套
运行方式:
  from app.storage import transaction
  with transaction() as cur:
      cur.execute("SELECT 1")
================================================================
"""

from app.storage.pool import (
    close_async_pool,
    close_pools,
    get_async_pool,
    get_pool,
)
from app.storage.ports import (
    COLLECTION_DOCUMENTS,
    COLLECTION_FAQS,
    COLLECTION_USER_DOCUMENTS,
    COLLECTIONS,
    FILTERABLE_COLUMNS,
    PERMISSION_COLUMNS,
    VectorRow,
    VectorStore,
    build_where_clause,
)
from app.storage.tx import connection, transaction

__all__ = [
    "COLLECTIONS",
    "COLLECTION_DOCUMENTS",
    "COLLECTION_FAQS",
    "COLLECTION_USER_DOCUMENTS",
    "FILTERABLE_COLUMNS",
    "PERMISSION_COLUMNS",
    "VectorRow",
    "VectorStore",
    "build_where_clause",
    "close_async_pool",
    "close_pools",
    "connection",
    "get_async_pool",
    "get_pool",
    "transaction",
]
