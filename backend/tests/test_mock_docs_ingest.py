"""
测试: 把**真实的 mock 文档**走一遍导入管线 (parse → chunk → 落库)

⭐ 为什么值得单独写这个测试
--------------------------
现有的导入测试**全部把 parse_document 替换成了常量字符串** —— 它们验的是
"流程有没有调对", 不是"抽出来的文本对不对"。于是有一整类 bug 对它们完全
不可见: 解析器抽出来的是空串、顺序错了、表格被静默丢掉、PDF 抽出乱码。
这些都会一路走到"导入成功"这一步才暴露, 而且那时已经进了知识库。

本文件改用 `data/mock/docs/` 下的**真实文件字节**驱动, 只把两个外部服务
(向量库 / Neo4j 图谱) 替掉 —— 它们是本机没有的依赖, 与"文件能不能
被正确解析"正交。剩下的 parse / chunk / 元数据 / 权限字段全是生产代码。

背景（切片 5 后的新契约）
----------------------------------------------------------------
向量库替身挂在 **`ingest.get_vector_store`**（模块级 import, 切片 5 从
旧的 Milvus 封装换过来）; 写入坐标是 **(激活包, user_documents)**。
本文件守的性质不变: 真文件 → 真解析 → 真分块 → 权限元数据随块落库。
"""

import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

BACKEND = Path(__file__).resolve().parent.parent
DOCS_DIR = BACKEND / "data" / "mock" / "docs"

#: 每种格式各取一份, 保证四条解析路径都被真实字节驱动过
SAMPLES = [
    "IT-ISC-001_VPN客户端接入手册_v3.2.pdf",
    "IT-SLA-2026_工单响应时效与升级路径_v1.0.docx",
    "IT-OPS-014_生产发布与变更管理规范_v2.1.md",
    "IT-ERR-CODE_常见错误码速查表_v4.1.txt",
]


def _exists() -> None:
    """mock 文档没生成就 skip, 而不是让整批测试红成一片看不懂的错。"""
    if not DOCS_DIR.is_dir():
        pytest.skip("mock 文档尚未生成: python scripts/gen_mock_docs.py")
    missing = [n for n in SAMPLES if not (DOCS_DIR / n).exists()]
    if missing:
        pytest.skip(f"mock 文档缺失: {missing} —— 先跑 python scripts/gen_mock_docs.py")


describe = pytest.mark.skipif(not DOCS_DIR.is_dir(), reason="mock 文档尚未生成")


@describe
class TestRealDocsParse:
    @pytest.mark.parametrize("name", SAMPLES)
    def test_parse_produces_substantial_text(self, name):
        _exists()
        from app.knowledge.ingestion.chunker import chunk_text
        from app.knowledge.ingestion.parser import parse_document

        raw = (DOCS_DIR / name).read_bytes()
        text = parse_document(name, raw)

        # 至少要有若干块 —— 抽出一两行也算"成功"的话, 导入后搜什么都是空的
        chunks = chunk_text(text)
        assert len(chunks) >= 2, f"{name} 只切出 {len(chunks)} 块, 内容太少"
        assert len("".join(c for c in text if not c.isspace())) > 400, (
            f"{name} 抽出的正文过短, 疑似解析失败"
        )

    @pytest.mark.parametrize("name", SAMPLES)
    def test_no_pdf_stays_as_mojibake(self, name):
        """PDF 抽回中文的关键锚点: 文档编号必须原样出现。

        CJK PDF 是本批文件里唯一有"抽出来看着像成功、实际是乱码"风险的格式,
        所以对每份文档都断言其**文档编号**能被原样抽回。
        """
        _exists()
        from app.knowledge.ingestion.parser import parse_document

        raw = (DOCS_DIR / name).read_bytes()
        text = parse_document(name, raw)
        # 文档编号形如 IT-ISC-001 / FIN-POL-2026-03 / SEC-POL-2026-01
        doc_no = name.split("_")[0]
        assert doc_no in text, f"{name} 抽回文本里没有文档编号 {doc_no}"

    def test_error_code_table_survived_in_pdf(self):
        """⭐ 回归守卫: PDF 里的错误码表曾被写成"扁平结构"。

        后果分两种: Markdown/TXT 静默丢表(判定条件不满足, 整块被跳过),
        PDF 则按字符拆开抽出 "错: 含 / 误: 义"。两者都不会让生成失败。
        """
        _exists()
        from app.knowledge.ingestion.parser import parse_document

        name = "IT-ISC-001_VPN客户端接入手册_v3.2.pdf"
        text = parse_document(name, (DOCS_DIR / name).read_bytes())
        for code in ("ERR-AUTH1001", "ERR-AUTH1002", "ERR-NET1002", "ERR-NET1005"):
            assert code in text, f"错误码 {code} 在抽取文本里丢失"
        # 表头必须以可读形式出现(而不是被切碎的 "错: 误: 码")
        assert "错误码" in text

    def test_data_classification_table_survived_in_markdown(self):
        """同上: 数据分级表(L1-L4)也曾是扁平结构, Markdown 会静默丢表。"""
        _exists()
        from app.knowledge.ingestion.parser import parse_document

        name = "SEC-POL-2026-01_数据分级与信息安全管理规范_v1.0.md"
        text = parse_document(name, (DOCS_DIR / name).read_bytes())
        for level in ("L1 公开", "L2 内部", "L3 敏感", "L4 核心"):
            assert level in text, f"数据分级 {level} 丢失"

    def test_docx_table_precedes_next_section(self):
        """DOCX 顺序: SLA 表必须排在「3 升级路径」之前。

        生产解析器曾用 doc.paragraphs + doc.tables 两条独立遍历, 结果是
        "通篇正文 + 文末所有表格", 表格与解释它的正文分家。
        """
        _exists()
        from app.knowledge.ingestion.parser import parse_document

        name = "IT-SLA-2026_工单响应时效与升级路径_v1.0.docx"
        text = parse_document(name, (DOCS_DIR / name).read_bytes())
        assert text.index("2 响应时效承诺") < text.index("P1 紧急 | 30 分钟内")
        assert text.index("P1 紧急 | 30 分钟内") < text.index("3 升级路径")


@describe
class TestIngestPipelineWithRealBytes:
    """真文件 + 只替外部服务, 跑通 run_ingest。"""

    @pytest.mark.parametrize("name", SAMPLES)
    def test_run_ingest_reaches_done(self, name, tmp_path, monkeypatch):
        _exists()
        from app.knowledge.ingestion import ingest

        db = tmp_path / "docs.db"
        conn = sqlite3.connect(db)
        conn.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, name TEXT, type TEXT, size INTEGER,"
            " chunk_count INTEGER DEFAULT 0, entity_count INTEGER DEFAULT 0,"
            " relation_count INTEGER DEFAULT 0, status TEXT DEFAULT 'ok',"
            " progress INTEGER DEFAULT 0, stage TEXT DEFAULT '', error_msg TEXT DEFAULT '',"
            " created_at TEXT, author_id TEXT, team_id TEXT, is_public INTEGER DEFAULT 1,"
            " doc_status TEXT DEFAULT 'published', read_deny_user TEXT DEFAULT '[]',"
            " security_level TEXT DEFAULT 'public', file_path TEXT DEFAULT '')"
        )
        conn.commit()
        conn.close()

        def _conn():
            # ⚠️ row_factory 必须与真身一致(见 app/modules/conversation/router.py):
            #   生产侧靠 sqlite3.Row 才能 dict(row); 替身用默认的 tuple 会在
            #   ingest 读行时炸 "tuple indices must be integers"。替身比生产
            #   残缺是这类测试最常见的假绿来源。
            c = sqlite3.connect(db)
            c.row_factory = sqlite3.Row
            return c

        store = MagicMock()
        with (
            # ⚠️ 必须用 side_effect 每次**新建**连接, 不能 return_value:
            #   生产代码每个函数都 `finally: conn.close()`, 复用同一个连接
            #   的话第二次调用就拿到已关闭的连接(实测踩过: "Cannot operate
            #   on a closed database")。
            patch.object(ingest, "_get_db", side_effect=_conn),
            patch.object(ingest, "get_vector_store", return_value=store),
            patch.object(ingest, "extract_from_chunks", return_value={"entities": [], "relations": []}),
            patch.object(ingest, "_write_to_graph"),
            patch.object(ingest, "_rebuild_bm25"),
        ):
            raw = (DOCS_DIR / name).read_bytes()
            doc_id = ingest.create_document_record(name, "test", len(raw), author_id="admin")
            ingest.run_ingest(doc_id, name, raw)

        conn = sqlite3.connect(db)
        row = conn.execute(
            "SELECT status, chunk_count, error_msg FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        conn.close()

        assert row[0] == "ok", f"{name} 导入状态 {row[0]}, 错误: {row[2]}"
        assert row[1] >= 2, f"{name} 只落库 {row[1]} 块"

        # 向量写入的每块 metadata 都必须带权限字段(AGENTS.md 约定 #8「三处同步」)
        assert store.add_documents.called
        _, kwargs = store.add_documents.call_args
        for md in kwargs.get("metadatas", []):
            assert "is_public" in md and "security_level" in md, (
                f"{name} 的 chunk metadata 缺权限字段: {md}"
            )
        # ⭐ 新契约: 写入坐标必须是 (激活包, user_documents) —— 写读口径一致
        from app.packs.runtime import active_pack_id
        from app.storage.ports import COLLECTION_USER_DOCUMENTS

        assert kwargs.get("pack_id") == active_pack_id(), (
            f"{name} 写入的 pack_id 不是激活包: {kwargs.get('pack_id')}"
        )
        assert kwargs.get("collection") == COLLECTION_USER_DOCUMENTS, (
            f"{name} 用户文档落错集合: {kwargs.get('collection')}"
        )
