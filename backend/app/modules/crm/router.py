"""M11：CRM 七资源、状态机、公海去重与客户设备关联接口。"""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from app.modules.common.deps import UserContext, get_current_user, require_permission
from app.modules.crm import service

router = APIRouter(prefix="/api/crm", tags=["crm"])

#: ⭐ 2026-12-21 评审修复: 资源名 → 单数资源名的**显式**白名单。
#:   之前用 `resource[:-1]` 截尾, 把 opportunities / activities 截成了
#:   `opportunitie` / `activitie`, 拼出的权限码没有任何角色持有 ⇒ 全部 403。
RESOURCE_SINGULARS = {
    "customers": "customer",
    "leads": "lead",
    "contacts": "contact",
    "opportunities": "opportunity",
    "activities": "activity",
    "tasks": "task",
}


class RecordPayload(BaseModel):
    model_config = ConfigDict(extra="allow")


class ReasonPayload(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class AssetPayload(BaseModel):
    asset_no: str


def _require_pool_read(user: UserContext = Depends(get_current_user)) -> UserContext:
    """⭐ 2026-12-21 评审修复: 规约 §6.1 要求「crm:customer:pool:read 或 crm:lead:pool:read」。"""
    if not (
        user.has_permission("crm:customer:pool:read") or user.has_permission("crm:lead:pool:read")
    ):
        raise HTTPException(
            status_code=403,
            detail="Missing permission: crm:customer:pool:read or crm:lead:pool:read",
        )
    return user


@router.get("/lifecycle/duplicates")
def duplicates(user: UserContext = Depends(_require_pool_read)) -> dict:
    return service.list_duplicates(user)


@router.post("/leads/{record_id}/convert")
def convert_lead(
    record_id: str,
    user: UserContext = Depends(require_permission("crm:lead:update")),
) -> dict:
    return service.convert_lead(user, record_id)


@router.post("/opportunities/{record_id}/stage")
def stage_opportunity(
    record_id: str,
    stage: str = Body(embed=True),
    user: UserContext = Depends(require_permission("crm:opportunity:update")),
) -> dict:
    return service.transition_opportunity(user, record_id, stage)


for _resource, _singular in (("customers", "customer"), ("leads", "lead")):

    def _make_release(resource: str = _resource, singular: str = _singular):
        def endpoint(
            record_id: str,
            body: ReasonPayload,
            user: UserContext = Depends(require_permission(f"crm:{singular}:update")),
        ) -> dict:
            return service.release_to_pool(resource, user, record_id, body.reason)

        return endpoint

    def _make_claim(resource: str = _resource, singular: str = _singular):
        def endpoint(
            record_id: str,
            user: UserContext = Depends(require_permission(f"crm:{singular}:update")),
        ) -> dict:
            return service.claim_from_pool(resource, user, record_id)

        return endpoint

    router.add_api_route(
        f"/{_resource}/{{record_id}}/release",
        _make_release(),
        methods=["POST"],
        name=f"release_{_singular}",
    )
    router.add_api_route(
        f"/{_resource}/{{record_id}}/claim",
        _make_claim(),
        methods=["POST"],
        name=f"claim_{_singular}",
    )


@router.get("/customers/{customer_id}/assets")
def customer_assets(
    customer_id: str,
    user: UserContext = Depends(require_permission("crm:customer:read")),
) -> dict:
    return service.list_customer_assets(customer_id, user)


@router.post("/customers/{customer_id}/assets", status_code=201)
def add_customer_asset(
    customer_id: str,
    body: AssetPayload,
    user: UserContext = Depends(require_permission("crm:customer:update")),
) -> dict:
    return service.attach_customer_asset(customer_id, body.asset_no, user)


@router.delete("/customers/{customer_id}/assets/{asset_no}")
def remove_customer_asset(
    customer_id: str,
    asset_no: str,
    user: UserContext = Depends(require_permission("crm:customer:update")),
) -> dict:
    return service.detach_customer_asset(customer_id, asset_no, user)


def _register_resource(resource: str) -> None:
    singular = RESOURCE_SINGULARS[resource]

    def list_endpoint(
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=20, ge=1, le=100),
        query: str | None = None,
        include_pool: bool = False,
        status: str | None = None,
        user: UserContext = Depends(require_permission(f"crm:{singular}:read")),
    ) -> dict:
        return service.list_records(
            resource,
            user,
            page=page,
            page_size=page_size,
            query=query,
            include_pool=include_pool,
            status=status,
        ).model_dump()

    def create_endpoint(
        body: RecordPayload,
        user: UserContext = Depends(require_permission(f"crm:{singular}:create")),
    ) -> dict:
        return service.create_record(resource, user, body.model_dump(exclude_unset=True))

    def get_endpoint(
        record_id: str,
        user: UserContext = Depends(require_permission(f"crm:{singular}:read")),
    ) -> dict:
        return service.get_record(resource, user, record_id)

    def patch_endpoint(
        record_id: str,
        body: RecordPayload,
        user: UserContext = Depends(require_permission(f"crm:{singular}:update")),
    ) -> dict:
        return service.update_record(resource, user, record_id, body.model_dump(exclude_unset=True))

    def delete_endpoint(
        record_id: str,
        user: UserContext = Depends(require_permission(f"crm:{singular}:delete")),
    ) -> dict:
        return service.delete_record(resource, user, record_id)

    prefix = f"/{resource}"
    router.add_api_route(prefix, list_endpoint, methods=["GET"], name=f"list_{resource}")
    router.add_api_route(
        prefix, create_endpoint, methods=["POST"], status_code=201, name=f"create_{resource}"
    )
    router.add_api_route(
        f"{prefix}/{{record_id}}", get_endpoint, methods=["GET"], name=f"get_{resource}"
    )
    router.add_api_route(
        f"{prefix}/{{record_id}}", patch_endpoint, methods=["PATCH"], name=f"patch_{resource}"
    )
    router.add_api_route(
        f"{prefix}/{{record_id}}", delete_endpoint, methods=["DELETE"], name=f"delete_{resource}"
    )


for _resource in ("customers", "leads", "contacts", "opportunities", "activities", "tasks"):
    _register_resource(_resource)
