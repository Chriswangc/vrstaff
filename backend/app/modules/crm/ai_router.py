"""M15：CRM AI 与文档绑定接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.modules.common.deps import UserContext, require_permission
from app.modules.crm import insights

router = APIRouter(prefix="/api", tags=["crm-ai"])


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
    document_id: str, _user: UserContext = Depends(require_permission("doc:write"))
) -> dict:
    return insights.get_bindings(document_id)


@router.put("/documents/{document_id}/bindings")
def put_document_bindings(
    document_id: str,
    body: BindingsBody,
    user: UserContext = Depends(require_permission("doc:write")),
) -> dict:
    return insights.put_bindings(document_id, [item.model_dump() for item in body.items], user)
