"""M14：报价 / 合同 / 回款接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict

from app.modules.common.deps import UserContext, require_permission
from app.modules.finance import service

router = APIRouter(prefix="/api/finance", tags=["finance"])


class Payload(BaseModel):
    model_config = ConfigDict(extra="allow")


class ItemPayload(BaseModel):
    asset_no: str
    description: str = ""


for _kind, _singular in (("quotes", "quote"), ("contracts", "contract"), ("payments", "payment")):

    def _make(kind: str = _kind, singular: str = _singular):
        def list_endpoint(
            page: int = Query(default=1, ge=1),
            page_size: int = Query(default=20, ge=1, le=100),
            query: str | None = None,
            contract_id: str | None = None,
            user: UserContext = Depends(require_permission(f"crm:{singular}:read")),
        ) -> dict:
            return service.list_records(
                kind, user, page, page_size, query, contract_id
            ).model_dump()

        def create_endpoint(
            body: Payload, user: UserContext = Depends(require_permission(f"crm:{singular}:create"))
        ) -> dict:
            return service.create_record(kind, user, body.model_dump(exclude_unset=True))

        def get_endpoint(
            record_id: str, user: UserContext = Depends(require_permission(f"crm:{singular}:read"))
        ) -> dict:
            return service.get_record(kind, user, record_id)

        def patch_endpoint(
            record_id: str,
            body: Payload,
            user: UserContext = Depends(require_permission(f"crm:{singular}:update")),
        ) -> dict:
            return service.update_record(kind, user, record_id, body.model_dump(exclude_unset=True))

        def delete_endpoint(
            record_id: str,
            user: UserContext = Depends(require_permission(f"crm:{singular}:delete")),
        ) -> dict:
            return service.delete_record(kind, user, record_id)

        base = f"/{kind}"
        router.add_api_route(base, list_endpoint, methods=["GET"], name=f"list_{kind}")
        router.add_api_route(
            base, create_endpoint, methods=["POST"], status_code=201, name=f"create_{kind}"
        )
        router.add_api_route(
            f"{base}/{{record_id}}", get_endpoint, methods=["GET"], name=f"get_{kind}"
        )
        router.add_api_route(
            f"{base}/{{record_id}}", patch_endpoint, methods=["PATCH"], name=f"patch_{kind}"
        )
        router.add_api_route(
            f"{base}/{{record_id}}", delete_endpoint, methods=["DELETE"], name=f"delete_{kind}"
        )

    _make()


for _kind, _singular in (("quotes", "quote"), ("contracts", "contract")):

    def _make_submit(kind: str = _kind, singular: str = _singular):
        def endpoint(
            record_id: str,
            user: UserContext = Depends(require_permission(f"crm:{singular}:update")),
        ) -> dict:
            return service.submit_record(kind, user, record_id)

        return endpoint

    router.add_api_route(
        f"/{_kind}/{{record_id}}/submit", _make_submit(), methods=["POST"], name=f"submit_{_kind}"
    )

    def _make_revisions(kind: str = _kind, singular: str = _singular):
        def endpoint(
            record_id: str, user: UserContext = Depends(require_permission(f"crm:{singular}:read"))
        ) -> dict:
            return service.revisions(kind, user, record_id)

        return endpoint

    router.add_api_route(
        f"/{_kind}/{{record_id}}/revisions",
        _make_revisions(),
        methods=["GET"],
        name=f"revisions_{_kind}",
    )


@router.get("/contracts/{contract_id}/items")
def get_items(
    contract_id: str, user: UserContext = Depends(require_permission("crm:contract:read"))
) -> dict:
    return service.list_items(contract_id, user)


@router.post("/contracts/{contract_id}/items", status_code=201)
def add_item(
    contract_id: str,
    body: ItemPayload,
    user: UserContext = Depends(require_permission("crm:contract:update")),
) -> dict:
    return service.add_item(contract_id, body.asset_no, body.description, user)


@router.delete("/contracts/{contract_id}/items/{item_id}")
def remove_item(
    contract_id: str,
    item_id: str,
    user: UserContext = Depends(require_permission("crm:contract:update")),
) -> dict:
    return service.remove_item(contract_id, item_id, user)
