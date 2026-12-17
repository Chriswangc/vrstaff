"""
================================================================
test_chunk_contract.py — 分块策略的五条契约（§4.3）
================================================================
为什么契约要有独立测试文件（而不是塞进 test_chunker.py）
----------------------------------------------------------------
test_chunker.py 锚定的是**默认策略的行为**（边界优先级/overlap/0.7 下界）。
本文件锚定的是**任何策略都必须满足的规则** —— 换策略、加策略时不必重写，
但这两层混在一起时，"实现细节变了"和"契约破了"会同时变红，无法区分。

§4.3 五条契约，违反任意一条都是**静默损坏**（不报错，只是检索变差）:
  1. id 由 ingest.py 构造，策略不碰
  2. 返回 list[str] 语义（下游 extractor 只吃字符串）
  3. len(chunks) == len(ids) == len(metadatas)
  4. 不得给所有块加统一前缀（RRF 去重 key = content[:100]）
  5. 粒度变化必须同步 MAX_EXTRACT_CHUNKS（块变细会静默缩小实体抽取范围）

背景（切片 5 后的新契约）
----------------------------------------------------------------
契约 3 落地的写入侧是 pgvector 的 `add_documents`（切片 5 从旧向量库封装
迁过来）: 长度不齐时**抛 ValueError**，而 ingest 的 try/except 会把它吞成
status="error" ⇒ 整份文档白导 ⇒ 等长这条必须在写入侧就钉住。
⭐ 切片 5.5（旧向量库退役）: 旧的「静默丢 metadata」那条反向锚点随旧实现
一起删除 —— 但契约 3 的保护**不能**跟着消失，
⇒ 性质用例迁到新实现（`test_vector_store_rejects_length_mismatch_...`）。
================================================================
"""

import pytest
from app.knowledge.chunking import get_strategy, validate_strategy
from app.knowledge.chunking.base import Chunk
from app.knowledge.chunking.registry import _load_strategy, available_strategies

LONG_TEXT = "配置项说明。第二段讲排障流程，需要先看日志。\n\n" + "补充说明。" * 300


# ============================================================
# 契约 1: id 由 ingest 构造，策略不碰
# ============================================================

def test_strategy_does_not_own_chunk_ids():
    """Chunk 里**不得**出现 id / doc_id / metadata 字段

    分块 id 格式 "{doc_id}_chunk_{i}" 被四处依赖：权限校验(graph_rag rsplit
    取 owner)、引用溯源、delete_by_where、chunk_index 对齐。策略一旦能改 id,
    这四处会**静默失效** —— 删除不干净、权限校验按错的 owner 判定。
    """
    for chunk in get_strategy().split(LONG_TEXT):
        assert not hasattr(chunk, "id"), "Chunk 不得携带 id（id 的所有权在 ingest）"
        assert not hasattr(chunk, "doc_id"), "Chunk 不得携带 doc_id"
        assert not hasattr(chunk, "metadata"), "Chunk 不得携带 metadata"
        assert set(vars(chunk)) == {"text", "index"}


def test_ingest_builds_ids_from_chunk_count():
    """ingest 用 `f"{doc_id}_chunk_{i}"` 自行构造，与策略输出解耦"""
    from app.knowledge.ingestion import ingest

    src = __import__("inspect").getsource(ingest.run_ingest)
    assert 'f"{doc_id}_chunk_{i}"' in src, (
        "id 构造必须留在 run_ingest 内; 若被挪进策略, 权限校验与删除会静默失效"
    )


# ============================================================
# 契约 2: 返回 list[str] 语义
# ============================================================

def test_ingest_converts_chunks_to_plain_strings_before_extraction():
    """ingest 必须做 `[c.text for c in chunks]` 再喂 extractor

    extractor 只吃字符串: 传对象会在 f-string 抛 TypeError, 被外层
    except 吞成「零实体但 status=ok」—— 导入"成功"但图谱是空的。
    """
    from app.knowledge.ingestion import ingest

    src = __import__("inspect").getsource(ingest.run_ingest)
    assert "c.text for c in" in src, "ingest 未把 Chunk 转成 str 就传给 extractor"


# ============================================================
# 契约 3: 三列表等长
# ============================================================

def test_vector_store_rejects_length_mismatch_instead_of_silently_dropping():
    """⚠️ 反向锚点: 长度不齐时向量库必须**报错**（而不是静默只写核心字段）

    这条不是测分块策略, 而是记录"契约 3 为什么重要"——
    旧实现（Chroma/Milvus 时代）在长度不等时直接不写 metadata,
    不抛错、不告警。后果: 刚补上的 6 个权限字段(S1)全部消失,
    而导入日志显示一切正常。

    ⭐ 切片 5 迁到 pgvector 后, 破坏方式变了但契约的重要性没变:
    新实现对长度不齐是 **fail-loud（抛 ValueError）**,
    而 ingest 的 try/except 会把它吞成 status="error" ⇒ 整份文档白导。
    ⇒ 这条锚的是"长度不齐绝不能悄悄过去"。

    ⭐ 切片 5.5（旧向量库退役）: 这条**取代**了旧的
    「旧实现静默丢 metadata」那条反向锚点 —— 旧实现已删除,
    但契约 3 的保护不能跟着消失 ⇒ 性质用例迁到新实现上。
    """
    import pytest
    from app.knowledge.retrieval.vector_store import PgVectorStore
    from app.storage.ports import COLLECTION_USER_DOCUMENTS

    store = PgVectorStore()
    # ⚠️ 长度校验发生在**任何**嵌入/落库之前 ⇒ 这条用例不碰 DB、不碰模型
    with pytest.raises(ValueError, match="长度不一致"):
        store.add_documents(
            pack_id="it_support",
            collection=COLLECTION_USER_DOCUMENTS,
            ids=["a_chunk_0", "a_chunk_1"],
            documents=["t1", "t2"],
            metadatas=[{"doc_id": "a"}],   # 故意少一个
        )


def test_ingest_keeps_ids_documents_metadatas_aligned():
    """ingest 产出的三个列表必须等长（契约 3 在写入侧的落地）"""
    from unittest.mock import MagicMock, patch

    from app.knowledge.chunking.base import Chunk
    from app.knowledge.ingestion import ingest

    store = MagicMock()
    strategy = MagicMock()
    strategy.name = "fake"
    strategy.split.return_value = [
        Chunk(text=t, index=i) for i, t in enumerate(["a", "b", "c"])
    ]
    driver = MagicMock()
    driver.session.return_value.__enter__.return_value = MagicMock()

    with (
        patch.object(ingest, "parse_document", return_value="原文"),
        patch.object(ingest, "get_strategy", return_value=strategy),
        patch.object(ingest, "get_vector_store", return_value=store),
        patch.object(ingest, "get_neo4j_driver", return_value=driver),
        patch.object(ingest, "extract_from_chunks",
                     return_value={"entities": [], "relations": []}),
        patch.object(ingest, "_rebuild_bm25"),
    ):
        ingest.run_ingest("doc_x", "x.txt", b"x")

    assert store.add_documents.call_count == 1, "流水线未跑到写入（假绿守卫）"
    kw = store.add_documents.call_args.kwargs
    assert len(kw["ids"]) == len(kw["documents"]) == len(kw["metadatas"]) == 3


# ============================================================
# 契约 4: 不得给所有块加统一前缀
# ============================================================

def test_no_uniform_prefix_across_chunks():
    """所有块的前 100 字符不得相同

    RRF 融合的去重 key 是 content[:100]。统一前缀（如"文档：X。\\n"）
    会让 N 块塌成 1 块，检索多样性归零 —— 表现为"召回结果总是同一段"。
    """
    chunks = get_strategy().split(LONG_TEXT)
    assert len(chunks) > 1, "探针文本应产生多块，否则本用例无意义"
    assert len({c.text[:100] for c in chunks}) > 1


def test_registry_rejects_strategy_with_uniform_prefix():
    """⭐ 自定义策略违反契约 4 → 启动期必须炸（而不是静默损坏全库）

    ⚠️ 必须用 side_effect: MagicMock 默认对**任何**入参返回同一个值,
    那会让"空白输入返回 []"这条先炸掉, 测不到契约 4。
    """
    from unittest.mock import MagicMock

    uniform = [
        Chunk(text="统一前缀" + "x" * 200 + f"块{i}", index=i) for i in range(3)
    ]

    def _split(text):
        return [] if not text.strip() else uniform

    bad = MagicMock()
    bad.name = "bad_prefix_strategy"
    bad.split.side_effect = _split

    with pytest.raises(ValueError, match="统一前缀"):
        validate_strategy(bad)


# ============================================================
# 契约 5: 粒度变化必须同步 MAX_EXTRACT_CHUNKS
# ============================================================

def test_max_extract_chunks_is_a_named_constant():
    """MAX_EXTRACT_CHUNKS 必须是具名常量（换策略时要有人记得改它）

    它把 LLM 实体抽取限制在前 8 块。块变细（切得更碎）会**静默**把图谱
    实体抽取范围从"全文"缩到"前 8 块的一小段"，而导入日志一切正常。
    """
    from app.knowledge.ingestion import ingest

    assert isinstance(ingest.MAX_EXTRACT_CHUNKS, int)
    assert ingest.MAX_EXTRACT_CHUNKS > 0
    assert "MAX_EXTRACT_CHUNKS" in __import__("inspect").getsource(ingest.run_ingest)


# ============================================================
# 注册表行为: fail fast，不静默回落
# ============================================================

def test_unknown_strategy_raises_instead_of_falling_back():
    """未知策略名必须抛错，**不得**回落到默认策略

    静默回落的后果: 用户以为换了策略（"怎么召回没变化？"），
    实际跑的还是旧的 —— 差异极难归因，最终变成集体排查检索质量。
    """
    with pytest.raises(ValueError, match="未知的分块策略"):
        _load_strategy("no_such_strategy")


@pytest.mark.parametrize("name", ["sliding_window", "recursive"])
def test_every_registered_strategy_satisfies_contract(name):
    """每个已注册策略都必须过启动期冒烟校验"""
    validate_strategy(_load_strategy(name))


def test_available_strategies_matches_loadable_set():
    """available_strategies() 是唯一真相源（报错信息与管理页都读它）"""
    for name in available_strategies():
        assert _load_strategy(name).name == name
