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

import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import pytest

#: 唯一的出厂领域包（S4 起旧包 it_support / hr 已退场）。
OPS_PACK_DIR = "packs/equipment_ops"
#: 测试期合成的第二个最小包（切包隔离对照用，不随仓库发布）。
MIN_PACK_ID = "demo_min"


# ============================================================
# 工具
# ============================================================


def _load_pack(pack_dir: str):
    """加载并校验一个领域包（字段级错误 ⇒ 直接抛）。"""
    from app.packs.loader import assert_valid_pack, load_pack

    return assert_valid_pack(load_pack(pack_dir))


def _import_bm25(pack, data_root: Path):
    """把包的文档灌进**该包自己的** BM25 索引（只跑词法路）。"""
    from app.agent.kernel.importer import import_pack_documents

    report = import_pack_documents(pack, data_root=str(data_root), stages=("bm25",))
    assert report.stages.get("bm25") == "imported", (
        f"包文档导入没成功: {report.summary()}"
    )
    return report


def _index_path(data_root: Path, pack_id: str) -> Path:
    from app.packs.storage import bm25_index_path

    return bm25_index_path(str(data_root), pack_id)


def _load_index(path: Path):
    from app.knowledge.retrieval.bm25 import BM25Index

    return BM25Index.load(str(path))


def _merged_index(paths: list[Path]):
    """把多个索引**故意混装**成一个（模拟"索引被合并/误重建"的现场）。"""
    from app.knowledge.retrieval.bm25 import BM25Index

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

    ⭐ 切片 5.5：向量端口从旧的 Milvus 封装换成
       `vector_store.get_vector_store`（pgvector）⇒ 接缝名跟着实现走。
       ⚠️ 打补丁打在**模块属性**上（不是打在被 import 到本地的名字上）：
       `app/agent/kernel/knowledge.py` 是**函数内 import** ⇒ 调用时才解析属性 ⇒ 补丁有效。
    """
    from app.knowledge.retrieval import bm25 as bm25_mod
    from app.knowledge.retrieval import reranker as rerank_mod
    from app.knowledge.retrieval import vector_store as vs_mod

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
# 性质 1: 唯一出厂包
# ============================================================


def _write_min_pack(tmp_path: Path) -> str:
    """在临时目录造一个最小合法包（切包隔离对照用）。"""
    root = tmp_path / MIN_PACK_ID
    (root / "knowledge").mkdir(parents=True, exist_ok=True)
    (root / "knowledge" / "onboarding.md").write_text(
        "# 入职与年假\n新员工入职需提交入职材料清单与体检报告；年假按工龄计算。\n",
        encoding="utf-8",
    )
    manifest = {
        "id": MIN_PACK_ID,
        "name": "最小测试包",
        "knowledge": {"docs": "knowledge"},
        "safety": {
            "notices": [{"id": "disclaimer", "always": True, "text": "仅供参考。"}]
        },
    }
    (root / "pack.yaml").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return str(root)


def test_equipment_pack_is_the_shipped_pack():
    """S4 起只有一个出厂包（旧 it_support / hr 已退场）。"""
    from app.packs.loader import available_packs

    installed = available_packs()
    assert "equipment_ops" in installed, f"缺少设备运维包: {installed}"
    assert "it_support" not in installed, f"旧 IT 包应已退场: {installed}"
    assert "hr" not in installed, f"旧 HR 包应已退场: {installed}"


def test_equipment_pack_declares_knowledge_graph_agents_and_tools():
    """设备运维包是完整包：图谱 + 文档 + 智能体名册 + 安规 + MCP 工具。"""
    pack = _load_pack(OPS_PACK_DIR)
    assert pack.knowledge.graph_schema, "应有图谱 schema"
    assert pack.knowledge.docs, "应有文档目录"
    assert len(pack.agents) >= 2, "应声明主管 + 专家智能体"
    assert pack.supervisor_agent is not None and pack.supervisor_agent.role == "supervisor"
    assert pack.safety.notices, "应有安规条款"
    assert pack.mcp_servers, "应声明随包 MCP server"


# ============================================================
# 性质 2: 导入产物按包隔离
# ============================================================


def test_each_pack_index_contains_only_its_own_documents(tmp_path):
    """⭐ 两个包各导一次 ⇒ 各自的索引里**只有自己的条目**。

    ⚠️ 这条同时守住"索引文件路径按包分"与"集合名按包分"两件事：
       路径撞了 ⇒ 后导的包会覆盖前一个的索引 ⇒ 条目混在一起。
    """
    data_root = tmp_path / "data"
    ops_pack = _load_pack(OPS_PACK_DIR)
    min_dir = _write_min_pack(tmp_path)
    min_pack = _load_pack(min_dir)

    _import_bm25(ops_pack, data_root)
    _import_bm25(min_pack, data_root)

    ops_index = _load_index(_index_path(data_root, "equipment_ops"))
    min_index = _load_index(_index_path(data_root, MIN_PACK_ID))

    assert ops_index.ids, "设备运维包的索引是空的 —— 这条守卫会空转"
    assert min_index.ids, "最小包的索引是空的 —— 这条守卫会空转"

    assert all(i.startswith("pkg_equipment_ops_") for i in ops_index.ids), (
        "设备运维包的索引里混进了别的包的条目"
    )
    assert all(i.startswith(f"pkg_{MIN_PACK_ID}_") for i in min_index.ids), (
        "最小包的索引里混进了别的包的条目"
    )
    assert not set(ops_index.ids) & set(min_index.ids), "两个包的索引里有**同一条**条目"


def test_the_two_pack_indexes_live_in_different_files(tmp_path):
    """两个包的索引必须是**两个文件**（否则后写的覆盖先写的）。"""
    data_root = tmp_path / "data"
    ops_pack = _load_pack(OPS_PACK_DIR)
    min_dir = _write_min_pack(tmp_path)
    min_pack = _load_pack(min_dir)
    _import_bm25(ops_pack, data_root)
    _import_bm25(min_pack, data_root)

    ops_path = _index_path(data_root, "equipment_ops")
    min_path = _index_path(data_root, MIN_PACK_ID)
    assert ops_path != min_path
    assert ops_path.exists() and min_path.exists()


# ============================================================
# 性质 3: 检索层不串味（故意混装索引）
# ============================================================


def test_switching_pack_does_not_leak_previous_pack_documents(
    tmp_path, active_pack, offline_retrieval
):
    """⭐ 切到最小包 ⇒ 检索结果里**不得出现设备运维包的文档**（反之亦然）。

    ⚠️ 这里**故意**把两个包的条目混装进同一个索引 ——
       否则"索引里本来就只有一个包的条目"时，归属判定写错了也测不出来。
    """
    from app.agent.kernel.knowledge import search_documents

    data_root = tmp_path / "data"
    ops_pack = _load_pack(OPS_PACK_DIR)
    min_dir = _write_min_pack(tmp_path)
    min_pack = _load_pack(min_dir)
    _import_bm25(ops_pack, data_root)
    _import_bm25(min_pack, data_root)

    mixed = _merged_index([
        _index_path(data_root, "equipment_ops"),
        _index_path(data_root, MIN_PACK_ID),
    ])
    assert any(i.startswith("pkg_equipment_ops_") for i in mixed.ids)
    assert any(i.startswith(f"pkg_{MIN_PACK_ID}_") for i in mixed.ids)
    offline_retrieval(mixed)

    # ---- 切到最小包 ----
    active_pack(min_dir)
    min_result = search_documents(
        "入职材料清单与年假规则", permitted_doc_ids=None, top_k=5
    )
    assert min_result.entries, "最小包检索应有命中 —— 否则这条守卫是空转"
    leaked = [
        e.source_id
        for e in min_result.entries
        if not e.source_id.startswith(f"pkg_{MIN_PACK_ID}_")
    ]
    assert not leaked, (
        f"切到最小包后检索到了设备运维包的文档: {leaked} —— 检索层没判包归属（串味）"
    )

    # ---- 切回设备运维包 ----
    active_pack(OPS_PACK_DIR)
    ops_result = search_documents(
        "轴承温度升高应参考哪份检修规程", permitted_doc_ids=None, top_k=5
    )
    assert ops_result.entries, "设备运维包检索应有命中 —— 否则这条守卫是空转"
    leaked = [
        e.source_id
        for e in ops_result.entries
        if not e.source_id.startswith("pkg_equipment_ops_")
    ]
    assert not leaked, (
        f"切回设备运维包后检索到了最小包的文档: {leaked} —— 检索层没判包归属（串味）"
    )


def test_cross_pack_documents_are_rejected_even_without_permission_filter(
    tmp_path, active_pack, offline_retrieval
):
    """⭐ 显式不过滤（`permitted_doc_ids=None`）时**也不许**放行别的包的文档。"""
    from app.agent.kernel.knowledge import search_documents

    data_root = tmp_path / "data"
    ops_pack = _load_pack(OPS_PACK_DIR)
    min_dir = _write_min_pack(tmp_path)
    min_pack = _load_pack(min_dir)
    _import_bm25(ops_pack, data_root)
    _import_bm25(min_pack, data_root)

    mixed = _merged_index([
        _index_path(data_root, "equipment_ops"),
        _index_path(data_root, MIN_PACK_ID),
    ])
    offline_retrieval(mixed)

    active_pack(min_dir)
    result = search_documents(
        "轴承温度升高应参考哪份检修规程", permitted_doc_ids=None, top_k=10
    )
    leaked = [
        e.source_id
        for e in result.entries
        if not e.source_id.startswith(f"pkg_{MIN_PACK_ID}_")
    ]
    assert not leaked, (
        f"最小包下召回了设备运维包的文档: {leaked} —— "
        "`pkg_` 前缀的文档必须只认**当前**包的（与 permitted_set 无关）"
    )
