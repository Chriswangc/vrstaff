"""
================================================================
模块名: extensions.py
作用: 扩展源管理 API (MCP / 自定义 API / WeKnora 等)
     替代原 WeknoraManager 只读界面, 允许用户动态添加/启用/测试扩展源
================================================================
"""

import json
import logging
import sqlite3
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import UserContext, get_current_user, require_permission
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/extensions", tags=["extensions"])

#: ⭐ 内置数字员工 demo MCP server (P1 ⑦ "各自挂载 MCP 能力服务器")。
#: 计划 §3: 员工↔server 的绑定写在 config JSON 的 **employee_id** 字段 ——
#: 拓展管理页可直接改绑定/改风险档/启停, 改的瞬间就是改员工的能力。
#: 风险档是 **server 级**(同一 server 内所有工具共享); 要按工具分档就拆 server。
#: 仅供 employee 调用: config.employee_id 为空 = 未绑定, 任何员工都调不到它
#: (能力必须显式授予 —— 与动作总线"缺省最严"同一方向)。
BUILTIN_MCP_SERVERS: tuple[dict, ...] = (
    {
        "id": "hr_server",
        "name": "HR 事务系统 (demo)",
        "description": "入职工单/员工档案/权限申请 (可逆写, 自动执行+审计) — hr_assistant 专用",
        "risk": "WRITE",
        "script": "hr_server.py",
        "employee_id": "hr_assistant",
    },
    {
        "id": "finance_server",
        "name": "财务系统 (demo)",
        "description": "报销口径/报销提交(需审批)/报销查询 — finance 专用",
        "risk": "EXTERNAL",
        "script": "finance_server.py",
        "employee_id": "finance",
    },
    {
        "id": "sales_server",
        "name": "销售系统 (demo)",
        "description": "线索登记/商机查询与推进 (可逆写) — sales 专用",
        "risk": "WRITE",
        "script": "sales_server.py",
        "employee_id": "sales",
    },
    {
        "id": "ops_server",
        "name": "运营数据系统 (demo)",
        "description": "经营指标/报表草稿 (只读) — ops 专用",
        "risk": "READ",
        "script": "ops_server.py",
        "employee_id": "ops",
    },
    # ⭐⭐⭐ 新增工作区能力 (P1/P2 — 数字员工真实执行):
    #   workspace_server (read/write/edit, WRITE 档) —— it_support 工具三件套,
    #     自动放行 (可逆写) + 审计, 路径严格落在 WORKSPACE_DIR 之内。
    #   shell_server (bash, DESTRUCTIVE 档) —— 任意 shell 命令, 每次必审批。
    #     WORKSPACE_DIR 作为 cwd 注入 (与 MCP_STATE_DIR 同款 env 通道)。
    #   绑定 it_support 试点, 拓展管理页可改 employee_id 调整授权。
    #   安全模型见 mcp_servers/_workspace.py 头注释 + specs/task-action-spec.md §5。
    {
        "id": "workspace_server",
        "name": "工作区文件 (demo)",
        "description": "read/write/edit 三件套, 路径白名单 WORKSPACE_DIR — it_support 试点 (可逆写, 自动执行+审计)",
        "risk": "WRITE",
        "script": "workspace_server.py",
        "employee_id": "it_support",
    },
    {
        "id": "shell_server",
        "name": "工作区 Shell (demo)",
        "description": "bash 单工具, cwd=WORKSPACE_DIR, DESTRUCTIVE 每条必审批 — it_support 试点",
        "risk": "DESTRUCTIVE",
        "script": "shell_server.py",
        "employee_id": "it_support",
    },
)

#: server 脚本目录: backend/mcp_servers/
_MCP_SERVER_DIR = Path(__file__).resolve().parents[2] / "mcp_servers"


def ensure_builtin_mcp_servers() -> list[str]:
    """幂等注册内置 demo MCP server, 返回 id 列表。

    真正的写入在 _ensure_extensions_table 内(与 WeKnora 内置同一处,
    保证任何首次触达 extensions 表的路径都会带上它们); 本函数是给
    lifespan / 演示脚本 / 测试的显式入口。
    """
    _ensure_extensions_table()
    return [s["id"] for s in BUILTIN_MCP_SERVERS]


class ExtensionCreate(BaseModel):
    """
    新建 / 更新扩展源的请求体。

    ⚠️ 字段**必须是 Optional 且默认 None**, 不能给非 None 默认值:
    同名 POST 走的是 upsert 分支 (写 UPDATE), 所以"没传的字段"必须能被
    区分于"传了默认值"。若 `enabled` 默认 True、`config` 默认 {}、
    `description` 默认 "", 那么一个只想改描述的 POST 会顺手把
    **被禁用的源重新启用**、把它的 config 覆盖成空 —— 源重新开始
    被每次检索调用, 且带着空配置。
    """
    name: str = Field(..., min_length=1, max_length=128)
    description: str | None = None
    type: str | None = Field(None, pattern="^(mcp|api|weknora)$")
    config: dict | None = None
    enabled: bool | None = None


class ExtensionUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    config: dict | None = None
    enabled: bool | None = None


class ExtensionTestRequest(BaseModel):
    query: str = "test query"


class Extension(BaseModel):
    id: str
    name: str
    description: str
    type: str
    config: dict
    enabled: bool
    status: str
    created_at: str
    updated_at: str


def _conn():
    return sqlite3.connect(settings.SQLITE_PATH)


def _ensure_extensions_table():
    conn = _conn()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS extensions (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                type TEXT NOT NULL,
                config TEXT DEFAULT '{}',
                enabled INTEGER DEFAULT 1,
                status TEXT DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        # ⚠️ 写入侧去重不能只靠应用层的 "SELECT ... LIMIT 1 然后 UPDATE":
        #   那是 TOCTOU —— 两个并发 POST(双击/重试) 之间仍会各插一行,
        #   而 list_enabled() 的读侧去重只保证"不重复调用", 保证不了数据不脏。
        #   UNIQUE 约束才是数据库级的最后一道闸。
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_extensions_name ON extensions(name)"
            )
        except sqlite3.IntegrityError:
            # 存量脏数据里有同名行(实测 93 行 / 仅 5 个 name) → 建索引失败。
            # 此时退化成"读侧去重 + 写侧 upsert"的应用层方案, 功能不受影响,
            # 但必须报出来: 否则没人知道库里还有重复行, 也无从判断何时能清理。
            dup = conn.execute(
                "SELECT name, COUNT(*) c FROM extensions GROUP BY name HAVING c > 1"
            ).fetchall()
            logger.warning(
                "[extensions] name 唯一索引创建失败: 库中仍有 %d 个同名扩展源 "
                "(如 %s)。读侧已去重, 功能正常; 清理重复行后可自动建立约束。",
                len(dup), ", ".join(str(r[0]) for r in dup[:3]),
            )
        now = datetime.now(UTC).isoformat()
        conn.execute("""
            INSERT OR IGNORE INTO extensions
                (id, name, description, type, config, enabled, status, created_at, updated_at)
            VALUES ('ext_weknora_builtin', 'WeKnora (内置)',
                    '默认外部知识库, 不可删除', 'weknora', '{}', 1, 'active',
                    ?, ?)
        """, (now, now))
        # ⭐ 内置数字员工 demo MCP server (P1 ⑦): 与 WeKnora 内置同一先例 ——
        #   INSERT OR IGNORE 以 **id** 为键, 用户在拓展管理里的编辑(改绑定/
        #   改风险档/启停)不会被启动重种子覆盖; 删除后重启会回来(demo 组件)。
        for s in BUILTIN_MCP_SERVERS:
            config = json.dumps(
                {
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": [str(_MCP_SERVER_DIR / s["script"])],
                    "risk": s["risk"],
                    "employee_id": s["employee_id"],
                },
                ensure_ascii=False,
            )
            conn.execute(
                """
                INSERT OR IGNORE INTO extensions
                    (id, name, description, type, config, enabled, status,
                     created_at, updated_at)
                VALUES (?, ?, ?, 'mcp', ?, 1, 'active', ?, ?)
                """,
                (s["id"], s["name"], s["description"], config, now, now),
            )
        conn.commit()
    finally:
        conn.close()


def _row_to_ext(row) -> Extension:
    return Extension(
        id=row[0], name=row[1], description=row[2] or "", type=row[3],
        config=json.loads(row[4] or "{}"),
        enabled=bool(row[5]), status=row[6],
        created_at=row[7], updated_at=row[8],
    )


def _dedup_by_name(rows) -> list:
    """
    按 name 去重, **保留最近修改过的那条**。

    ⚠️ 顺序敏感: 必须先按 updated_at DESC 排序再"每个 name 只留第一条"。
    随便留哪条都不行 —— 重复行里最新配置才代表用户当前意图, 而"最早那条"
    会让用户编辑保存后看不到效果(读侧返回的根本不是他改的那一行)。

    SQLite 在 DESC 排序下把 NULL 排到最后, 所以 updated_at 缺失的脏数据
    会正确地让位给有时间的行。
    """
    seen: set[str] = set()
    unique: list = []
    for r in rows:
        name = r[1]
        if name in seen:
            continue
        seen.add(name)
        unique.append(r)
    return unique


def list_all():
    """
    列出所有扩展源 (UI + 状态汇总用)。

    ⚠️ 同样要去重: 库里可能有历史遗留的同名行(实测 93 行 / 仅 5 个 name)。
    不去重的话, 用户在列表里会看到 13 条一模一样的源, 分不清哪条才是
    真正生效的那条 —— 点开编辑也会编辑到一条读侧永远不会返回的行。
    """
    _ensure_extensions_table()
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, name, description, type, config, enabled, status, created_at, updated_at "
            "FROM extensions ORDER BY updated_at DESC, created_at DESC"
        ).fetchall()
        return [_row_to_ext(r) for r in _dedup_by_name(rows)]
    finally:
        conn.close()


def list_enabled():
    """
    RAG 检索内部调用: 仅返回已启用扩展源.

    ⚠️ 必须按 name 去重 (取最近修改过的那条):
    历史版本对 name 没有唯一性约束, 重复提交会不断追加行 —— 本机实测
    93 行 / 仅 5 个不同 name。不去重的话, 每次检索会把同一个源重复调用
    十几遍: 变慢、日志刷屏、外部 API 配额被白白消耗。
    写入侧已改成同名 upsert + UNIQUE 索引, 这里再去重是为了**存量脏数据
    也能立刻受益** —— 只修写入的话, 老库要等用户手工清理才会好转。
    """
    _ensure_extensions_table()
    conn = _conn()
    try:
        # ⚠️ 这里的 _conn() **不设 row_factory** (返回 tuple), 所以按 r[1] 取列名。
        # 写成 r["name"] 会 TypeError → 整个 list_enabled 抛异常 → 五路检索的
        # 扩展源路彻底失效。
        #
        # (别改成给 _conn() 加 row_factory: 它被本模块所有函数共用, 一改就波及
        #  全部调用点, 属于超出本次修复范围的行为变更。)
        rows = conn.execute(
            "SELECT id, name, description, type, config, enabled, status, created_at, updated_at "
            "FROM extensions WHERE enabled=1 ORDER BY updated_at DESC, created_at DESC"
        ).fetchall()
        return [_row_to_ext(r) for r in _dedup_by_name(rows)]
    finally:
        conn.close()


def get_by_id(ext_id: str):
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT id, name, description, type, config, enabled, status, created_at, updated_at "
            "FROM extensions WHERE id=?",
            (ext_id,),
        ).fetchone()
        return _row_to_ext(row) if row else None
    finally:
        conn.close()


@router.get("", response_model=dict)
def list_extensions(_: UserContext = Depends(get_current_user)):
    """列出所有扩展源 (内置 + 用户添加)."""
    return {"extensions": [e.model_dump() for e in list_all()]}


@router.post("", status_code=201, response_model=dict)
def create_extension(
    req: ExtensionCreate,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """
    添加扩展源. 仅 admin.

    ⚠️ 同名即更新 (upsert), 不是每次都新增 —— 这是修一个真实问题:
    原来对 name 没有任何唯一性约束, 重复提交同一个源会一直插新行。
    后果不只是数据脏: `list_enabled()` 会把 N 条同名副本全返回,
    于是**每次检索把同一个源重复调用 N 遍** —— 检索变慢、日志刷屏、
    外部 API 配额被白白消耗 (本机实测 93 行 / 5 个 name / 70 行 enabled,
    一次检索打了 75 条扩展源告警)。

    同名视为"用户想改这个源", 而不是"想再建一个" —— 这也符合 PUT 语义,
    用户不需要先查一遍列表才知道能不能 POST。

    ⚠️ upsert 分支只写**调用方真的传了**的字段。字段若带非 None 默认值,
    一个只想改描述的 POST 会顺手把被禁用的源重新启用、把 config 覆盖成空 ——
    源重新开始被每次检索调用, 且带着空配置。这比改动前(POST 总是新建行、
    不动存量)严格更差。
    """
    _ensure_extensions_table()
    now = datetime.now(UTC).isoformat()
    conn = _conn()
    try:
        # ⚠️ 必须与 list_enabled() 的去重键**完全一致**
        #   (updated_at DESC, created_at DESC 取第一条)。
        #   曾经这里按 created_at ASC 取最早那条, 而读侧保留最新的那条 ——
        #   于是"用户编辑了一条陈旧重复行"会更新到读侧根本不会返回的那一行,
        #   表现为"保存成功但没生效", 且没有任何报错。
        existing = conn.execute(
            "SELECT id FROM extensions WHERE name = ? "
            "ORDER BY updated_at DESC, created_at DESC LIMIT 1",
            (req.name,),
        ).fetchone()
        if existing:
            # 下标 0 = id, 与 _row_to_ext 的取值方式一致 (_conn() 不设 row_factory)
            ext_id = existing[0]
            # 只写调用方显式传了的字段; 其余保持原值
            updates: dict = {}
            if req.description is not None:
                updates["description"] = req.description
            if req.type is not None:
                updates["type"] = req.type
            if req.config is not None:
                updates["config"] = json.dumps(req.config, ensure_ascii=False)
            if req.enabled is not None:
                updates["enabled"] = 1 if req.enabled else 0
                # status 只在显式给了 enabled 时才跟着变 ——
                # 否则一次"只改描述"的 POST 会把一个已停用的源重新标成 active
                updates["status"] = "active" if req.enabled else "inactive"
            if not updates:
                # 一个字段都没传 → 什么都不该改 (否则会把现有配置清空)
                return {"id": ext_id, "ok": True, "updated": False, "fields": []}
            updates["updated_at"] = now
            set_clause = ", ".join(f"{k}=?" for k in updates)
            conn.execute(
                f"UPDATE extensions SET {set_clause} WHERE id=?",
                (*updates.values(), ext_id),
            )
            conn.commit()
            return {
                "id": ext_id,
                "ok": True,
                "updated": True,
                "fields": sorted(updates.keys()),
            }

        # 新建分支: 这里才能用默认值 (调用方确实没提供过)
        ext_id = f"ext_{uuid.uuid4().hex[:12]}"
        conn.execute(
            "INSERT INTO extensions (id, name, description, type, config, enabled, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
            (ext_id, req.name, req.description or "", req.type or "api",
             json.dumps(req.config or {}, ensure_ascii=False),
             1 if (req.enabled is None or req.enabled) else 0,
             now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {"id": ext_id, "ok": True, "updated": False, "fields": []}


@router.put("/{ext_id}", response_model=dict)
def update_extension(
    ext_id: str,
    req: ExtensionUpdate,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """修改扩展源. 仅 admin. 内置 WeKnora 不可修改."""
    if ext_id == "ext_weknora_builtin":
        raise HTTPException(400, "内置 WeKnora 不可修改, 只能启用/禁用")

    existing = get_by_id(ext_id)
    if not existing:
        raise HTTPException(404, "扩展源不存在")

    updates = {}
    if req.name is not None:
        updates["name"] = req.name
    if req.description is not None:
        updates["description"] = req.description
    if req.config is not None:
        updates["config"] = json.dumps(req.config, ensure_ascii=False)
    if req.enabled is not None:
        updates["enabled"] = 1 if req.enabled else 0
        updates["status"] = "active" if req.enabled else "inactive"

    if not updates:
        return {"ok": True, "updated": []}

    updates["updated_at"] = datetime.now(UTC).isoformat()
    set_clause = ", ".join(f"{k}=?" for k in updates.keys())
    conn = _conn()
    try:
        conn.execute(
            f"UPDATE extensions SET {set_clause} WHERE id=?",
            (*updates.values(), ext_id),
        )
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "updated": list(updates.keys())}


@router.delete("/{ext_id}", response_model=dict)
def delete_extension(
    ext_id: str,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """删除扩展源. 仅 admin. 内置 WeKnora 不可删."""
    if ext_id == "ext_weknora_builtin":
        raise HTTPException(400, "内置 WeKnora 不可删除")

    existing = get_by_id(ext_id)
    if not existing:
        raise HTTPException(404, "扩展源不存在")

    conn = _conn()
    try:
        conn.execute("DELETE FROM extensions WHERE id=?", (ext_id,))
        conn.commit()
    finally:
        conn.close()
    return {"deleted": True, "id": ext_id}


@router.post("/{ext_id}/test", response_model=dict)
async def test_extension(
    ext_id: str,
    req: ExtensionTestRequest,
    user: UserContext = Depends(require_permission("user:manage")),
):
    """测试扩展源: 发送测试 query, 返回原始结果. 仅 admin."""
    ext = get_by_id(ext_id)
    if not ext:
        raise HTTPException(404, "扩展源不存在")

    try:
        results = await dispatch_query(ext, req.query)
        return {"ok": True, "result_count": len(results), "results": results[:5]}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


@router.get("/status", response_model=dict)
def extensions_status(_: UserContext = Depends(get_current_user)):
    """汇总所有扩展源状态 (健康检查面板用)."""
    all_ext = list_all()
    return {
        "total": len(all_ext),
        "enabled": sum(1 for e in all_ext if e.enabled),
        "active": sum(1 for e in all_ext if e.status == "active"),
        "by_type": {
            t: sum(1 for e in all_ext if e.type == t)
            for t in {e.type for e in all_ext}
        },
    }


# ============================================================
# Dispatch: RAG 检索内部调用入口
# ============================================================

async def dispatch_query(ext, query: str) -> list[dict]:
    """按 ext.type 分发到对应检索器. RAG 流程用.

    ext 兼容 Extension 对象与 dict (graph_rag 的 list_enabled 场景).
    """
    et = ext.get("type") if isinstance(ext, dict) else ext.type
    econfig = ext.get("config") if isinstance(ext, dict) else ext.config
    if et == "weknora":
        from app.retrieval.weknora_client import search_weknora
        return search_weknora(query)

    if ext.type == "mcp":
        from app.retrieval.mcp_client import search_mcp
        raw = await search_mcp(query, econfig)
        return [
            {"source": "mcp", "id": r.get("id", ""),
             "content": r.get("content", ""),
             "title": r.get("title", ""),
             "score": r.get("score", 1.0)}
            for r in raw
        ]

    if ext.type == "api":
        from app.retrieval.custom_api_client import search_custom_api
        raw = search_custom_api(query, econfig)
        return [
            {"source": "api", "id": r.get("id", ""),
             "content": r.get("content", ""),
             "title": r.get("title", ""),
             "score": r.get("score", 1.0)}
            for r in raw
        ]

    raise ValueError(f"Unknown extension type: {et}")
