"""
================================================================
测试: 本体 REST 面（`app/api/ontology.py` + `app/ontology/service.py`）
================================================================
守什么
------
  1. **状态码映射只有三档**:
     · 未配置 ⇒ 503 `ontology_not_configured`
     · AO 不可达 / 5xx / **AO 拒了我们的凭据(401/403)** ⇒ 502
       （⚠️ 透传成 403 会让前端把"凭据配错"演成"你没权限"）
     · 其余（含 409/422）⇒ **原样透传**（冲突详情必须到前端）
  2. **生成前必先快照**: 快照失败 ⇒ **不许**触发生成（502 + 零次 ingest）。
  3. **全量重建三道闸**: 二次确认 / 必须有快照 / 快照要新鲜。
  4. **单飞**: AO 正在编译时再触发 ⇒ 409。
  5. **zones 整组要 AO 用户 id**: 没配 ⇒ 明确的 503, 不是语义不明的 4xx。
  6. **权限两档**: 读 `ontology:read` / 写 `ontology:manage`。

⚠️ 全部打桩: 注入 transport, **不出网**（决策 Q14：自动化全打桩）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

# ============================================================
# 打桩 transport
# ============================================================


class _Scripted:
    """按 (method, path) 回放响应的假 transport, 并记录全部调用。"""

    def __init__(self, routes: dict[tuple[str, str], Any] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.routes = routes or {}

    def __call__(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        body: bytes | None,
        timeout: float,
    ) -> tuple[int, dict[str, str], bytes]:
        path = url.split("://", 1)[-1].split("/", 1)[-1]
        path = "/" + path
        path = path.split("?", 1)[0]
        self.calls.append(
            {"method": method, "url": url, "path": path, "headers": dict(headers), "body": body}
        )
        route = self.routes.get((method, path))
        if route is None:
            return 200, {"content-type": "application/json"}, b"{}"
        if callable(route):
            return route(method, url, headers, body)
        status, payload = route
        if isinstance(payload, bytes):
            return status, {"content-type": "application/octet-stream"}, payload
        return (
            status,
            {"content-type": "application/json"},
            json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        )

    def paths(self, method: str) -> list[str]:
        return [c["path"] for c in self.calls if c["method"] == method]


def _json_route(payload: Any, status: int = 200):
    return (status, payload)


def _build(
    tmp_path: Path,
    *,
    routes: dict | None = None,
    user_id: str = "",
    base_url: str = "http://ao:3001",
    token: str = "tok",
    perms: tuple[str, ...] = ("ontology:read", "ontology:manage"),
    rebuild_ttl: float = 3600.0,
):
    from app.api import deps
    from app.api import ontology as api
    from app.ontology.client import AoClient
    from app.ontology.service import OntologyService, set_service
    from app.ontology.snapshots import SnapshotStore
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    transport = _Scripted(routes)
    client = AoClient(
        base_url=base_url,
        api_token=token,
        user_id=user_id,
        timeout_s=5.0,
        transport=transport,
    )
    service = OntologyService(
        client=client,
        store=SnapshotStore(tmp_path / "snaps"),
        rebuild_snapshot_ttl_s=rebuild_ttl,
        snapshot_keep=5,
    )
    set_service(service)

    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[deps.get_current_user] = lambda: deps.UserContext(
        id="u1", username="tester", permissions=set(perms)
    )
    return TestClient(app), transport, service


@pytest.fixture(autouse=True)
def _clear_service():
    """每个用例后清掉进程级服务, 免得串味。"""
    yield
    from app.ontology.service import set_service

    set_service(None)


# ============================================================
# 状态
# ============================================================


def test_status_is_always_200_and_reports_unreachable(tmp_path: Path) -> None:
    """AO 连不上时 `status` 仍是 200, 且 `reason` 如实说明。"""
    from app.ontology.client import AoUpstreamError

    def _boom(*_a, **_kw):
        raise AoUpstreamError("AO 不可达: refused")

    http, _t, _s = _build(tmp_path, routes={("GET", "/api/semantic-compilation/status"): _boom})
    resp = http.get("/api/ontology/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["reachable"] is False
    assert body["configured"] is True
    assert body["reason"], "不可达却没给原因 ⇒ 界面只能显示「暂无数据」"


def test_status_reports_not_configured(tmp_path: Path) -> None:
    http, _t, _s = _build(tmp_path, base_url="", token="")
    body = http.get("/api/ontology/status").json()
    assert body["configured"] is False
    assert "AO_BASE_URL" in body["reason"] or "AO_API_TOKEN" in body["reason"]


# ============================================================
# 映射三档
# ============================================================


def test_not_configured_returns_503_with_error_code(tmp_path: Path) -> None:
    http, _t, _s = _build(tmp_path, base_url="", token="")
    resp = http.get("/api/ontology/terms")
    assert resp.status_code == 503
    assert resp.json()["error"] == "ontology_not_configured"


def test_unreachable_upstream_returns_502(tmp_path: Path) -> None:
    from app.ontology.client import AoUpstreamError

    def _boom(*_a, **_kw):
        raise AoUpstreamError("AO 不可达: refused")

    http, _t, _s = _build(tmp_path, routes={("GET", "/api/terms"): _boom})
    resp = http.get("/api/ontology/terms")
    assert resp.status_code == 502
    assert resp.json()["error"] == "ontology_upstream_error"


def test_ao_5xx_is_translated_to_502(tmp_path: Path) -> None:
    http, _t, _s = _build(tmp_path, routes={("GET", "/api/terms"): (500, {"detail": "boom"})})
    resp = http.get("/api/ontology/terms")
    assert resp.status_code == 502
    assert resp.json()["upstream_status"] == 500


@pytest.mark.parametrize("ao_status", [401, 403])
def test_ao_rejecting_our_credentials_is_502_not_403(tmp_path: Path, ao_status: int) -> None:
    """⚠️ AO 拒的是**VRstaff 的服务账号**, 不是用户 ⇒ 绝不能透传成 403。"""
    http, _t, _s = _build(
        tmp_path, routes={("GET", "/api/terms"): (ao_status, {"detail": "bad key"})}
    )
    resp = http.get("/api/ontology/terms")
    assert resp.status_code == 502, "凭据配错被演成了「你没权限」"
    assert resp.json()["upstream_status"] == ao_status


def test_ao_409_is_passed_through_verbatim(tmp_path: Path) -> None:
    """AO 的冲突详情必须原样到前端。"""
    detail = {"detail": {"code": "model_import_conflict", "conflicts": ["term:a"]}}
    http, _t, _s = _build(tmp_path, routes={("POST", "/api/model/import"): (409, detail)})
    resp = http.post(
        "/api/ontology/model/import",
        content=b"terms: []",
        headers={"content-type": "text/yaml"},
    )
    assert resp.status_code == 409
    assert resp.json()["detail"]["code"] == "model_import_conflict"


def test_ao_422_is_passed_through(tmp_path: Path) -> None:
    http, _t, _s = _build(
        tmp_path, routes={("POST", "/api/sql-attributes/validate"): (422, {"detail": "bad expr"})}
    )
    resp = http.post("/api/ontology/sql-attributes/validate", json={"expression": "x"})
    assert resp.status_code == 422
    assert resp.json()["detail"] == "bad expr"


# ============================================================
# 转发形状
# ============================================================


def test_terms_list_is_forwarded_with_multi_value_filters(tmp_path: Path) -> None:
    http, transport, _s = _build(
        tmp_path,
        routes={("GET", "/api/terms"): _json_route({"terms": [], "total": 0})},
    )
    resp = http.get(
        "/api/ontology/terms",
        params={"query": "客户", "filter_tag_ids": ["t1", "t2"], "limit": 5},
    )
    assert resp.status_code == 200
    assert resp.json()["terms"] == []
    url = transport.calls[0]["url"]
    assert "filter_tag_ids=t1&filter_tag_ids=t2" in url, url
    assert "query=%E5%AE%A2%E6%88%B7" in url, url


def test_patch_term_body_is_forwarded_verbatim(tmp_path: Path) -> None:
    http, transport, _s = _build(
        tmp_path, routes={("PATCH", "/api/terms/term-1"): _json_route({"data": {"id": "term-1"}})}
    )
    body = {"name": "客户", "description": "d", "name_certified": True}
    resp = http.patch("/api/ontology/terms/term-1", json=body)
    assert resp.status_code == 200
    sent = json.loads(transport.calls[0]["body"].decode("utf-8"))
    assert sent == body, "请求体被改写了（代理不该替 AO 过滤字段）"


def test_export_returns_binary_with_snapshot_header(tmp_path: Path) -> None:
    http, _t, _s = _build(
        tmp_path,
        routes={("POST", "/api/model/export"): (200, b"terms: []\n")},
    )
    resp = http.post(
        "/api/ontology/model/export",
        json={"databases": ["vrstaff"], "format": "auto_ontology", "snapshot": True},
    )
    assert resp.status_code == 200
    assert resp.content == b"terms: []\n"
    snapshot_id = resp.headers.get("X-VRstaff-Snapshot-Id")
    assert snapshot_id, "说了要落快照却没有快照 id"
    listing = http.get("/api/ontology/snapshots").json()
    assert listing["count"] == 1
    assert listing["snapshots"][0]["id"] == snapshot_id


def test_unknown_export_format_is_rejected(tmp_path: Path) -> None:
    http, _t, _s = _build(tmp_path)
    resp = http.post("/api/ontology/model/export", json={"databases": [], "format": "nope"})
    assert resp.status_code == 422
    assert resp.json()["error"] == "unknown_export_format"


def test_import_forwards_multipart_file(tmp_path: Path) -> None:
    http, transport, _s = _build(
        tmp_path, routes={("POST", "/api/model/import"): _json_route({"success": True})}
    )
    resp = http.post(
        "/api/ontology/model/import",
        files={"file": ("model.zip", b"PK\x03\x04", "application/zip")},
    )
    assert resp.status_code == 200
    sent = transport.calls[0]
    assert sent["headers"]["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'name="file"; filename="model.zip"' in sent["body"]
    assert b"PK\x03\x04" in sent["body"]
    assert "replace=true" in sent["url"]


# ============================================================
# zones 的 AO 用户 id 闸
# ============================================================


def test_zones_without_user_id_returns_explicit_503(tmp_path: Path) -> None:
    http, transport, _s = _build(tmp_path, user_id="")
    resp = http.get("/api/ontology/zones")
    assert resp.status_code == 503
    assert resp.json()["error"] == "ontology_user_id_not_configured"
    assert transport.calls == [], "没配用户 id 却把请求发给了 AO"


def test_zones_with_user_id_is_forwarded(tmp_path: Path) -> None:
    http, transport, _s = _build(
        tmp_path, user_id="ao-user-1", routes={("GET", "/api/zones"): _json_route({"data": []})}
    )
    resp = http.get("/api/ontology/zones")
    assert resp.status_code == 200
    assert transport.calls[0]["headers"]["x-auto-ontology-user-id"] == "ao-user-1"


# ============================================================
# 生成
# ============================================================


def _generation_routes(*, running: bool = False, export_status: int = 200) -> dict:
    return {
        ("GET", "/api/semantic-compilation/status"): _json_route({"calculated": True}),
        ("GET", "/semantic/status"): _json_route(
            {"running": running, "last_success_at": None, "last_failure_at": None}
        ),
        ("POST", "/api/model/export"): (export_status, b"terms: []\n"),
        ("POST", "/ingest"): (202, {"status": "accepted"}),
        ("POST", "/semantic/compile"): (202, {"status": "accepted"}),
        ("POST", "/ingest/delete"): (202, {"status": "accepted"}),
        ("POST", "/semantic/reset"): (202, {"status": "accepted"}),
    }


def test_start_generation_snapshots_before_ingesting(tmp_path: Path) -> None:
    """⚠️ 顺序是契约: 先导出快照, 再 ingest。"""
    http, transport, _s = _build(tmp_path, routes=_generation_routes())
    resp = http.post("/api/ontology/generation/start", json={"database_name": "vrstaff"})
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["accepted"] is True
    assert body["snapshot"]["id"]

    paths = [c["path"] for c in transport.calls]
    assert paths.index("/api/model/export") < paths.index("/ingest"), (
        f"快照必须在 ingest 之前: {paths}"
    )
    assert "/semantic/compile" in paths
    # 快照真的落盘了
    assert http.get("/api/ontology/snapshots").json()["count"] == 1


def test_snapshot_failure_blocks_generation(tmp_path: Path) -> None:
    """⚠️ 快照导出失败 ⇒ **一次 ingest 都不许发**（否则可能毁掉人工编辑）。"""
    http, transport, _s = _build(
        tmp_path, routes=_generation_routes(export_status=500)
    )
    resp = http.post("/api/ontology/generation/start", json={"database_name": "vrstaff"})
    assert resp.status_code == 502
    assert resp.json()["error"] == "ontology_snapshot_failed"
    assert "/ingest" not in [c["path"] for c in transport.calls], (
        "快照失败却仍然触发了 ingest"
    )


def test_generation_is_refused_while_ao_is_compiling(tmp_path: Path) -> None:
    http, transport, _s = _build(tmp_path, routes=_generation_routes(running=True))
    resp = http.post("/api/ontology/generation/start", json={"database_name": "vrstaff"})
    assert resp.status_code == 409
    assert resp.json()["error"] == "generation_already_running"
    assert "/ingest" not in [c["path"] for c in transport.calls]


def test_start_requires_database_name_when_no_default(tmp_path: Path) -> None:
    """包没声明默认连接时, 必须显式给 `database_name`。"""
    from app.packs.models import OntologySpec

    http, _t, service = _build(tmp_path, routes=_generation_routes())
    # 临时把默认连接抹掉（包声明是只读的, 这里只改服务读到的那个值）
    import app.ontology.service as svc_mod

    class _Pack:
        id = "fixture"
        ontology = OntologySpec(enabled=True, connection="")

    original = svc_mod._active_pack
    svc_mod._active_pack = lambda: _Pack()  # type: ignore[assignment]
    try:
        resp = http.post("/api/ontology/generation/start", json={})
    finally:
        svc_mod._active_pack = original  # type: ignore[assignment]
    assert resp.status_code == 422
    assert resp.json()["error"] == "database_name_required"
    assert service is not None


# ============================================================
# 全量重建的三道闸
# ============================================================


def test_rebuild_requires_explicit_confirm(tmp_path: Path) -> None:
    http, transport, _s = _build(tmp_path, routes=_generation_routes())
    resp = http.post(
        "/api/ontology/generation/rebuild",
        json={"database_name": "vrstaff", "confirm": False, "snapshot_id": "x"},
    )
    assert resp.status_code == 409
    assert resp.json()["error"] == "rebuild_requires_confirm"
    assert [c["path"] for c in transport.calls].count("/ingest/delete") == 0


def test_rebuild_requires_a_known_snapshot(tmp_path: Path) -> None:
    http, _t, _s = _build(tmp_path, routes=_generation_routes())
    resp = http.post(
        "/api/ontology/generation/rebuild",
        json={"database_name": "vrstaff", "confirm": True, "snapshot_id": "snap_nope"},
    )
    assert resp.status_code == 409
    assert resp.json()["error"] == "rebuild_requires_snapshot"


def test_rebuild_rejects_a_stale_snapshot(tmp_path: Path) -> None:
    http, _t, service = _build(tmp_path, routes=_generation_routes(), rebuild_ttl=0.0)
    snapshot = service.store.write(b"x", kind="export", database_name="vrstaff", fmt="ossie")
    resp = http.post(
        "/api/ontology/generation/rebuild",
        json={"database_name": "vrstaff", "confirm": True, "snapshot_id": snapshot.id},
    )
    assert resp.status_code == 409
    assert resp.json()["error"] == "rebuild_snapshot_expired"


def test_rebuild_happy_path_deletes_then_ingests_then_resets(tmp_path: Path) -> None:
    http, transport, service = _build(tmp_path, routes=_generation_routes())
    snapshot = service.store.write(b"x", kind="export", database_name="vrstaff", fmt="ossie")
    resp = http.post(
        "/api/ontology/generation/rebuild",
        json={"database_name": "vrstaff", "confirm": True, "snapshot_id": snapshot.id},
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["backing_snapshot"]["id"] == snapshot.id
    assert body["snapshot"]["id"] != snapshot.id, "重建前应再落一份新快照"
    paths = [c["path"] for c in transport.calls]
    assert paths.index("/ingest/delete") < paths.index("/ingest") < paths.index("/semantic/reset")


# ============================================================
# 权限
# ============================================================


def test_read_endpoints_require_ontology_read(tmp_path: Path) -> None:
    http, _t, _s = _build(tmp_path, perms=())
    resp = http.get("/api/ontology/terms")
    assert resp.status_code == 403


def test_write_endpoints_require_ontology_manage(tmp_path: Path) -> None:
    """只有读权限的人不能改术语、不能触发生成。"""
    http, transport, _s = _build(tmp_path, perms=("ontology:read",))
    assert http.patch("/api/ontology/terms/t1", json={"name": "x"}).status_code == 403
    assert (
        http.post("/api/ontology/generation/start", json={"database_name": "v"}).status_code == 403
    )
    assert transport.calls == [], "没权限却把写请求发给了 AO"


def test_read_permission_alone_can_read(tmp_path: Path) -> None:
    http, _t, _s = _build(
        tmp_path, perms=("ontology:read",), routes={("GET", "/api/terms"): _json_route({"terms": []})}
    )
    assert http.get("/api/ontology/terms").status_code == 200
