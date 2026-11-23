"""
============================================================
模块名: tests/agents/test_hitl_observability_guard.py
作用: 「证据不可信而改走取证」「取证预算超限」必须各打**一行** warning，
      且那行里**不许**出现用户内容，也不许含 safety 的转人工关键词
===============================================================

⭐⭐ 守的是什么:

  此前这两件事实**只存在于返回值里**:
    · 「本次因证据不可信而没直答、改去取证」—— 生产日志里看不见;
    · 「取证预算超限（哪种超限？限额多少？）」—— 生产日志里看不见
      （终端态文案只给用户看，运维分不清"慢"与"挂死"）。
  ⇒ 补两行 warning。但日志会被采集进监控系统并长期留存 ⇒
    **带用户内容的日志等于开了第二个用户数据出口**（PII 一旦进日志就很难
    真清干净）⇒ 文案必须**只许**写证据类别 / 故障路径名 / 限额值 / kind。

断言纪律:
  1. 断言落在**效果**（日志里有没有那行 / 那行里有没有/没有什么），
     不是"调用了某个函数"。
  2. ⚠️ **反向断言同样重要**: 健康证据时**不许**打那行 warning
     （否则就是往所有正常请求上撒怀疑）。
  3. 文案只有一份 ⇒ 源文件扫描钉住（不许各调用点各抄一遍）。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage


@pytest.fixture(autouse=True)
def _no_extension_sources():
    """本文件不需要真扩展源（MCP）——
    导入 app.graph.supervisor 会拉起 6 个 MCP stdio 子进程（每个 ~1.7s）。
    ⚠️ 不加这道闸门，tests/conftest.py 的 mcp_guard 会直接判本文件红。
    """
    from tests._hermetic import no_extensions

    with no_extensions():
        yield


# ============================================================
# 夹具: 两种检索返回值
# ============================================================


def _healthy() -> dict:
    """检索健康 + 有命中（语义路活着, 命中来自语义路）。"""
    return {
        "merged": [{"source": "vector", "content": "服务启动失败的处置手册"}],
        "has_results": True,
        "is_high_risk": False,
        "context_text": "[1] (vector) 服务启动失败的处置手册",
        "vector_results": [{"content": "服务启动失败的处置手册"}],
        "bm25_results": [],
        "graph_results": [],
        "failed_paths": [],
        "reranked": False,
    }


def _unreliable() -> dict:
    """⭐ 检索**半残**: 语义路故障, 只剩 BM25 词面命中。"""
    return {
        "merged": [{"source": "bm25", "content": "工单分类: 故障类(系统报错/服务异常)"}],
        "has_results": True,
        "is_high_risk": False,
        "context_text": "[1] (bm25) 工单分类: 故障类(系统报错/服务异常)",
        "vector_results": [],
        "bm25_results": [{"content": "工单分类: 故障类(系统报错/服务异常)"}],
        "graph_results": [],
        "failed_paths": ["vector"],
        "reranked": False,
    }


#: ⭐ 哨兵文本：证明日志里**没有**用户内容。
_USER_SENTINEL = "SENTINEL_USER_TEXT_ZZ9"
_DOC_SENTINEL = "SENTINEL_DOC_CONTENT_ZZ9"


# ============================================================
# ① 日志行 · 证据不可信而改走取证
# ============================================================


def _run_troubleshoot(monkeypatch, retrieval: dict, question: str = "服务启动报错 500"):
    """跑一次排障 agent（检索被替身），返回节点输出。"""
    from app.agents.troubleshoot import TroubleshootingAgent

    monkeypatch.setattr(
        "app.agents.troubleshoot.grounded_retrieve", lambda **kw: retrieval
    )
    agent = TroubleshootingAgent()
    state = {
        "messages": [HumanMessage(content=question)],
        "intent": "troubleshoot",
    }
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            agent,
            "_diagnose_with_agent",
            lambda st: ("## 需要补充信息\n请补充日志", True),
        )
        out = agent(state)
    return out


class TestEvidenceUnreliableLogLine:
    def test_unreliable_evidence_logs_one_warning_with_key_fields(self, monkeypatch, caplog):
        """⭐⭐ 证据不可信而改走取证 ⇒ 必须打**一行** warning，且带关键字段。"""
        caplog.set_level("WARNING")
        out = _run_troubleshoot(monkeypatch, _unreliable())

        # 先确认它确实走了"取证"分支（否则这行日志没有意义）
        assert "diagnostic_pending" in out, "前提不成立: 没走取证分支"

        hits = [r for r in caplog.records if "evidence=unreliable" in r.getMessage()]
        assert len(hits) == 1, f"应有且仅有一行证据不可信的 warning, 实得 {len(hits)}: {hits}"
        msg = hits[0].getMessage()
        assert "failed_paths=vector" in msg, f"warning 缺故障路径名: {msg!r}"
        assert hits[0].levelname == "WARNING", f"级别不对: {hits[0].levelname}"

    def test_log_line_contains_no_user_content(self, monkeypatch, caplog):
        """⭐⭐⭐ 那行日志里**不许**出现用户输入 / 检索到的文档内容。

        ⚠️ 这是本组最要紧的一条: 日志会被采集进监控系统并长期留存，
        带用户内容的日志等于开了第二个用户数据出口。
        """
        caplog.set_level("WARNING")
        retrieval = _unreliable()
        # ⚠️ 哨兵要放**两处**：命中内容与拼装出来的上下文 ——
        #   真实情况下文档内容同时出现在这两处（context_text 由 merged 拼装），
        #   只放一处的话，"日志里带上下文"这种退化反而抓不到。
        retrieval["merged"] = [{"source": "bm25", "content": f"工单分类 {_DOC_SENTINEL}"}]
        retrieval["context_text"] = f"[1] (bm25) 工单分类 {_DOC_SENTINEL}"
        _run_troubleshoot(monkeypatch, retrieval, question=f"服务报错 {_USER_SENTINEL}")

        text = "\n".join(r.getMessage() for r in caplog.records)
        assert _USER_SENTINEL not in text, "日志里出现了用户输入"
        assert _DOC_SENTINEL not in text, "日志里出现了检索到的文档内容"

    def test_log_line_has_no_safety_transfer_keywords(self, monkeypatch, caplog):
        """⭐⭐ 那行日志不许含 safety 的转人工关键词 ——
        否则运维在日志里搜"未找到"会看到一堆假转人工信号。"""
        from app.agents.safety import TRANSFER_KEYWORDS

        caplog.set_level("WARNING")
        _run_troubleshoot(monkeypatch, _unreliable())
        text = "\n".join(r.getMessage() for r in caplog.records)
        hits = [kw for kw in TRANSFER_KEYWORDS if kw in text]
        assert not hits, f"日志含转人工关键词 {hits}: {text!r}"

    def test_healthy_evidence_does_not_log_the_warning(self, monkeypatch, caplog):
        """⚠️ 反向断言: 检索健康时**不许**打那行 warning
        （否则就是往所有正常请求上撒怀疑）。"""
        caplog.set_level("WARNING")
        _run_troubleshoot(monkeypatch, _healthy())
        text = "\n".join(r.getMessage() for r in caplog.records)
        assert "evidence=unreliable" not in text, f"健康证据也打了降级 warning: {text!r}"

    def test_log_text_lives_only_in_the_truth_module(self):
        """⭐ 文案只有一份 —— 源文件扫描钉住（不许各调用点各抄一遍）。"""
        for target in (
            "app/agents/troubleshoot.py",
            "app/agents/diagnostic.py",
            "app/agents/employees.py",
            "app/agents/knowledge.py",
        ):
            text = _read_app(target)
            assert "evidence=unreliable" not in text, (
                f"{target} 里抄了第二份证据日志文案"
            )


# ============================================================
# ① 日志行 · 预算超限
# ============================================================


class TestBudgetExceededLogLine:
    def _fire(self, monkeypatch, caplog, kind: str, limit: float):
        from app.agents.diagnostic import DiagnosticAgent
        from app.agents.diagnostic_budget import DiagnosticBudgetExceeded

        caplog.set_level("WARNING")
        agent = DiagnosticAgent()
        exc = DiagnosticBudgetExceeded(kind, limit=limit, detail="内部标签")
        agent._handle_budget_exceeded(exc)
        return [r for r in caplog.records if "预算超限" in r.getMessage()]

    def test_budget_warning_has_kind_and_limit(self, monkeypatch, caplog):
        """⭐⭐ 预算超限 ⇒ 一行 warning，带 kind 与限额值。"""
        hits = self._fire(monkeypatch, caplog, "round", 30.0)
        assert len(hits) == 1, f"应有一行预算超限 warning, 实得 {len(hits)}"
        msg = hits[0].getMessage()
        assert "kind=round" in msg, f"缺 kind: {msg!r}"
        assert "limit=30" in msg, f"缺限额值: {msg!r}"
        assert hits[0].levelname == "WARNING"

    def test_three_kinds_are_distinguishable(self, monkeypatch, caplog):
        """⭐⭐ 三种 kind 必须一眼能分开（处置完全不同）。"""
        kinds = {"rounds": 8.0, "round": 30.0, "total": 75.0}
        seen = {}
        for kind, limit in kinds.items():
            caplog.clear()
            hits = self._fire(monkeypatch, caplog, kind, limit)
            assert len(hits) == 1, f"{kind} 应有一行 warning, 实得 {len(hits)}"
            msg = hits[0].getMessage()
            assert f"kind={kind}" in msg, f"{kind} 的 kind 不对: {msg!r}"
            seen[kind] = msg
        assert len(set(seen.values())) == 3, f"三种 kind 的文案没有分开: {seen}"

    def test_budget_warning_contains_no_user_content(self, monkeypatch, caplog):
        """⭐⭐⭐ 那行日志里**不许**出现用户输入 / 答案正文。"""
        caplog.set_level("WARNING")
        from app.agents.diagnostic import DiagnosticAgent
        from app.agents.diagnostic_budget import DiagnosticBudgetExceeded

        agent = DiagnosticAgent()
        agent._memory_text = f"用户原始问题 {_USER_SENTINEL}"
        exc = DiagnosticBudgetExceeded("round", limit=30.0, detail=f"工具 {_USER_SENTINEL}")
        agent._handle_budget_exceeded(exc)
        text = "\n".join(r.getMessage() for r in caplog.records)
        assert _USER_SENTINEL not in text, "日志里出现了用户内容"

    def test_budget_warning_has_no_safety_transfer_keywords(self, monkeypatch, caplog):
        """⭐⭐ 不许含 safety 的转人工关键词。"""
        from app.agents.safety import TRANSFER_KEYWORDS

        hits = self._fire(monkeypatch, caplog, "total", 75.0)
        text = "\n".join(r.getMessage() for r in hits)
        bad = [kw for kw in TRANSFER_KEYWORDS if kw in text]
        assert not bad, f"日志含转人工关键词 {bad}: {text!r}"

    def test_budget_log_text_lives_only_in_the_budget_module(self):
        """⭐ 文案只有一份。

        ⚠️ 扫的是**日志前缀**（`[diagnostic-budget]`）而不是"预算超限"这个词 ——
          后者也会出现在解释性注释里（那是解释，不是抄文案）。
        """
        for target in (
            "app/agents/diagnostic.py",
            "app/agents/troubleshoot.py",
            "app/agents/employees.py",
        ):
            text = _read_app(target)
            assert "[diagnostic-budget]" not in text, (
                f"{target} 里抄了第二份预算超限日志文案"
            )


def _read_app(rel: str) -> str:
    import app as app_pkg

    root = Path(app_pkg.__file__).resolve().parents[1]
    return (root / rel).read_text(encoding="utf-8")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
