"""
================================================================
模块名: tests/learn_l1/conftest.py
作用: L1 测试共享 fixtures(mock LLM / mock embedder / sample data)
级别: L1 测试基础设施
对应 SPEC: TDD 测试规范 — mock LLM 共享

设计思路:
  1. mock_llm: 所有 L1 demo 测试的 LLM mock,返回固定 AIMessage
     → 不依赖真实 API(网络/密钥/慢)
     → 避免每个测试文件重复定义
  2. mock_embedder: L1.06 Document Loader demo 用(若需要)
  3. sample_faq: 测试用的 FAQ 样本(从 mock/faqs.json 加载,失败用 fallback)
  4. 每个测试 class/function 自行决定用哪个 fixture
================================================================
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from langchain_core.messages import AIMessage

# 让测试可以 import backend.app.*
BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


# ============================================================
# Fixtures: Mock LLM(避免依赖真实 LLM API)
# ============================================================

@pytest.fixture(autouse=True)
def placeholder_llm_key(monkeypatch):
    """
    给结构性测试一个占位 LLM key。

    背景: app/utils/llm.py 的 get_llm() 在缺 key 时**刻意 fail-fast** 并抛我们
    自己的错误(而不是 SDK 那句误导性的 "set OPENAI_API_KEY" —— 那不是本项目的
    配置变量名)。而"只想搭出 chain 并检查它有 invoke/stream/ainvoke"这类测试
    根本不调模型, 不该被配置问题拦住。

    所以这里显式注入占位 key, 而不是让生产路径为测试降级 ——
    否则就等于把"没配 key 也能跑生产"的坏行为固化下来。

    需要真实 LLM 行为的测试用 mock_llm fixture 覆盖。
    """
    from app.config import settings

    monkeypatch.setattr(settings, "LLM_API_KEY", "sk-placeholder-for-structure-test",
                        raising=False)
    monkeypatch.setattr(settings, "DEEPSEEK_API_KEY", "sk-placeholder-for-structure-test",
                        raising=False)


@pytest.fixture
def mock_llm():
    """
    共享的 mock LLM

    默认行为: invoke 返回固定 AIMessage(content='{"intent": "knowledge", "confidence": 0.9}')
    测试可在使用前覆盖 mock_llm.invoke.return_value

    用例:
        def test_x(mock_llm):
            mock_llm.invoke.return_value = AIMessage(content="自定义回答")
            ...
    """
    llm = MagicMock()
    llm.invoke.return_value = AIMessage(
        content='{"intent": "knowledge", "confidence": 0.9, "reason": "mock 测试回答"}'
    )
    # LCEL 会把非 Runnable 的 mock 包成 RunnableLambda 直接调用 mock 本身
    # (而非 mock.invoke), side_effect 委托到 .invoke: 既返回配置的 AIMessage,
    # 又让 mock.invoke.called 断言成立
    llm.side_effect = lambda *a, **kw: llm.invoke(*a, **kw)
    # 模拟 ainvoke(异步)与 invoke 行为一致
    llm.ainvoke = MagicMock(return_value=llm.invoke.return_value)
    return llm


@pytest.fixture
def mock_llm_with_text_response():
    """Mock LLM: 返回纯文本(用于简单 chain 测试)"""
    llm = MagicMock()
    llm.invoke.return_value = AIMessage(content="支付网关是公司核心支付通道。")
    llm.side_effect = lambda *a, **kw: llm.invoke(*a, **kw)
    return llm


# ============================================================
# Fixtures: Sample Data
# ============================================================

@pytest.fixture
def sample_faq():
    """示例 FAQ 数据(用于 L1.06 Document Loader demo)"""
    return {
        "id": "faq-001",
        "question": "支付回调延迟怎么办?",
        "answer": "检查商户后台回调 URL 配置,然后用支付订单号调用查询接口确认状态。",
        "category": "支付",
        "tags": ["支付回调", "故障"],
    }


@pytest.fixture
def sample_doc_text():
    """示例文档文本(用于 chunking demo 测试)"""
    return """# 支付网关使用指南

## 第一章 概述

支付网关是公司核心支付通道,对接微信、支付宝、银联三大渠道。

## 第二章 接入流程

### 2.1 注册商户
登录商户后台,提交营业执照、ICP 备案、法人身份证等材料。

### 2.2 配置回调
在商户后台配置回调 URL,确保外网可访问。

### 2.3 发起支付
调用支付接口,传入商户订单号、金额、回调地址。

## 第三章 常见问题

### 3.1 回调延迟
先检查商户后台回调 URL 配置,然后用支付订单号调用查询接口。

### 3.2 退款到账
微信/支付宝 1-3 个工作日,银联 3-7 个工作日,节假日顺延。
"""
