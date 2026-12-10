"""
================================================================
模块名: app/storage/errors.py
作用: 数据库异常类型（迁移期替代 sqlite3 的异常体系）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.3 —— 业务表迁 PG
设计思路:
  1. 为什么自定义一套异常而不是直接用 psycopg 的?
     → 业务代码原来写的是 `except sqlite3.IntegrityError` /
       `except sqlite3.OperationalError` / `except sqlite3.Error`。
       psycopg 的异常层级与 sqlite3 **不同名也不同义**
       （psycopg.errors.IntegrityError 是命名空间, 不是基类）。
       若直接改用 psycopg 的, 每处 except 都要改判据 ⇒ 迁移面从
       "改连接"膨胀成"改异常语义", 行为回归风险不可控。
       这里定义**与 sqlite3 同名同义**的一套薄异常, 由适配层把
       psycopg 的 SQLSTATE 映射过来 ⇒ 业务侧 except 子句**语义不变**。
  2. 为什么按 SQLSTATE 分类而不是按异常类?
     → PG 的错误分类由 SQLSTATE 承载（23505 唯一冲突 / 23503 外键违规 /
       42P01 表不存在 …）, 它比异常类更稳定、更可枚举。
  3. 为什么基类叫 DBError 而不是继续叫 Error?
     → `Error` 在模块里太泛; DBError 一眼看出是"数据库层"的问题,
       避免和业务层的 ValueError/RuntimeError 混在一起。
抽象映射:
  sqlite3.Error        ≈ DBError
  sqlite3.IntegrityError ≈ IntegrityError
  sqlite3.OperationalError ≈ OperationalError
运行方式:
  from app.storage.errors import DBError, IntegrityError, OperationalError
================================================================
"""

from __future__ import annotations

__all__ = [
    "DBError",
    "IntegrityError",
    "OperationalError",
    "ProgrammingError",
    "NotSupportedError",
    "wrap_pg_error",
]


class DBError(Exception):
    """数据库层错误基类。"""


class IntegrityError(DBError):
    """约束冲突：唯一键 / 外键 / 非空 / CHECK。"""


class OperationalError(DBError):
    """运行期错误：死锁、序列化失败、连接异常、只读事务写入……"""


class ProgrammingError(DBError):
    """语句本身错了：语法错、表不存在、列不存在、参数个数不匹配。"""


class NotSupportedError(DBError):
    """命中了 SQLite 专有语法而适配层**不会**静默翻译。

    ⚠️ 这一类是本模块存在的意义: 迁移期最容易出的事故不是"报错"，
       而是"SQLite 语义被悄悄改写"。凡是适配层没有把握等价翻译的写法，
       一律显式抛错, 逼着调用点改成 PG 写法。
    """


#: SQLSTATE 前缀 → 异常类
#: '23xxx' 完整性约束 / '40xxx' 事务回滚 / '42xxx' 语法或对象错误
_BY_CLASS: dict[str, type[DBError]] = {
    "23": IntegrityError,
    "40": OperationalError,
}


def wrap_pg_error(exc: Exception) -> DBError:
    """把 psycopg 的异常映射成与 sqlite3 同名同义的薄异常。

    ⚠️ 映射依据是 SQLSTATE 前两位（错误类）, 而不是具体错误码 ——
       这样"未知的 23xxx"也会落到 IntegrityError, 与 sqlite3 的直觉一致。
    """
    sqlstate = getattr(exc, "sqlstate", None) or ""
    if sqlstate[:2] in _BY_CLASS:
        return _BY_CLASS[sqlstate[:2]](str(exc))
    if sqlstate[:2] == "42":
        return ProgrammingError(str(exc))
    # 22xxx 数据异常、25xxx 非法游标状态、08xxx 连接异常……
    return DBError(str(exc))
