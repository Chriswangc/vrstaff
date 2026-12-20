"""
================================================================
测试: L2 本体契约 API（读取 / 修订 / 对齐复核 / AO 离线初稿导入）
================================================================
覆盖:
  · GET 返回版本哈希 + 契约 + 原文；版本 = 文件内容 sha256；
  · PUT 保存：校验 → 快照旧版 → 原子写 → 刷新缓存；
  · 版本哈希乐观并发 409（带 current_version）；缺 base_version 422；
  · 非法契约 422（原文件不动、不落快照）；快照失败 500（中止保存，原文件不动）；
  · 对齐复核：批准/驳回（equivalent 被驳回 ⇒ 校验拒绝）；不存在 404；
  · 冻结语义：保存前拿到的 bundle 保持旧版本，历史版本可查；
  · 权限两档：ontology:read / ontology:manage；
  · 初稿导入：201 草案落盘不改正式契约；未配置 503；上游失败 502。
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
PACK_SRC = REPO_ROOT / "packs" / "equipment_ops"


class _Scripted:
    def __init__(self, routes: dict | None = None) -> None:
        self.calls: list[tuple[str, str]] = []
        self.routes = routes or {}

    def __call__(self, method, url, headers, body, timeout):
        path = "/" + url.split("://", 1)[-1].split("/", 1)[-1]
        path = path.split("?", 1)[0]
        self.calls.append((method, path))
        route = self.routes.get((method, path))
        if route is None:
            return (
                200,
                {"content-type": "application/json"},
                json.dumps({"terms": [], "rules": []}).encode(),
            )
        status, payload = route
        if isinstance(payload, bytes):
            return status, {"content-type": "application/json"}, payload
        return (
            status,
            {"content-type": "application/json"},
            json.dumps(payload, ensure_ascii=False).encode(),
        )


def _pack_copy(tmp_path: Path) -> Path:
    pack = tmp_path / "pack"
    pack.mkdir(parents=True, exist_ok=True)
    shutil.copy2(PACK_SRC / "pack.yaml", pack / "pack.yaml")
    shutil.copy2(PACK_SRC / "ontology.yaml", pack / "ontology.yaml")
    return pack


def _build(tmp_path: Path, perms=("ontology:read", "ontology:manage"), snapshot_store=None):
    from app.api import deps
    from app.modules.ontology_contract import router as api
    from app.ontology.service import ContractService, set_contract_service
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    pack = _pack_copy(tmp_path)
    svc = ContractService(
        pack_root=pack,
        snapshot_root=tmp_path / "data" / "ontology" / "snapshots",
        draft_root=tmp_path / "data" / "ontology" / "drafts",
        snapshot_store=snapshot_store,
    )
    set_contract_service(svc)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[deps.get_current_user] = lambda: deps.UserContext(
        id="u1", username="tester", permissions=set(perms)
    )
    return TestClient(app), svc, pack


@pytest.fixture(autouse=True)
def _clear_service():
    yield
    from app.ontology.service import set_contract_service

    set_contract_service(None)


# ============================================================
# 读取
# ============================================================


def test_get_contract_returns_version_contract_and_yaml(tmp_path: Path) -> None:
    http, _svc, pack = _build(tmp_path)
    resp = http.get("/api/ontology/contract")
    assert resp.status_code == 200
    body = resp.json()
    raw_text = (pack / "ontology.yaml").read_text(encoding="utf-8")
    assert body["version"] == hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    assert body["yaml"] == raw_text
    assert body["contract"]["actions"], "契约 JSON 缺 actions"
    assert any(a["id"] == "temp_unit_scada_to_ops" for a in body["contract"]["alignments"])
    assert body["path"].endswith("ontology.yaml")


# ============================================================
# 保存管线
# ============================================================


def test_put_saves_snapshot_and_new_version_with_frozen_old_bundle(tmp_path: Path) -> None:
    http, svc, pack = _build(tmp_path)
    before = svc.freeze()
    got = http.get("/api/ontology/contract").json()
    data = copy.deepcopy(got["contract"])
    data["constraints"][0]["message"] = "温度超过 180℃，必须立即停机检修（修订）"

    resp = http.put(
        "/api/ontology/contract",
        json={"contract": data, "base_version": got["version"]},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["version"] != got["version"]
    assert payload["version"] == hashlib.sha256((pack / "ontology.yaml").read_bytes()).hexdigest()
    assert payload["contract"]["constraints"][0]["message"].endswith("（修订）")

    # 旧版本快照落盘（yaml + sidecar json）
    snaps = list((tmp_path / "data" / "ontology" / "snapshots").glob("snap_*.yaml"))
    meta = list((tmp_path / "data" / "ontology" / "snapshots").glob("snap_*.json"))
    assert len(snaps) == 1 and len(meta) == 1
    assert "（修订）" not in snaps[0].read_text(encoding="utf-8")
    assert snaps[0].read_text(encoding="utf-8") == before.raw_text

    # 冻结语义：保存前拿到的 bundle 仍是旧版本，历史版本可查
    frozen_after = svc.freeze()
    assert frozen_after.version == payload["version"]
    assert before.version == got["version"]
    assert "禁止升负荷或维持运行" in before.contract.constraint("over_temp_shutdown").message
    assert "（修订）" not in before.contract.constraint("over_temp_shutdown").message
    assert svc.get_version(before.version) is before

    again = http.get("/api/ontology/contract").json()
    assert again["version"] == payload["version"]


def test_put_accepts_yaml_text(tmp_path: Path) -> None:
    http, _svc, pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    new_text = got["yaml"] + "\n# 人工修订注释\n"
    resp = http.put(
        "/api/ontology/contract", json={"yaml": new_text, "base_version": got["version"]}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"] != got["version"]
    assert (pack / "ontology.yaml").read_text(encoding="utf-8") == new_text


def test_put_version_conflict_returns_409_and_keeps_file(tmp_path: Path) -> None:
    http, _svc, pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    original_bytes = (pack / "ontology.yaml").read_bytes()
    data = copy.deepcopy(got["contract"])
    data["constraints"][0]["message"] = "stale write"
    resp = http.put(
        "/api/ontology/contract", json={"contract": data, "base_version": "deadbeef" * 8}
    )
    assert resp.status_code == 409
    body = resp.json()
    assert body["error"] == "version_conflict"
    assert body["current_version"] == got["version"]
    assert (pack / "ontology.yaml").read_bytes() == original_bytes
    assert not list((tmp_path / "data" / "ontology" / "snapshots").glob("snap_*"))


def test_put_missing_base_version_returns_422(tmp_path: Path) -> None:
    http, _svc, pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    resp = http.put("/api/ontology/contract", json={"contract": got["contract"]})
    assert resp.status_code == 422
    assert resp.json()["error"] == "base_version_required"


def test_put_invalid_contract_returns_422_with_field_errors(tmp_path: Path) -> None:
    http, svc, pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    original = (pack / "ontology.yaml").read_bytes()
    data = copy.deepcopy(got["contract"])
    data["constraints"][0]["effect"]["forbid_actions"].append("ghost_action")
    resp = http.put(
        "/api/ontology/contract", json={"contract": data, "base_version": got["version"]}
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"] == "contract_invalid"
    assert any("ghost_action" in e["message"] for e in body["errors"])
    assert (pack / "ontology.yaml").read_bytes() == original
    assert svc.bundle().version == got["version"]
    assert not list((tmp_path / "data" / "ontology" / "snapshots").glob("snap_*"))


def test_snapshot_failure_aborts_save_and_keeps_contract(tmp_path: Path) -> None:
    from app.ontology.snapshots import SnapshotStore

    class _FailingStore(SnapshotStore):
        def write(self, *args, **kwargs):  # type: ignore[override]
            raise OSError("disk full (simulated)")

    http, svc, pack = _build(tmp_path, snapshot_store=_FailingStore(tmp_path / "failing"))
    got = http.get("/api/ontology/contract").json()
    original = (pack / "ontology.yaml").read_bytes()
    data = copy.deepcopy(got["contract"])
    data["constraints"][0]["message"] = "不应落盘"
    resp = http.put(
        "/api/ontology/contract", json={"contract": data, "base_version": got["version"]}
    )
    assert resp.status_code == 500
    assert resp.json()["error"] == "snapshot_failed"
    assert (pack / "ontology.yaml").read_bytes() == original
    assert svc.bundle().version == got["version"]


# ============================================================
# 对齐复核
# ============================================================


def test_review_alignment_updates_review_and_writes_snapshot(tmp_path: Path) -> None:
    http, svc, _pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    resp = http.post(
        "/api/ontology/contract/alignments/temp_unit_scada_to_ops/review",
        json={"review": "approved", "base_version": got["version"]},
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["version"] != got["version"]
    target = next(
        a for a in payload["contract"]["alignments"] if a["id"] == "temp_unit_scada_to_ops"
    )
    assert target["review"] == "approved"
    assert svc.bundle().contract.alignment("temp_unit_scada_to_ops").review == "approved"
    # 原版本仍可查（冻结）
    assert svc.get_version(got["version"]) is not None
    assert (
        svc.get_version(got["version"]).contract.alignment("temp_unit_scada_to_ops").review
        == "pending"
    )


def test_review_unknown_alignment_returns_404(tmp_path: Path) -> None:
    http, _svc, _pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    resp = http.post(
        "/api/ontology/contract/alignments/ghost/review",
        json={"review": "approved", "base_version": got["version"]},
    )
    assert resp.status_code == 404
    assert resp.json()["error"] == "alignment_not_found"


def test_review_invalid_review_value_returns_422(tmp_path: Path) -> None:
    http, _svc, _pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    resp = http.post(
        "/api/ontology/contract/alignments/temp_unit_scada_to_ops/review",
        json={"review": "ok", "base_version": got["version"]},
    )
    assert resp.status_code == 422
    assert resp.json()["error"] == "invalid_review"


def test_review_rejecting_equivalent_is_rejected_by_gate(tmp_path: Path) -> None:
    """已批准的 equivalent 被驳回到 rejected ⇒ 校验不通过（422），文件不动。"""
    http, _svc, pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    original = (pack / "ontology.yaml").read_bytes()
    resp = http.post(
        "/api/ontology/contract/alignments/asset_no_direct/review",
        json={"review": "rejected", "base_version": got["version"]},
    )
    assert resp.status_code == 422
    body = resp.json()
    assert body["error"] == "contract_invalid"
    assert any("approved" in e["message"] for e in body["errors"])
    assert (pack / "ontology.yaml").read_bytes() == original


def test_review_version_conflict_returns_409(tmp_path: Path) -> None:
    http, _svc, _pack = _build(tmp_path)
    got = http.get("/api/ontology/contract").json()
    resp = http.post(
        "/api/ontology/contract/alignments/temp_unit_scada_to_ops/review",
        json={"review": "approved", "base_version": "0" * 64},
    )
    assert resp.status_code == 409
    assert resp.json()["current_version"] == got["version"]


# ============================================================
# 权限
# ============================================================


def test_permissions_read_only_vs_manage(tmp_path: Path) -> None:
    http, _svc, _pack = _build(tmp_path, perms=("ontology:read",))
    assert http.get("/api/ontology/contract").status_code == 200
    got = http.get("/api/ontology/contract").json()
    assert (
        http.put(
            "/api/ontology/contract", json={"yaml": got["yaml"], "base_version": got["version"]}
        ).status_code
        == 403
    )
    assert (
        http.post(
            "/api/ontology/contract/alignments/temp_unit_scada_to_ops/review",
            json={"review": "approved", "base_version": got["version"]},
        ).status_code
        == 403
    )
    assert http.post("/api/ontology/draft-import", json={}).status_code == 403

    http_none, _svc2, _pack2 = _build(tmp_path / "none", perms=())
    assert http_none.get("/api/ontology/contract").status_code == 403


def test_manage_permission_opens_every_route_but_draft_import_needs_ao(tmp_path: Path) -> None:
    http, _svc, _pack = _build(tmp_path)
    resp = http.post("/api/ontology/draft-import", json={})
    assert resp.status_code in (503, 201), resp.text
    assert resp.status_code == 503
    assert resp.json()["error"] == "ontology_not_configured"


# ============================================================
# AO 离线初稿导入
# ============================================================


def test_draft_import_endpoint_returns_draft_without_overwriting_contract(tmp_path: Path) -> None:
    from app.ontology.client import AoClient

    http, svc, pack = _build(tmp_path)
    original = (pack / "ontology.yaml").read_bytes()
    transport = _Scripted(
        {
            ("GET", "/api/terms"): (
                200,
                {"terms": [{"id": "t_temp", "name": "temperature_c", "similarity": 0.92}]},
            ),
            ("GET", "/api/rules"): (200, {"rules": []}),
        }
    )
    svc.set_ao_client(AoClient(base_url="http://ao:3001", api_token="tok", transport=transport))
    resp = http.post("/api/ontology/draft-import", json={})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["draft_id"].startswith("draft_")
    assert body["diff"] and body["diff"][0]["section"] == "alignments"
    assert body["diff"][0]["change"] == "added"
    assert Path(body["saved_to"]).is_file()
    assert any("非阻塞" in x for x in body["limitations"])
    assert "ao_term_t_temp" in body["draft_yaml"]
    # 正式契约未被覆盖
    assert (pack / "ontology.yaml").read_bytes() == original


def test_draft_import_endpoint_maps_upstream_errors(tmp_path: Path) -> None:
    from app.ontology.client import AoClient

    http, svc, _pack = _build(tmp_path)
    svc.set_ao_client(
        AoClient(
            base_url="http://ao:3001",
            api_token="tok",
            transport=_Scripted({("GET", "/api/terms"): (500, {"detail": "boom"})}),
        )
    )
    resp = http.post("/api/ontology/draft-import", json={})
    assert resp.status_code == 502
    body = resp.json()
    assert body["error"] == "ontology_upstream_error"
    assert body["upstream_status"] == 500
    assert body["endpoint"] == "/api/terms"

    svc.set_ao_client(
        AoClient(
            base_url="http://ao:3001",
            api_token="tok",
            transport=_Scripted({("GET", "/api/terms"): (200, {"unexpected": True})}),
        )
    )
    resp2 = http.post("/api/ontology/draft-import", json={})
    assert resp2.status_code == 502
    assert resp2.json()["error"] == "ontology_upstream_invalid_response"


def test_draft_import_endpoint_version_conflict_returns_409(tmp_path: Path) -> None:
    from app.ontology.client import AoClient

    http, svc, _pack = _build(tmp_path)
    svc.set_ao_client(AoClient(base_url="http://ao:3001", api_token="tok", transport=_Scripted()))
    resp = http.post("/api/ontology/draft-import", json={"base_version": "0" * 64})
    assert resp.status_code == 409
    assert resp.json()["error"] == "version_conflict"
