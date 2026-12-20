"""
模块名: modules.common.pagination
作用: 新接口统一分页模型。
对应 SPEC: specs/doccrm-alignment-refactor-spec.md · §6.4
"""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    page: int
    page_size: int
    total: int
    total_pages: int


class PaginationQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)

    def offset(self) -> int:
        return (self.page - 1) * self.page_size
