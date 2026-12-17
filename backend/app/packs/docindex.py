"""
================================================================
模块名: app/packs/docindex.py
作用: **包内文档 → 可检索条目**（读正文 → 切块 → 稳定 id）
================================================================
设计思路:
  1. ⭐ 这一层住在 `app/packs/`，**不**住在 `app/agent/kernel/importer.py`：
     它同时被两处使用 ——
       · 导入器（写向量库 + 建 BM25 索引）
       · 摄取流水线（用户上传文档后重建 BM25 索引）
     后者不属于内核。放内核里会让摄取流水线反向依赖内核，
     而摄取流水线又要用 `app/knowledge/ingestion/parser.py` 解析 PDF/DOCX ⇒ 成环。

  2. ⭐ **不依赖向量库**：包内文档是**磁盘上的文件**，
     所以词法路（BM25）能在**没有 Milvus、没有嵌入模型**的环境里建成。
     这正是"最小部署"（规约决策 51 的 HR 最小包）能检索的前提 ——
     否则向量路一挂，检索恒空，而空检索在界面上与"没有相关资料"**长得一样**。

  3. ⭐ 文档 id 是**承重墙**：`pkg_{pack_id}_{slug}_{sha1(relpath)[:8]}`。
     BM25 索引里**没有 metadata**，判"这是哪个包的知识"只能靠 id 前缀
     （见 `app/agent/kernel/knowledge.py::_is_pack_knowledge`）。
     ⇒ 同名文件（不同目录）必须靠路径哈希区分，否则 id 会撞 ——
       撞了的症状是"两个文档互相覆盖"，而且**不报错**。

  4. ⭐ 支持的后缀与摄取管线**同源**（`app/knowledge/ingestion/parser.py::SUPPORTED_TYPES`）。
     两处各写一份清单，迟早漂 ⇒ 漂了的后果是"用户能传的格式，包却导不进去"。
================================================================
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

#: 包自带文档的 id 前缀（**承重墙**，见模块说明 3）。
PACK_DOC_PREFIX = "pkg_"

#: 参与导入的文档后缀（与摄取管线的 SUPPORTED_TYPES 对齐，见模块说明 4）。
SUPPORTED_SUFFIXES = {".md", ".markdown", ".txt", ".pdf", ".docx"}

#: 文档 id 的 slug 清洗（非字母数字 → 下划线）。
_SLUG_PATTERN = re.compile(r"[^a-z0-9]+")

#: 纯文本类后缀（不需要 PDF/DOCX 解析器 ⇒ 不引入额外依赖）。
_PLAIN_SUFFIXES = {".md", ".markdown", ".txt"}


@dataclass
class PackDocument:
    """包内的一个文档（已读出正文，未切块）。"""

    doc_id: str
    name: str
    path: Path
    text: str


@dataclass
class PackIndexResult:
    """一次「包内文档 → 条目」的结果。"""

    entries: list[dict] = field(default_factory=list)
    doc_count: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


# ============================================================
# 文件枚举
# ============================================================


def pack_doc_files(pack) -> list[Path]:
    """包内可导入的文档（按相对路径排序 ⇒ 指纹稳定）。"""
    if not pack.knowledge.docs:
        return []
    base = Path(pack.root) / pack.knowledge.docs
    if not base.exists():
        return []
    return sorted(
        (
            p
            for p in base.rglob("*")
            if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
        ),
        key=lambda p: p.relative_to(base).as_posix(),
    )


def _slug(name: str) -> str:
    stem = Path(name).stem.lower()
    slug = _SLUG_PATTERN.sub("_", stem).strip("_")
    return slug or "doc"


def pack_doc_id(pack, path: Path) -> str:
    """包内文档的稳定 id：`pkg_{pack_id}_{slug}_{sha1(relpath)[:8]}`。

    ⚠️ 同名文件（不同目录）会撞 id ⇒ 追加相对路径哈希。
    """
    base = Path(pack.root) / pack.knowledge.docs
    try:
        rel = path.relative_to(base).as_posix()
    except ValueError:
        rel = path.name
    digest = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:8]
    return f"{PACK_DOC_PREFIX}{pack.id}_{_slug(path.name)}_{digest}"


def pack_doc_prefix(pack_id: str) -> str:
    """某个包的文档 id 前缀（`pkg_{pack_id}_`）。"""
    return f"{PACK_DOC_PREFIX}{pack_id}_"


# ============================================================
# 读正文
# ============================================================


def read_pack_document(path: Path) -> str:
    """读出文档正文（PDF/DOCX 走摄取管线**同一个**解析入口）。

    ⚠️ 纯文本类后缀直接 UTF-8 解码 ⇒ **不引入** PDF/DOCX 解析器的依赖
       （`pypdf` / `python-docx` 只在真的要解析时才 import）。
    """
    suffix = path.suffix.lower()
    if suffix in _PLAIN_SUFFIXES:
        return path.read_text(encoding="utf-8", errors="ignore")
    from app.knowledge.ingestion.parser import parse_document

    return parse_document(path.name, path.read_bytes())


# ============================================================
# 切块 → 条目
# ============================================================


def pack_documents(pack) -> tuple[list[PackDocument], list[str]]:
    """包内文档 → 正文（读失败的记进 errors，不中断整批）。"""
    docs: list[PackDocument] = []
    errors: list[str] = []
    for path in pack_doc_files(pack):
        try:
            text = read_pack_document(path)
        except Exception as e:  # noqa: BLE001 - 单个文档读失败不该让整包导不进去
            errors.append(f"{path.name}: 读取失败 {type(e).__name__}: {e}")
            continue
        if not text.strip():
            continue
        docs.append(
            PackDocument(
                doc_id=pack_doc_id(pack, path),
                name=path.name,
                path=path,
                text=text,
            )
        )
    return docs, errors


def pack_entries(pack, *, strategy=None) -> PackIndexResult:
    """包内文档 → 检索条目（`{"id", "text", "name", "doc_id"}`）。

    ⭐ 块的 id 沿用**承重墙格式** `{doc_id}_chunk_{i}`
       （`app/agent/kernel/knowledge.py::_owner_doc_id` 反解归属文档靠它）。
    """
    if strategy is None:
        from app.knowledge.chunking.registry import get_strategy

        strategy = get_strategy()

    result = PackIndexResult()
    docs, errors = pack_documents(pack)
    result.errors.extend(errors)
    for doc in docs:
        chunks = [c.text for c in strategy.split(doc.text)]
        if not chunks:
            continue
        for i, chunk in enumerate(chunks):
            result.entries.append({
                "id": f"{doc.doc_id}_chunk_{i}",
                "text": chunk,
                "name": doc.name,
                "doc_id": doc.doc_id,
            })
        result.doc_count += 1
    return result


def current_pack_bm25_entries(
    *, domain_pack: str, expected_pack_id: str, target_index: str, data_dir: str
) -> list[dict]:
    """当前激活包自带文档条目（仅在重建目标就是本包 BM25 索引文件时才返回）。

    ⭐ 为什么放在 `app/packs/`：包加载走 `app.packs.loader`（声明加载层），
      而 L3 知识层（`ingestion`）不得 import 声明加载器 ⇒ 由本层代劳。
    """
    from app.packs.loader import assert_valid_pack, load_pack
    from app.packs.storage import bm25_index_path

    try:
        pack = assert_valid_pack(load_pack(domain_pack))
    except Exception as e:  # noqa: BLE001 - 包加载失败不该让摄取流水线崩掉
        logger.error(
            "[docindex] 包加载失败，跳过包自带文档（重建会缺包条目）: %s: %s",
            type(e).__name__,
            e,
        )
        return []
    if pack.id != expected_pack_id:
        return []
    try:
        target = Path(target_index).resolve()
        own = bm25_index_path(data_dir, pack.id).resolve()
    except OSError:
        return []
    if target != own:
        return []
    return pack_entries(pack).entries
