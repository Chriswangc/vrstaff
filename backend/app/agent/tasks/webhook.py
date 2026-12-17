"""
================================================================
模块名: app/agent/tasks/webhook.py
作用: 事件入口的**验签**（纯函数）—— 规约决策 39
级别: 数字员工重构 · 切片 3
对应 SPEC: specs/anthropic-alignment-refactor-spec.md · 决策 39
对应测试: tests/tasks/test_webhook_guard.py

设计思路:
  1. ⭐ 决策 39：「**事件入口只留一条** —— webhook 验签（缺密钥时如实标注
     未验签）+ 事件去重 → 建任务。LLM 二筛与投机执行删除。」
     ⇒ 本模块只保留**验签**这一件事（纯函数、零 LLM、零 I/O）。
  2. ⭐ 三态（verified / invalid / unverified）必须保留：
     「验过」与「没验」不是一回事，「验了但不对」更要拒绝。
     缺 secret ⇒ **如实标注未验签**并继续（不假装验过）——
     边界承诺做不到的能力比不做更糟。
  3. ⭐ 密钥走**环境变量**（决策：切片 3 的三项产品决定之一）：
     `WEBHOOK_SECRET_<SOURCE>`；旧名 `TRIGGER_SECRET_<SOURCE>` 作为**兼容回退**
     （Trigger 管线随切片 3 删除，但已部署环境的变量名不该被静默忽略 ——
     静默忽略 = 验签从"验过"悄悄退化成"没验"，且没有任何报错）。
================================================================
"""

from __future__ import annotations

import hashlib
import hmac
import os

#: webhook 签名头
SIGNATURE_HEADER = "X-Signature"

#: 验签结论三态
VERIFIED = "verified"
INVALID = "invalid"
UNVERIFIED = "unverified"


def webhook_secret(source: str) -> str | None:
    """source 对应的 HMAC secret（环境变量 `WEBHOOK_SECRET_<SOURCE 大写>`）。

    ⭐ 旧名 `TRIGGER_SECRET_<SOURCE>` 作为**兼容回退**：
      Trigger 收件箱随切片 3 删除，但它**已经部署**的环境变量还在 ——
      静默忽略那个名字 ⇒ 已验签的通道悄悄退化成"未验签"，且不报错。
      ⇒ 优先新名，找不到再回落旧名。
    """
    key = source.upper()
    return os.environ.get(f"WEBHOOK_SECRET_{key}") or os.environ.get(f"TRIGGER_SECRET_{key}")


def verify_signature(*, secret: str | None, body: bytes, signature: str | None) -> str:
    """HMAC-SHA256(hex) 验签。三态：verified / invalid / unverified。

    - secret 未配置 → unverified（**不拒绝** —— 如实声明，调用方与审计
      都知道这条没验过；拒绝会让"还没配 secret"变成"整个通道不可用"）。
    - secret 已配置但签名缺失/不匹配 → invalid（**拒绝**）。
    """
    if not secret:
        return UNVERIFIED
    if not signature:
        return INVALID
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    # compare_digest 防时序侧信道；大小写都认（hex 约定小写，但不因大写拒）
    if hmac.compare_digest(expected, signature.strip().lower()):
        return VERIFIED
    return INVALID
