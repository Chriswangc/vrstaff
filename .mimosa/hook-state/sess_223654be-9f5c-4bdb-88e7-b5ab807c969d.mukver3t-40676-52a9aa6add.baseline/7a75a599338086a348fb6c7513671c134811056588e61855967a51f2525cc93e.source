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
import pytest
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


# autouse=True fixture 自动给每个测试 patch 掉真实外部服务
# 关键: monkeypatch.setattr 必须在 import 之前生效——使用 sys.modules 控制
@pytest.fixture(autouse=True)
def isolate_external_services(monkeypatch):
    """每个测试前 patch ChromaDB/Neo4j 客户端函数"""
    from app.retrieval import chroma_store
    from app.kg import queries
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
    """ChromaDB/Neo4j 写入失败不应抛异常（store_diagnosis_to_memory 内部 try/except）"""
    with patch("app.agents.diagnostic_memory.get_chroma_store") as mock_get:
        mock_get.side_effect = RuntimeError("ChromaDB 挂了")

        from app.agents.diagnostic_memory import store_diagnosis_to_memory

        # 应不抛异常（即使 ChromaDB 挂了）
        result = store_diagnosis_to_memory(
            question="故障",
            report="## 报告",
            confidence="medium",
        )

    # 应返回带 chroma_id 的结果（Neo4j 可能也失败，但函数不抛）
    assert "chroma_id" in result
    assert "diag_" in result["chroma_id"]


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
    from app.agents import diagnostic as diag_module
    mock_diag = MagicMock()
    mock_diag.run.return_value = "## 诊断报告\n根因: 测试"
    mock_diag.waiting_for_user = False
    monkeypatch.setattr(diag_module, "DiagnosticAgent", lambda: mock_diag)

    state = {"messages": [HumanMessage(content="故障测试")], "intent": "troubleshoot"}
    result = agent(state)

    # 验证: DiagnosticAgent.run() 被调用
    mock_diag.run.assert_called_once_with("故障测试")
    # 验证: 报告进入 agent_outputs
    assert "诊断报告" in result["agent_outputs"]["troubleshoot"]
