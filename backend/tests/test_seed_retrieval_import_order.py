"""
================================================================
守卫: seed_retrieval() 必须同时建成"向量路 + BM25 路"
================================================================

事故(2026-10-20 实测):
    `from app.knowledge.retrieval.source_names import derive_source_name` 被写在
    FAQ 循环**之后**。Python 的作用域规则是"函数里出现 import 的名字,
    整个函数作用域都把它当**局部变量**" —— 于是循环里第一次调用
    derive_source_name(metadatas[i]) 就抛:

        UnboundLocalError: cannot access local variable 'derive_source_name'
        where it is not associated with a value

    异常发生在**写 Milvus 与建 BM25 之前**, 于是两路检索一起废掉,
    而外层只打印一句:
        [seed][WARN] retrieval 导入失败(不影响主链路): cannot access ...
        [seed] 完成(Neo4j ✓ Milvus:✗ Tools:✓ Scenarios:✓)

    "不影响主链路"是骗人的: 向量路与关键词路同时没了, 检索恒空。

这条守卫守的性质:
    1. seed_retrieval() 返回 True(没被异常吞掉);
    2. 向量路真的被调用, 且写入条数与源数据条数一致;
    3. BM25 索引真的落盘, 能回读, 条数与向量路一致;
    4. 每条 BM25 条目的引用展示名**非空**
       (derive_source_name 确实跑过, 而不是悄悄返回 "")。

第 4 条尤其重要: 就算有人把 UnboundLocalError 换成"派生失败就返回空串",
本守卫仍然会红 —— 那种改法会把来源面板的标题变成 "bm25"/"vector" 技术标签。

⚠️ 替身纪律: 本文件的向量库替身**只**实现 seed 真正调用的 add_documents,
   不实现 get_all / search 等多余方法。替身比生产更宽容 = 把生产的
   AttributeError 藏起来 = 假绿(本项目已连栽 3 次)。
================================================================
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _stub_model_warmup(monkeypatch):
    """离线环境缺本地嵌入/重排模型：把 warmup_models 打桩成成功。

    本文件只验 seed_retrieval 的接线与顺序（向量库替身不真做嵌入），
    模型预加载失败属环境事实，不应让接线守卫假红。
    """
    import app.utils.embedding_client as _ec

    monkeypatch.setattr(
        _ec,
        "warmup_models",
        lambda: {"embed_ok": True, "rerank_ok": True, "embed_ms": 0, "rerank_ms": 0},
    )
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


class _RecordingStore:
    """向量库替身: 只实现 seed 真正用到的方法, 并记录调用顺序。

    ⚠️ 只实现 seed 真正调用的方法, 不实现 search 等多余方法。
       替身比生产更宽容 = 把生产的 AttributeError 藏起来 = 假绿
       (本项目已连栽 3 次)。
       ⚠️ 2026-11-06 (8-AH): seed 新增了**回读行数校验**(get_all) ⇒
       替身必须跟着实现 —— 本替身实现为"返回 add 进来的条数",
       与生产语义(写多少读多少)一致。
       ⭐ 切片 5.2/5.5：端口换成 `vector_store`（pgvector）⇒ 契约变成
       **行式**且定位键是 **(pack_id, collection)**（不再有"集合名拼接"）：
       · `clear_collection(pack_id, collection)`
       · `add_documents(pack_id, collection, ids, documents, metadatas)`
       · `get_all(pack_id, collection)` ⇒ list[dict]（每行带 id）
    """

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.stored: list[str] = []

    def clear_collection(self, pack_id: str, collection: str) -> None:
        self.calls.append(
            {"op": "clear", "pack_id": pack_id, "collection_name": collection}
        )
        self.stored = []

    def get_all(self, pack_id: str, collection: str) -> list[dict]:
        self.calls.append(
            {"op": "get_all", "pack_id": pack_id, "collection_name": collection}
        )
        return [{"id": i} for i in self.stored]

    def add_documents(
        self,
        pack_id: str,
        collection: str,
        ids: list[str],
        documents: list[str],
        metadatas: list[dict] | None = None,
    ) -> None:
        self.calls.append(
            {
                "op": "add",
                "pack_id": pack_id,
                "collection_name": collection,
                "ids": list(ids),
                "documents": list(documents),
                "metadatas": list(metadatas or []),
            }
        )
        self.stored.extend(ids)


def _patch_retrieval(monkeypatch, tmp_path):
    """把向量库换成记录型替身, 把 BM25 索引路径挪到 tmp_path。

    ⚠️ **只改一个字段**, 不整体替换 settings:
       切片 5 之后 seed 的向量路还会读 `settings.RERANK_ENABLED`
       （重排），嵌入客户端也会读 `MODEL_LOAD_BUDGET_SECONDS` 等 ——
       整体替换成 SimpleNamespace 会让这些字段**凭空消失** ⇒
       报错发生在"读一个跟本用例无关的配置"上 ⇒ 症状离真因很远。
       `Settings` 没开 validate_assignment ⇒ 改单个属性是安全的。
    ⭐ 切片 5.5：接缝从旧的 Milvus 封装换成
       `vector_store.get_vector_store`（pgvector）。
       ⚠️ 补丁打在**模块属性**上：`data/seed_data.py` 是**函数内 import**
       ⇒ 调用时才解析属性 ⇒ 补丁有效（打在被 import 到本地的名字上就无效）。
    """
    import app.config
    import app.knowledge.retrieval.vector_store as vector_store

    store = _RecordingStore()
    monkeypatch.setattr(vector_store, "get_vector_store", lambda: store)
    bm25_path = tmp_path / "bm25_index.pkl"
    monkeypatch.setattr(
        app.config.settings, "BM25_INDEX_PATH", str(bm25_path), raising=False
    )
    return store, bm25_path


def test_seed_retrieval_builds_both_paths(tmp_path, monkeypatch):
    """seed_retrieval() 必须把向量路与 BM25 路都建起来。"""
    from data.seed_data import seed_retrieval

    store, bm25_path = _patch_retrieval(monkeypatch, tmp_path)

    ok = seed_retrieval()
    assert ok is True, (
        "seed_retrieval() 返回 False —— 向量路与 BM25 路必须同时建成。"
        "上一次真实故障是 derive_source_name 的导入位置晚于使用点, "
        "抛 UnboundLocalError 把两路一起带走"
    )

    # ---- 向量路 ----
    ops = [c.get("op") for c in store.calls]
    # ⚠️ 2026-11-06 (8-AH): 末尾多一步 get_all —— 新增的**回读行数校验**
    #   (写入后必须验"读回来的=写出去的"), 顺序钉死为先清后灌再回读
    assert ops == ["clear", "add", "get_all"], (
        f"向量路的调用顺序/集合不对: {ops} —— "
        f"期望 clear_collection('faqs') → add_documents → get_all(回读校验)"
    )

    # ⭐⭐ 必须**先清空再灌**:
    #   向量行的定位键是 (pack_id, collection, id) ⇒ 不先清空的话,
    #   seed 的 id 是确定的(faq-0…) ⇒ 每跑一次 seed 就**撞唯一键**(或翻倍)。
    #   后果不是"多占点空间":
    #   同一批 FAQ 在检索里出现两次, RRF 给它们双倍权重, 排名被灌水 ——
    #   而 seed 打印的是"已写入 116 条", 一切看起来正常。
    clear_calls = [c for c in store.calls if c.get("op") == "clear"]
    assert clear_calls and clear_calls[0]["collection_name"] == "faqs", (
        "seed 必须先 clear_collection('faqs') —— 否则重复 seed 会让行数翻倍"
    )

    add_calls = [c for c in store.calls if c.get("op") == "add"]
    assert len(add_calls) == 1, f"向量路没被调用(调用记录: {store.calls})"
    call = add_calls[0]
    assert call["collection_name"] == "faqs", (
        f"写错了集合: {call['collection_name']} —— 检索路的向量部分读的是 "
        "faqs, 写进别的集合等于数据落在没人查的地方"
    )
    assert len(call["ids"]) > 0, "写进向量库的 FAQ 条数为 0"
    assert len(call["documents"]) == len(call["ids"]), "documents 与 ids 长度不一致"
    assert len(call["metadatas"]) == len(call["ids"]), "metadatas 与 ids 长度不一致"
    # ⭐ id 必须确定且互不重复 —— 否则 Milvus 插进去就是重复行
    assert len(set(call["ids"])) == len(call["ids"]), "向量 id 有重复"

    # ---- BM25 路 ----
    assert bm25_path.exists(), f"BM25 索引没写出来: {bm25_path}"
    from app.knowledge.retrieval.bm25 import BM25Index

    index = BM25Index.load(str(bm25_path))
    assert len(index.ids) == len(call["ids"]), (
        f"BM25 条数({len(index.ids)})与向量路条数({len(call['ids'])})不一致"
    )
    assert len(index.texts) == len(index.ids), "BM25 texts 与 ids 长度不一致"

    # ---- 引用展示名: derive_source_name 必须真的派生出非空名字 ----
    assert len(index.names) == len(index.ids), "BM25 names 与 ids 长度不一致"
    empty = [i for i, n in enumerate(index.names) if not (n or "").strip()]
    assert not empty, (
        f"{len(empty)}/{len(index.names)} 条 BM25 条目的展示名为空 —— "
        "derive_source_name 没生效, 来源面板会退化成 bm25/vector 技术标签"
    )
