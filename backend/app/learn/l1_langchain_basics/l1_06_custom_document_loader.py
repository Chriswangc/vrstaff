"""
================================================================
模块名: l1_06_custom_document_loader.py
作用: L1.06 自定义 Document Loader(BaseLoader + lazy_load)
级别: L1 LangChain 核心筑基
对应 SPEC: Q2.4 Document 对象的设计意义 / 自定义 Loader 开发
对应面试题: Document schema 设计 / metadata 标准化 / 多源文档接入
对比课程: L0 ingestion/parser.py(自实现 PDF/DOCX 解析,无 LangChain 抽象)

设计思路:
  1. BaseLoader 抽象:LangChain 统一的文档加载器接口
     → 子类必须实现 lazy_load() (返回 Document 迭代器)
     → 或实现 load() (返回 list[Document])
  2. lazy_load vs load:
     → lazy_load 流式逐文档 yield,适合大文件(避免一次性加载到内存)
     → load 一次性加载,适合小文件
  3. Document schema:
     → page_content: 文档文本
     → metadata: dict(可任意字段,如 source、author、tags)
     → LangChain 标准化元数据字段: source、title、author、date 等
  4. 本模块实现 VRCompanyDocLoader:封装 L0 的 parser.parse_document
     → 支持 PDF/DOCX/MD/TXT(复用 L0 实现)
     → 注入 metadata(source + 文件名 + 加载时间)

LangChain/LangGraph 抽象映射:
  - BaseLoader: LangChain 加载器抽象基类
  - Document: langchain_core.documents 标准数据结构
  - lazy_load(): 抽象方法,返回 Iterator[Document]
  - load(): 默认实现: list(self.lazy_load())
  - L0 parser.parse_document() → 封装为 LangChain Loader
  - 注: 本模块演示"如何把现有解析器包装为 LangChain 兼容 Loader"
     → 学习价值: 跨项目移植、企业代码平滑接入 LangChain 生态
================================================================

运行方式:
  python -m app.learn.l1_langchain_basics.l1_06_custom_document_loader
"""

from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document

# ============================================================
# Public API(Seam 1: VRCompanyDocLoader)
# ============================================================

class VRCompanyDocLoader(BaseLoader):
    """
    自定义文档加载器:把 L0 的 parser.parse_document() 包装为 LangChain Loader

    支持格式: PDF / DOCX / Markdown / TXT
    注入 metadata: source、filename、loaded_at、file_type
    """

    def __init__(self, file_path: str):
        self.file_path = file_path

    def lazy_load(self) -> Iterator[Document]:
        """
        流式加载文档,逐 Document yield

        Yields:
            Document 实例,page_content 是文本,metadata 包含 source/filename/loaded_at
        """
        # 复用 L0 现有 parser(避免重复实现 PDF/DOCX 解析)
        from app.knowledge.ingestion.parser import parse_document

        with open(self.file_path, "rb") as f:
            content_bytes = f.read()

        text = parse_document(self.file_path, content_bytes)

        file_path = Path(self.file_path)
        metadata = {
            "source": self.file_path,
            "filename": file_path.name,
            "loaded_at": datetime.now().isoformat(),
            "file_type": file_path.suffix.lstrip(".").lower(),
        }

        yield Document(page_content=text, metadata=metadata)


# ============================================================
# Public API(Seam 2: load_documents)
# ============================================================

def load_documents(file_path: str) -> list[Document]:
    """
    一次性加载文档为 list[Document](包装 BaseLoader.load())

    Args:
        file_path: 文件路径

    Returns:
        Document 列表(实际是单元素,因为 VR loader 一个文件一个 Document)

    Raises:
        ValueError: 文件类型不支持
    """
    loader = VRCompanyDocLoader(file_path)
    return list(loader.lazy_load())


# ============================================================
# 独立运行入口
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("L1.06 自定义 Document Loader 演示")
    print("=" * 60)

    # 演示:加载 mock 数据中的一个 Markdown 文件(如果有)
    md_files = [
        "README.md",
        "AGENTS.md",
        "LEARN.md",
    ]
    for md in md_files:
        path = Path(__file__).resolve().parents[3] / md  # VRstaff/{md}
        if path.exists():
            print(f"\n[1] 加载 {md}:")
            docs = load_documents(str(path))
            print(f"  文档数: {len(docs)}")
            if docs:
                doc = docs[0]
                print(f"  page_content 前 100 字: {doc.page_content[:100]}")
                print(f"  metadata: {doc.metadata}")
            break
    else:
        print("\n  [演示跳过] 未找到示例 Markdown 文件")

    print("\n[2] 测试 BaseLoader 接口:")
    print(f"  VRCompanyDocLoader 继承 BaseLoader: {issubclass(VRCompanyDocLoader, BaseLoader)}")
