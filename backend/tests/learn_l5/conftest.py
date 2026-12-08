"""
================================================================
模块名: tests/learn_l5/conftest.py
作用: L5 结构化判定测试的共享夹具
级别: L5 单元测试
对应 SPEC: TDD 测试规范 — 验收标准 A「零网络请求」

设计思路:
  1. ⭐ 全套 L5 测试的硬性验收条件是**零网络请求**。
     所以这里装一个 httpx 传输层的探针: 任何一次真实 HTTP 调用都会让
     测试立刻失败。这比"跑完看看有没有报错"强得多 —— 后者网络失败和
     测试失败长得一样。
  2. 判定层的 questions 定义与 route 函数都是纯函数, 所以测试全部打在这
     两个 seam 上, 不需要 mock 模型。
================================================================
"""

import pytest
from app.learn.l5_typed_judgment import _demo_client as demo
from app.learn.l5_typed_judgment._impl.decision_client import DecisionResult


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """
    任何真实 HTTP 调用都让测试失败 —— 证明整套 L5 是离线可跑的。
    """
    from app.learn.l5_typed_judgment._impl.decision_client import DecisionClient

    def _boom(*args, **kwargs):
        raise AssertionError(
            "测试中发起了真实网络请求 —— L5 必须离线可跑 (走 fixture/替身)"
        )

    monkeypatch.setattr(DecisionClient, "_post_with_retry", _boom, raising=True)
    yield


@pytest.fixture(autouse=True)
def reset_singleton():
    """避免 DecisionClient 单例跨测试污染"""
    from app.learn.l5_typed_judgment._impl.decision_client import reset_decision_client

    reset_decision_client()
    yield
    reset_decision_client()


@pytest.fixture
def demo_client():
    """意图 demo 替身"""
    return demo.DemoDecisionClient({"intent": (lambda s: s, demo._intent_answers)})


@pytest.fixture
def guardrail_client():
    return demo.DemoDecisionClient({"guardrail": (lambda s: s, demo._guardrail_answers)})


@pytest.fixture
def judge_client():
    return demo.DemoDecisionClient({"judge": (lambda s: s, demo._judge_answers)})


def make_choice(choice: str, conf: float, probs: dict | None = None) -> DecisionResult:
    return DecisionResult(
        model="test",
        answers={"intent": {
            "type": "choice", "choice": choice, "confidence": conf,
            "probabilities": probs or {choice: conf},
        }},
    )


def make_noul(qid: str, v: float) -> DecisionResult:
    return DecisionResult(model="test", answers={qid: {"type": "noul", "noul": v}})
