"""
================================================================
模块名: tests/learn_l1/test_l1_06_loader.py
作用: L1.06 自定义 Document Loader 测试
级别: L1 单元测试
对应 SPEC: TDD 测试规范 — L1.06 seam

测试目标(red → green):
  - VRCompanyDocLoader 继承 BaseLoader
  - lazy_load() 返回 Iterator[Document]
  - Document 包含 page_content 和 metadata
  - load_documents(file_path) 返回 list[Document]
================================================================
"""

import pytest
from langchain_core.document_loaders import BaseLoader
from langchain_core.documents import Document


class TestVRCompanyDocLoader:
    """Seam 1: VRCompanyDocLoader"""

    def test_inherits_base_loader(self):
        """RED → GREEN: VRCompanyDocLoader 必须继承 BaseLoader"""
        from app.learn.l1_langchain_basics.l1_06_custom_document_loader import (
            VRCompanyDocLoader,
        )

        assert issubclass(VRCompanyDocLoader, BaseLoader)

    def test_lazy_load_returns_iterator(self, tmp_path):
        """lazy_load() 应该返回 Document 迭代器"""
        from app.learn.l1_langchain_basics.l1_06_custom_document_loader import (
            VRCompanyDocLoader,
        )

        # 创建一个临时 .md 文件
        md_file = tmp_path / "test.md"
        md_file.write_text("# 标题\n内容片段 1\n\n内容片段 2", encoding="utf-8")

        loader = VRCompanyDocLoader(str(md_file))
        docs = list(loader.lazy_load())
        assert len(docs) > 0
        assert all(isinstance(d, Document) for d in docs)

    def test_document_has_metadata(self, tmp_path):
        """Document 应该包含 metadata(至少 source 字段)"""
        from app.learn.l1_langchain_basics.l1_06_custom_document_loader import (
            VRCompanyDocLoader,
        )

        md_file = tmp_path / "test.md"
        md_file.write_text("# 标题\n内容片段", encoding="utf-8")

        loader = VRCompanyDocLoader(str(md_file))
        doc = next(loader.lazy_load())
        assert "source" in doc.metadata
        assert doc.metadata["source"].endswith("test.md")


class TestLoadDocuments:
    """Seam 2: load_documents(file_path) -> list[Document]"""

    def test_returns_list_of_documents(self, tmp_path):
        """RED → GREEN: 应返回 Document 列表"""
        from app.learn.l1_langchain_basics.l1_06_custom_document_loader import (
            load_documents,
        )

        md_file = tmp_path / "test.md"
        md_file.write_text("# 标题\n内容片段", encoding="utf-8")

        docs = load_documents(str(md_file))
        assert isinstance(docs, list)
        assert len(docs) > 0
        assert all(isinstance(d, Document) for d in docs)

    def test_supports_unsupported_file_raises(self, tmp_path):
        """不支持的文件类型应抛出 ValueError"""
        from app.learn.l1_langchain_basics.l1_06_custom_document_loader import (
            load_documents,
        )

        txt_file = tmp_path / "test.xyz"
        txt_file.write_text("内容", encoding="utf-8")

        with pytest.raises(ValueError):
            load_documents(str(txt_file))
