"""
================================================================
守卫: 摄取的**状态字段不许撒谎**（2026-10-22，批次 7-C）
================================================================
背景（本轮真实踩到，证据在 deliverables/engineering-assurance/
optimization-audit-2026-10-21.md §13.10）:

  离线 E2E 的 fullstack 档红了一条:
    `test_ingest_populates_graph_metadata` → status=ok 但 entity_count=0
    E2E 子进程日志: `[extractor] 单块抽取失败（跳过）: JSONDecodeError`

  两个缺口叠在一起:
    ① **产品**（app/knowledge/ingestion/extractor.py）: 单块抽取失败"跳过"是对的设计,
       但**每一块都失败**时, "全部跳过"与"文档确实没有实体"结果完全一样
       (都 0 实体 0 关系) → `ingest.py` 那个"抛异常才降级 partial"的分支
       永远不会触发 → status 留在 ok → **状态字段在撒谎**。
    ② **测试基础设施**（scripts/dev/fake_llm_server.py）: 假 LLM 只按
       **工具名**匹配剧本, 而图谱抽取是**无 tools 的普通 invoke** →
       永远命中不上 → 回纯文本 → 每块都 JSON 解析失败。

  ⭐ 只修 ① 会让 fullstack 档"变绿", 但那条用例的断言是
  `if status == "ok": 要求计数 > 0` —— status 变成 partial 就**跳过断言**,
  于是这条用例变成"图谱空着也通过"的**橡皮章**, 图谱写入路径反而没人验了。
  所以 ①② 必须一起修: ② 让离线档真的走到 status=ok + 计数>0,
  ① 保证真失败时状态诚实。

本文件守的就是这两条。

背景（切片 5 后的新契约）
----------------------------------------------------------------
向量库替身挂在 **`ingest.get_vector_store`**（模块级 import, 切片 5 从
旧的 Milvus 封装换过来）。本文件守的性质与后端无关:
"抽取全失败 ⇒ 文档 status 必须是 partial, 不许留在 ok"。
================================================================
"""

import json
from unittest.mock import MagicMock, patch

# ============================================================
# ① 产品: 抽取器对"全失败"必须给出信号
# ============================================================

def _llm_returning(text: str) -> MagicMock:
    llm = MagicMock()
    llm.invoke.return_value = MagicMock(content=text)
    return llm


def _llm_raising() -> MagicMock:
    llm = MagicMock()
    llm.invoke.side_effect = RuntimeError("LLM 不可达")
    return llm


def test_all_chunks_failed_raises_extraction_failed():
    """⭐ 全部块都抽取失败 → 必须抛 ExtractionFailed。

    不抛的后果不是"少几条实体"，而是 ingest 写 status=ok + entity_count=0 ——
    状态字段开始撒谎（见模块 docstring）。
    """
    from app.knowledge.ingestion import extractor

    with patch.object(extractor, "get_llm", return_value=_llm_raising()):
        raised = False
        try:
            extractor.extract_from_chunks(["c1", "c2", "c3"])
        except extractor.ExtractionFailed:
            raised = True
    assert raised, "全部块抽取失败却没有抛 ExtractionFailed → status 会留在 ok"


def test_all_chunks_returning_unparsable_also_raises():
    """返回的不是 JSON（LLM 给了别的东西）同样算失败，也必须抛。"""
    from app.knowledge.ingestion import extractor

    with patch.object(extractor, "get_llm", return_value=_llm_returning("这不是 JSON")):
        raised = False
        try:
            extractor.extract_from_chunks(["c1"])
        except extractor.ExtractionFailed:
            raised = True
    assert raised, "返回不可解析时没有抛 ExtractionFailed"


def test_partial_failure_does_not_raise_and_keeps_good_chunks():
    """⭐ 部分块失败**不抛**（合法降级）：其余块的产出必须保留。

    这里"合法降级"是有依据的：ingest 的既有注释写着"抽取失败 → 降级为仅向量化"，
    向量索引仍然写入 —— 只有当**一块都没成功**时，整条抽取才算没跑成。
    """
    from app.knowledge.ingestion import extractor

    good = json.dumps({
        "entities": [{"name": "网关", "label": "Product", "description": "d"}],
        "relations": [],
    })
    calls = {"n": 0}

    def _invoke(*a, **kw):
        calls["n"] += 1
        # 第一块失败，后续块成功
        if calls["n"] == 1:
            raise RuntimeError("第一块炸了")
        return MagicMock(content=good)

    llm = MagicMock()
    llm.invoke.side_effect = _invoke
    with patch.object(extractor, "get_llm", return_value=llm):
        out = extractor.extract_from_chunks(["c1", "c2"])
    assert len(out["entities"]) == 1, "部分失败时把成功块的产出也丢了"
    assert out["entities"][0]["name"] == "网关"


def test_extract_from_chunk_contract_unchanged():
    """⭐ `extract_from_chunk` 的公共契约不许变：失败返回**空结构**、不抛。

    它有 4 条既有测试依赖（tests/test_extractor.py）。
    内部改成 `_extract_one` 返回 (结果, 是否成功)，
    但对外这一层必须原样 —— 否则"逐块跳过不中断导入"的老行为就没了。
    """
    from app.knowledge.ingestion import extractor

    with patch.object(extractor, "get_llm", return_value=_llm_raising()):
        out = extractor.extract_from_chunk("c1")
    assert out == {"entities": [], "relations": []}


def test_empty_chunks_list_does_not_raise():
    """没有块可抽 → 抽取没被尝试过 → 不该报"全部失败"。"""
    from app.knowledge.ingestion import extractor

    out = extractor.extract_from_chunks([])
    assert out == {"entities": [], "relations": []}


# ============================================================
# ① 接线: 抽取抛异常 → ingest 的 status 必须是 partial
# ============================================================

def test_ingest_status_is_partial_when_extraction_fully_fails():
    """⭐ 端到端接线：真实 extractor 全失败 → 文档 status 必须是 partial。

    这条用**真实的 extract_from_chunks**（只把 LLM 换成会抛的替身），
    走完整条 run_ingest —— 只测 extractor 抛不抛是不够的：
    真正的回归形态是"extractor 抛了，但 ingest 没接住"。
    """
    from app.knowledge.chunking.base import Chunk
    from app.knowledge.ingestion import extractor, ingest

    strategy = MagicMock()
    strategy.name = "fake"
    strategy.split.return_value = [Chunk(text="c1", index=0), Chunk(text="c2", index=1)]

    mock_store = MagicMock()
    with patch.object(ingest, "parse_document", return_value="text"), \
         patch.object(ingest, "get_strategy", return_value=strategy), \
         patch.object(ingest, "get_vector_store", return_value=mock_store), \
         patch.object(ingest, "_write_to_graph"), \
         patch.object(ingest, "_rebuild_bm25"), \
         patch.object(ingest, "_update_doc") as mock_update, \
         patch.object(extractor, "get_llm", return_value=_llm_raising()), \
         patch("builtins.print"):
        ingest.run_ingest("doc_guard", "test.md", b"content")

    last = mock_update.call_args_list[-1].kwargs
    assert last.get("status") == "partial", (
        f"status 必须是 partial（抽取全失败），实际 {last.get('status')}"
    )
    assert last.get("entity_count") == 0


# ============================================================
# ② 测试基础设施: 假 LLM 必须覆盖图谱抽取这条链路
# ============================================================

def test_fake_llm_serves_extraction_json_for_extraction_prompt():
    """⭐ 假 LLM 遇到抽取提示词必须回**可解析的抽取 JSON**。

    不覆盖的后果：离线 fullstack 档那条用例会走"status=partial"的降级分支，
    断言里的 `if status == "ok"` 被跳过 → 变成橡皮章，
    图谱写入路径从此没人验 —— 而这正是本条守卫存在的意义。
    """
    from app.knowledge.ingestion.extractor import EXTRACT_SYSTEM_PROMPT
    from scripts.dev.fake_llm_server import (
        _derive_reply,
        default_text_replies,
    )

    body = {
        "messages": [
            {"role": "system", "content": EXTRACT_SYSTEM_PROMPT},
            {"role": "user", "content": "## 待抽取文本\n\n运维平台由运维中心维护。"},
        ],
    }
    text = _derive_reply(body, default_text_replies())
    parsed = json.loads(text)  # 解析失败 = 没回抽取 JSON
    assert parsed["entities"], "抽取剧本必须给出实体"
    assert parsed["relations"], "抽取剧本必须给出关系"


def test_fake_llm_extraction_marker_comes_from_product_prompt():
    """⭐ 剧本的特征串必须**取自产品常量**，不许手抄。

    手抄的产品字符串一改，假 LLM 就静默失配 →
    症状是"抽取零产出"，看起来像产品坏了，实际是测试基础设施过期。

    ⚠️ 这里断言的是**相等**而不是"是子串"：
    只验子串的话，手抄一个前缀照样通过（实测变异验红时就是这么漏的 ——
    "你是知识图谱构建专家" 正是产品首行的前缀），
    而"取自产品常量"这条纪律恰恰是防**未来**失配的。
    哪天产品改了首行、推导方式也要跟着改，这条守卫会红 —— 那正是它该做的。
    """
    from app.knowledge.ingestion.extractor import EXTRACT_SYSTEM_PROMPT
    from scripts.dev.fake_llm_server import _extraction_marker, default_text_replies

    marker = _extraction_marker()
    assert marker, "抽取特征串不能为空"
    assert marker == EXTRACT_SYSTEM_PROMPT.splitlines()[0].strip(), (
        "特征串必须**取自**产品提示词的首行（手抄的字符串在产品提示词一改就会静默失配）"
    )
    assert any(r.marker == marker for r in default_text_replies())


def test_fake_llm_extraction_entities_use_schema_labels():
    """⭐ 剧本里的标签/关系必须落在 schema 白名单内。

    `extractor._validate` 会把不认识的标签**丢掉**、关系降级为 RELATES_TO ——
    剧本里写错就等于"抽取产出为空"，症状又回到"产品坏了"。
    """
    from app.knowledge.kg.schema import ALL_NODE_LABELS, ALL_RELATION_TYPES
    from scripts.dev.fake_llm_server import _FAKE_EXTRACTION_JSON

    parsed = json.loads(_FAKE_EXTRACTION_JSON)
    for ent in parsed["entities"]:
        assert ent["label"] in ALL_NODE_LABELS, f"非法标签: {ent['label']}"
    for rel in parsed["relations"]:
        assert rel["type"] in ALL_RELATION_TYPES, f"非法关系: {rel['type']}"


# ============================================================
# ② 服务端接线: 提示词剧本必须真的被用上（阻塞 + 流式两条路径）
# ============================================================

def _post_fake(srv, payload: dict) -> str:
    """打假 LLM, 返回**正文**（流式则拼回 SSE 分片）。"""
    import urllib.request

    req = urllib.request.Request(
        f"{srv.base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer x"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read().decode("utf-8")
    if not payload.get("stream"):
        body = json.loads(raw)
        return body["choices"][0]["message"]["content"] or ""
    # SSE: 拼 content 增量
    parts = []
    for line in raw.splitlines():
        if not line.startswith("data: "):
            continue
        chunk_text = line[len("data: "):].strip()
        if chunk_text == "[DONE]":
            break
        try:
            chunk = json.loads(chunk_text)
        except json.JSONDecodeError:
            continue
        for choice in chunk.get("choices") or []:
            content = (choice.get("delta") or {}).get("content")
            if content:
                parts.append(content)
    return "".join(parts)


def test_fake_llm_server_serves_extraction_json_on_both_paths():
    """⭐ 服务端**真的**用上了提示词剧本 —— 阻塞与流式两条路径都要验。

    ⚠️ 为什么必须两条都验：`ChatOpenAI(streaming=True)` 的 `invoke()` 走的是
    **流式**请求路径，而阻塞是另一条构造分支 —— 只测其中一条，
    另一条被改坏时无人察觉（症状：抽取零产出，看起来像产品坏了）。
    而 fullstack 档是"❌ 只跑本机"（不进 CI）→ 这里必须自己守住。
    """
    from app.knowledge.ingestion.extractor import EXTRACT_SYSTEM_PROMPT
    from scripts.dev.fake_llm_server import FakeLLMServer

    payload = {
        "model": "fake-llm-e2e",
        "messages": [
            {"role": "system", "content": EXTRACT_SYSTEM_PROMPT},
            {"role": "user", "content": "## 待抽取文本\n\n运维平台由运维中心维护。"},
        ],
    }
    srv = FakeLLMServer().start()
    try:
        blocking = _post_fake(srv, {**payload, "stream": False})
        streaming = _post_fake(srv, {**payload, "stream": True})
    finally:
        srv.stop()

    for name, text in (("阻塞", blocking), ("流式", streaming)):
        parsed = json.loads(text)  # 不是抽取 JSON = 服务端没走剧本
        assert parsed.get("entities"), f"{name}路径没有回抽取实体"


def test_real_extractor_against_fake_llm_server_produces_entities(monkeypatch):
    """⭐ 最高保真的一条：真实 extractor + 真实 LLM 客户端 + 假 LLM 服务端 → 抽得出实体。

    前面的守卫都绕开了"真实客户端"这一层；这一条不绕：
    `get_llm()` 造的是 `ChatOpenAI(streaming=True)`，它怎么发请求、
    假 LLM 怎么回、extractor 怎么解析 —— 全链路一起验。
    """
    from app.knowledge.ingestion import extractor
    from app.utils import llm as llm_mod
    from scripts.dev.fake_llm_server import FakeLLMServer

    srv = FakeLLMServer().start()
    try:
        monkeypatch.setattr(llm_mod.settings, "LLM_PROVIDER", "openai", raising=False)
        monkeypatch.setattr(llm_mod.settings, "LLM_BASE_URL", srv.base_url, raising=False)
        monkeypatch.setattr(llm_mod.settings, "LLM_API_KEY", "sk-fake-guard", raising=False)
        monkeypatch.setattr(llm_mod.settings, "LLM_MODEL", "fake-llm-e2e", raising=False)
        out = extractor.extract_from_chunks(["运维平台 ZK1 由 运维中心 负责维护。"])
    finally:
        srv.stop()

    assert out["entities"], "真实 extractor 经假 LLM 没能抽出实体"
    assert out["relations"], "真实 extractor 经假 LLM 没能抽出关系"
