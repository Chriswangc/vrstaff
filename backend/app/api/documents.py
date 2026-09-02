"""
================================================================
模块名: documents.py
作用: 文档导入 API — 上传/列表/删除（PDF/MD/DOCX/TXT）

设计思路:
  1. 为什么 upload 用 def 而非 async def？
     → 导入含 LLM 抽取（8 块 × 数秒），async def 里跑同步 LLM 调用
       会阻塞事件循环拖垮所有请求
     → def 端点 FastAPI 自动放入线程池，长任务不干扰其他请求
  2. 同名幂等：ingest_document 内部检测同名先删除清理，API 层不管
  3. 上传为同步请求（导入完成才返回），前端 loading 展示进度感
================================================================
"""

from fastapi import APIRouter, UploadFile, File, HTTPException

from app.ingestion.ingest import ingest_document, list_documents, delete_document
from app.ingestion.parser import get_file_type


router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/upload")
def upload_document(file: UploadFile = File(...)):
    """
    上传并导入文档（同步完成：解析→分块→向量化→LLM抽取→图谱）

    请求: multipart/form-data, file 字段
    支持: .pdf / .docx / .md / .txt（≤20MB）

    返回:
        {"doc_id", "name", "type", "chunk_count",
         "entity_count", "relation_count", "status"}
        status: "ok" 全部完成 / "partial" 仅向量化（LLM 抽取失败降级）
    """
    filename = file.filename or ""
    if not get_file_type(filename):
        raise HTTPException(400, f"不支持的文件类型: {filename}（支持 PDF/DOCX/MD/TXT）")

    try:
        content = file.file.read()
        result = ingest_document(filename, content)
        return result
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"导入失败: {type(e).__name__}: {e}")


@router.get("")
def get_documents():
    """获取已导入文档列表（按时间倒序）"""
    return {"documents": list_documents()}


@router.delete("/{doc_id}")
def remove_document(doc_id: str):
    """
    删除文档（清理链：ChromaDB 分块 + Neo4j Document 节点 + SQLite + BM25 重建）
    """
    if not delete_document(doc_id):
        raise HTTPException(404, "文档不存在")
    return {"deleted": True, "doc_id": doc_id}