"""
================================================================
模块名: app/agent/kernel/importer.py
作用: **领域包文档的启动期导入**（指纹幂等 → BM25 索引 + 向量库）
================================================================
设计思路:
  1. ⭐ **换域不改代码**的最后一块拼图：包的 `knowledge/` 目录里的文档
     在启动时被导入成可检索的知识。
     实施人员只放文件，不需要改种子脚本、不需要写 Python。

  2. ⭐ **指纹幂等**（规约决策 47）：
     指纹 = 包 id + 每个文档的（相对路径, 大小, mtime）→ sha256。
     指纹没变 ⇒ 不重复导入（每次启动都重灌一遍向量库既慢又脏）。

  3. ⭐ **两个阶段，各自有自己的指纹**：
       · `bm25`    —— 词法路（**不依赖向量库**）
       · `vectors` —— 语义路（要 Milvus + 嵌入模型）
     两阶段分开的理由：**向量路挂掉不能让词法路一起挂**。
     以前只有一个"导入成功/失败"的闸门 ⇒ Milvus 不可用时
     BM25 索引也不写 ⇒ 检索恒空，而"检索恒空"在界面上
     与"知识库里没有相关资料"**长得一样**（这正是 2026-12-06 实测到的）。

  4. ⭐ **两个 collection，两个所有权**（切片 5 后按 `(pack_id, collection)` 定位）：
       · `documents`      —— **包自带**知识（导入器独占，可整体重建）
       · `user_documents` —— 用户导入的文档（摄取管线独占）
     分开的理由：包知识要能被**整体重建**（改一个文件就重灌），
     而用户文档不能被重建冲掉 —— 混在一起就没有"只清自己的"这个操作。
     ⚠️ collection 名**不再参与隔离**（旧 Milvus 侧靠 `<pack>__documents`
        拼接分包，那套命名正是"写读口径不一致"的源头）；隔离靠 pack_id 列。

  5. ⚠️ **pack_id 按 `pack.id` 取，不按"当前激活包"**：
     原来这里用的是 `active_collection()` —— 那取的是**运行时**的激活包，
     于是"给 B 包导入"会写进 **A 包**的数据 ⇒ **串味**。
     导入器必须只认它正在导的那个包。

  6. ⚠️ 文档 id 用 `pkg_{pack_id}_{slug}` 前缀：
     BM25 索引里**没有 metadata**，靠 id 前缀就能判"这是包自带知识"
     （它不受文档权限体系约束，但别的包的知识也不在 —— 切包不串味）。
================================================================
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from app.packs import docindex
from app.packs.models import Pack
from app.packs.storage import (
    PACK_KNOWLEDGE_COLLECTION_BASE,
    USER_DOCUMENTS_COLLECTION_BASE,
    ensure_pack_dirs,
    fingerprint_path,
    pack_paths,
)

logger = logging.getLogger(__name__)

#: 集合基名（**唯一真相源**在 `app/packs/storage.py`，这里只做再导出）。
PACK_COLLECTION_BASE = PACK_KNOWLEDGE_COLLECTION_BASE
USER_COLLECTION_BASE = USER_DOCUMENTS_COLLECTION_BASE

#: 参与导入的文档后缀（真相源在 `app/packs/docindex.py`，这里只做再导出）。
SUPPORTED_SUFFIXES = docindex.SUPPORTED_SUFFIXES

#: 包自带文档的 id 前缀（真相源在 `app/packs/docindex.py`）。
PACK_DOC_PREFIX = docindex.PACK_DOC_PREFIX

#: 导入阶段。
STAGE_BM25 = "bm25"
STAGE_VECTORS = "vectors"
ALL_STAGES = (STAGE_BM25, STAGE_VECTORS)


@dataclass
class ImportReport:
    """一次导入的结果。"""

    imported: bool = False
    doc_count: int = 0
    chunk_count: int = 0
    skipped_reason: str = ""
    errors: list[str] = field(default_factory=list)
    fingerprint: str = ""
    #: 阶段 → 状态（`skipped` / `imported` / `failed` / `no-docs`）。
    stages: dict[str, str] = field(default_factory=dict)

    def summary(self) -> str:
        """一句话账目（启动日志用）。"""
        if self.imported:
            head = f"导入 {self.doc_count} 个文档 / {self.chunk_count} 个块"
        elif self.skipped_reason:
            head = f"跳过导入（{self.skipped_reason}）"
        else:
            head = "未导入"
        if self.stages:
            head += "（" + ", ".join(f"{k}={v}" for k, v in self.stages.items()) + "）"
        if self.errors:
            head += "；问题: " + "; ".join(self.errors)
        return head


# ============================================================
# 指纹
# ============================================================


def _doc_files(pack: Pack) -> list[Path]:
    """包内可导入的文档（按相对路径排序 ⇒ 指纹稳定）。"""
    return docindex.pack_doc_files(pack)


def _doc_id(pack: Pack, path: Path) -> str:
    """包内文档的稳定 id（真相源在 `app/packs/docindex.py`）。"""
    return docindex.pack_doc_id(pack, path)


def compute_fingerprint(pack: Pack) -> str:
    """包的文档指纹（内容标识 ⇒ 变了就重灌）。

    ⚠️ 用 (路径, 大小, mtime) 而不是文件内容哈希：
       大文档逐字节哈希在每次启动都要读一遍全部文件，
       而启动期最不该做的事就是"把包里的文档全读一遍"。
       代价是"改了内容但大小与 mtime 都没变"这种极罕见情况会漏检 ——
       用 `force=True` 可以强制重灌。
    """
    h = hashlib.sha256()
    h.update(pack.id.encode("utf-8"))
    base = Path(pack.root) / pack.knowledge.docs if pack.knowledge.docs else Path(pack.root)
    for path in _doc_files(pack):
        try:
            rel = path.relative_to(base).as_posix()
            stat = path.stat()
        except OSError:
            continue
        h.update(f"|{rel}:{stat.st_size}:{int(stat.st_mtime)}".encode())
    return h.hexdigest()


def _read_state(pack: Pack, data_root: str) -> dict:
    """读包的导入状态文件（指纹 + 各阶段完成到哪个指纹）。"""
    path = fingerprint_path(data_root, pack.id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(pack: Pack, data_root: str, state: dict) -> None:
    path = fingerprint_path(data_root, pack.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(state, ensure_ascii=False),
        encoding="utf-8",
    )


def _mark_stage(pack: Pack, data_root: str, stage: str, fingerprint: str) -> None:
    """记下「某阶段已完成到哪个指纹」（下一次启动据此跳过）。"""
    state = _read_state(pack, data_root)
    state["pack_id"] = pack.id
    state["fingerprint"] = fingerprint
    state[stage] = fingerprint
    _write_state(pack, data_root, state)


def _write_fingerprint(pack: Pack, data_root: str, fingerprint: str) -> None:
    """记录一次**完整**导入（两个阶段都完成）。

    ⚠️ 保留这个名字是因为既有守卫用它模拟"已经导入过"；
       新代码请用 `_mark_stage`（只标记一个阶段）。
    """
    state = _read_state(pack, data_root)
    state["pack_id"] = pack.id
    state["fingerprint"] = fingerprint
    state[STAGE_BM25] = fingerprint
    state[STAGE_VECTORS] = fingerprint
    _write_state(pack, data_root, state)


# ============================================================
# BM25 索引
# ============================================================


def _load_existing_entries(path: Path) -> list[dict]:
    """读现有的 BM25 索引条目（读不到就当空）。

    ⚠️ `BM25Index.load` 对"路径不在允许目录内"会抛 ValueError ——
       那是**安全闸**，不是故障 ⇒ 这里按"没有旧索引"处理并记一条日志。
    """
    from app.knowledge.retrieval.bm25 import BM25Index

    try:
        index = BM25Index.load(str(path))
    except FileNotFoundError:
        return []
    except Exception as e:  # noqa: BLE001 - 旧索引读不了不该阻断导入
        logger.warning(
            "[kernel.importer] 旧 BM25 索引读不了（%s: %s）—— 按空索引处理",
            type(e).__name__,
            e,
        )
        return []
    return [
        {"id": doc_id, "text": text, "name": name}
        for doc_id, text, name in zip(index.ids, index.texts, index.names, strict=False)
    ]


def rebuild_bm25_index(pack: Pack, *, data_root: str | None = None) -> tuple[int, int]:
    """重建该包的 BM25 索引（**合并**语义：只换掉本包的条目）。

    ⭐ 为什么是"合并"而不是"整体替换"：
       该包的 BM25 索引里还住着**不由包导入器拥有**的内容 ——
       种子语料与用户上传的文档。整体替换会把它们一起抹掉 ⇒
       用户上传一份文档，反而把包自带知识从关键词检索里整条腿打断
       （这正是摄取流水线那三道防线要防的事）。

    ⭐ 为什么**不读向量库**：
       包内文档是磁盘上的文件 ⇒ 词法路必须在"没有 Milvus、没有嵌入模型"
       的环境里也能建成（最小部署 / CI）。向量路写进集合的条目 id
       与包文件算出来的**完全一致** ⇒ 合并时天然去重。

    :returns: (文档数, 写入的包内条目数) —— 不含保留下来的其它内容。
    """
    from app.config import settings
    from app.knowledge.retrieval.bm25 import BM25Index

    root = data_root or settings.VRSTAFF_DATA_DIR
    paths = pack_paths(root, pack.id)

    prefix = docindex.pack_doc_prefix(pack.id)
    existing = _load_existing_entries(paths["bm25"])
    kept = [e for e in existing if not str(e.get("id") or "").startswith(prefix)]

    built = docindex.pack_entries(pack)
    entries = kept + built.entries
    if not entries:
        raise RuntimeError(
            "BM25 重建中止：包里没有可索引的文档，索引里也没有其它内容 —— "
            "写空索引会让关键词检索彻底失效"
        )

    index = BM25Index()
    index.build(entries)
    index.save(str(paths["bm25"]))
    return built.doc_count, len(built.entries)


# ============================================================
# 导入
# ============================================================


def _import_bm25_stage(
    pack: Pack,
    root: str,
    fingerprint: str,
    state: dict,
    report: ImportReport,
    force: bool,
) -> None:
    """词法路：把包内文档并进该包的 BM25 索引。"""
    if not force and state.get(STAGE_BM25) == fingerprint:
        report.stages[STAGE_BM25] = "skipped"
        return
    try:
        doc_count, entry_count = rebuild_bm25_index(pack, data_root=root)
    except Exception as e:  # noqa: BLE001 - 词法路失败要如实记，但不崩启动
        report.stages[STAGE_BM25] = "failed"
        report.errors.append(f"BM25 索引构建失败: {type(e).__name__}: {e}")
        return
    report.stages[STAGE_BM25] = "imported"
    report.doc_count = max(report.doc_count, doc_count)
    report.chunk_count = max(report.chunk_count, entry_count)
    _mark_stage(pack, root, STAGE_BM25, fingerprint)


def _import_vector_stage(
    pack: Pack,
    root: str,
    fingerprint: str,
    state: dict,
    report: ImportReport,
    force: bool,
) -> None:
    """语义路：把包内文档写进**本包**的向量集合。"""
    if not force and state.get(STAGE_VECTORS) == fingerprint:
        report.stages[STAGE_VECTORS] = "skipped"
        return

    try:
        from app.knowledge.retrieval.vector_store import get_vector_store

        store = get_vector_store()
    except Exception as e:  # noqa: BLE001 - 向量路不可用是**降级**，不是致命
        report.stages[STAGE_VECTORS] = "failed"
        report.errors.append(f"向量库不可用: {type(e).__name__}: {e}")
        return

    # ⭐ 定位用 **(pack.id, collection)** 两列（不是"当前激活包"）—— 见模块说明 5。
    #   pack_id 必须取"它正在导的那个包"：用激活包会给 B 包写进 A 包的数据 ⇒ 串味。
    #   collection 是**语料类别**（不再参与隔离，见 app/storage/ports.py）。
    pack_id = pack.id
    collection = PACK_COLLECTION_BASE

    built = docindex.pack_entries(pack)
    if built.errors:
        report.errors.extend(built.errors)
    if not built.entries:
        report.stages[STAGE_VECTORS] = "no-docs"
        return

    ids = [e["id"] for e in built.entries]
    documents = [e["text"] for e in built.entries]
    metadatas = [
        {
            "doc_id": e["doc_id"],
            "doc_name": e["name"],
            "pack_id": pack.id,
            "chunk_index": int(e["id"].rsplit("_chunk_", 1)[-1]),
        }
        for e in built.entries
    ]

    try:
        # ⭐ 先清空再灌：这个 collection **归导入器独占**
        #   （用户文档在另一个 collection），所以整体重建是安全的。
        #   ⚠️ 清空必须带 pack_id —— 旧实现按"集合名"清, 而集合名曾是
        #     `<pack>__documents` 才能区分包; 现在集合名只有 "documents",
        #     不带 pack_id 就会把**别的包**的知识一起清掉。
        store.clear_collection(pack_id, collection)
        store.add_documents(
            pack_id=pack_id,
            collection=collection,
            ids=ids,
            documents=documents,
            metadatas=metadatas,
        )
    except Exception as e:  # noqa: BLE001
        report.stages[STAGE_VECTORS] = "failed"
        report.errors.append(f"写入向量库失败: {type(e).__name__}: {e}")
        return

    report.stages[STAGE_VECTORS] = "imported"
    report.doc_count = built.doc_count
    report.chunk_count = max(report.chunk_count, len(built.entries))
    _mark_stage(pack, root, STAGE_VECTORS, fingerprint)


def import_pack_documents(
    pack: Pack,
    *,
    data_root: str | None = None,
    force: bool = False,
    stages: tuple[str, ...] | None = None,
) -> ImportReport:
    """把包内文档导入检索（指纹幂等）。

    :param pack: 领域包
    :param data_root: 数据根（默认取配置）
    :param force: 强制重灌（忽略指纹）
    :param stages: 要跑哪些阶段（默认两阶段都跑）。
                   `("bm25",)` = 只建词法索引（**不需要** Milvus / 嵌入模型）。
    """
    from app.config import settings

    root = data_root or settings.VRSTAFF_DATA_DIR
    wanted = tuple(stages) if stages is not None else ALL_STAGES
    report = ImportReport()

    fingerprint = compute_fingerprint(pack)
    report.fingerprint = fingerprint

    if not _doc_files(pack):
        report.skipped_reason = "包里没有可导入的文档"
        report.stages = dict.fromkeys(wanted, "no-docs")
        return report

    state = _read_state(pack, root)
    if STAGE_BM25 in wanted:
        _import_bm25_stage(pack, root, fingerprint, state, report, force)
    if STAGE_VECTORS in wanted:
        _import_vector_stage(pack, root, fingerprint, state, report, force)

    if report.stages and all(v == "skipped" for v in report.stages.values()):
        report.skipped_reason = "指纹未变"
    report.imported = any(v == "imported" for v in report.stages.values())

    ensure_pack_dirs(root, pack.id)
    return report
