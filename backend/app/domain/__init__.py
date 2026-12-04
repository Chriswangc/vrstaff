"""
================================================================
模块名: app/domain/__init__.py
作用: 领域配置子系统的公开入口
================================================================
设计思路:
  只导出 DomainProfile 类型与加载/校验入口, **不导出任何具体 profile 对象**。
  理由: 业务侧一律经 get_profile() 拿单例; 直接 import profiles.it_support
  会绕过启动期校验 —— 校验是"配置漏了就在启动时炸"的唯一保障。

公开 seam:
  - spec 里的 dataclass（写新 profile 时用）
  - get_profile() / available_profiles() / reset_cache()
  - DomainProfileError（调用方需要区分"配置错"与"运行故障"时）

运行方式:
  python -m app.domain.loader
================================================================
"""

from app.domain.loader import (
    DomainProfileError,
    available_profiles,
    get_profile,
    reset_cache,
)
from app.domain.spec import (
    DiagnosticSpec,
    DomainProfile,
    EntityTypeSpec,
    IntentSpec,
    KGSpec,
    RoleSpec,
    SafetySpec,
    TransferSpec,
)

__all__ = [
    "DomainProfile",
    "DomainProfileError",
    "RoleSpec",
    "IntentSpec",
    "EntityTypeSpec",
    "KGSpec",
    "TransferSpec",
    "SafetySpec",
    "DiagnosticSpec",
    "get_profile",
    "available_profiles",
    "reset_cache",
]
