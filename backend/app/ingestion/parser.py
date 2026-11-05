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

from docx import Document as DocxDocument
from docx.oxml.ns import qn  # ⭐ 显式导入: docx.oxml.ns 的模块属性访问 mypy 看不见
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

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
    """解析 Word：按**文档原始顺序**提取段落与表格文本。

    ⚠️ 为什么必须按原顺序、而不是"先所有段落、再所有表格":
       doc.paragraphs 与 doc.tables 是两个独立视图, 各自有序但**互相不知道
       对方的相对位置**。分开遍历得到的是"通篇正文 + 文末一堆表格"。
       真实文档的结构恰恰相反 —— 表格是夹在正文里解释的, 比如
       「2 响应时效承诺」下那张 SLA 表, 讲的是"时效从什么时候起算"。
       顺序一打乱, 表格与它的解释就分家了, 切块后二者落进不同 chunk,
       检索"时效从什么时候起算"时命中的是那句话而不是那张表, 答案就缺了
       真正承载答案的那一半。

    iter_inner_content() 是 python-docx 1.x 提供的**文档序**迭代器
    (产出 Paragraph / Table), 老版本没有, 故留 body 子元素遍历的兜底。
    """
    doc = DocxDocument(io.BytesIO(content))
    parts: list[str] = []

    def _para_text(p) -> None:
        if p.text.strip():
            parts.append(p.text.strip())

    def _table_text(t) -> None:
        for row in t.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    inner = getattr(doc, "iter_inner_content", None)
    if callable(inner):
        for item in inner():
            if hasattr(item, "rows"):  # Table
                _table_text(item)
            else:                     # Paragraph
                _para_text(item)
        return "\n\n".join(parts)

    # 兜底: 老版 python-docx, 按 body 子元素顺序手工分派
    p_tag, t_tag = qn("w:p"), qn("w:tbl")
    for child in doc.element.body:
        if child.tag == p_tag:
            _para_text(Paragraph(child, doc))
        elif child.tag == t_tag:
            _table_text(Table(child, doc))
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
