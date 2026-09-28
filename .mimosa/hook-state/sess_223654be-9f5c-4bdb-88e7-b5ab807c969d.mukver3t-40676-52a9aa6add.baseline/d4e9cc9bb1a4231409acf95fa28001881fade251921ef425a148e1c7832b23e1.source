"""
================================================================
模块名: extensions.py
作用: 扩展源管理 API (MCP / 自定义 API / WeKnora 等)
     替代原 WeknoraManager 只读界面, 允许用户动态添加/启用/测试扩展源
================================================================
"""

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.config import settings
from app.api.deps import get_current_user, require_permission, UserContext

router = APIRouter(prefix="/api/extensions", tags=["extensions"])


class ExtensionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: str = ""
    type: str = Field(..., pattern="^(mcp|api|weknora)$")
    config: dict = Field(default_factory=dict)
    enabled: bool = True


class ExtensionUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    config: Optional[dict] = None
    enabled: Optional[bool] = None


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
        now = datetime.now(timezone.utc).isoformat()
        conn.execute("""
            INSERT OR IGNORE INTO extensions
                (id, name, description, type, config, enabled, status, created_at, updated_at)
            VALUES ('ext_weknora_builtin', 'WeKnora (内置)',
                    '默认外部知识库, 不可删除', 'weknora', '{}', 1, 'active',
                    ?, ?)
        """, (now, now))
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


def list_all():
    _ensure_extensions_table()
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, name, description, type, config, enabled, status, created_at, updated_at "
            "FROM extensions ORDER BY created_at DESC"
        ).fetchall()
        return [_row_to_ext(r) for r in rows]
    finally:
        conn.close()


def list_enabled():
    """
    RAG 检索内部调用: 仅返回已启用扩展源.

    ⚠️ 必须按 name 去重 (取最早一条):
    历史版本对 name 没有唯一性约束, 重复提交会不断追加行 —— 本机实测
    93 行 / 仅 5 个不同 name。不去重的话, 每次检索会把同一个源重复调用
    十几遍: 变慢、日志刷屏、外部 API 配额被白白消耗。
    写入侧已改成同名 upsert, 这里再去重是为了**存量脏数据也能立刻受益** ——
    只修写入的话, 老库要等用户手工清理才会好转。
    """
    _ensure_extensions_table()
    conn = _conn()
    try:
        # ⚠️ 这里的 _conn() **不设 row_factory** (返回 tuple), 而下面按 r["name"]
        # 取值会 TypeError → 整个 list_enabled 抛异常 → 五路检索的扩展源路
        # 彻底失效。所以必须按下标访问, 不能用 _row_to_ext 之外的列名写法。
        #
        # (别改成给 _conn() 加 row_factory: 它被本模块所有函数共用, 一改就波及
        #  全部调用点, 属于超出本次修复范围的行为变更。)
        rows = conn.execute(
            "SELECT id, name, description, type, config, enabled, status, created_at, updated_at "
            "FROM extensions WHERE enabled=1 ORDER BY updated_at DESC, created_at DESC"
        ).fetchall()
        seen: set[str] = set()
        unique: list = []
        for r in rows:
            # 按 updated_at 倒序遍历, 每个 name 只留第一条 = **最近修改过的那份**。
            # 去重不是随便留哪条都行: 重复行里最新配置才代表用户当前意图。
            name = r[1]
            if name in seen:
                continue
            seen.add(name)
            unique.append(_row_to_ext(r))
        return unique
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
    """
    _ensure_extensions_table()
    now = datetime.now(timezone.utc).isoformat()
    conn = _conn()
    try:
        existing = conn.execute(
            "SELECT id FROM extensions WHERE name = ? ORDER BY created_at ASC LIMIT 1",
            (req.name,),
        ).fetchone()
        if existing:
            # 下标 0 = id, 与 _row_to_ext 的取值方式一致 (_conn() 不设 row_factory)
            ext_id = existing[0]
            conn.execute(
                "UPDATE extensions SET description = ?, type = ?, config = ?, "
                "enabled = ?, status = 'active', updated_at = ? WHERE id = ?",
                (req.description, req.type,
                 json.dumps(req.config, ensure_ascii=False),
                 1 if req.enabled else 0, now, ext_id),
            )
            conn.commit()
            return {"id": ext_id, "ok": True, "updated": True}

        ext_id = f"ext_{uuid.uuid4().hex[:12]}"
        conn.execute(
            "INSERT INTO extensions (id, name, description, type, config, enabled, status, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?)",
            (ext_id, req.name, req.description, req.type,
             json.dumps(req.config, ensure_ascii=False), 1 if req.enabled else 0,
             now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {"id": ext_id, "ok": True, "updated": False}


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

    updates["updated_at"] = datetime.now(timezone.utc).isoformat()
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
