"""E7 守卫: 诊断记忆入库必须**如实报告**存没存上。

背景 (方案 E7):
    store_diagnosis_to_memory 此前**无论写成功还是失败都返回 id**。
    调用方 (diagnostic.py::_store_to_memory) 拿到一个非空 id 就以为
    "记忆已入库", 而实际上向量库和图谱可能**两个都挂了**。

    症状是"诊断记忆从不积累" —— 但每一层自检都是绿的:
      · 函数不抛异常 (容错设计, 本身是**对的**)
      · 返回值有 id (看着像成功)
      · 日志只有一行 warning
    于是"跨会话记忆能力静默退化"这件事**完全无法察觉**。

    处置: 返回值给出**显式**的 chroma_stored / neo4j_stored / stored /
    errors 四个字段, 且 **id 只在真的写入成功时非空** ——
    于是"拿到 id" ⟺ "真的存上了", 调用方不必再猜。

⭐ 守卫同时钉住"容错不变": 入库失败**仍然不抛异常**
   (记忆是增强, 不是主链路 —— 主链路被它带崩才是更大的问题)。
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch


def _call():
    from app.agents.diagnostic_memory import store_diagnosis_to_memory

    return store_diagnosis_to_memory(
        question="ERR-5001 支付网关超时",
        report="## 诊断\n根因: 上游连接池耗尽",
        confidence="high",
    )


class TestWriteOutcomeIsReported:
    def test_both_fail_reports_not_stored(self):
        """两路都挂 → stored=False, id 全空, errors 有两条"""
        with patch("app.agents.diagnostic_memory.get_chroma_store") as mc, \
             patch("app.agents.diagnostic_memory.get_neo4j_driver") as mn:
            mc.side_effect = RuntimeError("向量库挂了")
            mn.side_effect = RuntimeError("图谱挂了")

            result = _call()

        assert result["stored"] is False
        assert result["chroma_stored"] is False
        assert result["neo4j_stored"] is False
        assert result["chroma_id"] == "", "写入失败却返回了 id"
        assert result["neo4j_doc_id"] == "", "写入失败却返回了 id"
        assert len(result["errors"]) == 2, f"两路失败应记两条错误: {result['errors']}"

    def test_chroma_only_failure_keeps_neo4j_id(self):
        """一路挂一路成 → 已成功的那路仍要给 id, 失败的那路不给"""
        with patch("app.agents.diagnostic_memory.get_chroma_store") as mc, \
             patch("app.agents.diagnostic_memory.get_neo4j_driver") as mn:
            mc.side_effect = RuntimeError("向量库挂了")
            mn.return_value = MagicMock()

            result = _call()

        assert result["chroma_stored"] is False
        assert result["chroma_id"] == ""
        assert result["neo4j_stored"] is True
        assert result["neo4j_doc_id"].startswith("diag_")
        assert result["stored"] is True, "至少一路成功就算 stored"
        assert any("chroma" in e for e in result["errors"])

    def test_neo4j_only_failure_keeps_chroma_id(self):
        with patch("app.agents.diagnostic_memory.get_chroma_store") as mc, \
             patch("app.agents.diagnostic_memory.get_neo4j_driver") as mn:
            mc.return_value = MagicMock()
            mn.side_effect = RuntimeError("图谱挂了")

            result = _call()

        assert result["chroma_stored"] is True
        assert result["chroma_id"].startswith("diag_")
        assert result["neo4j_stored"] is False
        assert result["neo4j_doc_id"] == ""
        assert result["stored"] is True
        assert any("neo4j" in e for e in result["errors"])

    def test_both_succeed_reports_stored_with_ids(self):
        with patch("app.agents.diagnostic_memory.get_chroma_store") as mc, \
             patch("app.agents.diagnostic_memory.get_neo4j_driver") as mn:
            mc.return_value = MagicMock()
            mn.return_value = MagicMock()

            result = _call()

        assert result["stored"] is True
        assert result["chroma_stored"] is True
        assert result["neo4j_stored"] is True
        assert result["chroma_id"].startswith("diag_")
        assert result["neo4j_doc_id"].startswith("diag_")
        assert result["errors"] == []
        assert result["confidence"] == "high"

    def test_error_message_carries_exception_type(self):
        """错误信息要能指认是哪一路、什么原因"""
        with patch("app.agents.diagnostic_memory.get_chroma_store") as mc, \
             patch("app.agents.diagnostic_memory.get_neo4j_driver") as mn:
            mc.side_effect = RuntimeError("向量库挂了")
            mn.return_value = MagicMock()

            result = _call()

        err = " ".join(result["errors"])
        assert "chroma" in err
        assert "RuntimeError" in err, f"错误信息丢了异常类型: {result['errors']}"

    def test_failure_does_not_raise(self):
        """⭐ 容错不变: 入库失败不抛异常 (记忆是增强, 不是主链路)"""
        with patch("app.agents.diagnostic_memory.get_chroma_store") as mc, \
             patch("app.agents.diagnostic_memory.get_neo4j_driver") as mn:
            mc.side_effect = RuntimeError("向量库挂了")
            mn.side_effect = RuntimeError("图谱挂了")

            result = _call()   # 不抛

        assert isinstance(result, dict)


class TestReturnShape:
    def test_all_fields_present(self):
        """字段集合固定 —— 调用方按名字取, 少一个就是 AttributeError/KeyError"""
        with patch("app.agents.diagnostic_memory.get_chroma_store") as mc, \
             patch("app.agents.diagnostic_memory.get_neo4j_driver") as mn:
            mc.return_value = MagicMock()
            mn.return_value = MagicMock()

            result = _call()

        assert set(result) == {
            "chroma_id",
            "neo4j_doc_id",
            "confidence",
            "chroma_stored",
            "neo4j_stored",
            "stored",
            "errors",
        }

    def test_errors_is_always_a_list(self):
        """errors 必须恒为 list —— 调用方会直接遍历它"""
        with patch("app.agents.diagnostic_memory.get_chroma_store") as mc, \
             patch("app.agents.diagnostic_memory.get_neo4j_driver") as mn:
            mc.return_value = MagicMock()
            mn.return_value = MagicMock()

            result = _call()

        assert isinstance(result["errors"], list)
