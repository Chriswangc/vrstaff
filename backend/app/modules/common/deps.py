"""
模块名: modules.common.deps
作用: 统一再导出业务模块使用的当前用户与权限依赖。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · 决策 25
"""

from app.api.deps import UserContext, get_current_user, require_permission

__all__ = ["UserContext", "get_current_user", "require_permission"]
