"""
================================================================
守卫: 切包不串味 —— 换领域包后检索不到上一个包的文档
================================================================
目标（规约决策 47 / ADR-0006 决定 5）：向量集合、BM25 索引、图谱节点、
文档行都按包 id 划命名空间；切换包之后上一个包的数据**惰性留存**，
但**不会被检索到**。

⭐ 这是**切片 1 的验收项**（规约 §切片验收表：「LLM 调用预算、节点数、
   **切包不串味**三条守卫转绿」）。

本守卫钉住三条性质（全部是**外部行为**，不碰内部实现）：
  1. **两个随仓库发布的包都在**（规约决策 51）：IT 运维（全功能参考包）
     + HR（最小包：清单 + 文档 + 岗位 + 安规，无图谱、无 MCP）。
  2. **导入产物按包隔离**：每个包的 BM25 索引里**只有它自己的条目**。
  3. **检索层不串味**：即使索引里**混进了**两个包的条目
     （索引文件被合并、被误重建、或迁移期残留），
     切包之后检索也**只召回当前包**的文档。

⚠️ 为什么第 3 条要用"故意混装"的索引来测：
   真实的串味路径有三条 ——
     ① 存储没按包隔离（集合名/索引文件撞名）
     ② 切包后忘了换索引（进程内单例没失效）
     ③ 检索层不判包归属（`pkg_` 前缀只判了"是不是包文档"，
        没判"是不是**当前**包的"）
   ①② 由 `tests/test_pack_storage_isolation.py` 与本文件第 2 条守住；
   ③ 只有把两个包的条目**故意混进同一个索引**才测得出来 ——
   否则"索引里本来就只有一个包的条目"时，③ 根本不会显形。

⚠️ 为什么这条守卫**不需要向量库**：
   包内文档是**磁盘上的文件**，词法路（BM25）能直接由包文件建成
   （见 `app/packs/docindex.py`）。⇒ 本守卫在**没有 Milvus、没有嵌入模型**
   的环境里也能跑（CI / 最小部署）—— 这正是"最小包"该有的性质。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest

#: 两个随仓库发布的包（规约决策 51）。
IT_PACK_DIR = "packs/it_support"
HR_PACK_DIR = "packs/hr"


# ============================================================
# 工具
# ============================================================


def _load_pack(pack_dir: str):
    """加载并校验一个领域包（字段级错误 ⇒ 直接抛）。"""
    from app.packs.loader import assert_valid_pack, load_pack

    return assert_valid_pack(load_pack(pack_dir))


def _import_bm25(pack, data_root: Path):
    """把包的文档灌进**该包自己的** BM25 索引（只跑词法路）。"""
    from app.kernel.importer import import_pack_documents

    report = import_pack_documents(pack, data_root=str(data_root), stages=("bm25",))
    assert report.stages.get("bm25") == "imported", (
        f"包文档导入没成功: {report.summary()}"
    )
    return report


def _index_path(data_root: Path, pack_id: str) -> Path:
    from app.packs.storage import bm25_index_path

    return bm25_index_path(str(data_root), pack_id)


def _load_index(path: Path):
    from app.retrieval.bm25 import BM25Index

    return BM25Index.load(str(path))


def _merged_index(paths: list[Path]):
    """把多个索引**故意混装**成一个（模拟"索引被合并/误重建"的现场）。"""
    from app.retrieval.bm25 import BM25Index

    ids: list[str] = []
    texts: list[str] = []
    names: list[str] = []
    for path in paths:
        index = _load_index(path)
        ids.extend(index.ids)
        texts.extend(index.texts)
        names.extend(index.names)
    merged = BM25Index()
    merged.build([
        {"id": i, "text": t, "name": n}
        for i, t, n in zip(ids, texts, names, strict=False)
    ])
    return merged


@pytest.fixture
def active_pack(monkeypatch):
    """在进程内切换**当前激活包**（用完复位，避免污染别的用例）。"""
    from app.packs.runtime import reset_active_pack

    def _use(pack_dir: str) -> None:
        monkeypatch.setenv("VRSTAFF_DOMAIN_PACK", pack_dir)
        reset_active_pack()

    yield _use
    reset_active_pack()


@pytest.fixture
def offline_retrieval(monkeypatch):
    """把检索的**外部依赖**换成不可用 / 固定的桩。

    ⭐ 为什么必须换：
       · 向量路要 pgvector + 嵌入模型（本仓库的 CI 环境两者都没有）
       · 重排器要本地模型（4.5GB，没下载）
    ⇒ 本守卫只验"**归属判定**对不对"，不验"能不能召回"——
       召回由别的守卫与 E2E 覆盖。

    ⭐ 切片 5.5：向量端口从 `chroma_store.get_chroma_store` 换成
       `vector_store.get_vector_store`（pgvector）⇒ 接缝名跟着实现走。
       ⚠️ 打补丁打在**模块属性**上（不是打在被 import 到本地的名字上）：
       `app/kernel/knowledge.py` 是**函数内 import** ⇒ 调用时才解析属性 ⇒ 补丁有效。
    """
    from app.retrieval import bm25 as bm25_mod
    from app.retrieval import reranker as rerank_mod
    from app.retrieval import vector_store as vs_mod

    def _install(index) -> None:
        monkeypatch.setattr(bm25_mod, "get_bm25", lambda: index)
        monkeypatch.setattr(
            vs_mod,
            "get_vector_store",
            lambda: (_ for _ in ()).throw(RuntimeError("no vector store")),
        )
        monkeypatch.setattr(
            rerank_mod, "rerank", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no rerank"))
        )

    return _install


# ============================================================
# 性质 1: 两个随仓库发布的包都在
# ============================================================


def test_two_shipped_packs_are_installed():
    """IT（全功能参考包）+ HR（最小包）必须都在仓库里（规约决策 51）。"""
    from app.packs.loader import available_packs

    installed = available_packs()
    assert "it_support" in installed, f"缺少 IT 参考包: {installed}"
    assert "hr" in installed, f"缺少 HR 最小包: {installed}"


def test_hr_pack_is_the_minimal_shape():
    """⭐ HR 是**最小包**：有清单 + 文档 + 岗位 + 安规，**无图谱、无 MCP**。"""
    pack = _load_pack(HR_PACK_DIR)
    assert pack.id == "hr"
    assert pack.knowledge.docs, "最小包也要有文档目录"
    assert pack.employees, "最小包也要声明岗位"
    assert pack.safety.notices, "最小包也要声明安规条款"
    # ⭐ 无图谱 ⇒ 不启 Neo4j（规约决策 50）
    assert not pack.knowledge.graph_schema, "最小包不该声明图谱 schema"
    assert not pack.knowledge.graph_seed, "最小包不该声明图谱种子"
    # ⭐ 无 MCP ⇒ 不挂领域专有工具
    assert not pack.mcp_servers, "最小包不该声明 MCP server"


def test_it_pack_stays_the_full_feature_reference():
    """IT 是**全功能参考包**（有图谱、有岗位、有安规）—— 别把它削成最小包。"""
    pack = _load_pack(IT_PACK_DIR)
    assert pack.knowledge.graph_schema, "IT 参考包应有图谱 schema"
    assert pack.knowledge.docs, "IT 参考包应有文档目录"
    assert len(pack.employees) >= 2, "IT 参考包应有多岗位"
    assert pack.safety.notices, "IT 参考包应有安规条款"


# ============================================================
# 性质 2: 导入产物按包隔离
# ============================================================


def test_each_pack_index_contains_only_its_own_documents(tmp_path):
    """⭐ 两个包各导一次 ⇒ 各自的索引里**只有自己的条目**。

    ⚠️ 这条同时守住"索引文件路径按包分"与"集合名按包分"两件事：
       路径撞了 ⇒ 后导的包会覆盖前一个的索引 ⇒ 条目混在一起。
    """
    data_root = tmp_path / "data"
    it_pack = _load_pack(IT_PACK_DIR)
    hr_pack = _load_pack(HR_PACK_DIR)

    _import_bm25(it_pack, data_root)
    _import_bm25(hr_pack, data_root)

    it_index = _load_index(_index_path(data_root, "it_support"))
    hr_index = _load_index(_index_path(data_root, "hr"))

    assert it_index.ids, "IT 包的索引是空的 —— 这条守卫会空转"
    assert hr_index.ids, "HR 包的索引是空的 —— 这条守卫会空转"

    assert all(i.startswith("pkg_it_support_") for i in it_index.ids), (
        "IT 包的索引里混进了别的包的条目"
    )
    assert all(i.startswith("pkg_hr_") for i in hr_index.ids), (
        "HR 包的索引里混进了别的包的条目"
    )
    assert not set(it_index.ids) & set(hr_index.ids), "两个包的索引里有**同一条**条目"


def test_the_two_pack_indexes_live_in_different_files(tmp_path):
    """两个包的索引必须是**两个文件**（否则后写的覆盖先写的）。"""
    data_root = tmp_path / "data"
    it_pack = _load_pack(IT_PACK_DIR)
    hr_pack = _load_pack(HR_PACK_DIR)
    _import_bm25(it_pack, data_root)
    _import_bm25(hr_pack, data_root)

    it_path = _index_path(data_root, "it_support")
    hr_path = _index_path(data_root, "hr")
    assert it_path != hr_path
    assert it_path.exists() and hr_path.exists()


# ============================================================
# 性质 3: 检索层不串味（故意混装索引）
# ============================================================


def test_switching_pack_does_not_leak_previous_pack_documents(
    tmp_path, active_pack, offline_retrieval
):
    """⭐ 切到 HR 包 ⇒ 检索结果里**不得出现 IT 包的文档**（反之亦然）。

    ⚠️ 这里**故意**把两个包的条目混装进同一个索引 ——
       否则"索引里本来就只有一个包的条目"时，归属判定写错了也测不出来。
    """
    from app.kernel.knowledge import search_documents

    data_root = tmp_path / "data"
    it_pack = _load_pack(IT_PACK_DIR)
    hr_pack = _load_pack(HR_PACK_DIR)
    _import_bm25(it_pack, data_root)
    _import_bm25(hr_pack, data_root)

    mixed = _merged_index([
        _index_path(data_root, "it_support"),
        _index_path(data_root, "hr"),
    ])
    assert any(i.startswith("pkg_it_support_") for i in mixed.ids)
    assert any(i.startswith("pkg_hr_") for i in mixed.ids)
    offline_retrieval(mixed)

    # ---- 切到 HR 包 ----
    active_pack(HR_PACK_DIR)
    hr_result = search_documents(
        "入职材料清单与年假规则", permitted_doc_ids=None, top_k=5
    )
    assert hr_result.entries, "HR 包检索应有命中 —— 否则这条守卫是空转"
    leaked = [
        e.source_id for e in hr_result.entries if not e.source_id.startswith("pkg_hr_")
    ]
    assert not leaked, (
        f"切到 HR 包后检索到了 IT 包的文档: {leaked} —— 检索层没判包归属（串味）"
    )

    # ---- 切回 IT 包 ----
    active_pack(IT_PACK_DIR)
    it_result = search_documents("支付网关回调延迟怎么办", permitted_doc_ids=None, top_k=5)
    assert it_result.entries, "IT 包检索应有命中 —— 否则这条守卫是空转"
    leaked = [
        e.source_id for e in it_result.entries if not e.source_id.startswith("pkg_it_support_")
    ]
    assert not leaked, (
        f"切回 IT 包后检索到了 HR 包的文档: {leaked} —— 检索层没判包归属（串味）"
    )


def test_cross_pack_documents_are_rejected_even_without_permission_filter(
    tmp_path, active_pack, offline_retrieval
):
    """⭐ 显式不过滤（`permitted_doc_ids=None`）时**也不许**放行别的包的文档。

    ⚠️ 这条单列，因为它守的是一个**具体的漏洞**（2026-12-06 修）：
       此前"包文档"的判定只问"是不是 `pkg_` 开头"，不问"是不是**当前**包的"
       ⇒ `permitted_set=None`（显式不过滤）时，另一个包的包文档会被放行。
       症状：换包后答案里混进上一个垂类的内容，且没有任何报错。
    """
    from app.kernel.knowledge import search_documents

    data_root = tmp_path / "data"
    it_pack = _load_pack(IT_PACK_DIR)
    hr_pack = _load_pack(HR_PACK_DIR)
    _import_bm25(it_pack, data_root)
    _import_bm25(hr_pack, data_root)

    mixed = _merged_index([
        _index_path(data_root, "it_support"),
        _index_path(data_root, "hr"),
    ])
    offline_retrieval(mixed)

    active_pack(HR_PACK_DIR)
    result = search_documents(
        "支付网关回调延迟怎么办", permitted_doc_ids=None, top_k=10
    )
    leaked = [
        e.source_id for e in result.entries if not e.source_id.startswith("pkg_hr_")
    ]
    assert not leaked, (
        f"HR 包下召回了 IT 包的文档: {leaked} —— "
        "`pkg_` 前缀的文档必须只认**当前**包的（与 permitted_set 无关）"
    )
