"""M15：CRM AI 与文档绑定接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.modules.common.deps import UserContext, require_permission
from app.modules.common.errors import ApiError
from app.modules.crm import insights
from app.modules.crm.service import get_record

router = APIRouter(prefix="/api", tags=["crm-ai"])


def _ensure_document_visible(document_id: str, user: UserContext) -> None:
    """⭐ 2026-12-21 评审修复: 文档绑定不能绕过文档 ACL (与 documents 模块同口径, 无权返 404)。"""
    from app.knowledge.ingestion.ingest import get_document
    from app.permissions.checker import check_document_permission
    from app.permissions.row_adapter import to_checkable_doc
    from app.permissions.user_dict import user_dict_for_permissions

    doc = get_document(document_id)
    if not doc:
        raise ApiError(404, "crm.document.not_found", "文档不存在")
    allowed, _ = check_document_permission(
        to_checkable_doc(doc, context="modules/crm/ai_router.py:bindings"),
        user_dict_for_permissions(user),
    )
    if not allowed:
        raise ApiError(404, "crm.document.not_found", "文档不存在")


class AskBody(BaseModel):
    question: str = Field(min_length=1)
    subject_type: str | None = None
    subject_id: str | None = None


class Binding(BaseModel):
    subject_type: str
    subject_id: str


class BindingsBody(BaseModel):
    items: list[Binding] = Field(default_factory=list)


@router.post("/crm/insights/{subject_type}/{subject_id}")
def insight(
    subject_type: str,
    subject_id: str,
    user: UserContext = Depends(require_permission("crm:intelligence:use")),
) -> dict:
    return insights.summarize(subject_type, subject_id, user)


@router.post("/intelligence/ask")
def intelligence_ask(
    body: AskBody, user: UserContext = Depends(require_permission("crm:intelligence:use"))
) -> dict:
    return insights.ask(body.question, user, body.subject_type, body.subject_id)


@router.get("/documents/{document_id}/bindings")
def document_bindings(
    document_id: str, user: UserContext = Depends(require_permission("doc:write"))
) -> dict:
    _ensure_document_visible(document_id, user)
    return insights.get_bindings(document_id)


@router.put("/documents/{document_id}/bindings")
def put_document_bindings(
    document_id: str,
    body: BindingsBody,
    user: UserContext = Depends(require_permission("doc:write")),
) -> dict:
    _ensure_document_visible(document_id, user)
    for item in body.items:
        # ⭐ 2026-12-21 评审修复: 绑定的业务对象必须存在且在用户数据范围内。
        resource = insights.SUBJECT_RESOURCE.get(item.subject_type)
        if not resource:
            raise ApiError(422, "crm.binding.subject.invalid", f"不支持的绑定对象类型 {item.subject_type}")
        get_record(resource, user, item.subject_id)
    return insights.put_bindings(document_id, [item.model_dump() for item in body.items], user)
