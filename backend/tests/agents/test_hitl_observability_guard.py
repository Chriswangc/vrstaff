"""
============================================================
模块名: tests/agents/test_hitl_observability_guard.py
作用: ①「证据不可信而改走取证」「取证预算超限」必须各打**一行** warning，
        且那行里**不许**出现用户内容，也不许含 safety 的转人工关键词;
      ②「检索证据态」的 E2E 注入点：默认不生效 / 指定态生效 / 非法态不生效,
        且**不许绕过判据逻辑**、**不许被客户端单靠请求头强制打开**。
===============================================================

⭐⭐ 守的是什么:

  【① 日志行】此前这两件事实**只存在于返回值里**:
    · 「本次因证据不可信而没直答、改去取证」—— 生产日志里看不见;
    · 「取证预算超限（哪种超限？限额多少？）」—— 生产日志里看不见
      （终端态文案只给用户看，运维分不清"慢"与"挂死"）。
  ⇒ 补两行 warning。但日志会被采集进监控系统并长期留存 ⇒
    **带用户内容的日志等于开了第二个用户数据出口**（PII 一旦进日志就很难
    真清干净）⇒ 文案必须**只许**写证据类别 / 故障路径名 / 限额值 / kind。

  【② 注入点】隔离后端不挂嵌入模型 ⇒ 语义向量路恒故障 ⇒
    「检索健康态」在隔离环境里**造不出来** ⇒
    「健康态不许出现那句弱证据说明」这条契约的**浏览器端反证**一直做不了。
  ⇒ 加一个**仅 E2E 生效**的注入点。但它有三条硬边界:
    · 只在**环境变量显式设置**时生效 ⇒ 默认与生产 profile 逐字等价;
    · 只替换 `classify_retrieval_evidence` 的**输入** ⇒ 判据逻辑照常跑
      （不许出现"直接返回指定状态"的旁路）;
    · 请求级通道（请求头）**必须**由进程级模式显式打开 ⇒ 客户端不能靠
      单发一个头就把"检索半残"洗成"健康"。

断言纪律:
  1. 断言落在**效果**（日志里有没有那行 / 那行里有没有/没有什么 / 注入到底
     有没有生效），不是"调用了某个函数"。
  2. ⚠️ **反向断言同样重要**: 健康证据时**不许**打那行 warning
     （否则就是往所有正常请求上撒怀疑）。
  3. 文案只有一份 ⇒ 源文件扫描钉住（不许各调用点各抄一遍）。
"""

from __future__ import annotations

import types
from pathlib import Path

import pytest
from app.agents.evidence_injection import (
    ENV_VAR,
    HEADER_NAME,
    LOG_PREFIX,
    MODE_REQUEST,
    STATE_HEALTHY,
    STATE_KEY,
    STATE_NONE,
    STATE_UNRELIABLE,
    VALID_STATES,
    apply_evidence_override,
    resolve_evidence_override,
)
from app.agents.retrieval_truth import (
    EVIDENCE_HEALTHY,
    EVIDENCE_NONE,
    EVIDENCE_UNRELIABLE,
    classify_retrieval_evidence,
)
from langchain_core.messages import AIMessage, HumanMessage


@pytest.fixture(autouse=True)
def _no_e2e_evidence_injection(monkeypatch):
    """⭐ 默认把注入点的环境变量**拿掉** ——
    否则机器上残留一个 E2E 变量就会让整份守卫的行为随环境漂移
    （"默认不生效"这条守卫本身也会跟着漂）。
    """
    monkeypatch.delenv(ENV_VAR, raising=False)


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
    """跑一次排障 agent（检索被替身），返回节点输出。

    ⚠️⚠️ **LLM 必须被替身**（2026-12-06 实测修的真缺陷）:
      「证据健康 ⇒ 直接作答」这条分支会走 `chat_invoke` ⇒ **真打 LLM**。
      ⇒ 本守卫原本**依赖真实模型与真实额度** ⇒ 额度用尽时全量跑直接 429 变红
      （症状与「守卫写错了」完全一样）⇒ 单独跑时绿、全量跑时红。

      ⇒ 现在把 `get_llm` 与 `chat_invoke` 都替掉（同款做法见
      `tests/agents/test_retrieval_truth_guard.py`）⇒ 本守卫**离线**、确定。
    """
    from app.agents.troubleshoot import TroubleshootingAgent

    monkeypatch.setattr(
        "app.agents.troubleshoot.grounded_retrieve", lambda **kw: retrieval
    )
    # ⚠️ 替身必须**同时**覆盖两个入口: `get_llm` 造模型、`chat_invoke` 真的调它。
    #   只替一个的话，另一条路仍会打到真实 API。
    monkeypatch.setattr("app.agents.troubleshoot.get_llm", lambda **kw: None)
    monkeypatch.setattr(
        "app.agents.troubleshoot.chat_invoke",
        lambda *a, **kw: AIMessage(content="直答内容"),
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


# ============================================================
# ② 检索证据态注入点（**仅 E2E**）
# ============================================================


class TestEvidenceInjection:
    # ---------- a. 默认不生效 + 返回同一对象（生产逐字等价） ----------

    def test_default_is_inert_and_returns_the_same_object(self):
        """⭐⭐ 默认（不设环境变量）⇒ 注入关闭，且**返回的就是传进来的那个对象**。

        这是"默认配置与生产 profile 下逐字等价"的最强证明:
        返回原对象（不是副本）⇒ 调用方拿到的东西与加这个注入点之前**逐字相同**。
        """
        payload = _unreliable()
        override = resolve_evidence_override({})
        assert override is None, "默认不该有注入档位"
        out = apply_evidence_override(payload, override, port="grounded")
        assert out is payload, "默认路径改了检索结果 ⇒ 与生产不等价"
        assert classify_retrieval_evidence(out) == EVIDENCE_UNRELIABLE

    # ---------- b. 非法取值：不生效（不许猜一个档位） ----------

    def test_invalid_env_value_turns_injection_off(self, monkeypatch, caplog):
        """⭐⭐ 非法取值 ⇒ 注入**不生效** + 一条 WARN（不许悄悄猜一个档位）。

        ⚠️ 悄悄猜一个档位 = 用"unreliable"去跑一条"健康态"的断言 ⇒ 假绿。
        """
        caplog.set_level("WARNING")
        monkeypatch.setenv(ENV_VAR, "healthyish")
        assert resolve_evidence_override({}) is None, "非法取值竟猜出了一个档位"
        warns = [r.getMessage() for r in caplog.records if LOG_PREFIX in r.getMessage()]
        assert warns, "非法取值必须留一条痕迹（否则没人知道旋钮写错了）"
        assert "healthyish" in warns[0], f"告警没点名非法取值: {warns[0]!r}"

    def test_empty_env_value_turns_injection_off(self, monkeypatch):
        """空串 ⇒ 同样不生效（不是"三个档位之一"）。"""
        monkeypatch.setenv(ENV_VAR, "")
        assert resolve_evidence_override({}) is None

    # ---------- c. 三档各自得到正确判据结论 ----------

    @pytest.mark.parametrize(
        "state,expected",
        [
            (STATE_HEALTHY, EVIDENCE_HEALTHY),
            (STATE_NONE, EVIDENCE_NONE),
            (STATE_UNRELIABLE, EVIDENCE_UNRELIABLE),
        ],
    )
    def test_each_state_reaches_the_right_verdict(self, monkeypatch, state, expected):
        """⭐⭐ 三档各自得到正确的判据结论。"""
        monkeypatch.setenv(ENV_VAR, state)
        override = resolve_evidence_override({})
        out = apply_evidence_override(_unreliable(), override, port="grounded")
        assert classify_retrieval_evidence(out) == expected, (
            f"指定 {state} 但判据得出 {classify_retrieval_evidence(out)}"
        )

    def test_healthy_state_does_not_fabricate_hits(self, monkeypatch):
        """⭐ healthy 档**不许伪造命中**：只把"语义路故障"这个标记摘掉。

        ⚠️ 伪造命中 = 拿假事实骗测试（判据看到的是假的那份）。
        """
        monkeypatch.setenv(ENV_VAR, STATE_HEALTHY)
        out = apply_evidence_override(_unreliable(), resolve_evidence_override({}))
        assert out["merged"] == _unreliable()["merged"], "healthy 档改了命中内容"
        assert out["context_text"] == _unreliable()["context_text"], "healthy 档改了上下文"
        assert "vector" not in (out["failed_paths"] or []), "healthy 档没摘掉语义路故障标记"

    def test_unreliable_state_needs_a_weak_path_hit(self, monkeypatch, caplog):
        """⭐ unreliable 档：没有弱路命中 ⇒ **不生效** + 告警（不许合成假弱证据）。"""
        caplog.set_level("WARNING")
        monkeypatch.setenv(ENV_VAR, STATE_UNRELIABLE)
        healthy = _healthy()  # 命中来自语义路, 没有弱路命中
        override = resolve_evidence_override({})
        out = apply_evidence_override(healthy, override, port="grounded")
        assert out is healthy, "没有弱路命中却改了检索结果 ⇒ 拿假状态骗测试"
        assert classify_retrieval_evidence(out) == EVIDENCE_HEALTHY
        warns = [r.getMessage() for r in caplog.records if LOG_PREFIX in r.getMessage()]
        assert warns, "档位不可达必须留一条痕迹"

    # ---------- 判据不许被绕过 ----------

    def test_the_verdict_still_comes_from_the_classifier(self, monkeypatch):
        """⭐⭐⭐ 注入点**不许绕过判据逻辑**。

        证明方式: 替身 `classify_retrieval_evidence`，看它**被调用了**，
        且它读到的输入**就是被替换过的那一份** ⇒ 判据照常跑，只是输入换了。
        """
        import app.agents.troubleshoot as troubleshoot_mod
        from app.agents import retrieval_truth as truth_mod

        seen: list[dict] = []
        original = truth_mod.classify_retrieval_evidence

        def _spy(retrieval):  # noqa: ANN001, ANN202
            seen.append(retrieval)
            return original(retrieval)

        monkeypatch.setenv(ENV_VAR, STATE_HEALTHY)
        monkeypatch.setattr(troubleshoot_mod, "classify_retrieval_evidence", _spy)
        monkeypatch.setattr(
            "app.agents.troubleshoot.grounded_retrieve", lambda **kw: _unreliable()
        )
        # ⚠️ LLM 必须被替身（2026-12-06 实测修的真缺陷）——
        #   注入成 healthy ⇒ 走「直接作答」分支 ⇒ `chat_invoke` ⇒ **真打 LLM**
        #   ⇒ 本守卫依赖真实额度 ⇒ 额度用尽时全量跑直接 429 变红。
        monkeypatch.setattr("app.agents.troubleshoot.get_llm", lambda **kw: None)
        monkeypatch.setattr(
            "app.agents.troubleshoot.chat_invoke",
            lambda *a, **kw: AIMessage(content="直答内容"),
        )
        from app.agents.troubleshoot import TroubleshootingAgent

        agent = TroubleshootingAgent()
        state = {
            "messages": [HumanMessage(content="服务启动报错 500")],
            "intent": "troubleshoot",
        }
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(agent, "_diagnose_with_agent", lambda st: ("诊断中", False))
            agent(state)

        assert seen, "classify_retrieval_evidence 没被调用 ⇒ 判据被绕过了"
        assert "vector" not in (seen[0].get("failed_paths") or []), (
            f"判据读到的输入没有被替换: {seen[0]!r}"
        )

    # ---------- f. 客户端不能单靠请求头强制打开 ----------

    def test_header_alone_does_not_inject(self, monkeypatch):
        """⭐⭐⭐ 只带请求头、**不设**环境变量 ⇒ 无注入。

        这是"它不是生产后门开关"的**行为层**证明：
        生产不设 E2E_RETRIEVAL_EVIDENCE ⇒ 任何客户端带这个头都无效。
        """
        monkeypatch.delenv(ENV_VAR, raising=False)
        override = resolve_evidence_override({STATE_KEY: STATE_HEALTHY})
        assert override is None, "客户端光带请求头就打开了注入 ⇒ 那是生产后门"

    def test_request_mode_uses_the_state_value(self, monkeypatch):
        """请求级模式（ENV_VAR=request）⇒ state 里的档位生效。"""
        monkeypatch.setenv(ENV_VAR, MODE_REQUEST)
        override = resolve_evidence_override({STATE_KEY: STATE_HEALTHY})
        assert override is not None
        assert override.state == STATE_HEALTHY
        assert override.scope == "request"

    def test_request_mode_without_a_state_value_does_not_fall_back(self, monkeypatch):
        """⭐ 请求级模式下没带档位 ⇒ 本轮**不注入**，且**不回落到进程级**。

        ⚠️ 回落到进程级 = "带头的请求拿到了另一种档位" ⇒ E2E 现象没法解释。
        """
        monkeypatch.setenv(ENV_VAR, MODE_REQUEST)
        assert resolve_evidence_override({}) is None

    def test_process_mode_ignores_the_request_value(self, monkeypatch):
        """进程级指定了档位 ⇒ 请求头/state 里的档位被忽略。"""
        monkeypatch.setenv(ENV_VAR, STATE_NONE)
        override = resolve_evidence_override({STATE_KEY: STATE_HEALTHY})
        assert override is not None
        assert override.state == STATE_NONE, "进程级档位必须压过请求级"

    # ---------- 两个检索口必须看到同一个档位 ----------

    def test_both_retrieval_ports_see_the_same_state(self, monkeypatch):
        """⭐⭐ 同一请求里"答题路径"与"诊断 KB 快通道"必须看到**同一个**档位。

        否则一轮里两边判定打架（主检索说半残、KB 快通道说健康）⇒
        E2E 现象没法解释。
        """
        monkeypatch.setenv(ENV_VAR, STATE_HEALTHY)
        override = resolve_evidence_override({})

        from app.agents import diagnostic_tools
        from app.agents.retrieval_args import retrieve_for_answer

        grounded = retrieve_for_answer(
            {"messages": [HumanMessage(content="报销怎么走")]},
            question="报销怎么走",
            retrieve=lambda **kw: _unreliable(),
        )
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(
                "app.retrieval.graph_rag.hybrid_retrieve",
                lambda *a, **kw: _unreliable(),
            )
            text = diagnostic_tools._kb_search(
                "服务启动报错 500", None, evidence_override=override
            )

        assert classify_retrieval_evidence(grounded) == EVIDENCE_HEALTHY
        assert "[KB_UNRELIABLE]" not in text, (
            f"两个检索口看到的档位不一致: {text!r}"
        )

    # ---------- chat 入口的请求头接线 ----------

    def _call_chat_endpoint(self, monkeypatch, headers: dict[str, str]) -> dict:
        """直接调 chat 端点（把 _stream_with_actions 换成探针），返回它收到的 kwargs。"""
        import asyncio

        from app.api import chat as chat_mod

        captured: dict = {}

        def _fake_stream(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
            captured.update(kwargs)

            async def _agen():
                yield ""

            return _agen()

        monkeypatch.setattr(chat_mod, "_stream_with_actions", _fake_stream)
        body = chat_mod.ChatRequest(message="服务启动报错 500")
        fake_request = types.SimpleNamespace(headers=headers)
        fake_user = types.SimpleNamespace(id="u1", roles=[], team_id=None)
        asyncio.run(chat_mod.chat(body, fake_request, fake_user))
        return captured

    def test_header_is_ignored_without_the_env_var(self, monkeypatch):
        """⭐⭐⭐ 只带请求头、**不设**环境变量 ⇒ 端点传下去的是空档位（无注入）。"""
        monkeypatch.delenv(ENV_VAR, raising=False)
        captured = self._call_chat_endpoint(monkeypatch, {HEADER_NAME: STATE_HEALTHY})
        assert captured.get("e2e_retrieval_evidence", "") == "", (
            "不设环境变量时请求头竟被采纳了 ⇒ 客户端能强制打开注入"
        )

    def test_header_is_read_in_request_mode(self, monkeypatch):
        """进程级模式 = request ⇒ 端点把请求头档位传下去。"""
        monkeypatch.setenv(ENV_VAR, MODE_REQUEST)
        captured = self._call_chat_endpoint(monkeypatch, {HEADER_NAME: STATE_HEALTHY})
        assert captured.get("e2e_retrieval_evidence") == STATE_HEALTHY

    def test_state_key_must_be_declared_in_the_state_schema(self):
        """⭐⚠️ state 的键**必须**在 AgentState 里声明 ——
        未声明的键会被 LangGraph **静默丢弃**（约定 #11）
        ⇒ 表现是"接线接了但档位永远到不了检索口"。"""
        from app.graph.state import AgentState, create_initial_state

        assert STATE_KEY in AgentState.__annotations__, (
            f"AgentState 没声明 {STATE_KEY} ⇒ LangGraph 会静默丢弃它"
        )
        state = create_initial_state(user_message="hi", e2e_retrieval_evidence=STATE_HEALTHY)
        assert state[STATE_KEY] == STATE_HEALTHY

    # ---------- 契约自述 ----------

    def test_contract_constants_are_pinned(self):
        """⭐ 契约逐字钉住（QA / 前端按这几个常量写用例）。"""
        assert ENV_VAR == "E2E_RETRIEVAL_EVIDENCE"
        assert HEADER_NAME == "X-E2E-Retrieval-Evidence"
        assert STATE_KEY == "e2e_retrieval_evidence"
        assert LOG_PREFIX == "[E2E-EVIDENCE]"
        assert MODE_REQUEST == "request"
        assert set(VALID_STATES) == {STATE_HEALTHY, STATE_NONE, STATE_UNRELIABLE}

    def test_module_doc_says_it_is_not_a_production_backdoor(self):
        """⭐ 源码里必须写明"不是生产后门"（不止写在报告里）。"""
        text = _read_app("app/agents/evidence_injection.py")
        assert "生产" in text and ("不启用" in text or "不受影响" in text), (
            "注入点模块没写明它对生产的影响"
        )

    def test_injection_module_is_the_only_implementation(self):
        """⭐ 注入点只有一份实现（两套并存 = 两份真相源）。"""
        for target in (
            "app/agents/retrieval_truth.py",
            "app/agents/diagnostic.py",
            "app/agents/diagnostic_tools.py",
            "app/agents/retrieval_args.py",
            "app/agents/troubleshoot.py",
        ):
            text = _read_app(target)
            assert "apply_e2e_evidence_state" not in text, (
                f"{target} 里还留着另一套注入实现"
            )
            assert "E2E_EVIDENCE_ENV_VAR" not in text, (
                f"{target} 里还留着另一套注入实现（环境变量名）"
            )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
