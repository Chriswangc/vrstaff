"""
================================================================
模块名: tests/learn_l2/conftest.py
作用: L2 测试共享 fixtures(mock vector store / mock BM25 / sample documents)
级别: L2 测试基础设施
对应 SPEC: TDD 测试规范 — mock 共享

设计思路:
  1. mock_vector_store: 模拟向量库检索,返回固定 Document 列表
     → 避免依赖真实 Milvus 启动
     → 测试 Retriever 链路的输入输出
  2. mock_bm25_index: 模拟 BM25 索引,返回固定结果
  3. sample_docs: 模拟 FAQ 检索结果(供 Rerank / Compression / Lost in middle 测试)
  4. sample_long_text: 用于 chunking 测试的长文档
================================================================
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock
from langchain_core.documents import Document

import pytest


BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


# ============================================================
# Fixtures: 文档样本
# ============================================================

@pytest.fixture
def sample_docs():
    """示例 FAQ 检索结果(用于 Rerank / Compression / Reorder 测试)"""
    return [
        Document(
            page_content="支付网关是公司核心支付通道,对接微信/支付宝/银联三大渠道。",
            metadata={"source": "kb://products/payment-gateway", "score": 0.92},
        ),
        Document(
            page_content="退款到账时间:微信/支付宝 1-3 个工作日,银联 3-7 个工作日。",
            metadata={"source": "kb://faqs/refund-timeline", "score": 0.85},
        ),
        Document(
            page_content="支付回调延迟排查:检查商户后台回调 URL,核对签名算法。",
            metadata={"source": "kb://faqs/payment-callback-delay", "score": 0.78},
        ),
        Document(
            page_content="用户中心支持手机号+验证码登录,OAuth,以及企业 SSO。",
            metadata={"source": "kb://products/user-center", "score": 0.65},
        ),
        Document(
            page_content="订单查询时间窗:在线接口最多 90 天,数据仓库 ≥ 3 年。",
            metadata={"source": "kb://policies/order-query-window", "score": 0.55},
        ),
    ]


@pytest.fixture
def sample_long_text():
    """用于 chunking 测试的长文档(模拟企业知识文档)"""
    return """# 支付网关接入指南

## 第一章 概述

支付网关是公司核心支付通道,统一对接微信支付、支付宝、银联三大渠道,
提供商户入驻、支付发起、退款、查询等核心能力,支持多租户、多渠道聚合。

## 第二章 商户入驻

### 2.1 注册流程
登录商户后台,提交营业执照、ICP 备案、法人身份证、对公账户等材料,
审核周期 5-10 个工作日,审核通过后下发商户号 + API 密钥。

### 2.2 配置回调
在商户后台配置回调 URL,确保外网可访问,使用 HTTPS 协议。
回调地址变更需重新审核,审核周期 1 工作日。

## 第三章 接入 API

### 3.1 发起支付
调用统一支付接口,传入商户订单号、支付金额、回调地址、用户标识等参数。
系统返回支付凭证,用户扫码或跳转完成支付。

### 3.2 异步回调
支付完成后,支付网关异步通知商户,商户需在 5 秒内返回 HTTP 200。
回调失败重试 3 次,间隔 1s/3s/10s。

### 3.3 主动查询
商户可主动调用查询接口,通过商户订单号查询支付状态。
建议在回调失败 30 秒后开始查询。

## 第四章 退款流程

### 4.1 退款接口
调用统一退款接口,传入原支付订单号、退款金额、退款原因。
系统返回退款流水号,商户可主动查询退款进度。

### 4.2 退款到账时间
微信/支付宝 1-3 个工作日,银联 3-7 个工作日,节假日顺延。

## 第五章 常见问题

### 5.1 回调延迟
检查商户后台回调 URL 配置,核对签名算法,使用主动查询接口确认最终状态。
如确认已扣款但未回调,可手动触发补单接口。

### 5.2 签名错误
检查 HMAC-SHA256 签名的密钥版本、时间戳、随机数是否正确。
"""


# ============================================================
# Fixtures: Mock 检索组件
# ============================================================

# spec 用 shim 类: pydantic 校验(BaseRetriever/VectorStore/BaseChatModel 的
# isinstance 检查)要求 mock 具备真实类型, 同时又需要 embed_documents 等
# 额外方法供 chunking 测试复用 → 用一个实现全部抽象方法的最小子类做 spec
from langchain_core.vectorstores import VectorStore
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel


class _SpecVectorStore(VectorStore):
    """仅用于 MagicMock(spec=...) 的最小 VectorStore 实现(不实例化)"""

    def add_texts(self, texts, metadatas=None, **kwargs):
        raise NotImplementedError

    def similarity_search(self, query, k=4, **kwargs):
        raise NotImplementedError

    @classmethod
    def from_texts(cls, texts, embedding, metadatas=None, **kwargs):
        raise NotImplementedError


@pytest.fixture
def mock_vector_store(sample_docs):
    """Mock 向量库:检索返回固定 Document 列表(spec=VectorStore 通过 pydantic 校验)"""
    store = MagicMock(spec=_SpecVectorStore)
    store.search.return_value = {
        "ids": [[d.metadata["source"] for d in sample_docs]],
        "documents": [[d.page_content for d in sample_docs]],
        "distances": [[1.0 - d.metadata["score"] for d in sample_docs]],
        "metadatas": [[d.metadata for d in sample_docs]],
    }
    store.similarity_search.return_value = list(sample_docs)
    return store


@pytest.fixture
def mock_bm25_index(sample_docs):
    """Mock BM25 索引:搜索返回固定结果"""
    index = MagicMock()
    index.search.return_value = [
        {"id": d.metadata["source"], "text": d.page_content, "score": d.metadata["score"]}
        for d in sample_docs
    ]
    return index


class _EmbedFakeChatModel(GenericFakeChatModel):
    """GenericFakeChatModel + embed 能力(供 chunking 测试复用, spec 内省需真实方法)"""

    def embed_documents(self, texts):
        return [[0.1] * 8 for _ in texts]

    def embed_query(self, text):
        return [0.1] * 8


@pytest.fixture
def mock_llm_for_rag():
    """Mock LLM(用于 MultiQuery 改写、Compression 抽取、chunking embedder)

    spec 必须挂在"真实实例"上: langchain 1.x 的 BaseChatModel.profile 是
    model_post_init 写入的实例属性, spec 类拿不到 → pydantic 校验时会
    AttributeError; spec 真实实例则 dir() 覆盖全部运行期属性
    """
    from langchain_core.messages import AIMessage
    real = _EmbedFakeChatModel(
        messages=iter([AIMessage(content="支付网关\n核心支付通道\n对接微信/支付宝")])
    )
    llm = MagicMock(spec=real)
    # 默认返回:query 改写结果
    llm.invoke.return_value = AIMessage(
        content="支付网关\n核心支付通道\n对接微信/支付宝"
    )
    return llm