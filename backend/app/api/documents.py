"""
================================================================
模块名: documents.py
作用: 文档导入 API — 异步上传/列表轮询/删除 (已加 auth + 权限过滤)

设计思路:
  1. 异步任务模型（解决 LLM 抽取 10-60 秒阻塞）:
     → upload 只做校验 + 建记录(status=processing) + 起后台线程，秒回
     → 流水线在 daemon 线程执行，进度实时写 SQLite
     → 前端轮询 GET /api/documents 拿 progress/stage 渲染进度条
  2. def 而非 async def：文件读取 + 线程启动都很快，
     但保持 def 让 FastAPI 走线程池，与项目其他端点一致
  3. 导入中禁止删除（409）：后台线程还在写各存储，删了会留脏数据
  4. 权限隔离 (⭐ SPEC 2.2):
     → 所有端点 Depends(get_current_user)
     → list/get 仅返回当前用户 permitted_doc_ids 内的文档
     → upload 自动写入 author_id = current_user.id + team_id
     → delete 仅允许作者或 admin
================================================================
"""

import threading

from fastapi import APIRouter, UploadFile, File, HTTPException, Depends
from pydantic import BaseModel

from app.ingestion.ingest import (
    create_document_record, run_ingest, list_documents,
    delete_document, get_document,
)
from app.ingestion.parser import get_file_type, MAX_FILE_SIZE
from app.api.deps import get_current_user, UserContext, require_permission
from app.permissions.retrieval_filter import compute_permitted_doc_ids


router = APIRouter(prefix="/api/documents", tags=["documents"])


def _user_to_dict(user: UserContext) -> dict:
    """构造 permissions 模块需要的 user dict."""
    return {
        "id": user.id,
        "roles": list(user.roles),
        "team_id": user.team_id,
    }


@router.post("/upload")
def upload_document(
    file: UploadFile = File(...),
    user: UserContext = Depends(get_current_user),
):
    """
    上传文档（异步导入，立即返回）

    请求: multipart/form-data, file 字段
    支持: .pdf / .docx / .md / .txt（≤20MB）

    返回:
        {"doc_id", "status": "processing"}
        进度通过 GET /api/documents 轮询（progress/stage 字段）
    """
    filename = file.filename or ""
    file_type = get_file_type(filename)
    if not file_type:
        raise HTTPException(400, f"不支持的文件类型: {filename}（支持 PDF/DOCX/MD/TXT）")

    content = file.file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(400, f"文件超过 20MB 上限（当前 {len(content)/1024/1024:.1f}MB）")

    # 建记录（processing）+ 写入 author/team/security_level 元数据
    # 默认 public=1 / security=public / status=published, 作者可在权限面板修改
    doc_id = create_document_record(
        filename=filename,
        file_type=file_type,
        size=len(content),
        author_id=user.id,
        team_id=user.team_id or "team_default",
        is_public=True,
        security_level="public",
    )

    t = threading.Thread(
        target=run_ingest, args=(doc_id, filename, content),
        daemon=True, name=f"ingest-{doc_id}",
    )
    t.start()

    return {"doc_id": doc_id, "name": filename, "status": "processing"}


@router.get("")
def get_documents(user: UserContext = Depends(get_current_user)):
    """
    获取文档列表（含导入进度，前端 2 秒轮询）
    仅返回当前用户 permitted_doc_ids 内的文档.
    """
    all_docs = list_documents()
    user_dict = _user_to_dict(user)
    # 构造 permissions 模块需要的 doc dict
    doc_dicts = [
        {
            "id": d["id"],
            "author_id": d.get("author_id"),
            "team_id": d.get("team_id", "team_default"),
            "is_public": bool(d.get("is_public", 1)),
            "status": d.get("doc_status", "published"),
            "read_deny_user": json_loads(d.get("read_deny_user", "[]")),
            "security_level": d.get("security_level", "public"),
        }
        for d in all_docs
    ]
    permitted_ids = set(compute_permitted_doc_ids(doc_dicts, user_dict))
    return {"documents": [d for d in all_docs if d["id"] in permitted_ids]}


@router.get("/{doc_id}")
def get_document_api(
    doc_id: str,
    user: UserContext = Depends(get_current_user),
):
    """获取单个文档（含进度/错误信息）. 无权限 → 404 隔离."""
    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(404, "文档不存在")
    doc_perm = {
        "id": doc["id"],
        "author_id": doc.get("author_id"),
        "team_id": doc.get("team_id", "team_default"),
        "is_public": bool(doc.get("is_public", 1)),
        "status": doc.get("doc_status", "published"),
        "read_deny_user": json_loads(doc.get("read_deny_user", "[]")),
        "security_level": doc.get("security_level", "public"),
    }
    from app.permissions.checker import check_document_permission
    allowed, _ = check_document_permission(doc_perm, _user_to_dict(user))
    if not allowed:
        raise HTTPException(404, "文档不存在")
    return doc


@router.delete("/{doc_id}")
def remove_document(
    doc_id: str,
    user: UserContext = Depends(get_current_user),
):
    """
    删除文档（清理链：ChromaDB 分块 + Neo4j Document 节点 + SQLite + BM25 重建）
    导入进行中返回 409 拒绝删除。
    仅作者或 admin (有 doc:delete:any) 可删.
    """
    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(404, "文档不存在")
    if doc.get("status") == "processing":
        raise HTTPException(409, "导入进行中，请等待完成后再删除")
    # 权限: 作者 或 admin
    is_author = doc.get("author_id") == user.id
    if not (is_author or user.has_permission("doc:delete:any")):
        raise HTTPException(403, "无权删除此文档")

    if not delete_document(doc_id):
        raise HTTPException(404, "文档不存在")
    return {"deleted": True, "doc_id": doc_id}


# ============================================================
# 文档权限管理 (PUT /api/documents/{id}/permissions)
# ============================================================

class PermissionsUpdate(BaseModel):
    """权限字段更新请求体."""
    is_public: bool | None = None
    security_level: str | None = None  # public/internal/confidential
    doc_status: str | None = None  # draft/published/archived
    read_deny_user: list[str] | None = None
    team_id: str | None = None  # 所属团队 (可转移文档归属团队)

    class Config:
        extra = "forbid"


@router.put("/{doc_id}/permissions")
def update_document_permissions(
    doc_id: str,
    req: PermissionsUpdate,
    user: UserContext = Depends(get_current_user),
):
    """修改文档权限字段. 仅作者或 admin (有 doc:permission:manage) 可改."""
    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(404, "文档不存在")
    is_author = doc.get("author_id") == user.id
    if not (is_author or user.has_permission("doc:permission:manage")):
        raise HTTPException(403, "无权修改此文档权限")
    updates: dict = {}
    if req.is_public is not None:
        updates["is_public"] = 1 if req.is_public else 0
    if req.security_level is not None:
        if req.security_level not in ("public", "internal", "confidential"):
            raise HTTPException(400, "security_level must be public/internal/confidential")
        updates["security_level"] = req.security_level
    if req.doc_status is not None:
        if req.doc_status not in ("draft", "published", "archived"):
            raise HTTPException(400, "doc_status must be draft/published/archived")
        updates["doc_status"] = req.doc_status
    if req.read_deny_user is not None:
        import json as _json
        updates["read_deny_user"] = _json.dumps(req.read_deny_user, ensure_ascii=False)
    if req.team_id is not None:
        if not req.team_id.strip():
            raise HTTPException(400, "team_id 不能为空")
        updates["team_id"] = req.team_id.strip()
    if updates:
        from app.ingestion.ingest import _update_doc
        _update_doc(doc_id, **updates)
    return {"ok": True, "updated": list(updates.keys())}


# ============================================================
# Helpers
# ============================================================

def json_loads(s: str | None) -> list:
    """安全解析 JSON list, 失败返回 []."""
    import json as _json
    if not s:
        return []
    try:
        v = _json.loads(s)
        return v if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []
