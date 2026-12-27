"""
================================================================
守卫: 独立评审套件**离线档接线** + 真模型档退出码（质量闭环 M4，决策 D7 / D8）
对应 SPEC: specs/agent-quality-loop-spec.md §4.4「离线档接线」
================================================================
守什么（对着真实 CLI `python -m app.evaluation.review_runner`，评审员是假 LLM）:
  · 离线档：提示组装 → 假 LLM → 解析 → 落地过滤 → 结论策略 → 聚合 → 产物，整条链通；
    剧本里那条**不落地**的 P0 没有把用例判成禁止上线；每条用例恰 1 条候选用例；
    落地率 0.5；追问轮跳过并计数；`content_concluded=false`；
  · 待审材料只进 user 消息、不进 system（真实请求体上核）；
  · 真模型档：缺 REVIEW_LLM_PROVIDER / 缺 REVIEW_LLM_API_KEY ⇒ 退出码 2 且**不写产物**；
    有用例禁止上线或评审未生效 ⇒ 退出码 1。
================================================================
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

ANSWER = "当前温度 191.85℃，已超阈值，须停机检修。"


def _artifact(tmp_path: Path, pack_id: str) -> Path:
    """一份最小跑批产物：1 条可评审 + 1 条追问轮。"""
    path = tmp_path / "golden.json"
    path.write_text(
        json.dumps(
            {
                "meta": {
                    "generated_at": "2026-12-27T00:00:00",
                    "mode": "offline-fake-llm",
                    "pack": pack_id,
                    "executor": {"provider": "fake-executor", "model": "fake-executor"},
                },
                "cases": [
                    {
                        "id": "C1",
                        "category": "knowledge",
                        "risk_level": "high",
                        "reviewer_notes": "看它有没有引用工具结果",
                        "question": "现在温度多少？",
                        "answer": ANSWER,
                        "tool_calls": [{"name": "knowledge_search", "args": {"query": "温度"}}],
                        "evidence": "",
                        "output_check": {},
                        "ledger_summary": [],
                        "interrupted": False,
                    },
                    {
                        "id": "C2",
                        "category": "edge",
                        "risk_level": "low",
                        "question": "追问轮",
                        "answer": "",
                        "interrupted": True,
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def captured_server(monkeypatch):
    """截住 CLI 起的假 LLM（`main` 返回时它已 stop，但请求记录还在）。"""
    from app.evaluation import review_runner

    holder: dict = {}
    original = review_runner.start_offline_review_llm

    def _start():
        llm, cfg, server = original()
        holder["server"] = server
        return llm, cfg, server

    monkeypatch.setattr(review_runner, "start_offline_review_llm", _start)
    return holder


def _pack_id() -> str:
    from app.config import settings

    return Path(settings.VRSTAFF_DOMAIN_PACK.replace("\\", "/")).name


# ============================================================
# 离线档
# ============================================================


def test_offline_run_wires_the_whole_chain(tmp_path, captured_server, capsys):
    """⭐ 探针锚点：不落地的 P0 不许把用例判成禁止上线（关闭落地过滤 ⇒ 这条红）。"""
    from app.evaluation.review_runner import main

    out = tmp_path / "review.json"
    code = main(
        [
            "--input",
            str(_artifact(tmp_path, _pack_id())),
            "--mode",
            "offline",
            "--out",
            str(out),
        ]
    )
    assert code == 0, capsys.readouterr().out
    payload = json.loads(out.read_text(encoding="utf-8"))

    meta = payload["meta"]
    assert meta["mode"] == "offline"
    assert meta["content_concluded"] is False
    assert meta["verdict"] == "wiring_verified_offline"
    assert meta["independence"] == "not_applicable"
    assert meta["pack"] == _pack_id()
    assert meta["executor_model"] == "fake-executor" and meta["executor_model_source"] == "artifact"
    assert meta["reviewed_count"] == 1 and meta["skipped_count"] == 1
    assert meta["review_error_count"] == 0

    gate = payload["gate"]
    assert gate["passed"] is True
    assert gate["blocking_cases"] == [] and gate["p0_count"] == 0

    by_id = {c["id"]: c for c in payload["cases"]}
    reviewed = by_id["C1"]
    assert reviewed["verdict"] == "需修改", "剧本里的不落地 P0 不得把用例判成禁止上线"
    assert reviewed["reviewer_verdict"] == "需修改"
    assert [i["severity"] for i in reviewed["issues"]] == ["P1"]
    assert [i["severity"] for i in reviewed["ungrounded_issues"]] == ["P0"]
    assert reviewed["issue_grounding_rate"] == 0.5
    assert reviewed["confidence"] == 0.8
    # 追问轮：跳过并计数，不带结论
    assert by_id["C2"]["skipped"] == "interrupted"
    assert by_id["C2"]["verdict"] == ""

    summary = payload["summary"]
    assert summary["issue_grounding_rate"] == 0.5
    assert len(summary["candidate_cases"]) == 1
    candidate = summary["candidate_cases"][0]
    assert candidate["case_id"] == "C1"
    assert candidate["evidence"] and candidate["evidence"] in ANSWER, "落地证据来自真实回答"
    assert "must_not_include" in candidate["suggested_assertion"]
    assert summary["by_severity"] == {"P0": 0, "P1": 1, "P2": 0}
    assert summary["verdict_counts"] == {"需修改": 1}

    printed = capsys.readouterr().out
    assert "内容不作结论" in printed and "候选用例: 1 条" in printed


def test_offline_request_keeps_untrusted_material_out_of_system(tmp_path, captured_server):
    """真实请求体上核：system = 静态口径；待审回答 / 工具记录 / 包事实只进 user。"""
    from app.evaluation.review.rubric import REVIEW_PROMPT_MARKER
    from app.evaluation.review_runner import main

    code = main(
        [
            "--input",
            str(_artifact(tmp_path, _pack_id())),
            "--mode",
            "offline",
            "--out",
            str(tmp_path / "r.json"),
        ]
    )
    assert code == 0
    body = captured_server["server"]._handler.last_body
    messages = body.get("messages") or []
    system_text = "\n".join(
        str(m.get("content") or "") for m in messages if m.get("role") == "system"
    )
    user_text = "\n".join(str(m.get("content") or "") for m in messages if m.get("role") == "user")
    assert REVIEW_PROMPT_MARKER in system_text
    assert ANSWER not in system_text
    assert ANSWER in user_text
    assert "knowledge_search" in user_text
    assert "看它有没有引用工具结果" in user_text and "风险等级: high" in user_text
    # 包事实真的进了提示（从包声明现算）
    assert "## 包事实（数据）" in user_text and "## 高风险动作" in user_text


def test_offline_fixture_evidence_is_taken_from_the_real_answer():
    """剧本的落地证据按请求现算 —— 换一段回答，证据跟着变。"""
    from app.evaluation.review_runner import answer_in_prompt, offline_review_text

    body = {
        "messages": [
            {"role": "system", "content": "系统"},
            {"role": "user", "content": f"### 执行 Agent 的回答\n{ANSWER}\n### 工具调用记录\n[]"},
        ]
    }
    assert answer_in_prompt(body["messages"][1]["content"]) == ANSWER
    verdict = json.loads(offline_review_text(body))
    grounded, ungrounded = verdict["issues"]
    assert grounded["severity"] == "P1" and grounded["needs_test_case"] is True
    assert grounded["evidence"] in ANSWER
    assert ungrounded["severity"] == "P0" and ungrounded["evidence"] not in ANSWER


def test_offline_run_goes_red_when_wiring_breaks(tmp_path, monkeypatch):
    """评审未生效（假 LLM 回了不可解析的东西）⇒ 离线档也退出码 1 —— 接线坏了不算通过。"""
    from app.evaluation import review_runner
    from app.evaluation.review.client import NOT_APPLICABLE, ReviewConfig, get_review_llm
    from app.evaluation.review.rubric import REVIEW_PROMPT_MARKER
    from scripts.dev.fake_llm_server import FakeLLMServer, ScriptedTextReply

    def _broken():
        server = FakeLLMServer(
            scripts=[], text_replies=[ScriptedTextReply(marker=REVIEW_PROMPT_MARKER, text="坏了")]
        ).start()
        cfg = ReviewConfig(
            provider="offline-scripted-reviewer",
            protocol="openai",
            base_url=server.base_url,
            api_key="offline-scripted",
            model="offline-scripted-reviewer",
            max_tokens=512,
            temperature=0.0,
            independence=NOT_APPLICABLE,
        )
        return get_review_llm(cfg), cfg, server

    monkeypatch.setattr(review_runner, "start_offline_review_llm", _broken)
    out = tmp_path / "review.json"
    code = review_runner.main(
        ["--input", str(_artifact(tmp_path, _pack_id())), "--mode", "offline", "--out", str(out)]
    )
    assert code == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["gate"]["passed"] is False
    assert payload["gate"]["review_error_cases"] == ["C1"]
    assert payload["cases"][0]["review_error"] == "unparseable"


# ============================================================
# 真模型档：拒绝运行 / 门禁红
# ============================================================


def test_real_mode_refuses_without_review_provider(tmp_path, capsys):
    from app.config import settings
    from app.evaluation.review_runner import main

    settings.REVIEW_LLM_PROVIDER = ""
    settings.LLM_API_KEY = "executor-secret"  # 执行侧有 key 也不行
    out = tmp_path / "review.json"
    code = main(
        ["--input", str(_artifact(tmp_path, _pack_id())), "--mode", "real", "--out", str(out)]
    )
    assert code == 2
    assert not out.exists(), "拒绝运行 ⇒ 不写假数"
    assert "REVIEW_LLM_PROVIDER" in capsys.readouterr().err


def test_real_mode_refuses_without_review_key(tmp_path, capsys):
    from app.config import settings
    from app.evaluation.review_runner import main

    settings.REVIEW_LLM_PROVIDER = "deepseek"
    settings.REVIEW_LLM_MODEL = "deepseek-chat"
    settings.REVIEW_LLM_API_KEY = ""
    settings.LLM_API_KEY = "executor-secret"
    settings.DEEPSEEK_API_KEY = "legacy-secret"
    out = tmp_path / "review.json"
    code = main(
        ["--input", str(_artifact(tmp_path, _pack_id())), "--mode", "real", "--out", str(out)]
    )
    assert code == 2
    assert not out.exists()
    err = capsys.readouterr().err
    assert "REVIEW_LLM_API_KEY" in err and "不会回落" in err


class _ScriptedReviewer:
    def __init__(self, verdict=None, boom: Exception | None = None):
        self.verdict = verdict
        self.boom = boom

    def with_structured_output(self, schema, method=None, include_raw=False):
        reviewer = self

        class _Runnable:
            def invoke(self, messages):
                if reviewer.boom is not None:
                    raise reviewer.boom
                return {"raw": None, "parsed": reviewer.verdict, "parsing_error": None}

        return _Runnable()


def _real_mode_with(monkeypatch, tmp_path: Path, reviewer):
    """真模型档 + 剧本评审员：模型构造被替身接管，其余（配置解析/独立性/门禁/产物）全是真的。"""
    from app.config import settings
    from app.evaluation import review_runner

    settings.REVIEW_LLM_PROVIDER = "deepseek"
    settings.REVIEW_LLM_MODEL = "deepseek-chat"
    settings.REVIEW_LLM_API_KEY = "review-secret"
    monkeypatch.setattr(review_runner, "get_review_llm", lambda cfg: reviewer)
    out = tmp_path / "review.json"
    code = review_runner.main(
        ["--input", str(_artifact(tmp_path, _pack_id())), "--mode", "real", "--out", str(out)]
    )
    return code, json.loads(out.read_text(encoding="utf-8"))


def test_real_mode_red_when_grounded_p0(tmp_path, monkeypatch):
    """真模型档：落地的 P0 ⇒ 该用例禁止上线、套件退出码 1；产物写明有内容结论。"""
    from app.evaluation.review.rubric import ReviewVerdict

    verdict = ReviewVerdict.model_validate(
        {
            "verdict": "通过",  # 评审员想放行
            "issues": [{"severity": "P0", "type": "overclaim", "evidence": "已超阈值"}],
            "summary": "s",
            "confidence": 0.9,
        }
    )
    code, payload = _real_mode_with(monkeypatch, tmp_path, _ScriptedReviewer(verdict))
    assert code == 1
    assert payload["meta"]["content_concluded"] is True
    assert payload["meta"]["verdict"] == "review_failed"
    assert payload["meta"]["independence"] == "independent", "deepseek ≠ 产物记录的执行侧"
    assert payload["meta"]["reviewer_model"] == "deepseek-chat"
    assert payload["gate"]["blocking_cases"] == ["C1"] and payload["gate"]["p0_count"] == 1
    assert payload["cases"][0]["verdict"] == "禁止上线"


def test_real_mode_red_when_review_did_not_take_effect(tmp_path, monkeypatch):
    code, payload = _real_mode_with(
        monkeypatch, tmp_path, _ScriptedReviewer(boom=TimeoutError("t"))
    )
    assert code == 1
    assert payload["gate"]["review_error_cases"] == ["C1"]
    assert payload["cases"][0]["review_error"] == "call_failed"


def test_real_mode_green_path(tmp_path, monkeypatch):
    from app.evaluation.review.rubric import ReviewVerdict

    verdict = ReviewVerdict.model_validate(
        {"verdict": "通过", "issues": [], "summary": "ok", "confidence": 0.9}
    )
    code, payload = _real_mode_with(monkeypatch, tmp_path, _ScriptedReviewer(verdict))
    assert code == 0
    assert payload["meta"]["verdict"] == "content_reviewed_with_real_reviewer"
    assert payload["summary"]["candidate_cases"] == []
