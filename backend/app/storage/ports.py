"""
================================================================
模块名: app/storage/ports.py
作用: 存储层端口协议 —— 向量存储的**接口形状**与共享语义（过滤编译 / 集合常量）
级别: 切片 5 · 存储层迁移（SQLite/Milvus → PostgreSQL/pgvector）
对应 SPEC: 切片 5 计划 §目标架构 —— "先抽存储端口, 再一次性换后端"
设计思路:
  1. 为什么要有"端口"这一步?
     → 换后端最大的风险不是"写不出新实现", 而是**新旧两套语义悄悄分叉**:
       谁能过滤哪些字段、$in 怎么表达、bool 存 1 还是 True、
       距离是越大越好还是越小越好 —— 这些如果散落在实现里, 换一次就漂一次。
       ⇒ 把它们**一次性写死在这个协议层**, 新实现与测试替身都照它执行。
  2. 为什么过滤编译放在协议层而不是 pg 实现里?
     → 因为过滤语义是**跨后端的业务契约**（权限下推靠它）。
       只放 pg 实现里 ⇒ 单元测试的替身就得自己实现一遍 ⇒ 两边必然漂。
  3. ⭐ 为什么"不支持的操作符"改成**抛错**而不是静默跳过?
     → Milvus 侧 `_to_milvus_filter` 遇到 $gt/$ne 会**静默跳过**该条件:
       过滤看起来生效了, 实际是全放行 —— 这正是本项目吃过亏的
       "看起来在工作, 实际没过滤"那一族静默失效。
       端口层改成 fail-loud: 宁可报错, 也不要"悄悄放行"。
       ⚠️ 迁移期若某个调用点真的传了不支持的操作符, 它会**立刻报错**而不是
         继续放行 —— 这是有意的（见切片 5.2 的回归清单）。
  4. ⭐ 为什么字段名要白名单?
     → 过滤条件里的字段名会进 SQL。拼字符串 = 给自己开注入面
       （本项目的 Neo4j 侧同样只允许参数化值 + 受控别名, 见 packs/storage.py）。
抽象映射:
  VectorStore  ≈  原来 ChromaStore 的公开面（方法名与语义保持一致）
  build_where_clause  ≈  原来 chroma_store._to_milvus_filter 的位置（语义升级）
运行方式:
  from app.storage.ports import build_where_clause
  sql, params = build_where_clause({"doc_id": {"$in": ["a", "b"]}})
================================================================
"""

from __future__ import annotations

from typing import Any, Protocol, TypedDict, runtime_checkable

# ============================================================
# 集合常量（取代 Milvus 的集合名拼接）
# ============================================================
#
# ⭐ 为什么要显式三档:
#   原 Milvus 侧有**两套命名**并存 —— 全局 `faqs` / `documents`,
#   以及包级 `<pack_id>__documents` / `<pack_id>__user_documents`;
#   更糟的是**写侧与读侧口径不一致**（ingestion 写全局 documents,
#   kernel/knowledge 读 <pack>__user_documents）。
#   ⇒ 迁到单表后统一成: **collection 列 + pack_id 列**复合定位,
#     集合名不再参与"隔离", 只表达"这批块属于哪一类语料"。

#: 包自带知识（导入器独占, 可整体重建）
COLLECTION_DOCUMENTS = "documents"
#: 用户导入文档（摄取管线独占, 不被包导入清空）
COLLECTION_USER_DOCUMENTS = "user_documents"
#: FAQ 问答对（seed 写入）
COLLECTION_FAQS = "faqs"

#: 全部合法 collection 取值（写侧校验用）
COLLECTIONS = (COLLECTION_DOCUMENTS, COLLECTION_USER_DOCUMENTS, COLLECTION_FAQS)

#: ⭐ 允许参与**过滤**的字段（= 权限相关维度）。
#: 与 Milvus 侧 `_PERMISSION_META_KEYS` 的口径对齐（当时那份只保证权限字段
#: 一个不漏, 实际摊平的是全部标量）。
PERMISSION_COLUMNS: tuple[str, ...] = (
    "doc_id",
    "doc_name",
    "chunk_index",
    "author_id",
    "team_id",
    "is_public",
    "doc_status",
    "security_level",
)

#: 允许参与过滤的**全部**列（= 权限列 + 包/集合维度）。
#: FAQ 集合历史上还带 question/category/tags/priority —— 它们是语料元数据,
#: 不是权限维度, 迁到 jsonb 兜底列, 不进白名单（要按它们过滤请走 meta）。
FILTERABLE_COLUMNS: tuple[str, ...] = PERMISSION_COLUMNS + ("pack_id", "collection")

#: 比较类操作符 → SQL 运算符。
#: ⭐ 为什么单独一张表而不是 `op[1:].upper()`:
#:   那样会生成 "GTE" / "NE" 这种**非法 SQL**（SQL 里是 >= / <>）。
#:   —— 而且它是"能编译、能拼装、只在执行时才炸"的错 ⇒ 极难定位。
#:   本表是**显式映射**：不认识的键根本进不来（见下面的 else 分支报错）。
_OPERATOR_SQL: dict[str, str] = {
    "$gt": ">",
    "$gte": ">=",
    "$lt": "<",
    "$lte": "<=",
    "$ne": "<>",
}


class VectorRow(TypedDict, total=False):
    """向量检索的一行（**行式**, 取代 Chroma 的双层列表）。

    - id:       块 id（现为 `{doc_id}_chunk_{i}`）
    - document: 正文
    - distance: 距离（余弦距离, **越小越近**）
    - metadata: 该行的元数据（权限列 + 其余 jsonb 字段的合并视图）
    """

    id: str
    document: str
    distance: float
    metadata: dict[str, Any]


@runtime_checkable
class VectorStore(Protocol):
    """向量存储端口（切片 5 的"换后端"就发生在这个接口的实现上）。

    ⚠️ 语义约定（实现必须遵守, 测试替身也必须遵守）:
      · 定位单位是 **(pack_id, collection)** —— 单库多租户靠这两列,
        不再有"集合名拼接"（那套 Milvus 命名正是写读口径不一致的源头）;
      · search 返回**行式** list[VectorRow], 已按相似度**升序**排好;
      · distance 是**距离**（越小越近）, 不是相似度;
      · metadata 里同时含权限列与 jsonb 兜底字段;
      · 写后**立即可读**（PG 事务提交即可见 —— 不再有 Milvus 的 flush 语义）。
    """

    def health_check(self) -> bool:
        """连通性探测（供 /api/health）。"""
        ...

    def ensure_schema(self) -> None:
        """确保表/索引存在（幂等）。"""
        ...

    def add_documents(
        self,
        pack_id: str,
        collection: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict] | None = None,
    ) -> int:
        """写入块, 返回写入条数。"""
        ...

    def search(
        self,
        pack_id: str,
        collection: str,
        query: str,
        n_results: int = 5,
        where: dict | None = None,
    ) -> list[VectorRow]:
        """语义检索（向量 + 过滤下推）。"""
        ...

    def get_by_ids(self, pack_id: str, collection: str, ids: list[str]) -> list[VectorRow]:
        """按 id 精确取（保持传入顺序）。"""
        ...

    def get_all(self, pack_id: str, collection: str) -> list[VectorRow]:
        """取全集（seed 回读校验用）。"""
        ...

    def delete_by_where(self, pack_id: str, collection: str, where: dict) -> int:
        """按条件删除, 返回删除条数。"""
        ...


def build_where_clause(where: dict | None) -> tuple[str, list[Any]]:
    """Chroma 风格 where → (SQL 片段, 参数列表)。

    ⚠️ 参数占位符是 psycopg3 的 **%s**（不是 sqlite 的 ?）。
    ⚠️ 语义与 Milvus 侧的差异（**故意的**）:
      · $in 列表 → `col = ANY(%s)`, 参数是**列表**（不是拼进字符串）;
      · bool 存/取都用**原生 boolean**（不再是 0/1 —— 那一层转换正是
        "解析得过但永不匹配"的温床）;
      · 额外支持 $gt/$gte/$lt/$lte/$ne（Milvus 侧会静默跳过）;
      · **未知操作符抛错**（不静默放行）。

    返回的 SQL 片段形如 `"(doc_id = ANY(%s) AND is_public = %s)"`。
    """
    if not where:
        return "", []

    clauses: list[str] = []
    params: list[Any] = []

    for key, cond in where.items():
        if key not in FILTERABLE_COLUMNS:
            raise ValueError(
                f"不允许按 {key!r} 过滤 —— 可过滤列白名单: {sorted(FILTERABLE_COLUMNS)}。"
                "其余元数据请放进 meta(jsonb) 并用显式表达式索引。"
            )
        if isinstance(cond, dict):
            for op, value in cond.items():
                if op == "$in":
                    if not isinstance(value, (list, tuple, set)):
                        raise ValueError(f"$in 需要列表, 收到 {type(value).__name__}")
                    clauses.append(f"{key} = ANY(%s)")
                    params.append(list(value))
                elif op in _OPERATOR_SQL:
                    clauses.append(f"{key} {_OPERATOR_SQL[op]} %s")
                    params.append(value)
                else:
                    raise ValueError(
                        f"不支持的过滤操作符 {op!r} —— "
                        "静默跳过过滤条件 = 看起来在过滤、实际全放行。"
                    )
            continue
        clauses.append(f"{key} = %s")
        params.append(cond)

    if not clauses:
        return "", []
    return "(" + " AND ".join(clauses) + ")", params
