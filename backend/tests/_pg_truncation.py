"""
================================================================
模块名: tests/_pg_truncation.py
作用: 每个用例前清空**业务数据表**（PostgreSQL 时代的用例隔离手段）
================================================================
为什么需要它（切片 5.5 的直接后果）:
  → SQLite 时代每个用例天然有一份自己的 .db 文件（`tmp_path`）⇒ 隔离是白送的。
  → PostgreSQL 时代测试连的是**同一个测试库** ⇒ 「每个用例一份库」这个前提没了。
  ⇒ 隔离必须**显式**做：每个用例前把**业务数据表**清空。
  ⭐ 为什么是「清表」而不是「换库」:
     → 换库 = 每个用例建一次 schema（Alembic 迁移）⇒ 慢几十倍；
       而测试库本来就是"空壳 + 少量参考数据"，清数据行就等于回到初始态。
  ⭐ 为什么**不**清参考数据表（roles / permissions / role_permissions / teams）:
     → 它们是**种子数据**（`_ensure_tables()` 幂等写进去的），不是用例产物；
       清掉它们会让"读权限目录"的用例在没 seed 的路径上红，
       而那与"用例隔离"无关，是把 fixture 依赖写进了产品逻辑。
  ⭐ 为什么 `users` **要**清:
     → `seed_initial_admin()` 的语义是"users 表为空时才建 admin 并返回初始密码"；
       而**十几个用例**断言"seed_initial_admin 返回了密码"⇒ users 必须为空。
       不清 = 这些用例互相踩（第二个用例拿到 None）。
  ⚠️ 失败**不抛**: PG 不可达时，绝大多数用例（纯逻辑）仍应能跑；
     真正需要库的用例会自己红并说清原因。
================================================================
"""

from __future__ import annotations

#: 每个用例前清空的表（**含参考数据表**）。
#:
#: ⚠️ 为什么参考数据表也要清:
#:   → 用例会**创建**角色 / 团队（"tester" / "平台组"…），
#:     不清 ⇒ 第二个用例建同名角色就撞唯一键 ⇒ 409 ⇒ 用例红了，
#:     而症状（"Role name already exists"）与真正的原因（用例之间没隔离）
#:     完全不像 ⇒ 排查成本极高。
#:   ⇒ 清完之后由 `_seed_reference_data()` 把参考数据**重新种回去**
#:     （roles / permissions / role_permissions / teams）。
DATA_TABLES: tuple[str, ...] = (
    "users",
    "user_roles",
    "conversations",
    "messages",
    "documents",
    "chunks",
    "tasks",
    "task_events",
    "task_actions",
    "task_approvals",
    "task_queue",
    "agent_traces",
    "app_settings",
    "extension_probes",
    "scenarios",
    # ⭐ 质量闭环 M2-c：用户反馈（赞/踩）落库 ⇒ 用例之间要清，否则列表断言会串
    "feedback_events",
    # ⭐ S1 工业数据层（eam/scada/work_order/ops 四个 schema）——
    #   非 public schema ⇒ 用 `schema.table` 限定名登记（见 _existing_tables）。
    #   ⚠️ `scada.readings` 是分区表：TRUNCATE 父表会自动清所有分区。
    "eam.equipment",
    "eam.measurement_points",
    "eam.device_key_map",
    "scada.readings",
    "scada.alarms",
    "work_order.work_orders",
    "work_order.inspection_records",
    "ops.device_state",
    "ops.verification_events",
    # 参考数据（清完会重新种回去）
    "roles",
    "permissions",
    "role_permissions",
    "teams",
    # LangGraph checkpointer 的表（由 saver.setup() 自建 ⇒ 名字固定）
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
)

#: 参考数据表 —— 清空后需要**重新 seed**（否则读权限目录的用例会红）。
REFERENCE_TABLES: tuple[str, ...] = (
    "roles",
    "permissions",
    "role_permissions",
    "teams",
)


def _seed_reference_data() -> None:
    """把参考数据种回去（幂等）。

    ⭐ 为什么复用产品的 seed 而不是自己写一份:
       → 参考数据的真相源是产品代码（`app/modules/admin/router.py::_ensure_tables`），
         这里另抄一份 ⇒ 两份迟早漂（当年 user_roles 的三份 DDL 就是这么来的）。
    """
    try:
        from app.modules.admin import router as admin_api

        admin_api._ensure_tables()
    except Exception:  # noqa: BLE001 —— 播种失败不该让整个套件起不来
        pass


def truncate_data_tables() -> bool:
    """清空业务数据表并重新种参考数据。返回**是否真的清了**。

    ⚠️ 用**一条** `TRUNCATE TABLE a, b, c` 而不是逐条:
       → 逐条 = 每个用例 N 次往返 + N 次锁 ⇒ 几千个用例下来是分钟级；
         一条 = 一次往返一次锁。
    ⚠️ 不加 CASCADE: CASCADE 会把**引用**这些表的表也清掉（可能超出本意）；
       这里列全了所有数据表 ⇒ 不需要 CASCADE。
    """
    try:
        from app.storage import dbx

        conn = dbx.connect()
        try:
            existing = _existing_tables(conn)
            targets = [t for t in DATA_TABLES if t in existing]
            if not targets:
                return False
            conn.execute("TRUNCATE TABLE " + ", ".join(targets))
            conn.commit()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 —— 隔离失败不该让整个套件起不来
        return False
    _seed_reference_data()
    return True


def _existing_tables(conn) -> set[str]:
    """当前库里存在的表名集合（public 用裸名，其它 schema 用 `schema.table`）。"""
    rows = conn.execute(
        "SELECT table_schema, table_name FROM information_schema.tables "
        "WHERE table_schema IN ('public', 'eam', 'scada', 'work_order', 'ops')"
    ).fetchall()
    out: set[str] = set()
    for schema, name in rows:
        schema_s, name_s = str(schema), str(name)
        out.add(name_s if schema_s == "public" else f"{schema_s}.{name_s}")
    return out
