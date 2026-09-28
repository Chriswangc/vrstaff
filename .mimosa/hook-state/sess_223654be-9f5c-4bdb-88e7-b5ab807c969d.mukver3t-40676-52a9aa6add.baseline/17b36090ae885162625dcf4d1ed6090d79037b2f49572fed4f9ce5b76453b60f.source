"""
================================================================
模块名: parser.py
作用: 文档解析 — PDF / Word / Markdown / TXT → 纯文本

设计思路:
  1. 为什么按扩展名分发而非自动嗅探？
     → 上传场景用户明确知道文件类型，扩展名分发简单可靠
     → 自动嗅探（magic bytes）对 demo 是过度设计
  2. 选型:
     → PDF: pypdf（纯 Python，无系统依赖，文本型 PDF 够用；
       扫描件 OCR 不在 demo 范围）
     → Word: python-docx（段落 + 表格文本）
     → MD/TXT: 直接 UTF-8 解码（Markdown 语法保留，向量模型
       对语法符号不敏感，无需预处理）
================================================================
"""

import io

from pypdf import PdfReader
from docx import Document as DocxDocument


# 支持的文件类型（扩展名 → 类型标识）
SUPPORTED_TYPES = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
}

MAX_FILE_SIZE = 20 * 1024 * 1024  # 20MB


def get_file_type(filename: str) -> str | None:
    """
    根据扩展名判断文件类型

    返回:
        类型标识（pdf/docx/markdown/text），不支持的类型返回 None
    """
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return SUPPORTED_TYPES.get(ext)


def parse_pdf(content: bytes) -> str:
    """解析 PDF：逐页提取文本后拼接"""
    reader = PdfReader(io.BytesIO(content))
    pages = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            pages.append(text.strip())
    return "\n\n".join(pages)


def parse_docx(content: bytes) -> str:
    """解析 Word：段落文本 + 表格单元格文本"""
    doc = DocxDocument(io.BytesIO(content))
    parts = []

    # 段落
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text.strip())

    # 表格（表格信息往往重要，不能丢）
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    return "\n\n".join(parts)


def parse_plain(content: bytes) -> str:
    """解析 Markdown / TXT：直接 UTF-8 解码"""
    return content.decode("utf-8", errors="ignore")


def parse_document(filename: str, content: bytes) -> str:
    """
    解析文档为纯文本（统一入口）

    参数:
        filename: 原始文件名（用于扩展名分发）
        content: 文件字节流

    返回:
        纯文本

    异常:
        ValueError — 不支持的类型 / 文件过大 / 无有效文本
    """
    if len(content) > MAX_FILE_SIZE:
        raise ValueError(f"文件超过 20MB 上限（当前 {len(content) / 1024 / 1024:.1f}MB）")

    file_type = get_file_type(filename)
    if not file_type:
        raise ValueError(f"不支持的文件类型: {filename}（支持 PDF/DOCX/MD/TXT）")

    if file_type == "pdf":
        text = parse_pdf(content)
    elif file_type == "docx":
        text = parse_docx(content)
    else:
        text = parse_plain(content)

    if not text or not text.strip():
        raise ValueError("未能从文档中提取到有效文本（扫描件 PDF 不支持）")

    return text.strip()
