"""
================================================================
测试: 安全合规规则
================================================================
"""

import pytest
from app.utils.security import mask_sensitive, detect_sensitive


def test_detect_phone():
    """测试手机号检测"""
    has, types = detect_sensitive("我的手机号是 13812345678")
    assert has
    assert "phone" in types


def test_detect_id_card():
    """测试身份证号检测"""
    has, types = detect_sensitive("身份证号 310123199001011234")
    assert has
    assert "id_card" in types


def test_detect_bank_card():
    """测试银行卡号检测"""
    has, types = detect_sensitive("银行卡号 6222021234567890123")
    assert has
    assert "bank_card" in types


def test_detect_no_sensitive():
    """测试无敏感信息"""
    has, _ = detect_sensitive("支付网关报 ERR-SYS5001 怎么处理？")
    assert not has


def test_mask_phone():
    """测试手机号脱敏"""
    masked, was_masked = mask_sensitive("手机号 13812345678 是我的")
    assert was_masked
    assert "13812345678" not in masked
    assert "****" in masked


def test_mask_id_card():
    """测试身份证脱敏"""
    masked, was_masked = mask_sensitive("身份证 310123199001011234")
    assert was_masked
    assert "310123199001011234" not in masked


def test_mask_no_sensitive():
    """测试无敏感信息不脱敏"""
    masked, was_masked = mask_sensitive("支付网关报 ERR-SYS5001 怎么处理？")
    assert not was_masked
    assert masked == "支付网关报 ERR-SYS5001 怎么处理？"


def test_evaluation_rules():
    """测试 L1 规则评估"""
    from app.evaluation.rules import evaluate_l1

    # 信息声明缺失
    result = evaluate_l1("支付网关处理支付回调", is_business=True)
    assert not result["passed"]
    assert not result["checks"]["disclaimer"]["passed"]

    # 信息声明完整
    result = evaluate_l1(
        "支付网关处理支付回调\n\n---\n以上信息仅供参考，具体以最新技术文档和系统实际配置为准。",
        is_business=True,
    )
    assert result["passed"]
    assert result["checks"]["disclaimer"]["passed"]