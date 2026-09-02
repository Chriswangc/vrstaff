"""
================================================================
模块名: documents.py
作用: 文档导入 API — 异步上传/列表轮询/删除

设计思路:
  1. 异步任务模型（解决 LLM 抽取 10-60 秒阻塞）:
     → upload 只做校验 + 建记录(status=processing) + 起后台线程，秒回
     → 流水线在 daemon 线程执行，进度实时写 SQLite
     → 前端轮询 GET /api/documents 拿 progress/stage 渲染进度条
  2. def 而非 async def：文件读取 + 线程启动都很快，
     但保持 def 让 FastAPI 走线程池，与项目其他端点一致
  3. 导入中禁止删除（409）：后台线程还在写各存储，删了会留脏数据
================================================================
"""

import threading

from fastapi import APIRouter, UploadFile, File, HTTPException

from app.ingestion.ingest import (
    create_document_record, run_ingest, list_documents,
    delete_document, get_document,
)
from app.ingestion.parser import get_file_type, MAX_FILE_SIZE


router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload")
def upload_document(file: UploadFile = File(...)):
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

    # 建记录（processing）+ 起后台线程跑流水线，秒回
    doc_id = create_document_record(filename, file_type, len(content))

    t = threading.Thread(
        target=run_ingest, args=(doc_id, filename, content),
        daemon=True, name=f"ingest-{doc_id}",
    )
    t.start()

    return {"doc_id": doc_id, "name": filename, "status": "processing"}


@router.get("")
def get_documents():
    """
    获取文档列表（含导入进度，前端 2 秒轮询）
    """
    return {"documents": list_documents()}


@router.get("/{doc_id}")
def get_document_api(doc_id: str):
    """获取单个文档（含进度/错误信息）"""
    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(404, "文档不存在")
    return doc


@router.delete("/{doc_id}")
def remove_document(doc_id: str):
    """
    删除文档（清理链：ChromaDB 分块 + Neo4j Document 节点 + SQLite + BM25 重建）
    导入进行中返回 409 拒绝删除。
    """
    doc = get_document(doc_id)
    if not doc:
        raise HTTPException(404, "文档不存在")
    if doc.get("status") == "processing":
        raise HTTPException(409, "导入进行中，请等待完成后再删除")

    if not delete_document(doc_id):
        raise HTTPException(404, "文档不存在")
    return {"deleted": True, "doc_id": doc_id}