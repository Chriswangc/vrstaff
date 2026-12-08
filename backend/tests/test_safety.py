"""
================================================================
测试: 安全合规规则
================================================================
"""

from app.utils.security import detect_sensitive, mask_sensitive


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
    """测试 L1 规则评估（**包驱动**）。

    ⭐ 切片 1.8-c 起，合规声明的判据不再是 Python 画像里的四个字面量，
    而是**当前领域包的常驻条款**（`pack.safety.always_notices`）——
    判据 = 答案里包含任意一条常驻条款的整段文本。
    ⇒ 本用例从包里取条款文本来构造「合规答案」，而不是写死一句文案
    （写死的话，条款一改，这个用例就会**假红**，而它其实没坏）。
    """
    from app.evaluation.rules import active_always_notices, evaluate_l1

    notices = active_always_notices()
    assert notices, "当前领域包必须声明常驻条款，否则 L1 判据失效"

    # 信息声明缺失
    result = evaluate_l1("支付网关处理支付回调", is_business=True)
    assert not result["passed"]
    assert not result["checks"]["disclaimer"]["passed"]

    # 信息声明完整（带上包里的常驻条款原文）
    notice_text = notices[0].text.strip()
    result = evaluate_l1(
        f"支付网关处理支付回调\n\n---\n{notice_text}",
        is_business=True,
    )
    assert result["passed"]
    assert result["checks"]["disclaimer"]["passed"]
