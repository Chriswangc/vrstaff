"""
================================================================
模块名: app/kernel/importer.py
作用: **领域包文档的启动期导入**（指纹幂等 → 向量集合 + BM25 索引）
================================================================
设计思路:
  1. ⭐ **换域不改代码**的最后一块拼图：包的 `knowledge/` 目录里的文档
     在启动时被导入成可检索的知识。
     实施人员只放文件，不需要改种子脚本、不需要写 Python。

  2. ⭐ **指纹幂等**（规约决策 47）：
     指纹 = 包 id + 每个文档的（相对路径, 大小, mtime）→ sha256。
     指纹没变 ⇒ 不重复导入（每次启动都重灌一遍向量库既慢又脏）。

  3. ⭐ **两个集合，两个所有权**：
       · `{pack_id}__documents`      —— **包自带**知识（导入器独占，可整体重建）
       · `{pack_id}__user_documents` —— 用户导入的文档（摄取管线独占）
     分开的理由：包知识要能被**整体重建**（改一个文件就重灌），
     而用户文档不能被重建冲掉 —— 混在一个集合里就没有"只清自己的"这个操作。

  4. ⚠️ 文档 id 用 `pkg_{pack_id}_{slug}` 前缀：
     BM25 索引里**没有 metadata**，靠 id 前缀就能判"这是包自带知识"
     （它不受文档权限体系约束，但别的包的知识也不在 —— 切包不串味）。
================================================================
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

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

#: 参与导入的文档后缀。
SUPPORTED_SUFFIXES = {".md", ".txt"}

#: 文档 id 的 slug 清洗（非字母数字 → 下划线）。
_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")


@dataclass
class ImportReport:
    """一次导入的结果。"""

    imported: bool = False
    doc_count: int = 0
    chunk_count: int = 0
    skipped_reason: str = ""
    errors: list[str] = field(default_factory=list)
    fingerprint: str = ""

    def summary(self) -> str:
        if self.skipped_reason:
            return f"跳过导入（{self.skipped_reason}）"
        if self.errors:
            return f"导入失败：{'; '.join(self.errors)}"
        return f"导入 {self.doc_count} 个文档 / {self.chunk_count} 个块"


# ============================================================
# 指纹
# ============================================================


def _doc_files(pack: Pack) -> list[Path]:
    """包内可导入的文档（按相对路径排序 ⇒ 指纹稳定）。"""
    if not pack.knowledge.docs:
        return []
    base = Path(pack.root) / pack.knowledge.docs
    if not base.exists():
        return []
    out = [
        p
        for p in base.rglob("*")
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
    ]
    return sorted(out, key=lambda p: p.relative_to(base).as_posix())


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


def _read_fingerprint(pack: Pack, data_root: str) -> str:
    path = fingerprint_path(data_root, pack.id)
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("fingerprint", "")
    except (OSError, ValueError):
        return ""


def _write_fingerprint(pack: Pack, data_root: str, fingerprint: str) -> None:
    path = fingerprint_path(data_root, pack.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"pack_id": pack.id, "fingerprint": fingerprint}, ensure_ascii=False),
        encoding="utf-8",
    )


# ============================================================
# 导入
# ============================================================


def _slug(name: str) -> str:
    stem = Path(name).stem.lower()
    slug = _SLUG_PATTERN.sub("_", stem).strip("_")
    return slug or "doc"


def _doc_id(pack: Pack, path: Path) -> str:
    """包内文档的稳定 id：`pkg_{pack_id}_{slug}`。

    ⚠️ 同名文件（不同目录）会撞 id ⇒ 追加路径哈希。
    """
    base = Path(pack.root) / pack.knowledge.docs
    try:
        rel = path.relative_to(base).as_posix()
    except ValueError:
        rel = path.name
    digest = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:8]
    return f"pkg_{pack.id}_{_slug(path.name)}_{digest}"


def import_pack_documents(pack: Pack, *, data_root: str | None = None, force: bool = False) -> ImportReport:
    """把包内文档导入向量库（指纹幂等）。

    :param pack: 领域包
    :param data_root: 数据根（默认取配置）
    :param force: 强制重灌（忽略指纹）
    """
    from app.config import settings

    root = data_root or settings.VRSTAFF_DATA_DIR
    report = ImportReport()

    files = _doc_files(pack)
    fingerprint = compute_fingerprint(pack)
    report.fingerprint = fingerprint

    if not force and _read_fingerprint(pack, root) == fingerprint:
        report.skipped_reason = "指纹未变"
        return report

    if not files:
        report.skipped_reason = "包里没有可导入的文档"
        _write_fingerprint(pack, root, fingerprint)
        return report

    try:
        from app.chunking.registry import get_strategy
        from app.packs.runtime import active_collection
        from app.retrieval.chroma_store import get_chroma_store
    except Exception as e:  # noqa: BLE001
        report.errors.append(f"依赖不可用: {type(e).__name__}: {e}")
        return report

    store = get_chroma_store()
    collection = active_collection(PACK_COLLECTION_BASE)
    ids: list[str] = []
    documents: list[str] = []
    metadatas: list[dict] = []

    try:
        # ⭐ 先清空再灌：这个集合**归导入器独占**
        #   （用户文档在另一个集合），所以整体重建是安全的。
        store.clear_collection(collection)
    except Exception as e:  # noqa: BLE001
        logger.warning("[kernel.importer] 清空集合 %s 失败: %s: %s", collection, type(e).__name__, e)

    strategy = get_strategy()
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            report.errors.append(f"{path.name}: 读取失败 {e}")
            continue
        if not text.strip():
            continue
        doc_id = _doc_id(pack, path)
        chunks = [c.text for c in strategy.split(text)]
        if not chunks:
            continue
        for i, chunk in enumerate(chunks):
            ids.append(f"{doc_id}_chunk_{i}")
            documents.append(chunk)
            metadatas.append({
                "doc_id": doc_id,
                "doc_name": path.name,
                "pack_id": pack.id,
                "chunk_index": i,
            })
        report.doc_count += 1
        report.chunk_count += len(chunks)

    if ids:
        try:
            store.add_documents(
                collection_name=collection,
                ids=ids,
                documents=documents,
                metadatas=metadatas,
            )
        except Exception as e:  # noqa: BLE001
            report.errors.append(f"写入向量库失败: {type(e).__name__}: {e}")
            return report

    try:
        rebuild_bm25_index(pack, data_root=root)
    except Exception as e:  # noqa: BLE001
        report.errors.append(f"重建 BM25 索引失败: {type(e).__name__}: {e}")
        return report

    ensure_pack_dirs(root, pack.id)
    _write_fingerprint(pack, root, fingerprint)
    report.imported = True
    return report


def rebuild_bm25_index(pack: Pack, *, data_root: str | None = None) -> int:
    """按包重建 BM25 索引（读包集合 + 用户集合）。

    ⚠️ **读不到数据就不覆盖**已有索引（沿用摄取侧的既有纪律）：
       拿不到新数据时保留旧索引，宁可索引旧，也不要索引空 ——
       空索引的表现是"检索正常但恒无命中"，比报错难查得多。
    """
    from app.config import settings

    root = data_root or settings.VRSTAFF_DATA_DIR
    paths = pack_paths(root, pack.id)

    from app.packs.runtime import active_collection
    from app.retrieval.bm25 import BM25Index
    from app.retrieval.chroma_store import get_chroma_store

    store = get_chroma_store()
    entries: list[dict] = []
    for base in (PACK_COLLECTION_BASE, USER_COLLECTION_BASE):
        try:
            rows = store.get_all(active_collection(base))
        except Exception as e:  # noqa: BLE001
            logger.warning(
                "[kernel.importer] BM25 重建读取 %s 失败: %s: %s", base, type(e).__name__, e
            )
            continue
        for row in rows:
            text = (row.get("text") or "").strip()
            if not text:
                continue
            meta = row.get("metadata") or {}
            entries.append({
                "id": row.get("id"),
                "text": text,
                "name": meta.get("doc_name") or meta.get("name") or "",
            })

    if not entries:
        raise RuntimeError("BM25 重建中止：读不到任何文档，保留原索引不覆盖")

    index = BM25Index()
    index.build(entries)
    index.save(str(paths["bm25"]))
    return len(entries)
