"""
================================================================
模块名: ingest.py
作用: 文档导入编排器 — 解析→分块→向量化→LLM抽取→图谱→持久化

设计思路:
  1. 编排职责（单一入口 ingest_document）:
     parse → chunk → [快路径]全部分块向量化 ChromaDB
                  → [慢路径]前 8 块 LLM 实体抽取 Neo4j
                  → SQLite 元信息 → BM25 索引重建
  2. 删除清理链（delete_document 四处全清，不留脏数据）:
     ChromaDB 分块 → Neo4j Document 节点(DETACH DELETE 连边)
     → SQLite 记录 → BM25 重建（抽取的实体节点保留，它们已并入图谱）
  3. 幂等导入：同名文件重复上传时，先走删除清理再导入，
     避免 ChromaDB 分块重复堆积
  4. BM25 重建数据源：从 ChromaDB 读回 faqs + documents 两个集合
     （单一数据源原则，不依赖 mock JSON 文件路径）
================================================================
"""

import sqlite3
import uuid
from datetime import datetime

from app.config import settings
from app.kg.schema import NodeLabel, RelationType
from app.kg.queries import get_neo4j_driver
from app.retrieval.chroma_store import get_chroma_store
from app.retrieval.bm25 import BM25Index
from app.ingestion.parser import parse_document, get_file_type
from app.ingestion.chunker import chunk_text
from app.ingestion.extractor import extract_from_chunks


# LLM 实体抽取的最大分块数（控制耗时与 token 成本）
MAX_EXTRACT_CHUNKS = 8


# ============================================================
# SQLite documents 表
# ============================================================

def _get_db() -> sqlite3.Connection:
    """复用与 conversations 相同的 SQLite 文件"""
    from app.api.conversation import get_db
    return get_db()


def _ensure_documents_table():
    """确保 documents 表存在（幂等）"""
    conn = _get_db()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                size INTEGER NOT NULL,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                entity_count INTEGER NOT NULL DEFAULT 0,
                relation_count INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ok',
                created_at TEXT NOT NULL
            )
        """)
        conn.commit()
    finally:
        conn.close()


def list_documents() -> list[dict]:
    """列出全部已导入文档（按时间倒序）"""
    _ensure_documents_table()
    conn = _get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def find_by_name(name: str) -> dict | None:
    """按文件名查已导入文档（幂等导入用）"""
    _ensure_documents_table()
    conn = _get_db()
    try:
        row = conn.execute(
            "SELECT * FROM documents WHERE name = ?", (name,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# ============================================================
# BM25 重建（faqs + documents 两集合全量）
# ============================================================

def _rebuild_bm25():
    """从 ChromaDB 读回两集合文本，重建 BM25 索引"""
    store = get_chroma_store()
    entries = []

    for collection in ("faqs", "documents"):
        try:
            for doc in store.get_all(collection):
                if doc["text"].strip():
                    entries.append({"id": doc["id"], "text": doc["text"]})
        except Exception as e:
            print(f"[Ingest] BM25 重建读取 {collection} 失败: {type(e).__name__}")

    index = BM25Index()
    index.build(entries)
    index.save(settings.BM25_INDEX_PATH)
    print(f"[Ingest] BM25 重建完成: {len(entries)} 条文档")


# ============================================================
# 导入编排
# ============================================================

def ingest_document(filename: str, content: bytes) -> dict:
    """
    导入单个文档（完整流水线）

    流程:
      0. 同名幂等：已存在则先删除清理
      1. 解析 → 纯文本
      2. 分块（500 字/100 重叠）
      3. 全部分块 → Infinity 向量化 → ChromaDB "documents"
      4. 前 8 块 → LLM 实体关系抽取 → Neo4j（失败降级 partial）
      5. SQLite 记录元信息
      6. BM25 重建

    返回:
        {"doc_id", "name", "type", "chunk_count",
         "entity_count", "relation_count", "status"}
    """
    file_type = get_file_type(filename)
    if not file_type:
        raise ValueError(f"不支持的文件类型: {filename}")

    # 0. 幂等：同名文件先清理旧数据
    existing = find_by_name(filename)
    if existing:
        print(f"[Ingest] 同名文件已存在，先清理: {filename}")
        delete_document(existing["id"])

    doc_id = f"doc_{uuid.uuid4().hex[:12]}"

    # 1-2. 解析 + 分块
    text = parse_document(filename, content)
    chunks = chunk_text(text)
    print(f"[Ingest] {filename}: {len(text)} 字 → {len(chunks)} 块")

    # 3. 全部分块向量化（快路径，Infinity 秒级）
    store = get_chroma_store()
    store.add_documents(
        collection_name="documents",
        ids=[f"{doc_id}_chunk_{i}" for i in range(len(chunks))],
        documents=chunks,
        metadatas=[
            {"doc_id": doc_id, "doc_name": filename, "chunk_index": i}
            for i in range(len(chunks))
        ],
    )
    print(f"[Ingest] ChromaDB 向量化完成: {len(chunks)} 块")

    # 4. LLM 实体抽取（慢路径，前 8 块；失败降级）
    entity_count = 0
    relation_count = 0
    status = "ok"

    try:
        extraction = extract_from_chunks(chunks, max_chunks=MAX_EXTRACT_CHUNKS)
        entity_count = len(extraction["entities"])
        relation_count = len(extraction["relations"])
        _write_to_graph(doc_id, filename, extraction)
        print(f"[Ingest] 图谱写入: {entity_count} 实体, {relation_count} 关系")
    except Exception as e:
        status = "partial"
        print(f"[Ingest] LLM 抽取失败，降级为仅向量化: {type(e).__name__}: {e}")

    # 5. SQLite 元信息
    _ensure_documents_table()
    conn = _get_db()
    try:
        conn.execute(
            "INSERT INTO documents (id, name, type, size, chunk_count, entity_count, relation_count, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (doc_id, filename, file_type, len(content),
             len(chunks), entity_count, relation_count, status,
             datetime.now().isoformat()),
        )
        conn.commit()
    finally:
        conn.close()

    # 6. BM25 重建（faqs + documents）
    _rebuild_bm25()

    return {
        "doc_id": doc_id,
        "name": filename,
        "type": file_type,
        "chunk_count": len(chunks),
        "entity_count": entity_count,
        "relation_count": relation_count,
        "status": status,
    }


def _write_to_graph(doc_id: str, filename: str, extraction: dict):
    """
    将抽取结果写入 Neo4j

    结构:
      (Document {name: filename}) -[:MENTIONS]-> (实体)
      (实体) -[关系]-> (实体)
    实体按 name+label MERGE，与已有图谱节点融合不重复建
    """
    driver = get_neo4j_driver()
    entities = extraction["entities"]
    relations = extraction["relations"]

    with driver.session() as session:
        # Document 节点
        session.run(
            f"MERGE (d:{NodeLabel.DOCUMENT} {{doc_id: $doc_id}}) "
            "SET d.name = $name, d.created_at = $created_at",
            doc_id=doc_id, name=filename,
            created_at=datetime.now().isoformat(),
        )

        # 实体节点（name+label MERGE，description 用 COALESCE 保留已有值）
        for ent in entities:
            session.run(
                f"MERGE (n:{ent['label']} {{name: $name}}) "
                "SET n.description = COALESCE(n.description, $desc)",
                name=ent["name"], desc=ent.get("description", ""),
            )
            session.run(
                f"MATCH (d:{NodeLabel.DOCUMENT} {{doc_id: $doc_id}}), (n:{ent['label']} {{name: $name}}) "
                f"MERGE (d)-[:{RelationType.MENTIONS}]->(n)",
                doc_id=doc_id, name=ent["name"],
            )

        # 实体间关系（from/to 按名字匹配；找不到端点的关系静默跳过）
        for rel in relations:
            # 在抽取实体集中查找 name → label 映射
            src_label = _find_label(rel["from"], entities)
            dst_label = _find_label(rel["to"], entities)
            if not src_label or not dst_label:
                continue
            session.run(
                f"MATCH (a:{src_label} {{name: $src}}), (b:{dst_label} {{name: $dst}}) "
                f"MERGE (a)-[:{rel['type']}]->(b)",
                src=rel["from"], dst=rel["to"],
            )


def _find_label(name: str, entities: list[dict]) -> str | None:
    """在抽取实体集中查找 name 对应的 label"""
    for ent in entities:
        if ent["name"] == name:
            return ent["label"]
    return None


# ============================================================
# 删除清理链
# ============================================================

def delete_document(doc_id: str) -> bool:
    """
    删除文档（四处全清）

    1. ChromaDB: 按 where doc_id 删全部分块
    2. Neo4j: DETACH DELETE Document 节点（MENTIONS 边随节点删除；
       抽取的实体节点保留——它们已并入图谱资产）
    3. SQLite: 删 documents 记录
    4. BM25: 重建

    返回:
        是否删除成功（不存在返回 False）
    """
    _ensure_documents_table()

    # 查记录是否存在
    conn = _get_db()
    try:
        row = conn.execute(
            "SELECT id FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if not row:
            return False
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        conn.commit()
    finally:
        conn.close()

    # 1. ChromaDB 分块
    try:
        removed = get_chroma_store().delete_by_where(
            "documents", {"doc_id": doc_id}
        )
        print(f"[Ingest] ChromaDB 删除 {removed} 个分块")
    except Exception as e:
        print(f"[Ingest] ChromaDB 删除失败: {type(e).__name__}")

    # 2. Neo4j Document 节点（连边一起删）
    try:
        driver = get_neo4j_driver()
        with driver.session() as session:
            session.run(
                f"MATCH (d:{NodeLabel.DOCUMENT} {{doc_id: $doc_id}}) "
                "DETACH DELETE d",
                doc_id=doc_id,
            )
        print(f"[Ingest] Neo4j Document 节点已删除")
    except Exception as e:
        print(f"[Ingest] Neo4j 删除失败: {type(e).__name__}")

    # 3. BM25 重建
    _rebuild_bm25()

    return True
