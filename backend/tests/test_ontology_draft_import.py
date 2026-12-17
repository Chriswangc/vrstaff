"""
================================================================
测试: L2 契约的 AO 离线初稿导入（S2）
================================================================
覆盖:
  · 拉取 `/api/terms` + `/api/rules` → 生成草案 YAML + 结构 diff（不覆盖正式契约）；
  · 术语候选：置信度折减（0.92 → 0.736）、review=pending、**永不 equivalent**；
  · 结构化规则 → 约束候选；非结构化/引用非法规则显式记入警告与 unmapped；
  · AO 上游响应校验：未配置 503 语义、非 2xx / 401 显式报错、非 JSON /
    结构不符 / 非法 JSON 显式报错（不静默当空列表）；
  · 草案元数据记录上游限制（非阻塞 / connector 静默跳过 / 重编译覆盖未核实）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_ROOT.parent
CONTRACT_PATH = REPO_ROOT / "packs" / "equipment_ops" / "ontology.yaml"


class _Scripted:
    """按 (method, path) 回放响应的假 transport，并记录调用。"""

    def __init__(self, routes: dict[tuple[str, str], Any] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.routes = routes or {}

    def __call__(self, method, url, headers, body, timeout):
        path = "/" + url.split("://", 1)[-1].split("/", 1)[-1]
        path = path.split("?", 1)[0]
        self.calls.append({"method": method, "url": url, "path": path})
        route = self.routes.get((method, path))
        if route is None:
            return 200, {"content-type": "application/json"}, json.dumps({"terms": [], "rules": []}).encode()
        if callable(route):
            return route(method, url, headers, body)
        status, payload = route
        if isinstance(payload, bytes):
            return status, {"content-type": "application/json"}, payload
        if isinstance(payload, tuple):  # (status, content_type, bytes)
            return payload
        return status, {"content-type": "application/json"}, json.dumps(payload, ensure_ascii=False).encode()


def _client(routes: dict | None = None, *, configured: bool = True):
    from app.ontology.client import AoClient

    return AoClient(
        base_url="http://ao:3001" if configured else "",
        api_token="tok" if configured else "",
        timeout_s=5.0,
        transport=_Scripted(routes),
    )


@pytest.fixture()
def contract():
    from app.ontology.contract import parse_contract_yaml

    return parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))


def _terms_payload() -> dict:
    return {
        "terms": [
            {
                "id": "temp_c",
                "name": "temperature_c",
                "description": "温度测点（运行口径摄氏度）",
                "similarity": 0.92,
                "mapping_type": "conversion",
                "condition": "K - 273.15",
                "source": "AO 术语表",
            },
            {
                "id": "press",
                "name": "pressure_mpa",
                "description": "压力",
                "similarity": 0.92,
            },
            {
                "id": "unrelated_zzz",
                "name": "zzzz_unmatched_token",
                "description": "与对象属性完全无关的术语",
                "similarity": 0.2,
            },
        ]
    }


def _rules_payload() -> dict:
    return {
        "rules": [
            {
                "id": "r_over_200",
                "scope": "equipment",
                "when": "temp_c > 200",
                "forbid_actions": ["continue_run"],
                "severity": "block_action",
                "message": "温度超过 200℃ 禁止维持运行",
                "evidence": "AO rule:r_over_200",
            },
            {
                "id": "r_natural",
                "name": "自然语言规则",
                "description": "温度过高就应当停机",
            },
        ]
    }


def test_import_draft_generates_contract_yaml_and_diff(tmp_path: Path, contract) -> None:
    from app.ontology.contract import parse_contract_yaml
    from app.ontology.draft_import import UPSTREAM_LIMITATIONS, import_draft

    client = _client({("GET", "/api/terms"): (200, _terms_payload()), ("GET", "/api/rules"): (200, _rules_payload())})
    draft_root = tmp_path / "drafts"
    result = import_draft(
        contract=contract,
        base_version="base-v0",
        draft_root=draft_root,
        client=client,
    )

    assert result["base_version"] == "base-v0"
    assert result["draft_id"].startswith("draft_")
    assert Path(result["saved_to"]).is_file()
    assert Path(result["metadata_path"]).is_file()

    # 只调用了两个只读端点，没有触发生成/重置
    paths = [c["path"] for c in client._transport.calls]  # type: ignore[attr-defined]
    assert paths == ["/api/terms", "/api/rules"]

    # 草案仍是合法契约
    draft_contract = parse_contract_yaml(result["draft_yaml"])
    added_alignments = [
        a for a in draft_contract.alignments if a.id.startswith("ao_term_")
    ]
    assert len(added_alignments) == 2
    for al in added_alignments:
        assert al.review == "pending"
        assert al.type != "equivalent"
        assert al.confidence == pytest.approx(0.736)
    assert any(a.id.startswith("ao_term_temp") for a in added_alignments)

    added_constraints = [c for c in draft_contract.constraints if c.id.startswith("ao_rule_")]
    assert [c.id for c in added_constraints] == ["ao_rule_r_over_200"]
    assert added_constraints[0].when == "temp_c > 200"

    # diff 只包含新增
    changes = {(d["section"], d["change"]) for d in result["diff"]}
    assert ("alignments", "added") in changes
    assert ("constraints", "added") in changes
    assert all(d["change"] == "added" for d in result["diff"])

    # 不可映射项与上游限制显式记录
    assert len(result["unmapped_terms"]) == 1
    assert result["unmapped_terms"][0]["term"] == "unrelated_zzz"
    assert len(result["unmapped_rules"]) == 1
    assert result["unmapped_rules"][0]["rule"] == "r_natural"
    assert result["limitations"] == list(UPSTREAM_LIMITATIONS)
    assert any("非阻塞" in x for x in result["limitations"])
    meta = json.loads(Path(result["metadata_path"]).read_text(encoding="utf-8"))
    assert meta["base_version"] == "base-v0"
    assert meta["limitations"] == list(UPSTREAM_LIMITATIONS)


def test_import_draft_never_uses_ao_equivalent_type(tmp_path: Path, contract) -> None:
    from app.ontology.contract import parse_contract_yaml
    from app.ontology.draft_import import import_draft

    terms = {
        "terms": [
            {
                "id": "sneaky",
                "name": "temperature_c",
                "similarity": 0.99,
                "mapping_type": "equivalent",
            }
        ]
    }
    client = _client({("GET", "/api/terms"): (200, terms), ("GET", "/api/rules"): (200, {"rules": []})})
    result = import_draft(
        contract=contract, base_version="v0", draft_root=tmp_path / "d", client=client
    )
    draft = parse_contract_yaml(result["draft_yaml"])
    added = [a for a in draft.alignments if a.id.startswith("ao_term_")]
    assert len(added) == 1
    assert added[0].type != "equivalent"
    assert added[0].review == "pending"
    assert added[0].confidence == pytest.approx(round(0.99 * 0.8, 3))
    assert any("自动候选不得等价" in w for w in result["warnings"])


def test_import_draft_skips_invalid_structured_rule_with_warning(tmp_path: Path, contract) -> None:
    from app.ontology.contract import parse_contract_yaml
    from app.ontology.draft_import import import_draft

    rules = {
        "rules": [
            {
                "id": "bad_rule",
                "scope": "equipment",
                "when": "temp_c > 180",
                "forbid_actions": ["ghost_action"],
            }
        ]
    }
    client = _client({("GET", "/api/terms"): (200, {"terms": []}), ("GET", "/api/rules"): (200, rules)})
    result = import_draft(
        contract=contract, base_version="v0", draft_root=tmp_path / "d", client=client
    )
    assert result["diff"] == [], "非法规则不应进入草案 diff"
    assert any("bad_rule" in w and "未纳入初稿" in w for w in result["warnings"])
    draft = parse_contract_yaml(result["draft_yaml"])
    assert draft.constraint("ao_rule_bad_rule") is None


def test_import_draft_not_configured_raises() -> None:
    from app.ontology.draft_import import DraftNotConfigured, import_draft
    from app.ontology.contract import parse_contract_yaml

    contract = parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))
    client = _client({}, configured=False)
    with pytest.raises(DraftNotConfigured):
        import_draft(contract=contract, base_version="v0", draft_root="/tmp/unused-draft-root", client=client)


def test_import_draft_upstream_error_is_explicit() -> None:
    from app.ontology.contract import parse_contract_yaml
    from app.ontology.draft_import import DraftUpstreamError, import_draft

    contract = parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))
    client = _client({("GET", "/api/terms"): (500, {"detail": "boom"})})
    with pytest.raises(DraftUpstreamError) as excinfo:
        import_draft(contract=contract, base_version="v0", draft_root="/tmp/unused", client=client)
    assert excinfo.value.endpoint == "/api/terms"
    assert excinfo.value.status == 500

    client_401 = _client({("GET", "/api/terms"): (401, {"detail": "bad key"})})
    with pytest.raises(DraftUpstreamError) as excinfo2:
        import_draft(contract=contract, base_version="v0", draft_root="/tmp/unused", client=client_401)
    assert excinfo2.value.status == 401
    assert "凭据" in str(excinfo2.value)


def test_import_draft_invalid_response_shapes_are_explicit(tmp_path: Path) -> None:
    from app.ontology.contract import parse_contract_yaml
    from app.ontology.draft_import import DraftResponseError, import_draft

    contract = parse_contract_yaml(CONTRACT_PATH.read_text(encoding="utf-8"))

    # 结构不符（2xx 但不是 terms 列表）
    client = _client({("GET", "/api/terms"): (200, {"unexpected": True})})
    with pytest.raises(DraftResponseError) as excinfo:
        import_draft(contract=contract, base_version="v0", draft_root=tmp_path / "d", client=client)
    assert excinfo.value.endpoint == "/api/terms"

    # 非 JSON content-type
    def _plain(method, url, headers, body):
        return 200, {"content-type": "text/plain"}, b"hello"

    client_plain = _client({("GET", "/api/terms"): _plain})
    with pytest.raises(DraftResponseError):
        import_draft(contract=contract, base_version="v0", draft_root=tmp_path / "d2", client=client_plain)

    # 非法 JSON 体
    client_badjson = _client({("GET", "/api/terms"): (200, b"{not-json")})
    with pytest.raises(DraftResponseError):
        import_draft(contract=contract, base_version="v0", draft_root=tmp_path / "d3", client=client_badjson)


def test_diff_contracts_detects_added_removed_and_changed() -> None:
    from app.ontology.draft_import import diff_contracts

    old = {
        "objects": [{"id": "a", "label": "A"}],
        "constraints": [{"id": "c1", "when": "x > 1"}, {"id": "c2", "when": "y > 2"}],
        "states": {"equipment": {"initial": "standby"}},
        "alignments": [],
        "actions": [],
        "relations": [],
        "interlocks": [],
    }
    new = {
        "objects": [{"id": "a", "label": "A2"}],
        "constraints": [{"id": "c1", "when": "x > 2"}, {"id": "c3", "when": "z > 3"}],
        "states": {"equipment": {"initial": "running"}},
        "alignments": [{"id": "new_al"}],
        "actions": [],
        "relations": [],
        "interlocks": [],
    }
    diffs = diff_contracts(old, new)
    summary = {(d["section"], d["id"], d["change"]) for d in diffs}
    assert ("objects", "a", "changed") in summary
    assert ("constraints", "c1", "changed") in summary
    assert ("constraints", "c2", "removed") in summary
    assert ("constraints", "c3", "added") in summary
    assert ("states", "equipment", "changed") in summary
    assert ("alignments", "new_al", "added") in summary
    c1 = next(d for d in diffs if d["section"] == "constraints" and d["id"] == "c1")
    assert c1["fields"] == ["when"]
