"""
================================================================
守卫: 独立评审的模型出口**不回落执行侧密钥**（质量闭环 M4，决策 D5）
对应 SPEC: specs/agent-quality-loop-spec.md §4.4
================================================================
守什么:
  · `resolve_review_llm_config()`：未配置 provider ⇒ None；密钥**只读** REVIEW_LLM_API_KEY，
    哪怕 LLM_API_KEY / DEEPSEEK_API_KEY 都有值也不借 —— 借了就是"被评的模型给自己打分"；
  · `get_review_llm()`：没 key 就 fail-fast，文案点名 REVIEW_LLM_API_KEY；
  · 预设解析：命中 LLM_PROVIDERS 取 protocol，REVIEW_LLM_* 逐项覆盖；端点/模型名可沿用厂商旧配置；
  · `review_independence`：同模型 +（同厂商 或 同端点）⇒ same_model；否则 independent；
  · `invoke_review`：tool_calls 路与文本兜底路都能解析；都不行 ⇒ ReviewUnparseable。
================================================================
"""

from __future__ import annotations

import json
import logging

import pytest

# ============================================================
# 配置解析
# ============================================================


def test_unconfigured_returns_none_even_if_executor_has_a_key():
    from app.config import settings
    from app.evaluation.review.client import resolve_review_llm_config

    settings.REVIEW_LLM_PROVIDER = ""
    settings.LLM_API_KEY = "executor-secret"
    settings.DEEPSEEK_API_KEY = "legacy-secret"
    assert resolve_review_llm_config() is None


def test_never_borrows_executor_or_legacy_key():
    """⭐ 探针锚点：执行侧与旧厂商的 key 都在，评审侧的 key 也必须是空的。"""
    from app.config import settings
    from app.evaluation.review.client import resolve_review_llm_config

    settings.REVIEW_LLM_PROVIDER = "deepseek"
    settings.REVIEW_LLM_MODEL = "deepseek-chat"
    settings.REVIEW_LLM_API_KEY = ""
    settings.LLM_API_KEY = "executor-secret"
    settings.DEEPSEEK_API_KEY = "legacy-secret"

    cfg = resolve_review_llm_config()
    assert cfg is not None
    assert cfg.api_key == ""
    assert cfg.has_key is False
    assert "secret" not in cfg.api_key


def test_only_review_key_is_used():
    from app.config import settings
    from app.evaluation.review.client import resolve_review_llm_config

    settings.REVIEW_LLM_PROVIDER = "deepseek"
    settings.REVIEW_LLM_MODEL = "deepseek-chat"
    settings.REVIEW_LLM_API_KEY = "review-secret"
    settings.LLM_API_KEY = "executor-secret"

    cfg = resolve_review_llm_config()
    assert cfg.api_key == "review-secret"


def test_get_review_llm_fails_fast_without_key():
    from app.evaluation.review.client import ReviewConfig, get_review_llm

    cfg = ReviewConfig(
        provider="deepseek",
        protocol="openai",
        base_url="https://api.deepseek.com",
        api_key="",
        model="deepseek-chat",
        max_tokens=512,
        temperature=0.0,
    )
    with pytest.raises(RuntimeError, match="REVIEW_LLM_API_KEY"):
        get_review_llm(cfg)


def test_preset_resolution_and_overrides():
    from app.config import settings
    from app.evaluation.review.client import resolve_review_llm_config

    # 显式覆盖逐项生效，协议跟预设
    settings.REVIEW_LLM_PROVIDER = "openai"
    settings.REVIEW_LLM_MODEL = ""
    settings.REVIEW_LLM_BASE_URL = "https://review.example.com/v1"
    settings.REVIEW_LLM_API_KEY = "k"
    settings.REVIEW_LLM_TEMPERATURE = 0.3
    cfg = resolve_review_llm_config()
    assert cfg.protocol == "openai"
    assert cfg.model == "gpt-4o-mini", "REVIEW_LLM_MODEL 留空 ⇒ 用预设 model"
    assert cfg.base_url == "https://review.example.com/v1"
    assert cfg.temperature == 0.3
    assert cfg.max_tokens == 4096, "预设 max_tokens 优先于通用 LLM_MAX_TOKENS"

    # deepseek 预设的 base_url/model 为 None ⇒ 沿用厂商旧配置（非机密），但 key 不借
    settings.REVIEW_LLM_PROVIDER = "deepseek"
    settings.REVIEW_LLM_BASE_URL = ""
    settings.REVIEW_LLM_MODEL = ""
    settings.REVIEW_LLM_API_KEY = "k2"
    settings.REVIEW_LLM_TEMPERATURE = 0.0
    settings.DEEPSEEK_BASE_URL = "https://api.deepseek.com"
    settings.DEEPSEEK_MODEL = "deepseek-reasoner"
    cfg = resolve_review_llm_config()
    assert cfg.base_url == "https://api.deepseek.com"
    assert cfg.model == "deepseek-reasoner"
    assert cfg.api_key == "k2"
    assert cfg.temperature == 0.0


def test_temperature_is_clamped_to_provider_range():
    from app.config import settings
    from app.evaluation.review.client import resolve_review_llm_config

    settings.REVIEW_LLM_PROVIDER = "openai"
    settings.REVIEW_LLM_API_KEY = "k"
    settings.REVIEW_LLM_TEMPERATURE = 5.0
    assert resolve_review_llm_config().temperature == 2.0


def test_unregistered_provider_falls_back_to_openai_protocol_with_warning(caplog):
    from app.config import settings
    from app.evaluation.review.client import resolve_review_llm_config

    settings.REVIEW_LLM_PROVIDER = "some-new-vendor"
    settings.REVIEW_LLM_BASE_URL = "https://vendor.example.com/v1"
    settings.REVIEW_LLM_MODEL = "m"
    settings.REVIEW_LLM_API_KEY = "k"
    with caplog.at_level(logging.WARNING):
        cfg = resolve_review_llm_config()
    assert cfg.protocol == "openai" and cfg.provider == "some-new-vendor"
    assert any("未登记的 REVIEW_LLM_PROVIDER" in r.message for r in caplog.records)


# ============================================================
# independence
# ============================================================


@pytest.mark.parametrize(
    "rp,rm,ep,em,rbu,ebu,expected",
    [
        ("deepseek", "deepseek-chat", "minimax", "MiniMax-M3", "", "", "independent"),
        ("minimax", "MiniMax-M3", "minimax", "MiniMax-M3", "", "", "same_model"),
        ("MINIMAX", "minimax-m3 ", "minimax", "MiniMax-M3", "", "", "same_model"),
        # 同模型、换了厂商名、但端点一样 ⇒ 仍是同一个模型（不能靠改名洗白）
        (
            "alias",
            "MiniMax-M3",
            "minimax",
            "MiniMax-M3",
            "https://api.minimax.cn/v1/",
            "https://api.minimax.cn/v1",
            "same_model",
        ),
        # 同模型名但端点不同（不同部署）⇒ independent
        (
            "alias",
            "MiniMax-M3",
            "minimax",
            "MiniMax-M3",
            "https://other.example.com/v1",
            "https://api.minimax.cn/v1",
            "independent",
        ),
        # 同厂商不同模型 ⇒ independent
        ("deepseek", "deepseek-reasoner", "deepseek", "deepseek-chat", "", "", "independent"),
        # 执行侧模型名未知 ⇒ 不下结论为 same
        ("deepseek", "deepseek-chat", "minimax", "", "", "", "independent"),
    ],
)
def test_review_independence_table(rp, rm, ep, em, rbu, ebu, expected):
    from app.evaluation.review.client import review_independence

    assert (
        review_independence(rp, rm, ep, em, review_base_url=rbu, executor_base_url=ebu) == expected
    )


def test_same_model_as_executor_is_flagged_with_warning(caplog):
    from app.config import settings
    from app.evaluation.review.client import SAME_MODEL, resolve_review_llm_config

    settings.LLM_PROVIDER = "minimax"
    settings.LLM_MODEL = "MiniMax-M3"
    settings.REVIEW_LLM_PROVIDER = "minimax"
    settings.REVIEW_LLM_MODEL = "MiniMax-M3"
    settings.REVIEW_LLM_BASE_URL = ""
    settings.REVIEW_LLM_API_KEY = "k"
    with caplog.at_level(logging.WARNING):
        cfg = resolve_review_llm_config()
    assert cfg.independence == SAME_MODEL
    assert any("同一个模型" in r.message for r in caplog.records)


def test_independent_reviewer_is_not_flagged(caplog):
    from app.config import settings
    from app.evaluation.review.client import INDEPENDENT, resolve_review_llm_config

    settings.LLM_PROVIDER = "minimax"
    settings.LLM_MODEL = "MiniMax-M3"
    settings.REVIEW_LLM_PROVIDER = "deepseek"
    settings.REVIEW_LLM_MODEL = "deepseek-chat"
    settings.REVIEW_LLM_API_KEY = "k"
    with caplog.at_level(logging.WARNING):
        cfg = resolve_review_llm_config()
    assert cfg.independence == INDEPENDENT
    assert not any("同一个模型" in r.message for r in caplog.records)


# ============================================================
# 解析：tool_calls 路 / 文本兜底路 / 都不行
# ============================================================


def _cfg(server):
    from app.evaluation.review.client import ReviewConfig

    return ReviewConfig(
        provider="fake-review",
        protocol="openai",
        base_url=server.base_url,
        api_key="sk-fake",
        model="fake-review",
        max_tokens=256,
        temperature=0.0,
    )


_FIXED = {
    "verdict": "需修改",
    "issues": [{"severity": "P1", "type": "reasoning", "evidence": "已超阈值"}],
    "missing_tests": ["补一条追问用例"],
    "summary": "s",
    "confidence": 0.8,
}


def test_invoke_review_parses_tool_call_path():
    from app.evaluation.review.client import get_review_llm, invoke_review
    from langchain_core.messages import HumanMessage, SystemMessage
    from scripts.dev.fake_llm_server import FakeLLMServer, ScriptedToolCall

    with FakeLLMServer(
        scripts=[ScriptedToolCall(tool_name="ReviewVerdict", args=_FIXED)], text_replies=[]
    ) as server:
        verdict = invoke_review(
            get_review_llm(_cfg(server)),
            [SystemMessage(content="你是评审员"), HumanMessage(content="材料")],
        )
    assert verdict.verdict == "需修改"
    assert verdict.issues[0].evidence == "已超阈值"
    assert verdict.missing_tests == ["补一条追问用例"]


def test_invoke_review_falls_back_to_text_json():
    """模型不回 tool_calls 而直接回 JSON 正文 ⇒ LangChain 给 parsed=None，这里必须自己兜住。"""
    from app.evaluation.review.client import get_review_llm, invoke_review
    from app.evaluation.review.rubric import REVIEW_PROMPT_MARKER
    from langchain_core.messages import HumanMessage, SystemMessage
    from scripts.dev.fake_llm_server import FakeLLMServer, ScriptedTextReply

    reply = ScriptedTextReply(marker=REVIEW_PROMPT_MARKER, text=json.dumps(_FIXED))
    with FakeLLMServer(scripts=[], text_replies=[reply]) as server:
        verdict = invoke_review(
            get_review_llm(_cfg(server)),
            [SystemMessage(content=f"你是{REVIEW_PROMPT_MARKER}"), HumanMessage(content="材料")],
        )
    assert verdict.verdict == "需修改" and verdict.confidence == 0.8


def test_invoke_review_raises_when_unparseable():
    from app.evaluation.review.client import ReviewUnparseable, get_review_llm, invoke_review
    from app.evaluation.review.rubric import REVIEW_PROMPT_MARKER
    from langchain_core.messages import HumanMessage, SystemMessage
    from scripts.dev.fake_llm_server import FakeLLMServer, ScriptedTextReply

    reply = ScriptedTextReply(marker=REVIEW_PROMPT_MARKER, text="我觉得写得不错")
    with FakeLLMServer(scripts=[], text_replies=[reply]) as server:
        with pytest.raises(ReviewUnparseable):
            invoke_review(
                get_review_llm(_cfg(server)),
                [
                    SystemMessage(content=f"你是{REVIEW_PROMPT_MARKER}"),
                    HumanMessage(content="材料"),
                ],
            )


@pytest.mark.parametrize(
    "text,expected",
    [
        ('{"verdict": "通过", "confidence": 0.5}', "通过"),
        ('```json\n{"verdict": "需修改", "confidence": 0.5}\n```', "需修改"),
        ('评审结论如下：{"verdict": "禁止上线", "confidence": 0.9} 以上。', "禁止上线"),
        ("我觉得写得不错", None),
        ('{"verdict": "pass"}', None),
        ("", None),
    ],
)
def test_verdict_from_text_table(text, expected):
    from app.evaluation.review.client import verdict_from_text

    verdict = verdict_from_text(text)
    assert (verdict.verdict if verdict else None) == expected


# ============================================================
# 构造走的是同一条 build_chat_model
# ============================================================


def test_build_chat_model_is_shared_by_both_sides():
    """执行侧 get_llm() 与评审侧 get_review_llm() 共用 `build_chat_model` —— 换协议只改一处。"""
    import inspect

    from app.utils import llm as llm_mod

    assert hasattr(llm_mod, "build_chat_model")
    assert "build_chat_model(" in inspect.getsource(llm_mod.get_llm)
    src = inspect.getsource(llm_mod.build_chat_model)
    assert "_build_openai" in src and "_build_anthropic" in src
