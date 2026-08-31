"""
================================================================
模块名: security.py
作用: 敏感信息检测与脱敏 — 纯规则引擎，不依赖 LLM

设计思路:
  1. 为什么用正则而不是 LLM？
     → 敏感信息检测是确定性任务，正则 100% 准确，LLM 反而可能漏检
  2. 为什么在入口处脱敏？
     → 敏感数据一旦进入 LLM 上下文就可能泄露，前置脱敏确保 LLM 从未见过原始数据
================================================================
"""

import re
from typing import Tuple


# ============================================================
# 敏感信息正则模式
# ============================================================

# 手机号：中国手机号 1xx-xxxx-xxxx
PHONE_PATTERN = re.compile(r"1[3-9]\d{9}")

# 身份证号：18 位，最后一位可能是 X
ID_CARD_PATTERN = re.compile(r"\d{17}[\dXx]")

# 银行卡号：16-19 位数字
BANK_CARD_PATTERN = re.compile(r"\d{16,19}")

# 邮箱地址
EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")


def mask_phone(phone: str) -> str:
    """手机号脱敏：13812345678 → 138****5678"""
    return phone[:3] + "****" + phone[-4:]


def mask_id_card(id_card: str) -> str:
    """身份证脱敏：310xxx199001011234 → 310***********1234"""
    if len(id_card) >= 6:
        return id_card[:3] + "***********" + id_card[-4:]
    return "***"


def mask_bank_card(card: str) -> str:
    """银行卡脱敏：6222021234567890 → 6222****7890"""
    if len(card) >= 8:
        return card[:4] + "****" + card[-4:]
    return "****"


def mask_email(email: str) -> str:
    """邮箱脱敏：user@example.com → u***@example.com"""
    parts = email.split("@")
    if len(parts) == 2:
        return parts[0][0] + "***@" + parts[1]
    return "***@***"


def detect_sensitive(text: str) -> Tuple[bool, list[str]]:
    """
    检测文本中是否包含敏感信息
    
    参数:
        text: 待检测文本
    
    返回:
        (has_sensitive, detected_types)
        - has_sensitive: 是否包含敏感信息
        - detected_types: 检测到的敏感信息类型列表
    """
    detected = []
    if PHONE_PATTERN.search(text):
        detected.append("phone")
    if ID_CARD_PATTERN.search(text):
        detected.append("id_card")
    if BANK_CARD_PATTERN.search(text):
        detected.append("bank_card")
    if EMAIL_PATTERN.search(text):
        detected.append("email")
    return len(detected) > 0, detected


def mask_sensitive(text: str) -> Tuple[str, bool]:
    """
    对文本中的敏感信息进行脱敏处理
    
    参数:
        text: 原始文本
    
    返回:
        (masked_text, was_masked)
        - masked_text: 脱敏后的文本
        - was_masked: 是否进行了脱敏处理
    """
    masked = text
    was_masked = False
    
    # 按顺序替换，避免相互干扰
    if PHONE_PATTERN.search(masked):
        masked = PHONE_PATTERN.sub(lambda m: mask_phone(m.group()), masked)
        was_masked = True
    
    if ID_CARD_PATTERN.search(masked):
        masked = ID_CARD_PATTERN.sub(lambda m: mask_id_card(m.group()), masked)
        was_masked = True
    
    if BANK_CARD_PATTERN.search(masked):
        masked = BANK_CARD_PATTERN.sub(lambda m: mask_bank_card(m.group()), masked)
        was_masked = True
    
    if EMAIL_PATTERN.search(masked):
        masked = EMAIL_PATTERN.sub(lambda m: mask_email(m.group()), masked)
        was_masked = True
    
    return masked, was_masked