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
  5. 文档预览 (GET /{doc_id}/file 与 /{doc_id}/preview):
     → 上传时把原件落盘 (UPLOAD_DIR/{doc_id}{ext}, 文件名用服务端生成的
       doc_id 而非用户原始名 —— 后者含 ../ 就是路径穿越)
     → 预览端点沿用 check_document_permission, 权限不足返 404 (不 403,
       避免用状态码探测文档存在性)
     → PDF 走 /file 交给浏览器原生查看器 (保留版式), DOCX 后端转 HTML
================================================================
"""

import threading
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict

from app.api.deps import UserContext, get_current_user, require_permission
from app.knowledge.ingestion.ingest import (
    create_document_record,
    delete_document,
    get_document,
    list_documents,
    run_ingest,
    save_original_file,
)
from app.knowledge.ingestion.parser import MAX_FILE_SIZE, get_file_type
from app.permissions.retrieval_filter import compute_permitted_doc_ids
from app.permissions.row_adapter import to_checkable_doc

router = APIRouter(prefix="/api/documents", tags=["documents"])


def _user_to_dict(user: UserContext) -> dict:
    """构造 permissions 模块需要的 user dict.

    ⭐ 用 permissions.user_dict 的**唯一实现**:
      "permissions" 键只在真的有权限集时才带上 —— 空集与"没给"是两义,
      混起来会让直接 new 出来的 UserContext 变成"零权限"(连 public 都看不到)。
    """
    from app.permissions.user_dict import user_dict_for_permissions

    return user_dict_for_permissions(user)


@router.post("/upload")
def upload_document(
    file: UploadFile = File(...),
    user: UserContext = Depends(require_permission("doc:write")),
):
    """
    上传文档（异步导入，立即返回）

    请求: multipart/form-data, file 字段
    支持: .pdf / .docx / .md / .txt（≤20MB）

    返回:
        {"doc_id", "status": "processing"}
        进度通过 GET /api/documents 轮询（progress/stage 字段）

    ⭐ 需要 doc:write (2026-12-05 评审修复, P1): 此前只要求登录。上传的文档默认
      公开 + 已发布, 内容随即进入**所有人**的检索与 prompt —— 等于任何只读账号
      都能往共享知识库里投内容。写权限是 admin / editor 才有的。
    """
    filename = file.filename or ""
    file_type = get_file_type(filename)
    if not file_type:
        raise HTTPException(400, f"不支持的文件类型: {filename}（支持 PDF/DOCX/MD/TXT）")

    # ⭐ 2026-12-16 评审修复: **有界读取** (MAX+1 字节) 再判超限 ——
    #   此前先 file.file.read() 整文件进内存再比大小 ⇒ 20MB 上限形同虚设
    #   (内存先被超大请求打爆)。读满 MAX+1 即可判定"超限"。
    content = file.file.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(400, "文件超过 20MB 上限")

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

    # ⭐ 原件落盘 (文档预览的数据来源)。必须在起线程**之前**:
    #   此刻 doc_id 已生成、content 还在内存里, 是唯一能拿到"字节 + id"的机会。
    #   存不下也不阻断导入 (见 save_original_file 的注释) —— file_path 留空,
    #   该文档之后点预览会得到明确的"未保留原件"提示。
    file_path = save_original_file(doc_id, filename, content)
    if file_path:
        from app.knowledge.ingestion.ingest import _update_doc
        _update_doc(doc_id, file_path=file_path)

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
    # 投影由 permissions.row_adapter 独占: doc_status→status 的重命名曾在此
    # 与另外 4 处逐字手写, 漏改任一处的后果是"草稿静默变可见"(ADR-0003)。
    doc_dicts = [
        to_checkable_doc(d, context="api/documents.py:get_documents")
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
    doc_perm = to_checkable_doc(doc, context="api/documents.py:get_document_api")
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
# 文档预览 (GET /{doc_id}/file 与 GET /{doc_id}/preview)
# ============================================================
#
# 为什么要原件端点 + 预览端点两个, 而不是让前端直接拿原件自己转?
#   → DOCX 浏览器渲染不了, 转换必须发生在有 python-docx 的地方 (后端)。
#     PDF/MD/TXT 则应尽量走原件通道 (PDF 交给浏览器原生查看器, 保留版式),
#     强制全走后端转换会把 PDF 的排版也一起丢掉。

# 文档类型 → 原件的 Content-Type。PDF 必须是 application/pdf,
# 否则浏览器会当成未知二进制触发下载而不是内嵌预览。
_CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": ("application/vnd.openxmlformats-officedocument"
             ".wordprocessingml.document"),
    "markdown": "text/markdown; charset=utf-8",
    "text": "text/plain; charset=utf-8",
}

# 存量文档 (导入时未落盘原件) 的统一提示。
# ⚠️ 明确说清"为什么"和"怎么办", 而不是返回一个空白页或含糊的 404 ——
#   用户点预览得不到内容时, 必须知道是自己这份文档的锅, 且知道怎么解决。
_NO_ORIGINAL_DETAIL = "该文档为旧版本导入, 未保留原文件, 无法预览。请重新上传该文件。"


def _load_doc_for_preview(doc_id: str, user: UserContext) -> dict:
    """
    取文档 + 鉴权 + 解析出可读原件路径. 三种 404 在此统一。

    ⚠️ 权限不足返回 404 而非 403: 与既有 GET /{doc_id} 保持一致,
      避免通过状态码探测某文档是否存在 (存在性泄露)。
    """
    from app.config import settings
    from app.permissions.checker import check_document_permission

    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(404, "文档不存在")
    doc_perm = to_checkable_doc(doc, context="api/documents.py:download_document")
    allowed, _ = check_document_permission(doc_perm, _user_to_dict(user))
    if not allowed:
        raise HTTPException(404, "文档不存在")

    file_path = doc.get("file_path") or ""
    if not file_path:
        raise HTTPException(404, _NO_ORIGINAL_DETAIL)

    p = Path(file_path)
    # ⭐ 读盘前的最后一道防线: 即使 DB 里的路径被篡改/污染,
    #   也绝不把 UPLOAD_DIR 之外的文件吐出去。
    #   resolve() 消解 .. 与符号链接后再比对, 判 relative_to 才能防住软链绕过。
    root = Path(settings.UPLOAD_DIR).resolve()
    try:
        if not p.resolve().is_relative_to(root):
            raise HTTPException(404, "文档不存在")
    except (OSError, ValueError):
        # `from None`: 解析失败本身就是"不可用"的证据, 附在 404 的 __cause__ 上
        # 只会把路径细节带进日志/错误链, 对排查没有增量信息
        raise HTTPException(404, "文档不存在") from None
    if not p.is_file():
        # 记录在案但文件不在 (被外部删了/磁盘清理过) —— 如实说明, 不伪装成有
        raise HTTPException(404, "原文件已不存在, 请重新上传该文件。")
    return {"doc": doc, "path": p}


def _inline_disposition(name: str) -> str:
    """
    构造 Content-Disposition: inline 头.

    ⚠️ PDF 必须是 inline —— attachment 会让浏览器直接下载而不是内嵌预览,
      表现就是"点了一下什么都没发生, 文件倒是下来了"。

    ⚠️ 必须区分 filename= 与 filename*=UTF-8'':
      HTTP 头按 latin-1 编码, 中文名直接塞进 filename= 会抛
      UnicodeEncodeError → 整个响应 500 (实测踩过: "季度报告.md" 打不开预览)。
      所以 filename= 只在**纯 ASCII** 时给, 非 ASCII 一律只给 RFC 5987 的
      filename*=, 浏览器按标准解析 UTF-8 得到正确名字, 而不是乱码。
    """
    safe = (name or "document").replace('"', "").replace("\r", "").replace("\n", "")
    ascii_fallback = safe.encode("ascii", "replace").decode("ascii").replace("?", "_")
    return f"inline; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(safe)}"


@router.get("/{doc_id}/file")
def download_document_file(doc_id: str, user: UserContext = Depends(get_current_user)):
    """
    返回原始文件字节流 (前端用 blob URL 喂给浏览器原生查看器).

    必须走 Bearer header 鉴权, 所以前端不能直接 iframe src 指向这里 ——
    iframe/embed 无法带自定义 header, 会 401。前端 fetch 成 blob 再预览。
    """
    ctx = _load_doc_for_preview(doc_id, user)
    doc, path = ctx["doc"], ctx["path"]
    file_type = doc.get("type", "")
    return FileResponse(
        path,
        media_type=_CONTENT_TYPES.get(file_type, "application/octet-stream"),
        headers={"Content-Disposition": _inline_disposition(doc.get("name", ""))},
    )


@router.get("/{doc_id}/preview")
def preview_document(doc_id: str, user: UserContext = Depends(get_current_user)):
    """
    返回预览用内容 (由前端渲染)。

      markdown/text → 原文 (text/plain), 前端用 XMarkdown / <pre> 渲染
      docx          → 转换后的 HTML 片段 (text/html), iframe sandbox 载入
      pdf           → 不走这里: 走 /file 交给浏览器原生查看器, 保留 PDF 版式

    ⚠️ 此处**不适用**约定 #14 的静默降级: 用户主动点了预览, 静默失败
      等于"点了没反应", 比报错更难排查。转换异常直接 500 + 明确文案。
    """
    ctx = _load_doc_for_preview(doc_id, user)
    doc, path = ctx["doc"], ctx["path"]
    file_type = doc.get("type", "")

    if file_type == "pdf":
        raise HTTPException(
            400, "PDF 请使用 /file 端点预览 (浏览器原生查看器)"
        )

    raw = path.read_bytes()

    if file_type == "docx":
        from app.knowledge.ingestion.docx_to_html import docx_to_html
        try:
            html_body = docx_to_html(raw)
        except Exception as e:
            # `from e`: 保留原始异常链。转换失败要能追到具体是哪一步坏的
            # (zip 解包? 样式引用? 表格?), 只留一句"转换失败"等于把线索丢掉
            raise HTTPException(
                500, f"Word 文档转换失败: {type(e).__name__}: {e}"
            ) from e
        return Response(
            content=html_body,
            media_type="text/html; charset=utf-8",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    # markdown / text
    return Response(
        content=raw.decode("utf-8", errors="replace"),
        media_type="text/plain; charset=utf-8",
        headers={"X-Content-Type-Options": "nosniff"},
    )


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

    # Pydantic V2: class Config 已弃用 (V3 移除), 改 model_config
    model_config = ConfigDict(extra="forbid")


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
        # ⭐ 切片 5.3 之后 `documents.is_public` 是 **PG boolean** 列:
        #   传 smallint(1/0) 会被 PG 拒 ("expression is of type smallint")。
        #   SQLite 时代写 1/0 是因为那列是 INTEGER, 现在必须传原生 bool。
        updates["is_public"] = bool(req.is_public)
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
        from app.knowledge.ingestion.ingest import _update_doc, sync_document_permission_stores
        _update_doc(doc_id, **updates)
        # ⭐ SQLite 是定义层, 但图谱里的 Document 节点自带一份权限标签 (AGENTS.md #8):
        #   只写 SQLite ⇒ 图谱页/抽屉的黑名单判定读的是旧值。同步失败不回滚 SQLite
        #   (检索判定全部来自 SQLite, 不受影响), 但必须让调用方看见「没同步上」。
        neo4j_synced = sync_document_permission_stores(doc_id)
    else:
        neo4j_synced = True
    return {"ok": True, "updated": list(updates.keys()), "neo4j_synced": neo4j_synced}


# ============================================================
# Helpers
# ============================================================

# ⚠️ 本文件曾有一个逐字重复 3 遍的 `json_loads`, 另有 2 份同名实现散在
#   chat.py / graph.py。5 份解析器、两种语义(有的接受逗号分隔裸串) ——
#   对 `read_deny_user` 这种**黑名单**字段, 解析失败返回 [] 等于"不拦任何人",
#   失败方向落在宽松那一侧。读取侧实现已统一收进 permissions.row_adapter
#   (严格 + 记 warning), 宽松的那份留在 ingest.py 服务写入侧容错。
#   见 docs/adr/0003-document-row-projection.md。
