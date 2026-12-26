"""
================================================================
模块名: app/modules/ontology_contract/router.py
作用: L2 本体契约的 REST 面 —— 读取 / 修订 / 对齐复核 / AO 离线初稿导入
级别: 接口层 · 本体契约
对应 SPEC: VRstaff 工业垂类四层架构重构计划 §2.4 / S2
================================================================

设计思路:
  1. ⭐ **权限两档与旧本体代理同口径**：读 `ontology:read`、
     写 `ontology:manage`（admin/editor 有，viewer 无）。
  2. ⭐ **保存语义**（委托 `ContractService`）：
     校验 → 快照旧版 → 原子写 → 刷新缓存；不合法 422、版本冲突 409、
     快照失败 500（原文件保持不动）。**进程内 asyncio 锁**串行化写入。
  3. ⭐ **冻结语义**：读取返回当前版本哈希（sha256）；`PUT`/复核必须带
     `base_version`（乐观并发）。已开始的对话轮/任务持有旧 bundle 不受影响。
  4. ⭐ **初稿导入不覆盖正式契约**：`POST /api/ontology/draft-import` 只返回
     草案 YAML + 结构 diff + 上游限制说明；正式修改仍需人工走 `PUT`。

端点:
  GET  /api/ontology/contract                             读取契约 + 版本 + 原文
  PUT  /api/ontology/contract                             保存修订（base_version）
  POST /api/ontology/contract/alignments/{id}/review      对齐复核批准/驳回
  POST /api/ontology/draft-import                         AO 离线初稿（草案 + diff）

运行方式: 由 `app/main.py` 注册。
================================================================
"""

from __future__ import annotations

import asyncio
import weakref
from typing import Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse

from app.api.deps import UserContext, require_permission
from app.ontology.alignment import REVIEW_STATES
from app.ontology.contract import ContractError
from app.ontology.service import (
    ContractService,
    MissingBaseVersion,
    SaveFailed,
    SnapshotFailed,
    UnknownAlignment,
    VersionConflict,
    get_contract_service,
)

router = APIRouter(prefix="/api/ontology", tags=["ontology-contract"])

READ = Depends(require_permission("ontology:read"))
WRITE = Depends(require_permission("ontology:manage"))

#: 每个事件循环一把写入锁（进程内串行化保存/复核；跨线程另有服务层 RLock 兜底）。
#: ⚠️ 弱引用键：事件循环被回收后条目自动消失，不会随 loop id 无限增长（J11）。
_SAVE_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def _save_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _SAVE_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _SAVE_LOCKS[loop] = lock
    return lock


def _err(status: int, error: str, *, hint: str = "", **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {"error": error}
    if hint:
        body["hint"] = hint
    body.update(extra)
    return JSONResponse(status_code=status, content=body)


def _map_service_error(exc: Exception) -> JSONResponse:
    """把服务层异常映射成 HTTP 响应（**唯一**映射口径）。"""
    if isinstance(exc, MissingBaseVersion):
        return _err(422, "base_version_required", hint=str(exc))
    if isinstance(exc, VersionConflict):
        return _err(
            409,
            "version_conflict",
            hint="契约已被其他保存操作更新，请重新读取后再提交",
            current_version=exc.current_version,
        )
    if isinstance(exc, ContractError):
        return _err(
            422,
            "contract_invalid",
            hint="契约校验未通过（原文件未被修改）",
            errors=exc.to_dicts(),
        )
    if isinstance(exc, UnknownAlignment):
        return _err(404, "alignment_not_found", hint=str(exc))
    if isinstance(exc, SnapshotFailed):
        return _err(500, "snapshot_failed", hint=str(exc))
    if isinstance(exc, SaveFailed):
        return _err(500, "save_failed", hint=str(exc))
    raise


# ============================================================
# 读取 / 保存
# ============================================================


@router.get("/contract")
def get_contract(user: UserContext = READ) -> dict[str, Any]:
    """读取当前契约：版本哈希 + 结构化契约 + 原文 YAML。"""
    return get_contract_service().bundle().to_payload()


@router.put("/contract")
async def put_contract(
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Any:
    """保存契约修订（必须带 `base_version`；版本不一致 ⇒ 409）。"""
    base_version = body.get("base_version")
    if not isinstance(base_version, str) or not base_version.strip():
        return _err(
            422,
            "base_version_required",
            hint="保存契约必须带 base_version（读取契约时返回的 version 哈希）",
        )
    if "yaml" in body:
        yaml_text = body.get("yaml")
        if not isinstance(yaml_text, str) or not yaml_text.strip():
            return _err(422, "yaml_required", hint="yaml 必须是非空字符串")
    elif "contract" in body:
        if not isinstance(body.get("contract"), dict):
            return _err(422, "contract_must_be_object", hint="contract 必须是 JSON 对象")
        import yaml

        yaml_text = yaml.safe_dump(body["contract"], allow_unicode=True, sort_keys=False)
    else:
        return _err(422, "contract_or_yaml_required", hint="请求体需要 yaml 或 contract 字段")

    service = get_contract_service()
    async with _save_lock():
        try:
            bundle = await asyncio.to_thread(
                service.save_yaml,
                yaml_text,
                base_version=base_version,
                actor=user.username,
            )
        except (
            MissingBaseVersion,
            VersionConflict,
            ContractError,
            SnapshotFailed,
            SaveFailed,
        ) as exc:
            return _map_service_error(exc)
    return bundle.to_payload()


@router.post("/contract/alignments/{alignment_id}/review")
async def review_alignment(
    alignment_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Any:
    """对齐复核：`review` 取 pending / approved / rejected，必须带 `base_version`。"""
    review = body.get("review")
    if review not in REVIEW_STATES:
        return _err(
            422,
            "invalid_review",
            hint=f"review 必须是 {list(REVIEW_STATES)} 之一",
        )
    base_version = body.get("base_version")
    if not isinstance(base_version, str) or not base_version.strip():
        return _err(422, "base_version_required", hint="复核必须带 base_version")

    service = get_contract_service()
    async with _save_lock():
        try:
            bundle = await asyncio.to_thread(
                service.review_alignment,
                alignment_id,
                review,
                base_version=base_version,
                actor=user.username,
            )
        except (
            MissingBaseVersion,
            VersionConflict,
            ContractError,
            UnknownAlignment,
            SnapshotFailed,
            SaveFailed,
        ) as exc:
            return _map_service_error(exc)
        except ValueError as exc:
            return _err(422, "invalid_review", hint=str(exc))
    return bundle.to_payload()


# ============================================================
# AO 离线初稿导入（不覆盖正式契约）
# ============================================================


@router.post("/draft-import")
def draft_import(
    body: dict[str, Any] = Body(default_factory=dict),
    user: UserContext = WRITE,
) -> JSONResponse:
    """拉取 AO 术语/规则生成契约草案 + diff（只落草案文件，不改正式契约）。"""
    from app.ontology import draft_import as draft_mod

    database_name = str(body.get("database_name") or "")
    base_version = body.get("base_version")
    service: ContractService = get_contract_service()
    try:
        result = service.draft_import(
            database_name=database_name,
            base_version=base_version
            if isinstance(base_version, str) and base_version.strip()
            else None,
        )
    except VersionConflict as exc:
        return _map_service_error(exc)
    except draft_mod.DraftNotConfigured as exc:
        return _err(503, "ontology_not_configured", hint=str(exc))
    except draft_mod.DraftUpstreamError as exc:
        return _err(
            502,
            "ontology_upstream_error",
            upstream_status=exc.status,
            endpoint=exc.endpoint,
            hint=str(exc),
        )
    except draft_mod.DraftResponseError as exc:
        return _err(
            502,
            "ontology_upstream_invalid_response",
            endpoint=exc.endpoint,
            hint=str(exc),
        )
    except draft_mod.DraftImportError as exc:
        return _err(502, "ontology_draft_import_failed", hint=str(exc))
    return JSONResponse(status_code=201, content=result)
