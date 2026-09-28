"""
================================================================
模块名: ingest.py
作用: 文档导入编排器 — 解析→分块→向量化→LLM抽取→图谱→持久化（带进度）

设计思路:
  1. 异步任务模型:
     → API 层收到上传后立即建 SQLite 记录（status=processing）并返回
     → 导入流水线在后台线程执行，进度实时写入 SQLite（progress + stage）
     → 前端轮询 GET /api/documents 展示进度条
  2. 进度分段（0-100）:
     5 解析中 / 15 分块中 / 20-60 向量化 / 60-92 LLM抽取(块 i/N)
     / 95 写入图谱 / 99 重建索引 / 100 完成
  3. 删除清理链（delete_document 四处全清，不留脏数据）:
     ChromaDB 分块 → Neo4j Document 节点(DETACH DELETE)
     → SQLite 记录 → BM25 重建（抽取的实体保留，已并入图谱资产）
  4. 幂等导入：同名文件重复上传时，先走删除清理再导入
  5. 孤儿清扫：导入跑在 daemon 线程, 进程重启即死 — 启动时把残留的
     processing 记录统一标记为失败（sweep_stale_processing, main.py lifespan 调用）,
     否则前端永远显示"排队中/导入中"且界面删不掉（DELETE 对 processing 返回 409）
================================================================
"""

import logging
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

logger = logging.getLogger(__name__)


# ============================================================
# SQLite documents 表
# ============================================================

def _get_db() -> sqlite3.Connection:
    """复用与 conversations 相同的 SQLite 文件"""
    from app.api.conversation import get_db
    return get_db()


def _ensure_documents_table():
    """确保 documents 表存在 + 旧表补列（幂等迁移）"""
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
                progress INTEGER NOT NULL DEFAULT 0,
                stage TEXT NOT NULL DEFAULT '',
                error_msg TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                author_id TEXT,
                team_id TEXT DEFAULT 'team_default',
                is_public INTEGER DEFAULT 1,
                doc_status TEXT DEFAULT 'published',
                read_deny_user TEXT DEFAULT '[]',
                security_level TEXT DEFAULT 'public'
            )
        """)
        # 旧表补列（CREATE IF NOT EXISTS 不会给已存在的表加列）
        for col_def in (
            ("progress", "INTEGER NOT NULL DEFAULT 0"),
            ("stage", "TEXT NOT NULL DEFAULT ''"),
            ("error_msg", "TEXT DEFAULT ''"),
            ("author_id", "TEXT"),
            ("team_id", "TEXT DEFAULT 'team_default'"),
            ("is_public", "INTEGER DEFAULT 1"),
            ("doc_status", "TEXT DEFAULT 'published'"),
            ("read_deny_user", "TEXT DEFAULT '[]'"),
            ("security_level", "TEXT DEFAULT 'public'"),
        ):
            try:
                conn.execute(f"ALTER TABLE documents ADD COLUMN {col_def[0]} {col_def[1]}")
            except sqlite3.OperationalError:
                pass  # 列已存在
        conn.commit()
    finally:
        conn.close()


def _update_doc(doc_id: str, **fields):
    """更新文档记录的指定字段（进度/阶段/结果都走这里）"""
    if not fields:
        return
    conn = _get_db()
    try:
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(
            f"UPDATE documents SET {sets} WHERE id = ?",
            (*fields.values(), doc_id),
        )
        conn.commit()
    except sqlite3.OperationalError:
        pass  # 记录已被删除（如导入中用户删了）→ 静默跳过
    finally:
        conn.close()


def sweep_stale_processing() -> int:
    """启动清扫: 把残留的 processing 导入记录标记为失败, 返回清理条数.

    为什么需要: 导入流水线跑在 daemon 线程里（documents.py 上传时起线程）,
    进程重启 = 线程死, SQLite 里的 processing 记录就永远停在"排队中/导入中"
    —— 前端进度条不动, 且 DELETE 端点对 processing 返回 409, 界面上也删不掉。
    启动时点不存在任何在跑的导入线程, 此时的 processing 记录必然是孤儿,
    全部标记为失败是安全的（真实导入由用户重新上传触发）。
    """
    _ensure_documents_table()
    conn = _get_db()
    try:
        cur = conn.execute(
            "UPDATE documents SET status='error', stage='失败', "
            "error_msg=? WHERE status='processing'",
            ("导入中断: 服务在导入完成前重启, 请重新上传",),
        )
        conn.commit()
        swept = cur.rowcount
        if swept:
            logger.warning(
                "[ingest] 启动清扫: %d 条孤儿导入记录(processing)标记为失败 "
                "— 导入线程随上次进程退出死亡", swept,
            )
        return swept
    finally:
        conn.close()


def list_documents() -> list[dict]:
    """列出全部已导入文档（按时间倒序，含进度字段）"""
    _ensure_documents_table()
    conn = _get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM documents ORDER BY created_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_document(doc_id: str) -> dict | None:
    """查单个文档记录"""
    _ensure_documents_table()
    conn = _get_db()
    try:
        row = conn.execute(
            "SELECT * FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def find_by_name(name: str) -> dict | None:
    """按文件名查已导入文档（幂等导入用）"""
    return get_document_by("name", name)


def get_document_by(field: str, value: str) -> dict | None:
    """按字段查文档（白名单限制字段防注入）"""
    if field not in ("id", "name"):
        return None
    _ensure_documents_table()
    conn = _get_db()
    try:
        row = conn.execute(
            f"SELECT * FROM documents WHERE {field} = ?", (value,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_document_record(
    filename: str,
    file_type: str,
    size: int,
    author_id: str = None,
    team_id: str = "team_default",
    is_public: bool = True,
    security_level: str = "public",
) -> str:
    """创建 processing 状态的文档记录，返回 doc_id（API 层先建记录再起线程）.

    携带权限元数据 (author_id/team_id/is_public/security_level),
    与 SPEC 2.1 节"权限字段三处同步"对齐——SQLite 是定义层,
    ChromaDB/Neo4j 同步在 _write_to_graph / store.add_documents 阶段.
    """
    _ensure_documents_table()
    doc_id = f"doc_{uuid.uuid4().hex[:12]}"
    conn = _get_db()
    try:
        conn.execute(
            "INSERT INTO documents (id, name, type, size, status, progress, stage, "
            "created_at, author_id, team_id, is_public, doc_status, security_level) "
            "VALUES (?, ?, ?, ?, 'processing', 0, '排队中', ?, ?, ?, ?, 'published', ?)",
            (doc_id, filename, file_type, size,
             datetime.now().isoformat(),
             author_id, team_id, 1 if is_public else 0,
             security_level),
        )
        conn.commit()
    finally:
        conn.close()
    return doc_id


# ============================================================
# BM25 重建（faqs + documents 两集合全量）
# ============================================================

def _rebuild_bm25():
    """
    从 Milvus 读回两集合文本，重建 BM25 索引。

    ⚠️ ⭐ 读不到数据时**绝不覆盖**已有索引 —— 这是踩过的真坑:
      本机 Milvus 处于 collection not loaded 状态时, 两个 get_all 都抛异常,
      entries 为空, 而旧代码照样 `index.build([])` + `save()`,
      把生产路径上的索引覆盖成 42 字节的空索引, 还打印"重建完成: 0 条文档"。
      后果: 用户导入一份文档, 反而把原本能用的关键词检索**整条腿打断**,
      错误码/工单号全召不回, 且没有任何报错 (BM25 只是"无结果")。

      降级不是破坏: 拿不到新数据就保留旧索引, 宁可索引是旧的 (可能缺新文档),
      也不能是空的 (什么都不剩)。
    """
    store = get_chroma_store()
    entries = []
    failed = []

    for collection in ("faqs", "documents"):
        try:
            for doc in store.get_all(collection):
                if doc["text"].strip():
                    entries.append({"id": doc["id"], "text": doc["text"]})
        except Exception as e:
            failed.append(collection)
            logger.warning(
                "[ingest] BM25 重建读取 %s 失败: %s: %s",
                collection, type(e).__name__, e,
            )

    if not entries:
        logger.error(
            "[ingest] BM25 重建中止: 读回 0 条文档 (失败集合: %s)。"
            "保留原索引不覆盖 —— 写入空索引会让关键词检索彻底失效。",
            failed or "无",
        )
        return

    index = BM25Index()
    index.build(entries)
    index.save(settings.BM25_INDEX_PATH)
    logger.info("[ingest] BM25 重建完成: %d 条文档 -> %s",
                len(entries), settings.BM25_INDEX_PATH)


# ============================================================
# 导入编排（后台线程执行）
# ============================================================

def run_ingest(doc_id: str, filename: str, content: bytes):
    """
    执行完整导入流水线（在后台线程中运行；异常写入 error_msg，不抛出）

    进度: 5 解析 / 15 分块 / 20-60 向量化 / 60-92 LLM抽取
          / 95 图谱 / 99 索引 / 100 完成
    """
    try:
        _update_doc(doc_id, progress=5, stage="解析文档")
        text = parse_document(filename, content)

        _update_doc(doc_id, progress=15, stage="文本分块")
        chunks = chunk_text(text)
        print(f"[Ingest] {filename}: {len(text)} 字 → {len(chunks)} 块")

        # 快路径：全部分块向量化
        _update_doc(doc_id, progress=20, stage=f"向量化 0/{len(chunks)} 块")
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
        _update_doc(doc_id, progress=60, stage=f"向量化 {len(chunks)}/{len(chunks)} 块")
        print(f"[Ingest] ChromaDB 向量化完成: {len(chunks)} 块")

        # 慢路径：前 N 块 LLM 实体抽取（逐块报进度）
        entity_count = 0
        relation_count = 0
        status = "ok"

        def on_extract(done, total):
            pct = 60 + int((done / total) * 32) if total else 92
            _update_doc(doc_id, progress=pct, stage=f"LLM 抽取 {done}/{total} 块")

        try:
            extraction = extract_from_chunks(
                chunks, max_chunks=MAX_EXTRACT_CHUNKS, progress_cb=on_extract,
            )
            entity_count = len(extraction["entities"])
            relation_count = len(extraction["relations"])

            _update_doc(doc_id, progress=95, stage="写入知识图谱")
            _write_to_graph(doc_id, filename, extraction)
            print(f"[Ingest] 图谱写入: {entity_count} 实体, {relation_count} 关系")
        except Exception as e:
            status = "partial"
            print(f"[Ingest] LLM 抽取失败，降级为仅向量化: {type(e).__name__}: {e}")

        _update_doc(doc_id, progress=99, stage="重建检索索引")
        _rebuild_bm25()

        _update_doc(
            doc_id, progress=100, stage="完成", status=status,
            chunk_count=len(chunks), entity_count=entity_count,
            relation_count=relation_count,
        )

    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        print(f"[Ingest] 导入失败 {filename}: {msg}")
        _update_doc(doc_id, status="error", stage="失败", error_msg=msg[:500])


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