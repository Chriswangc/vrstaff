"""M16：客户运营三资源接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.modules.common.deps import UserContext, require_permission
from app.modules.customer_ops import service

router = APIRouter(prefix="/api", tags=["customer-ops"])


class Payload(BaseModel):
    model_config = ConfigDict(extra="allow")


for _path, _kind, _resource in (
    ("service/tickets", "service_tickets", "ticket"),
    ("deliveries", "deliveries", "delivery"),
    ("customer-success", "success_plans", "success"),
):

    def _make(path: str = _path, kind: str = _kind, resource: str = _resource):
        def list_endpoint(
            page: int = Query(default=1, ge=1),
            page_size: int = Query(default=20, ge=1, le=100),
            user: UserContext = Depends(require_permission(f"ops:{resource}:read")),
        ) -> dict:
            return service.list_records(kind, user, page, page_size).model_dump()

        def create_endpoint(
            body: Payload, user: UserContext = Depends(require_permission(f"ops:{resource}:create"))
        ) -> dict:
            return service.create_record(kind, user, body.model_dump(exclude_unset=True))

        router.add_api_route(f"/{path}", list_endpoint, methods=["GET"], name=f"list_{kind}")
        router.add_api_route(
            f"/{path}", create_endpoint, methods=["POST"], status_code=201, name=f"create_{kind}"
        )

    _make()


@router.post("/service/tickets/{ticket_id}/work-order")
def ticket_work_order(
    ticket_id: str, user: UserContext = Depends(require_permission("equipment:operate"))
) -> dict:
    return service.create_ticket_work_order(ticket_id, user)
