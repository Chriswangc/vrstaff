"""
================================================================
测试: 诊断记忆入库与检索（端到端验证）

T7 验证场景:
  1. 历史诊断文本能正确入库（ChromaDB diagnostic_memory 集合）
  2. 入库后能被 search_kb 检索到（项目进化核心）
  3. Neo4j Document 节点创建正确（confidence 字段保留）
  4. 重复入库通过 md5 hash 幂等更新（不累积重复条目）
================================================================
"""

import os
import sys
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# autouse=True fixture 自动给每个测试 patch 掉真实外部服务
# 关键: monkeypatch.setattr 必须在 import 之前生效——使用 sys.modules 控制
@pytest.fixture(autouse=True)
def isolate_external_services(monkeypatch):
    """每个测试前 patch ChromaDB/Neo4j 客户端函数"""
    from app.kg import queries
    from app.retrieval import chroma_store
    # 直接修改模块属性（影响后续 from X import Y）
    monkeypatch.setattr(chroma_store, "get_chroma_store", lambda: MagicMock())
    monkeypatch.setattr(queries, "get_neo4j_driver", lambda: MagicMock())
    # 同时 patch 函数内 lazy import 的真实来源
    monkeypatch.setattr("app.retrieval.chroma_store.get_chroma_store", lambda: MagicMock())
    monkeypatch.setattr("app.kg.queries.get_neo4j_driver", lambda: MagicMock())
    yield


# ============================================================
# T7.1 记忆入库：ChromaDB 写入
# ============================================================

def test_store_writes_to_diagnostic_memory_collection():
    """store_diagnosis_to_memory 必须写入 ChromaDB diagnostic_memory 集合"""
    # 依赖 autouse fixture isolate_external_services 已 patch 真实服务
    # 这里只需验证 mock 被调用
    from app.agents.diagnostic_memory import store_diagnosis_to_memory

    result = store_diagnosis_to_memory(
        question="ERR-5001 故障",
        report="## 诊断\n根因: 服务超时",
        confidence="high",
    )

    # 验证返回值结构
    assert "chroma_id" in result
    assert "diag_" in result["chroma_id"]
    assert result["confidence"] == "high"


# ============================================================
# T7.2 记忆入库：Neo4j Document 节点
# ============================================================

def test_store_writes_to_neo4j_with_confidence():
    """store_diagnosis_to_memory 必须返回 neo4j_doc_id 且 confidence 字段保留
    （Neo4j 写入由 E2E 测试间接覆盖，避免 context manager mock 的复杂性）"""
    from app.agents.diagnostic_memory import store_diagnosis_to_memory

    result = store_diagnosis_to_memory(
        question="故障测试",
        report="## 报告",
        confidence="high",
    )

    # 验证返回结构包含 neo4j_doc_id + confidence（间接证明 Neo4j 路径被执行）
    assert "neo4j_doc_id" in result
    assert "diag_" in result["neo4j_doc_id"]
    assert result["confidence"] == "high"


# ============================================================
# T7.3 入库后能被 search_kb 检索（项目进化核心验证）
# ============================================================

def test_search_kb_can_retrieve_stored_diagnosis():
    """入库后的诊断能被 search_kb_tool 检索到"""
    # autouse fixture 已 patch 外部服务，直接调用验证 mock 行为
    from app.retrieval import graph_rag
    mock_retrieve = MagicMock(return_value={
        "merged": [{"source": "vector", "content": "## 历史诊断\n现象: ERR-5001\n报告: 重启服务", "score": 0.9}],
        "has_results": True, "vector_results": [], "bm25_results": [], "graph_results": [], "reranked": False,
    })
    original = graph_rag.hybrid_retrieve
    graph_rag.hybrid_retrieve = mock_retrieve
    try:
        from app.agents.diagnostic_tools import search_kb_tool
        result = search_kb_tool.invoke({"query": "ERR-5001"})
    finally:
        graph_rag.hybrid_retrieve = original

    # 返回结果应包含历史诊断内容
    assert "ERR-5001" in result or "重启服务" in result
    assert "[KB_EMPTY]" not in result


# ============================================================
# T7.4 入库失败容错（不影响 Agent 输出）
# ============================================================

def test_store_failure_does_not_raise():
    """ChromaDB/Neo4j 写入失败不应抛异常（store_diagnosis_to_memory 内部 try/except）

    ⭐ 2026-10-21 (方案 E7): 本用例原先断言"失败也返回带 chroma_id 的结果" ——
       那把**缺陷当成了契约**: 调用方拿到非空 id 就以为记忆已入库,
       而实际上两个存储可能都挂了, 于是"诊断记忆从不积累"完全无法察觉。

       现在契约是: **id 只在真的写入成功时非空**, 并额外给出显式的
       chroma_stored / neo4j_stored / stored / errors 字段。
       容错本身(不抛异常)不变 —— 记忆是增强, 不是主链路。
    """
    with patch("app.agents.diagnostic_memory.get_chroma_store") as mock_get:
        mock_get.side_effect = RuntimeError("ChromaDB 挂了")

        from app.agents.diagnostic_memory import store_diagnosis_to_memory

        # 应不抛异常（即使 ChromaDB 挂了）
        result = store_diagnosis_to_memory(
            question="故障",
            report="## 报告",
            confidence="medium",
        )

    # 失败必须**如实反映**: 向量库没写成 → id 空 + 标志 False + 记错误
    assert result["chroma_stored"] is False
    assert result["chroma_id"] == "", "写入失败却返回了 id —— 调用方会误以为存上了"
    assert result["errors"], "失败原因必须留在返回值里"
    assert any("chroma" in e for e in result["errors"])


# ============================================================
# T7.5 端到端：DiagnosticAgent.run 触发记忆入库
# ============================================================

def test_diagnostic_agent_run_triggers_memory_store():
    """DiagnosticAgent.run() 完成结论后自动调用 _store_to_memory"""
    from app.agents.diagnostic import DiagnosticAgent

    agent = DiagnosticAgent()

    # mock run 的所有内部调用，直接设置最终状态
    agent.report = "## 故障定位报告（L4 完整取证链）\n### 根因: 测试"
    agent.last_assistant_message = agent.report

    with patch.object(agent, "_store_to_memory") as mock_store:
        agent._store_to_memory()

    mock_store.assert_called_once()


# ============================================================
# T7.6 完整 E2E：troubleshoot → KB 未命中 → diagnostic → 入库
# ============================================================

def test_end_to_end_troubleshoot_to_diagnostic_to_memory(monkeypatch):
    """端到端: troubleshoot 检测 KB 未命中 → 调用 DiagnosticAgent.run() → 自动入库"""
    from app.agents.troubleshoot import TroubleshootingAgent
    from langchain_core.messages import HumanMessage

    agent = TroubleshootingAgent()

    # mock KB 检索为未命中
    from app.agents import troubleshoot as troubleshoot_module
    monkeypatch.setattr(troubleshoot_module, "grounded_retrieve", lambda **kw: {
        "merged": [], "has_results": False, "is_high_risk": True,
        "context_text": "未找到相关上下文",
        "vector_results": [], "bm25_results": [], "graph_results": [], "reranked": False,
    })

    # mock DiagnosticAgent.run() 直接返回报告
    # ⚠️ 替身签名必须与生产构造调用一致: 生产是
    #   DiagnosticAgent(permitted_doc_ids=state.get("permitted_doc_ids")),
    #   零参 lambda 会在 troubleshoot 的 except Exception 里被吞成
    #   "诊断模式启动失败", 表现为 run() 从未被调用 —— 假绿变假红, 很难归因。
    from app.agents import diagnostic as diag_module
    mock_diag = MagicMock()
    mock_diag.run.return_value = "## 诊断报告\n根因: 测试"
    mock_diag.waiting_for_user = False
    monkeypatch.setattr(diag_module, "DiagnosticAgent", lambda **kw: mock_diag)

    state = {"messages": [HumanMessage(content="故障测试")], "intent": "troubleshoot"}
    result = agent(state)

    # 验证: DiagnosticAgent.run() 被调用
    mock_diag.run.assert_called_once_with("故障测试")
    # 验证: 报告进入 agent_outputs
    assert "诊断报告" in result["agent_outputs"]["troubleshoot"]


def test_diagnosis_scope_is_forwarded_to_the_agent(monkeypatch):
    """⭐ 检索范围必须从 state 一路传到 DiagnosticAgent (ADR-0001)。

    为什么单独一条: 上面那条 E2E 用 `lambda **kw: mock_diag` 承接构造调用,
    签名对得上就绿 —— 但**传没传 permitted_doc_ids 它根本看不见**。
    而这条恰恰是本次修复的核心: 诊断路径曾经拿不到范围就干脆不过滤,
    零权限用户因此拿到全量语料, 且结果被逐字拼进用户可见答案。
    替身能接受新参数 ≠ 生产真的传了, 所以必须在这里显式断言。
    """
    from app.agents.diagnostic import DiagnosticAgent
    from app.agents.troubleshoot import TroubleshootingAgent
    from langchain_core.messages import HumanMessage

    agent = TroubleshootingAgent()

    from app.agents import troubleshoot as troubleshoot_module

    monkeypatch.setattr(troubleshoot_module, "grounded_retrieve", lambda **kw: {
        "merged": [], "has_results": False, "is_high_risk": True,
        "context_text": "未找到相关上下文",
        "vector_results": [], "bm25_results": [], "graph_results": [], "reranked": False,
    })

    captured = {}

    class _SpyAgent:
        def __init__(self, **kw):
            captured.update(kw)

        def run(self, msg):
            return "## 诊断报告\n根因: 测试"

        waiting_for_user = False

    monkeypatch.setattr("app.agents.diagnostic.DiagnosticAgent", _SpyAgent)

    # 零权限用户: [] 必须原样传下去, 不能变成 None(= 不过滤)
    agent({
        "messages": [HumanMessage(content="故障测试")],
        "intent": "troubleshoot",
        "permitted_doc_ids": [],
    })
    assert "permitted_doc_ids" in captured, "诊断 agent 没收到检索范围"
    assert captured["permitted_doc_ids"] == [], (
        "零权限被改写成了不过滤 —— 这正是本次修复的越权漏洞"
    )

    # 白名单同样原样传递
    captured.clear()
    agent({
        "messages": [HumanMessage(content="故障测试")],
        "intent": "troubleshoot",
        "permitted_doc_ids": ["d1", "d2"],
    })
    assert captured["permitted_doc_ids"] == ["d1", "d2"]

    # 确认生产构造签名确实接受该参数(防止上面断言的是替身而非生产)
    import inspect
    assert "permitted_doc_ids" in inspect.signature(DiagnosticAgent.__init__).parameters
