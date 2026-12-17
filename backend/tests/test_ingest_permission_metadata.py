"""
================================================================
test_ingest_permission_metadata.py — S1: 导入路径必须写入完整权限元数据
================================================================
背景（切片 5 后的新契约）
----------------------------------------------------------------
本文件守的是**新向量契约**下的一条不变式: 导入流水线必须把 6 个权限字段
写进向量库的块 metadata, 且写入坐标必须是
**(激活包, user_documents)**（`app/storage/ports.py::COLLECTION_USER_DOCUMENTS`）。

旧契约（Milvus/Chroma 时代）退役的原因: 集合名是拼出来的
（`<pack>__user_documents`）, 写侧写全局 `documents`、读侧读包级集合
⇒ 写读口径不一致, 用户上传的文档在向量路根本召不回。
新契约把定位单位改成 **(pack_id, collection) 两列** ⇒ 写读坐标必须一致,
这正是本文件现在要钉的东西。

⭐ patch 点: `ingest.get_vector_store`（模块级 import, 切片 5 从
旧的 Milvus 封装换过来）⇒ 替身必须实现 **pgvector 行式**返回
（`{"id", "document", "distance", "metadata"}`）, 不是旧的双层列表。

为什么必须是新文件、且必须打在 run_ingest 上
----------------------------------------------------------------
既有 test_chroma_metadata_storage.py::test_ingest_writes_full_permission_metadata
的 docstring 声称验证 run_ingest, 实际在测试体里**手搓** metadatas 直接喂
store.add_documents —— run_ingest 一次都没调用。

它只证明"存储层收到 metadata 时不丢"(存储层序列化正确),
**不证明生产路径会传** —— 这正是 S1 缺陷能长期绿灯的原因。
按 AGENTS.md 约定 #14: 替身比生产更宽容 = 假绿, 比没有测试更危险。
本文件只测生产路径这一个 seam。

⚠️ 防假绿守卫 (每条用例开头必须调 `_assert_pipeline_ran`)
    run_ingest 用 try/except 包住整条流水线 (ingest.py), 任何异常都被吞成
    status="error"。若不先断言 store.add_documents 真的被调用过, 流水线
    中途炸掉时"metadata 里没有权限字段"这条断言会以**错误的原因**通过
    —— 变成另一种假绿。
================================================================
"""

import json
from unittest.mock import MagicMock, patch

import pytest
from app.knowledge.chunking.base import Chunk

# 与 ingest.py:82-96 的补列默认值一致（存量数据缺列是常态，不能抛）
_PERMISSION_FIELDS = (
    "author_id",
    "team_id",
    "is_public",
    "doc_status",
    "read_deny_user",
    "security_level",
)


@pytest.fixture
def ingest_env(tmp_db_path):
    """替身化 run_ingest 的 6 个依赖，保留真实编排逻辑。

    ⚠️ 必须 patch **模块属性**而不是函数参数：run_ingest 在模块级 import
    parse_document / get_strategy / extract_from_chunks / get_vector_store /
    get_neo4j_driver，并在函数体里按全局名查找。patch 参数不会生效。

    _rebuild_bm25 一并替身掉：它会去读真实向量库，且本文件不测 BM25。
    """
    from app.knowledge.ingestion import ingest

    store = MagicMock()
    session = MagicMock()
    driver = MagicMock()
    # `with driver.session() as session` → __enter__ 返回真正的 session 替身
    driver.session.return_value.__enter__.return_value = session

    # 分块策略替身: 返回 3 块。真实策略会读 config, 这里要的是确定块数
    strategy = MagicMock()
    strategy.name = "test_strategy"
    strategy.split.return_value = [
        Chunk(text=t, index=i) for i, t in enumerate(["块0", "块1", "块2"])
    ]

    with (
        patch.object(ingest, "parse_document", return_value="正文" * 200),
        patch.object(ingest, "get_strategy", return_value=strategy),
        patch.object(ingest, "get_vector_store", return_value=store),
        patch.object(ingest, "get_neo4j_driver", return_value=driver),
        patch.object(
            ingest,
            "extract_from_chunks",
            return_value={"entities": [], "relations": []},
        ),
        patch.object(ingest, "_rebuild_bm25"),
    ):
        yield {
            "ingest": ingest,
            "store": store,
            "session": session,
            # 流水线真的跑到写向量这一步了吗？（防 status="error" 假绿）
            "called": lambda: store.add_documents.call_count > 0,
        }


def _assert_pipeline_ran(env):
    """防假绿守卫：run_ingest 吞异常，失败也返回。必须先确认它跑通了。"""
    assert env["called"](), (
        "run_ingest 根本没走到 store.add_documents —— 流水线中途抛异常被吞成 "
        "status='error'。此时下面关于 metadata 的断言会以错误的原因通过。"
    )


def _metadatas(env):
    """取出本次 add_documents 调用传入的 metadatas"""
    assert env["store"].add_documents.call_count == 1
    return env["store"].add_documents.call_args.kwargs["metadatas"]


def _create_record(env, **overrides) -> str:
    """建一条真实的 documents 记录（run_ingest 的权限来源）"""
    kwargs = {
        "author_id": "user_alice",
        "team_id": "team_alpha",
        "is_public": True,
        "security_level": "internal",
    }
    kwargs.update(overrides)
    doc_id = env["ingest"].create_document_record(
        filename="运维手册.pdf", file_type="pdf", size=1024, **kwargs
    )
    if overrides.get("doc_status") or overrides.get("read_deny_user"):
        env["ingest"]._update_doc(
            doc_id,
            doc_status=overrides.get("doc_status", "published"),
            read_deny_user=overrides.get("read_deny_user", "[]"),
        )
    return doc_id


# ============================================================
# T1: 6 个权限字段必须进入向量库的块 metadata
# ============================================================

def test_ingest_writes_all_permission_fields_to_vector_store(ingest_env):
    """每个分块的 metadata 必须带全部 6 个权限字段。

    现状（修复前）: ingest.py 只写 doc_id / doc_name / chunk_index 三个 key。
    后果: 下游拿不到任何权限标签，只能退化成"全文检索 + 无过滤"。
    """
    doc_id = _create_record(ingest_env)
    ingest_env["ingest"].run_ingest(doc_id, "运维手册.pdf", b"%PDF-1.4 fake")
    _assert_pipeline_ran(ingest_env)

    metas = _metadatas(ingest_env)
    assert len(metas) == 3
    for i, meta in enumerate(metas):
        for field in _PERMISSION_FIELDS:
            assert field in meta, f"chunk {i} 的 metadata 缺权限字段 {field}: {meta}"


# ============================================================
# T2: 字段值必须来自文档记录，不能全是默认值
# ============================================================

def test_ingest_permission_fields_carry_real_values(ingest_env):
    """权限字段必须是文档记录里的真实值，不是写死的安全默认。

    ⚠️ 这条不可省: 只断言"字段存在"的话，全部填成 is_public=True 的默认值
    也能过 —— 而那正是"机密文档被当公开"的另一种形式（静默越权）。
    """
    doc_id = _create_record(
        ingest_env,
        is_public=False,
        security_level="confidential",
        author_id="user_bob",
        team_id="team_secret",
    )
    ingest_env["ingest"].run_ingest(doc_id, "运维手册.pdf", b"%PDF-1.4 fake")
    _assert_pipeline_ran(ingest_env)

    for i, meta in enumerate(_metadatas(ingest_env)):
        assert meta["author_id"] == "user_bob", f"chunk {i} author_id 未取真实值"
        assert meta["team_id"] == "team_secret", f"chunk {i} team_id 未取真实值"
        assert meta["is_public"] is False, (
            f"chunk {i} is_public 未取真实值 —— 机密文档被当公开 = 静默越权"
        )
        assert meta["security_level"] == "confidential", f"chunk {i} 密级未取真实值"


# ============================================================
# T3: id 承重墙 + 三个列表等长（防回归，不新增行为）
# ============================================================

def test_ingest_ids_and_metadata_lengths_stay_aligned(ingest_env):
    """ids 格式与三列表等长是承重墙，权限字段补全不能破坏它。

    id 格式 "{doc_id}_chunk_{i}" 被 4 处依赖（权限校验 / 引用溯源 /
    delete_by_where）。格式一改，删除与权限校验会**静默全通过 + 留孤儿块**。

    ⚠️ 新契约下这条更硬: pgvector 的 add_documents 对长度不齐是**抛错**
    （ValueError），不再是旧 Chroma/Milvus 那种"静默只写核心字段"。
    但 ingest 的 try/except 会把异常吞成 status="error" ⇒
    长度不齐 = 整份文档白导 ⇒ 等长这条必须在写入侧就钉住。
    """
    doc_id = _create_record(ingest_env)
    ingest_env["ingest"].run_ingest(doc_id, "运维手册.pdf", b"%PDF-1.4 fake")
    _assert_pipeline_ran(ingest_env)

    kwargs = ingest_env["store"].add_documents.call_args.kwargs
    ids, documents, metadatas = kwargs["ids"], kwargs["documents"], kwargs["metadatas"]

    assert ids == [f"{doc_id}_chunk_{i}" for i in range(3)]
    assert len(ids) == len(documents) == len(metadatas), (
        "向量库 add_documents 长度不齐会抛 ValueError, 而 ingest 把它吞成 "
        "status='error' —— 整份文档白导"
    )
    assert [m["chunk_index"] for m in metadatas] == [0, 1, 2]


# ============================================================
# T3b: 写入坐标必须是 (激活包, user_documents) —— 切片 5 的写读口径
# ============================================================

def test_ingest_writes_to_active_pack_user_documents_collection(ingest_env):
    """用户文档必须写进 **(激活包, user_documents)**。

    ⭐ 为什么这条是切片 5 的核心不变量: 旧实现写全局 `documents`、
    检索读 `<pack>__user_documents` ⇒ 写读口径不一致 ⇒ 用户上传的文档
    在向量路**根本召不回**（且没有任何报错）。新契约用两列定位，
    写侧坐标与检索侧坐标必须完全一致。
    """
    from app.packs.runtime import active_pack_id
    from app.storage.ports import COLLECTION_USER_DOCUMENTS

    doc_id = _create_record(ingest_env)
    ingest_env["ingest"].run_ingest(doc_id, "运维手册.pdf", b"%PDF-1.4 fake")
    _assert_pipeline_ran(ingest_env)

    kwargs = ingest_env["store"].add_documents.call_args.kwargs
    assert kwargs["pack_id"] == active_pack_id(), (
        f"写入的 pack_id 不是激活包: {kwargs['pack_id']} != {active_pack_id()}"
    )
    assert kwargs["collection"] == COLLECTION_USER_DOCUMENTS, (
        f"用户文档必须落在 user_documents 集合, 实际 {kwargs['collection']}"
    )


# ============================================================
# T4: Neo4j Document 节点必须同步 6 个权限属性
# ============================================================

def test_ingest_writes_permission_attrs_to_neo4j_document_node(ingest_env):
    """Neo4j Document 节点要带权限属性，read_deny_user 必须是 JSON **字符串**。

    ⚠️ 为什么必须是字符串而不是 list: Neo4j 属性只存标量，写 list 会被驱动
    拒绝或静默丢弃。retrieval_filter._as_id_list 依赖"读到的是 JSON 串"来
    还原列表；存成别的形态，黑名单会退化成逐字符比对 → 权限形同虚设。
    """
    doc_id = _create_record(ingest_env)
    ingest_env["ingest"].run_ingest(doc_id, "运维手册.pdf", b"%PDF-1.4 fake")
    _assert_pipeline_ran(ingest_env)

    session = ingest_env["session"]
    assert session.run.call_count >= 1

    # 第一个 run 调用是 Document 节点的 MERGE
    cypher, params = session.run.call_args_list[0][0][0], session.run.call_args_list[0][1]
    assert "MERGE" in cypher and NodeLabel_is_document(cypher), (
        f"第一个 Cypher 语句应当是 Document 节点 MERGE，实际: {cypher}"
    )
    for field in _PERMISSION_FIELDS:
        assert field in params, f"Neo4j Document 节点缺权限属性 {field}: {sorted(params)}"

    # read_deny_user 必须是可被 json.loads 还原的字符串
    raw = params["read_deny_user"]
    assert isinstance(raw, str), f"read_deny_user 必须是 JSON 字符串，实际类型 {type(raw)}"
    assert isinstance(json.loads(raw), list), "read_deny_user 必须是 JSON 数组字符串"


def NodeLabel_is_document(cypher: str) -> bool:
    """判断 Cypher 是否在 MERGE Document 节点（NodeLabel.DOCUMENT = "Document"）"""
    from app.knowledge.kg.schema import NodeLabel

    return f":{NodeLabel.DOCUMENT}" in cypher


# ============================================================
# T5: 记录缺失 / 字段为 NULL 时返回安全默认，不抛
# ============================================================

def test_chunk_metadata_missing_record_returns_safe_defaults(ingest_env):
    """文档记录查不到时用安全默认值，**不抛**。

    为什么是安全默认而不是"全部拒绝": 导入瞬间记录可能已被并发删除；
    抛异常会让整条导入失败（ingest.py 吞成 status=error，文档白导）。
    存量库缺列同样是常态（见 _ensure_documents_table 的补列逻辑）。
    """
    env = ingest_env
    metas = env["ingest"]._chunk_metadata("doc_不存在", "x.pdf", 2)

    assert len(metas) == 2
    for meta in metas:
        assert meta["team_id"] == "team_default"
        assert meta["is_public"] is True
        assert meta["doc_status"] == "published"
        assert meta["read_deny_user"] == []
        assert meta["security_level"] == "public"
        assert meta["author_id"] is None
        # 原有 3 个 key 不能丢
        assert meta["doc_id"] == "doc_不存在"
        assert meta["doc_name"] == "x.pdf"
        assert meta["chunk_index"] in (0, 1)


def test_chunk_metadata_null_columns_return_safe_defaults(ingest_env):
    """字段为 NULL（老数据）时同样返回安全默认，不抛 TypeError。

    ⚠️ 键存在但值为 None 时，dict.get(k, default) 的默认值不生效（约定 #11.2）
    —— 所以这里必须逐字段兜底，不能指望 SQLite 的 DEFAULT 子句
    （ALTER TABLE ADD COLUMN 带 DEFAULT 只对**新增**行生效，存量行是 NULL）。
    """
    env = ingest_env
    doc_id = env["ingest"].create_document_record(
        filename="n.pdf", file_type="pdf", size=1,
        author_id="u1", team_id="t1", is_public=False, security_level="confidential",
    )
    # 人为把 3 个列打成 NULL，模拟存量脏数据
    # ⭐ 切片 5: 存储底座是 PG ⇒ 用 dbx 连接改数据（不再是 sqlite3 + PRAGMA database_list）
    from app.storage import dbx

    conn = dbx.connect()
    try:
        conn.execute(
            "UPDATE documents SET team_id=NULL, read_deny_user=NULL, doc_status=NULL "
            "WHERE id = ?",
            (doc_id,),
        )
        conn.commit()
    finally:
        conn.close()

    metas = env["ingest"]._chunk_metadata(doc_id, "n.pdf", 1)
    assert metas[0]["team_id"] == "team_default"
    assert metas[0]["read_deny_user"] == []
    assert metas[0]["doc_status"] == "published"
    # 未被置空的字段仍应取到真实值
    assert metas[0]["security_level"] == "confidential"
