"""
================================================================
模块名: app/api/ontology.py
作用: 本体（旁路部署的 Auto Ontology）的 REST 面 —— 读转发 + 写转发 + 副作用闸门
级别: 知识库 · 本体
对应测试: tests/test_ontology_api.py / tests/test_ontology_guard.py

设计思路:
  1. ⭐ **这是代理, 不是第二个真相源**: 术语 / 属性 / 图 / rules / tags / zones
     的模型全部在 AO 里。本文件**不声明**它们的 pydantic 形状 ——
     声明一份就多一个会与 AO 漂的真相源。请求体**原样转发**, 由 AO 校验。
  2. ⭐ **权限两档**: 读 = `ontology:read`（admin/editor/viewer）、
     写 = `ontology:manage`（admin/editor）。与 `workflow:manage` 同口径:
     本体维护是**内容维护**, 不是审批。
  3. ⭐ **状态码映射只有三档**（`_translate`）:
       · 400 / 404 / 409 / 422 等 <500 且非 401/403 ⇒ **原样透传**
         （AO 的冲突详情、校验详情必须原样到前端, 否则界面只能猜）
       · 401 / 403 ⇒ **502**（是 VRstaff 的服务账号凭据被拒, 不是用户没权限 ——
         透传成 403 会让前端把"凭据配错"演成"你没权限"）
       · ≥500 / 连不上 ⇒ **502** `ontology_upstream_error`
     未配置 ⇒ **503** `ontology_not_configured`。
  4. ⚠️ **凭据不回显**: 错误体里只有 AO 的状态码与一句 hint, 不含 token。

⚠️ 为什么 `zones` 那组要单独闸
------------------------------
  AO 的 zones 端点要 AO **用户 id**（`uid` / `created_by` / `admin_uid`）。
  没配 `AO_USER_ID` 时直接转发只会得到一个语义不明的 4xx
  ⇒ 这里**先判、明确报 503**（`ontology_user_id_not_configured`）。

抽象映射:
  端点 ──▶ `_proxy()` ──▶ `AoClient.request()` ──▶ `_translate()`
  副作用端点 ──▶ `OntologyService`（单飞 / 重建闸门 / 快照）

运行方式: 由 `app/main.py` 注册。
"""

from __future__ import annotations

from typing import Any

# ⚠️ `run_in_threadpool` 从 **fastapi** 取, 不从 starlette 取 ——
#   `tests/test_dependency_contract_guard.py` 扫的是「代码里直接 import 的第三方模块
#   有没有在 requirements.txt 里声明」, 而 starlette 只是 fastapi 的传递依赖
#   （我们并没有直接依赖它）。
from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.api.deps import UserContext, require_permission
from app.ontology.client import AoNotConfigured, AoResponse, AoUpstreamError
from app.ontology.service import (
    GenerationBusy,
    GenerationFailed,
    OntologyService,
    RebuildRejected,
    get_service,
)

router = APIRouter(prefix="/api/ontology", tags=["ontology"])

READ = Depends(require_permission("ontology:read"))
WRITE = Depends(require_permission("ontology:manage"))

#: 需要 AO 用户 id 的端点前缀（zones 整组）
_USER_ID_REQUIRED_PREFIX = "/zones"


# ============================================================
# 响应映射
# ============================================================


def _error(status: int, error: str, *, hint: str = "", **extra: Any) -> JSONResponse:
    body: dict[str, Any] = {"error": error}
    if hint:
        body["hint"] = hint
    body.update(extra)
    return JSONResponse(status_code=status, content=body)


def _translate(resp: AoResponse) -> Response:
    """AO 响应 → VRstaff 响应（**唯一**的映射口径）。"""
    if resp.status in (401, 403):
        # ⚠️ 不是"用户没权限" —— 是 VRstaff 的服务账号凭据被 AO 拒了
        return _error(
            502,
            "ontology_upstream_error",
            upstream_status=resp.status,
            hint="AO 拒绝了 VRstaff 的服务账号凭据（检查 AO_API_TOKEN）",
        )
    if resp.status >= 500:
        return _error(
            502,
            "ontology_upstream_error",
            upstream_status=resp.status,
            hint="AO 返回服务端错误",
        )
    # 其余（含 400/404/409/422）原样透传 —— 详情必须原样到前端
    return Response(
        content=resp.content,
        status_code=resp.status,
        media_type=resp.content_type() or "application/json",
    )


def _proxy(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    raw_body: bytes | None = None,
    headers: dict[str, str] | None = None,
    base: str = "api",
    timeout: float | None = None,
) -> Response:
    """把一次请求转发给 AO 并映射响应（读/写转发共用）。"""
    client = get_service().client
    try:
        resp = client.request(
            method,
            path,
            params=params,
            json_body=json_body,
            raw_body=raw_body,
            headers=headers,
            base=base,
            timeout=timeout,
        )
    except AoNotConfigured as exc:
        return _error(503, "ontology_not_configured", hint=str(exc))
    except AoUpstreamError as exc:
        return _error(
            502,
            "ontology_upstream_error",
            upstream_status=exc.status,
            hint=str(exc),
        )
    return _translate(resp)


def _require_user_id() -> JSONResponse | None:
    """zones 那组的前置闸：没配 `AO_USER_ID` ⇒ 明确的 503。"""
    if get_service().client.user_id:
        return None
    return _error(
        503,
        "ontology_user_id_not_configured",
        hint="AO 的 zones 端点需要 AO 用户 id —— 请在 backend/.env 配置 AO_USER_ID",
    )


def _query(request: Request, *, drop: tuple[str, ...] = ()) -> dict[str, Any]:
    """把请求的 query 参数原样收成 dict（多值参数保留成 list）。"""
    out: dict[str, Any] = {}
    for key in request.query_params.keys():
        if key in drop:
            continue
        values = request.query_params.getlist(key)
        out[key] = values if len(values) > 1 else values[0]
    return out


# ============================================================
# 状态 / 快照
# ============================================================


@router.get("/status")
def ontology_status(user: UserContext = READ) -> dict[str, Any]:
    """本体接入状态（**永远 200** —— 「没配/不可达」是状态不是错误）。"""
    return get_service().status()


@router.get("/generation/status")
def generation_status(user: UserContext = READ) -> Response:
    """AO 的语义编译状态。"""
    try:
        return JSONResponse(content=get_service().generation_status())
    except AoNotConfigured as exc:
        return _error(503, "ontology_not_configured", hint=str(exc))
    except AoUpstreamError as exc:
        return _error(502, "ontology_upstream_error", upstream_status=exc.status, hint=str(exc))


@router.get("/snapshots")
def list_snapshots(user: UserContext = READ) -> dict[str, Any]:
    """本地快照清单（落 `VRSTAFF_DATA_DIR`，**不落库**）。"""
    return get_service().list_snapshots()


# ============================================================
# 术语
# ============================================================


@router.get("/terms")
def list_terms(request: Request, user: UserContext = READ) -> Response:
    return _proxy("GET", "/api/terms", params=_query(request))


@router.get("/terms/{term_id}")
def get_term(term_id: str, user: UserContext = READ) -> Response:
    return _proxy("GET", f"/api/terms/{term_id}")


@router.get("/terms/{term_id}/column-attributes")
def list_term_column_attributes(term_id: str, user: UserContext = READ) -> Response:
    return _proxy("GET", f"/api/terms/{term_id}/column-attributes")


@router.get("/terms/{term_id}/details")
def term_details(term_id: str, user: UserContext = READ) -> Response:
    return _proxy("GET", f"/api/terms/{term_id}/details")


@router.get("/terms/{term_id}/path/{other_term_id}")
def term_path(term_id: str, other_term_id: str, user: UserContext = READ) -> Response:
    return _proxy("GET", f"/api/terms/{term_id}/path/{other_term_id}")


@router.patch("/terms/{term_id}")
def patch_term(
    term_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    """改术语。

    ⚠️ AO 的入参**只有** name / description / name_certified /
    description_certified / owner_id —— **没有 synonyms**。请求体原样转发,
    多余字段由 AO 拒（422），这里不替 AO 做过滤（过滤 = 静默丢字段）。
    """
    return _proxy("PATCH", f"/api/terms/{term_id}", json_body=body)


@router.patch("/terms/{term_id}/column-attributes/{attr_id}")
def patch_column_attribute(
    term_id: str,
    attr_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    return _proxy("PATCH", f"/api/terms/{term_id}/column-attributes/{attr_id}", json_body=body)


@router.patch("/nodes/{node_id}")
def patch_node(
    node_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    """改目录节点（表 / 列）的描述与负责人。"""
    return _proxy("PATCH", f"/api/nodes/{node_id}", json_body=body)


# ============================================================
# 图
# ============================================================


@router.get("/graph/semantic")
def semantic_graph(request: Request, user: UserContext = READ) -> Response:
    return _proxy("GET", "/api/exploration/semantic-graph", params=_query(request))


@router.get("/graph/data")
def data_graph(request: Request, user: UserContext = READ) -> Response:
    return _proxy("GET", "/api/exploration/graph", params=_query(request))


@router.get("/tables/{table_id}/details")
def table_details(table_id: str, user: UserContext = READ) -> Response:
    return _proxy("GET", f"/api/tables/{table_id}/details")


# ============================================================
# SQL 属性
# ============================================================


@router.post("/sql-attributes/validate")
def validate_sql_attribute(
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    """校验 SQL 表达式（`{expression, term_id?, attribute_id?}`）。"""
    return _proxy("POST", "/api/sql-attributes/validate", json_body=body)


@router.get("/sql-attributes")
def list_sql_attributes(user: UserContext = READ) -> Response:
    """全部 SQL 属性。

    ⚠️ AO 的列表端点**没有 term 过滤参数** ⇒ 按术语筛选由前端做
      （`term_id` 在每行上）。这里不假装有那个参数。
    """
    return _proxy("GET", "/api/sql-attributes")


@router.get("/sql-attributes/{attr_id}")
def get_sql_attribute(attr_id: str, user: UserContext = READ) -> Response:
    return _proxy("GET", f"/api/sql-attributes/{attr_id}")


@router.get("/sql-attributes/{attr_id}/description-suggestion")
def sql_attribute_description_suggestion(attr_id: str, user: UserContext = READ) -> Response:
    """描述建议（AO 可能回 `{"data": null}` —— 那是「没有建议」, 不是错误）。"""
    return _proxy("GET", f"/api/sql-attributes/{attr_id}/description-suggestion")


@router.post("/sql-attributes")
def create_sql_attribute(
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    return _proxy("POST", "/api/sql-attributes", json_body=body)


@router.put("/sql-attributes/{attr_id}")
def update_sql_attribute(
    attr_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    return _proxy("PUT", f"/api/sql-attributes/{attr_id}", json_body=body)


@router.patch("/sql-attributes/{attr_id}")
def patch_sql_attribute(
    attr_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    return _proxy("PATCH", f"/api/sql-attributes/{attr_id}", json_body=body)


@router.delete("/sql-attributes/{attr_id}")
def delete_sql_attribute(attr_id: str, user: UserContext = WRITE) -> Response:
    return _proxy("DELETE", f"/api/sql-attributes/{attr_id}")


# ============================================================
# 连接
# ============================================================


@router.get("/connections")
def list_connections(user: UserContext = READ) -> Response:
    """连接清单（AO 已剥离凭据 ⇒ **密码不会到这里, 也不进 VRstaff 的库**）。"""
    return _proxy("GET", "/api/connections")


@router.post("/connections")
def create_connection(
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    """新增连接。body = `{"connection": {...}}`（凭据**只转发**, 不落库不进日志）。"""
    return _proxy("POST", "/api/connections", json_body=body)


@router.post("/connections/test")
def test_connection(
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    """测试连接（`{connection, replacing?}`）—— 不会落库。"""
    return _proxy("POST", "/api/connections/test", json_body=body)


@router.put("/connections/{database_name}")
def update_connection(
    database_name: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    return _proxy("PUT", f"/api/connections/{database_name}", json_body=body)


@router.delete("/connections/{database_name}")
def delete_connection(database_name: str, user: UserContext = WRITE) -> Response:
    return _proxy("DELETE", f"/api/connections/{database_name}")


# ============================================================
# 生成（副作用 —— 走 service 的闸门）
# ============================================================


@router.post("/generation/start")
def start_generation(
    body: dict[str, Any] = Body(default_factory=dict),
    user: UserContext = WRITE,
) -> Response:
    """增量生成: **先自动落快照** → ingest → 编译。

    body: `{"database_name": "..."}`（缺省用包声明的默认连接）。
    """
    database_name = str(body.get("database_name") or _default_connection())
    if not database_name:
        return _error(422, "database_name_required", hint="没有默认连接, 必须显式指定 database_name")
    return _run_generation(lambda svc: svc.start_generation(database_name))


@router.post("/generation/rebuild")
def rebuild(
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    """全量重建: 二次确认 + **必须先有人工导出的新鲜快照**。

    body: `{"database_name", "confirm": true, "snapshot_id"}`
    """
    database_name = str(body.get("database_name") or _default_connection())
    if not database_name:
        return _error(422, "database_name_required", hint="没有默认连接, 必须显式指定 database_name")
    # ⭐ 2026-12-16 评审修复: **严格 `is True`** —— body 未做类型校验,
    #   `bool("false")` 为真 ⇒ 字符串 "false" 也会通过二次确认闸门。
    confirm = body.get("confirm") is True
    snapshot_id = str(body.get("snapshot_id") or "")

    def _run(svc: OntologyService) -> dict[str, Any]:
        return svc.rebuild(database_name, confirm=confirm, snapshot_id=snapshot_id)

    return _run_generation(_run)


def _default_connection() -> str:
    return get_service().status().get("default_connection") or ""


def _run_generation(fn) -> Response:
    """跑一次生成动作并映射它的四种失败。"""
    try:
        return JSONResponse(status_code=202, content=fn(get_service()))
    except RebuildRejected as exc:
        return _error(409, exc.code, hint=exc.message)
    except GenerationBusy as exc:
        return _error(409, "generation_already_running", hint=str(exc))
    except GenerationFailed as exc:
        return _error(502, "ontology_snapshot_failed", hint=str(exc))
    except AoNotConfigured as exc:
        return _error(503, "ontology_not_configured", hint=str(exc))
    except AoUpstreamError as exc:
        return _error(502, "ontology_upstream_error", upstream_status=exc.status, hint=str(exc))


# ============================================================
# 导入 / 导出
# ============================================================


@router.post("/model/export")
def export_model(
    body: dict[str, Any] = Body(default_factory=dict),
    user: UserContext = WRITE,
) -> Response:
    """导出模型（YAML 或 zip）。`snapshot: true` 时顺手落一份本地快照。

    ⚠️ 返回的是**二进制/文本原件**, 不是 JSON —— 前端要按 blob 下载。
    """
    databases = body.get("databases") or []
    if not isinstance(databases, list):
        return _error(422, "databases_must_be_list", hint="databases 必须是字符串数组")
    fmt = str(body.get("format") or "auto_ontology")
    include_ontology = bool(body.get("include_ontology", True))
    want_snapshot = bool(body.get("snapshot", False))

    try:
        resp, saved = get_service().export_model(
            databases=[str(d) for d in databases],
            fmt=fmt,
            include_ontology=include_ontology,
            snapshot=want_snapshot,
        )
    except ValueError as exc:
        return _error(422, "unknown_export_format", hint=str(exc))
    except AoNotConfigured as exc:
        return _error(503, "ontology_not_configured", hint=str(exc))
    except AoUpstreamError as exc:
        return _error(502, "ontology_upstream_error", upstream_status=exc.status, hint=str(exc))

    out = _translate(resp)
    if saved is not None:
        out.headers["X-VRstaff-Snapshot-Id"] = saved.id
    return out


@router.post("/model/import")
async def import_model(
    request: Request,
    replace: bool = True,
    embed: bool = True,
    user: UserContext = WRITE,
) -> Response:
    """导入模型。

    两种入参都支持（与 AO 一致）:
      · `multipart/form-data` 的 `file` 字段（**zip / Ossie 必须走这条**）
      · 原始 YAML body（`application/x-yaml` / `text/yaml`）

    ⚠️ AO 的冲突（409）与忙（503）**原样透传** —— 前端要能显示冲突详情并让
      用户选 `replace`。
    """
    content_type = request.headers.get("content-type", "")
    params = {"replace": str(bool(replace)).lower(), "embed": str(bool(embed)).lower()}

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            return _error(422, "file_required", hint="multipart 导入必须带 file 字段")
        content = await upload.read()  # type: ignore[union-attr]
        filename = getattr(upload, "filename", "") or "model.zip"
        raw_body, headers = _build_multipart(content, filename)
    else:
        raw_body = await request.body()
        if not raw_body:
            return _error(422, "empty_body", hint="导入体为空")
        headers = {"Content-Type": content_type or "application/x-yaml"}

    return await run_in_threadpool(
        _proxy,
        "POST",
        "/api/model/import",
        params=params,
        raw_body=raw_body,
        headers=headers,
    )


def _build_multipart(content: bytes, filename: str) -> tuple[bytes, dict[str, str]]:
    """手工拼一个 multipart body（AO 的导入端点要 `file` 字段）。

    ⚠️ 用固定 boundary: 内容是**我们自己**读出来的字节, 不存在与 AO 侧
      解析器协商的问题; 手拼比引一个 multipart 编码库更少依赖面。
    """
    boundary = "----vrstaff-ontology-import-boundary"
    safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    return head + content + tail, {"Content-Type": f"multipart/form-data; boundary={boundary}"}


# ============================================================
# rules
# ============================================================


@router.get("/rules")
def list_rules(request: Request, user: UserContext = READ) -> Response:
    return _proxy("GET", "/api/rules", params=_query(request))


@router.post("/rules")
def create_rule(body: dict[str, Any] = Body(...), user: UserContext = WRITE) -> Response:
    """建规则（AO 侧 admin-only）。"""
    return _proxy("POST", "/api/rules", json_body=body)


@router.patch("/rules/{rule_id}")
def patch_rule(
    rule_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    return _proxy("PATCH", f"/api/rules/{rule_id}", json_body=body)


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: str, user: UserContext = WRITE) -> Response:
    return _proxy("DELETE", f"/api/rules/{rule_id}")


# ============================================================
# tags
# ============================================================


@router.get("/tags")
def list_tags(request: Request, user: UserContext = READ) -> Response:
    return _proxy("GET", "/api/tags", params=_query(request))


@router.post("/tags")
def create_tag(body: dict[str, Any] = Body(...), user: UserContext = WRITE) -> Response:
    """建标签（AO 限 25 字符, 由 AO 校验）。"""
    return _proxy("POST", "/api/tags", json_body=body)


@router.patch("/tags/{tag_id}")
def patch_tag(
    tag_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    return _proxy("PATCH", f"/api/tags/{tag_id}", json_body=body)


@router.delete("/tags/{tag_id}")
def delete_tag(tag_id: str, user: UserContext = WRITE) -> Response:
    return _proxy("DELETE", f"/api/tags/{tag_id}")


@router.get("/tags/{tag_id}/targets")
def list_tag_targets(tag_id: str, user: UserContext = READ) -> Response:
    return _proxy("GET", f"/api/tags/{tag_id}/targets")


@router.post("/tags/{tag_id}/targets")
def add_tag_target(
    tag_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    """挂标签（`{type, id}`）。"""
    return _proxy("POST", f"/api/tags/{tag_id}/targets", json_body=body)


@router.delete("/tags/{tag_id}/targets/{target_type}/{item_id}")
def remove_tag_target(
    tag_id: str,
    target_type: str,
    item_id: str,
    user: UserContext = WRITE,
) -> Response:
    return _proxy("DELETE", f"/api/tags/{tag_id}/targets/{target_type}/{item_id}")


# ============================================================
# zones（整组需要 AO 用户 id）
# ============================================================


@router.get("/zones")
def list_zones(request: Request, user: UserContext = READ) -> Response:
    blocked = _require_user_id()
    if blocked is not None:
        return blocked
    return _proxy("GET", "/api/zones", params=_query(request))


@router.post("/zones")
def create_zone(body: dict[str, Any] = Body(...), user: UserContext = WRITE) -> Response:
    blocked = _require_user_id()
    if blocked is not None:
        return blocked
    return _proxy("POST", "/api/zones", json_body=body)


@router.patch("/zones/{zone_id}")
def patch_zone(
    zone_id: str,
    body: dict[str, Any] = Body(...),
    user: UserContext = WRITE,
) -> Response:
    blocked = _require_user_id()
    if blocked is not None:
        return blocked
    return _proxy("PATCH", f"/api/zones/{zone_id}", json_body=body)


@router.patch("/zones/{zone_id}/status")
def patch_zone_status(
    zone_id: str,
    request: Request,
    user: UserContext = WRITE,
) -> Response:
    blocked = _require_user_id()
    if blocked is not None:
        return blocked
    return _proxy("PATCH", f"/api/zones/{zone_id}/status", params=_query(request))


@router.delete("/zones/{zone_id}")
def delete_zone(zone_id: str, user: UserContext = WRITE) -> Response:
    blocked = _require_user_id()
    if blocked is not None:
        return blocked
    return _proxy("DELETE", f"/api/zones/{zone_id}")
