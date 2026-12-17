"""
================================================================
模块名: app/packs/storage.py
作用: 领域包的**存储命名空间**（纯函数，不碰 DB / 不碰 Milvus）
================================================================
设计思路:
  1. ⭐ 为什么是**独立模块**而不是改 `config.py` 的路径派生：
     数据根（`VRSTAFF_DATA_DIR`）的派生已有承重墙守卫
     （`tests/test_data_root_single_source.py`：根一动整棵树跟着动）。
     把包维度塞进那条派生链，会让"换存储盘"与"换包"两件事**互相干扰** ——
     而它们的粒度不同：盘是机器的，包是垂类的。
     ⇒ 数据根继续只管"机器上的哪块盘"；本模块管"这块盘上哪个包的位置"。

  2. ⭐ **一次部署一个包**（规约决策 42/48）：
     切包要重启。所以"当前包"是一个**启动期常量**，不是请求期参数。
     但本模块的函数都显式接受 `pack_id` ——
     因为**守卫要能造两个包来对比**（"切包不串味"就是这么测的）。

  3. 命名空间的四条：
     · Milvus 集合名  `<pack_id>__<base>`（如 `it_support__documents`）
     · BM25 索引文件  `<root>/packs/<pack_id>/bm25_index.pkl`
     · SQLite 库文件  `<root>/packs/<pack_id>/vrstaff.db`
     · checkpoint 库   `<root>/packs/<pack_id>/checkpoints.db`
     · Neo4j           节点属性 `pack_id` + 查询谓词（不建库，用属性）

  4. ⚠️ 为什么 Neo4j 用**属性**而不是标签：
     标签会让标签集随包数**爆炸**（每个包 × 每个实体类型），
     而 `entity_provenance` 的实体溯源要按标签集遍历 ⇒ 成本线性增长。
     属性 + 谓词复用既有的可见性过滤模式。

  5. ⚠️ **SQLite 的包级文件已随切片 5.5 退役**（业务表 / 向量表 /
     checkpointer 现在**同在 PostgreSQL**，见 `settings.PG_DSN`）。
     ⇒ `sqlite_path()` / `checkpoint_db_path()` 这两个函数**只保留符号**
     （`pack_paths()` 与既有调用方还在引用），返回的路径**不再是任何真实路径**
     —— 包维度的隔离现在靠 **pack_id 列**（向量集合名 / 图谱属性 /
     文档行）与 **thread_id 前缀**（checkpointer）。
     而用户/RBAC/会话这些**跨包共享**的东西仍在同一个 PG 库里
     （机器级），两者的分工见 `app/packs/runtime.py` 的说明。
================================================================
"""

from __future__ import annotations

import re
from pathlib import Path

#: 合法包 id 形态（与 `schema.json` 的 `id.pattern` 逐字一致）
#:
#: ⚠️ 用 `fullmatch` 而不是 `match`：
#:   `re.match(r"^[a-z][a-z0-9_]*$", "it_support\n")` **会匹配成功** ——
#:   `$` 在 MULTILINE 之外只允许结尾换行之前的那个位置。
#:   包 id 会进**文件路径**与**集合名**，多一个换行就是另一种注入。
PACK_ID_PATTERN = re.compile(r"[a-z][a-z0-9_]*")

#: Milvus 集合名的分隔符
#:
#: ⚠️ 为什么用 `__` 而不是 `_`：包 id 本身允许含 `_`
#:   （`it_support`），用单下划线分隔会让 `it_support_documents`
#:   与包 `it` 的 `support_documents` **撞名** —— 那种撞名不会报错，
#:   只会让两个包的数据互相可见。双下划线把分隔位固定住。
COLLECTION_SEP = "__"

#: ⭐ **包自带知识**的集合基名（导入器独占，可整体重建）。
PACK_KNOWLEDGE_COLLECTION_BASE = "documents"

#: ⭐ **用户导入文档**的集合基名（摄取管线独占，不被包导入清空）。
#:
#: ⚠️ 为什么必须与包知识**分开**：
#:   包知识要能被"改一个文件就整体重灌"，用户文档不能被重建冲掉。
#:   混在一个集合里就没有"只清自己的"这个操作 ——
#:   症状是"用户导入的文档莫名其妙消失了"。
USER_DOCUMENTS_COLLECTION_BASE = "user_documents"


def assert_pack_id(pack_id: str) -> str:
    """校验包 id，返回它。

    ⚠️ 为什么要校验：包 id 会进**文件路径**与**集合名**。
      一个含 `..` 或 `/` 的 id 能写到别的目录里去 —— 那就是路径穿越。
      ⇒ 宁可在这里拒绝，也不要等到某个包把数据写到不该写的地方。
    """
    if not isinstance(pack_id, str) or not pack_id or not PACK_ID_PATTERN.fullmatch(pack_id):
        raise ValueError(
            f"非法的包 id: {pack_id!r}（必须完整匹配 {PACK_ID_PATTERN.pattern}）—— "
            "包 id 会进文件路径与集合名，含路径分隔符会造成路径穿越"
        )
    return pack_id


def collection_name(pack_id: str, base: str) -> str:
    """Milvus 集合名：`<pack_id>__<base>`。

    例：`collection_name("it_support", "documents")` → `"it_support__documents"`

    ⭐ 用 `__` 分隔的理由见 COLLECTION_SEP 的注释（避免与包 id 的 `_` 撞名）。
    """
    if not base or "/" in base or "\\" in base:
        raise ValueError(f"非法的集合基名: {base!r}（不得为空或含路径分隔符）")
    return f"{assert_pack_id(pack_id)}{COLLECTION_SEP}{base}"


def pack_dir(data_root: str | Path, pack_id: str) -> Path:
    """包在数据根下的目录：`<root>/packs/<pack_id>`。

    ⚠️ `Path` **没有** `rstrip` 方法 —— 要去尾分隔符得先转成 `str`。
      （写成 `Path(data_root).rstrip(...)` 会抛 `AttributeError`。）
    """
    root = str(data_root).rstrip("/\\")
    return Path(root) / "packs" / assert_pack_id(pack_id)


def bm25_index_path(data_root: str | Path, pack_id: str) -> Path:
    """包的 BM25 索引文件路径。"""
    return pack_dir(data_root, pack_id) / "bm25_index.pkl"


def sqlite_path(data_root: str | Path, pack_id: str) -> Path:
    """包的 SQLite 库文件 —— ⛔ **已随 SQLite 退役（切片 5.5），不再是真实路径**。

    ⚠️ 为什么还留着这个符号: `pack_paths()` 与既有调用方还在引用它
      （删符号 = ImportError ⇒ 迁移面一次性炸开）。
    ⇒ 它现在只是个**占位路径**；真实存储在 PostgreSQL（`settings.PG_DSN`），
      包维度靠 pack_id 列 / 集合名隔离。
    """
    return pack_dir(data_root, pack_id) / "vrstaff.db"


def checkpoint_db_path(data_root: str | Path, pack_id: str) -> Path:
    """包的 LangGraph checkpoint 库 —— ⛔ **已随 SQLite 退役（切片 5.5）**。

    ⚠️ 同上: 只保留符号。checkpointer 现在落在 **PostgreSQL**，
      包隔离靠 thread_id 前缀 `{pack_id}:{conversation_id}`
      （见 `app/agent/kernel/checkpointer.py`）。
    """
    return pack_dir(data_root, pack_id) / "checkpoints.db"


def upload_dir(data_root: str | Path, pack_id: str) -> Path:
    """包的上传目录。"""
    return pack_dir(data_root, pack_id) / "uploads"


def fingerprint_path(data_root: str | Path, pack_id: str) -> Path:
    """包的导入指纹文件（启动期幂等导入用）。"""
    return pack_dir(data_root, pack_id) / "pack_fingerprint.json"


def ensure_pack_dirs(data_root: str | Path, pack_id: str) -> Path:
    """建好包目录（幂等），返回它。"""
    d = pack_dir(data_root, pack_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def pack_paths(data_root: str | Path, pack_id: str) -> dict[str, Path]:
    """一次拿齐包的四类路径（不建目录）。

    ⚠️ 切片 5.5: `sqlite` / `checkpoint` 两条**已随 SQLite 退役**，
      它们返回的只是占位路径（真实存储在 PostgreSQL）⇒ 调用方若还拿它们
      当"真实位置"用, 就是在读一个不存在的文件。
      `dir` / `bm25` / `uploads` / `fingerprint` 仍是真实路径。
    """
    return {
        "dir": pack_dir(data_root, pack_id),
        "bm25": bm25_index_path(data_root, pack_id),
        "sqlite": sqlite_path(data_root, pack_id),
        "checkpoint": checkpoint_db_path(data_root, pack_id),
        "uploads": upload_dir(data_root, pack_id),
        "fingerprint": fingerprint_path(data_root, pack_id),
    }


def pack_predicate(alias: str = "n") -> str:
    """Neo4j 的包过滤谓词（加在 `WHERE` 里）。

    ⚠️ **别名必须与调用点的 Cypher 一致** —— 两边各写一个字符串，
       拼错的后果是"图谱里全是包 A 的节点，但包 B 查不到"，
       而症状看起来像"图谱路没命中"。

    ⭐ 用**参数化**的值（`$pack_id`）而不是把 id 拼进 Cypher ——
       包 id 是配置，但配置也可能是外部来的；拼字符串等于给自己开一个注入面。
       调用方负责传 `{"pack_id": ...}`。
    """
    if not alias or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", alias):
        raise ValueError(f"非法的 Cypher 别名: {alias!r}")
    return f"{alias}.pack_id = $pack_id"
