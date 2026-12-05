"""
================================================================
模块名: chroma_store.py
作用: 向量存储封装 — Milvus 后端 + ChromaDB 兼容 API (dev 分支)
级别: L0 工业基线

设计思路:
  1. 为什么保留 "chroma_store" 文件名与 Chroma 风格 API？
     → 上游调用方 (graph_rag/entity_linker/ingest) 面向 Chroma 形状
       ({"ids": [[...]], "documents": [[...]], ...}) 编码, 后端切换
       Milvus 时上游零改动 — 端口适配器模式
  2. 元数据持久化 (P0-09): metadata 序列化为 JSON 字符串存 Milvus
     动态字段 (enable_dynamic_field=True), schema 无需为每个权限字段建列
  3. SSRF/权限: where 过滤经 _to_milvus_filter 转 Milvus expr,
     permitted_doc_ids 以 $in 列表下推 (检索层权限纵深防御)
  4. 降级: 连接/查询失败向上抛, 由 graph_rag 的五路降级逻辑兜底
     (部分可用优于整体不可用)

ChromaDB where → Milvus expr 对照:
  {"name": "alice"}                    → name == "alice"
  {"age": 30}                          → age == 30
  {"id": {"$in": ["a", "b"]}}          → id in ["a", "b"]
  {"a": "x", "b": "y"}                 → a == "x" and b == "y"
  {"x": {"$gt": 5}} (不支持的操作)      → None (调用方跳过过滤)
================================================================
"""

import json
import logging

import pymilvus

from app.config import settings
from app.utils import embedding_client
from app.utils.watchdog import call_with_budget

logger = logging.getLogger(__name__)

# bge-m3 输出维度
_EMBED_DIM = 1024

# collection 检索时的向量索引参数
_SEARCH_PARAMS = {"metric_type": "COSINE", "params": {"nprobe": 16}}

#: ⭐⭐ `search()` 必须**显式**请求的列 (2026-10-20 修复, 浏览器级回归实测)。
#:
#: 为什么这条至关重要: Milvus 的 `search` 在 `output_fields` 为空时**只返回主键**,
#: entity 里没有正文列。于是:
#:     h.entity.get("document") → None
#:       → 整条向量路的 content 全空
#:       → rrf_fuse 把 content 为空的条目**全部丢弃** (key 为空则 continue)
#:       → 融合结果为空
#:       → 检索判定"没查到相关文档", 走兜底答案 + 转人工
#:
#: ⚠️ 这条链上**每一层自检都是绿的**: 向量路返回了 20 个 id, 降级汇总里
#: 还把 vector 列为"存活"(它只看列表非空, 不看 content), BM25 路正常,
#: 连 LLM 都没被调用(判定为高风险直接兜底)。用户看到的只有一句
#: "知识库中没有找到相关系统文档" —— 一个**看起来正常**的错误答案。
#:
#: ⚠️ pymilvus 3.0.2 的 `Collection.search` 把 `output_fields=None`
#:   **原样**传给服务端 (`conn.search(output_fields=output_fields)`),
#:   不做默认值填充 —— 不会有"默认返回全部列"的兜底。
#:
#: 列名必须与 `_expected_field_names()` / 建表 schema 同源 (get_all 已用同一套)。
_SEARCH_OUTPUT_FIELDS = ("document", "meta_str")

# 建索引参数 (HNSW: 召回/构建速度均衡, COSINE 与 _SEARCH_PARAMS 一致)
_INDEX_PARAMS = {
    "index_type": "HNSW",
    "metric_type": "COSINE",
    "params": {"M": 16, "efConstruction": 128},
}


#: metadata 摊平成动态列时**必须保留**的字段(权限相关)。
#:
#: ⚠️ 但这**不是**完整名单 —— 见 `_flatten_row_metadata`: 实际摊平的是
#:   **全部标量字段**, 这张表只保证权限维度一个都不漏。
#:   曾经只摊平这张表, 结果 seed 的 faqs 集合(question/category/tags/
#:   priority)一个都没进去, 而那些字段同样要能被 where 用到。
_PERMISSION_META_KEYS = (
    "doc_id",
    "doc_name",
    "team_id",
    "author_id",
    "security_level",
    "doc_status",
    "is_public",
)


def _flatten_row_metadata(meta: dict) -> dict:
    """一行 metadata → 摊平后的行(可直接当 Milvus 动态列写入)。

    ⚠️ 两个必须做的规整, 否则整批 insert 会被 Milvus 拒:
      · **只留标量**: 动态字段的值必须是 VarChar/Int/Bool/Float,
        嵌套 dict/list 存不进去(`read_deny_user: []` 这类只留在
        meta_str 里 —— 它本来也不适合 where 过滤, 要 IN 语义);
      · **bool → 0/1**: Milvus 对 Python bool 支持不稳, 且过滤侧
        `_to_milvus_filter` 也按 0/1 生成表达式, 两侧必须一致
        (写 `field == True` 能解析但**永不匹配**)。
    """
    flat: dict = {}
    for key, value in meta.items():
        if isinstance(value, bool):
            flat[key] = int(value)
        elif isinstance(value, (str, int, float)):
            flat[key] = value
        # dict / list / None → 不摊平(留在 meta_str 里)
    return flat


def _to_milvus_filter(where: dict | None) -> str | None:
    """
    ChromaDB where 字典 → Milvus 布尔表达式.

    - None / {} → None (不过滤)
    - 值为标量 → 等值比较; 字符串带双引号
    - 值为 {"$in": [...]} → in 列表 (字符串带引号, 数字原样)
    - 其他操作符 ($gt/$lt 等) 尚不支持 → 该条件跳过;
      若所有条件均被跳过 → 返回 None

    ⚠️ bool 必须转成 **0/1** 而不是 Python 的 True/False:
      写入侧 _flatten_metadata_columns 把 bool 转 int(Milvus 动态字段对
      Python bool 支持不稳), 而 Milvus 存下来就是 1/0。这里若写
      `field == True`, 表达式解析得过但**永远不匹配** —— 又是一个
      "看起来在过滤、实际全放行"的静默失效。两侧必须一致。
    """
    if not where:
        return None

    def _fmt(v) -> str:
        if isinstance(v, str):
            return json.dumps(v, ensure_ascii=False)
        if isinstance(v, bool):
            return "1" if v else "0"
        return repr(v)

    clauses = []
    for key, cond in where.items():
        if isinstance(cond, dict):
            if "$in" in cond:
                vals = cond["$in"]
                clauses.append(f'{key} in [{", ".join(_fmt(v) for v in vals)}]')
            # 其余操作符 ($gt/$gte/$lt/$lte/$ne) 不支持 → 跳过该条件
            continue
        clauses.append(f"{key} == {_fmt(cond)}")

    if not clauses:
        return None
    return " and ".join(clauses)


class ChromaStore:
    """
    向量存储封装 (Milvus 后端)

    提供 Collection 管理、文档添加、语义检索等基础操作。
    连接懒建立: 首次操作时 connect, 避免模块导入期触碰网络。
    """

    def __init__(self):
        self._collection_cache: dict = {}
        self._connections: dict = {}
        self._utility = pymilvus.utility

    # ---------- 连接 ----------

    def _ensure_connection(self) -> str:
        conns = getattr(self, "_connections", None)
        if conns is None:
            self._connections = {}
            conns = self._connections
        alias = "default"
        if alias not in conns:
            pymilvus.connections.connect(
                alias=alias,
                host=settings.MILVUS_HOST,
                port=str(settings.MILVUS_PORT),
            )
            conns[alias] = True
        return alias

    def health_check(self) -> bool:
        """Milvus 连通性探测 (用于 /api/health 与启动等待)"""
        try:
            self._ensure_connection()
            version = pymilvus.utility.get_server_version()
            return isinstance(version, str) and len(version) > 0
        except Exception:
            return False

    # ---------- Collection 管理 ----------

    def _expected_field_names(self) -> list[str]:
        """当前代码期望的 schema 字段 (与 _get_or_create_collection 保持一致)"""
        return ["id", "document", "embedding", "meta_str"]

    def _schema_matches(self, collection) -> bool:
        """
        检查已存在的 collection schema 是否与代码期望的一致。

        ⚠️ 为什么必须查: `has_collection()` 为真时直接 `Collection(name)` 复用了
        **历史遗留的 schema**。P0-09 往 schema 里加了 `meta_str` (权限过滤随行),
        但老 collection 还是 3 字段的, 于是 insert 传 4 列直接被 Milvus 拒:
            DataNotMatchException: expect 3 list, got 4
        而且这个错只在**导入时**才爆, 表现成 "数据导入失败, 不影响主链路" ——
        检索静默降级, 很难第一时间联想到是 schema 版本问题。
        """
        try:
            existing = [
                f.name for f in collection.schema.fields if f.name in set(
                    self._expected_field_names()
                )
            ]
            return set(existing) == set(self._expected_field_names())
        except Exception:
            # 拿不到 schema 信息就保守当作不匹配? 不 —— 探测失败不该删数据。
            # 返回 True 让它照常复用, 真正的字段不匹配会在 insert 时明确报错。
            return True

    def _get_or_create_collection(self, name: str):
        if name in self._collection_cache:
            # ⚠️ 缓存命中也必须确认已 load: Milvus 服务重启 / 被别的进程
            # unload 后, 集合句柄还在但内存里没有数据, search 直接报
            # "collection not loaded"。只在创建时 load 一次是不够的。
            self._ensure_index(name, self._collection_cache[name])
            return self._collection_cache[name]

        # 函数内 import: 让 patch("pymilvus.Collection") 在测试中生效
        from pymilvus import Collection, CollectionSchema, DataType, FieldSchema

        self._ensure_connection()
        if not self._utility.has_collection(name):
            fields = [
                FieldSchema(name="id", dtype=DataType.VARCHAR, is_primary=True, max_length=128),
                FieldSchema(name="document", dtype=DataType.VARCHAR, max_length=65535),
                FieldSchema(name="embedding", dtype=DataType.FLOAT_VECTOR, dim=_EMBED_DIM),
                # P0-09: metadata JSON 序列化存动态字段, 权限过滤随行
                FieldSchema(name="meta_str", dtype=DataType.VARCHAR, max_length=65535),
            ]
            schema = CollectionSchema(fields, description=name, enable_dynamic_field=True)
            collection = Collection(name, schema=schema)
        else:
            collection = Collection(name)
            if not self._schema_matches(collection):
                # ⚠️⚠️ **不删重建**。schema 落后时直接报错, 由管理员显式执行
                #   `./start.sh seed` (或 clear_collection) 处理。
                #
                #   为什么: 这段代码在**读路径**上 —— 第一次 search() 就会走到。
                #   drop_collection 对 faqs 尚可(可从 seed 重建), 对 documents
                #   则是删光所有用户上传的向量。而 SQLite documents 表和
                #   Neo4j Document 节点并不会跟着删 → 界面继续列出这些文档,
                #   但它们永远检索不到。这就是"优雅降级"变成"优雅地弄坏":
                #   一个**读操作**静默销毁了用户的知识库, 且没有任何报错。
                #
                #   正确做法是让不匹配变成一个显眼的、可操作的错误。
                raise RuntimeError(
                    f"Milvus 集合 {name} 的 schema 与代码不一致 "
                    f"(期望 {self._expected_field_names()})。\n"
                    f"这是**数据版本问题, 不能自动修复** —— 自动 drop 会删掉已导入的向量。\n"
                    f"处理方式: 备份后执行 `./start.sh seed` 重建该集合, "
                    f"或调用 clear_collection('{name}') 后重新导入。"
                )

        self._collection_cache[name] = collection
        self._ensure_index(name, collection)
        return collection

    def _ensure_index(self, name: str, collection) -> None:
        """
        确保集合建了向量索引并已 load 到内存。

        ⚠️ **建了集合 ≠ 能检索** —— 这是 Milvus 最容易踩的坑, 而且它**不报错**:
          · `Collection(name)` 只是拿到句柄, 不建索引;
          · `insert()` 不需要索引, 所以 **seed 会显示成功**;
          · 但 `search()` 之前必须 `load()`, 而 load 依赖索引存在 → 报
            "collection not loaded"。
        结果是: 数据明明写进去了, 检索却永远返回空, 而且整条链路看起来
        正常 (只有一句 "collection not loaded")。本机 6 个集合全是这状态。

        因此索引的创建与 load 必须在**集合创建/复用的同一处**保证, 不能指望
        调用方记得 —— 漏一处就是"能写不能读"的静默故障。
        """
        from pymilvus import utility

        alias = "default"  # 与 _ensure_connection 保持一致
        try:
            # ⚠️ pymilvus 3.0.x 没有 utility.has_index, 只有 list_indexes
            # (查过: dir(utility) 里只有 index_building_progress /
            #  list_indexes / wait_for_index_building_complete)
            if not utility.list_indexes(collection_name=name, using=alias):
                logger.info("[milvus] 集合 %s 无索引, 正在创建 (HNSW/%s维)", name, _EMBED_DIM)
                collection.create_index(field_name="embedding", index_params=_INDEX_PARAMS)
                # 建索引是异步的, 不等完成直接 load 会拿到半成品索引
                utility.wait_for_index_building_complete(
                    collection_name=name, using=alias, timeout=120)
        except Exception as e:
            # 建索引失败不阻断写入 (数据仍可落库), 但必须报出来:
            # 否则就是"seed 成功、检索恒空"且无人知晓
            logger.error("[milvus] 集合 %s 建索引失败, 检索将不可用: %s: %s",
                         name, type(e).__name__, e)
            return

        try:
            collection.load()
        except Exception as e:
            logger.error("[milvus] 集合 %s 加载失败, 检索将返回空: %s: %s",
                         name, type(e).__name__, e)

    def get_or_create_collection(self, name: str):
        """兼容旧调用方: 返回 Milvus collection (经缓存)"""
        return self._get_or_create_collection(name)

    def clear_collection(self, name: str):
        """删除并重建 Collection（用于重新导入数据）"""
        try:
            self._ensure_connection()
            if self._utility.has_collection(name):
                self._utility.drop_collection(name)
        except Exception:
            pass
        self._collection_cache.pop(name, None)

    # ---------- 数据操作 ----------

    def add_documents(
        self,
        collection_name: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict] | None = None,
    ):
        """
        向 Collection 添加文档.

        embeddings 由本地 bge-m3 计算。
        - metadatas=None → 仅核心列 (向后兼容)
        - metadatas 长度与 ids 不匹配 → 降级仅写核心字段 (不抛错)

        ⭐⭐⭐ metadata 同时写两份 (2026-10-10 修复):
          1. **独立动态列**(doc_id / team_id / author_id / security_level /
             doc_status / is_public ...) —— 这些是**可过滤**的, 供
             delete_by_where 与检索层权限下推使用;
          2. `meta_str`(整个 dict 的 JSON 串) —— 保留, 向后兼容既有读取方。

          之前只写 (2), 而 Milvus 的 JSON 路径函数(with_json / json_extract)
          **只对 JSON 类型字段有效**, 对 VARCHAR 全部报 cannot parse expression
          (实测)。于是 `doc_id == "..."` 这种条件恒不命中(0 行), 而数据确实
          在(对照 id 过滤 3 行) —— 删除留孤儿块 + 权限下推失效, 且不报错。

          ⚠️ 不能用 `meta_str like "%doc_id%"` 糊: 子串匹配会误命中
          parent_doc_id、正文里恰好出现的同名字符串。**一个会误命中的过滤器
          比没有过滤器更危险**, 因为它看起来在工作。
          动态列方案已实测 4/4 通过(probe_dynamic_fields.py):
          等值过滤 / $in 列表 / 不误命中 / 字段可读回。
        """
        collection = self._get_or_create_collection(collection_name)
        embeddings = embedding_client.embed_texts(documents)

        use_meta = (
            metadatas is not None
            and len(metadatas) == len(ids)
        )
        if use_meta:
            # use_meta 已含 metadatas 非 None 判定 —— assert 收拢 mypy 的联合面
            assert metadatas is not None, "use_meta 成立时 metadatas 必非 None"
            meta_strs = [json.dumps(m, ensure_ascii=False) for m in metadatas]
            # ⭐ 改用**行式** insert (ORM API), 而不是列式。
            #   实测: 列式 `collection.insert([ids, docs, embs, strs, {col: [...]})`
            #   会被拒 —— DataNotMatchException: "expect 4 list, got 5"。
            #   ORM 的 Collection.insert 接受 list[dict], 每行一个 dict,
            #   未声明的键借 enable_dynamic_field 变成真实可过滤列。
            #   (那个 {列名: [值]} 的 dict 形态是 MilvusClient.insert 的 API,
            #   两套 ORM/Client 混用会让这种"换个 API 就静默报错"的问题
            #   排查成本极高 —— 见 docs/e2e-testing.md 的"混用两种 API"提醒。)
            rows = []
            for i, meta in enumerate(metadatas):
                row = {
                    "id": ids[i],
                    "document": documents[i],
                    "embedding": embeddings[i],
                    "meta_str": meta_strs[i],
                }
                # 摊平成**全部标量**字段 → 成为可过滤的真实列。
                # ⚠️ 用通用摊平而非固定白名单: 白名单只覆盖 documents 的权限
                #   字段, 而 faqs 的 question/category/tags/priority 同样要可过滤
                #   —— 写死名单会让"看起来修好了"却漏掉一整个集合。
                row.update(_flatten_row_metadata(meta))
                rows.append(row)
            collection.insert(rows)
        else:
            collection.insert([ids, documents, embeddings])

        # ⭐⭐⭐ 必须 flush, 否则**写进去了但查不到** (2026-10-10 实测定位)
        #   Milvus 的 insert 是**异步持久化**: 数据先进 WAL/sealgment, 推进
        #   可见性要靠 flush。实测(backend/scripts/dev/probe_milvus_flush.py):
        #     同一个 insert, 补 flush 的集合 row_count=1, 不补的恒为 0。
        #   而 insert 本身**不抛错** —— 于是摄取一路 status=ok、chunk_count>0,
        #   看起来完全成功, 但检索永远召不回(表现为"上传了却搜不到")。
        #   这是最贵的一类静默失败: 每一层自检都绿, 断的只有跨进程可见性。
        #   flush 只保证可见性, 不等于 load/建索引(那是 _ensure_index 的事)。
        try:
            collection.flush()
        except Exception as e:  # noqa: BLE001
            # 降级必须可观测(约定 #14): flush 失败意味着"写入了但可能查不到",
            #   属于故障而非正常。静默吞掉 = 回到上面那个静默失败。
            logger.error(
                "[milvus] flush 失败 collection=%s: %s: %s —— 数据可能写入但检索不到",
                collection_name, type(e).__name__, e,
            )
            raise

    def search(
        self,
        collection_name: str,
        query: str,
        n_results: int = 5,
        where: dict | None = None,
    ) -> dict:
        """
        语义检索 (向量 + Milvus expr 过滤).

        返回 Chroma 形状 (双层列表):
            {"ids": [[...]], "documents": [[...]], "distances": [[...]], "metadatas": [[...]]}
        """
        collection = self._get_or_create_collection(collection_name)
        query_embedding = embedding_client.embed_single(query)

        expr = _to_milvus_filter(where)
        # ⚠️⭐ output_fields **必须显式指定** (2026-10-20 修复)。
        #   不传 = 只回主键 = 整条向量路的 content 全空 = 检索恒空,
        #   而降级汇总还会把 vector 报成"存活"。详见 _SEARCH_OUTPUT_FIELDS。
        #
        # ⚠️ 这里用 call_with_budget 而不是直接调: pymilvus 的 gRPC search
        #   **没有默认 deadline**, Milvus "连得上但不返回"时它会永远阻塞,
        #   于是五路召回的线程池 shutdown(wait=True) 跟着一起等 →
        #   整个检索请求挂死, 而所有 except 降级分支都成了死代码。
        #   预算到期即放弃等待, 由调用方按既有契约降级(向量路标记 failed)。
        search_result = call_with_budget(
            lambda: collection.search(
                data=[query_embedding],
                anns_field="embedding",
                param=_SEARCH_PARAMS,
                limit=n_results,
                expr=expr,
                output_fields=list(_SEARCH_OUTPUT_FIELDS),
            ),
            settings.MILVUS_QUERY_BUDGET,
            "Milvus 向量检索",
            default=None,
        )
        if search_result is None:
            # 超时/失败的具体原因已由 watchdog 记进日志(含异常类型与消息),
            # 这里只把"向量路不可用"这个事实交给上层降级登记。
            raise RuntimeError(
                f"Milvus 向量检索失败或超过 {settings.MILVUS_QUERY_BUDGET}s 预算"
            )

        hits = search_result[0] if search_result else []
        out_ids, out_docs, out_dists, out_metas = [], [], [], []
        for h in hits:
            out_ids.append(str(h.id))
            meta_raw = h.entity.get("meta_str") if h.entity else None
            try:
                out_metas.append(json.loads(meta_raw) if meta_raw else {})
            except (ValueError, TypeError):
                out_metas.append({})
            # ⚠️ `(… or "")`: 键存在但值为 None 时 get 的默认值**不生效**,
            #   None 会一路流到 rrf_fuse 变成"key 为空 → 丢弃"。
            #   正文缺失在这里就归一成空串, 由上层按"召回到但正文全空"报故障,
            #   而不是静默变成 0 条结果。
            out_docs.append((h.entity.get("document") if h.entity else "") or "")
            out_dists.append(float(h.distance))

        return {
            "ids": [out_ids],
            "documents": [out_docs],
            "distances": [out_dists],
            "metadatas": [out_metas],
        }

    def get_all(self, collection_name: str) -> list[dict]:
        """
        获取 Collection 全部文档（BM25 重建用）

        返回:
            [{"id", "text", "metadata"}, ...]

        ⚠️ 查询失败**抛出**, 不再返回 [] (2026-12-05 评审修复, P1):
          此前写的是「查询失败返回空 (部分可用优于整体不可用)」—— 但那让
          「查询失败」与「集合本来就是空的」在调用方眼里一模一样。BM25 重建因此
          把「faqs 读失败」当成「faqs 是空的」, 拿残缺数据覆盖了完整索引:
          116 条 FAQ 从关键词检索里消失, 且只有一行 warning。
          故障就是故障, 让调用方 (它知道该怎么降级) 看见它。

        ⚠️ 正文字段的 Milvus 列名是 **`document`**, 不是 `text`。
           曾经写错成 `output_fields=["text", ...]` + `r.get("text")`:
           Milvus 会拒绝查询不存在的列 → 走 except 返回 []; 即便放行,
           r 里也没有 `text` 键 → 拿到 ""。两种情况下调用方看到的都是
           "0 条文档", 于是 `_rebuild_bm25` 把 entries 攒成空列表。
           叠加下游的"空则不覆盖"守卫后, 表现为 **BM25 索引永远不再更新**,
           而日志只有一句"读回 0 条" —— 与真正的"向量库被清空"无法区分。
           (现在这类失败会抛出, 重建整体中止并保留旧索引。)
           字段名必须与 `_expected_field_names()` / 建表 schema 保持同一真相源。
        """
        collection = self._get_or_create_collection(collection_name)
        rows = collection.query(
            expr='id != ""', output_fields=["document", "meta_str"]
        )
        docs = []
        for r in rows:
            meta_raw = r.get("meta_str")
            try:
                meta = json.loads(meta_raw) if meta_raw else {}
            except (ValueError, TypeError):
                meta = {}
            docs.append({
                "id": r.get("id"),
                "text": r.get("document", "") or "",
                "metadata": meta,
            })
        return docs

    def get_by_ids(self, collection_name: str, ids: list[str]) -> list[dict]:
        """
        按 id 精确取回若干条（`document_read` 读深用）。

        返回:
            [{"id", "text", "metadata"}, ...] —— 顺序**按传入的 ids**，
            取不到��� id 不会出现在结果里（调用方自己按 id 对齐）。

        ⚠️ 为什么用 Milvus 的 `id in [...]` 而不是全量 `get_all` 再过滤：
           全量拉取在语料变大时是 O(全库) 的网络与内存开销，
           而读深只需要**一个文档的若干块**。

        ⚠️ 失败**抛出**（与 `get_all` 同款纪律）：查询失败与"没有这些 id"
           在调用方眼里必须可区分 —— 否则读深会静默返回"文档不存在"。
        """
        if not ids:
            return []
        collection = self._get_or_create_collection(collection_name)
        quoted = ", ".join(json.dumps(str(i), ensure_ascii=False) for i in ids)
        rows = collection.query(
            expr=f"id in [{quoted}]", output_fields=["document", "meta_str"]
        )
        by_id: dict[str, dict] = {}
        for r in rows:
            meta_raw = r.get("meta_str")
            try:
                meta = json.loads(meta_raw) if meta_raw else {}
            except (ValueError, TypeError):
                meta = {}
            by_id[str(r.get("id"))] = {
                "id": str(r.get("id")),
                "text": r.get("document", "") or "",
                "metadata": meta,
            }
        # 顺序按调用方给的 ids
        return [by_id[i] for i in ids if i in by_id]

    def delete_by_where(self, collection_name: str, where: dict) -> int:
        """
        按元数据条件删除（删除某文档的全部分块用）

        返回:
            删除的文档数（尽力获取，失败返回 0）

        ⚠️ delete 之后**必须 flush**, 与 insert 同理 (2026-10-10 实测):
          Milvus 的 delete 也是异步的, 不 flush 则删除**不推进可见性** ——
          实测 delete_by_where 返回"删了 2 块", 补 flush 后 row_count 却没降。
          后果比写入不可见更敏感: 删文档是权限撤销的一部分, 删除不可见 =
          **已撤销的权限还能继续检索到数据**(安全问题, 不是体验问题)。
        """
        collection = self._get_or_create_collection(collection_name)
        expr = _to_milvus_filter(where)
        if not expr:
            return 0
        try:
            existing = collection.query(expr=expr, output_fields=["id"])
            count = len(existing)
        except Exception:
            count = 0
        collection.delete(expr=expr)
        try:
            collection.flush()
        except Exception as e:  # noqa: BLE001
            # 静默吞掉 = "删了但还能搜到", 而 ingest.py 那边会照常报删除成功
            logger.error(
                "[milvus] 删除后 flush 失败 collection=%s: %s: %s "
                "—— 删除可能未生效(数据仍可被检索到)",
                collection_name, type(e).__name__, e,
            )
            raise
        return count


# 全局单例
_store: ChromaStore | None = None


def get_chroma_store() -> ChromaStore:
    """获取向量存储全局单例"""
    global _store
    if _store is None:
        _store = ChromaStore()
    return _store


def warmup_collections() -> list[str]:
    """
    启动期预热常用集合 (faqs/documents): 触发建索引等待 + load

    为什么存在: Milvus 的 index 等待 (最坏 120s) 与 collection load 都发生在
    首次 search() 内 —— 重启后的第一个用户请求要替所有人垫付这笔成本。
    在启动后台线程调用本函数可把它移出请求路径。

    约定 #14: 预热是增强, 单集合失败只告警跳过, **永不抛** —— Milvus 未就绪
    不能阻塞启动, 也不能让预热线程崩掉。

    返回: 成功预热的集合名列表
    """
    warmed: list[str] = []
    try:
        store = get_chroma_store()
    except Exception as e:
        # 连接都没建起来的场景 (Milvus 未启动): 汇总一条即可, 不逐集合重试
        logging.getLogger(__name__).warning(
            "[chroma_store] 集合预热跳过 (存储不可达): %s: %s", type(e).__name__, e)
        return warmed

    for name in ("faqs", "documents"):
        try:
            store.get_or_create_collection(name)
            warmed.append(name)
        except Exception as e:
            logging.getLogger(__name__).warning(
                "[chroma_store] 集合 %s 预热失败 (首查时将重试): %s: %s",
                name, type(e).__name__, e)
    return warmed
