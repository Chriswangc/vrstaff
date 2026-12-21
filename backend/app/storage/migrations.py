"""
================================================================
模块名: app/storage/migrations.py
作用: 业务表的 **schema 版本管理**（Alembic 唯一真相源）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §5.1 —— schema 归 Alembic
================================================================
设计思路:
  1. ⭐ 为什么业务代码**不再**自己 CREATE TABLE:
     → 历史上 teams/roles/permissions/role_permissions/user_roles/users
       各有一份 DDL，散在 api/admin.py 与 auth/user_repo.py 里；
       而 `CREATE TABLE IF NOT EXISTS` 遇到已存在的表是**静默 no-op**
       ⇒ "全新库的最终约束"由**谁先跑**决定，而不是由意图决定
       （真实事故：user_roles 的三份 DDL 里有一份漏了 NOT NULL）。
     → DDL 归一处（Alembic）之后，这类分叉从根上消失。
  2. ⭐ 为什么**启动期**要跑一次迁移，而不是"部署时手工跑":
     → 手工步骤 = 会有人忘；忘了的症状是"接口 500 / 表不存在"，
       而报错发生在**请求路径**上，不是启动路径上 ⇒ 排查成本高。
     → 启动期跑 + 缺表才跑（快检查）⇒ 忘了也能起，且不会每次启动都慢。
  3. ⚠️ **fail-closed**: 迁移失败 ⇒ 进程起不来。
     → 降级（"表没有就降级"）在这个项目里是错的：业务表缺失会让
       用户/会话/任务**静默丢数据**或报错在半路，比起不来糟得多。
  4. checkpointer 的四张表**不归这里**（LangGraph 自带 DDL，含
     CREATE INDEX CONCURRENTLY ⇒ 不能在 Alembic 事务块里跑），
     由 `AsyncPostgresSaver.setup()` 自建。
================================================================
"""

from __future__ import annotations

import importlib
import logging
import os

logger = logging.getLogger(__name__)

#: 迁移目录（backend/alembic）
_ALEMBIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)
))), "alembic")

#: alembic.ini 路径
_ALEMBIC_INI = os.path.join(os.path.dirname(_ALEMBIC_DIR), "alembic.ini")

#: ⭐ 快检查用的"哨兵表" —— 它在基线 revision 里，且几乎不可能被手工删掉。
_SENTINEL_TABLE = "agent_traces"


def schema_is_current() -> bool:
    """schema 是否已就位（**一次快查询**，不跑 Alembic）。

    ⚠️ 为什么用哨兵表而不是 `alembic_version`:
       → `alembic_version` 表**存在**不代表版本是 head（可能停在旧 revision）；
         而哨兵表在基线 revision 里就有 ⇒ 它存在 ⇒ 基线已应用。
         （后续 revision 只加表不改哨兵 ⇒ 语义仍然成立。）
    """
    try:
        from app.storage import dbx

        conn = dbx.connect()
        try:
            row = conn.execute(
                "SELECT to_regclass(%s) IS NOT NULL", (f"public.{_SENTINEL_TABLE}",)
            ).fetchone()
            if not (row and row[0]):
                return False
            # ⭐⭐ 2026-12-16 评审修复 (P1): 哨兵表只证明**基线 (0001)** 已应用 ——
            #   后续 revision (0002/0003…) 可能没跑 (0001 里就有 agent_traces)。
            #   此前只看哨兵 ⇒ 已应用 0001 的老库永远跳过 upgrade_head ⇒
            #   运行时 SELECT c.pinned 直报 UndefinedColumn。⇒ 必须比对
            #   alembic_version 的记账版本与 head (读 versions/ 不连库)。
            row = conn.execute(
                "SELECT to_regclass('public.alembic_version') IS NOT NULL"
            ).fetchone()
            if not (row and row[0]):
                return False
            ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            if ver is None:
                return False
            head = _alembic_head()
            if not head:  # 目录里读不出 head (异常形态) ⇒ 退回哨兵口径
                return True
            return str(ver[0]) == head
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001 —— 探不通不算"已就位"
        logger.debug("[migrate] schema 快检查失败: %s: %s", type(exc).__name__, exc)
        return False


def _alembic_head() -> str | None:
    """alembic 的 head revision id（只读 versions/ 目录，不连库）。"""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(_ALEMBIC_INI)
    cfg.set_main_option("script_location", _ALEMBIC_DIR)
    return ScriptDirectory.from_config(cfg).get_current_head()


def upgrade_head() -> None:
    """把 schema 升到 head。失败**抛异常**（fail-closed）。"""
    from alembic.config import Config

    command = importlib.import_module("alembic.command")
    cfg = Config(_ALEMBIC_INI)
    cfg.set_main_option("script_location", _ALEMBIC_DIR)
    command.upgrade(cfg, "head")


def ensure_schema() -> bool:
    """确保 schema 就位（幂等）。返回**是否做了迁移**。

    ⚠️ 迁移失败 ⇒ 抛异常（不吞）—— 起不来比带着半套 schema 跑强。
    """
    if schema_is_current():
        return False
    logger.info("[migrate] schema 未就位 ⇒ 执行 alembic upgrade head")
    upgrade_head()
    return True
