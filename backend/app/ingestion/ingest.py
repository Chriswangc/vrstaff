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
  3. 删除清理链（delete_document 五处全清，不留脏数据）:
     ChromaDB 分块 → Neo4j Document 节点(DETACH DELETE)
     → SQLite 记录 → BM25 重建 → 磁盘原件(文档预览数据源)
  4. 幂等导入：同名文件重复上传时，先走删除清理再导入
  5. 孤儿清扫：导入跑在 daemon 线程, 进程重启即死 — 启动时把残留的
     processing 记录统一标记为失败（sweep_stale_processing, main.py lifespan 调用）,
     否则前端永远显示"排队中/导入中"且界面删不掉（DELETE 对 processing 返回 409）
  6. 权限字段三处同步（约定 #8）：SQLite 是定义层，但**写进定义层不等于落库**。
     导入流水线曾只把 doc_id/doc_name/chunk_index 写进 Milvus、只把 name/created_at
     写进 Neo4j，6 个权限字段全部缺失 —— 分块在两个存储里都没有任何权限标签。
     现由 _chunk_metadata / _write_to_graph 从 SQLite 读一次后同时喂两处。
================================================================
"""

import json
import logging
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from app.chunking.registry import get_strategy
from app.config import settings
from app.ingestion.extractor import extract_from_chunks
from app.ingestion.parser import parse_document
from app.kg.entity_provenance import (
    detach_document_from_entities,
    ensure_entity_sources_backfilled,
)
from app.kg.queries import get_neo4j_driver
from app.kg.schema import NodeLabel, RelationType
from app.retrieval.bm25 import BM25Index, invalidate_bm25_cache
from app.retrieval.chroma_store import get_chroma_store
from app.retrieval.source_names import derive_source_name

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
                security_level TEXT DEFAULT 'public',
                file_path TEXT DEFAULT ''
            )
        """)
        # 旧表补列（CREATE IF NOT EXISTS 不会给已存在的表加列）。
        # ⚠️ 存量库与全新库两条路都幂等; 补列清单是编译期常量, DDL 逐条
        #    字面量执行, 不给"拼接 SQL"留形状。
        existing_cols = {r[1] for r in conn.execute("PRAGMA table_info(documents)")}
        if "progress" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN progress INTEGER NOT NULL DEFAULT 0")
        if "stage" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN stage TEXT NOT NULL DEFAULT ''")
        if "error_msg" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN error_msg TEXT DEFAULT ''")
        if "author_id" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN author_id TEXT")
        if "team_id" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN team_id TEXT DEFAULT 'team_default'")
        if "is_public" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN is_public INTEGER DEFAULT 1")
        if "doc_status" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN doc_status TEXT DEFAULT 'published'")
        if "read_deny_user" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN read_deny_user TEXT DEFAULT '[]'")
        if "security_level" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN security_level TEXT DEFAULT 'public'")
        # ⭐ 原件落盘路径。存量文档导入时没存过原件 → 补列后是空串,
        #   正好是"该文档不可预览"的判定依据（见 save_original_file 注释）
        if "file_path" not in existing_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN file_path TEXT DEFAULT ''")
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
    author_id: str | None = None,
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
# 原件落盘 / 清理（文档预览的数据来源）
# ============================================================

def save_original_file(doc_id: str, filename: str, content: bytes) -> str:
    """
    把上传的原始字节写入 UPLOAD_DIR, 返回绝对路径 (失败返回 "").

    ⚠️ 为什么文件名用 doc_id 而不是原始 filename:
      filename 完全来自用户输入, 形如 "../../evil.txt" 或 "C:\\Windows\\x.pdf"
      都会造成路径穿越 —— 写入点与读取点都得防, 而**写入侧是最早的防线**。
      doc_id 由服务端 uuid4().hex[:12] 生成 (见 create_document_record),
      字符集固定为 [0-9a-f_], 天然安全。

    ⚠️ 为什么不抛异常:
      原件只是"能否预览"的增强, 不是导入的前置条件。磁盘满 / 目录不可写时
      让整条导入链路失败, 是为了一个可点击的预览功能牺牲主功能。
      但必须 logger.warning —— 约定 #14: 静默指的是"不抛", 不是"不吭声"。
      存不下时 file_path 留空, 用户点预览会得到明确的"未保留原件"提示,
      而不是看到一个空白的预览框 (那才是把故障伪装成正常)。
    """
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    target = Path(settings.UPLOAD_DIR) / f"{doc_id}{ext}"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    except Exception as e:
        logger.warning(
            "[ingest] 原件落盘失败 %s (doc_id=%s): %s: %s —— 导入继续, "
            "但该文档将不可预览", filename, doc_id, type(e).__name__, e,
        )
        return ""
    return str(target)


def delete_original_file(file_path: str | None) -> None:
    """
    删除已落盘的原件. 文件不存在 / 路径非法 / 删除失败都**不抛** ——
    与 delete_document 既有四处清理同一语义: 清理失败不能卡住删除,
    但必须留日志 (失败会留下磁盘孤儿文件)。
    """
    if not file_path:
        return
    try:
        p = Path(file_path)
        # 防御: 只允许删 UPLOAD_DIR 内的文件
        root = Path(settings.UPLOAD_DIR).resolve()
        if not p.resolve().is_relative_to(root):
            logger.error("[ingest] 拒绝删除 UPLOAD_DIR 之外的文件: %s", file_path)
            return
        if p.exists():
            p.unlink()
            logger.info("[ingest] 原件已删除: %s", p.name)
    except Exception as e:
        logger.error("[ingest] 原件删除失败(可能残留磁盘文件) %s: %s: %s",
                     file_path, type(e).__name__, e)


# ============================================================
# BM25 重建（faqs + documents 两集合全量）
# ============================================================

def _pack_bm25_entries() -> list[dict]:
    """**当前包自带文档**的条目（从包文件读；**不依赖向量库**）。

    ⚠️ 为什么摄取流水线重建 BM25 时要带上包条目（规约决策 47）：
       包文档由导入器写进该包的 BM25 索引，而本函数重建的是**同一个文件** ——
       只从 Milvus 的 `faqs`/`documents` 两个集合取材 ⇒ **包条目会被整体抹掉**。
       症状是"用户上传一份文档，包自带的知识就从关键词检索里消失了"，
       而且没有任何报错（BM25 只是"无命中"）。

    ⭐ **只在重建目标就是本包的索引文件时才并入**：
       包条目住在 `<root>/packs/<pack_id>/bm25_index.pkl` ——
       往别的索引文件（别的包 / 测试夹具）里塞包条目就是**串味**。
    """
    from app.packs import docindex
    from app.packs.loader import assert_valid_pack, load_pack
    from app.packs.storage import bm25_index_path

    try:
        pack = assert_valid_pack(load_pack(settings.VRSTAFF_DOMAIN_PACK))
    except Exception as e:  # noqa: BLE001 - 包加载失败不该让摄取流水线崩掉
        logger.error(
            "[ingest] 包加载失败，跳过包自带文档（重建会缺包条目）: %s: %s",
            type(e).__name__,
            e,
        )
        return []
    if pack.id != settings.PACK_ID:
        return []
    try:
        target = Path(settings.BM25_INDEX_PATH).resolve()
        own = bm25_index_path(settings.VRSTAFF_DATA_DIR, pack.id).resolve()
    except OSError:
        return []
    if target != own:
        return []
    built = docindex.pack_entries(pack)
    return built.entries


def _rebuild_bm25():
    """
    从 Milvus 读回两集合文本，重建 BM25 索引。

    ⚠️ ⭐ 读不到数据时**绝不覆盖**已有索引 —— 这是踩过的真坑:
      Milvus 不可用时两个 get_all 都返回空, entries 为空, 而旧代码照样
      `index.build([])` + `save()`, 把生产路径上的索引覆盖成 42 字节的空索引,
      还打印"重建完成: 0 条文档"。
      后果: 用户导入一份文档, 反而把原本能用的关键词检索**整条腿打断**,
      错误码/工单号全召不回, 且没有任何报错 (BM25 只是"无结果")。

      降级不是破坏: 拿不到新数据就保留旧索引, 宁可索引是旧的 (可能缺新文档),
      也不能是空的 (什么都不剩)。

    ⚠️ 三道防线缺一不可 (只做第一道仍会坏):
      0. **任一集合读失败 ⇒ 整次中止** (2026-12-05 评审修复) —— 残缺数据与空数据
         一样会破坏索引: 缺的是一整个集合 (见下方「防线 0」处的说明)。
      1. 输入非空校验 —— 0 条不写
      2. **产物回读校验** —— save() 之后 load() 回来验 ids 非空。
         "没抛异常"不等于"写进去了": 磁盘满、路径不可写、序列化异常,
         都可能留下一个能 load 但内容为空的文件。
      3. **进程内缓存失效** —— 写进磁盘不等于本进程读得到,
         _bm25_index 是模块级单例, 不失效的话新文档在本进程里召不回。
    """
    store = get_chroma_store()
    entries = []
    failed = []

    for collection in ("faqs", "documents"):
        try:
            for doc in store.get_all(collection):
                # ⚠️ `(doc.get("text") or "")`: 键存在但值为 None 时
                # get 的默认值不生效, 下面 .strip() 直接 AttributeError
                text = (doc.get("text") or "").strip()
                if text:
                    # ⭐ 顺带把引用展示名存进索引（format 3）。
                    #   与向量路同一个派生函数 → 同一条记录两路同名。
                    #   `(doc.get("metadata") or {})`: 存量/测试桩的
                    #   get_all 可能根本不返回 metadata 键, 缺键时留空名。
                    entries.append({
                        "id": doc.get("id"),
                        "text": text,
                        "name": derive_source_name(doc.get("metadata")),
                    })
        except Exception as e:
            failed.append(collection)
            logger.warning(
                "[ingest] BM25 重建读取 %s 失败: %s: %s",
                collection, type(e).__name__, e,
            )

    # ---- 包自带文档（规约决策 47）----
    # ⭐ 不带上它们的话, 本函数会把包里的知识从关键词检索里整体抹掉
    #   （症状: 用户上传一份文档 ⇒ 包知识搜不到了, 且没有任何报错）。
    pack_entries = _pack_bm25_entries()
    if pack_entries:
        entries.extend(pack_entries)

    # ---- 防线 0 (2026-12-05 评审修复 P1): 任一集合读失败 ⇒ 整次重建中止 ----
    # 此前只挡「0 条」: 一个集合失败、另一个正常时, 照样用残缺数据覆盖完整索引 ——
    # faqs 读失败 ⇒ 116 条 FAQ 从关键词检索里消失; documents 读失败 ⇒ 所有已导入
    # 文档都搜不到。这与本函数自己的原则相反: 拿不到**完整**的新数据就保留旧索引,
    # 宁可索引是旧的 (可能缺新文档), 也不能是缺了一整类的。
    # (集合本来就是空的不是失败: 0 行、没有异常, 照常参与重建。)
    if failed:
        logger.error(
            "[ingest] BM25 重建中止: 读取 %s 失败, 保留原索引不覆盖 —— "
            "用残缺数据重建会让整个集合从关键词检索里消失 (已读到 %d 条)。",
            "、".join(failed), len(entries),
        )
        return

    # ---- 防线 1: 输入非空 ----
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

    # ---- 防线 2: 产物回读校验 ----
    # "save 没抛异常" 不等于 "索引可读且非空"。回读失败要报出来,
    # 否则就是又一次无声的数据损坏 —— 而 BM25 无结果会被降级链当成正常未命中。
    try:
        verified = BM25Index.load(settings.BM25_INDEX_PATH)
        if not verified.ids:
            logger.error(
                "[ingest] BM25 重建回读校验失败: 索引可加载但 ids 为空 (%d 条写入)。"
                "文件已损坏, 请手动删除 %s 后重跑 seed。",
                len(entries), settings.BM25_INDEX_PATH,
            )
            return
    except Exception as e:
        logger.error(
            "[ingest] BM25 重建回读校验失败: %s: %s —— 索引文件可能已损坏, "
            "请手动删除 %s 后重跑 seed。",
            type(e).__name__, e, settings.BM25_INDEX_PATH,
        )
        return

    # ---- 防线 3: 进程内缓存失效 ----
    # 不做这一步, 新导入的文档在本进程里仍然召不回 (要重启才生效),
    # 表现为"导入成功但检索不到"且无任何报错。
    invalidate_bm25_cache()

    logger.info("[ingest] BM25 重建完成: %d 条文档 (回读校验通过) -> %s",
                len(verified.ids), settings.BM25_INDEX_PATH)


# ============================================================
# 权限元数据 (AGENTS.md 约定 #8「权限字段三处同步」的写入侧)
# ============================================================
#
# 设计思路:
#  1. SQLite documents 表是**定义层**, 但定义不等于落库 —— 导入流水线
#     曾经只把 doc_id/doc_name/chunk_index 三个 key 写进 Milvus,
#     6 个权限字段一个都没带。结果: 分块在向量库里没有任何权限标签,
#     下游只能退化成"检索到再想办法", 权限过滤形同虚设。
#  2. 权限字段必须在**三处**同步(SQLite / Milvus metadata / Neo4j Document 节点),
#     缺任一处都会产生"换个入口就绕过权限"的漏洞。
#  3. read_deny_user 在 Milvus 里是 **list**、在 Neo4j 里是 **JSON 字符串**:
#     Milvus metadata 整体 JSON 序列化, list 合法; 而 Neo4j 属性只存标量,
#     写 list 会被驱动拒绝/丢弃, retrieval_filter._as_id_list 依赖能 json.loads
#     还原 —— 存成别的形态, 黑名单会退化成逐字符比对, 权限形同虚设。
# ============================================================

# 6 个权限字段 + 存量数据的安全默认值
# ⚠️ 默认值与 _ensure_documents_table 的列 DEFAULT 一致，但 read_deny_user 在
#    **这里**是 list 而在 DB 列里是 JSON 字符串 —— 本函数的契约是"已归一化",
#    由 _parse_id_list 负责形态转换。写成 "[]" 会在下游被 list() 拆成 ['[', ']']。
PERMISSION_FIELDS = (
    "author_id",
    "team_id",
    "is_public",
    "doc_status",
    "read_deny_user",
    "security_level",
)

_PERMISSION_DEFAULTS: dict = {
    "author_id": None,
    "team_id": "team_default",
    "is_public": True,
    "doc_status": "published",
    "read_deny_user": [],
    "security_level": "public",
}


def _parse_id_list(value) -> list[str]:
    """把 read_deny_user 归一成 list[str]（容忍 JSON 串 / 逗号分隔裸串 / None）

    ⚠️ 不能直接当 list 用: 存量库里可能是 NULL、JSON 串或逗号分隔裸串,
    直接 `value or []` 拿到的是字符串, 后面 `user_id in value` 会变成
    **逐字符比对**（AGENTS.md 约定 #11.2 的同类坑）。
    """
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value]
    text = str(value)
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        return [p.strip() for p in text.split(",") if p.strip()]
    return parsed if isinstance(parsed, list) else [str(parsed)]


def _load_permission_fields(doc_id: str) -> dict:
    """读该文档的 6 个权限字段，返回**已归一化**的 dict。

    缺记录 / 缺列 / 字段为 NULL 一律返回安全默认值且**不抛**:
      - 导入瞬间记录可能已被并发删除, 抛异常会让整条导入失败(被吞成 status=error,
        文档白导一遍);
      - 存量数据缺列是常态, ALTER TABLE ADD COLUMN ... DEFAULT 只对**新增**行生效,
        老行仍是 NULL —— 所以必须逐字段兜底, 不能指望 DB 的 DEFAULT。

    ⚠️ 这些默认值是"最宽松"的(公开/已发布)。这是有意的取舍: 此处抛异常或
    拒绝写入, 都会让文档导入整体失败, 代价远大于"权限标签偏宽松"——
    真正的拒绝点在检索期(permitted_doc_ids 下推 + 二次校验), 那里是硬边界。
    """
    values = dict(_PERMISSION_DEFAULTS)
    conn = None
    try:
        conn = _get_db()
        row = conn.execute(
            f"SELECT {', '.join(PERMISSION_FIELDS)} FROM documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
    except sqlite3.Error as e:
        # 表不存在 / 列没补齐（_ensure_documents_table 未跑）→ 用默认值继续
        logger.warning(
            "[ingest] 读权限字段失败(doc_id=%s)，按默认值写入: %s: %s",
            doc_id, type(e).__name__, e,
        )
        return values
    finally:
        if conn is not None:
            conn.close()

    if not row:
        logger.warning(
            "[ingest] 文档记录不存在(doc_id=%s)，按默认权限写入 metadata —— "
            "该文档的权限标签不可信，检索期仍受 permitted_doc_ids 硬过滤约束",
            doc_id,
        )
        return values

    # ⚠️ `(row[k] or DEFAULT)` 不是 `row[k] or DEFAULT` 的同义词 —— 键存在但值为
    #   None 时必须显式兜底（约定 #11.2）。这里用逐字段 if 保持可读性。
    author_id = row["author_id"]
    if author_id is not None:
        values["author_id"] = str(author_id)
    team_id = row["team_id"]
    if team_id is not None:
        values["team_id"] = str(team_id)
    if row["is_public"] is not None:
        values["is_public"] = bool(row["is_public"])
    doc_status = row["doc_status"]
    if doc_status is not None:
        values["doc_status"] = str(doc_status)
    if row["read_deny_user"] is not None:
        values["read_deny_user"] = _parse_id_list(row["read_deny_user"])
    else:
        values["read_deny_user"] = []
    security_level = row["security_level"]
    if security_level is not None:
        values["security_level"] = str(security_level)

    return values


def _chunk_metadata(doc_id: str, filename: str, chunk_count: int) -> list[dict]:
    """构造 Milvus 分块 metadata: 3 个原有 key + 6 个权限字段。

    ⚠️ 为什么不内联在 run_ingest 里读库: run_ingest 只该做编排,
    读库与归一化的细节留在这里, 才能被单测直接锚定。
    """
    perms = _load_permission_fields(doc_id)
    return [
        {
            "doc_id": doc_id,
            "doc_name": filename,
            "chunk_index": i,
            "author_id": perms["author_id"],
            "team_id": perms["team_id"],
            "is_public": perms["is_public"],
            "doc_status": perms["doc_status"],
            # 逐块独立 list: 共享同一个可变对象时, 任何一处原地修改会污染全部块
            "read_deny_user": list(perms["read_deny_user"]),
            "security_level": perms["security_level"],
        }
        for i in range(chunk_count)
    ]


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
        # 策略只负责"怎么切"; id 与 metadata 的所有权留在本模块（见 chunking/base.py
        # 设计思路 2: 分块 id 格式被权限校验/引用溯源/delete_by_where 四处依赖,
        # 一旦策略能改 id, 这些会**静默失效**）
        chunk_objs = get_strategy().split(text)
        # 契约 2: extractor 只吃字符串。返回对象会在 f-string 里抛 TypeError
        # 并被吞成"零实体但 status=ok" —— 那是最难查的一类静默失败
        chunks = [c.text for c in chunk_objs]
        logger.info("[ingest] %s: %d 字 → %d 块 (策略=%s)", filename, len(text),
                    len(chunks), get_strategy().name)
        # 快路径：全部分块向量化
        _update_doc(doc_id, progress=20, stage=f"向量化 0/{len(chunks)} 块")
        store = get_chroma_store()
        metadatas = _chunk_metadata(doc_id, filename, len(chunks))
        store.add_documents(
            collection_name="documents",
            # ⚠️ id 格式是承重墙: 权限校验(graph_rag 从 id 字符串 rsplit 取 owner)、
            #   引用溯源、delete_by_where 四处都依赖 "{doc_id}_chunk_{i}"。
            #   改格式 = 权限校验与删除**静默全通过 + 留孤儿块**。
            ids=[f"{doc_id}_chunk_{i}" for i in range(len(chunks))],
            documents=chunks,
            metadatas=metadatas,
        )
        _update_doc(doc_id, progress=60, stage=f"向量化 {len(chunks)}/{len(chunks)} 块")
        logger.info("[ingest] 向量化完成: %d 块", len(chunks))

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
            logger.info("[ingest] 图谱写入: %d 实体, %d 关系",
                        entity_count, relation_count)
        except Exception as e:
            status = "partial"
            # 降级路径必须走 logger: print 不受日志级别控制、无法被采集,
            # 而"图谱没写进去"正是事后排查"为什么搜不到"的关键线索
            logger.warning("[ingest] LLM 抽取失败，降级为仅向量化: %s: %s",
                           type(e).__name__, e)

        _update_doc(doc_id, progress=99, stage="重建检索索引")
        _rebuild_bm25()

        _update_doc(
            doc_id, progress=100, stage="完成", status=status,
            chunk_count=len(chunks), entity_count=entity_count,
            relation_count=relation_count,
        )

    except Exception as e:
        msg = f"{type(e).__name__}: {e}"
        logger.error("[ingest] 导入失败 %s: %s", filename, msg)
        _update_doc(doc_id, status="error", stage="失败", error_msg=msg[:500])


def _write_to_graph(doc_id: str, filename: str, extraction: dict):
    """
    将抽取结果写入 Neo4j

    结构:
      (Document {name: filename}) -[:MENTIONS]-> (实体)
      (实体) -[关系]-> (实体)
    实体按 name+label MERGE，与已有图谱节点融合不重复建

    ⚠️ Document 节点必须**同时**写入 6 个权限属性（AGENTS.md 约定 #8「三处同步」）：
      只写 name + created_at 时, kg/queries 的权限下推无从判断该文档对谁可见,
      缺口只能靠"没权限就不该走到这里"来兜 —— 那是运气, 不是边界。

    ⭐⭐ 2026-12-05 评审修复 (P0): 实体节点写 `ingest_created` + `source_doc_ids`。
      此前实体只有 name + description, 可见性谓词无从知道「它来自哪份文档」,
      于是私密文档抽出的实体全员可见。两个字段的分工:
        ingest_created  —— 出身标记: 这个节点是**导入建出来的** (ON CREATE 才打)。
                           与种子同名合并时走 ON MATCH, 不打标记 ⇒ 种子内容照常公开。
        source_doc_ids  —— 来源文档 id 列表 (真 list; Neo4j 属性可以存 list)。
                           无论出身如何都记, 既给导入建出的实体做授权依据, 也给
                           合并进来的种子节点留溯源。
      删除文档时的摘除/孤儿清理见 kg/entity_provenance.detach_document_from_entities。
    """
    driver = get_neo4j_driver()
    entities = extraction["entities"]
    relations = extraction["relations"]
    perms = _load_permission_fields(doc_id)

    with driver.session() as session:
        # Document 节点（含权限属性）
        session.run(
            f"MERGE (d:{NodeLabel.DOCUMENT} {{doc_id: $doc_id}}) "
            "SET d.name = $name, d.created_at = $created_at, "
            "d.author_id = $author_id, d.team_id = $team_id, "
            "d.is_public = $is_public, d.doc_status = $doc_status, "
            "d.security_level = $security_level, d.read_deny_user = $read_deny_user",
            doc_id=doc_id, name=filename,
            created_at=datetime.now().isoformat(),
            author_id=perms["author_id"],
            team_id=perms["team_id"],
            is_public=perms["is_public"],
            doc_status=perms["doc_status"],
            security_level=perms["security_level"],
            # ⚠️ 保持 JSON **字符串** 形态: 读取侧 (permissions.row_adapter.parse_id_list
            #   与 kg/queries._not_denied_clause) 都按字符串解析, 这里换形态 = 三处
            #   存储漂移, 黑名单会在某一侧静默失效。
            read_deny_user=json.dumps(perms["read_deny_user"], ensure_ascii=False),
        )

        # 实体节点（name+label MERGE，description 用 COALESCE 保留已有值）
        # 一条语句完成 MERGE + 记来源: 分成两条写, 中间失败会留下「有标记没来源」
        # 的实体 —— 它对所有人不可见, 且没人能再把它找回来。
        for ent in entities:
            session.run(
                f"MERGE (n:{ent['label']} {{name: $name}}) "
                "ON CREATE SET n.description = $desc, n.ingest_created = true, "
                "                 n.source_doc_ids = [$doc_id] "
                "ON MATCH SET n.description = COALESCE(n.description, $desc) "
                "WITH n "
                "WHERE NOT $doc_id IN coalesce(n.source_doc_ids, []) "
                "SET n.source_doc_ids = coalesce(n.source_doc_ids, []) + $doc_id",
                name=ent["name"], desc=ent.get("description", ""), doc_id=doc_id,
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


def sync_document_permission_stores(doc_id: str) -> bool:
    """权限字段被修改之后, 把 SQLite (定义层) 的当前值同步到 Neo4j Document 节点。

    AGENTS.md 约定 #8: 权限字段是三处存储, 改一处必须同步另外两处。PUT
    /api/documents/{id}/permissions 此前只写 SQLite —— 图谱里的 Document 节点留着
    旧值。图谱页与节点抽屉的黑名单判定读的正是节点上的 read_deny_user: 用户把某人
    从黑名单移走之后, 图谱里那份旧名单还在拦他 (2026-12-05 评审修复, P1)。

    ⚠️ 只 UPDATE 已有的节点, 不 MERGE: 抽取失败/未走到图谱写入的文档在图里没有
      Document 节点, 凭空补一个等于给检索凭空添一个没有分块的来源。

    ⚠️ Milvus 分块 metadata 的同步**不在本函数内** (见模块 docstring 的已知边界):
      当前没有任何读取方消费分块上的权限标签 (检索权限全部由 SQLite →
      permitted_doc_ids 决定), 旧值不会放宽访问; 而盲写 Milvus 的 upsert 语义
      未经真实验证, 风险大于收益。

    返回是否同步成功。失败不抛: SQLite 是定义层, 检索判定不受影响; 由调用方决定
    怎么把「没同步上」告诉使用者。
    """
    perms = _load_permission_fields(doc_id)
    try:
        driver = get_neo4j_driver()
        with driver.session() as session:
            session.run(
                f"MATCH (d:{NodeLabel.DOCUMENT} {{doc_id: $doc_id}}) "
                "SET d.author_id = $author_id, d.team_id = $team_id, "
                "d.is_public = $is_public, d.doc_status = $doc_status, "
                "d.security_level = $security_level, d.read_deny_user = $read_deny_user",
                doc_id=doc_id,
                author_id=perms["author_id"],
                team_id=perms["team_id"],
                is_public=perms["is_public"],
                doc_status=perms["doc_status"],
                security_level=perms["security_level"],
                # 与 _write_to_graph 同一形态 (JSON 字符串), 三处存储不漂移
                read_deny_user=json.dumps(perms["read_deny_user"], ensure_ascii=False),
            )
        return True
    except Exception as e:  # noqa: BLE001 - 同步失败降级, 但必须留日志
        logger.error(
            "[ingest] 权限字段变更未能同步到 Neo4j (doc_id=%s): %s: %s —— "
            "图谱里的 Document 节点仍是旧权限标签, 图谱页/节点抽屉对它的判定可能过期",
            doc_id, type(e).__name__, e,
        )
        return False


# ============================================================
# 删除清理链
# ============================================================

def delete_document(doc_id: str) -> bool:
    """
    删除文档（五处全清）

    1. ChromaDB: 按 where doc_id 删全部分块
    2. Neo4j:
       a. 实体来源: 把这份文档从实体的 source_doc_ids 里摘掉; 导入建出、且再无
          来源的实体连同关系一并删除 (kg/entity_provenance)
       b. DETACH DELETE Document 节点（MENTIONS 边随节点删除）
    3. SQLite: 删 documents 记录（先读出 file_path，原件删除在最后一步）
    4. BM25: 重建
    5. 磁盘: 删 UPLOAD_DIR 下已落盘的原件（文档预览的数据来源）

    ⭐ 2026-12-05 评审修复 (P0): 此前第 2 步只删 Document 节点, 文档抽出的实体
      原样留在图里 ("已并入图谱资产")。而实体的描述是从**这份文档的内容**里提炼的
      —— 文档删了, 实体却还在, 且不再受任何文档的权限约束。现在:
        · 导入建出的实体, 没有剩余来源 ⇒ 删 (它的全部内容都来自已删除的文档)
        · 与种子同名合并的节点 ⇒ 留着 (种子的内容不属于任何文档), 只摘来源
        ⚠️ 文档抽取的**关系**仍没有来源记录, 这里不删关系 (见 entity_provenance 模块说明)。

    返回:
        是否删除成功（不存在返回 False）
    """
    _ensure_documents_table()

    conn = _get_db()
    try:
        row = conn.execute(
            "SELECT id, file_path FROM documents WHERE id = ?", (doc_id,)
        ).fetchone()
        if not row:
            return False
        file_path = row["file_path"] if "file_path" in row.keys() else ""
        conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        conn.commit()
    finally:
        conn.close()

    # 1. 向量库分块
    # ⚠️ 这两段的失败不能只 print: 删除是"四处清理链"的一环,
    #    任何一处静默失败都会留下**孤儿数据**(SQLite 行删了但向量还在 /
    #    Neo4j 节点还在), 表现为"文档明明删了却还能搜到", 且没有任何报错。
    #    降级继续是对的(不能因清理失败而卡住删除), 但必须留日志。
    try:
        removed = get_chroma_store().delete_by_where(
            "documents", {"doc_id": doc_id}
        )
        logger.info("[ingest] 向量库删除 %d 个分块", removed)
    except Exception as e:
        logger.error("[ingest] 向量库删除失败(可能残留孤儿分块): %s: %s",
                     type(e).__name__, e)

    # 2a. Neo4j 实体来源: 摘掉这份文档, 导入建出的孤儿一并删除
    #     与 2b 分开 try: 实体这边失败不该连累 Document 节点的删除 (反过来, 只删了
    #     Document 而没摘来源时, 那些实体会一直指着一份已删除的文档 ⇒ 对所有人
    #     不可见 —— 是收窄, 不是泄露; 留日志等人工处理)。
    try:
        driver = get_neo4j_driver()
        # 修复上线前导入的文档, 其实体可能还没有来源属性 (启动回填未成功时):
        # 摘除按 source_doc_ids 匹配, 没回填就找不到它们 ⇒ 先确保回填过 (幂等)。
        ensure_entity_sources_backfilled(driver)
        purged = detach_document_from_entities(doc_id, driver)
        if purged:
            logger.info("[ingest] Neo4j 随文档删除 %d 个无来源实体", purged)
    except Exception as e:
        logger.error("[ingest] Neo4j 实体来源摘除失败(可能残留指向已删文档的实体): %s: %s",
                     type(e).__name__, e)

    # 2b. Neo4j Document 节点（连边一起删）
    try:
        driver = get_neo4j_driver()
        with driver.session() as session:
            session.run(
                f"MATCH (d:{NodeLabel.DOCUMENT} {{doc_id: $doc_id}}) "
                "DETACH DELETE d",
                doc_id=doc_id,
            )
        logger.info("[ingest] Neo4j Document 节点已删除")
    except Exception as e:
        logger.error("[ingest] Neo4j 删除失败(可能残留孤儿节点): %s: %s",
                     type(e).__name__, e)

    # 3. BM25 重建
    _rebuild_bm25()

    # 4. 磁盘原件 (文档预览的数据来源)
    #    放最后: 前面任一环失败都要能删掉文件, 否则磁盘上会永久留下
    #    数据库里已不存在的孤儿原件, 而用户在界面上再也点不到、也删不掉。
    delete_original_file(file_path)

    return True
