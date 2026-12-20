"""
模块名: modules.common.errors
作用: 新接口统一的业务错误与响应形状。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · §6.4
"""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """业务错误；全局 handler 渲染为 `{detail: {code, message, hint?}}`。"""

    def __init__(self, status_code: int, code: str, message: str, hint: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.hint = hint


async def api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
    detail: dict[str, str] = {"code": exc.code, "message": exc.message}
    if exc.hint:
        detail["hint"] = exc.hint
    return JSONResponse(status_code=exc.status_code, content={"detail": detail})
