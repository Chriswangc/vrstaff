"""
================================================================
模块名: app/tasks/repo.py
作用: 任务域四表 (tasks / task_events / task_actions / task_approvals) 的
      建表与读写, 含乐观并发迁移原语
级别: 数字员工重构 Slice 3
对应 SPEC: 重构计划 §3 数据模型 / §4 并发与恢复语义
对应测试: tests/tasks/test_repo.py

设计思路:
  1. 为什么任务要落库, 不能只活在 LangGraph state 里?
     → 对话随时能被关掉、重开、换设备继续; 而任务有验收标准、要等审批、
       要在无人值守时(P2 定时巡检)继续往下走。checkpoint 存的是**执行现场**,
       不是**业务事实** —— 业务事实要能查、能审计、能在进程重启后作为
       恢复依据。所以 task_actions / task_approvals 必须落库。
  2. 为什么状态迁移用乐观并发而不是"先查后写"?
     → "SELECT 看看当前状态, 是 X 就改成 Y" 是 TOCTOU: 审批通过把任务推回
       EXECUTING 的同时 worker 也在推, 两边都读到 X, 于是双执行。
       少这一条, 审批与执行会互相踩, 而状态看起来仍然"正常"。
       UPDATE ... WHERE status=? 让数据库做仲裁, rowcount 即裁决结果。
  3. 为什么事件与迁移必须在同一个事务里?
     → task_events 是审计与调试的唯一真相。若迁移成功后才另开事务写事件,
       中间崩掉就留下"状态变了但没有记录"的空洞, 而这恰恰是最需要事后
       查证的那种时刻。
  4. 为什么 events 是 append-only 而没有 update/delete?
     → 重试、回滚、状态来回都会产生"看起来重复"的事件。覆盖写会把真实
       历史抹平。查不清就等于没发生。

LangChain/LangGraph 抽象映射:
  - 与 LangGraph 无耦合: 本模块是纯持久化层, 不感知图结构
  - thread_id 的语义由调用方(Slice 4/5)绑定为 task_id, 本层不关心

运行方式:
  python -m app.tasks.repo   (建表 + 自检)
================================================================
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from app.actions.risk import normalize_risk, requires_approval
from app.config import settings

# ============================================================
# 建表
# ============================================================

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS tasks (
        task_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        goal TEXT NOT NULL DEFAULT '',
        acceptance_criteria TEXT NOT NULL DEFAULT '',
        employee_id TEXT NOT NULL,
        source TEXT NOT NULL,
        created_by TEXT DEFAULT '',
        parent_task_id TEXT,
        status TEXT NOT NULL,
        plan_json TEXT NOT NULL DEFAULT '{}',
        result_json TEXT NOT NULL DEFAULT '{}',
        conversation_id TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        finished_at TEXT,
        due_at TEXT,
        -- ⭐ 自定义工作流模式: 用了哪个工作流（第几版）+ 冻结的步骤快照。
        --   ⚠️ 这三列也出现在下面的**幂等补列**里 —— 新库走 CREATE TABLE,
        --   存量库走 ALTER TABLE（CREATE TABLE IF NOT EXISTS 不补列）。
        workflow_id TEXT,
        workflow_version INTEGER,
        workflow_snapshot_json TEXT NOT NULL DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS task_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL,
        from_status TEXT NOT NULL DEFAULT '',
        to_status TEXT NOT NULL,
        actor TEXT NOT NULL,
        reason TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS task_actions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL,
        step_index INTEGER NOT NULL DEFAULT 0,
        server_id TEXT NOT NULL DEFAULT '',
        tool_name TEXT NOT NULL,
        args_json TEXT NOT NULL DEFAULT '{}',
        risk_level TEXT NOT NULL,
        status TEXT NOT NULL,
        idempotency_key TEXT NOT NULL,
        result_json TEXT NOT NULL DEFAULT '{}',
        error TEXT,
        approved_by TEXT,
        approved_at TEXT,
        created_at TEXT NOT NULL,
        executed_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS task_approvals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id TEXT NOT NULL,
        action_id INTEGER NOT NULL,
        requested_by TEXT NOT NULL,
        status TEXT NOT NULL,
        decided_by TEXT,
        decision_note TEXT,
        decided_at TEXT,
        expires_at TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS org_facts (
        subject TEXT PRIMARY KEY,
        content TEXT NOT NULL,
        source_task_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    # ⭐ 自定义工作流（用户自己编的步骤清单）。按 pack_id 隔离 —— 任务库是
    #   **全局单库**（settings.SQLITE_PATH），不按包隔离 ⇒ 隔离责任在这里。
    """
    CREATE TABLE IF NOT EXISTS workflows (
        workflow_id TEXT PRIMARY KEY,
        pack_id TEXT NOT NULL,
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        steps_json TEXT NOT NULL DEFAULT '[]',
        default_employee_id TEXT NOT NULL DEFAULT '',
        version INTEGER NOT NULL DEFAULT 1,
        active INTEGER NOT NULL DEFAULT 1,
        created_by TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
)

_ORG_FACT_COLS = "subject, content, source_task_id, created_at, updated_at"

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)",
    "CREATE INDEX IF NOT EXISTS idx_tasks_employee ON tasks(employee_id)",
    "CREATE INDEX IF NOT EXISTS idx_events_task ON task_events(task_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_actions_task ON task_actions(task_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_approvals_task ON task_approvals(task_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_approvals_status ON task_approvals(status)",
    # T4: 幂等重放的唯一保证来源。Slice 5 靠它把"审批后重试"变成查表而非重跑。
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_actions_idem ON task_actions(idempotency_key)",
    # 定时巡检走 (status, due_at)
    "CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(status, due_at)",
    # ⭐ 自定义工作流: 列当前包的定义（含停用的, 管理页要显示"已停用"）
    "CREATE INDEX IF NOT EXISTS idx_workflows_pack ON workflows(pack_id, active)",
    # ⚠️ `idx_tasks_workflow` **不能**放在这里 —— 它依赖 tasks.workflow_id,
    #   而存量库上那列要等下面的 ALTER 补出来 ⇒ 索引会先炸。
    #   ⇒ 它在 ensure_schema 的补列**之后**建（见该函数）。
)

#: executescript 用的合并 DDL。execute(<循环变量>) 的形状会被安全门禁判为
#: SQL 注入, 而建表/索引本来就是编译期常量 —— 合并成单个常量串, 与
#: auth/user_repo.py 的 executescript(_USERS_SCHEMA) 同款形状。
_SCHEMA_SQL = (
    ";\n".join(stmt.strip() for stmt in _SCHEMA)
    + ";\n"
    + ";\n".join(idx.strip() for idx in _INDEXES)
    + ";"
)

_TASK_COLS = (
    "task_id, title, goal, acceptance_criteria, employee_id, source, created_by, "
    "parent_task_id, status, plan_json, result_json, conversation_id, "
    "created_at, updated_at, finished_at, due_at, "
    # ⭐ 自定义工作流模式: 任务用了哪个工作流（第几版）+ 冻结的步骤快照。
    #   快照独立成列（不塞进 plan_json）⇒ 保持"计划只在 PLANNING 落库"
    #   这条既有不变量（建任务时 plan_json 仍是 {}）。
    "workflow_id, workflow_version, workflow_snapshot_json"
)
_EVENT_COLS = "id, task_id, from_status, to_status, actor, reason, created_at"
_ACTION_COLS = (
    "id, task_id, step_index, server_id, tool_name, args_json, risk_level, status, "
    "idempotency_key, result_json, error, approved_by, approved_at, created_at, executed_at"
)


@contextmanager
def using_db(db_path: str) -> Iterator[None]:
    """把本模块后续所有读写切到指定库。**仅供自检与测试**。

    为什么要它: 缺省路径来自 settings.SQLITE_PATH, 那是**生产库**。
    正常测试由 conftest 的 _isolate_sqlite 全局守卫改写 settings, 但那条
    链路有三层(setenv / 实例身份 / 连接管理器路径记忆), 一层没接上就是
    静默写生产库。给自检一条不经过它的独立通路, 才能在**没有 pytest 的
    守卫**的环境里安全验证本模块 —— 前提是"守卫到底生效没有"本身存疑时,
    这就是唯一可信的测法。

    用完在 finally 复原, 不留残留状态。

    ⚠️⚠️ 必须改 `app.config.settings` **对象上的属性**, 不能用 `global settings`
       把本模块的名字重新绑定。踩过的坑: `global settings; settings =
       SimpleNamespace(...)` 只让 `repo` 自己的 `settings` 名字变了 ——
       其他 `from app.config import settings` 的模块(queue / org_facts)仍指向
       原对象, 于是它们**继续连生产库**。
       症状极具误导性: 作用域内 `repo.settings.SQLITE_PATH` 显示是临时库,
       而 `queue.settings.SQLITE_PATH` 仍是生产路径, 于是报
       "no such table: tasks" —— 而 `create_task` 明明刚在临时库里成功过。
       同一对象不可能一个属性变一个不变, 看到这种输出就该立刻怀疑
       "这两个名字指向的不是同一个对象"。
    """
    from app.config import settings as _settings

    previous = _settings.SQLITE_PATH
    _settings.SQLITE_PATH = db_path
    try:
        yield
    finally:
        _settings.SQLITE_PATH = previous


def _db_key() -> str:
    """当前库路径（**调用时**解析 —— 与 `settings.SQLITE_PATH` 同一口径）。"""
    return str(settings.SQLITE_PATH)


def _raw_conn() -> sqlite3.Connection:
    """裸连接（**不**做表结构兜底）—— `ensure_schema` 自己用它, 免得递归。"""
    return sqlite3.connect(settings.SQLITE_PATH)


def _conn() -> sqlite3.Connection:
    """建库连接。

    ⚠️ settings.SQLITE_PATH 必须在**调用时**解析。若在模块导入期取快照,
      conftest 的 _isolate_sqlite 全局守卫就改不到它, 测试会直接写生产库
      —— 这正是 test_documents_api 那条 module-identity 守卫在防的事。

    ⭐⭐ 为什么连接前要**兜底建表**:
      `tasks` 表新增了 workflow_id / workflow_version / workflow_snapshot_json
      三列, 而 `CREATE TABLE IF NOT EXISTS` **不会**给存量表补列 ⇒ 旧库上
      任何 SELECT 都会 "no such column"。而读路径（`get_task` / `list_tasks`）
      不一定先调 `ensure_schema` ⇒ 新列会**在读的时候炸**。
      ⇒ 在连接层兜底: 每个库路径**只建一次**（同族先例:
        `employee_task_stats` / `office` / `queue` 的"不该要求调用方先建表")。
      ⚠️ 用**路径**做键而不是全局布尔 —— `using_db()` 会换库, 全局布尔会把
        "A 库建过了" 错记成 "B 库也建过了"。
    """
    _ensure_schema_ready()
    return _raw_conn()


def _now() -> str:
    return datetime.now(UTC).isoformat()


#: 已经建过表结构的库路径（按路径记账 —— `using_db()` 会换库）。
_SCHEMA_READY: set[str] = set()


def _ensure_schema_ready() -> None:
    """当前库还没建过表 ⇒ 建一次（幂等）。"""
    if _db_key() in _SCHEMA_READY:
        return
    ensure_schema()


def ensure_schema() -> None:
    """建表 + 索引 + 幂等补列。可重复调用, 不清数据 (T5)。"""
    conn = _raw_conn()
    try:
        # ⚠️ 建表/建索引合并成单条 DDL 走 executescript (见 _SCHEMA_SQL 注释)
        conn.executescript(_SCHEMA_SQL)
        # ⚠️ 幂等迁移: CREATE TABLE IF NOT EXISTS **不会**给已存在的表补列。
        #   漏了这段, 旧库上的定时巡检会报 "no such column: due_at" ——
        #   而 ensure_schema 是幂等的, 所以这类问题只在**存量库**上出现,
        #   测试用全新临时库时永远看不到。
        #   pragma_table_info 是表值函数, 接受绑定参数 (PRAGMA 语法不接受 ?)。
        existing = {
            r[0] for r in conn.execute("SELECT name FROM pragma_table_info(?)", ("tasks",))
        }
        if "due_at" not in existing:
            conn.execute("ALTER TABLE tasks ADD COLUMN due_at TEXT")
        # ⭐ 自定义工作流模式的三列（同样走幂等补列, 存量库上不会炸）
        if "workflow_id" not in existing:
            conn.execute("ALTER TABLE tasks ADD COLUMN workflow_id TEXT")
        if "workflow_version" not in existing:
            conn.execute("ALTER TABLE tasks ADD COLUMN workflow_version INTEGER")
        if "workflow_snapshot_json" not in existing:
            conn.execute(
                "ALTER TABLE tasks ADD COLUMN workflow_snapshot_json TEXT NOT NULL DEFAULT ''"
            )
        # ⚠️ 依赖 workflow_id 的索引必须**在补列之后**建（存量库上那列刚补出来）
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tasks_workflow ON tasks(workflow_id)"
        )
        conn.commit()
    finally:
        conn.close()
    _SCHEMA_READY.add(_db_key())


def mark_due(task_id: str, due_at: str) -> bool:
    """给任务设到期时间(定时巡检用)。返回是否命中。"""
    conn = _conn()
    try:
        cur = conn.execute(
            "UPDATE tasks SET due_at = ?, updated_at = ? WHERE task_id = ?",
            (due_at, _now(), task_id),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def set_plan(task_id: str, plan: dict) -> None:
    """落任务计划(plan_json)。任务运行器在 PLANNING 阶段调用。"""
    conn = _conn()
    try:
        conn.execute(
            "UPDATE tasks SET plan_json = ?, updated_at = ? WHERE task_id = ?",
            (json.dumps(plan, ensure_ascii=False, default=str), _now(), task_id),
        )
        conn.commit()
    finally:
        conn.close()


def set_result(task_id: str, result: dict, *, finished: bool = False) -> None:
    """落任务结果(result_json)。finished=True 时同时盖 finished_at。

    ⚠️ **整体覆盖**语义: 不带 `finished` 的写入不会动 finished_at,
       但**会替换整个 result_json**。⇒ 谁要先落一部分结果再让别人补,
       走 `merge_result` (读-改-写), 不要连续调两次 set_result。
    """
    conn = _conn()
    try:
        conn.execute(
            "UPDATE tasks SET result_json = ?, updated_at = ?, "
            "finished_at = CASE WHEN ? THEN ? ELSE finished_at END WHERE task_id = ?",
            (
                json.dumps(result, ensure_ascii=False, default=str),
                _now(),
                1 if finished else 0,
                _now(),
                task_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_result(task_id: str) -> dict:
    """读 result_json 并解析成 dict。

    - 任务不存在 ⇒ {} (调用方自己决定怎么处理)
    - result_json 是坏 JSON ⇒ {} (**不抛**): 结果字段是展示用的,
      坏数据不该把调用方(状态收敛路径)带崩。
    """
    row = get_task(task_id)
    if row is None:
        return {}
    try:
        data = json.loads(row.get("result_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def merge_result(task_id: str, extra: dict) -> None:
    """把 extra **合并**进 result_json (读-改-写); 同名键被 extra 覆盖。

    ⭐ 为什么需要它: `set_result` 是整体覆盖, 而任务结果有**两个写入方**:
       图执行后落降级明细(runner)、状态收敛时落 answer/verdict(finalize_task)。
       审批往返还会让 finalize_task **再写一次** ⇒ 谁后写谁把别人的字段抹掉。
       ⇒ "先落的"必须用 merge 落, "后落的"必须保留先落的那部分。
       (见 runner.py::finalize_task 与 _execute_task_inner 的配合)
    """
    current = get_result(task_id)
    current.update(extra)
    set_result(task_id, current)


def _row_to_dict(cols: str, row: Any) -> dict | None:
    """tuple 行 → dict。列名由本模块的列常量给出, 不依赖外部 row_factory。

    row 为 None ⇒ 返回 None (调用方以 None 判"查无此行")。
    """
    if row is None:
        return None
    return dict(zip((c.strip() for c in cols.split(",")), row, strict=True))


def _rows_to_dicts(cols: str, rows: Any) -> list[dict]:
    """fetchall() 的行批量转 dict。

    fetchall() 不会产生 None 行 (None 只出现在 fetchone) —— assert 兜底,
    类型上收拢 `list[dict | None]` → `list[dict]` (2026-11-06 8-AI)。
    """
    out: list[dict] = []
    for r in rows:
        d = _row_to_dict(cols, r)
        assert d is not None, "fetchall() 的行不应为 None"
        out.append(d)
    return out


# ============================================================
# tasks
# ============================================================


def create_task(
    *,
    title: str,
    goal: str = "",
    acceptance_criteria: str = "",
    employee_id: str,
    source: str,
    created_by: str = "",
    parent_task_id: str | None = None,
    conversation_id: str | None = None,
    status: str = "PENDING",
    workflow_id: str | None = None,
    workflow_version: int | None = None,
    workflow_snapshot_json: str = "",
) -> str:
    """建任务, 返回 task_id。

    状态默认 PENDING: 任务先落地, 再由员工去规划。**不要**在这里直接置成
    EXECUTING —— 那样会绕过"先有计划再动手"这条不变量。

    ⭐ `workflow_snapshot_json` = 建任务那一刻**冻结**的工作流步骤。
      之后工作流被编辑/停用/删除, 这个任务的步骤都不变 ⇒ 已建任务不受影响。
    """
    task_id = f"task_{uuid.uuid4().hex[:16]}"
    now = _now()
    conn = _conn()
    try:
        conn.execute(
            """
            INSERT INTO tasks
                (task_id, title, goal, acceptance_criteria, employee_id, source,
                 created_by, parent_task_id, status, plan_json, result_json,
                 conversation_id, created_at, updated_at, finished_at,
                 workflow_id, workflow_version, workflow_snapshot_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', '{}', ?, ?, ?, NULL,
                    ?, ?, ?)
            """,  # noqa: S608 - 列名是模块常量, 无用户输入
            (
                task_id,
                title,
                goal,
                acceptance_criteria,
                employee_id,
                source,
                created_by,
                parent_task_id,
                status,
                conversation_id,
                now,
                now,
                workflow_id or "",
                workflow_version if workflow_version is not None else None,
                workflow_snapshot_json or "",
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return task_id


def get_task(task_id: str) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT {_TASK_COLS} FROM tasks WHERE task_id = ?",
            (task_id,),  # noqa: S608
        ).fetchone()
    finally:
        conn.close()
    return _row_to_dict(_TASK_COLS, row)


def lineage_root_task_id(task_id: str) -> str | None:
    """沿 parent_task_id 链向上找**血缘根任务 id**；没有血缘时返回 None。

    ⭐ 为什么需要它（AI 应用工程师 表②-9 / 增量规约 V2-5）:
      幂等键原本含 task_id ⇒ 看门狗判杀后新建的**重试子任务**是新 task_id
      ⇒ 父任务已经执行过的 WRITE/EXTERNAL 动作会被**再执行一次**
      ⇒ "判杀+重试"造出重复工单。
      ⇒ 让重试血缘共享同一个幂等命名空间, 子任务就不再重复动手脚。

    ⚠️ 返回 None 的三种情形都表示"**没有可用的血缘**", 一律**不换命名空间**
      （保守方向: 宁可重复也不要漏掉该做的动作）:
        ① 任务自己没有父任务（普通任务）
        ② 链上某一环的任务行不存在（谱系断了, 认不出根）
        ③ 谱系成环（不该有, 但环会让循环永不终止 ⇒ seen 集合兜底）

    ⚠️ 这里**只读不写** —— 谱系是既有事实（父任务建子任务时写下的）, 本函数
      只是把它读出来; 不新增列、不改 schema。
    """
    if not task_id:
        return None
    seen: set[str] = set()
    current = task_id
    has_parent = False
    while current and current not in seen:
        seen.add(current)
        task = get_task(current)
        if task is None:
            return None  # 谱系断了 ⇒ 认不出根
        parent = task.get("parent_task_id")
        if not parent:
            return current if has_parent else None
        has_parent = True
        current = parent
    return None  # 谱系成环 ⇒ 不认血缘


def list_tasks(
    *,
    status: str | None = None,
    employee_id: str | None = None,
    source: str | None = None,
    limit: int = 50,
) -> list[dict]:
    where, params = [], []
    if status is not None:
        where.append("status = ?")
        params.append(status)
    if employee_id is not None:
        where.append("employee_id = ?")
        params.append(employee_id)
    if source is not None:
        where.append("source = ?")
        params.append(source)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT {_TASK_COLS} FROM tasks{clause} "  # noqa: S608
            "ORDER BY created_at DESC, task_id DESC LIMIT ?",
            (*params, int(limit)),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_TASK_COLS, rows)


def count_tasks(
    *,
    status: str | None = None,
    employee_id: str | None = None,
    source: str | None = None,
) -> int:
    """
    符合条件的任务**总条数** (不受 limit 影响)。

    ⭐ 为什么必须单独提供 (2026-10-30 批次 8-L):
      list_tasks 有 LIMIT, 返回的是**一页**。前端徽标若拿 len(那一页) 当
      "任务总数", 数据量超过 limit 时那个数会**永久封顶** ——
      界面写「任务台 (50)」, 而库里其实有 137 条。
      ⇒ 总数必须由**后端按同一过滤条件**单独算, 前端不许拿 .length 猜。

    ⚠️ 过滤条件必须与 list_tasks **逐条一致** —— 否则两个数不是同一个集合,
      那就是"两个口径互相顶替"(8-H/8-I/8-K 反复吃过的坑)。
    """
    where, params = [], []
    if status is not None:
        where.append("status = ?")
        params.append(status)
    if employee_id is not None:
        where.append("employee_id = ?")
        params.append(employee_id)
    if source is not None:
        where.append("source = ?")
        params.append(source)
    clause = f" WHERE {' AND '.join(where)}" if where else ""
    conn = _conn()
    try:
        row = conn.execute(f"SELECT COUNT(*) FROM tasks{clause}", params).fetchone()  # noqa: S608
    finally:
        conn.close()
    return int(row[0]) if row else 0


def count_active_tasks(
    *,
    status: str | None = None,
    employee_id: str | None = None,
    source: str | None = None,
) -> int:
    """符合条件的**非终态**任务条数 (不受 limit 影响)。

    ⭐ 为什么单独提供 (2026-10-30 批次 8-L):
      员工工作台写「共 N 个任务，其中 M 个进行中」。若 M 是从"这一页"
      里数出来的, 超过 limit 时两个数都不是真值 —— 而它们摆在**同一句**
      面上, 读者会拿 N 和 M 互相验算。
      ⇒ N 与 M 必须由后端按同一过滤条件**各自**算, 前端不许拿一页去猜。
    """
    where, params = [], []
    if status is not None:
        where.append("status = ?")
        params.append(status)
    if employee_id is not None:
        where.append("employee_id = ?")
        params.append(employee_id)
    if source is not None:
        where.append("source = ?")
        params.append(source)
    # ⭐⭐⭐ 8-X: 终态集**不在这里另写一份** —— 从 state_machine.TERMINAL_STATES 取。
    #   原来这里硬编码 ("DONE", "FAILED", "CANCELLED"), 而**同一个文件**的
    #   employee_task_stats() 早就写着"终态集不在这里另写一份"。
    #   ⇒ 状态机一旦新增一个终态(如 TIMEOUT), 这个计数会把它当成"进行中",
    #     而名册/办公室(走真源)会判成 idle ⇒ 同一件事两个口径, 且没人会发现。
    from app.tasks import state_machine as _sm

    terminals = tuple(sorted(s.value for s in _sm.TERMINAL_STATES))
    where.append(f"status NOT IN ({','.join('?' * len(terminals))})")
    params.extend(terminals)
    clause = f" WHERE {' AND '.join(where)}"
    conn = _conn()
    try:
        row = conn.execute(f"SELECT COUNT(*) FROM tasks{clause}", params).fetchone()  # noqa: S608
    finally:
        conn.close()
    return int(row[0]) if row else 0


def delete_tasks_by_source(source: str) -> int:
    """删掉某个 source 的全部任务**及其级联数据**(动作/事件/审批单)。

    返回删掉的任务数。

    ⭐ 为什么级联删而不是只删 tasks 行:
       动作/事件/审批单是那个任务的**审计**, 任务没了还留着孤儿审计行,
       既查不出"这是什么活干的", 也会让办公室的
       list_actions_by_employee JOIN 出幽灵条目(员工明明什么都没干,
       抽屉里却有一条动过手的记录)。

    ⚠️ 这是**按来源批量删**, 所以调用方必须确认这个 source 下的东西
       全都是可再生的 —— demo 种子用它做幂等重置;
       真实业务数据(source=manual/event/schedule)绝不能拿它删。
       守卫: demo 种子脚本只用 source='demo'。
    """
    ensure_schema()
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT task_id FROM tasks WHERE source = ?", (source,)
        ).fetchall()
        ids = [r[0] for r in rows]
        if not ids:
            return 0
        placeholders = ",".join("?" * len(ids))
        conn.execute(
            f"DELETE FROM task_actions WHERE task_id IN ({placeholders})",  # noqa: S608
            ids,
        )
        conn.execute(
            f"DELETE FROM task_events WHERE task_id IN ({placeholders})",  # noqa: S608
            ids,
        )
        conn.execute(
            f"DELETE FROM task_approvals WHERE task_id IN ({placeholders})",  # noqa: S608
            ids,
        )
        cur = conn.execute(
            f"DELETE FROM tasks WHERE task_id IN ({placeholders})",  # noqa: S608
            ids,
        )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


# ============================================================
# task_events (append-only)
# ============================================================


def record_event(
    task_id: str,
    *,
    to_status: str,
    from_status: str = "",
    actor: str = "",
    reason: str = "",
) -> int:
    """追加一条状态迁移事件, 返回 id。**没有** update/delete 对应物。"""
    conn = _conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO task_events
                (task_id, from_status, to_status, actor, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (task_id, from_status, to_status, actor or "unknown", reason or "", _now()),
        )
        conn.commit()
        # AUTOINCREMENT: insert 成功后 lastrowid 必为 int (mypy 不知道)
        assert cur.lastrowid is not None, "insert 成功后 lastrowid 不应为 None"
        return cur.lastrowid
    finally:
        conn.close()


def list_events(task_id: str) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT {_EVENT_COLS} FROM task_events WHERE task_id = ? ORDER BY id",  # noqa: S608
            (task_id,),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_EVENT_COLS, rows)


def _cas_status_in_conn(
    conn: sqlite3.Connection,
    *,
    task_id: str,
    from_status: str,
    to_status: str,
    actor: str,
    reason: str,
) -> bool:
    """在**既有连接/事务**内做一次状态 CAS + 审计事件。

    ⭐ 2026-11-05 提炼 (8-AG 审查): "UPDATE tasks SET status 只此一处"的纪律
      由本函数兑现 —— compare_and_set_status(独立事务版)与
      create_approval_and_suspend_task(建单同事务版)两个公共入口都走它,
      谁也不许自己拼 UPDATE。rowcount != 1 时返回 False, **回滚由调用方负责**
      (独立事务版回滚整个事务; 建单版回滚 = 连审批单一起不落, 正是原子性所在)。
    """
    from app.tasks.state_machine import can_transition

    if not can_transition(from_status, to_status):
        raise ValueError(f"非法状态迁移: {from_status} → {to_status} (不在转移表里)")
    cur = conn.execute(
        "UPDATE tasks SET status = ?, updated_at = ? WHERE task_id = ? AND status = ?",
        (to_status, _now(), task_id, from_status),
    )
    if cur.rowcount != 1:
        return False
    conn.execute(
        """
        INSERT INTO task_events
            (task_id, from_status, to_status, actor, reason, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (task_id, from_status, to_status, actor or "unknown", reason or "", _now()),
    )
    return True


def compare_and_set_status(
    task_id: str,
    *,
    from_status: str,
    to_status: str,
    actor: str = "",
    reason: str = "",
) -> bool:
    """乐观并发迁移。**成功才**在同一事务里写一条事件。

    Returns:
        True 仅当本次调用真的把状态从 from_status 改成了 to_status。
        状态不匹配 / 任务不存在都返回 False —— 调用方(Slice 4 状态机)
        据此判定"有人抢先了", 而不是重读再重试。

    Raises:
        ValueError: (from_status, to_status) 不在状态机转移表里。
        ⚠️ 合法性与并发是**两个独立的失败轴**: 迁移非法应该大声炸(那是调用方
          的 bug, 静默返回 False 会被误读成"有人抢先了"), 而状态不匹配才是
          并发竞争的正常信号。曾经不校验转移表, 任何调用方都能 CAS 出
          EXECUTING→DONE 这种非法迁移, 穷尽的转移表形同虚设。
    """
    conn = _conn()
    try:
        ok = _cas_status_in_conn(
            conn,
            task_id=task_id,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            reason=reason,
        )
        if not ok:
            conn.rollback()
            return False
        conn.commit()
        return True
    finally:
        conn.close()


# ============================================================
# task_actions
# ============================================================


def _default_action_status(risk_level: str) -> str:
    """高风险入库即 PENDING_APPROVAL, 低风险视为已执行。

    缺省方向是**保守**那一侧: 不可逆/外部副作用动作若被默认成"已执行",
    审批就只剩展示作用, 而审计里看不出它本该等人批。

    ⚠️ 判定必须**问** app.actions.risk, 不能在这里重写一份档位名单。
    曾经写成 `if risk_level in ("EXTERNAL", "DESTRUCTIVE")`, 与
    risk.APPROVAL_REQUIRED 各存一份 —— 将来加第五档或改规则时, 这里会
    静默分叉, 而分叉的后果正是"该等人批的动作被记成已执行"。
    """
    return "PENDING_APPROVAL" if requires_approval(risk_level) else "EXECUTED"


#: ⭐⭐ 动作**真的跑过执行器**的状态 (2026-10-29 批次 8-F, D-10)。
#:
#: 这是"executed_at 能不能写"的**唯一真相源** —— 入库(insert_action)与
#: 收尾(finish_action)两处都用它, 不各写一份:
#:   · EXECUTED —— 执行器跑过并返回了结果
#:   · FAILED   —— 执行器跑过但抛了异常(它**确实**动过手, 只是没成)
#: ⭐ REJECTED / DENIED / PENDING_APPROVAL / EXECUTING 都**没跑过**执行器
#:   ⇒ 它们的 executed_at 必须为空。
#:
#: 为什么这条不变量值得一个常量: 审计账本最要紧的那一格就是
#: "这件事到底发生没发生" —— 而审批闸存在的全部理由就是证明它**还没**发生。
#: 两处各写一份状态名单, 迟早有一处漏 ⇒ 账本就在那一格上开始说谎。
_EXECUTED_STATES: frozenset[str] = frozenset({"EXECUTED", "FAILED"})


def insert_action(
    *,
    task_id: str,
    tool_name: str,
    idempotency_key: str,
    risk_level: str,
    step_index: int = 0,
    server_id: str = "",
    args_json: str = "{}",
    status: str | None = None,
    result_json: str | None = None,
    error: str | None = None,
) -> int:
    """落一条动作审计行, 返回 action_id。

    risk_level 落库前**强制归一化**。不归一的话, 传个 "SUPER_SAFE" 会同时
    造成两个后果: 库里存下一个非规范档名(审计没法按档位聚合), 且缺省状态
    被算成"已执行"—— 而它本该按 DESTRUCTIVE 等人批。落什么、算什么,
    必须来自同一个归一化后的值。

    幂等键重复时**抛 sqlite3.IntegrityError**(不静默忽略): 那是 ActionBus
    判断"这条已经做过"的信号, 悄悄返回旧 id 会让调用方以为执行了。

    result_json / error 必须在**入库时**写, 不能只留在调用方的内存里:
    动作失败后进程可能立刻退出, 而"为什么失败"是事后唯一能查的东西。

    ⭐⭐ executed_at 只在动作**真的到了执行器**时才写 (2026-10-29 批次 8-F, D-10)。
      以前这里**无条件**写 _now() ⇒ 一条 PENDING_APPROVAL 的动作在账本里
      也带着"执行时间" ⇒ **审计在说谎**: "这件事到底发生没发生"正是审批闸
      要证明的那件事, 而账本恰恰在这一格上给了个假的执行时间。
      ⚠️ 这条不变量本文件的 list_actions_by_employee 注释里早就写着
        ("未执行的(PENDING_APPROVAL 那些)executed_at 为空, 排到最后"),
        而且那段排序用的是 COALESCE(executed_at, created_at) —— 那段 COALESCE
        **就是**为"未执行的排最后"写的; executed_at 永远非空 ⇒ 它成了死代码。
      ⭐ 低风险动作是**入库即 EXECUTED**(不走 finish_action) ⇒ EXECUTED /
        FAILED 这两种状态必须在入库时就把执行时间写上, 否则它们的执行时间
        永远是空的。
    """
    level = normalize_risk(risk_level)
    effective_status = status or _default_action_status(level)
    executed_at = _now() if effective_status in _EXECUTED_STATES else None
    conn = _conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO task_actions
                (task_id, step_index, server_id, tool_name, args_json, risk_level,
                 status, idempotency_key, result_json, error, approved_by,
                 approved_at, created_at, executed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)
            """,
            (
                task_id,
                int(step_index),
                server_id,
                tool_name,
                args_json,
                level.value,
                effective_status,
                idempotency_key,
                result_json if result_json is not None else "{}",
                error,
                _now(),
                executed_at,
            ),
        )
        conn.commit()
        # AUTOINCREMENT: insert 成功后 lastrowid 必为 int (mypy 不知道)
        assert cur.lastrowid is not None, "insert 成功后 lastrowid 不应为 None"
        return cur.lastrowid
    finally:
        conn.close()


def get_action(action_id: int) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT {_ACTION_COLS} FROM task_actions WHERE id = ?",
            (action_id,),  # noqa: S608
        ).fetchone()
    finally:
        conn.close()
    return _row_to_dict(_ACTION_COLS, row)


def find_action_by_key(idempotency_key: str) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT {_ACTION_COLS} FROM task_actions WHERE idempotency_key = ?",  # noqa: S608
            (idempotency_key,),
        ).fetchone()
    finally:
        conn.close()
    return _row_to_dict(_ACTION_COLS, row)


#: 名册「完成 / 失败」统计的**窗口天数** (2026-10-30 批次 8-P)。
#:
#: ⭐⭐ 这个数字之前写在**三个地方**: SQL 的 cutoff 里(`timedelta(days=7)`)、
#:   字段名里(`done_7d` / `failed_7d`)、前端文案里("7 日完成")。
#:   ⇒ 改窗口要改三处 ⇒ 必然漂 ⇒ 漂了以后界面显示的是**另一个窗口**的数,
#:   而那个窗口的数还挂着一个写着"7 日"的标签(8-L 的同族病)。
#:
#: ⇒ 现在它是**唯一**真相源: SQL 用它、统计结果带 `window_days`、前端按它渲染。
#:
#: ⚠️ 字段名 `done_7d` / `failed_7d` 里**仍然嵌着这个数字** ——
#:   那是已发布的 API 契约, 改名会波及一批既有守卫。
#:   ⇒ 用一条机械守卫兜住: 常量改了而字段名没改 ⇒ 守卫红
#:   (tests/test_employee_stats_window.py::test_window_matches_field_names)。
EMPLOYEE_STATS_WINDOW_DAYS = 7


def employee_task_stats() -> dict[str, dict[str, int]]:
    """employee_id → {active, done_7d, failed_7d}。一次聚合查询。

    ⭐ 这是"员工忙闲"的**唯一**判据实现。名册 API 与对话流的 step.data
       都从这里取 —— 两处各写一遍的话, 同一时刻一个说忙一个说闲,
       用户会当成 bug。

    ⚠️ 终态集**不在这里另写一份**: 从 state_machine.TERMINAL_STATES 取。
    ⚠️ 必须显式设 row_factory: `_conn()` 返回的是**默认**连接, 行是 tuple
       不是 dict。直接 r["employee_id"] 会抛 TypeError, 而调用方的
       `except` 会把它静默降级成"全员 idle / 统计全 0" —— 一个只在生产
       数据下才显形的错误, 界面上完全看不出是坏了。
       (守卫: tests/test_employees_roster_fields.py::test_busy_when_non_terminal_task_exists)
    ⚠️⚠️ **必须自己保证表存在**, 不能要求调用方先建表:
       名册端点 `/api/employees` 是**读**接口, 它不建任何东西; 而任务表
       要等"第一次建任务"才被 `ensure_schema()` 建出来。于是全新库上:
         employee_task_stats() → OperationalError: no such table: tasks
         → 调用方 except → 静默降级成"全员 idle"
       后果: ①每次名册轮询都刷一条 warning(实测一次 E2E 刷了 **78** 条);
            ②"全员 idle"既可能是**算出来的**也可能是**崩出来的**, 界面上
            两者完全一样 —— 又一次"降级把故障伪装成正常"。
       先例: `queue.py` 的巡检入口也带同一句注释
       ("独立可调用: 巡检常被调度器直接调, 不该要求调用方先建表")。
       ensure_schema() 是幂等的, 代价只有一次 executescript。
    """
    from datetime import datetime, timedelta

    from app.tasks import state_machine as _sm

    ensure_schema()

    terminals = tuple(sorted(s.value for s in _sm.TERMINAL_STATES))
    cutoff = (datetime.now(UTC) - timedelta(days=EMPLOYEE_STATS_WINDOW_DAYS)).isoformat()
    placeholders = ",".join("?" * len(terminals))
    sql = f"""
        SELECT employee_id,
               SUM(CASE WHEN status NOT IN ({placeholders}) THEN 1 ELSE 0 END) AS active,
               SUM(CASE WHEN status = 'DONE'   AND updated_at >= ? THEN 1 ELSE 0 END) AS done_7d,
               SUM(CASE WHEN status = 'FAILED' AND updated_at >= ? THEN 1 ELSE 0 END) AS failed_7d
        FROM tasks
        GROUP BY employee_id
    """
    conn = _conn()
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, (*terminals, cutoff, cutoff)).fetchall()  # noqa: S608
    finally:
        conn.close()
    return {
        r["employee_id"]: {
            "active": int(r["active"] or 0),
            "done_7d": int(r["done_7d"] or 0),
            "failed_7d": int(r["failed_7d"] or 0),
            # ⭐ 窗口天数随统计**一起**下发(2026-10-30 批次 8-P):
            #   前端此前自己写死"7 日完成" ⇒ 第二份真相源。
            #   改窗口只改上面那个常量, 界面自动跟着走。
            "window_days": EMPLOYEE_STATS_WINDOW_DAYS,
        }
        for r in rows
    }


def employee_status_counts() -> dict[str, dict[str, int]]:
    """employee_id → {**原始**任务状态值: 该状态的非终态任务条数}。

    ⭐⭐⭐ 为什么需要它 (2026-10-31 批次 8-U):
      名册的 busy/idle 与办公室的 work_state 讲的是**同一件事**
      ("这个人现在在干什么"), 却各有一套推导:
        · 名册  → employee_task_stats() 的 `active`(有没有非终态任务) ——
          而"非终态"**包含 WAITING_APPROVAL** ⇒ 等审批的人被算成"在忙";
        · 办公室 → office.py::derive_work_state(按任务行推导) —— 把
          等审批单列成独立的一态。
      ⇒ 同一个人: 办公室页写「等审批」(不是"在忙"), 通知抽屉却写
        「N 名员工正在执行任务」⇒ **口径分裂**, 两处都在说谎。
      ⇒ 修法不是"两边各改一句文案", 是让两边**喂同一个判据**:
        这里下发**原始状态的条数**, 两边都交给
        office.py::derive_work_state_from_counts() ⇒ **规则只写一处**。

    ⭐ 为什么下发**原始状态**而不是"分组后的计数":
      "状态 → 工作态分组"的映射表在 office.py::WORK_STATE_GROUPS ——
      那是状态机之外的**第二份状态名单**, 已有锚点一致性守卫盯着。
      ⇒ 这里若自己分好组再下发, 就成了**第三份** ⇒ 状态机新增一个状态时
        守卫发现不了, 名册会**静默**按旧分组算 ⇒ 回到"两份规则"。

    ⚠️ 只含**非终态**任务: 终态不参与忙闲判定(office.py 设计思路 4)。
    ⚠️ **不受 limit 影响**: 办公室此前从 list_active_tasks(limit=200) 里推导,
      非终态任务超过 200 条时, 被截掉的员工会被判成"空闲" ——
      一次数据量增长就变成一句关于现实的假话(8-U 一并修掉)。
    """
    from app.tasks import state_machine as _sm

    ensure_schema()

    terminals = tuple(sorted(s.value for s in _sm.TERMINAL_STATES))
    placeholders = ",".join("?" * len(terminals))
    sql = f"""
        SELECT employee_id, status, COUNT(*) AS n
        FROM tasks
        WHERE status NOT IN ({placeholders})
        GROUP BY employee_id, status
    """
    conn = _conn()
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, terminals).fetchall()  # noqa: S608
    finally:
        conn.close()

    out: dict[str, dict[str, int]] = {}
    for r in rows:
        emp = r["employee_id"]
        bucket = out.setdefault(emp, {})
        bucket[str(r["status"])] = int(r["n"] or 0)
    return out


# ============================================================
# 员工维度视图 (虚拟办公室用) —— 零 schema 变更
# ============================================================
#
# ⭐ 为什么这两个函数是**视图**而不是新表/新列:
#   办公室要回答"某个员工此刻在忙什么、动过什么"。这些事实**已经**在
#   tasks / task_actions 里, 缺的只是**按员工维度**看它们。
#   加表或加列会造出第二份真相(同一件事存两遍, 迟早漂移), 而
#   app/api/tasks.py:353-355 的既有纪律就是"忙闲是推导的, 不是存储的:
#   零 schema 变更, 真相唯一, 进程重启无残留"。
#   这里严格照做: 一次 JOIN / 一次 NOT IN, 什么都不新增。


def list_active_tasks(employee_id: str | None = None, *, limit: int = 100) -> list[dict]:
    """**非终态**任务(可按员工过滤)。视图函数, 不建表不改表。

    ⚠️ 与 HTTP 层 GET /tasks 的 status_filter **不是一回事**:
       那个是**单值精确匹配**(`status = ?`), 表达不了"非终态"
       (要传一个列表, 或者传 NOT IN)。所以这里直接用 NOT IN。
       —— 这不是重复实现, 是补上一个 HTTP 层没有的能力。

    ⚠️ 终态集**不在这里另写一份**: 从 state_machine.TERMINAL_STATES 取。

    ⚠️ 必须自己 ensure_schema(): 办公室端点是**读**接口, 它不建任何东西;
       而任务表要等"第一次建任务"才被建出来。全新库上直接查会
       "no such table: tasks"。ensure_schema() 是幂等的, 代价只有一次
       executescript(同 employee_task_stats 的理由, 见其 docstring)。
    """
    from app.tasks import state_machine as _sm

    ensure_schema()
    terminals = tuple(sorted(s.value for s in _sm.TERMINAL_STATES))
    placeholders = ",".join("?" * len(terminals))
    where = f"WHERE status NOT IN ({placeholders})"
    params: list[Any] = list(terminals)
    if employee_id is not None:
        where += " AND employee_id = ?"
        params.append(employee_id)
    conn = _conn()
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"SELECT {_TASK_COLS} FROM tasks {where} "  # noqa: S608
            "ORDER BY updated_at DESC, task_id DESC LIMIT ?",
            (*params, int(limit)),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_TASK_COLS, rows)


#: list_actions_by_employee 返回的列(比 _ACTION_COLS 少, 且多了任务标题)。
#: ⚠️ 少了 args_json / result_json / idempotency_key —— 办公室只显示
#:    "他动过什么"(工具名/风险档/时间), 不回显参数与结果正文:
#:    那些是审计账本的职责, 抽屉里塞满原文会淹掉状态信息。
_OFFICE_ACTION_COLS = (
    "id, task_id, step_index, server_id, tool_name, risk_level, status, "
    "created_at, executed_at, task_title, employee_id"
)


def list_actions_by_employee(employee_id: str, *, limit: int = 30) -> list[dict]:
    """某员工**最近**的动作(跨任务)。视图函数: JOIN tasks 取员工维度。

    ⚠️⚠️ task_actions 表**没有 employee_id 列** —— 所以必须 JOIN tasks,
       **不要**为了这个视图去加列。那会造出第二份"这条动作是谁做的"
       的真相源, 而它迟早与 tasks.employee_id 漂移(转交之后
       "谁做的"与"谁负责"本来就可能不是同一个人)。
       JOIN 出来的 employee_id 是**任务归属**, 展示时要说清楚是"谁手上的活"。

    ⚠️ 排序按 executed_at DESC, id DESC —— "最近动过什么"要的是**时间序**,
       不是 id 序。id 序在并发写入下与时间序可以不一致。

    ⚠️ 已完成才有 executed_at; 未执行的(PENDING_APPROVAL 那些)executed_at
       为空, 排到最后 —— 它们"还没动手", 但**确实**是当前状态的一部分。
       COALESCE 一下免得 NULL 排到最前。
    """
    ensure_schema()
    conn = _conn()
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT a.id, a.task_id, a.step_index, a.server_id, a.tool_name, "
            "a.risk_level, a.status, a.created_at, a.executed_at, "
            "t.title AS task_title, t.employee_id "
            "FROM task_actions a JOIN tasks t ON t.task_id = a.task_id "
            "WHERE t.employee_id = ? "
            "ORDER BY COALESCE(a.executed_at, a.created_at) DESC, a.id DESC LIMIT ?",
            (employee_id, int(limit)),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_OFFICE_ACTION_COLS, rows)


def list_tasks_by_employee(employee_id: str, *, limit: int = 20) -> list[dict]:
    """某员工的最近任务(含终态)。抽屉的"任务列表"用。

    ⚠️ 与 list_active_tasks 的区别: 这里**要**含终态 —— 抽屉要能回答
       "他刚做完什么", 而"已完成"正是"这个人最近在忙什么"的证据。
    """
    ensure_schema()
    conn = _conn()
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"SELECT {_TASK_COLS} FROM tasks WHERE employee_id = ? "  # noqa: S608
            "ORDER BY updated_at DESC, task_id DESC LIMIT ?",
            (employee_id, int(limit)),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_TASK_COLS, rows)


def list_last_actions_for_employees() -> list[dict]:
    """每位员工**最近一条**动作(跨任务)。视图函数: JOIN + 窗口函数。

    ⚠️ 为什么不用 list_actions_by_employee 循环 N 次:
       办公室概览要的是"全员各一条最近动作", 逐个查就是 N+1 往返。
       这里用 ROW_NUMBER() OVER (PARTITION BY employee_id ...) 一次拿全 ——
       SQLite 3.25+ 支持窗口函数, Python 3.11 自带的 sqlite3 版本足够。

    ⚠️ 排序与 list_actions_by_employee **保持同款**:
       COALESCE(executed_at, created_at) DESC, id DESC。
       两处排序若不一致, 概览卡上显示的"最近动作"会与抽屉里的对不上 ——
       那是两个真相源, 即使各自都对。

    ⚠️ 这条动作是"已完成或已落库"的, **不是** in-flight:
       in-flight 的工具调用根本不落库(app/actions/bus.py 只在执行完成后
       _record()), 所以办公室**无法**显示"此刻正在调工具 Z", 也不假装。
    """
    ensure_schema()
    conn = _conn()
    try:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, task_id, step_index, server_id, tool_name, risk_level, "
            "status, created_at, executed_at, task_title, employee_id FROM ("
            "  SELECT a.id, a.task_id, a.step_index, a.server_id, a.tool_name, "
            "         a.risk_level, a.status, a.created_at, a.executed_at, "
            "         t.title AS task_title, t.employee_id, "
            "         ROW_NUMBER() OVER ("
            "           PARTITION BY t.employee_id "
            "           ORDER BY COALESCE(a.executed_at, a.created_at) DESC, a.id DESC"
            "         ) AS rn "
            "  FROM task_actions a JOIN tasks t ON t.task_id = a.task_id"
            ") WHERE rn = 1"
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_OFFICE_ACTION_COLS, rows)


def list_actions(task_id: str) -> list[dict]:
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT {_ACTION_COLS} FROM task_actions WHERE task_id = ? ORDER BY id",  # noqa: S608
            (task_id,),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_ACTION_COLS, rows)


def _self_check() -> None:
    """不依赖 pytest / 不依赖 conftest 守卫的独立自检。

    ⚠️ 全程在**临时库**上跑, 绝不碰生产库。
    ⚠️ 判成功看**退出码**, 不看打印内容 —— 一次流程"全部写完却在最后
       打印时抛异常"的历史教训: 退出码非 0 时上层会把成功判成失败。
    """
    with tempfile.TemporaryDirectory(prefix="vrstaff_tasks_selfcheck_") as tmp:
        with using_db(str(Path(tmp) / "selfcheck.db")):
            ensure_schema()
            ensure_schema()  # 幂等

            tid = create_task(
                title="报销差旅",
                goal="提交 8 月差旅报销",
                acceptance_criteria="工单已建且财务已收到通知",
                employee_id="emp_selfcheck",
                source="manual",
                created_by="u1",
            )
            _t0 = get_task(tid)
            assert _t0 is not None and _t0["status"] == "PENDING", "新任务应落在 PENDING"

            # 乐观并发: 第二次同 from 的迁移必须失败
            assert compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING")
            assert not compare_and_set_status(tid, from_status="PENDING", to_status="PLANNING"), (
                "并发迁移必须只有一方成功"
            )
            assert len(list_events(tid)) == 1, "成功迁移应恰好写一条事件"

            # 高风险动作入库即待审批
            aid = insert_action(
                task_id=tid,
                tool_name="create_ticket",
                idempotency_key="k-1",
                risk_level="DESTRUCTIVE",
            )
            _a0 = get_action(aid)
            assert _a0 is not None and _a0["status"] == "PENDING_APPROVAL", "不可逆动作不得默认已执行"

            # 脏档位降级为最严, 且不抛
            aid2 = insert_action(
                task_id=tid, tool_name="t", idempotency_key="k-2", risk_level="SUPER_SAFE"
            )
            _a1 = get_action(aid2)
            assert _a1 is not None and _a1["risk_level"] == "DESTRUCTIVE", "脏档位必须降级为 DESTRUCTIVE"

            # 幂等键唯一
            try:
                insert_action(
                    task_id=tid,
                    tool_name="create_ticket",
                    idempotency_key="k-1",
                    risk_level="DESTRUCTIVE",
                )
            except sqlite3.IntegrityError:
                pass
            else:
                raise AssertionError("重复幂等键竟然没被 UNIQUE 索引挡住")
            _k1 = find_action_by_key("k-1")
            assert _k1 is not None and _k1["id"] == aid
            assert len(list_actions(tid)) == 2

    print("OK: 四表就绪 / 乐观并发 / 事件审计 / 风险归一 / 幂等唯一 全部通过")


# ============================================================
# task_approvals
# ============================================================

_APPROVAL_COLS = (
    "id, task_id, action_id, requested_by, status, decided_by, decision_note, "
    "decided_at, expires_at, created_at"
)

#: ⭐ 审批单状态取值全集 (2026-10-30 批次 8-O)。
#:
#: 为什么要把它提成常量: 这几个值原先是**散落的字面量**
#: (插入时 'pending'、定案时 "approved"/"rejected"、过期时 "expired"),
#: 而前端要显示它们的中文 —— 只要后端多加一个取值, 前端就会漏一个,
#: 界面上就会出现一个**英文原文**的枚举(8-N 同族缺陷)。
#:
#: ⇒ 前端的审批状态中文表必须覆盖它, 由**跨源守卫**读这里来核对
#:   (同 8-N 的 ACTION_LABELS ↔ bus.py::STATUS_* 的做法)。
APPROVAL_PENDING = "pending"
APPROVAL_APPROVED = "approved"
APPROVAL_REJECTED = "rejected"
APPROVAL_EXPIRED = "expired"
APPROVAL_STATUSES: tuple[str, ...] = (
    APPROVAL_PENDING,
    APPROVAL_APPROVED,
    APPROVAL_REJECTED,
    APPROVAL_EXPIRED,
)

#: ⭐ 审批列表专用列 —— 比 _APPROVAL_COLS 多一列 task_title。
#:
#: 为什么要多这一列(2026-10-30 批次 8-N):
#:   审批中心那一列写的是"任务", 而它的值本来只有 task_id。审批人手里
#:   往往没有这个任务的上下文(他甚至不该去翻任务台), 给他一串
#:   task_1a2b3c4d5e6f7 毫无意义 —— 人名/标题这类"人话"必须在服务端拼好,
#:   前端不该自己拿 id 去别处反查(它反查不到: 任务可能不在已加载那一页)。
#:
#: ⚠ LEFT JOIN 而不是 JOIN: 审批单是"动作停在风险闸上"的副产品, 任务行
#:   理论上一定在, 但 LEFT JOIN 让"任务行意外缺失"退化成 title 为空,
#:   而不是**整条审批单消失** —— 少一条待办比显示半条更危险。
#:
#: ⚠ 列名与 SQL 一一对应(同 _OFFICE_ACTION_COLS 的写法): 这里列的是
#:   **键名**, 别名由 _APPROVAL_LIST_SQL 给出。列数对不上时
#:   _row_to_dict 的 strict=True 会当场炸, 不会静默错位。
_APPROVAL_LIST_COLS = (
    "id, task_id, action_id, requested_by, status, decided_by, decision_note, "
    "decided_at, expires_at, created_at, task_title"
)
#: ⭐ SELECT 列表(每列都带别名)。**不含 FROM/JOIN/WHERE** ——
#:   WHERE 必须落在 JOIN **之后**(SQL 语序: FROM … JOIN … WHERE …),
#:   所以过滤条件由调用方接在 LEFT JOIN 之后(见 list_approvals)。
#:   ⚠ 语序写反的报错长这样: `near "LEFT": syntax error` —— 看着像
#:     "SQLite 不支持 LEFT JOIN", 其实是 WHERE 插到了 JOIN 前面。
_APPROVAL_LIST_SELECT = (
    "a.id AS id, a.task_id AS task_id, a.action_id AS action_id, "
    "a.requested_by AS requested_by, a.status AS status, a.decided_by AS decided_by, "
    "a.decision_note AS decision_note, a.decided_at AS decided_at, "
    "a.expires_at AS expires_at, a.created_at AS created_at, t.title AS task_title "
)

#: 默认审批有效期 72h。过期后请求不该突然生效。
DEFAULT_APPROVAL_TTL_HOURS = 72


def create_approval(
    task_id: str,
    action_id: int,
    *,
    requested_by: str,
    ttl_hours: int = DEFAULT_APPROVAL_TTL_HOURS,
) -> int:
    """为一条待审批动作建审批单, 返回 approval_id。由 ActionBus 在落
    PENDING_APPROVAL 时自动调用 —— 审批单不该由调用方记得去建, 否则
    "动作等人批、审批中心里却看不到"是必然的漏接。"""
    now = _now()
    expires = (datetime.now(UTC) + timedelta(hours=ttl_hours)).isoformat()
    conn = _conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO task_approvals
                (task_id, action_id, requested_by, status, decided_by, decision_note,
                 decided_at, expires_at, created_at)
            VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, ?)
            """,
            (
                task_id,
                int(action_id),
                requested_by or "unknown",
                APPROVAL_PENDING,
                expires,
                now,
            ),
        )
        conn.commit()
        # AUTOINCREMENT: insert 成功后 lastrowid 必为 int (mypy 不知道)
        assert cur.lastrowid is not None, "insert 成功后 lastrowid 不应为 None"
        return cur.lastrowid
    finally:
        conn.close()


def create_approval_and_suspend_task(
    task_id: str,
    action_id: int,
    *,
    requested_by: str,
    from_status: str = "EXECUTING",
    reason: str = "",
    actor: str = "system",
    ttl_hours: int = DEFAULT_APPROVAL_TTL_HOURS,
) -> tuple[int, bool]:
    """建审批单 + 任务挂起, **同一连接同一事务** (SPEC orchestration-review-fix-spec S2 · C1)。

    曾经 bus._record 先 create_approval 再 compare_and_set_status, 两件事两个
    事务: ① create_approval 在 try 外, 失败异常穿透 invoke 的「永不抛异常」
    契约; ② 建单成功、挂起前崩溃 ⇒ "动作等人批、任务状态机毫不知情"的半态。
    合并后审批单 / 任务状态翻转 / 审计事件一起提交或一起回滚。

    ⭐ 状态翻转走 `_cas_status_in_conn` 共享原语 (2026-11-05 提炼): "UPDATE
      tasks SET status 只此一处"由代码兑现, 不靠注释自觉。

    返回 (approval_id, task_suspended)。suspended=False 不是错误 —— 任务不在
    from_status(如纯数据态演练没有 EXECUTING)时 CAS 落空, 与旧 best-effort
    语义逐字一致(compare_and_set_status 的 rowcount!=1 → False)。
    """
    from app.tasks.state_machine import TaskStatus

    target = TaskStatus.WAITING_APPROVAL.value
    now = _now()
    expires = (datetime.now(UTC) + timedelta(hours=ttl_hours)).isoformat()
    conn = _conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO task_approvals
                (task_id, action_id, requested_by, status, decided_by, decision_note,
                 decided_at, expires_at, created_at)
            VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, ?)
            """,
            (
                task_id,
                int(action_id),
                requested_by or "unknown",
                APPROVAL_PENDING,
                expires,
                now,
            ),
        )
        # AUTOINCREMENT: insert 成功后 lastrowid 必为 int
        assert cur.lastrowid is not None, "审批单 insert 成功后 lastrowid 不应为 None"
        approval_id = cur.lastrowid
        suspended = False
        if task_id:
            # ⚠️ CAS 落空(任务不在 from_status)**不是错误也不回滚**: 审批单
            #   照常提交 —— 旧 bus 语义是"建单无条件, 挂起 best-effort",
            #   test_suspend_miss_is_not_an_error 钉的就是这条。
            #   同事务的意义在**失败一起回滚**(建单抛异常时), 不在落空时回滚。
            suspended = _cas_status_in_conn(
                conn,
                task_id=task_id,
                from_status=from_status,
                to_status=target,
                actor=actor,
                reason=reason,
            )
        conn.commit()
        return approval_id, suspended
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_approval(approval_id: int) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT {_APPROVAL_COLS} FROM task_approvals WHERE id = ?",
            (approval_id,),  # noqa: S608
        ).fetchone()
    finally:
        conn.close()
    return _row_to_dict(_APPROVAL_COLS, row)


def find_pending_approval_by_action(action_id: int) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT {_APPROVAL_COLS} FROM task_approvals "  # noqa: S608
            "WHERE action_id = ? ORDER BY id DESC LIMIT 1",
            (action_id,),
        ).fetchone()
    finally:
        conn.close()
    return _row_to_dict(_APPROVAL_COLS, row)


def list_approvals(*, status: str | None = None, limit: int = 50) -> list[dict]:
    """审批单列表。**带 task_title**(JOIN tasks) —— 见 _APPROVAL_LIST_COLS。

    ⭐⭐⭐ 8-X: 「待批」这个集合**必须排除已过期的单**。
      过期单在库里还是 pending —— 过期清扫只由巡检触发, 而调度器默认关
      (config.TASK_SCHEDULER_ENABLED=False) ⇒ 没人扫就永远是 pending。
      ⇒ 于是「待我审批 N」把**谁都批不了**的单算进去, 用户点它只会拿到
        「该审批单已过期」⇒ 待办数与可批数长期不等, 而数字是后端算的,
        前端无从察觉。
      ⚠️ 只对 **pending** 口径生效: 已批准/已拒绝的行哪怕 expires_at 早就过了,
        它也**已经定案**, 必须照常出现在历史里(否则审计记录会凭空消失)。
    """
    where = " WHERE a.status = ?" if status is not None else ""
    params: tuple = (status,) if status is not None else ()
    if status == APPROVAL_PENDING:
        where += " AND (a.expires_at IS NULL OR a.expires_at >= ?)"
        params = (*params, _now())
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT {_APPROVAL_LIST_SELECT} FROM task_approvals a "  # noqa: S608
            "LEFT JOIN tasks t ON t.task_id = a.task_id"
            f"{where} "
            "ORDER BY a.id DESC LIMIT ?",
            (*params, int(limit)),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_APPROVAL_LIST_COLS, rows)


def count_approvals(*, status: str | None = None) -> int:
    """
    符合条件的审批单**总条数** (不受 limit 影响)。

    ⭐ 同 count_tasks 的理由 (2026-10-30 批次 8-L):
      审批中心的页签徽标与通知抽屉的「待我审批 N」都曾直接用
      len(那一页) ⇒ 超过 limit 时封顶。总数必须后端算。

    ⭐⭐⭐ 8-X: 与 list_approvals **同一口径** —— pending 集合排除已过期的单。
      两处口径必须一致, 否则徽标写 N、列表里却只有 N' 条 ⇒ 读者以为漏了。
    """
    clause = " WHERE status = ?" if status is not None else ""
    params: tuple = (status,) if status is not None else ()
    if status == APPROVAL_PENDING:
        clause += " AND (expires_at IS NULL OR expires_at >= ?)"
        params = (*params, _now())
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT COUNT(*) FROM task_approvals{clause}",  # noqa: S608
            params,
        ).fetchone()
    finally:
        conn.close()
    return int(row[0]) if row else 0


def set_approval_expiry(approval_id: int, expires_at: str) -> None:
    conn = _conn()
    try:
        conn.execute(
            "UPDATE task_approvals SET expires_at = ? WHERE id = ?",
            (expires_at, approval_id),
        )
        conn.commit()
    finally:
        conn.close()


def sweep_expired_approvals(*, now: str | None = None) -> list[dict]:
    """把超过 expires_at 仍 pending 的审批置 expired, 返回被置的行。

    ⚠️ 之前过期只有**惰性**判定(有人来批时才检查) —— 没人来批就永远
      pending, 审批中心里躺着一堆早已过期的"待办", 任务停在
      WAITING_APPROVAL 没有任何东西推进。巡检(runner)定期调本函数。
    """
    now_iso = now or _now()
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, task_id, action_id FROM task_approvals "
            "WHERE status = ? AND expires_at IS NOT NULL AND expires_at < ?",
            (APPROVAL_PENDING, now_iso),
        ).fetchall()
    finally:
        conn.close()
    expired: list[dict] = []
    for r in rows:
        # ⭐⭐⭐ 8-X: 只有**真的**置成 expired 的行才报出去。
        #   CAS 失败 = 有人抢先把它批了 ⇒ 那条审批单不是过期的,
        #   上游(runner)会照着这份清单去取消任务 ⇒ 报错行 = 取消一个正在跑的任务。
        if _cas_approval_status(
            r[0],
            from_status=APPROVAL_PENDING,
            to_status=APPROVAL_EXPIRED,
        ):
            expired.append({"id": r[0], "task_id": r[1], "action_id": r[2]})
    return expired


def decide_approval(
    approval_id: int,
    *,
    decided_by: str,
    approve: bool,
    note: str = "",
    decider_aliases: tuple[str, ...] = (),
) -> dict:
    """定审批。**自审批抛 SelfApprovalError, 且不改动任何状态。**

    为什么自审批要在这一层拦而不是 API 层:
      API 层拦不住定时任务 / worker / 未来新增的内部调用路径。放在领域层,
      任何入口都绕不掉。判定是纯函数式的, 便于单测穷举。

    decider_aliases: 决策人同一身份的其它口径 (username 等)。库里的
      requested_by 存量两种口径都有, 只比 decided_by 一个串会被
      "username ≠ user_id" 击穿 (2026-10-27 实测)。API 层必须把
      (user.id, user.username) 一起传进来。

    为什么拒绝**不消耗**审批额度(状态仍 pending):
      若自审批把状态改成 rejected, 攻击者就能把一个本该被真人
      批准的动作永久卡死 —— 那是拒绝服务, 不只是"没拦住"。

    不可改判: 已 approved 的再决定, 一律返回原结果不翻转。"先批 → 执行 →
    再翻成已拒绝"能配合幂等键给二次执行做掩护。
    """
    from app.tasks.approval import self_approval_denied  # 局部导入, 避免循环

    row = get_approval(approval_id)
    if row is None:
        raise LookupError(f"审批单不存在: {approval_id}")

    # ⚠️ 比较的是**传入的**审批人与库里的发起人, 不是库里已存的 decided_by。
    #   曾经写成 `row["decided_by"] == row["requested_by"]` —— 待审批时
    #   decided_by 是 NULL, 于是这个分支**永远不触发**, 自审批一路畅通。
    #   三条测试同时变红才把它揪出来。
    violation = self_approval_denied(
        row["requested_by"], decided_by, decider_aliases=decider_aliases
    )
    if violation is not None:
        raise violation

    if row["status"] in (APPROVAL_APPROVED, APPROVAL_REJECTED, APPROVAL_EXPIRED):
        return row  # A4: 已定过就不再改判

    if row["expires_at"] and row["expires_at"] < _now():
        _cas_approval_status(
            approval_id,
            from_status=APPROVAL_PENDING,
            to_status=APPROVAL_EXPIRED,
        )
        expired_row = get_approval(approval_id)
        assert expired_row is not None, "审批单刚被 CAS 过, 不可能不存在"
        return expired_row

    # ⭐⭐⭐ 8-X: 定案由**数据库**仲裁, 不是由注释承诺。
    #   原来是「读 → 判断 → 写」三步, 每步各开一条连接:
    #     读看到 status='pending' → 放行
    #     写 UPDATE ... WHERE id = ?   ← **没有 status 条件**
    #   ⇒ 两个并发决定(批准 vs 拒绝, 或"批完再补一次拒")都能通过判断,
    #     后写者直接覆盖先写者。
    #   ⇒ 后果不是"多弹一次提示", 而是**审批闸的审计语义整个反了**:
    #     审批行写着「已拒绝」, 而动作账本里那一行已经被执行成 EXECUTED
    #     (批准侧已经驱动过 resume, 且动作不会回滚)。
    #   ⇒ CAS 失败 ⇒ 有人抢先了 ⇒ A4: 原样返回当前行, **不改判**。
    if not _cas_approval_status(
        approval_id,
        from_status=APPROVAL_PENDING,
        to_status=APPROVAL_APPROVED if approve else APPROVAL_REJECTED,
        decided_by=decided_by,
        note=note,
    ):
        pass
    # CAS 后重读定案行 (approved/rejected 均在此汇合)
    final = get_approval(approval_id)
    assert final is not None, "审批单刚被 CAS 过, 不可能不存在"
    return final


def _cas_approval_status(
    approval_id: int,
    *,
    from_status: str,
    to_status: str,
    decided_by: str | None = None,
    note: str = "",
) -> bool:
    """审批单状态迁移的**乐观并发**仲裁 (与 compare_and_set_status 同一款纪律)。

    ⭐⭐⭐ 为什么必须有它 (2026-11-01 批次 8-X):
      "不可改判"这条承诺原来只写在 docstring 里, 数据库那一侧是
      `UPDATE ... WHERE id = ?` ⇒ 谁后写谁赢 ⇒ 并发决定能改写已定案的行。
      ⇒ 承诺必须由**写操作本身**兜住, 否则它只是一句愿望。

    Returns:
        True 仅当本次调用真的把 status 从 from_status 改成了 to_status;
        状态不匹配(有人抢先) ⇒ False, 调用方据此**不再改判**。
    """
    conn = _conn()
    try:
        cur = conn.execute(
            "UPDATE task_approvals SET status = ?, decided_by = ?, decision_note = ?, "
            "decided_at = ? WHERE id = ? AND status = ?",
            (to_status, decided_by, note, _now(), approval_id, from_status),
        )
        if cur.rowcount != 1:
            conn.rollback()
            return False
        conn.commit()
        return True
    finally:
        conn.close()


# ============================================================
# 动作行状态推进(审批闭环用)
# ============================================================


def claim_pending_action(action_id: int) -> bool:
    """把 PENDING_APPROVAL 行**认领**为执行中。并发下只有一个能成功。

    为什么需要它: 审批通过后同一个幂等键可能被并发调用多次。若都看到
    PENDING_APPROVAL+已批准就各自执行, 不可逆动作会被执行多次 ——
    幂等键在这里救不了场, 因为行已经存在、不会撞唯一约束。
    """
    conn = _conn()
    try:
        cur = conn.execute(
            "UPDATE task_actions SET status = 'EXECUTING' "
            "WHERE id = ? AND status = 'PENDING_APPROVAL'",
            (action_id,),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def finish_action(
    action_id: int, status: str, *, result_json: str = "{}", error: str | None = None
) -> None:
    """把已认领的动作行落成终态, 补上结果与执行时间。

    ⭐⭐ executed_at 只在**真的跑过执行器**的终态才写 (2026-10-29 批次 8-F, D-10)。
      REJECTED 意味着"这条路被封了, 它压根没跑" ⇒ **不写**执行时间;
      以前这里无条件写 _now(), 于是被拒的动作在账本里看起来"执行过" ——
      而"它没执行"恰恰是拒绝这条路径要证明的事。
      ⚠️ 判据用模块级常量 `_EXECUTED_STATES`, 与 insert_action 共用一份 ——
        两处各写一份状态名单, 迟早有一处漏。
    """
    executed_at = _now() if status in _EXECUTED_STATES else None
    conn = _conn()
    try:
        conn.execute(
            "UPDATE task_actions SET status = ?, result_json = ?, error = ?, "
            "executed_at = ? WHERE id = ?",
            (status, result_json, error, executed_at, action_id),
        )
        conn.commit()
    finally:
        conn.close()


def mark_action_approved(action_id: int, *, approved_by: str, approved_at: str) -> None:
    """把审批人身份回写到动作行。

    ⚠️ 没有这一步, task_actions.approved_by 恒为 NULL(insert 硬编码 NULL 且
      从无更新路径), 审批人只活在 task_approvals 表里 —— 评估守卫 G1
      (高风险执行必须有审批人)以动作行为断言对象, 会对**真实审批恢复路径**
      产生的 EXECUTED 行全部误报, "谁批的"在动作账本里也查不到。
      审计要回答"做了什么、谁批的", 两张表各答一半不如在动作行上合流。
    """
    conn = _conn()
    try:
        conn.execute(
            "UPDATE task_actions SET approved_by = ?, approved_at = ? WHERE id = ?",
            (approved_by or "", approved_at or _now(), action_id),
        )
        conn.commit()
    finally:
        conn.close()


def find_stuck_executing_actions(
    *, threshold_seconds: int, now: str | None = None
) -> list[dict]:
    """找 EXECUTING 停滞的动作行 (SPEC orchestration-review-fix-spec S2 · C2)。

    背景: claim_pending_action 把行置 EXECUTING 后, 进程若在 finish_action
    之前崩溃, 这行**永久卡 EXECUTING** —— 幂等键让重试只回显不重跑, 而此前
    没有任何巡检扫 task_actions 的 EXECUTING 行(watchdog 只看 tasks 表)。

    判据(零 schema 变更): 行停在 EXECUTING 且它的审批单 decided_at 距今超过
    threshold_seconds。EXECUTING 只能从 PENDING_APPROVAL 认领而来, 认领紧跟
    审批定案(毫秒级), 所以 decided_at 是可用的"认领时刻"代理 —— 加列才是
    第二真相源。⚠️ 若未来出现**不经审批**的 EXECUTING 路径, 这里会漏扫
    (届时才需要加认领时间列)。

    ⚠️ 比较用 `julianday()` 而不是 ISO 字符串字典序 (2026-11-05 审查):
      字典序对 "YYYY-MM-DD HH:MM:SS"(无 T/无时区) 与 ISO 格式混存时会错判,
      那是 C8 登记在案的反模式 —— 新代码不再复制。julianday 对两种格式
      都能正确解析。返回按 id 升序, 供巡检逐行收敛。
    """
    boundary = (now or _now_seconds_ago(threshold_seconds))
    conn = _conn()
    try:
        rows = conn.execute(
            """
            SELECT a.id, a.task_id, a.tool_name, a.step_index,
                   ap.decided_at AS claimed_at_proxy
            FROM task_actions a
            JOIN task_approvals ap ON ap.action_id = a.id
            WHERE a.status = 'EXECUTING'
              AND COALESCE(julianday(ap.decided_at), 0) < julianday(?)
            GROUP BY a.id
            ORDER BY a.id ASC
            """,  # noqa: S608 - 常量 SQL, 无外部输入拼接
            (boundary,),
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts("id,task_id,tool_name,step_index,claimed_at_proxy", rows)


def _now_seconds_ago(seconds: int) -> str:
    """now - seconds 的 ISO 串。独立小函数便于测试注入 now。"""
    return (datetime.now(UTC) - timedelta(seconds=int(seconds))).isoformat()


# ============================================================
# org_facts (组织级事实, Q13)
# ============================================================

def upsert_org_fact(
    *,
    subject: str,
    content: str,
    source_task_id: str,
    updated_at: str | None = None,
) -> str:
    """同 subject 覆盖更新。

    为什么按 subject 覆盖而不是追加: 组织事实会**演进**(差旅标准 500 → 600)。
    追加会让检索召回一堆互相矛盾的旧版本, 选哪条全凭运气。覆盖语义等于
    "一条制度一个最新版本", 且 updated_at 能看出它最近被谁改的。
    """
    now = updated_at or _now()
    conn = _conn()
    try:
        conn.execute(
            """
            INSERT INTO org_facts (subject, content, source_task_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(subject) DO UPDATE SET
                content = excluded.content,
                source_task_id = excluded.source_task_id,
                updated_at = excluded.updated_at
            """,
            (subject, content, source_task_id, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return subject


def list_org_facts(*, source_task_id: str | None = None) -> list[dict]:
    clause = " WHERE source_task_id = ?" if source_task_id else ""
    params: tuple = (source_task_id,) if source_task_id else ()
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT {_ORG_FACT_COLS} FROM org_facts{clause} ORDER BY subject",  # noqa: S608
            params,
        ).fetchall()
    finally:
        conn.close()
    return _rows_to_dicts(_ORG_FACT_COLS, rows)


def delete_org_facts_by_source(source_task_id: str) -> int:
    """撤销某任务沉淀的全部事实, 返回删除条数。

    这是"可回溯"的另一半: 回溯能回答"这条哪来的", 撤销能回答"错了怎么办"。
    两者缺一, 组织事实就只是单向不可控的写入。
    """
    conn = _conn()
    try:
        cur = conn.execute(
            "DELETE FROM org_facts WHERE source_task_id = ?", (source_task_id,)
        )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


# ============================================================
# 自定义工作流（定义 CRUD —— 规则在 app/tasks/workflow.py, 这里只管落库）
# ============================================================

_WORKFLOW_COLS = (
    "workflow_id, pack_id, name, description, steps_json, default_employee_id, "
    "version, active, created_by, created_at, updated_at"
)


def _workflow_rows_to_dicts(rows: list[Any]) -> list[dict]:
    out = _rows_to_dicts(_WORKFLOW_COLS, rows)
    for d in out:
        d["active"] = bool(d.get("active"))
    return out


def create_workflow(
    *,
    workflow_id: str,
    pack_id: str,
    name: str,
    description: str = "",
    steps_json: str = "[]",
    default_employee_id: str = "",
    created_by: str = "",
) -> str:
    """建一条工作流定义, 返回 workflow_id。"""
    now = _now()
    conn = _conn()
    try:
        conn.execute(
            """
            INSERT INTO workflows
                (workflow_id, pack_id, name, description, steps_json,
                 default_employee_id, version, active, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?)
            """,  # noqa: S608 - 列名是模块常量, 无用户输入
            (
                workflow_id,
                pack_id,
                name,
                description,
                steps_json,
                default_employee_id,
                created_by,
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return workflow_id


def get_workflow(workflow_id: str) -> dict | None:
    """读一条工作流定义（不存在 ⇒ None）。"""
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT {_WORKFLOW_COLS} FROM workflows WHERE workflow_id = ?",  # noqa: S608
            (workflow_id,),
        ).fetchone()
        d = _row_to_dict(_WORKFLOW_COLS, row)
        if d is None:
            return None
        d["active"] = bool(d.get("active"))
        return d
    finally:
        conn.close()


def list_workflows(pack_id: str) -> list[dict]:
    """列某个包的全部工作流（含停用的 —— 管理页要显示"已停用"）。"""
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT {_WORKFLOW_COLS} FROM workflows WHERE pack_id = ? ORDER BY created_at, workflow_id",  # noqa: S608
            (pack_id,),
        ).fetchall()
        return _workflow_rows_to_dicts(rows)
    finally:
        conn.close()


def update_workflow(
    workflow_id: str,
    *,
    name: str,
    description: str,
    steps_json: str,
    default_employee_id: str = "",
) -> bool:
    """编辑一条工作流定义（`version` +1 ⇒ 已建任务的快照仍指向旧版, 不受影响）。

    ⭐ 编辑**不动**已建任务: 任务持有的是**快照**（`workflow_snapshot_json`）。
    """
    conn = _conn()
    try:
        cur = conn.execute(
            """
            UPDATE workflows
               SET name = ?, description = ?, steps_json = ?, default_employee_id = ?,
                   version = version + 1, updated_at = ?
             WHERE workflow_id = ?
            """,  # noqa: S608 - 列名是模块常量, 无用户输入
            (
                name,
                description,
                steps_json,
                default_employee_id,
                _now(),
                workflow_id,
            ),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def set_workflow_active(workflow_id: str, active: bool) -> bool:
    """停用 / 启用一条工作流。

    ⭐ 停用只影响「**新建任务时能不能选**」; 已建/在跑的任务靠快照,
      完全不受影响。
    """
    conn = _conn()
    try:
        cur = conn.execute(
            "UPDATE workflows SET active = ?, updated_at = ? WHERE workflow_id = ?",
            (1 if active else 0, _now(), workflow_id),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def delete_workflow(workflow_id: str) -> bool:
    """删一条工作流（**调用方**必须先确认它没被任何任务引用）。"""
    conn = _conn()
    try:
        cur = conn.execute(
            "DELETE FROM workflows WHERE workflow_id = ?", (workflow_id,)
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def count_tasks_using_workflow(workflow_id: str) -> int:
    """有多少个任务引用了这个工作流（删除保护靠它）。"""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE workflow_id = ? AND workflow_id != ''",
            (workflow_id,),
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


if __name__ == "__main__":  # pragma: no cover - 手工自检
    import sys
    import tempfile
    from pathlib import Path

    try:
        _self_check()
    except AssertionError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    print(json.dumps({"schemas": len(_SCHEMA), "indexes": len(_INDEXES)}, ensure_ascii=False))
